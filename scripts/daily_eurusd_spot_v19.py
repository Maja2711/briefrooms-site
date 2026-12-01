#!/usr/bin/env python3
"""Daily EUR/USD v1.9 — Belief-first production architecture.

Direction is decided once, after upstream adapters/Evidence/Belief Core.
Legacy v1-v1.8 modules remain for lifecycle/history compatibility only.

Production order:
Belief Core -> one final LONG/SHORT/FLAT decision -> execution admission
-> EPE verified fill -> canonical lifecycle.

A/B/C, FSE, EURUSD X, Arm A fallback and low-edge exploration have zero
production direction/timing authority in v1.9. The legacy contextual entry
learner is reset to shadow observation until it earns evidence under the new
Belief-first decision semantics.
"""
from __future__ import annotations

import copy
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from daily_engine_contract import DailyEngineOutput
import daily_eurusd_belief_decision as belief_decision
import daily_eurusd_lifecycle as lifecycle
import daily_eurusd_spot as base
import daily_eurusd_spot_v14 as v14
import daily_eurusd_spot_v16 as v16
import daily_eurusd_spot_v18 as v18
import investments_wes_macro_belief as legacy_macro_context
import daily_eurusd_decision_record as decision_record
import daily_eurusd_production_policy as production_policy
import daily_eurusd_reentry_safety as reentry_safety
import daily_eurusd_bollinger_h1 as bollinger_h1
import daily_eurusd_regime_policy as regime_policy
import daily_eurusd_flip_guard as flip_guard
import daily_eurusd_bollinger_d1 as bollinger_d1
import daily_eurusd_bollinger_touch as bollinger_touch
import daily_eurusd_macro_event_risk as macro_event_risk

ENGINE_VERSION = decision_record.ENGINE_VERSION
ENTRY_THESIS_SOURCE_FAMILY = "NATIVE_BELIEF_FIRST"
_epe_prepare = base.prepare_entry_candidate
_v18_open_output = v18._open_output
_v18_closed_output = v18._closed_output
_cycle_context: dict[str, Any] | None = None


def _policy_state(when: datetime) -> Mapping[str, Any]:
    return (_cycle_context or {}).get("policy_state") or production_policy.default_state(when)


def _decision_manifest(candidate: DailyEngineOutput) -> dict[str, Any]:
    metadata = dict(candidate.metadata)
    final = metadata.get("final_decision") or {}
    when = belief_decision._parse_time((final.get("provenance") or {}).get("created_at") or candidate.timestamp)
    if not metadata.get("production_policy"):
        metadata["production_policy"] = production_policy.policy_context(
            _policy_state(when), score=float(final.get("score", candidate.score)),
            direction=str(final.get("direction", candidate.direction)), observed_at=when,
        )
    return decision_record.make_manifest(
        {**candidate.to_dict(), "metadata": metadata},
        snapshot_sha256=metadata["market_snapshot_sha256"],
    )


def _clone(
    output: DailyEngineOutput,
    *,
    direction: str | None = None,
    entry: float | None | object = ...,
    stop: float | None | object = ...,
    target: float | None | object = ...,
    status: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> DailyEngineOutput:
    return DailyEngineOutput(
        instrument=output.instrument,
        timestamp=output.timestamp,
        direction=direction if direction is not None else output.direction,
        score=float(output.score),
        confidence=float(output.confidence),
        entry=output.entry if entry is ... else entry,
        stop=output.stop if stop is ... else stop,
        target=output.target if target is ... else target,
        horizon="intraday_to_27h",
        engine_version=ENGINE_VERSION,
        status=status or output.status,
        decision_mode="WITH",
        metadata=dict(metadata if metadata is not None else output.metadata),
    ).validate()


def _market_geometry(snapshot: Any, direction: str) -> tuple[float | None, float | None, float | None]:
    rows = list((getattr(snapshot, "bars", {}) or {}).get(base.EURUSD) or [])
    if not rows or direction not in {"LONG", "SHORT"}:
        return None, None, None
    atr = base._atr(rows)
    if atr is None or float(atr) <= 0:
        return None, None, None
    entry = float(rows[-1].close)
    risk = max(float(atr) * 1.35, entry * 0.0027)
    reward_risk = 1.8
    if direction == "LONG":
        return round(entry, 5), round(entry - risk, 5), round(entry + reward_risk * risk, 5)
    return round(entry, 5), round(entry + risk, 5), round(entry - reward_risk * risk, 5)


def fetch_snapshot(client: Any | None = None) -> Any:
    """Fetch only the direct EUR/USD market fact needed after final Belief synthesis.

    UUP/TLT and all other explanatory inputs belong upstream in the adapter /
    Evidence / Belief pipeline and are intentionally not fetched by the
    production decision runtime.
    """
    client = client or base.YahooChartClient(timeout=15)
    bars = {base.EURUSD: client.bars(base.EURUSD, "10d", "30m")}
    return base.MarketSnapshot(bars)


def _execution_admission(
    candidate: DailyEngineOutput,
    history: Mapping[str, Any] | None,
    *,
    observed_at: datetime,
    market_context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    reasons: list[str] = []
    details: dict[str, Any] = {
        "final_direction_preserved": candidate.direction,
        "direction_mutation_allowed": False,
    }

    bollinger = (candidate.metadata or {}).get("bollinger_h1") or {}
    details["bollinger_h1"] = dict(bollinger)
    # Belief alone creates the direction; admission may only veto a weak flip.
    flip = flip_guard.flip_confirmation(
        candidate.to_dict(), history, observed_at,
        previous_state=(_cycle_context or {}).get("prior_flip_confirmation"),
    )
    whipsaw = flip_guard.cross_direction_whipsaw(
        candidate.to_dict(), history, observed_at, bollinger,
    )
    details["belief_flip_confirmation"] = flip
    details["cross_direction_whipsaw"] = whipsaw
    if flip.get("allowed") is not True:
        reasons.append("belief_flip_" + str(flip.get("reason") or "unconfirmed"))
    if whipsaw.get("allowed") is not True:
        reasons.append("cross_direction_" + str(whipsaw.get("reason") or "whipsaw"))
    # H1 is the declared PRIMARY entry timeframe. A missing, stale or
    # unverified H1 signal must not silently bypass the technical gate.
    # This affects NEW entries only; existing position exits stay independent.
    if candidate.direction in {"LONG", "SHORT"}:
        if bollinger.get("available") is not True:
            reasons.append("bollinger_h1_" + str(bollinger.get("reason") or "unverified"))
        elif bollinger.get("allowed") is not True:
            reasons.append("bollinger_h1_" + str(bollinger.get("reason") or "not_aligned"))

    mtf = (candidate.metadata or {}).get("multi_timeframe") or {}
    risk_plan = (candidate.metadata or {}).get("h1_volatility_geometry") or {}
    details["multi_timeframe"] = dict(mtf)
    details["h1_volatility_geometry"] = dict(risk_plan)
    if candidate.direction in {"LONG", "SHORT"} and mtf.get("available") is not True:
        reasons.append("mtf_" + str(mtf.get("reason") or "unverified"))
    elif mtf.get("available") is True and mtf.get("block_new_entry") is True:
        reasons.append("mtf_" + str(mtf.get("strategy") or "not_admitted").lower())
    if risk_plan.get("allowed") is False:
        reasons.append("mtf_volatility_geometry_unfavorable")

    # In an independently confirmed STRONG_TREND, hourly price location owns
    # entry timing; a previous D1 touch must not demand a large 50% D1
    # retracement forever. The original D1 touch state remains untouched.
    # Absent qualified fresh H1 + coherent D1, retain the legacy D1 veto.
    d1_touch = (candidate.metadata or {}).get("bollinger_d1_touch") or {}
    details["bollinger_d1_touch"] = dict(d1_touch)
    h1_priority = regime_policy.strong_h1_entry_priority(
        bollinger, mtf, (candidate.metadata or {}).get("bollinger_d1") or {},
        d1_touch, candidate.direction, observed_at,
    )
    details["strong_h1_entry_priority"] = h1_priority
    if h1_priority.get("active") is True and h1_priority.get("entry_location_allowed") is not True:
        reasons.append("h1_strong_trend_waiting_for_hourly_pullback")
    if h1_priority.get("replaces_d1_touch_veto") is not True:
        if candidate.direction == "LONG" and d1_touch.get("upper_long_blocked") is True:
            reasons.append("bollinger_d1_upper_touch_waiting_for_half_retracement")
        if candidate.direction == "SHORT" and d1_touch.get("lower_short_blocked") is True:
            reasons.append("bollinger_d1_lower_touch_waiting_for_half_retracement")
    if d1_touch.get("processing_error"):
        reasons.append("bollinger_d1_touch_state_unverified")

    # Owner-authorized bounded paper timing route, never a new direction.
    pullback = bollinger_h1.trend_pullback_proof(
        bollinger, mtf, (candidate.metadata or {}).get("final_decision") or {},
        candidate.direction, observed_at, (_cycle_context or {}).get("monitor_bars") or [])
    details["h1_trend_pullback"] = pullback
    if pullback.get("allowed") is True:
        timing_only = {
            "bollinger_h1_h1_range_middle_whipsaw", "bollinger_h1_h1_middle_break_unconfirmed",
            "bollinger_h1_h1_trend_not_confirmed", "mtf_wait_transition", "mtf_wait_range_edge",
            "bollinger_d1_lower_touch_waiting_for_half_retracement",
            "bollinger_d1_upper_touch_waiting_for_half_retracement",
        }
        removed = [reason for reason in reasons if reason in timing_only]
        reasons = [reason for reason in reasons if reason not in timing_only]
        pullback["replaced_timing_vetoes"] = removed

    calendar = belief_decision.calendar_safety(
        observed_at=observed_at,
        decision=(candidate.metadata or {}).get("final_decision") or {},
    )
    details["belief_calendar_safety"] = calendar
    if calendar.get("blocked") is True:
        reasons.append(str(calendar.get("reason") or "belief_calendar_safety_block"))

    # Re-use only the history/thesis-change part of the legacy re-entry guard.
    # v1.8 allowed macro/event side channels to count as "fresh external
    # evidence" and release a cross-family guard. Under Belief-first v1.9 all
    # such directional evidence must already have reached CF-07 before the
    # final decision, so remove those side-channel fields for this admission
    # check. They remain available later for open-position risk management.
    guard_metadata = dict(candidate.metadata)
    guard_metadata.pop("belief_macro", None)
    guard_metadata.pop("event_intelligence", None)
    guarded = v16._apply_same_thesis_guard(
        _clone(candidate, metadata=guard_metadata),
        history,
        source_family=ENTRY_THESIS_SOURCE_FAMILY,
    )
    guard_meta = (guarded.metadata or {}).get("same_thesis_reentry_guard") or {}
    details["same_thesis_reentry_guard"] = dict(guard_meta)
    family = production_policy.regime_family(mtf, candidate.direction)
    details["regime_family"] = family
    details["agent_reflection"] = production_policy.reflection_context(
        _policy_state(observed_at), (candidate.metadata or {}).get("final_decision") or {},
        observed_at=observed_at, regime_family_id=family,
    )

    # Price-location safety may veto the native direction; it never creates it.
    context = market_context
    if context is None:
        runtime_context = _cycle_context or {}
        try:
            if reentry_safety.latest_loss(history, candidate.direction, observed_at) is not None:
                market_client = runtime_context.get("market_client")
                if market_client is not None:
                    context = {
                        "daily_bars": market_client.bars(base.EURUSD, "2y", "1d"),
                        "minute_bars": runtime_context.get("monitor_bars") or [],
                    }
        except Exception as exc:
            context = {"source_error": type(exc).__name__}
    state = _policy_state(observed_at)
    criteria_context = production_policy.reentry_context(state, observed_at)
    technical = reentry_safety.evaluate(
        candidate.to_dict(), history, observed_at=observed_at, market_context=context,
        criteria=criteria_context["criteria"],
    )
    # Outside the learned post-loss scope, retain the existing thesis guard.
    thesis_allowed = (reentry_safety.thesis_allows(guard_meta, criteria_context["criteria"])
                      if technical.get("required") else not guard_meta.get("blocked"))
    details["same_thesis_reentry_guard"]["effective_allowed"] = thesis_allowed
    details["same_thesis_reentry_guard"]["criteria_policy"] = criteria_context["version_id"]
    if not thesis_allowed:
        reasons.append(str(guard_meta.get("reason") or "same_thesis_reentry_blocked"))
    details["reentry_policy"] = criteria_context
    evaluations = {}
    for key, criteria in production_policy.reentry_contenders(state, observed_at).items():
        proof = technical if key == criteria_context["version_id"] else reentry_safety.evaluate(
            candidate.to_dict(), history, observed_at=observed_at, market_context=context, criteria=criteria)
        thesis = (reentry_safety.thesis_allows(guard_meta, criteria)
                  if proof.get("required") else not guard_meta.get("blocked"))
        evaluations[key] = {"technical": proof, "thesis_allowed": thesis,
                            "allowed": bool(not calendar.get("blocked") and proof.get("allowed") is True and thesis)}
    details["reentry_policy_evaluations"] = evaluations
    details["reentry_research_eligible"] = bool(technical.get("required") and not calendar.get("blocked")
                                                and any(row["allowed"] for row in evaluations.values()))
    details["post_loss_technical_guard"] = technical
    if technical.get("allowed") is not True:
        reasons.append(str(technical.get("reason") or "post_loss_technical_admission_blocked"))

    # Four distinct *non-Bollinger* evidence groups must independently support
    # a qualified strong H1 entry. H1 Bollinger is a separate price-location
    # safety factor, never a fourth vote and never direction authority.
    # Sparse/mocked legacy contexts remain subject to existing fail-closed gates
    # but cannot manufacture a calibrated multifactor verdict.
    quality = regime_policy.multifactor_entry_review(
        (candidate.metadata or {}).get("final_decision") or {},
        bollinger, (candidate.metadata or {}).get("bollinger_d1") or {},
        mtf, risk_plan, h1_priority,
        (candidate.metadata or {}).get("band_reversal_review") or {},
        candidate.direction, candidate.entry, candidate.stop, candidate.target,
        observed_at,
    )
    details["entry_multifactor"] = quality
    if quality.get("enforce") is True:
        if quality.get("status") == "MULTIFACTOR_EVIDENCE_UNVERIFIED":
            reasons.append("entry_multifactor_required_evidence_unverified")
        elif quality.get("status") == "WAIT_MULTIFACTOR":
            reasons.append("entry_multifactor_independent_confirmation_insufficient")

    allowed = candidate.direction in {"LONG", "SHORT"} and not reasons
    return {
        "allowed": allowed,
        "status": "ALLOWED" if allowed else "BLOCKED",
        "reasons": reasons,
        **details,
    }


def _h1_market_history_range() -> str:
    """Private Saxo H1 uses verified recent 30m candles.

    Admission requires 34 completed H1 hours, NOT 60 calendar days.
    Chart pagination beyond 1200 30m samples has a demonstrated material
    overlap inconsistency. Never silently accept or stitch that history.
    Public legacy and injected-test client semantics remain untouched.
    """
    if (os.environ.get("SAXO_PRIVATE_PRIMARY") == "1"
            and os.environ.get("SAXO_CHART_PRIMARY") == "1"):
        return "10d"
    return "60d"


def build_output(
    snapshot: Any,
    history: Mapping[str, Any] | None = None,
    *,
    allow_entry: bool = True,
) -> DailyEngineOutput:
    rows = list((getattr(snapshot, "bars", {}) or {}).get(base.EURUSD) or [])
    if not rows:
        raise ValueError("EUR/USD market series is required for timestamp and risk geometry")
    # The bar carries market observation time; the decision has its own native
    # creation time. A completed 30m bar must not backdate current Evidence.
    observed_at = ((_cycle_context or {}).get("decision_at")
                   or rows[-1].timestamp.astimezone(timezone.utc))

    state, consumer_meta = belief_decision.load_effective_state(observed_at=observed_at)
    decision = belief_decision.synthesize(
        state,
        observed_at=observed_at,
        authoritative_consumer=consumer_meta,
    )
    decision["epistemic_consumer"] = dict(consumer_meta)
    direction = str(decision["direction"])
    entry, stop, target = _market_geometry(snapshot, direction)

    # If Belief direction is valid but current market geometry cannot be built,
    # fail closed. Geometry is an execution prerequisite, not a second direction.
    geometry_ok = direction == "FLAT" or all(value is not None for value in (entry, stop, target))
    if not geometry_ok:
        decision = {
            **decision,
            "direction": "FLAT",
            "reasons": [*list(decision.get("reasons") or []), "market_geometry_unavailable"],
        }
        direction = "FLAT"
        entry = stop = target = None

    # synthesize() emits provenance for its own complete payload, but v1.9 adds
    # authoritative consumer diagnostics and may fail closed on execution geometry.
    # Re-seal only metadata after those additions; decision logic is unchanged.
    decision = belief_decision.attach_decision_provenance(
        decision,
        state,
        observed_at=observed_at,
        authoritative_consumer=consumer_meta,
    )

    # Fetch sufficient completed H1 history independently of the risk-geometry snapshot.
    # Keep this optional until verified against real feed timestamps and CI fixtures.
    try:
        client = (_cycle_context or {}).get("market_client")
        h1_rows = client.bars(base.EURUSD, _h1_market_history_range(), "30m") if client is not None else []
        bollinger = bollinger_h1.evaluate(h1_rows, direction, observed_at,
                                         minute_bars=(_cycle_context or {}).get("monitor_bars")) if h1_rows else {
            "available": False, "reason": "h1_history_not_available", "role": "PRIMARY_TECHNICAL"}
    except (ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
        bollinger = {"available": False, "reason": "h1_history_fetch_failed",
                     "error_type": type(exc).__name__, "role": "PRIMARY_TECHNICAL"}
    # D1 provides read-only, auxiliary trend context; never blocks admission.
    try:
        client = (_cycle_context or {}).get("market_client")
        daily_bars = client.bars(base.EURUSD, "6mo", "1d") if client is not None else []
        d1_context = bollinger_d1.evaluate(daily_bars, observed_at)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
        d1_context = {"available": False, "reason": "daily_context_fetch_failed",
                      "error_type": type(exc).__name__, "role": "AUXILIARY_TECHNICAL"}
    # Independently review a potential Bollinger reversal in BOTH H1 directions.
    # This is research evidence only: a D1 lower-band extension cannot turn
    # a native Belief SHORT into a LONG or create a synthetic executable fill.
    try:
        h1_proof_rows = h1_rows if "h1_rows" in locals() else []
        if not h1_proof_rows:
            h1_long = h1_short = {"available": False, "reason": "h1_history_not_available"}
        else:
            h1_long = (bollinger if direction == "LONG" else
                       bollinger_h1.evaluate(h1_proof_rows, "LONG", observed_at,
                           minute_bars=(_cycle_context or {}).get("monitor_bars")))
            h1_short = (bollinger if direction == "SHORT" else
                        bollinger_h1.evaluate(h1_proof_rows, "SHORT", observed_at,
                            minute_bars=(_cycle_context or {}).get("monitor_bars")))
        band_reversal_review = regime_policy.review_band_reversal(
            direction, h1_long, h1_short, d1_context, observed_at)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
        band_reversal_review = {
            "schema_version": "eurusd-daily-band-reversal-review-v1",
            "mode": "RESEARCH_ONLY", "status": "UNVERIFIED",
            "reason": "reversal_review_failed:" + type(exc).__name__,
            "direction_authority": False, "admission_authority": False,
            "execution_authority": False, "historical_fill_inference": False,
        }
    # Multi-timeframe policy consumes ONLY as-of closed H1 and D1; W1 is
    # assembled from completed D1 and can neither vote direction nor admit.
    try:
        mtf = regime_policy.evaluate(h1_rows if 'h1_rows' in locals() else [],
                                     daily_bars if 'daily_bars' in locals() else [],
                                     bollinger, d1_context, direction, observed_at)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
        mtf = {"available": False, "strategy": "UNVERIFIED",
               "reason": "mtf_evaluation_failed:" + type(exc).__name__,
               "direction_authority": False}
    # Independent research comparison: W1/D1 trend vs the actual native
    # decision, including FLAT. Never feed this back into Belief or admission.
    daily_trend=(mtf.get("d1") or {}).get("trend")
    hypothesis=("SHORT" if daily_trend=="DOWN" else "LONG" if daily_trend=="UP" else None)
    comparison={"mode":"RESEARCH_ONLY","available":False,"hypothesis":hypothesis,
                "native_direction":direction,"observed_at":observed_at.isoformat(),
                "direction_authority":False,"admission_authority":False,"execution_authority":False}
    if hypothesis is not None:
        h1_context=locals().get("h1_short" if hypothesis=="SHORT" else "h1_long") or {}
        proof=bollinger_h1.trend_pullback_proof(h1_context,mtf,decision,hypothesis,observed_at,
            (_cycle_context or {}).get("monitor_bars") or [],research_only=True)
        comparison.update(available=proof.get("available") is True,
            signal_confirmed=proof.get("signal_confirmed") is True,
            native_alignment=("ALIGNED" if direction==hypothesis else "FLAT" if direction=="FLAT" else "OPPOSED"),
            proof=proof)
    risk_plan = regime_policy.geometry(mtf, entry, stop, target, direction, bollinger) if (
        entry is not None and stop is not None and target is not None) else {
            "applied": False, "allowed": False, "reason": "no_native_direction"}
    if risk_plan.get("applied") is True:
        # New-entry only; the paper EPE still performs its mandatory recenter
        # and quote verification. Never alter open/historical SL/TP.
        stop, target = risk_plan["stop"], risk_plan["target"]

    # Evaluate touches even with Belief FLAT, preserving state in the output.
    try:
        d1_touch = bollinger_touch.update(
            d1_context, (_cycle_context or {}).get("monitor_bars") or [], observed_at,
            previous_state=(_cycle_context or {}).get("prior_bollinger_touch_state"),
        )
    except (ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
        prior = (_cycle_context or {}).get("prior_bollinger_touch_state") or {}
        d1_touch = {
            "available": False, "processing_error": type(exc).__name__,
            "upper_long_blocked": (prior.get("upper") or {}).get("blocked") is True,
            "lower_short_blocked": (prior.get("lower") or {}).get("blocked") is True,
            "state": dict(prior), "direction_mutation_allowed": False,
            "opens_trade": False,
        }
    legacy_learning = lifecycle.learning_state(list((history or {}).get("trades") or []))
    metadata: dict[str, Any] = {
        "market_snapshot_sha256": decision_record.market_snapshot_hash(snapshot),
        "bollinger_h1": bollinger,
        "bollinger_d1": d1_context,
        "band_reversal_review": band_reversal_review,
        "multi_timeframe": mtf,
        "h1_volatility_geometry": risk_plan,
        "bollinger_d1_touch": d1_touch,
        "market": "FX_SPOT",
        "currency_pair": "EUR/USD",
        "rollout_stage": "paper",
        "decision_source": "NATIVE",
        "belief": {
            "mode": "WITH",
            "decision_influence": True,
            "source": "CF-07 Epistemic Consumer Interface over BriefRooms Belief Core",
            "consumer": "DAILY_EURUSD",
            "trade_execution_authority": False,
        },
        "belief_pipeline": {
            "architecture": "BELIEF_FIRST_V1",
            "order": [*decision["routing"][:-1], "EPISTEMIC_CONSUMER_INTERFACE", decision["routing"][-1]],
            "consumer_contract": consumer_meta.get("contract"),
            "consumer_available": consumer_meta.get("available"),
            "raw_market_direction_before_belief": False,
            "final_decision_after_belief": True,
            "missing_data_is_neutral_vote": False,
        },
        "final_decision": dict(decision),
        "candidate": {
            "source": "NATIVE",
            "direction": direction,
            "score": float(decision["score"]),
            "confidence": float(decision["confidence"]),
            "accepted": bool(direction in {"LONG", "SHORT"} and allow_entry),
            "gate_reasons": (
                []
                if direction in {"LONG", "SHORT"} and allow_entry
                else ["entry_disabled_this_cycle"]
                if not allow_entry
                else list(decision.get("reasons") or [])
            ),
        },
        "direction_authority": {
            "owner": "NATIVE_DAILY_EURUSD_BELIEF_FIRST_DECISION_ENGINE",
            "single_owner": True,
            "source": "NATIVE_BELIEF_FIRST",
            "epistemic_input": "BELIEF_CORE_CF07",
            "direction": direction,
            "allowed": True,
            "rule": "Final LONG/SHORT/FLAT is synthesized only after Belief Core; no shadow/fallback may manufacture direction.",
        },
        "shadow_boundary": {
            "A_B_C": {"production_direction_authority": False, "production_timing_authority": False},
            "FSE": {"production_direction_authority": False, "production_timing_authority": False},
            "EURUSD_X": {"production_direction_authority": False, "production_timing_authority": False},
            "BAND_REVERSAL_REVIEW": {"production_direction_authority": False, "production_timing_authority": False},
            "A_TECHNICAL_FALLBACK": {"production_direction_authority": False},
            "LOW_EDGE_LEARNING_EXPLORATION": {"production_direction_authority": False},
        },
        "contextual_entry_policy": {
            "mode": "LEGACY_V18_CONTEXTUAL_LEARNER",
            "status": "SHADOW_AFTER_BELIEF_FIRST_MIGRATION",
            "decision_influence": False,
            "direction_mutation_allowed": False,
            "timing_mutation_allowed": False,
            "reason": "Legacy learner was trained under pre-v1.9 decision semantics; production authority reset prospectively.",
            "FSE_production_influence": False,
        },
        "same_thesis_reentry_guard": {
            "enabled": True,
            "evaluated": False,
            "blocked": False,
            "reason": "no_directional_candidate" if direction == "FLAT" else "awaiting_execution_admission",
            "direction_mutation_allowed": False,
        },
        "learning": {
            **legacy_learning,
            "production_direction_learning_applied": False,
            "note": "Legacy local adaptive weights remain audit history only; v1.9 direction consumes Belief Core.",
        },
        "risk": {
            "owner_direction_review":comparison,
            "market_observed_at": rows[-1].timestamp.isoformat().replace("+00:00", "Z"),
            "market_reference_mid": float(rows[-1].close),
            "atr_30m_at_decision": base._atr(rows),
            "atr_30m_window": 26,
            "atr_multiple": 1.35,
            "risk_floor_percent": 0.0027,
            "reward_risk": 1.8,
            "multi_timeframe_version": regime_policy.VERSION,
            "strategy_at_decision": mtf.get("strategy"),
            "hourly_mean_high_low_pips": (mtf.get("h1_volatility") or {}).get("mean_high_low_pips"),
            "hourly_median_high_low_pips": (mtf.get("h1_volatility") or {}).get("median_high_low_pips"),
            "volatility_stop_target_applied": risk_plan.get("applied") is True,
            "soft_horizon_hours": 24.0,
            "hard_horizon_hours": 27.0,
        },
        "data": {
            "market_geometry_source": "EURUSD 30m market snapshot",
            "directional_evidence_source": "BELIEF_CORE_CF07",
            "executable_bid_ask_available": False,
        },
    }

    # Preserve the macro fast lane only for open-position/risk-management
    # consumers. It is explicitly NOT a source of v1.9 final direction.
    try:
        risk_context = legacy_macro_context.context(observed_at)
    except Exception:
        risk_context = {"available": False, "reason": "risk_context_unavailable"}
    metadata["belief_macro"] = {
        **dict(risk_context),
        "direction_decision_influence": False,
        "role": "OPEN_POSITION_RISK_ONLY",
    }
    metadata["central_bank_event_risk"] = macro_event_risk.assess_central_bank_position(
        None, rows, (_cycle_context or {}).get("decision_at") or observed_at,
    )

    provisional = DailyEngineOutput(
        instrument="EUR/USD",
        timestamp=observed_at.isoformat().replace("+00:00", "Z"),
        direction=direction,
        score=float(decision["score"]),
        confidence=float(decision["confidence"]),
        entry=entry,
        stop=stop,
        target=target,
        horizon="intraday_to_27h",
        engine_version=ENGINE_VERSION,
        status="SIGNAL" if direction in {"LONG", "SHORT"} and allow_entry else "NO_TRADE",
        decision_mode="WITH",
        metadata=v14._with_dynamic_metadata(metadata),
    ).validate()

    if allow_entry and provisional.direction in {"LONG", "SHORT"}:
        md = dict(provisional.metadata)
        md["execution_admission"] = _execution_admission(
            provisional,
            history,
            observed_at=observed_at,
        )
        # Persist a prospective first-seen Belief snapshot even on NO_TRADE.
        # Never rewrite historical decisions or create an implicit new signal.
        md["belief_flip_confirmation"] = (
            md["execution_admission"].get("belief_flip_confirmation") or {}
        ).get("state")
        guard = (md["execution_admission"].get("same_thesis_reentry_guard") or {})
        if guard:
            md["same_thesis_reentry_guard"] = dict(guard)
        md["post_loss_technical_guard"] = dict(md["execution_admission"]["post_loss_technical_guard"])
        provisional = _clone(provisional, metadata=md)
    elif not allow_entry:
        md = dict(provisional.metadata)
        md["execution_admission"] = {
            "allowed": False,
            "status": "DISABLED",
            "reasons": ["entry_disabled_this_cycle"],
            "final_direction_preserved": provisional.direction,
            "direction_mutation_allowed": False,
        }
        provisional = _clone(provisional, metadata=md)

    return provisional


def _execution_blocked_output(candidate: DailyEngineOutput) -> DailyEngineOutput:
    metadata = dict(candidate.metadata)
    final = dict(metadata.get("final_decision") or {})
    metadata["execution_blocked_decision"] = {
        "direction": final.get("direction", candidate.direction),
        "score": final.get("score", candidate.score),
        "confidence": final.get("confidence", candidate.confidence),
        "preserved": True,
    }
    candidate_meta = dict(metadata.get("candidate") or {})
    candidate_meta["accepted"] = False
    candidate_meta["gate_reasons"] = list(dict.fromkeys([
        *list(candidate_meta.get("gate_reasons") or []),
        *list((metadata.get("execution_admission") or {}).get("reasons") or []),
    ]))
    metadata["candidate"] = candidate_meta
    return _clone(
        candidate,
        direction="FLAT",
        entry=None,
        stop=None,
        target=None,
        status="NO_TRADE",
        metadata=metadata,
    )


def prepare_entry_candidate(
    candidate: DailyEngineOutput,
    monitor_bars: Any,
    observed_at: datetime,
) -> DailyEngineOutput:
    if candidate.direction not in {"LONG", "SHORT"}:
        return candidate
    admission = copy.deepcopy((candidate.metadata or {}).get("execution_admission") or {})
    canonical_allowed = admission.get("allowed") is True
    research = admission.get("reentry_research_eligible") is True
    if not canonical_allowed and not research:
        return _execution_blocked_output(candidate)

    # The existing EPE only obtains verified paper geometry; it does not place
    # an order. A research-only probe always returns FLAT to the position writer.
    prepared = _epe_prepare(candidate, monitor_bars, observed_at)
    if prepared.direction not in {"LONG", "SHORT"}:
        metadata = dict(prepared.metadata)
        metadata.setdefault("execution_blocked_decision", {
            "direction": candidate.direction, "score": candidate.score,
            "confidence": candidate.confidence, "preserved": True,
        })
        return _clone(prepared, metadata=metadata)
    prepared = _clone(prepared)
    metadata = dict(prepared.metadata)
    execution = metadata.get("execution_price_engine") or {}
    proof = admission.get("post_loss_technical_guard") or {}
    execution_reason = reentry_safety.check_execution(proof, execution) if canonical_allowed else None
    if execution_reason:
        canonical_allowed = False
        admission.update(allowed=False, status="BLOCKED", reasons=[execution_reason])
    # Outer-band fills demand tighter two-source proof than trend entries.
    # A live 1m bounce cannot authorize a displaced EPE fill.
    edge = (admission.get("bollinger_h1") or {}).get("range_edge_entry") or {}
    if canonical_allowed and edge.get("allowed") is True:
        reason = None
        try:
            gap = float(execution["cross_feed_difference_pips"])
            fill = float(execution["fill_price"])
            lower, upper = float(edge["lower"]), float(edge["upper"])
            width = upper - lower
            if width <= 0 or not 0 <= gap <= 2.5:
                reason = "range_edge_cross_feed_unverified"
            elif candidate.direction == "LONG" and not lower - .0001 <= fill <= lower + .12 * width:
                reason = "range_edge_long_fill_outside_zone"
            elif candidate.direction == "SHORT" and not upper - .12 * width <= fill <= upper + .0001:
                reason = "range_edge_short_fill_outside_zone"
        except (KeyError, ValueError, TypeError):
            reason = "range_edge_epe_geometry_missing"
        if reason:
            canonical_allowed = False
            admission.update(allowed=False, status="BLOCKED", reasons=[reason])

    pullback = admission.get("h1_trend_pullback") or {}
    if canonical_allowed and pullback.get("allowed") is True and pullback.get("replaced_timing_vetoes"):
        try:
            gap=float(execution["cross_feed_difference_pips"])
            fill=float(execution["fill_price"])
            proof=float(pullback["proof_price"])
            stamp=belief_decision._parse_time(pullback["mark_completed_at"])
            verified=belief_decision._parse_time(execution["verified_at"])
            valid=(0<=gap<=2.5 and abs(fill-proof)<=.0003
                   and float(pullback["zone_low"])<=fill<=float(pullback["zone_high"])
                   and timedelta(0)<=verified-stamp<=timedelta(minutes=3))
        except (ValueError,TypeError,KeyError,ArithmeticError):
            valid=False
        if not valid:
            canonical_allowed=False
            execution_reason="trend_pullback_epe_stale_or_outside_zone"
            admission.update(allowed=False,status="BLOCKED",reasons=[execution_reason])

    evaluations = copy.deepcopy(admission.get("reentry_policy_evaluations") or {})
    for evaluation in evaluations.values():
        error = reentry_safety.check_execution(evaluation["technical"], execution)
        evaluation["execution_allowed"] = error is None
        evaluation["execution_reason"] = error
        evaluation["allowed"] = bool(evaluation["allowed"] and error is None)
    admission["reentry_policy_evaluations"] = evaluations
    research = bool(research and any(row["allowed"] for row in evaluations.values()))
    if not canonical_allowed and not research:
        return _execution_blocked_output(_clone(prepared, metadata={**metadata, "execution_admission": admission}))

    context = production_policy.policy_context(_policy_state(observed_at),
        score=prepared.score, direction=prepared.direction,
        observed_at=belief_decision._parse_time(prepared.timestamp))
    metadata["production_policy"] = context
    if context.get("allowed") is not True:
        canonical_allowed = False
        admission.update(allowed=False, status="POLICY_FILTERED", reasons=["production_admission_policy_margin"])
    else:
        admission["allowed"] = canonical_allowed
    metadata["execution_admission"] = admission
    prepared = _clone(prepared, metadata=metadata)
    manifest = _decision_manifest(prepared)
    metadata["decision_manifest"] = manifest
    prepared = _clone(prepared, metadata=metadata)
    position = _create_position_v19(prepared.to_dict())
    if _cycle_context is not None:
        state = _cycle_context["policy_state"]
        frozen_at = (datetime.now(timezone.utc) if _cycle_context.get("live")
                     else max(_cycle_context["decision_at"], belief_decision._parse_time(prepared.timestamp)))
        # Freeze against the position actually persisted by the lifecycle writer.
        if (candidate.metadata.get("execution_admission") or {}).get("allowed") is True and not execution_reason:
            state, _ = production_policy.freeze_case(
                state, decision_manifest=manifest, position=position,
                score=prepared.score, now=frozen_at,
                slices={"session": _session(prepared.timestamp), "macro": "clear",
                        "regime_family": production_policy.regime_family(
                            (admission.get("multi_timeframe") or {}),
                            prepared.direction)})
            _cycle_context["policy_state"] = state
        if context.get("allowed") is True and evaluations:
            state = production_policy.freeze_reentry_case(
                state, manifest=manifest, position=position, evaluations=evaluations,
                canonical_admitted=canonical_allowed, now=frozen_at)
        _cycle_context["policy_state"] = state
    if not canonical_allowed:
        return _execution_blocked_output(prepared)
    return prepared


def _create_position_v19(payload: Mapping[str, Any]) -> dict[str, Any]:
    # Construct explicitly instead of inheriting mutable global hook chains.
    # Legacy isolated callers keep their own version/contract; they never gain
    # new-policy eligibility or a reconstructed manifest.
    position = v14.normalize_position(lifecycle.create_position(payload)) or {}
    if payload.get("engine_version") != ENGINE_VERSION:
        return position
    position["engine_version"] = ENGINE_VERSION
    metadata = payload.get("metadata") or {}
    execution = metadata.get("execution_price_engine") or {}
    if (execution.get("verified") is not True or execution.get("status") != "VERIFIED_FILL"
            or execution.get("execution_cost_contract") != lifecycle.EXECUTION_COST_CONTRACT):
        raise ValueError("verified EPE is required before production admission")
    position["execution_price_engine"] = copy.deepcopy(execution)
    position.update(decision_source="NATIVE", learning_eligible=True, learning_namespace="NATIVE")
    position["entry_thesis"] = v16._entry_thesis_from_payload(payload)
    manifest = metadata.get("decision_manifest")
    if not isinstance(manifest, Mapping):
        raise ValueError("native production manifest is required before admission")
    decision_record.validate_manifest(manifest)
    position["decision_manifest"] = copy.deepcopy(manifest)
    thesis = dict(position.get("entry_thesis") or {})
    thesis.update({"source_family": ENTRY_THESIS_SOURCE_FAMILY, "decision_id": manifest["decision_id"],
        "policy_version_id": manifest["policy_version_id"], "manifest_sha256": manifest["manifest_sha256"]})
    position["entry_thesis"] = thesis
    return position


def _session(stamp: str) -> str:
    hour = belief_decision._parse_time(stamp).hour
    return "ASIA" if hour < 7 else "EUROPE" if hour < 13 else "US" if hour < 21 else "LATE"


def _fx_open(stamp: datetime) -> bool:
    local = stamp.astimezone(ZoneInfo("America/New_York"))
    return (local.weekday() < 4 or (local.weekday() == 4 and local.hour < 17)
            or (local.weekday() == 6 and local.hour >= 17))


def _counterfactual_evaluator(bars: Any, metadata: Mapping[str, Any], now: datetime):
    """Return a prospective, non-executable reference-lifecycle evaluator.

    Only an admission frozen before its market path may enter this evaluator.
    Historical retrieval resolves that frozen counterfactual; it never creates
    a canonical fill or replaces a real trade outcome.
    """
    rows = sorted(bars, key=lambda bar: bar.timestamp)
    def evaluate(position: Mapping[str, Any], case: Mapping[str, Any]) -> dict[str, Any]:
        opened = belief_decision._parse_time(position.get("opened_at"))
        if opened is None or not rows:
            return {"coverage_complete": False, "reason": "missing_reference_path"}
        first_minute = opened.replace(second=0, microsecond=0) + timedelta(minutes=1)
        if now < first_minute:
            return {"coverage_complete": True, "position": dict(position), "closed_trade": None,
                    "reason": "awaiting_first_forward_observation"}
        available = [bar for bar in rows if opened < bar.timestamp <= now]
        if not available and not _fx_open(now):
            return {"market_open": False, "coverage_complete": False}
        if not available:
            return {"coverage_complete": False, "reason": "reference_path_stale"}
        stale = _fx_open(now) and (now - available[-1].timestamp).total_seconds() > 180
        last_minute = min(now - timedelta(minutes=1), available[-1].timestamp).replace(second=0, microsecond=0)
        observed_minutes = {bar.timestamp.replace(second=0, microsecond=0) for bar in available}
        cursor = first_minute
        missing_at = None
        while cursor <= last_minute:
            if _fx_open(cursor) and cursor not in observed_minutes:
                missing_at = cursor
                break
            cursor += timedelta(minutes=1)
        reference = copy.deepcopy(dict(position))
        # Management information is usable only once it existed by the market
        # timestamp being evaluated. Current metadata is retained for the next
        # observation, rather than applied to an earlier candle retroactively.
        if missing_at is not None:
            available = [bar for bar in available if bar.timestamp < missing_at]
        if not available:
            return {"coverage_complete": False, "reason": "incomplete_reference_1m_path"}
        management_at = belief_decision._parse_time(reference.get("_management_asof"))
        if management_at is None or management_at > available[-1].timestamp:
            reference.pop("_management_candidate", None)
            reference.pop("_belief_macro_context", None)
        trade = v18._evaluate_position(reference, available, available[-1].timestamp)
        if trade is None and (missing_at is not None or stale):
            return {"coverage_complete": False,
                    "reason": "incomplete_reference_1m_path" if missing_at is not None else "reference_path_stale"}
        updated = copy.deepcopy(dict(position))
        candidate = metadata.get("candidate_at_refresh") or metadata.get("candidate")
        if isinstance(candidate, Mapping):
            updated["_management_candidate"] = dict(candidate)
        if isinstance(metadata.get("belief_macro"), Mapping):
            updated["_belief_macro_context"] = dict(metadata["belief_macro"])
        updated["_management_asof"] = now.isoformat()
        return {"position": updated, "closed_trade": trade,
            "coverage_complete": True, "reason": "prospectively_frozen_reference_lifecycle",
            "detected_at": now.isoformat()}
    return evaluate


class _CycleClient:
    def __init__(self, source: Any, *, live: bool) -> None:
        self.source = source
        self._daily_live_client = live
        self.cache: dict[tuple[str, str, str], Any] = {}

    def bars(self, symbol: str, period: str, interval: str) -> Any:
        key = (symbol, period, interval)
        if key not in self.cache:
            self.cache[key] = self.source.bars(symbol, period, interval)
        return self.cache[key]



def _decision_activity(output: DailyEngineOutput, previous: Mapping[str, Any]) -> dict[str, Any]:
    """Audit-only continuity of directional no-trade vetoes, not trade authority."""
    current_meta = output.metadata or {}
    previous_meta = (previous.get("metadata") or {}) if isinstance(previous, Mapping) else {}
    admission = current_meta.get("execution_admission") or {}
    final = current_meta.get("final_decision") or {}
    native_direction = final.get("direction")
    blocked = (output.status == "NO_TRADE" and native_direction in {"LONG", "SHORT"}
               and admission.get("allowed") is False)
    reasons = sorted(set(str(x) for x in (admission.get("reasons") or []) if x))
    previous_activity = previous_meta.get("decision_activity") or {}
    same = (blocked and previous_activity.get("status") == "DIRECTIONAL_ADMISSION_BLOCKED"
            and previous_activity.get("direction") == native_direction
            and previous_activity.get("blockers") == reasons)
    observed = belief_decision._parse_time(output.timestamp)
    since = observed
    cycles = 1
    if same:
        try:
            stored = belief_decision._parse_time(previous_activity["blocked_since"])
            if stored <= observed:
                since = stored
                cycles = max(1, int(previous_activity.get("consecutive_cycles", 1))) + 1
        except (ValueError, TypeError, KeyError):
            pass
    return {
        "schema_version": "eurusd-daily-decision-activity-v1",
        "status": ("DIRECTIONAL_ADMISSION_BLOCKED" if blocked else
                   "NO_NATIVE_DIRECTION" if native_direction not in {"LONG", "SHORT"} else
                   "POSITION_OPEN_OR_ADMITTED"),
        "direction": native_direction,
        "blockers": reasons if blocked else [],
        "blocked_since": since.isoformat().replace("+00:00", "Z") if blocked else None,
        "blocked_duration_minutes": round(max(0.0, (observed - since).total_seconds() / 60), 2) if blocked else 0.0,
        "consecutive_cycles": cycles if blocked else 0,
        "admission_is_unchanged": bool(same),
        "trade_execution_authority": False,
    }


def _assert_private_saxo_runtime_paths(output_path: Path, history_path: Path) -> None:
    """Prevent Saxo-derived trade prices from reaching public Git-tracked state."""
    if os.environ.get("SAXO_PRIVATE_PRIMARY") != "1":
        return
    if os.environ.get("BRIEFROOMS_PRIVATE_RUNTIME") != "1":
        raise ValueError("private Saxo primary requires standalone private runtime")
    raw_root = os.environ.get("BRIEFROOMS_PRIVATE_DATA_DIR", "")
    if not raw_root or not Path(raw_root).is_absolute():
        raise ValueError("private Saxo primary requires absolute private output directory")
    root = Path(raw_root).resolve()
    repository = Path(__file__).resolve().parents[1]
    if root == repository or root.is_relative_to(repository):
        raise ValueError("private Saxo output directory cannot be inside public repository")
    resolved = [Path(path).resolve() for path in (output_path, history_path)]
    if any(not path.is_relative_to(root) for path in resolved):
        raise ValueError("private Saxo state/history must both be inside private directory")
    if resolved[0] == resolved[1]:
        raise ValueError("private Saxo output and history must be separate files")


def run_cycle(output_path: Path, history_path: Path, client: Any | None = None) -> DailyEngineOutput:
    """Single production owner for decision records and bounded policy changes.

    Realtime exits only append canonical history. This monitor binds those
    outcomes to frozen admissions, evaluates policy, and writes all new state
    in the same guarded Git persistence transaction as the Daily output.
    """
    global _cycle_context
    _assert_private_saxo_runtime_paths(output_path, history_path)
    live = client is None
    if (client is None and os.environ.get("SAXO_PRIVATE_PRIMARY") == "1"
            and os.environ.get("SAXO_CHART_PRIMARY") == "1"):
        # Under explicit cutover: Saxo is the SOLE EURUSD technical and
        # lifecycle candle source. No Yahoo, Stooq or stale chart fallback.
        from saxo_private_chart import SaxoPrivateChartClient
        client = SaxoPrivateChartClient()
        live = True
    cached = _CycleClient(client or base.YahooChartClient(timeout=15), live=live)
    bars = cached.bars(base.EURUSD, "5d", "1m")
    if not bars:
        raise ValueError("EURUSD monitor has no market observations")
    now = datetime.now(timezone.utc) if live else bars[-1].timestamp.astimezone(timezone.utc)
    state_path = output_path.parent / "eurusd_production_policy_state.json"
    ledger_path = output_path.parent / "eurusd_production_decisions.json"
    history = lifecycle.load_history(history_path)
    previous = base._load_json(output_path)
    previous_metadata = (previous.get("metadata") or {}) if isinstance(previous, Mapping) else {}
    try:
        if state_path.exists() != ledger_path.exists():
            raise ValueError("incomplete production policy/decision epoch")
        prior_epoch = (previous_metadata.get("production_policy_loop")
            or (previous_metadata.get("position") or {}).get("decision_manifest")
            or any(row.get("decision_manifest") for row in history.get("trades") or []))
        if not state_path.exists() and prior_epoch:
            raise ValueError("production learning epoch missing for recorded admissions")
        ledger = decision_record.load_ledger(ledger_path)
        policy = production_policy.load_state(state_path, now)
        for trade in history.get("trades") or []:
            if isinstance(trade.get("decision_manifest"), Mapping):
                decision_record.validate_trade_binding(trade)
        policy = production_policy.bind_actual_history(policy, history, now)
        policy = production_policy.settle_reentry_cases(policy, history, now=now)
        production_policy.validate_history_bindings(policy, history)
        runtime_code_sha256 = decision_record.runtime_code_hash()
        policy = production_policy.reflect_on_history(policy, history, now,
            runtime_code_sha256=runtime_code_sha256)
    except (ValueError, TypeError, KeyError) as exc:
        # A corrupt learning record must stop new admissions/promotions, not
        # the deterministic risk exit of an already persisted position.
        position = (previous.get("metadata") or {}).get("position") or {}
        if str(position.get("status") or "").upper() != "OPEN":
            raise
        previous_context = _cycle_context
        _cycle_context = {"policy_state": production_policy.default_state(now), "decision_at": now, "live": live,
                          "prior_bollinger_touch_state": (previous_metadata.get("bollinger_d1_touch") or {}).get("state"),
                          "prior_flip_confirmation": previous_metadata.get("belief_flip_confirmation")}
        try:
            output = v18.run_cycle(output_path, history_path, cached)
            metadata = dict(output.metadata)
            metadata["production_policy_loop"] = {
                "status": "DEGRADED_EXIT_ONLY", "entry_authority": False,
                "policy_changed": False, "reason": f"invalid_governance_state:{type(exc).__name__}",
            }
            output = _clone(output, metadata=metadata)
            output_path.write_text(json.dumps(output.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return output
        finally:
            _cycle_context = previous_context
    policy = production_policy.advance_governance(policy, now,
        runtime_code_sha256=runtime_code_sha256)
    previous_context = _cycle_context
    _cycle_context = {"policy_state": policy, "decision_at": now, "live": live,
                      "market_client": cached, "monitor_bars": bars,
                      "prior_bollinger_touch_state": (previous_metadata.get("bollinger_d1_touch") or {}).get("state"),
                          "prior_flip_confirmation": previous_metadata.get("belief_flip_confirmation")}
    try:
        output = v18.run_cycle(output_path, history_path, cached)
        metadata = dict(output.metadata)
        metadata["decision_activity"] = _decision_activity(output, previous)
        # Measure actual daily participation, not forced or hypothetical fills.
        day=now.astimezone(ZoneInfo("Europe/Warsaw")).date()
        actual_history=lifecycle.load_history(history_path)
        positions=list(actual_history.get("trades") or [])
        current_position=(metadata.get("position") or {})
        if current_position.get("status")=="OPEN":
            positions.append(current_position)
        opened_today=set()
        for row in positions:
            try:
                stamp=belief_decision._parse_time(row["opened_at"])
                if stamp.astimezone(ZoneInfo("Europe/Warsaw")).date()==day and row.get("trade_id"):
                    opened_today.add(str(row["trade_id"]))
            except (ValueError,TypeError,KeyError,AttributeError):
                continue
        metadata["decision_activity"]["daily_participation"]={
            "session_date_warsaw":day.isoformat(),"target_entries":1,
            "recorded_entries":len(opened_today),"target_met":bool(opened_today),
            "paper_only":True,"hard_safety_override_allowed":False,
            "remaining_blockers":metadata["decision_activity"]["blockers"] or
                list((metadata.get("final_decision") or {}).get("reasons") or []),
        }
        manifest = metadata.get("decision_manifest")
        if not isinstance(manifest, Mapping):
            manifest = _decision_manifest(output)
            metadata["decision_manifest"] = manifest
        ledger = decision_record.append_manifest(ledger, manifest)
        policy = _cycle_context["policy_state"]
        completed_at = datetime.now(timezone.utc) if live else max(now, belief_decision._parse_time(output.timestamp))
        policy = production_policy.bind_actual_history(policy, lifecycle.load_history(history_path), completed_at)
        policy = production_policy.settle_cases(policy,
            evaluator=_counterfactual_evaluator(bars, metadata, completed_at), now=completed_at)
        policy = production_policy.settle_reentry_cases(policy, lifecycle.load_history(history_path),
            evaluator=_counterfactual_evaluator(bars, metadata, completed_at), now=completed_at)
        policy = production_policy.reflect_on_history(policy, lifecycle.load_history(history_path), completed_at,
            runtime_code_sha256=runtime_code_sha256)
        # Prospectively freeze sparse as-of factor votes for ALL native
        # directional opportunities, including vetoed ones. Only later, truly
        # observed CLOSED 1m bars can settle a +3h directional-price proxy;
        # this never invents an EPE fill, entry or trade P&L.
        policy = production_policy.factor_study_step(
            policy, minute_bars=bars, now=completed_at, decision_manifest=manifest,
            runtime_code_sha256=runtime_code_sha256,
        )
        # Governance is advanced once before the decision; a newly observed
        # outcome cannot silently change the policy used by that same decision.
        metadata["production_policy_loop"] = {
            "schema_version": "eurusd-production-policy-runtime-v1",
            "single_writer": "TR03_DAILY_MONITOR", "source_history_rewritten": False,
            "policy_application": "FUTURE_ADMISSIONS_ONLY", "counterfactual_execution_authority": False,
            "active_version_id": policy["active_version_id"],
            "active_minimum_score_distance": policy["versions"][policy["active_version_id"]]["policy"]["minimum_score_distance"],
            "candidates": [{"candidate_id": item["candidate_id"], "status": item["status"],
                "selected_cases": len(item["evaluation_case_ids"]),
                "resolved_cases": sum(policy["cases"][cid]["outcome"] is not None for cid in item["evaluation_case_ids"]),
                "gate_status": (item.get("gate") or {}).get("status")}
                for item in policy["candidates"].values()],
            "recursive_improvement": {
                "mode": "AGGRESSIVE_BOUNDED",
                "cadence": "EVERY_MONITOR_CYCLE_AND_CANONICAL_CLOSE",
                "reflection_iteration": len(policy["recursive_improvement"]["iterations"]),
                "reflected_actual_trades": len(policy["recursive_improvement"]["records"]),
                "lessons": policy["recursive_improvement"]["lessons"],
                "research_hypotheses": policy["recursive_improvement"]["hypotheses"],
                "maximum_parallel_candidates": 3,
                "promotion_requires": "40_PURGED_CANONICAL_ACTUALS_FIXED_MULTIPLICITY_ADJUSTED_GATE",
                "hard_safety_override_allowed": False,
                "automatic_code_rewrite": False,
            },
            "adaptive_reentry": {
                "criteria_are_learnable": True,
                "active_policy": production_policy.reentry_context(policy, completed_at),
                "candidates": [{"candidate_id": row["candidate_id"], "status": row["status"],
                                "axis": row["metadata"]["axis"], "criteria": row["proposed_change"],
                                "selected_cases": len(row["evaluation_case_ids"]),
                                "gate_status": (row.get("gate") or {}).get("status")}
                               for row in (policy.get("reentry_learning") or {}).get("candidates", {}).values()],
                "observed_opportunities": len((policy.get("reentry_learning") or {}).get("cases", {})),
                "rollback_count": len((policy.get("reentry_learning") or {}).get("rollback_events", [])),
                "reference_outcomes_are_broker_fills": False,
            },
            "entry_factor_study": production_policy.factor_study_summary(
                policy, runtime_code_sha256=runtime_code_sha256,
                history=lifecycle.load_history(history_path),
            ),
            "regime_family_learning": copy.deepcopy(
                (policy.get("recursive_improvement") or {}).get("family_learning") or {}),
            "rollback_count": len(policy["rollback_events"]),
            "latest_rollback": policy["rollback_events"][-1] if policy["rollback_events"] else None,
            "production_performance": decision_record.production_measurements(lifecycle.load_history(history_path)),
        }
        learning = dict(metadata.get("learning") or {})
        learning["production_direction_learning_applied"] = False
        learning["production_admission_learning"] = True
        learning["recursive_improvement_mode"] = "AGGRESSIVE_BOUNDED"
        metadata["learning"] = learning
        output = _clone(output, metadata=metadata)
        production_policy.save_state(state_path, policy)
        decision_record.save_ledger(ledger_path, ledger)
        output_path.write_text(json.dumps(output.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return output
    finally:
        _cycle_context = previous_context


def _open_output_v19(
    candidate: DailyEngineOutput,
    position: Mapping[str, Any],
    mark_price: float,
) -> DailyEngineOutput:
    """Preserve legacy position facts while projecting them through v1.9 runtime."""
    pending = (_cycle_context or {}).pop("pending_canonical_freeze", None)
    if pending is not None:
        manifest = position.get("decision_manifest")
        if not isinstance(manifest, Mapping):
            raise ValueError("canonical open position missing decision manifest")
        decision_record.validate_manifest(manifest)
        # The lifecycle may select a different final decision than the EPE
        # provisional candidate. Only the actual persisted position is evidence.
        final = manifest.get("final_decision") or {}
        score = float(final.get("score", position.get("entry_score", pending["score"])))
        state, _ = production_policy.freeze_case(
            _cycle_context["policy_state"], decision_manifest=manifest, position=position,
            score=score, now=pending["frozen_at"],
            slices={"session": pending["session"], "macro": "clear"})
        _cycle_context["policy_state"] = state
    output = _v18_open_output(candidate, position, mark_price)
    metadata = dict(output.metadata)
    metadata["runtime_projection"] = {
        "engine_version": ENGINE_VERSION,
        "decision_mode": "WITH",
        "historical_position_rewritten": False,
    }
    context = _cycle_context or {}
    metadata["central_bank_event_risk"] = macro_event_risk.assess_central_bank_position(
        position, context.get("monitor_bars") or (),
        context.get("decision_at") or belief_decision._parse_time(output.timestamp),
    )
    metadata["event_wire_provenance"] = {
        "snapshot_sha256": metadata["central_bank_event_risk"].get("wire_snapshot_sha256"),
        "decision_id": metadata["central_bank_event_risk"].get("decision_id"),
    }
    return _clone(output, metadata=metadata)


def _closed_output_v19(
    candidate: DailyEngineOutput,
    trade: Mapping[str, Any],
    history: Mapping[str, Any],
) -> DailyEngineOutput:
    output = _v18_closed_output(candidate, trade, history)
    metadata = dict(output.metadata)
    metadata["runtime_projection"] = {
        "engine_version": ENGINE_VERSION,
        "decision_mode": "WITH",
        "historical_trade_rewritten": False,
    }
    metadata["central_bank_event_risk"] = {
        **dict(metadata.get("central_bank_event_risk") or {}),
        "existing_lifecycle_exit_has_priority": True,
        "existing_exit_reason": trade.get("exit_reason"),
        "execution_authority": False, "executed_at": None,
    }
    return _clone(output, metadata=metadata)


def _fresh_policy_shadow(
    candidate: DailyEngineOutput,
    snapshot: Any,
    monitor_bars: Any,
    observed_at: datetime,
) -> DailyEngineOutput:
    metadata = dict(candidate.metadata)
    metadata["contextual_entry_policy"] = {
        "mode": "LEGACY_V18_CONTEXTUAL_LEARNER",
        "status": "SHADOW_AFTER_BELIEF_FIRST_MIGRATION",
        "decision_influence": False,
        "direction_mutation_allowed": False,
        "timing_mutation_allowed": False,
        "reason": "Legacy learner was trained under pre-v1.9 decision semantics; production authority reset prospectively.",
        "FSE_production_influence": False,
    }
    return _clone(candidate, metadata=metadata)


def _resume_pending_v19(
    candidate: DailyEngineOutput,
    pending: Mapping[str, Any],
    snapshot: Any,
    monitor_bars: Any,
    observed_at: datetime,
) -> DailyEngineOutput:
    metadata = dict(candidate.metadata)
    metadata["contextual_entry_policy"] = {
        "mode": "LEGACY_V18_CONTEXTUAL_LEARNER",
        "status": "LEGACY_PENDING_CANCELLED_ON_V19_ACTIVATION",
        "decision_influence": False,
        "direction_mutation_allowed": False,
        "timing_mutation_allowed": False,
        "prior_pending_cancelled": True,
        "cancelled_policy_id": pending.get("policy_id"),
        "cancellation_reason": "belief_first_semantics_changed_prospectively",
        "historical_state_rewritten": False,
    }
    return _clone(candidate, metadata=metadata)


def _install() -> None:
    # v18 retains lifecycle/open-position management. Replace only the
    # new-entry decision/timing hooks with the Belief-first v1.9 contract.
    v18.build_output = build_output
    v18._clone = _clone
    v18._fresh_policy = _fresh_policy_shadow
    v18._resume_pending = _resume_pending_v19
    v18._original_prepare_entry_candidate = prepare_entry_candidate
    v18._open_output = _open_output_v19
    v18._closed_output = _closed_output_v19
    v18._create_position = _create_position_v19

    base.ENGINE_VERSION = ENGINE_VERSION
    base.fetch_snapshot = fetch_snapshot
    base.build_output = build_output
    base.prepare_entry_candidate = prepare_entry_candidate
    base._open_output = _open_output_v19
    base._closed_output = _closed_output_v19
    base.create_position = _create_position_v19
    base.run_cycle = run_cycle


_install()


def main() -> int:
    return base.main()


if __name__ == "__main__":
    raise SystemExit(main())
