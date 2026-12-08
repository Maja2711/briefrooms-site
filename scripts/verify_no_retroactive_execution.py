#!/usr/bin/env python3
"""Pre-commit airlock for NO RETROACTIVE EXECUTION.

Compare the working tree with the commit currently checked out. Existing LIVE
positions are grandfathered. Any *new* LIVE opening/execution event created by
this run must be contemporaneous with the run; historical reconstruction is
rejected. Shadow/replay artifacts may contain historical simulated events, but
never count as canonical LIVE state.

# NO RETROACTIVE EXECUTION
This verifier deliberately scans all changed JSON under data/, not only the
Weekly/Stock Trading subtree. BRACE, Daily Trading, Portfolio 10K and future
canonical trading engines therefore inherit the same publication airlock.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

try:
    from scripts.no_retroactive_execution import (
        MAX_LIVE_MARKET_DATA_LAG,
        RetroactiveExecutionError,
        assert_live_fill,
        parse_ts,
    )
except ModuleNotFoundError:  # direct scripts/ execution
    from no_retroactive_execution import (
        MAX_LIVE_MARKET_DATA_LAG,
        RetroactiveExecutionError,
        assert_live_fill,
        parse_ts,
    )

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
NON_LIVE_TOKENS = (
    "shadow",
    "replay",
    "counterfactual",
    "backtest",
    "research",
    "simulation",
    "simulated",
)
NON_EXECUTABLE_EXACT_PATHS = {
    "data/portfolio10k/analysis.json",
    "data/portfolio10k/baseline_portfolio.json",
}

EURUSD_DAILY_SPOT_PATH = "data/investments/eurusd_daily_spot.json"

CANONICAL_NAMES = {
    "stock_trading_portfolio.json",
    "stock_trading_v2_production_state.json",
    "us_daily_stock_position.json",
    "multi_instrument_exposure_state_v5.json",
    "multi_instrument_exposure_report_v5.json",
    "wes_report.json",
    "paper_portfolio.json",
    "execution_results.json",
    "order_queue.json",
    "eurusd_daily_spot.json",
    "eurusd_daily_history.json",
}


def _run(*args: str, check: bool = True) -> str:
    return subprocess.run(
        args,
        cwd=ROOT,
        check=check,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout


def _load_worktree(path: str) -> Any:
    try:
        return json.loads((ROOT / path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None


def _load_ref(path: str, ref: str) -> Any:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    if proc.returncode != 0:
        return None
    try:
        return json.loads(proc.stdout)
    except (ValueError, TypeError):
        return None


def _changed_json(ref: str) -> list[str]:
    # Intentionally scan the complete data tree. _path_is_canonical() decides
    # which files are executable state; this prevents a new engine directory
    # from silently falling outside the safety perimeter.
    names = set(_run("git", "diff", "--name-only", ref, "--", "data").splitlines())
    names.update(
        _run("git", "diff", "--name-only", "--cached", ref, "--", "data").splitlines()
    )
    return sorted(x for x in names if x.endswith(".json") and (ROOT / x).exists())


def _path_is_non_live(path: str) -> bool:
    normalized = path.replace("\\", "/").lower()
    if normalized in NON_EXECUTABLE_EXACT_PATHS:
        return True
    return any(token in normalized for token in NON_LIVE_TOKENS)


def _path_is_canonical(path: str, payload: Any) -> bool:
    normalized = path.replace("\\", "/").lower()
    p = Path(path)
    if _path_is_non_live(path):
        return False
    if p.name in CANONICAL_NAMES:
        return True
    if "/weekly/" in normalized and p.name.endswith(".json"):
        return True
    if any(token in normalized for token in ("/portfolio10k/", "portfolio_10k", "portfolio-10k")):
        return True
    if isinstance(payload, dict):
        mode = str(
            payload.get("mode")
            or payload.get("execution_mode")
            or payload.get("environment")
            or ""
        ).upper()
        if mode in {"LIVE", "PRODUCTION", "PAPER_LIVE"}:
            return True
    return False


def _walk(value: Any, pointer: str = "$") -> Iterable[tuple[str, dict[str, Any]]]:
    if isinstance(value, dict):
        yield pointer, value
        for key, child in value.items():
            yield from _walk(child, f"{pointer}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, f"{pointer}[{index}]")


def _is_execution_event(row: dict[str, Any]) -> bool:
    action = str(row.get("action") or "").lower()
    status = str(row.get("status") or row.get("trade_status") or "").lower()
    direction = str(row.get("direction") or "").lower()
    side = str(row.get("side") or "").upper()
    has_entry = any(
        row.get(k) is not None
        for k in (
            "entry_at",
            "entry_captured_at",
            "opened_at",
            "entry_time",
            "entry_timestamp",
            "entry_price",
            "entry",
        )
    )
    if action == "open":
        return True
    if status in {"open", "opened"} and has_entry:
        return True
    if direction in {"long", "short"} and row.get("entry_price") is not None and row.get("exit_price") is None:
        return True
    if side in {"BUY", "SELL"} and row.get("executed_at") and row.get("price") is not None:
        return True
    if status in {"paper_executed", "executed", "filled"} and row.get("executed_at"):
        return True
    return False


def _entry_ts(row: dict[str, Any]) -> Any:
    for key in (
        "entry_at",
        "entry_captured_at",
        "opened_at",
        "entry_time",
        "entry_timestamp",
        "executed_at",
    ):
        if row.get(key):
            return row.get(key)
    return None


def _decision_ts(row: dict[str, Any]) -> Any:
    for key in (
        "entry_decision_at",
        "decision_at",
        "decided_at",
        "decision_created_at",
        "signal_at",
        "queued_at",
    ):
        if row.get(key):
            return row.get(key)
    decision = row.get("entry_decision")
    if isinstance(decision, dict):
        for key in ("decision_at", "decided_at", "decision_created_at", "signal_at"):
            if decision.get(key):
                return decision.get(key)
    return _entry_ts(row)


def _event_identity(row: dict[str, Any]) -> str:
    fields = {
        key: row.get(key)
        for key in (
            "transaction_id",
            "order_id",
            "position_id",
            "leg_id",
            "instrument_id",
            "symbol",
            "ticker",
            "market",
            "side",
            "entry_at",
            "entry_captured_at",
            "opened_at",
            "entry_time",
            "entry_timestamp",
            "executed_at",
        )
        if row.get(key) is not None
    }
    if not fields:
        fields = {
            "entry": row.get("entry"),
            "entry_price": row.get("entry_price"),
            "price": row.get("price"),
            "direction": row.get("direction"),
            "side": row.get("side"),
        }
    return hashlib.sha256(
        json.dumps(fields, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def _events(payload: Any) -> dict[str, tuple[str, dict[str, Any]]]:
    out: dict[str, tuple[str, dict[str, Any]]] = {}
    for pointer, row in _walk(payload):
        if _is_execution_event(row):
            out[_event_identity(row)] = (pointer, row)
    return out


def _is_eurusd_open_summary(path: str, pointer: str, row: dict[str, Any]) -> bool:
    """Ignore only the EUR/USD root display snapshot when it mirrors metadata.position.

    The root DailyEngineOutput is a presentation/state summary (status=OPEN plus
    entry/stop/target), not a second execution. The canonical execution record is
    metadata.position, which carries opened_at and remains fully validated by the
    no-retroactive-execution airlock.
    """
    if path.replace("\\", "/").lower() != EURUSD_DAILY_SPOT_PATH or pointer != "$":
        return False
    metadata = row.get("metadata")
    position = metadata.get("position") if isinstance(metadata, dict) else None
    if not isinstance(position, dict):
        return False
    if str(row.get("status") or "").upper() != "OPEN":
        return False
    if str(position.get("status") or "").upper() != "OPEN":
        return False
    if str(row.get("direction") or "").upper() != str(position.get("direction") or "").upper():
        return False
    if not position.get("opened_at"):
        return False
    for key in ("entry", "stop", "target"):
        if row.get(key) is None or position.get(key) is None:
            return False
        try:
            if abs(float(row[key]) - float(position[key])) > 1e-9:
                return False
        except (TypeError, ValueError):
            return False
    return True


def _wes_persisted_frozen_decision(
    path: str, pointer: str, row: dict[str, Any], before: Any,
    ledger: Any, run_started_at: datetime,
) -> bool:
    """Prove a prior *sealed* WES pending decision against the Git baseline.

    An older decision is not a historical fill. Only the exact immutable
    prior authorization may be consumed; assert_live_fill still enforces the
    new fill's chronology and freshness. Missing proof fails closed.
    """
    if not path.startswith("data/investments/weekly/") or not re.fullmatch(r"\$\.instruments\[\d+\]", pointer):
        return False
    if not isinstance(before, dict) or not isinstance(ledger, dict):
        return False
    week_id = Path(path).stem
    if before.get("week_id") != week_id:
        return False
    iid = row.get("instrument_id")
    matches = [item for item in before.get("instruments", [])
               if isinstance(item, dict) and item.get("instrument_id") == iid]
    if not iid or len(matches) != 1:
        return False
    prior = matches[0]
    pending = prior.get("pending_entry_decision")
    auth = prior.get("wes_entry_authorization")
    if not isinstance(pending, dict) or not isinstance(auth, dict):
        return False
    decision = pending.get("decision")
    plan = pending.get("entry_price_plan")
    basis = pending.get("authorization_basis")
    if not all(isinstance(x, dict) for x in (decision, plan, basis)):
        return False
    direction = row.get("direction")
    if (direction not in ("long", "short") or decision.get("direction") != direction
            or plan.get("direction") != direction or plan.get("instrument_id") != iid
            or basis.get("direction") != direction
            or basis.get("directional_admission_passed") is not True
            or auth.get("directional_admission_passed") is not True
            or not isinstance(auth.get("candidate"), dict)
            or auth["candidate"].get("direction") != direction
            or row.get("entry_price_plan_frozen") != plan):
        return False
    for output_key, pending_key in (
        ("entry_decision_id", "decision_id"),
        ("entry_decision_payload_hash", "payload_hash"),
        ("entry_decision_ledger_record_hash", "ledger_record_hash"),
    ):
        if not pending.get(pending_key) or row.get(output_key) != pending[pending_key]:
            return False
    decided = parse_ts(pending.get("decided_at"))
    entry = parse_ts(_entry_ts(row))
    start = parse_ts(plan.get("entry_not_before"))
    expiry = parse_ts(plan.get("expires_at"))
    auth_start = parse_ts(auth.get("authorized_at"))
    auth_end = parse_ts(auth.get("expires_at"))
    basis_start = parse_ts(basis.get("authorized_at"))
    if not all((decided, entry, start, expiry, auth_start, auth_end, basis_start)):
        return False
    if (decided != parse_ts(_decision_ts(row)) or decided > run_started_at
            or basis_start != auth_start
            or not max(decided, start, auth_start) <= entry <= min(expiry, auth_end)):
        return False
    verification = row.get("execution_price_engine")
    if (not isinstance(verification, dict) or verification.get("verified") is not True
            or verification.get("status") != "VERIFIED"
            or verification.get("direction") != direction
            or parse_ts(verification.get("observed_at")) != entry):
        return False
    mode = plan.get("execution_mode")
    if mode == "market_now":
        price = verification.get("execution_price")
        if verification.get("mode") != "MARKET_NOW":
            return False
    elif mode == "limit_pullback":
        price = verification.get("target_price")
        if verification.get("mode") != "CANONICAL_LIVE_TARGET" or price != plan.get("target_price"):
            return False
    else:
        return False
    if price is None or price != row.get("entry_price"):
        return False
    try:
        try:
            from scripts import wes_decision_ledger as wes_ledger
        except ModuleNotFoundError:
            import wes_decision_ledger as wes_ledger
        wes_ledger.assert_pending_integrity(pending)
        wes_ledger.verify_ledger_payload(ledger)
    except (ImportError, ValueError, TypeError, RuntimeError):
        return False
    records = [record for record in ledger["records"]
               if record.get("decision_id") == pending["decision_id"]]
    return (len(records) == 1 and records[0].get("record_hash") == pending["ledger_record_hash"]
            and records[0].get("payload_hash") == pending["payload_hash"]
            and records[0].get("week_id") == week_id
            and records[0].get("instrument_id") == iid
            and records[0].get("payload") == wes_ledger.payload_from_pending(pending))


def _is_persisted_weekly_cb_position_reference(
    path: str, pointer: str, row: dict[str, Any], payload: Any,
    baseline_ref: str,
) -> bool:
    """A read-only CB audit can reference an already persisted live position.

    Do not exempt the audit file or its other nested events. Only the exact
    four-field, explicitly non-executable reference must match the canonical
    Weekly position in the baseline commit.
    """
    if (not re.fullmatch(r"data/investments/eurusd_cb_audit/weekly/[0-9a-f]{64}\.json", path)
            or pointer != "$.source_position_ref"
            or not isinstance(payload, dict)
            or payload.get("source_position_ref") != row
            or payload.get("mode") != "SHADOW"
            or payload.get("decision_mode") != "SHADOW"
            or payload.get("execution_authority") is not False
            or payload.get("event_exit_request_created") is not False
            or payload.get("executed_at") is not None
            or payload.get("execution_price_source") is not None
            or payload.get("instrument_id") != "eurusd"):
        return False
    week_id = payload.get("week_id")
    if not isinstance(week_id, str) or not re.fullmatch(r"\d{4}-W\d{2}", week_id):
        return False
    keys = {"entry_price", "entry_captured_at", "direction", "exit_price"}
    if set(row) != keys:
        return False
    weekly = _load_ref(f"data/investments/weekly/{week_id}.json", baseline_ref)
    if not isinstance(weekly, dict) or weekly.get("week_id") != week_id:
        return False
    matches = [
        item for item in weekly.get("instruments", [])
        if isinstance(item, dict) and item.get("instrument_id") == "eurusd"
        and all(item.get(key) == row[key] for key in keys)
        and _is_execution_event(item)
    ]
    return len(matches) == 1


def verify_file(path: str, baseline_ref: str, run_started_at: datetime) -> list[str]:
    current = _load_worktree(path)
    if not _path_is_canonical(path, current):
        return []
    before = _load_ref(path, baseline_ref)
    previous = _events(before)
    violations: list[str] = []
    baseline_ledger = None
    for identity, (pointer, row) in _events(current).items():
        if _is_eurusd_open_summary(path, pointer, row):
            continue
        if _is_persisted_weekly_cb_position_reference(path, pointer, row, current, baseline_ref):
            continue
        if identity in previous:
            continue
        entry_at = _entry_ts(row)
        decision_at = _decision_ts(row)
        if not entry_at:
            violations.append(
                f"{path} {pointer}: missing_execution_provenance: "
                "new LIVE execution event has no timestamp"
            )
            continue
        persisted_decision = False
        decided = parse_ts(decision_at)
        if (path.startswith("data/investments/weekly/") and decided is not None
                and decided < run_started_at):
            if baseline_ledger is None:
                baseline_ledger = _load_ref("data/investments/wes_decision_ledger.json", baseline_ref)
            persisted_decision = _wes_persisted_frozen_decision(
                path, pointer, row, before, baseline_ledger, run_started_at,
            )
        try:
            assert_live_fill(
                entry_at=entry_at,
                decision_at=decision_at,
                run_started_at=run_started_at,
                fill_persisted_before_run=False,
                decision_persisted_before_run=persisted_decision,
                mode="LIVE",
                max_market_data_lag=MAX_LIVE_MARKET_DATA_LAG,
            )
        except RetroactiveExecutionError as exc:
            violations.append(f"{path} {pointer}: {exc}")
    return violations


def verify_shadow_isolation(paths: Iterable[str]) -> list[str]:
    violations: list[str] = []
    for path in paths:
        if not _path_is_non_live(path):
            continue
        payload = _load_worktree(path)
        if not isinstance(payload, dict):
            continue
        mode = str(payload.get("mode") or payload.get("execution_mode") or "").upper()
        if mode in {"LIVE", "PRODUCTION", "PAPER_LIVE"}:
            violations.append(f"{path}: shadow/replay artifact declares executable mode={mode}")
        if payload.get("execution_enabled") is True or payload.get("broker_execution_enabled") is True:
            violations.append(f"{path}: shadow/replay artifact enables execution")
    return violations


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-ref", default="HEAD")
    parser.add_argument("--run-start", default=os.getenv("NO_RETROACTIVE_RUN_STARTED_AT"))
    parser.add_argument("--paths", nargs="*")
    args = parser.parse_args()
    run_started_at = parse_ts(args.run_start) if args.run_start else datetime.now(UTC)
    if run_started_at is None:
        print("NO RETROACTIVE EXECUTION: invalid --run-start", file=sys.stderr)
        return 2
    paths = args.paths or _changed_json(args.baseline_ref)
    violations: list[str] = []
    for path in paths:
        if path.endswith(".json") and (ROOT / path).exists():
            violations.extend(verify_file(path, args.baseline_ref, run_started_at))
    violations.extend(verify_shadow_isolation(paths))
    if violations:
        print("NO RETROACTIVE EXECUTION: BLOCKED", file=sys.stderr)
        for item in violations:
            print(f" - {item}", file=sys.stderr)
        return 1
    print(f"NO RETROACTIVE EXECUTION: PASS ({len(paths)} changed data JSON files checked)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
