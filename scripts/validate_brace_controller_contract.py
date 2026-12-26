"""Read-only validation of the BRACE controller's authorized safe fallback."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

FALLBACK_REASONS = frozenset({
    "STALE_DATA", "REPEATED_WORKFLOW_FAILURES", "PRICE_OR_FX_INCONSISTENT",
    "HISTORY_INTEGRITY_FAILED", "UNEXPLAINED_PARAMETER_CHANGE",
    "MISSING_DECISION_RATIONALE", "RISK_DATA_MISSING",
    "MAXIMUM_DRAWDOWN_LIMIT_BREACHED", "EMERGENCY_DRAWDOWN",
    "TURNOVER_LIMIT_BREACHED", "LIVE_VALIDATION_DIVERGENCE",
})


def _mapping(value: Any) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def validate_brace_controller(
    registry: Mapping, history: Mapping, authorization: Mapping
) -> list[str]:
    """Accept the existing authorized control mode or a proven safe fallback.

    No promotion, recovery, state mutation or execution permission is conferred.
    Unknown or inconsistent controller states fail closed.
    """
    state = registry.get("controller_state")
    if state == "PROBATIONARY_CONTROL":
        return []
    if state != "FALLBACK_BASELINE":
        return [f"BRACE controller state drift: {state}"]

    errors = []
    baseline_id = registry.get("baseline_methodology_id")
    challenger_id = registry.get("challenger_methodology_id")
    methodologies = registry.get("methodologies")
    rows = methodologies if isinstance(methodologies, list) else []
    baseline_rows = [r for r in rows if isinstance(r, Mapping) and r.get("methodology_id") == baseline_id]
    challenger_rows = [r for r in rows if isinstance(r, Mapping) and r.get("methodology_id") == challenger_id]
    if (baseline_id != "portfolio-10k-baseline" or challenger_id != "brace-portfolio-engine"
            or registry.get("champion_methodology_id") != baseline_id
            or len(baseline_rows) != 1 or len(challenger_rows) != 1):
        return ["BRACE fallback must restore the unique immutable baseline as champion"]

    baseline, challenger = baseline_rows[0], challenger_rows[0]
    if (baseline.get("status") != "ACTIVE_BASELINE"
            or _mapping(baseline.get("parameters")).get("immutable_source") is not True
            or _mapping(baseline.get("validation_results")).get("immutable_baseline") is not True
            or challenger.get("status") != "FALLBACK_BASELINE"
            or _mapping(challenger.get("validation_results")).get("active_paper_control") is not False
            or _mapping(challenger.get("parameters")).get("real_broker_access") is not False):
        errors.append("BRACE fallback methodology ownership or execution state is inconsistent")

    if (authorization.get("enabled") is not True
            or authorization.get("controller_status") != "PROBATIONARY_CONTROL"
            or authorization.get("authorized_by") != "site_owner"
            or authorization.get("paper_only") is not True
            or authorization.get("real_broker_connected") is not False
            or authorization.get("baseline_fallback_required") is not True):
        errors.append("BRACE fallback lacks the existing paper-only owner authorization")

    records = history.get("records")
    matching = [r for r in records if isinstance(r, Mapping) and r.get("methodology_id") == challenger_id] if isinstance(records, list) else []
    transition = matching[-1] if matching else {}
    reasons = _mapping(_mapping(transition.get("conditions")).get("fallback"))
    if (transition.get("previous_status") not in {"PROBATIONARY_CONTROL", "ACTIVE_PAPER_CONTROL"}
            or transition.get("new_status") != "FALLBACK_BASELINE"
            or not reasons or not set(reasons).issubset(FALLBACK_REASONS)
            or not all(v is True for v in reasons.values())
            or transition.get("reason") != "Automatic fallback: " + ", ".join(sorted(reasons))
            or not re.fullmatch(r"[0-9a-f]{40}", str(transition.get("code_commit_sha") or ""))
            or not re.fullmatch(r"[0-9a-f]{64}", str(transition.get("data_manifest_sha") or ""))
            or not transition.get("promotion_id") or not transition.get("evaluated_at")):
        errors.append("BRACE fallback lacks a valid latest audited safety transition")
    return errors
