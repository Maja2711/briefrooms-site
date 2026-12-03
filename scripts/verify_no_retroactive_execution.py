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
import math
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


def _verified_preexisting_wes_decision(
    path: str, pointer: str, row: dict[str, Any], before: Any,
    baseline_ref: str, run_started_at: datetime,
) -> bool:
    """Recognize only a previously committed, still-valid sealed Weekly plan.

    All other events keep the original fail-closed clock handling. Never trust
    a current-run flag or a timestamp alone as proof of a persisted decision.
    """
    match = re.fullmatch(r"data/investments/weekly/(\d{4}-W\d{2})\.json", path)
    if not match or not re.fullmatch(r"\$\.instruments\[\d+\]", pointer):
        return False
    if not isinstance(before, dict) or before.get("week_id") != match[1]:
        return False
    iid = row.get("instrument_id")
    if iid not in {"eurusd", "btcusd", "sp500_futures"}:
        return False
    prior = [x for x in before.get("instruments", []) if isinstance(x, dict) and x.get("instrument_id") == iid]
    if len(prior) != 1 or prior[0].get("entry_price") is not None:
        return False
    pending = prior[0].get("pending_entry_decision")
    auth = prior[0].get("wes_entry_authorization")
    if not isinstance(pending, dict) or not isinstance(auth, dict):
        return False
    decision = pending.get("decision")
    plan = pending.get("entry_price_plan")
    epe = row.get("execution_price_engine")
    if not all(isinstance(x, dict) for x in (decision, plan, epe)):
        return False
    policy = decision.get("weekly_paper_participation") or {}
    admission = decision.get("directional_admission") or {}
    auth_admission = (auth.get("candidate") or {}).get("directional_admission") or {}
    if not (policy.get("policy") == "WEEKLY_PAPER_PARTICIPATION_V1" and policy.get("paper_only") is True
            and admission.get("version") == "WEEKLY_PAPER_PARTICIPATION_V1" and admission.get("passed") is True
            and decision.get("execution_authority") == "champion_execution"
            and auth.get("directional_admission_passed") is True
            and auth_admission.get("version") == "WEEKLY_PAPER_PARTICIPATION_V1"
            and auth_admission.get("passed") is True):
        return False
    if not (row.get("direction") in {"long", "short"}
            and row.get("direction") == decision.get("direction") == plan.get("direction")
            == (auth.get("candidate") or {}).get("direction") == epe.get("direction")
            and decision.get("strategy_id") and decision.get("strategy_id") == (auth.get("candidate") or {}).get("strategy_id")
            and plan.get("instrument_id") == iid and row.get("entry_price_plan_frozen") == plan
            and epe.get("verified") is True and epe.get("status") == "VERIFIED"):
        return False
    entry, decided, start, expires, authorized, auth_expires, observed = map(parse_ts, (
        _entry_ts(row), pending.get("decided_at"), plan.get("entry_not_before"), plan.get("expires_at"),
        auth.get("authorized_at"), auth.get("expires_at"), epe.get("observed_at")))
    if not all((entry, decided, start, expires, authorized, auth_expires, observed)):
        return False
    if not (decided < run_started_at and decided == parse_ts(_decision_ts(row))
            and entry == observed and max(start, decided, authorized) <= entry <= min(expires, auth_expires)):
        return False
    checked = parse_ts(epe.get("checked_at"))
    if not checked or checked < max(entry, run_started_at):
        return False
    if epe.get("bar_open_at") and (parse_ts(epe["bar_open_at"]) is None
            or parse_ts(epe["bar_open_at"]) < max(start, decided, authorized)):
        return False
    try:
        price = float(row["entry_price"])
        if not math.isfinite(price) or price <= 0:
            return False
        if plan.get("execution_mode") == "market_now":
            if epe.get("mode") != "MARKET_NOW" or float(epe["execution_price"]) != price:
                return False
        elif plan.get("execution_mode") == "limit_pullback":
            if epe.get("mode") != "CANONICAL_LIVE_TARGET" or float(epe["target_price"]) != price or float(plan["target_price"]) != price:
                return False
        else:
            return False
    except (TypeError, ValueError, KeyError):
        return False
    keys = (("entry_decision_id", "decision_id"), ("entry_decision_payload_hash", "payload_hash"),
            ("entry_decision_ledger_record_hash", "ledger_record_hash"))
    if not all(pending.get(old) and row.get(new) == pending[old] for new, old in keys):
        return False
    # Both the pending row and its immutable hash-chain record must be present
    # in the *baseline Git commit*, not merely in the current worktree.
    try:
        try:
            from scripts import wes_decision_ledger as ledger
        except ModuleNotFoundError:
            import wes_decision_ledger as ledger
        baseline_ledger = _load_ref("data/investments/wes_decision_ledger.json", baseline_ref)
        if not isinstance(baseline_ledger, dict):
            return False
        ledger.verify_ledger_payload(baseline_ledger)
        ledger.assert_pending_integrity(pending)
        records = [x for x in baseline_ledger["records"] if x.get("decision_id") == pending["decision_id"]]
        if len(records) != 1:
            return False
        record = records[0]
        return (record.get("week_id") == match[1] and record.get("instrument_id") == iid
                and record.get("decided_at") == pending.get("decided_at")
                and record.get("payload_hash") == pending["payload_hash"]
                and record.get("record_hash") == pending["ledger_record_hash"]
                and record.get("payload") == ledger.payload_from_pending(pending))
    except (ValueError, TypeError, KeyError, RuntimeError):
        return False


def verify_file(path: str, baseline_ref: str, run_started_at: datetime) -> list[str]:
    current = _load_worktree(path)
    if not _path_is_canonical(path, current):
        return []
    before = _load_ref(path, baseline_ref)
    previous = _events(before)
    violations: list[str] = []
    for identity, (pointer, row) in _events(current).items():
        if _is_eurusd_open_summary(path, pointer, row):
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
        try:
            assert_live_fill(
                entry_at=entry_at,
                decision_at=decision_at,
                run_started_at=run_started_at,
                fill_persisted_before_run=False,
                decision_persisted_before_run=_verified_preexisting_wes_decision(
                    path, pointer, row, before, baseline_ref, run_started_at),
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
