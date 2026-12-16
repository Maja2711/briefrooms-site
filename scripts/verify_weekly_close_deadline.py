#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fail closed when a governed weekly position reaches its effective deadline.

Normal weekly legs use the saved Friday close. A qualified WES replacement that
follows a Monday/Tuesday close may carry over the weekend and uses a validated
seven-calendar-day deadline measured from its actual replacement entry. This
verifier is independent from rendering and scans the same recovery window as
the settlement engine. A placeholder exit value is never treated as a close.
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from zoneinfo import ZoneInfo


TZ = ZoneInfo("Europe/Warsaw")
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WEEKLY_DIR = ROOT / "data" / "investments" / "weekly"
SCAN_LIMIT = 8
DIRECTIONAL = {"long", "short"}
OPEN_STATUSES = {
    "open",
    "opened",
    "planned",
    "pending",
    "in_progress",
    "week_in_progress",
    "w_trakcie",
}
ROLLING_POLICY = "early_close_reentry_7_calendar_days"
CONTINUOUS_POLICY = "wes_continuous_7_calendar_days"
EARLY_CLOSE_WEEKDAYS = {0, 1, 2, 3, 4}
ROLLING_SECONDS = 7 * 24 * 60 * 60


def finite_number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def parse_dt(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TZ)
    return parsed.astimezone(TZ)


def week_id_for(now: datetime) -> str:
    local = now.astimezone(TZ)
    iso = local.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def deadline_from_week_id(week_id: str) -> Optional[datetime]:
    try:
        year_text, week_text = week_id.split("-W", 1)
        friday = datetime.fromisocalendar(int(year_text), int(week_text), 5)
    except (TypeError, ValueError):
        return None
    return friday.replace(hour=22, minute=0, second=0, microsecond=0, tzinfo=TZ)


def saved_deadline(week: Dict[str, Any]) -> Optional[datetime]:
    explicit = parse_dt((week.get("market_window") or {}).get("exit_target_local"))
    if explicit is not None:
        return explicit
    return deadline_from_week_id(str(week.get("week_id") or ""))


def rolling_deadline(item: Dict[str, Any]) -> Optional[datetime]:
    """Validate the real seven-day deadline and exact WES authorization."""
    if item.get("wes_weekend_carry_allowed") is not True:
        return None
    policy = str(item.get("wes_holding_policy") or "")
    entry_at = parse_dt(item.get("entry_captured_at"))
    deadline = parse_dt(item.get("wes_holding_deadline_local"))
    if entry_at is None or deadline is None:
        return None
    expected = entry_at + timedelta(days=7)
    if abs((deadline - expected).total_seconds()) > 300:
        return None
    if abs((deadline - entry_at).total_seconds() - ROLLING_SECONDS) > 3600:
        return None
    if policy == CONTINUOUS_POLICY:
        if item.get("wes_continuous_entry_qualified") is not True or not item.get("entry_decision_id"):
            return None
        auth = item.get("wes_entry_authorization") if isinstance(item.get("wes_entry_authorization"), dict) else {}
        candidate = auth.get("candidate") if isinstance(auth.get("candidate"), dict) else {}
        authorized = parse_dt(auth.get("authorized_at"))
        expires = parse_dt(auth.get("expires_at"))
        if (auth.get("holding_policy") != CONTINUOUS_POLICY
            or candidate.get("direction") != item.get("direction")
            or authorized is None or expires is None
            or not authorized <= entry_at <= expires + timedelta(minutes=5)):
            return None
        return deadline
    if policy != ROLLING_POLICY or item.get("wes_early_reentry_qualified") is not True:
        return None
    source_exit = parse_dt(item.get("wes_early_reentry_source_exit_at"))
    if source_exit is None or source_exit.weekday() not in EARLY_CLOSE_WEEKDAYS or source_exit >= entry_at:
        return None
    return deadline

def active_rolling_item(item: Any) -> bool:
    return (isinstance(item, dict) and item.get("direction") in DIRECTIONAL
            and finite_number(item.get("entry_price")) is not None
            and item.get("exit_price") is None and rolling_deadline(item) is not None)


def active_and_recent_paths(weekly_dir: Path, pattern: str = "*.json") -> List[Path]:
    """Keep the old eight-week recovery scope plus genuine older WES carries.

    Never turn arbitrary historic unqualified rows into live risk positions.
    """
    paths = sorted(weekly_dir.glob(pattern))
    older = []
    for path in paths[:-SCAN_LIMIT]:
        try:
            week = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(week, dict) and any(active_rolling_item(row) for row in week.get("instruments", [])):
            older.append(path)
    return older + paths[-SCAN_LIMIT:]


def effective_deadline(week: Dict[str, Any], item: Dict[str, Any]) -> Optional[datetime]:
    return rolling_deadline(item) or saved_deadline(week)


# The original entry+7d timestamp remains frozen; this receipt is separate
# from the entry authorization, risk geometry and historical settlement.
HOLD_REVIEW_POLICY = "WES_CONVICTION_HOLD_V1"


def matching_holding_review(item: Dict[str, Any], deadline: datetime) -> Optional[Dict[str, Any]]:
    review = item.get("wes_holding_review")
    if not isinstance(review, dict) or review.get("policy") != HOLD_REVIEW_POLICY:
        return None
    if any(review.get(k) != item.get(k) for k in ("instrument_id", "position_id", "entry_captured_at", "direction")):
        return None
    checked = parse_dt(review.get("reviewed_at"))
    if checked is None or checked < deadline:
        return None
    if review.get("decision") == "HOLD":
        until = parse_dt(review.get("next_review_at"))
        if until != checked + timedelta(days=1):
            return None
        gate = review.get("strength_gate") or {}
        raw = finite_number(review.get("raw_score"))
        utility = finite_number(review.get("utility"))
        required_raw = finite_number(gate.get("required_raw"))
        required_utility = finite_number(gate.get("required_utility"))
        if (review.get("champion_confirmed") is not True or review.get("fresh_evidence") is not True
                or review.get("selected_direction") != item.get("direction")
                or gate.get("eligible") is not True or not {"daily", "weekly"}.issubset(review.get("confirmation_sources") or [])
                or raw is None or utility is None or required_raw is None or required_utility is None
                or abs(raw) < required_raw or utility < required_utility):
            return None
    elif review.get("decision") not in {"EXIT_PENDING", "DATA_PENDING"}:
        return None
    return review


def holding_review_satisfies(item: Dict[str, Any], deadline: datetime, now: datetime) -> bool:
    review = matching_holding_review(item, deadline)
    if review is None:
        return False
    checked = parse_dt(review.get("reviewed_at"))
    if checked is None or checked > now:
        return False
    if review["decision"] == "HOLD":
        return now < parse_dt(review.get("next_review_at"))
    # A blocked review is not a renewed thesis. Its fresh retry receipt proves
    # the runtime is awake while hard SL/TP remain in force.
    attempted = parse_dt(review.get("last_attempt_at"))
    return attempted is not None and checked <= attempted <= now and now - attempted <= timedelta(hours=1)


def pending_direction(item: Dict[str, Any]) -> Optional[str]:
    pending = item.get("pending_entry_decision")
    if not isinstance(pending, dict):
        return None
    decision = pending.get("decision")
    if not isinstance(decision, dict):
        return None
    direction = str(decision.get("direction") or "").lower()
    return direction if direction in DIRECTIONAL else None


def lifecycle_errors(week: Dict[str, Any], now: datetime, *, allow_due_wes_review: bool = False) -> List[str]:
    week_id = str(week.get("week_id") or "unknown-week")
    default_deadline = saved_deadline(week)
    if default_deadline is None:
        return [f"{week_id}: missing or invalid Friday 22:00 close deadline"]

    local_now = now.astimezone(TZ)
    errors: List[str] = []
    for item in week.get("instruments") or []:
        if not isinstance(item, dict):
            if local_now >= default_deadline:
                errors.append(f"{week_id}: malformed instrument row")
            continue
        instrument_id = str(item.get("instrument_id") or "unknown-instrument")
        prefix = f"{week_id}/{instrument_id}"
        deadline = effective_deadline(week, item)
        if deadline is None:
            errors.append(f"{prefix}: missing effective close deadline")
            continue

        exit_price = finite_number(item.get("exit_price"))
        if exit_price is not None and parse_dt(item.get("exit_captured_at")) is None:
            errors.append(f"{prefix}: numeric exit has no valid capture timestamp")

        if local_now < deadline:
            continue

        direction = str(item.get("direction") or "").lower()
        entry = finite_number(item.get("entry_price"))
        status = str(item.get("trade_status") or "").strip().lower().replace(" ", "_")
        exposure_status = (
            str(item.get("continuous_exposure_status") or "")
            .strip()
            .lower()
            .replace(" ", "_")
        )
        risk_status = (
            str(item.get("risk_status") or "")
            .strip()
            .lower()
            .replace(" ", "_")
        )

        if direction in DIRECTIONAL and entry is not None and exit_price is None and rolling_deadline(item) is not None:
            # Never impede the independent hard-risk writer because a different
            # instrument is due for the governed conviction review.
            if allow_due_wes_review or holding_review_satisfies(item, deadline, local_now):
                if pending_direction(item) is not None:
                    errors.append(f"{prefix}: open WES leg has a pending directional entry")
                continue
        if direction in DIRECTIONAL and entry is not None and exit_price is None:
            errors.append(f"{prefix}: directional position has no numeric exit after {deadline.isoformat()}")
        if pending_direction(item) is not None:
            errors.append(f"{prefix}: pending directional entry remains after the close deadline")
        if status in OPEN_STATUSES:
            errors.append(f"{prefix}: trade_status remains {status!r} after the close deadline")
        if item.get("continuous_exposure_active") is True:
            errors.append(f"{prefix}: continuous_exposure_active remains true after the close deadline")
        if exposure_status in OPEN_STATUSES:
            errors.append(
                f"{prefix}: continuous_exposure_status remains {exposure_status!r} after the close deadline"
            )
        if risk_status == "open" or risk_status.startswith("open_"):
            errors.append(f"{prefix}: risk_status remains {risk_status!r} after the close deadline")

    return errors


def load_weeks(paths: Iterable[Path]) -> List[Dict[str, Any]]:
    weeks: List[Dict[str, Any]] = []
    for path in paths:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            weeks.append({"week_id": path.stem, "_load_error": str(exc)})
            continue
        if isinstance(value, dict):
            weeks.append(value)
        else:
            weeks.append({"week_id": path.stem, "_load_error": "root is not an object"})
    return weeks


def verify_directory(weekly_dir: Path, now: datetime, *, allow_due_wes_review: bool = False) -> List[str]:
    paths = sorted(weekly_dir.glob("*.json"))
    current_week_id = week_id_for(now)
    current_path = weekly_dir / f"{current_week_id}.json"
    current_deadline = deadline_from_week_id(current_week_id)
    errors: List[str] = []

    if current_deadline is not None and now.astimezone(TZ) >= current_deadline and not current_path.exists():
        errors.append(f"{current_week_id}: current weekly ledger is missing after the close deadline")

    for index, week in enumerate(load_weeks(paths)):
        if index < len(paths) - SCAN_LIMIT:
            # Older closed history is immutable; only active rows need review.
            week = {**week, "instruments": [r for r in week.get("instruments", []) if active_rolling_item(r)]}
            if not week["instruments"]:
                continue
        if week.get("_load_error"):
            errors.append(f"{week.get('week_id')}: unreadable weekly ledger: {week['_load_error']}")
            continue
        errors.extend(lifecycle_errors(week, now, allow_due_wes_review=allow_due_wes_review))
    return errors


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--weekly-dir", type=Path, default=DEFAULT_WEEKLY_DIR)
    parser.add_argument("--allow-due-wes-review", action="store_true", help="Risk-only writer: allow due WES reviews, never suppress legacy errors")
    parser.add_argument("--now", help="ISO timestamp used by deterministic tests")
    args = parser.parse_args()

    now = parse_dt(args.now) if args.now else datetime.now(TZ)
    if now is None:
        raise SystemExit("--now must be a valid ISO timestamp")

    errors = verify_directory(args.weekly_dir, now, allow_due_wes_review=args.allow_due_wes_review)
    if errors:
        raise SystemExit("\n".join(dict.fromkeys(errors)))
    print("Weekly close deadline invariant passed.")


if __name__ == "__main__":
    main()
