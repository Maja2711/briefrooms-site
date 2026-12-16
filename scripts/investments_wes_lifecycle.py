#!/usr/bin/env python3
"""WES continuous paper holding, day-seven conviction review and governed re-entry.

New positions have a frozen entry+7d first review only with authentic WES
authorization. Legacy positions preserve their original Friday deadline;
legacy early-close replacements preserve their previously authorized carry.
Freshly qualified same-week replacement is possible Monday through Friday,
but never after an unreviewed material event or without current EPE proof.
Independent risk SL/TP monitoring follows positions across ISO weeks.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import investments_weekly as legacy
import investments_weekly_v2 as v2
import investments_weekly_v4 as v4
import investments_weekly_v5 as v5
import investments_wes as wes
import investments_weekly_v3 as v3
import investments_weekly_ma_structure as ma_structure
import eurusd_h1_bollinger_snapback as snapback
import verify_weekly_close_deadline as holding_guard
import audit_intraday_risk_exits as hard_risk

ROOT = Path(__file__).resolve().parents[1]
WEEKLY_DIR = ROOT / "data" / "investments" / "weekly"
HOLDING_DAYS = 7
EARLY_CLOSE_WEEKDAYS = {0, 1, 2, 3, 4}  # Freshly authorized same-week replacement.
HOLDING_POLICY = "early_close_reentry_7_calendar_days"
CONTINUOUS_HOLDING_POLICY = "wes_continuous_7_calendar_days"
AUTHORIZATION_TYPE = "early_close_reentry"
_BASE_LOCK_REENTRY = v5.lock_reentry

sf = v2.sf
parse_dt = v2.parse_dt


def _material_event_exit(item: Dict[str, Any]) -> bool:
    reason = str(item.get("exit_reason") or "")
    status = str(item.get("risk_status") or "")
    return reason.startswith("event_review_") or status == "closed_by_material_event_review"


def early_close_reentry_candidate(item: Dict[str, Any], week: Dict[str, Any], now: datetime) -> bool:
    """Return True for a same-week close eligible for renewed WES admission."""
    if sf(item.get("entry_price")) is None or sf(item.get("exit_price")) is None:
        return False
    if _material_event_exit(item) or str(item.get("exit_reason") or "").startswith("wes_holding_review_"):
        return False
    exit_at = parse_dt(item.get("exit_captured_at"))
    if exit_at is None or exit_at.weekday() not in EARLY_CLOSE_WEEKDAYS:
        return False
    week_id = str(week.get("week_id") or "")
    if week_id and legacy.week_id_from_date(exit_at) != week_id:
        return False
    local_now = now.astimezone(v2.TZ) if now.tzinfo else now.replace(tzinfo=v2.TZ)
    if local_now.weekday() > 4:
        return False
    return True


def early_reentry_trigger_profile(now: datetime) -> Dict[str, Any]:
    """Full-horizon trigger profile for an early-close replacement.

    The replacement can live for seven days, therefore Friday is not treated as
    a short-horizon tactical trade and its TP is not compressed solely because
    the original weekly Friday deadline is near.
    """
    return {
        "allowed": now.weekday() <= 4,
        "raw": 48.0,
        "utility": 8.0,
        "confirmations": 2,
        "delta": 15.0,
        "profile": AUTHORIZATION_TYPE,
        "holding_horizon_days": HOLDING_DAYS,
    }


def _authorization(item: Dict[str, Any]) -> Dict[str, Any]:
    value = item.get("wes_entry_authorization")
    return value if isinstance(value, dict) else {}


def early_reentry_authorized(item: Dict[str, Any], now: datetime) -> bool:
    auth = _authorization(item)
    if str(auth.get("authorization_type") or "") != AUTHORIZATION_TYPE:
        return False
    expires = parse_dt(auth.get("expires_at"))
    if expires is None or now >= expires:
        return False
    candidate = auth.get("candidate") if isinstance(auth.get("candidate"), dict) else {}
    return str(candidate.get("direction") or "") in {"long", "short"}


def governed_lock_reentry(item: Dict[str, Any], week: Dict[str, Any], now: datetime) -> Tuple[bool, bool]:
    """Bypass the old same-week invalidation lock only after fresh WES authorization."""
    if item.get("wes_early_reentry_eligible") is True and early_reentry_authorized(item, now):
        changed = False
        lock = item.get("reentry_lock") if isinstance(item.get("reentry_lock"), dict) else {}
        if lock.get("active"):
            item["reentry_lock"] = {
                **lock,
                "active": False,
                "released_at": now.isoformat(timespec="seconds"),
                "release_reason": "fresh_wes_early_close_reentry_authorization",
            }
            changed = True
        pending = item.get("pending_entry_decision") if isinstance(item.get("pending_entry_decision"), dict) else {}
        plan = pending.get("entry_price_plan") if isinstance(pending.get("entry_price_plan"), dict) else {}
        desired_next = (
            "waiting_for_entry_target"
            if plan and not v5.entry_plan_expired(pending, now)
            else "wes_early_reentry_authorized"
        )
        if item.get("next_entry_status") != desired_next:
            item["next_entry_status"] = desired_next
            changed = True
        return False, changed
    return _BASE_LOCK_REENTRY(item, week, now)


def install_v5_hooks() -> None:
    if v5.lock_reentry is not governed_lock_reentry:
        v5.lock_reentry = governed_lock_reentry


def rolling_deadline(entry_at: datetime) -> datetime:
    return entry_at + timedelta(days=HOLDING_DAYS)


def valid_rolling_deadline(item: Dict[str, Any]) -> Optional[datetime]:
    """Return a rolling deadline only with valid immutable entry provenance."""
    if item.get("wes_weekend_carry_allowed") is not True:
        return None
    policy_name = str(item.get("wes_holding_policy") or "")
    entry_at = parse_dt(item.get("entry_captured_at"))
    deadline = parse_dt(item.get("wes_holding_deadline_local"))
    if entry_at is None or deadline is None:
        return None
    if abs((deadline - rolling_deadline(entry_at)).total_seconds()) > 300:
        return None
    if policy_name == CONTINUOUS_HOLDING_POLICY:
        if item.get("wes_continuous_entry_qualified") is not True or not item.get("entry_decision_id"):
            return None
        auth = _authorization(item)
        candidate = auth.get("candidate") if isinstance(auth.get("candidate"), dict) else {}
        authorized = parse_dt(auth.get("authorized_at"))
        expires = parse_dt(auth.get("expires_at"))
        if (auth.get("holding_policy") != CONTINUOUS_HOLDING_POLICY
            or candidate.get("direction") != item.get("direction")
            or authorized is None or expires is None
            or not authorized <= entry_at <= expires + timedelta(minutes=5)):
            return None
        return deadline
    if policy_name != HOLDING_POLICY or item.get("wes_early_reentry_qualified") is not True:
        return None
    source_exit = parse_dt(item.get("wes_early_reentry_source_exit_at"))
    if source_exit is None or source_exit.weekday() not in EARLY_CLOSE_WEEKDAYS or source_exit >= entry_at:
        return None
    return deadline

def position_deadline(week: Dict[str, Any], item: Dict[str, Any]) -> Optional[datetime]:
    rolling = valid_rolling_deadline(item)
    if rolling is not None:
        return rolling
    return parse_dt((week.get("market_window") or {}).get("exit_target_local"))


def apply_open_reentry_metadata(path: Optional[Path] = None) -> bool:
    """Freeze entry+7d only for new WES-authorized legs, never retrospectively."""
    path = path or v2.current_week_path()
    week = v4.read(path, {})
    if not week:
        return False
    changed = False
    for item in week.get("instruments") or []:
        if not isinstance(item, dict) or not v5.open_position(item):
            continue
        auth = _authorization(item)
        entry_at = parse_dt(item.get("entry_captured_at"))
        if entry_at is None:
            continue
        kind = str(auth.get("authorization_type") or "")
        if kind == AUTHORIZATION_TYPE:
            source_exit = parse_dt(item.get("wes_early_reentry_source_exit_at"))
            if source_exit is None or source_exit.weekday() not in EARLY_CLOSE_WEEKDAYS:
                continue
            deadline = rolling_deadline(entry_at)
            updates = {
                "wes_early_reentry_eligible": True,
                "wes_early_reentry_qualified": True,
                "wes_weekend_carry_allowed": True,
                "wes_holding_policy": HOLDING_POLICY,
                "wes_holding_deadline_local": deadline.isoformat(timespec="seconds"),
                "wes_status": "open_wes_early_reentry_position",
                "next_entry_status": "open",
            }
        elif auth.get("holding_policy") == CONTINUOUS_HOLDING_POLICY:
            candidate = auth.get("candidate") if isinstance(auth.get("candidate"), dict) else {}
            authorized = parse_dt(auth.get("authorized_at"))
            expires = parse_dt(auth.get("expires_at"))
            if (candidate.get("direction") != item.get("direction")
                or item.get("direction") not in {"long", "short"}
                or not item.get("entry_decision_id")
                or authorized is None or expires is None
                or not authorized <= entry_at <= expires + timedelta(minutes=5)):
                raise ValueError("invalid continuous WES authorization for executed position")
            deadline = rolling_deadline(entry_at)
            updates = {
                "wes_continuous_entry_qualified": True,
                "wes_weekend_carry_allowed": True,
                "wes_holding_policy": CONTINUOUS_HOLDING_POLICY,
                "wes_holding_deadline_local": deadline.isoformat(timespec="seconds"),
                "wes_status": "open_wes_continuous_position",
                "next_entry_status": "open",
            }
        else:
            continue
        for key, value in updates.items():
            if item.get(key) != value:
                item[key] = value
                changed = True
        plan = item.get("risk_plan") if isinstance(item.get("risk_plan"), dict) else {}
        if not wes.has_frozen_wes_risk_plan(plan):
            # Freeze the correct 7d SL/TP geometry in the SAME transaction
            # that grants weekend carry. Never wait for a later 15m postflight.
            frozen = wes.build_wes_plan(item, week, legacy.now_local(), wes.learning_stats())
            if frozen is None:
                raise RuntimeError("cannot grant WES continuous carry without a frozen SL/TP plan")
            desired = frozen
        else:
            # SL/TP are already frozen: changing the holding deadline must
            # NEVER reinterpret or regenerate them.
            desired = {**plan, "scheduled_exit": deadline.isoformat(timespec="seconds"),
                       "holding_policy": updates["wes_holding_policy"], "weekend_carry_allowed": True}
        if desired != plan:
            item["risk_plan"] = desired
            changed = True
    if changed:
        week.setdefault("wes", {}).update({
            "continuous_horizon_days": HOLDING_DAYS,
            "continuous_weekend_carry": True,
            "material_event_reentry": False,
        })
        v4.write(path, week)
    return changed

def review_eurusd_band_snapback_close(path: Path, now: datetime) -> bool:
    """Profit-only, prospective WES EURUSD early exit after closed H1 recross.

    The existing hard SL/TP audit must have been run *first*. This check uses
    a completed 5m close no older than 15m, H1 30/2.5 signal from the
    existing Yahoo market source, and actual positive post-cost P/L >=6pips.
    No backfilled fill, no stop/target movement, no BTC/SPX mutation.
    """
    week = v4.read(path, {})
    item = next((row for row in (week.get("instruments") or [])
                 if isinstance(row, dict) and row.get("instrument_id") == "eurusd"
                 and v5.open_position(row)), None)
    if item is None or now.tzinfo is None:
        return False
    entry_at = parse_dt(item.get("entry_captured_at"))
    entry = sf(item.get("entry_price"))
    plan = item.get("risk_plan") if isinstance(item.get("risk_plan"), dict) else {}
    sl = sf(plan.get("stop_loss_price"))
    tp = sf(plan.get("take_profit_price"))
    if entry_at is None or entry is None or sl is None or tp is None:
        return False
    side = str(item.get("direction") or "")
    try:
        frame = ma_structure.yf.download(
            ma_structure.SYMBOL, period="10d", interval="1h",
            progress=False, auto_adjust=False, prepost=True, threads=False)
        signal = ma_structure.h1_snapback_from_frame(frame, now)
    except (ValueError, TypeError, RuntimeError, KeyError, OSError):
        return False
    if not snapback.blocks_direction(signal, side):
        return False
    breach_at = parse_dt(signal.get("breach_h1"))
    signal_at = parse_dt(signal.get("last_closed_h1"))
    if breach_at is None or signal_at is None or entry_at > breach_at:
        return False

    # This is the established Weekly close-price interface, not a fabricated
    # fill at the first H1 overshoot or the previously frozen LIMIT target.
    mark = v3.last_completed_5m_bar(ma_structure.SYMBOL, now)
    if not isinstance(mark, dict):
        return False
    start = parse_dt(mark.get("timestamp"))
    px = sf(mark.get("price"))
    if start is None or px is None:
        return False
    bar_closed_at = start + timedelta(minutes=5)
    age = (now - bar_closed_at).total_seconds()
    if (bar_closed_at <= max(entry_at, signal_at)
            or age < 0 or age > 15 * 60):
        return False
    h1_close = sf(signal.get("last_h1_close"))
    if h1_close is None:
        return False
    # A post-H1 5m close must not already have retraced the rebound.
    if (side == "short" and px < h1_close - 0.0001
            or side == "long" and px > h1_close + 0.0001):
        return False
    profit = (entry - px if side == "short" else px - entry)
    risk = abs(sl - entry)
    if risk <= 0 or profit / risk < 0.20:
        return False
    policy = v4.read(v5.POLICY, {})
    p_row = next((r for r in v4.policy_instruments(policy)
                  if r.get("instrument_id") == "eurusd"), {})
    cost_pips = max(0.0, float(p_row.get("round_trip_cost") or 0.0))
    if (profit / snapback.PIP) - cost_pips < 6.0:
        return False

    # Re-read the canonical persisted row immediately before mutation,
    # preserving the single-writer risk/governance contract.
    week = v4.read(path, {})
    current = next((r for r in (week.get("instruments") or [])
                    if isinstance(r, dict) and r.get("instrument_id") == "eurusd"), None)
    if (current is None or not v5.open_position(current)
            or current.get("entry_captured_at") != item.get("entry_captured_at")
            or current.get("entry_price") != item.get("entry_price")
            or current.get("risk_plan") != item.get("risk_plan")):
        return False
    current.update(
        exit_price=px,
        exit_captured_at=bar_closed_at.isoformat(timespec="seconds"),
        exit_source=str(mark.get("source") or "") + ":completed_5m_close",
        exit_reason="wes_h1_bollinger_snapback_profit_exit",
        exit_execution_model="prospective_h1_signal_post_event_completed_5m",
        close_quality_status="verified_post_signal_5m_profit_exit",
        trade_status="closed",
        risk_status="closed_by_wes_h1_band_profit_review",
        h1_band_exit_evidence={
            "pattern": signal, "source": mark.get("source"),
            "completed_5m_at": bar_closed_at.isoformat(timespec="seconds"),
            "net_profit_after_policy_cost_pips": round(profit / snapback.PIP - cost_pips, 3),
            "profit_r": round(profit / risk, 4),
            "hard_stop_take_profit_prioritized": True,
            "no_retroactive_entry_or_exit": True,
        },
    )
    v2.set_result(current, px)
    v2.mark_exposure_closed(current)
    v5.wes_outbox.emit_weekly_event(str(week.get("week_id") or path.stem), current, "CLOSE")
    v4.write(path, week)
    return True


def review_open_positions_all(now: Optional[datetime] = None) -> bool:
    """Keep SL/TP monitoring active for rolling positions after their source week ends."""
    _ = now or legacy.now_local()
    changed = False
    for path in holding_guard.active_and_recent_paths(WEEKLY_DIR):
        week = v4.read(path, {})
        if not any(v5.open_position(item) for item in week.get("instruments", []) if isinstance(item, dict)):
            continue
        risk_closed = v2.review_open_positions(path)
        changed = risk_closed or changed
        # Never evaluate a discretionary band exit before hard-risk protection.
        changed = review_eurusd_band_snapback_close(path, _ or legacy.now_local()) or changed
    return changed


def _holding_evidence(item: Dict[str, Any], week: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    """Re-evaluate the *existing* thesis, using the existing Champion tournament.

    This is stricter than participation admission: no weak-edge extension and
    no assumed confirmation from the frozen entry decision. It cannot authorize
    an entry or change a risk plan.
    """
    iid = str(item.get("instrument_id") or "")
    policy = wes.read(wes.POLICY, {})
    method = wes.read(wes.METHOD, {})
    cfg = v4.instrument_cfg(method, iid)
    p_cfg = next((r for r in v4.policy_instruments(policy) if r.get("instrument_id") == iid), None)
    if not cfg or not p_cfg:
        return {"decision": "DATA_PENDING", "reason": "missing_instrument_configuration"}
    try:
        data = wes.governed_candidate(iid, cfg, p_cfg, {**week, "week_id": legacy.week_id_from_date(now)}, policy, method, now)
    except Exception as exc:
        return {"decision": "DATA_PENDING", "reason": "candidate_unavailable", "error_type": type(exc).__name__}
    decision = data.get("decision") or {}
    daily = data.get("fresh") or {}
    weekly = data.get("weekly") or {}
    dates = [daily.get("source_observed_date"), weekly.get("source_observed_date")]
    try:
        ages = [(now.date() - datetime.fromisoformat(str(d)).date()).days for d in dates]
    except (ValueError, TypeError):
        ages = []
    if (daily.get("data_quality") != "passed" or weekly.get("data_quality") != "passed"
            or len(ages) != 2 or not all(0 <= age <= 4 for age in ages)):
        return {"decision": "DATA_PENDING", "reason": "stale_or_missing_D1_W1", "source_dates": dates}
    raw, utility = sf(decision.get("raw_score")), sf(decision.get("utility"))
    sources = list(data.get("confirmation_sources") or [])
    admission = decision.get("directional_admission") or {}
    profile = wes.trigger_profile(now, 0)
    strong, diagnostics = wes.absolute_strength_delta_bypass(
        profile, abs(raw or 0), utility or 0, len(set(sources)), sources, admission, policy)
    side = item.get("direction")
    champion = (decision.get("direction") == side
                and decision.get("execution_authority") == "champion_execution"
                and decision.get("execution_eligible") is True
                and decision.get("strategy_id") not in (None, "inverse_v2", "no_trade"))
    hold = bool(champion and strong and {"daily", "weekly"}.issubset(sources))
    return {"decision": "HOLD" if hold else "EXIT_PENDING",
            "reason": "strong_same_direction_champion" if hold else "strong_thesis_not_reconfirmed",
            "champion_confirmed": bool(champion), "fresh_evidence": True,
            "selected_direction": decision.get("direction"), "strategy_id": decision.get("strategy_id"),
            "raw_score": raw, "utility": utility, "confirmation_sources": sources,
            "source_dates": dates, "daily_score": daily.get("score"), "weekly_score": weekly.get("score"),
            "strength_gate": diagnostics}


def _holding_review_due(item: Dict[str, Any], now: datetime) -> bool:
    deadline = valid_rolling_deadline(item)
    if deadline is None or now < deadline or not v5.open_position(item):
        return False
    review = holding_guard.matching_holding_review(item, deadline)
    if review and review["decision"] == "HOLD" and parse_dt(review["reviewed_at"]) <= now:
        return now >= parse_dt(review.get("next_review_at"))
    return True


def review_due_continuous_positions(now: datetime) -> bool:
    """Renew qualified open WES legs after day seven; never create a new leg.

    Risk monitoring precedes this optional thesis review. A failed thesis
    creates a close-only intent; settlement needs a fresh completed 5m bar
    after that actual decision. Missing evidence is a retry, not a fictional
    new conviction or a fill. Existing hard exits remain independent.
    """
    changed_any = False
    for path in holding_guard.active_and_recent_paths(WEEKLY_DIR):
        week = v4.read(path, {})
        if not any(isinstance(item, dict) and _holding_review_due(item, now)
                   for item in week.get("instruments", [])):
            continue
        risk_report = hard_risk.audit(path=path, now=now, persist_report="never")
        changed_any = bool(risk_report.get("changed")) or changed_any
        risk_errors = {r.get("instrument_id") for r in risk_report.get("errors", [])}
        risk_kept = {r.get("instrument_id") for r in risk_report.get("kept", []) if r.get("authority")}
        week = v4.read(path, {})
        changed = False
        for item in week.get("instruments", []):
            if not isinstance(item, dict) or not _holding_review_due(item, now):
                continue
            deadline = valid_rolling_deadline(item)
            review = holding_guard.matching_holding_review(item, deadline)
            if not review or review["decision"] != "EXIT_PENDING":
                if item.get("instrument_id") in risk_errors or item.get("instrument_id") not in risk_kept:
                    evidence = {"decision": "DATA_PENDING", "reason": "hard_risk_evidence_unavailable"}
                else:
                    evidence = _holding_evidence(item, week, now)
                review = {**evidence, "policy": holding_guard.HOLD_REVIEW_POLICY,
                          **{k: item.get(k) for k in ("instrument_id", "position_id", "entry_captured_at", "direction")},
                          "reviewed_at": now.isoformat(timespec="seconds")}
                if evidence["decision"] == "HOLD":
                    review["next_review_at"] = (now + timedelta(days=1)).isoformat(timespec="seconds")
                if evidence["decision"] in {"HOLD", "EXIT_PENDING"}:
                    item.setdefault("wes_holding_review_history", []).append(dict(review))
            review = {**review, "last_attempt_at": now.isoformat(timespec="seconds")}
            item["wes_holding_review"] = review
            changed = True
            if (review["decision"] != "EXIT_PENDING" or item.get("instrument_id") in risk_errors
                    or item.get("instrument_id") not in risk_kept):
                continue
            symbol = v2.canonical_yahoo_symbol(str(item.get("instrument_id") or ""), str(item.get("symbol") or ""))
            point = v3.last_completed_5m_bar(symbol, now)
            start = parse_dt((point or {}).get("timestamp"))
            px = sf((point or {}).get("price"))
            close_at = start + timedelta(minutes=5) if start else None
            reviewed_at = parse_dt(review["reviewed_at"])
            if (close_at is None or px is None or px <= 0 or not (point or {}).get("source")
                    or reviewed_at is None or close_at <= reviewed_at
                    or not timedelta(0) <= now - close_at <= timedelta(minutes=6)):
                continue
            item.update(exit_price=px, exit_captured_at=close_at.isoformat(timespec="seconds"),
                        exit_source=str(point["source"]) + ":completed_5m_close",
                        exit_reason="wes_holding_review_thesis_not_reconfirmed",
                        exit_execution_model="prospective_holding_review_post_decision_completed_5m",
                        close_quality_status="verified_post_review_5m_close", trade_status="closed",
                        wes_status="closed_wes_holding_review", risk_status="closed_by_wes_holding_review")
            v2.set_result(item, px)
            v2.mark_exposure_closed(item)
            v5.wes_outbox.emit_weekly_event(str(week.get("week_id") or path.stem), item, "CLOSE")
        if changed:
            v4.write(path, week)
            changed_any = True
    return changed_any


def settle_due_positions(now: Optional[datetime] = None) -> bool:
    """Settle each open leg at its own governed deadline."""
    now = now or legacy.now_local()
    changed_any = review_due_continuous_positions(now)
    for path in sorted(WEEKLY_DIR.glob("*.json"))[-8:]:
        week = v4.read(path, {})
        # A WES fill may arrive after the ISO-week Friday forecast deadline.
        # Freeze its provenance-bound +7d risk/deadline *before* evaluating
        # closure; otherwise a later scheduler can settle at a PRE-ENTRY bar.
        if any(
            isinstance(row, dict) and v5.open_position(row)
            and _authorization(row).get("holding_policy") == CONTINUOUS_HOLDING_POLICY
            for row in (week.get("instruments") or [])
        ):
            apply_open_reentry_metadata(path)
            week = v4.read(path, {})
        weekly_deadline = parse_dt((week.get("market_window") or {}).get("exit_target_local"))
        if not week or weekly_deadline is None:
            continue
        changed = False
        for item in week.get("instruments") or []:
            if not isinstance(item, dict):
                continue
            deadline = position_deadline(week, item)
            if deadline is None or now < deadline:
                continue
            side = str(item.get("direction") or "neutral").lower()
            entry = sf(item.get("entry_price"))
            status = str(item.get("trade_status") or "").strip().lower().replace(" ", "_")

            # The frozen weekly forecast may remain neutral while WES later
            # authorizes a directional entry. If that authorization never
            # executes, the base NO TRADE result and the execution outcome are
            # different facts and must not be conflated.
            execution_side = side if side in {"long", "short"} else None
            if execution_side is None and status in {"planned", "pending"}:
                pending = item.get("pending_entry_decision")
                pending_decision = pending.get("decision") if isinstance(pending, dict) else None
                pending_side = str((pending_decision or {}).get("direction") or "").lower() if isinstance(pending_decision, dict) else ""
                auth = _authorization(item)
                candidate = auth.get("candidate") if isinstance(auth.get("candidate"), dict) else {}
                authorized_side = str(candidate.get("direction") or "").lower()
                if pending_side in {"long", "short"}:
                    execution_side = pending_side
                elif authorized_side in {"long", "short"}:
                    execution_side = authorized_side

            if entry is None and execution_side in {"long", "short"}:
                # A directional decision/authorization that never obtained a
                # valid execution becomes terminal at its governed deadline.
                # Never fabricate an entry, exit or P/L.
                item["trade_status"] = "expired_no_entry"
                item["entry_quality_status"] = "expired_without_execution"
                item["entry_expiry_reason"] = "governed_deadline_elapsed_without_entry"
                item["entry_expired_at"] = deadline.isoformat(timespec="seconds")
                item["execution_outcome"] = "no_entry"
                item["expired_entry_direction"] = execution_side
                if v2.mark_exposure_closed(item):
                    changed = True
                changed = True
                continue

            if side == "neutral":
                if now >= weekly_deadline and item.get("result") != "no_trade":
                    item.update(result="no_trade", result_value=0.0, result_percent=0.0)
                    changed = True
                # A neutral observation must also never retain an open/planned
                # lifecycle status after the weekly deadline.
                if now >= weekly_deadline and status in {"planned", "pending"}:
                    item["trade_status"] = "no_trade"
                    changed = True
                if now >= weekly_deadline and v2.mark_exposure_closed(item):
                    changed = True
                continue

            if entry is None:
                continue
            if sf(item.get("exit_price")) is not None:
                # The executed leg is already genuinely closed. A later WES
                # re-entry attempt may have temporarily reused trade_status
                # "pending" while preserving the immutable entry/exit of that
                # closed leg. Once the governed deadline has elapsed, that
                # unfilled re-entry must be terminalized without rewriting the
                # historical trade or fabricating a second execution.
                had_pending_reentry = (
                    status in {"planned", "pending"}
                    or isinstance(item.get("pending_entry_decision"), dict)
                )
                if had_pending_reentry:
                    item["pending_reentry_outcome"] = "expired_no_entry"
                    item["pending_reentry_expired_at"] = deadline.isoformat(timespec="seconds")
                    item["pending_reentry_expiry_reason"] = "governed_deadline_elapsed_without_reentry"
                    item["trade_status"] = "closed"
                    changed = True
                elif status != "closed":
                    item["trade_status"] = "closed"
                    changed = True
                if v2.mark_exposure_closed(item):
                    changed = True
                continue
            # A qualified executed WES leg is owned by conviction review,
            # not by the legacy time-only settlement path.
            if valid_rolling_deadline(item) is not None:
                continue
            entry_at = parse_dt(item.get("entry_captured_at"))
            if entry_at is None:
                item["close_quality_status"] = "missing_entry_timestamp_no_close"
                changed = True
                continue
            if deadline < entry_at:
                # Fail closed. Never settle a real post-deadline fill using an
                # earlier scheduled exit bar, even on a legacy/no-carry path.
                item["close_quality_status"] = "deadline_before_entry_no_close"
                changed = True
                continue
            symbol = v2.canonical_yahoo_symbol(str(item.get("instrument_id") or ""), str(item.get("symbol") or ""))
            point = v2.first_bar_at_or_after(symbol, deadline)
            if point is None:
                item["close_quality_status"] = "target_close_price_unavailable_no_live_fallback"
                changed = True
                continue
            point_at = parse_dt(point.get("timestamp"))
            if point_at is None or point_at < entry_at:
                item["close_quality_status"] = "exit_bar_before_entry_no_close"
                changed = True
                continue
            is_rolling = valid_rolling_deadline(item) is not None
            item["exit_price"] = point["price"]
            item["exit_captured_at"] = point["timestamp"]
            item["exit_source"] = point["source"]
            item["exit_reason"] = "wes_rolling_holding_deadline" if is_rolling else "scheduled_week_close"
            item["exit_execution_model"] = "first_5m_bar_at_or_after_governed_deadline"
            item["close_quality_status"] = "valid_target_bar"
            item["trade_status"] = "closed"
            v2.mark_exposure_closed(item)
            v2.set_result(item, float(point["price"]))
            if is_rolling:
                item["wes_status"] = "closed_wes_early_reentry_deadline"
            changed = True
        if changed:
            week["weekly_close_audit"] = {
                "status": "applied_per_position_governed_deadline",
                "checked_at": now.isoformat(timespec="seconds"),
                "default_weekly_target": weekly_deadline.isoformat(timespec="seconds"),
                "rolling_wes_deadlines_supported": True,
            }
            v4.write(path, week)
            changed_any = True
    return changed_any


def build_wes_plan(item: Dict[str, Any], week: Dict[str, Any], now: datetime, stats: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    entry = sf(item.get("entry_price"))
    base = wes.base_distances(item)
    if entry is None or not base or str(item.get("direction")) not in {"long", "short"}:
        return None
    end = position_deadline(week, item) or wes.exit_time(week, now)
    remaining_hours = max(0.01, (end - now).total_seconds() / 3600.0)
    auth = _authorization(item)
    cand = auth.get("candidate") if isinstance(auth.get("candidate"), dict) else {}
    raw = abs(float(cand.get("raw_score") if cand.get("raw_score") is not None else item.get("score") or 0.0))
    cls = str(cand.get("entry_class") or wes.entry_class(parse_dt(item.get("entry_captured_at")) or now))
    sl_dist, tp_dist, meta = wes.adaptive_distances(base[0], base[1], remaining_hours, raw, cls, stats)
    if item.get("direction") == "long":
        sl, tp = entry - sl_dist, entry + tp_dist
    else:
        sl, tp = entry + sl_dist, entry - tp_dist
    return {
        "model_version": wes.VERSION,
        "generated_at": now.isoformat(timespec="seconds"),
        "direction": item.get("direction"),
        "stop_loss_price": round(sl, 8),
        "take_profit_price": round(tp, 8),
        "stop_loss_distance": round(sl_dist, 8),
        "take_profit_distance": round(tp_dist, 8),
        "reward_to_risk": round(tp_dist / sl_dist, 4),
        "same_bar_rule": "stop_loss_first_conservative",
        "wes_entry_class": cls,
        "objective": "maximize_net_expectancy_not_trade_frequency",
        "scheduled_exit": end.isoformat(timespec="seconds"),
        "holding_policy": item.get("wes_holding_policy") if valid_rolling_deadline(item) else "frozen_weekly_deadline",
        "weekend_carry_allowed": valid_rolling_deadline(item) is not None,
        "adaptive_inputs": meta,
        "friday_tactical_low_tp": cls == "friday_tactical",
    }


def postflight() -> Dict[str, Any]:
    """WES postflight with risk distances calibrated to the effective holding deadline."""
    now = legacy.now_local()
    path = v2.current_week_path(now)
    report: Dict[str, Any] = {"version": wes.VERSION, "mode": "postflight", "checked_at": now.isoformat(timespec="seconds"), "actions": []}
    if not path.exists():
        report["status"] = "skipped"
        wes.write(wes.REPORT, report)
        return report
    apply_open_reentry_metadata(path)
    week = wes.read(path, {})
    stats = wes.learning_stats()
    wes.write(wes.LEARNING, stats)
    changed = False
    for item in week.get("instruments") or []:
        if not isinstance(item, dict):
            continue
        if sf(item.get("entry_price")) is not None and sf(item.get("exit_price")) is None and str(item.get("direction")) in {"long", "short"}:
            existing = item.get("risk_plan") if isinstance(item.get("risk_plan"), dict) else {}
            if not wes.has_frozen_wes_risk_plan(existing):
                plan = build_wes_plan(item, week, now, stats)
                if not plan:
                    continue
                item["risk_plan"] = plan
                item["entry_quality_status"] = f"wes_{plan['wes_entry_class']}"
                report["actions"].append({
                    "instrument_id": item.get("instrument_id"),
                    "action": "freeze_adaptive_risk_plan",
                    "entry_class": plan["wes_entry_class"],
                    "rr": plan["reward_to_risk"],
                    "scheduled_exit": plan["scheduled_exit"],
                    "weekend_carry_allowed": plan["weekend_carry_allowed"],
                })
                changed = True
            desired_status = ("open_wes_continuous_position" if item.get("wes_holding_policy") == CONTINUOUS_HOLDING_POLICY
                              and valid_rolling_deadline(item) else
                              "open_wes_early_reentry_position" if valid_rolling_deadline(item) else "open_wes_governed_position")
            if item.get("wes_status") != desired_status:
                item["wes_status"] = desired_status
                changed = True
            if item.get("wes_methodology") != wes.VERSION:
                item["wes_methodology"] = wes.VERSION
                changed = True
        elif str(item.get("direction") or "neutral") == "neutral":
            if item.get("wes_status") != "no_trade_monitoring_trigger":
                item["wes_status"] = "no_trade_monitoring_trigger"
                changed = True
    wes_state = week.setdefault("wes", {})
    desired_wes = {
        "version": wes.VERSION,
        "last_postflight_at": now.isoformat(timespec="seconds"),
        "dynamic_risk": True,
        "learning_by_entry_class": True,
        "early_close_reentry": True,
        "replacement_holding_days": HOLDING_DAYS,
        "replacement_weekend_carry": True,
        "material_event_reentry": False,
    }
    wes_state.update(desired_wes)
    changed = True
    if changed:
        wes.write(path, week)
    report["status"] = "completed"
    report["week_id"] = week.get("week_id")
    wes.write(wes.REPORT, report)
    return report


def run_v5(mode: str) -> None:
    """Run canonical v5 with WES rolling-deadline semantics installed."""
    install_v5_hooks()
    if mode == "forecast":
        v2.make_forecast()
        legacy.capture_live_prices()
        return
    if mode == "render":
        legacy.capture_live_prices()
        return

    legacy.capture_live_prices()
    now = legacy.now_local()
    method = v5.read(v5.METHOD, {})
    if mode == "auto":
        if now.weekday() == 6:
            v2.make_forecast()
        elif now.weekday() <= 4 and not v2.current_week_path(now).exists():
            v4.emergency_current_week(now, method)
        review_open_positions_all(now)
        settle_due_positions(now)
        v5.ensure_all()
        apply_open_reentry_metadata()
        return
    if mode == "close":
        review_open_positions_all(now)
        settle_due_positions(now)
        v5.ensure_all()
        apply_open_reentry_metadata()
        return
    if mode == "ensure-exposure":
        v5.ensure_all()
        apply_open_reentry_metadata()
        review_due_continuous_positions(legacy.now_local())
        return
    raise ValueError(f"unsupported mode: {mode}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["auto", "forecast", "close", "ensure-exposure", "render"], default="auto")
    args = parser.parse_args()
    run_v5(args.mode)
    print(json.dumps({"status": "completed", "mode": args.mode, "lifecycle": HOLDING_POLICY}, ensure_ascii=False))


if __name__ == "__main__":
    main()
