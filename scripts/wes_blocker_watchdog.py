#!/usr/bin/env python3
"""WES recursive blocker diagnosis (RSI): observation and prospective hypotheses only.

This learning stage has NO authority to set direction, release a risk gate,
alter orders, write weekly position state, or backfill unexecuted profits.
Time/event expiry lives in the separately governed WES/CB policy.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Europe/Warsaw")
INSTRUMENTS = ("eurusd", "sp500_futures", "btcusd")
WEEKLY = ROOT / "data/investments/weekly"
OUTPUT = ROOT / "data/investments/wes_blocker_learning.json"


def load(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def timestamp(value: Any) -> datetime | None:
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    return result.astimezone(timezone.utc) if result.tzinfo else None


def has_trade(item: Mapping[str, Any]) -> bool:
    if item.get("entry_price") is not None and item.get("entry_captured_at"):
        return True
    return any(isinstance(leg, dict) and leg.get("entry_price") is not None
               for leg in (item.get("position_legs") or []))


def historical_block_evidence(history: list[dict], iid: str) -> dict:
    """Blocked-candidate P/L is unknowable without separately validated replay."""
    blockers: dict[str, int] = {}
    executed = 0
    observed = 0
    for week in history:
        row = next((x for x in week.get("instruments", [])
                    if isinstance(x, dict) and x.get("instrument_id") == iid), None)
        if row is None:
            continue
        observed += 1
        if has_trade(row):
            executed += 1
            continue
        reason = str(row.get("no_trade_reason") or row.get("next_entry_status")
                     or "NO_TRADE_WITHOUT_RECORDED_CAUSE")
        blockers[reason] = blockers.get(reason, 0) + 1
    return {
        "observed_weeks": observed,
        "executed_weeks": executed,
        "no_trade_weeks": observed - executed,
        "historical_reason_counts": blockers,
        "verified_blocker_benefit_samples": 0,
        "blocker_benefit_status": "UNPROVEN_WITHOUT_POINT_IN_TIME_REJECTED_CANDIDATE_OUTCOMES",
    }


def _market_active(iid: str, now: datetime) -> bool:
    local = now.astimezone(TZ)
    if iid == "btcusd":
        return True
    return local.weekday() <= 4 and 8 <= local.hour < 23


def spx_coverage_snapshot(week, history, quote_fresh, now, prior):
    """Sampled prospective exposure; no interpolation of missing market slots."""
    rows=[]
    for w in [*history,week]:
        rows.extend(x for x in w.get("instruments",[]) if isinstance(x,dict)
                    and x.get("instrument_id")=="sp500_futures")
    def valid_open(row):
        opened=timestamp(row.get("entry_captured_at"))
        return (row.get("trade_status")=="open" and row.get("direction") in ("long","short")
                and row.get("entry_price") is not None and row.get("exit_price") is None
                and opened is not None and opened<=now)
    active=[row for row in rows if valid_open(row)]
    state="DUPLICATE_OPEN" if len(active)>1 else "OPEN" if active else "FLAT"
    slot=int(now.timestamp())//300
    old=prior if isinstance(prior,dict) and prior.get("policy")=="SPX_CONTINUOUS_PAPER_V1" else {}
    counts={k:int(old.get(k) or 0) for k in ("open_samples","flat_samples","unverified_samples")}
    eligible=_market_active("sp500_futures",now)
    last=old.get("last_sample_slot")
    if eligible and (last is None or slot>last):
        key="unverified_samples" if not quote_fresh or state=="DUPLICATE_OPEN" else "open_samples" if active else "flat_samples"
        counts[key]+=1
        last=slot
    total=counts["open_samples"]+counts["flat_samples"]
    return {"policy":"SPX_CONTINUOUS_PAPER_V1","mode":"OBSERVE_ONLY",
            "state":state,"direction":active[0].get("direction") if len(active)==1 else None,
            "quote_fresh":quote_fresh,"market_sampling_window":eligible,
            "last_sample_slot":last,**counts,
            "verified_sample_exposure_pct":round(100*counts["open_samples"]/total,2) if total else None,
            "coverage_definition":"fraction_of_verified_distinct_5m_observed_slots_not_wall_clock_uptime",
            "missing_slots_interpolated":False,"automatic_trade_authority":False}


def participation_snapshot(week,history,iid,quote_fresh,now,prior):
    """Count only time-consistent recorded legs overlapping the current ISO week."""
    iso=now.astimezone(TZ).isocalendar()
    week_id=f"{iso.year}-W{iso.week:02d}"
    start=datetime.fromisocalendar(iso.year,iso.week,1).replace(tzinfo=TZ).astimezone(timezone.utc)
    records={}
    active={}
    invalid=0
    for w in [*history,week]:
        for row in w.get("instruments",[]):
            if not isinstance(row,dict) or row.get("instrument_id")!=iid: continue
            for leg in [row,*(row.get("position_legs") or [])]:
                if not isinstance(leg,dict) or leg.get("entry_price") is None: continue
                try:
                    entry=float(leg["entry_price"])
                    opened=timestamp(leg.get("entry_captured_at"))
                    closed=timestamp(leg.get("exit_captured_at"))
                    exited=leg.get("exit_price") is not None
                    if (not isfinite(entry) or entry<=0 or opened is None or opened>now
                            or leg.get("direction") not in {"long","short"}
                            or (exited and (closed is None or not opened<=closed<=now
                                           or not isfinite(float(leg["exit_price"])) or float(leg["exit_price"])<=0))
                            or (not exited and closed is not None)):
                        invalid+=1; continue
                    if not exited and (leg is not row or leg.get("trade_status")!="open"):
                        continue
                    if closed is not None and closed<start: continue
                    key=(opened.isoformat(),leg.get("direction"),entry)
                    records[key]=opened
                    if not exited: active[key]=leg
                except (ValueError,TypeError,KeyError,OverflowError):
                    invalid+=1
    state="DUPLICATE_OPEN" if len(active)>1 else "OPEN" if active else "FLAT"
    old=prior if isinstance(prior,dict) and prior.get("week_id")==week_id and prior.get("policy")=="WEEKLY_PAPER_PARTICIPATION_V1" else {}
    counts={k:int(old.get(k) or 0) for k in ("open_samples","flat_samples","unverified_samples")}
    eligible=_market_active(iid,now)
    slot=int(now.timestamp())//300
    last=old.get("last_sample_slot")
    if eligible and (last is None or slot>last):
        counts["unverified_samples" if not quote_fresh or state=="DUPLICATE_OPEN" else "open_samples" if active else "flat_samples"]+=1
        last=slot
    total=counts["open_samples"]+counts["flat_samples"]
    return {"policy":"WEEKLY_PAPER_PARTICIPATION_V1","week_id":week_id,"mode":"OBSERVE_ONLY",
            "target_exposure_episodes":1,"verified_exposure_episodes":len(records),
            "new_entries_this_week":sum(t>=start for t in records.values()),
            "carried_entries":sum(t<start for t in records.values()),
            "weekly_target_met":bool(records),"state":state,
            "invalid_records_observed":invalid,"quote_fresh":quote_fresh,
            "market_sampling_window":eligible,"last_sample_slot":last,**counts,
            "verified_sample_exposure_pct":round(100*counts["open_samples"]/total,2) if total else None,
            "coverage_definition":"fraction_of_verified_distinct_5m_observed_slots_not_wall_clock_uptime",
            "missing_slots_interpolated":False,"automatic_trade_authority":False}


def diagnostic_classes(*, item_present, quote_fresh, authorization_active,
                       pending, executed, reasons):
    """Orthogonal observation labels, never admission/unlock authority.

    Valid FLAT and research uncertainty must not be presented as an outage.
    These labels do not measure forgone economic benefit.
    """
    labels = []
    if not item_present or not quote_fresh:
        labels.append("SOURCE_FAILURE")
    if pending and not authorization_active:
        labels.append("AUTHORIZATION_FAILURE")
    if authorization_active and pending and quote_fresh and any(
            "EXECUTION_EVIDENCE_MISSING" in r for r in reasons):
        labels.append("EXECUTION_EVIDENCE_FAILURE")
    if not executed and not labels:
        labels.append("VALID_FLAT")
    if not executed:
        labels.append("RESEARCH_REQUIRED_ECONOMIC_EFFECT_UNKNOWN")
    if executed:
        labels.append("ACTUAL_EXPOSURE_OBSERVED")
    return labels


def evaluate(
    week: Mapping[str, Any], prices: Mapping[str, Any], exposure: Mapping[str, Any],
    history: list[dict], *, now: datetime, spx_coverage_enabled: bool=False,
    previous_report: Mapping[str, Any] | None=None,
    participation_scope: tuple[str,...]=(),
) -> dict:
    if now.tzinfo is None:
        raise ValueError("aware now required")
    now_utc = now.astimezone(timezone.utc)
    items = {str(x.get("instrument_id")): x for x in (week.get("instruments") or [])
             if isinstance(x, dict)}
    quotes = prices.get("prices") if isinstance(prices.get("prices"), dict) else {}
    states = exposure.get("instruments") if isinstance(exposure.get("instruments"), dict) else {}
    cb = exposure.get("eurusd_central_bank_event_risk") or {}
    results: dict[str, dict] = {}
    recovery = []
    no_trade_count = 0
    for iid in INSTRUMENTS:
        item = items.get(iid, {})
        evidence = historical_block_evidence(history, iid)
        quote = quotes.get(iid) if isinstance(quotes.get(iid), dict) else {}
        observed = timestamp(quote.get("current_price_updated_at") or quote.get("timestamp"))
        age = (now_utc - observed).total_seconds() if observed else None
        quote_fresh = bool(age is not None and -30 <= age <= 360
                           and quote.get("price") is not None)
        state = states.get(iid) if isinstance(states.get(iid), dict) else {}
        lock = item.get("reentry_lock") if isinstance(item.get("reentry_lock"), dict) else {}
        auth = item.get("wes_entry_authorization") if isinstance(item.get("wes_entry_authorization"), dict) else {}
        pending = item.get("pending_entry_decision") if isinstance(item.get("pending_entry_decision"), dict) else {}
        authorized_at = timestamp(auth.get("authorized_at"))
        expires_at = timestamp(auth.get("expires_at"))
        authorization_active = bool(
            auth.get("directional_admission_passed") is True
            and authorized_at is not None and expires_at is not None
            and authorized_at <= now_utc <= expires_at
        )
        # Approved candidates are owned by the frozen authorization, not by the
        # last rejected NO-TRADE monitoring snapshot. Never use an expired
        # authorization to infer execution eligibility or a live direction.
        current = auth if authorization_active else item
        candidate_key = "candidate" if authorization_active else "wes_trigger_candidate"
        required_key = "required" if authorization_active else "wes_required_trigger"
        candidate = (current.get(candidate_key)
                     if isinstance(current.get(candidate_key), dict) else {})
        required = (current.get(required_key)
                    if isinstance(current.get(required_key), dict) else {})
        funnel = state.get("decision") if isinstance(state.get("decision"), dict) else {}
        prior_carried = state.get("next_entry_status") == "position_carried_from_prior_week"
        previous=((previous_report or {}).get("instruments") or {}).get(iid) or {}
        sample=participation_snapshot(week,history,iid,quote_fresh,now_utc,previous.get("weekly_participation")) if iid in participation_scope else None
        executed = sample["weekly_target_met"] if sample is not None else has_trade(item) or prior_carried
        if not executed:
            no_trade_count+=1
        reasons: list[str] = []
        warnings: list[str] = []
        if not item:
            reasons.append("WES_WEEK_INSTRUMENT_MISSING")
            recovery.append(iid + ":WES_WEEK_INSTRUMENT_MISSING")
        if executed and (sample is None or sample["state"]=="OPEN"):
            reasons.append("POSITION_ALREADY_EXECUTED_OR_CARRIED")
        else:
            if pending and not authorization_active:
                reasons.append("PENDING_ENTRY_WITHOUT_VALID_AUTHORIZATION")
                recovery.append(iid + ":PENDING_ENTRY_WITHOUT_VALID_AUTHORIZATION")
            if auth and not authorization_active:
                warnings.append("WES_AUTHORIZATION_EXPIRED_OR_INVALID")
            if not candidate:
                reasons.append("WES_TRIGGER_EVIDENCE_MISSING")
            if candidate.get("direction") not in ("long", "short"):
                reasons.append("NO_QUALIFIED_DIRECTION")
            if candidate.get("directional_admission", {}).get("passed") is not True:
                reasons.append("DIRECTIONAL_ADMISSION_NOT_PASSED")
            spx_admitted=(iid=="sp500_futures" and spx_coverage_enabled
                          and candidate.get("directional_admission",{}).get("version")=="SPX_CONTINUOUS_PAPER_V1"
                          and candidate.get("directional_admission",{}).get("passed") is True)
            participation_admitted=(iid in participation_scope
                and candidate.get("directional_admission",{}).get("version")=="WEEKLY_PAPER_PARTICIPATION_V1"
                and candidate.get("directional_admission",{}).get("passed") is True)
            if int(candidate.get("confirmations") or 0) < 2 and not (spx_admitted or participation_admitted):
                reasons.append("FEWER_THAN_TWO_INDEPENDENT_CONFIRMATIONS")
            if required.get("allowed") is False:
                reasons.append("LEGACY_TIME_OF_WEEK_VETO_DETECTED")
                recovery.append(iid + ":LEGACY_TIME_OF_WEEK_VETO_DETECTED")
            if lock.get("active") is True:
                if lock.get("scope") == "wes_no_trade_monitoring":
                    reasons.append("MONITORING_LOCK_NOT_A_HARD_VETO")
                else:
                    reasons.append("GOVERNED_REENTRY_LOCK_REQUIRES_PROOF")
            if funnel.get("reason_codes"):
                reasons.append("V5_DECISION_REASONS_PRESENT")
            epe = item.get("execution_price_engine") if isinstance(item.get("execution_price_engine"), dict) else {}
            if epe.get("reason") in ("missing_canonical_live_target_contract", "historical_target_touch_not_live_executable_quote"):
                reasons.append("EXECUTION_EVIDENCE_MISSING_EPE_MUST_REMAIN_ENFORCED")
            if iid == "eurusd" and (cb.get("entry_guard_enforced") is True
                                    or state.get("next_entry_status") == "blocked_by_central_bank_event_risk"):
                reasons.append("EURUSD_CENTRAL_BANK_GUARD_PRESENT")
                diagnostics = cb.get("diagnostics") if isinstance(cb.get("diagnostics"), dict) else {}
                event_minutes = diagnostics.get("minutes_until")
                if isinstance(event_minutes, (int, float)) and event_minutes < -1440:
                    warnings.append("OBSOLETE_CB_EVENT_STILL_VETOING_CHECK_POLICY_AND_RECOVER")
                    recovery.append(iid + ":OBSOLETE_CB_EVENT_STILL_VETOING")
            if not quote_fresh and _market_active(iid, now):
                warnings.append("CANONICAL_LIVE_PRICE_STALE_OR_UNVERIFIED")
                if auth or pending:
                    recovery.append(iid + ":PENDING_ENTRY_LIVE_QUOTE_STALE")
            # EURUSD is the only instrument whose public entry contract we
            # audit here. A quote crossing a limit is evidence for investigation,
            # not proof of executable fill or permission to bypass EPE/CB.
            if iid == "eurusd" and pending:
                plan = pending.get("entry_price_plan") if isinstance(pending.get("entry_price_plan"), dict) else {}
                plan_start = timestamp(plan.get("entry_not_before") or pending.get("entry_not_before"))
                plan_expiry = timestamp(plan.get("expires_at"))
                mode = str(plan.get("execution_mode") or "limit_pullback")
                cb_asof = timestamp(cb.get("evaluated_at"))
                cb_fresh = bool(cb_asof and -30 <= (now_utc - cb_asof).total_seconds() <= 1800)
                cb_blocked = (item.get("next_entry_status") in {
                    "blocked_by_central_bank_event_risk", "blocked_cb_monitor_error"
                } or bool(cb_fresh and cb.get("entry_guard_enforced") is True))
                if plan and (plan_expiry is None or plan_expiry <= now_utc):
                    warnings.append("PUBLISHED_ENTRY_PLAN_EXPIRED_NOT_EXECUTABLE")
                    if not cb_blocked:
                        reasons.append("EURUSD_EXPIRED_ENTRY_PLAN_REQUIRES_NEW_DECISION")
                        recovery.append("eurusd:EURUSD_EXPIRED_ENTRY_PLAN_REQUIRES_NEW_DECISION")
                elif plan and cb_blocked:
                    reasons.append("EURUSD_ENTRY_BLOCKED_BY_CENTRAL_BANK_RISK")
                elif (plan and authorization_active and quote_fresh and observed
                      and plan_start and observed >= plan_start
                      and observed >= authorized_at and now_utc >= plan_start
                      and (now_utc - plan_start).total_seconds() >= 600):
                    try:
                        price = float(quote.get("price"))
                        target = float(plan.get("target_price"))
                    except (TypeError, ValueError):
                        price = target = float("nan")
                    if mode == "market_now":
                        warnings.append("EURUSD_MARKET_ENTRY_NOT_SETTLED_AFTER_FRESH_QUOTE")
                        recovery.append("eurusd:EURUSD_MARKET_ENTRY_NOT_SETTLED_REVIEW_EPE")
                    elif (mode == "limit_pullback" and price > 0 and target > 0
                          and ((candidate.get("direction") == "short" and price >= target)
                               or (candidate.get("direction") == "long" and price <= target))):
                        warnings.append("EURUSD_MARKETABLE_LIMIT_QUOTE_WITHOUT_EPE_FILL_PROOF")
                        recovery.append("eurusd:EURUSD_MARKETABLE_LIMIT_REVIEW_EPE")
        if sample is not None:
            if sample["state"]=="DUPLICATE_OPEN":
                warnings.append("WEEKLY_PARTICIPATION_DUPLICATE_OPEN_REVIEW")
                recovery.append(iid+":WEEKLY_PARTICIPATION_DUPLICATE_OPEN_REVIEW")
            elif sample["market_sampling_window"] and sample["state"]=="FLAT":
                warnings.append("WEEKLY_PARTICIPATION_FLAT_REVIEW")
                if not sample["weekly_target_met"]:
                    warnings.append("WEEKLY_PARTICIPATION_TARGET_NOT_YET_MET")
                if (quote_fresh and candidate.get("directional_admission",{}).get("passed") is True
                        and not authorization_active and not pending and now.astimezone(TZ).weekday()<=4
                        and (lock.get("active") is not True or lock.get("scope")=="wes_no_trade_monitoring")
                        and not (iid=="eurusd" and cb.get("entry_guard_enforced") is True)):
                    recovery.append(iid+":WEEKLY_PARTICIPATION_ADMISSION_REVIEW")
        # Stale quotes cannot be used to justify any release or hypothetical fill.
        results[iid] = {
            "diagnostic_classes": diagnostic_classes(
                item_present=bool(item), quote_fresh=quote_fresh,
                authorization_active=authorization_active, pending=bool(pending),
                executed=executed, reasons=reasons),
            **({"weekly_participation":sample} if sample is not None else {}),
            "status": ("TRADE_OR_CARRY" if executed else "NO_TRADE_UNDER_REVIEW"),
            "executed_this_week_or_carried": executed,
            "quote_fresh": quote_fresh,
            "quote_age_seconds": round(age, 2) if age is not None else None,
            "candidate_direction": candidate.get("direction"),
            "candidate_raw_score": candidate.get("raw_score"),
            "confirmations": candidate.get("confirmations"),
            "entry_authorization_active": authorization_active,
            "pending_entry": bool(pending),
            "entry_execution_mode": str((pending.get("entry_price_plan") or {}).get("execution_mode") or "") if pending else None,
            "entry_plan_expires_at": (pending.get("entry_price_plan") or {}).get("expires_at") if pending else None,
            "blocker_reasons": list(dict.fromkeys(reasons)),
            "warnings": list(dict.fromkeys(warnings)),
            "past": evidence,
            "learning": {
                "hypothesis": ("REVIEW_GOVERNED_ADMISSION_THRESHOLDS_IN_SHADOW"
                               if not executed else "SETTLE_ACTUAL_TRADE_OUTCOME"),
                "hypothesis_status": "RESEARCH_ONLY_NOT_PROMOTED",
                "hypothesis_reason": "NO_TRADE_IS_NOT_EVIDENCE_OF_FOREGONE_PROFIT",
                "automatic_unlock_allowed": False,
                "hard_safety_guards_immutable": ["DIRECTIONAL_ADMISSION", "EPE",
                                                 "NO_RETROACTIVE", "FROZEN_SL_TP",
                                                 "MATERIAL_EVENT_EXIT"],
                "release_rule": "ONLY_EXPIRED_PROVENANCE_BOUND_TEMPORAL_GUARDS_VIA_GOVERNED_POLICY",
            },
        }
    if spx_coverage_enabled and "sp500_futures" not in participation_scope:
        previous=((previous_report or {}).get("instruments") or {}).get("sp500_futures") or {}
        spx=results["sp500_futures"]
        sample=spx_coverage_snapshot(week,history,spx["quote_fresh"],now_utc,previous.get("continuous_coverage"))
        spx["continuous_coverage"]=sample
        if sample["state"]=="DUPLICATE_OPEN":
            spx["warnings"].append("SPX_DUPLICATE_OPEN_EXPOSURE_REVIEW")
            recovery.append("sp500_futures:SPX_DUPLICATE_OPEN_EXPOSURE_REVIEW")
        elif sample["market_sampling_window"] and sample["state"]=="FLAT":
            spx["warnings"].append("SPX_CONTINUOUS_EXPOSURE_FLAT_REVIEW")
    local = now.astimezone(TZ)
    return {
        "schema_version": "wes-recursive-blocker-review-v1",
        "module_ids": ["TR-05", "LE-08", "LE-09"],
        "mode": "OBSERVE_ONLY",
        "as_of": local.isoformat(timespec="seconds"),
        "week_id": week.get("week_id"),
        "weekly_no_trade_review_required": local.weekday() == 4 and no_trade_count > 0,
        "no_trade_instruments": no_trade_count,
        "status": "RECOVERY_REQUIRED" if recovery else ("NO_TRADE_REVIEWED" if no_trade_count else "ACTIVE_POSITIONS"),
        "recovery_reasons": list(dict.fromkeys(recovery)),
        "instruments": results,
        "no_trade_not_a_system_failure": True,
        "auto_trade_forbidden": True,
        "historical_counterfactual_benefit_verified": False,
    }


def run(*, now: datetime | None = None, root: Path = ROOT) -> dict:
    now = now or datetime.now(TZ)
    iso = now.astimezone(TZ).isocalendar()
    week_id = f"{iso.year}-W{iso.week:02d}"
    weekly_dir = root / "data/investments/weekly"
    week = load(weekly_dir / f"{week_id}.json")
    if not week:
        local = now.astimezone(TZ)
        inactive = local.weekday() >= 5 or local.hour < 8
        return {"schema_version": "wes-recursive-blocker-review-v1",
                "mode": "OBSERVE_ONLY", "as_of": local.isoformat(timespec="seconds"),
                "week_id": week_id,
                "status": "INACTIVE_NO_CURRENT_WEEK" if inactive else "RECOVERY_REQUIRED",
                "recovery_reasons": [] if inactive else ["current_week_state_missing"],
                "auto_trade_forbidden": True, "instruments": {}}
    previous = [load(p) for p in sorted(weekly_dir.glob("????-W??.json"))[-9:]
                if p.stem != week_id]
    policy=load(root/"data/investments/multi_instrument_exposure_policy.json")
    participation=policy.get("weekly_paper_participation") or {}
    guards=policy.get("learning_guardrails") or {}
    scope=tuple(iid for iid in INSTRUMENTS if iid in (participation.get("scope") or [])) if (
        participation.get("enabled") is True and participation.get("policy")=="WEEKLY_PAPER_PARTICIPATION_V1"
        and participation.get("real_broker_orders") is False and guards.get("paper_trading_only") is True
        and guards.get("real_broker_orders") is False) else ()
    return evaluate(
        week,
        load(root / "data/investments/live_prices.json"),
        load(root / "data/investments/multi_instrument_exposure_state_v5.json"),
        previous,
        now=now,
        spx_coverage_enabled=("weekly_paper_participation" not in policy and (policy.get("spx_continuous_paper_exposure") or {}).get("enabled") is True),
        participation_scope=scope,
        previous_report=load(root/"data/investments/wes_blocker_learning.json"),
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("diagnose", "observe"), default="diagnose")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = run()
    if args.mode == "observe":
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                          encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 2 if args.check and report["status"] == "RECOVERY_REQUIRED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
