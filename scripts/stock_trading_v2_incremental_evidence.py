#!/usr/bin/env python3
"""Run the Stock Trading v2 evidence stages on the inputs they can still use.

The admission ledger, cohort freezer and verifiers read every immutable record
on every run. Each record embeds its full decision context, so that cost grew
past the discovery job's time limit and finished US scans were never saved.

This module owns no rules. It selects inputs, links them into a temporary root
and calls the existing functions unchanged (their source is fingerprinted by
registered experiments). Selection is conservative: an input is left out only
when the called function could not act on it.

* admission: an event whose deterministic formal observation already exists is
  skipped by ``freeze_all``; every other event and observation is supplied.
* cohorts: only ADMISSION frames written by the current production code can
  authorise a member, so only their events (and existing members') are supplied.
  Every later frame is supplied too, because any frame can prove that an
  outcome was already known.
* verify: history must be byte-identical to HEAD; new records get the full
  validators. This cannot find an invalid record already in HEAD, so discovery
  cycles outside market hours also run both full-history verifiers.

Known limit: when many frames match the current production code, the unchanged
``native_cash_admission_events`` costs about a second per frame and trial. The
workflow bounds that step separately, so it cannot delay market data.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from scripts import stock_trading_portfolio as portfolio
from scripts import stock_trading_v2_admission_ledger as ledger
from scripts import stock_trading_v2_contracts as contracts
from scripts import stock_trading_v2_exact_challenger_eval as evaluator
from scripts import stock_trading_v2_exact_replay as exact
from scripts import stock_trading_v2_experience_store as experience
from scripts import stock_trading_v2_production_replay as production_replay

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/investments"
COLLECTING = "COLLECTING_FRESH_HOLDOUT"


def formal_observation_id(event_id: str) -> str:
    """Identity enforced by ``ledger.validate_observation`` for formal rows."""
    raw = {"source_event_id": event_id, "contract": ledger.FORMAL_SCHEMA_VERSION}
    return "stadv2-" + contracts.payload_sha256(raw)[:24]


def _files(root: Path) -> list[Path]:
    return sorted(root.rglob("*.json")) if root.exists() else []


def _index(root: Path) -> dict[str, Path]:
    """Map record id to file. Both stores name files by immutable record id."""
    index: dict[str, Path] = {}
    for path in _files(root):
        if path.stem in index:
            raise contracts.ContractError(f"duplicate immutable record id: {path.stem}")
        index[path.stem] = path
    return index


def _link(paths: Iterable[Path], source: Path, target: Path) -> int:
    target.mkdir(parents=True, exist_ok=True)
    count = 0
    for path in paths:
        link = target / path.relative_to(source)
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(path.resolve())
        count += 1
    return count


def _stage_admission_root(stage: Path, admission_root: Path, paths: Iterable[Path]) -> Path:
    """Stage observations beside the real epoch and retrospective stores."""
    staged = stage / admission_root.name
    _link(paths, admission_root, staged)
    for suffix in ("_epochs", "_retrospective"):
        sibling = admission_root.parent / (admission_root.name + suffix)
        sibling.mkdir(parents=True, exist_ok=True)
        (stage / sibling.name).symlink_to(sibling.resolve(), target_is_directory=True)
    return staged


def _collect_new(staged: Path, target: Path) -> int:
    """Publish newly written records; never replace an existing one."""
    written = 0
    for path in _files(staged):
        if path.is_symlink():
            continue
        final = target / path.relative_to(staged)
        final.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=final.parent, delete=False) as handle:
            temp = Path(handle.name)
        try:
            shutil.copyfile(path, temp)
            temp.chmod(0o644)
            os.link(temp, final)  # FileExistsError is a real immutability conflict.
        finally:
            temp.unlink(missing_ok=True)
        written += 1
    return written


def freeze_admission(*, experience_root: Path, admission_root: Path, policy_path: Path,
                     now: str | None = None) -> dict[str, Any]:
    events, observations = _index(experience_root), _index(admission_root)
    formal = {formal_observation_id(event_id): event_id for event_id in events}
    frozen = {formal[name] for name in observations if name in formal}
    with tempfile.TemporaryDirectory(prefix="stv2-admission-") as raw:
        stage = Path(raw)
        staged_events = stage / "experience"
        _link((path for key, path in events.items() if key not in frozen), experience_root, staged_events)
        staged = _stage_admission_root(
            stage, admission_root, (path for key, path in observations.items() if key not in formal))
        report = ledger.freeze_all(experience_root=staged_events, admission_root=staged,
                                   policy_path=policy_path, now=now)
        collected = _collect_new(staged, admission_root)
    if collected != report["observations_written"]:
        raise contracts.ContractError("staged admission count differs from published records")
    return {**report, "events_total": len(events), "events_already_frozen": len(frozen)}


def _collecting(challenger_root: Path, output_root: Path) -> list[dict[str, Any]]:
    """Challengers ``evaluator.run`` still enrolls; closed verdicts are skipped there."""
    rows = []
    for path in sorted(challenger_root.glob("*.json")) if challenger_root.exists() else []:
        challenger = json.loads(path.read_text(encoding="utf-8"))
        if (challenger.get("exact_replay") or {}).get("adapter") != "cash_edge_v2":
            continue
        verdict = output_root / path.name
        if verdict.exists() and json.loads(verdict.read_text(encoding="utf-8")).get("state") != COLLECTING:
            continue
        rows.append(challenger)
    return rows


def _frame_date(path: Path) -> date | None:
    try:
        return date.fromisoformat(path.parent.name)
    except ValueError:
        return None


def freeze_cohorts(*, challenger_root: Path, experience_root: Path, admission_root: Path, outcome_root: Path,
                   output_root: Path, replay_frame_root: Path, trial_receipts: Mapping[str, Any] | None,
                   now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    challengers = _collecting(challenger_root, output_root)
    # native_cash_admission_events rejects a frame bound to other production
    # code or another Champion policy, and freezing ignores decisions made
    # before the trial started. Such frames cannot authorise a member.
    code = production_replay.production_code_sha256().encode("ascii")
    policies = {str(evaluator._exact_candidate(row)["champion_policy_sha256"]).encode("ascii") for row in challengers}
    starts = [exact.parse_dt(row["validation_start_at"]).date() for row in challengers]
    first_day = min(starts, default=now.date()) - timedelta(days=1)
    frame_paths = [path for path in _files(replay_frame_root) if (_frame_date(path) or first_day) >= first_day]
    usable = []
    for path in frame_paths if challengers else []:
        body = path.read_bytes()
        if code in body and any(policy in body for policy in policies):
            usable.append(path)
    frames = [json.loads(path.read_text(encoding="utf-8")) for path in usable]

    needed: set[str] = set()
    decisions: list[datetime] = []
    for challenger in challengers:
        members = _files(output_root / ".cohorts" / str(challenger["challenger_id"]) / "members")
        needed.update(str(json.loads(path.read_text(encoding="utf-8")).get("source_event_id")) for path in members)
        if members and challenger["protocol"]["schema_version"] == exact.CONTINUOUS_PROTOCOL:
            continue  # Its single anchor is already frozen.
        native = exact.native_cash_admission_events(evaluator._exact_candidate(challenger), frames, as_of=now)
        needed.update(native)
        decisions.extend(exact.parse_dt(row["decision_at"]) for row in native.values())
    del frames

    selected = set(usable)
    if decisions:
        # Episode completion is read from every later frame, whatever its code.
        first = min(decisions).date() - timedelta(days=1)
        selected.update(path for path in frame_paths if (_frame_date(path) or first) >= first)
    events = {key: path for key, path in _index(experience_root).items() if key in needed}
    wanted = {formal_observation_id(key) for key in needed}
    observations = {key: path for key, path in _index(admission_root).items() if key in wanted}
    with tempfile.TemporaryDirectory(prefix="stv2-cohorts-") as raw:
        stage = Path(raw)
        _link(events.values(), experience_root, stage / "experience")
        _link(observations.values(), admission_root, stage / "admission")
        _link(sorted(selected), replay_frame_root, stage / "frames")
        report = evaluator.run(
            challenger_root=challenger_root, experience_root=stage / "experience",
            admission_root=stage / "admission", outcome_root=outcome_root, output_root=output_root,
            replay_frame_root=stage / "frames", trial_receipts=trial_receipts, now=now,
            freeze_cohorts_only=True)
    return {**report, "collecting_challengers": len(challengers), "frames_since_trial_start": len(frame_paths),
            "frames_usable": len(usable), "events_supplied": len(events)}


def _git_paths(repo: Path, command: str, *args: str) -> list[str]:
    done = subprocess.run(["git", "-C", str(repo), command, "-z", *args], check=True, capture_output=True, text=True)
    return [row for row in done.stdout.split("\0") if row]


def verify_new(*, repo: Path, experience_root: Path, admission_root: Path) -> dict[str, Any]:
    stores = [experience_root, admission_root] + [
        admission_root.parent / (admission_root.name + suffix) for suffix in ("_epochs", "_retrospective")]
    specs = [str(path.resolve().relative_to(repo.resolve())) for path in stores]
    changed = _git_paths(repo, "diff", "--name-only", "--no-renames", "--diff-filter=a", "HEAD", "--", *specs)
    if changed:
        raise contracts.ContractError(f"immutable history changed: {changed[:5]}")
    # Ignored files are listed too: they would silently miss the commit.
    added = _git_paths(repo, "diff", "--name-only", "--no-renames", "--diff-filter=A", "HEAD", "--", *specs)
    added += _git_paths(repo, "ls-files", "--others", "--", *specs)
    new = {(repo / row).resolve() for row in added}
    with tempfile.TemporaryDirectory(prefix="stv2-verify-") as raw:
        stage = Path(raw)
        new_events = [path for path in _index(experience_root).values() if path.resolve() in new]
        new_rows = [path for path in _index(admission_root).values() if path.resolve() in new]
        _link(new_events, experience_root, stage / "experience")
        staged = _stage_admission_root(stage, admission_root, new_rows)
        event_report = experience.verify_store(stage / "experience")
        admission_report = ledger.verify(staged)
    return {"schema_version": "stock-trading-v2-incremental-verification-v1", "ok": True,
            "history_unchanged": True, "new_events_verified": event_report["event_count"],
            "new_admissions_verified": admission_report["count"], "production_decision_influence": False}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", choices=["admission", "cohorts", "verify"])
    parser.add_argument("--experience-root", type=Path, default=experience.DEFAULT_STORE_ROOT)
    parser.add_argument("--admission-root", type=Path, default=ledger.DEFAULT_ROOT)
    parser.add_argument("--policy", type=Path, default=portfolio.POLICY_PATH)
    parser.add_argument("--challengers", type=Path, default=DATA / "stock_trading_v2_challengers")
    parser.add_argument("--outcome-root", type=Path, default=DATA / "stock_trading_v2_outcomes")
    parser.add_argument("--output-root", type=Path, default=DATA / "stock_trading_v2_challenger_evaluations")
    parser.add_argument("--replay-frame-root", type=Path, default=DATA / "stock_trading_v2_production_replay_frames")
    parser.add_argument("--trial-receipts", type=Path)
    args = parser.parse_args()
    if args.stage == "admission":
        result = freeze_admission(experience_root=args.experience_root, admission_root=args.admission_root,
                                  policy_path=args.policy)
    elif args.stage == "cohorts":
        receipts = json.loads(args.trial_receipts.read_text(encoding="utf-8")) if args.trial_receipts else None
        result = freeze_cohorts(challenger_root=args.challengers, experience_root=args.experience_root,
                                admission_root=args.admission_root, outcome_root=args.outcome_root,
                                output_root=args.output_root, replay_frame_root=args.replay_frame_root,
                                trial_receipts=receipts)
    else:
        result = verify_new(repo=ROOT, experience_root=args.experience_root, admission_root=args.admission_root)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
