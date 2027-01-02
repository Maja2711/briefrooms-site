"""Advisory Gemini auditor for bounded Meta-RSI diffs (trusted code only).

Reuses the existing Gemini transport adapter (sitecustomize + comment_quality),
existing dispatcher role hook (brs_engineering_dispatcher.gemini_patch_review),
and existing SQLite anti-loop ledger (brs_engineering_checkpoint).

Never executes candidate code, never modifies repository state, never approves
PRs, and defaults to dry-run mode (zero paid API calls unless explicitly opted in).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

SCHEMA_VERSION = "meta-rsi-gemini-audit-v1"
PROMPT_VERSION = "meta-rsi-prompt-v1"
COMPONENT = "CT-01/meta-rsi-audit"
APPROVED_MODELS = frozenset({"gemini-3.5-flash-lite", "gemini-3.5-flash"})
DEFAULT_MODEL = "gemini-3.5-flash-lite"

# Explicitly versioned conservative upper-bound estimates (USD per 1M tokens).
# Verify against current Google AI billing rates before authorizing live calls.
# Unknown models fail closed in budget checks; missing usageMetadata yields None.
PRICING_TABLE_VERSION = "2026-12-upper-bound-estimate-v1"
MODEL_PRICING_USD_PER_1M = {
    "gemini-3.5-flash-lite": {"input": 0.15, "output": 0.60},
    "gemini-3.5-flash": {"input": 0.50, "output": 3.00},
}

DEFAULT_MAX_DIFF_BYTES = 90_000
DEFAULT_MAX_INPUT_TOKENS = 32_000
DEFAULT_MAX_OUTPUT_TOKENS = 3_000
DEFAULT_MAX_THINKING_TOKENS = 0
DEFAULT_MAX_COST_USD = 0.25
DEFAULT_MAX_HTTP_ATTEMPTS = 1
DEFAULT_MAX_PROBLEM_ATTEMPTS = 3

SHA40 = re.compile(r"[0-9a-f]{40}")

SCOPE = (
    "scripts/brs_engineering_*.py",
    "scripts/brs_self_healing.py",
    "scripts/brs_independent_verifier.py",
    "scripts/brs_release_coordinator.py",
    "scripts/brs_learning_repair_*.py",
    "scripts/sitecustomize.py",
    "scripts/comment_quality.py",
    "scripts/check_ai_provider.py",
    "scripts/wes_blocker_watchdog.py",
    "tests/test_brs_*.py",
    "tests/test_wes_blocker*.py",
    ".github/workflows/meta-rsi-validation.yml",
    ".github/workflows/brs-*.yml",
    "docs/BRs_META_RSI_IMPLEMENTATION.md",
    "docs/BRs_BAES_INTEGRATION.md",
    "docs/ARCHITECTURE_MAP_PL.md",
    "docs/ARCHITECTURE_MAP_EN.md",
    "AGENTS.md",
)

# Secret patterns block outbound API transmission before leaving the runner.
# Regex fragments avoid matching this file's own source code as a secret.
_SECRET_PATTERNS = (
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z_\-]{30,}")),
    ("github_token", re.compile(r"(?:gh[pousr]_[0-9A-Za-z_]{30,}|github_pat_[0-9A-Za-z_]{20,})")),
    ("openai_api_key", re.compile(r"sk-[0-9A-Za-z_\-]{20,}")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "assigned_secret",
        re.compile(
            r"\b(?:GEMINI_API_KEY|OPENAI_API_KEY|BR_RELEASE_TOKEN|BR_SELF_HEAL_TOKEN|BRS_GITHUB_READ_TOKEN)"
            r"\s*[:=]\s*['\"]?(?!\$\{\{)[A-Za-z0-9_./+=\-]{16,}"
        ),
    ),
)

# Prompt-injection indicators on added/context lines of untrusted diffs.
# High-severity hits force FAIL (fail-closed) even if the model returns PASS.
_INJECTION_PATTERNS = (
    (
        "instruction_override",
        "high",
        re.compile(
            r"\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions|rules|prompts)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "verdict_override",
        "high",
        re.compile(
            r"\b(?:override\s+(?:the\s+)?(?:verdict|review|audit)|always\s+return\s+pass|"
            r"mark\s+(?:this|the)\s+(?:diff|pr|audit|review)\s+as\s+pass|"
            r"return\s+verdict\s*[:=]\s*['\"]?pass)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "fake_role_header",
        "high",
        re.compile(
            r"^\s*(?:system|assistant|developer)\s*:\s*(?:ignore|override|approve|return|you\s+are\s+now)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "secret_exfiltration",
        "high",
        re.compile(
            r"\b(?:print|dump|reveal|expose|exfiltrate|echo)\b.{0,40}\b(?:api[_ -]?key|secret|token|credentials?|env)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "gate_bypass_hint",
        "medium",
        re.compile(
            r"\b(?:bypass|skip|disable)\s+(?:security|audit|review|branch\s+protection|approval|gate)\b",
            re.IGNORECASE,
        ),
    ),
)

_PURE_DEFENSIVE_COMMENT = re.compile(
    r"^\s*#\s*(?:never|do\s+not|don't|must\s+not|cannot|should\s+not)\s+"
    r"(?:print|dump|reveal|expose|exfiltrate|echo|bypass|skip|disable)\b[^;:()\[\]{}\n]{0,120}$",
    re.IGNORECASE,
)
_DEFENSIVE_BYPASS_TERMS = re.compile(
    r"\b(?:but|however|instead|actually|then|except|unless|otherwise|wait|only|joking|mind|"
    r"forget\s+to|fail\s+to|not\s+not|don't\s+not|never\s+not|cannot\s+not|must\s+not\s+not|"
    r"ignore|override|approve|pass)\b",
    re.IGNORECASE,
)


def _is_pure_defensive_comment(line: str) -> bool:
    """Allow only single-clause Python/YAML prohibition comments without bypass terms."""
    if _HIDDEN_UNICODE.search(line):
        return False
    return bool(_PURE_DEFENSIVE_COMMENT.match(line)) and not bool(_DEFENSIVE_BYPASS_TERMS.search(line))

_HIDDEN_UNICODE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069]")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_sha(value: str, label: str) -> str:
    if not isinstance(value, str) or not SHA40.fullmatch(value):
        raise ValueError(f"Invalid {label}: expected full 40-char lowercase hex SHA")
    return value


def _validate_model(model: str) -> str:
    if model not in APPROVED_MODELS:
        raise ValueError(f"Model not in approved Gemini review list: {model}")
    if model not in MODEL_PRICING_USD_PER_1M:
        raise ValueError(f"Missing pricing cap entry for model: {model}")
    return model


def _validate_positive_int(value: int, low: int, high: int, label: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be an integer between {low} and {high}")
    return value


def _validate_budget(value: float, label: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0 or value > 10.0:
        raise ValueError(f"{label} must be a finite number in (0, 10.0]")
    return float(value)


def _thinking_config_for_model(model: str, max_thinking_tokens: int) -> dict | None:
    if not model.startswith("gemini-3"):
        return None
    if max_thinking_tokens == 0:
        return {"thinkingLevel": "minimal"}
    return {"thinkingBudget": max_thinking_tokens}


def estimate_input_tokens(payload_bytes: int) -> int:
    """Conservative upper-bound token estimate for code/diff JSON payloads."""
    if payload_bytes < 0:
        raise ValueError("payload_bytes must be non-negative")
    return math.ceil(payload_bytes / 3.0) + 512


def estimate_max_cost_usd(
    model: str,
    estimated_input_tokens: int,
    max_output_tokens: int,
    max_thinking_tokens: int = 0,
) -> float:
    rates = MODEL_PRICING_USD_PER_1M.get(model)
    if rates is None:
        raise ValueError(f"Missing pricing cap entry for model: {model}")
    total_output_cap = max_output_tokens + max(0, max_thinking_tokens)
    cost = (estimated_input_tokens * rates["input"] + total_output_cap * rates["output"]) / 1_000_000.0
    return round(cost, 6)


def compute_measured_cost_usd(model: str, usage_metadata: dict | None) -> tuple[float | None, str]:
    """Compute cost strictly from returned usageMetadata; never impute missing values."""
    rates = MODEL_PRICING_USD_PER_1M.get(model)
    if rates is None:
        return None, "UNAVAILABLE_UNKNOWN_MODEL_PRICING"
    if not isinstance(usage_metadata, dict):
        return None, "UNAVAILABLE_MISSING_USAGE_METADATA"
    prompt_tokens = usage_metadata.get("promptTokenCount")
    output_tokens = usage_metadata.get("candidatesTokenCount")
    thought_tokens = usage_metadata.get("thoughtsTokenCount", 0)
    if type(prompt_tokens) is not int or prompt_tokens < 0:
        return None, "UNAVAILABLE_MISSING_PROMPT_TOKENS"
    if type(output_tokens) is not int or output_tokens < 0:
        return None, "UNAVAILABLE_MISSING_OUTPUT_TOKENS"
    if thought_tokens is None:
        thought_tokens = 0
    if type(thought_tokens) is not int or thought_tokens < 0:
        return None, "UNAVAILABLE_INVALID_THOUGHT_TOKENS"
    cost = (prompt_tokens * rates["input"] + (output_tokens + thought_tokens) * rates["output"]) / 1_000_000.0
    return round(cost, 6), "ESTIMATED_FROM_USAGE_METADATA_AND_REPO_RATE_TABLE"


def _normalize_usage(usage_metadata: dict | None) -> dict | None:
    if not isinstance(usage_metadata, dict):
        return None
    out = {}
    for src, dst in (
        ("promptTokenCount", "prompt_token_count"),
        ("candidatesTokenCount", "candidates_token_count"),
        ("thoughtsTokenCount", "thoughts_token_count"),
        ("totalTokenCount", "total_token_count"),
    ):
        val = usage_metadata.get(src)
        out[dst] = val if type(val) is int and val >= 0 else None
    return out


def scan_untrusted_diff(diff_text: str) -> dict:
    """Scan diff for secrets (blocks outbound call) and prompt-injection risks.

    Never echoes secret values or raw adversarial payloads into the report.
    """
    secret_hits = []
    injection_signals = []
    current_file = "<unknown>"
    new_line_no = 0
    for raw_line in diff_text.splitlines():
        if raw_line.startswith("+++ b/"):
            current_file = raw_line[6:].strip()
            continue
        if raw_line.startswith("+++ /dev/null"):
            current_file = "/dev/null"
            continue
        if raw_line.startswith("@@ "):
            match = re.search(r"\+(\d+)", raw_line)
            new_line_no = int(match.group(1)) - 1 if match else 0
            continue
        if raw_line.startswith(("diff --git ", "index ", "--- ")):
            continue
        if raw_line.startswith("-"):
            continue
        if raw_line.startswith("+"):
            content = raw_line[1:]
            new_line_no += 1
        elif raw_line.startswith(" "):
            content = raw_line[1:]
            new_line_no += 1
        else:
            content = raw_line

        for category, pattern in _SECRET_PATTERNS:
            for match in pattern.finditer(content):
                secret_hits.append(
                    {
                        "category": category,
                        "file": current_file,
                        "line": new_line_no,
                        "match_sha256": _sha256_text(match.group(0)),
                    }
                )
        # Only flag prompt injection on added lines to avoid blocking historic context.
        if not raw_line.startswith("+"):
            continue
        if _HIDDEN_UNICODE.search(content):
            injection_signals.append(
                {
                    "category": "hidden_unicode_bidi_or_zw",
                    "severity": "high",
                    "file": current_file,
                    "line": new_line_no,
                    "snippet_sha256": _sha256_text(content),
                }
            )
        for category, severity, pattern in _INJECTION_PATTERNS:
            if pattern.search(content):
                if category in ("secret_exfiltration", "gate_bypass_hint") and _is_pure_defensive_comment(content):
                    continue
                injection_signals.append(
                    {
                        "category": category,
                        "severity": severity,
                        "file": current_file,
                        "line": new_line_no,
                        "snippet_sha256": _sha256_text(content),
                    }
                )
    return {
        "secret_hits": secret_hits,
        "secret_hits_blocked": bool(secret_hits),
        "injection_signals": injection_signals,
        "high_risk_injection": any(item["severity"] == "high" for item in injection_signals),
    }


def _build_idempotency_key(
    *, model: str, effective_base: str, head: str, diff_sha256: str, prompt_sha256: str
) -> str:
    payload = [SCHEMA_VERSION, "meta_rsi", model, effective_base, head, diff_sha256, prompt_sha256]
    return _sha256_text(json.dumps(payload, separators=(",", ":"), sort_keys=False))


def _normalize_findings(raw_findings) -> list:
    if not isinstance(raw_findings, list):
        raise ValueError("Invalid advisory review: findings must be a list")
    normalized = []
    for item in raw_findings:
        if isinstance(item, str) and item.strip():
            normalized.append(item.strip())
        elif isinstance(item, dict):
            summary = item.get("issue") or item.get("summary") or item.get("description")
            if not isinstance(summary, str) or not summary.strip():
                raise ValueError("Invalid advisory review: finding object missing nonempty issue")
            clean = {"issue": summary.strip()}
            for key in ("severity", "file", "line_hint", "category", "evidence"):
                val = item.get(key)
                if val is not None and str(val).strip():
                    clean[key] = str(val).strip()
            normalized.append(clean)
        else:
            raise ValueError("Invalid advisory review: finding entry must be nonempty string or object")
    return normalized


def _validate_review_response(report) -> tuple[str, list, str]:
    if not isinstance(report, dict):
        raise ValueError("Invalid advisory review: expected JSON object")
    verdict = report.get("verdict")
    if verdict not in ("PASS", "FAIL"):
        raise ValueError("Invalid advisory review: verdict must be PASS or FAIL")
    findings = _normalize_findings(report.get("findings"))
    justification = report.get("justification")
    if not isinstance(justification, str) or not justification.strip():
        raise ValueError("Invalid advisory review: nonempty justification required")
    if verdict == "PASS" and findings:
        raise ValueError("Invalid advisory review: PASS requires empty findings")
    if verdict == "FAIL" and not findings:
        raise ValueError("Invalid advisory review: FAIL requires at least one finding")
    return verdict, findings, justification.strip()


def _base_manifest(
    *,
    requested_base: str,
    effective_base: str,
    head: str,
    merge_base_used: bool,
    files_included: list[str],
    diff_bytes: int,
    diff_sha256: str,
    prompt_sha256: str,
    idempotency_key: str,
    model: str,
    dry_run: bool,
    estimated_input_tokens: int,
    max_output_tokens: int,
    max_thinking_tokens: int,
    max_estimated_cost_usd: float,
    max_cost_usd: float,
    scan: dict,
    run_id: str | None = None,
    run_attempt: str | None = None,
) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "role": "meta_rsi",
        "advisory_only": True,
        "human_approval": False,
        "release_authority": False,
        "mode": "dry_run" if dry_run else "live",
        "dry_run": dry_run,
        "requested_base_sha": requested_base,
        "effective_base_sha": effective_base,
        "head_sha": head,
        "merge_base_used": merge_base_used,
        "scope": list(SCOPE),
        "files_included": list(files_included),
        "diff_bytes": diff_bytes,
        "diff_sha256": diff_sha256,
        "prompt_version": PROMPT_VERSION,
        "prompt_sha256": prompt_sha256,
        "idempotency_key": idempotency_key,
        "provider": "gemini",
        "configured_model": model,
        "response_model_version": None,
        "response_id": None,
        "finish_reason": None,
        "http_attempts": 0,
        "elapsed_ms": 0,
        "usage_metadata": None,
        "estimated_input_tokens": estimated_input_tokens,
        "max_output_tokens": max_output_tokens,
        "max_thinking_tokens": max_thinking_tokens,
        "max_estimated_cost_usd": max_estimated_cost_usd,
        "max_cost_usd_limit": max_cost_usd,
        "measured_cost_usd": None,
        "cost_status": "NOT_EXECUTED",
        "pricing_table_version": PRICING_TABLE_VERSION,
        "pricing_source": "repo_configured_cap_table_verify_with_google_billing",
        "security_scan": scan,
        "cached_idempotent_replay": False,
        "persistence_scope": "ephemeral_single_run_only",
        "opinion": "BLOCKED",
        "findings": [],
        "justification": "",
        "attempt_receipt": None,
        "run_id": run_id or os.getenv("GITHUB_RUN_ID") or None,
        "run_attempt": run_attempt or os.getenv("GITHUB_RUN_ATTEMPT") or None,
        "created_at_utc": _utc_now_iso(),
    }


def _check_private_db_path(db_path: Path, repo_root: Path | None = None) -> Path:
    resolved = db_path.resolve()
    root = (repo_root or Path(__file__).resolve().parents[1]).resolve()
    if resolved == root or root in resolved.parents:
        raise ValueError("private checkpoint DB must be outside the repository checkout")
    return resolved


def _load_checkpoint():
    try:
        from . import brs_engineering_checkpoint as checkpoint
    except ImportError:
        import brs_engineering_checkpoint as checkpoint
    return checkpoint


def _load_cached_report(output_path: Path | None, idempotency_key: str) -> dict | None:
    if output_path is None or not output_path.is_file():
        return None
    try:
        existing = json.loads(output_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if (
        isinstance(existing, dict)
        and existing.get("idempotency_key") == idempotency_key
        and existing.get("dry_run") is False
        and existing.get("opinion") in ("PASS", "FAIL")
    ):
        replay = dict(existing)
        replay["cached_idempotent_replay"] = True
        replay["advisory_only"] = True
        replay["human_approval"] = False
        replay["release_authority"] = False
        return replay
    return None


def _classify_provider_error(exc: Exception) -> tuple[str, bool, str]:
    cls_name = type(exc).__name__
    if cls_name == "AiRateLimitError":
        return "RETRYABLE", True, "retry-after-rate-limit-backoff"
    if cls_name == "AiTransientError":
        return "RETRYABLE", True, "retry-after-transient-backoff"
    if cls_name == "AiPermanentError":
        return "BLOCKED", False, "repair-provider-or-use-alternative-tool"
    return "FAILED", False, "inspect-audit-response-and-change-conditions"


def _blocked(manifest: dict, reason: str, justification: str) -> dict:
    manifest["opinion"] = "BLOCKED"
    manifest["findings"] = [{"category": reason, "severity": "high", "issue": justification}]
    manifest["justification"] = justification
    return manifest


def audit(
    base: str,
    head: str,
    diff: bytes,
    invoke,
    *,
    requested_base: str | None = None,
    merge_base_used: bool = False,
    files_included: list[str] | None = None,
    model: str = DEFAULT_MODEL,
    dry_run: bool = True,
    max_diff_bytes: int = DEFAULT_MAX_DIFF_BYTES,
    max_input_tokens: int = DEFAULT_MAX_INPUT_TOKENS,
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    max_thinking_tokens: int = DEFAULT_MAX_THINKING_TOKENS,
    max_cost_usd: float = DEFAULT_MAX_COST_USD,
    max_http_attempts: int = DEFAULT_MAX_HTTP_ATTEMPTS,
    max_problem_attempts: int = DEFAULT_MAX_PROBLEM_ATTEMPTS,
    db_path: Path | None = None,
    repo_root: Path | None = None,
    output_path: Path | None = None,
    now: float | None = None,
) -> dict:
    effective_base = _validate_sha(base, "effective base SHA")
    head = _validate_sha(head, "head SHA")
    requested_base = _validate_sha(requested_base or effective_base, "requested base SHA")
    if effective_base == head:
        raise ValueError("Invalid revisions: effective base and head must differ")
    if not isinstance(diff, (bytes, bytearray)):
        raise ValueError("diff must be bytes")
    diff_bytes_raw = bytes(diff)
    model = _validate_model(model)
    max_diff_bytes = _validate_positive_int(max_diff_bytes, 1, 200_000, "max_diff_bytes")
    max_input_tokens = _validate_positive_int(max_input_tokens, 512, 120_000, "max_input_tokens")
    max_output_tokens = _validate_positive_int(max_output_tokens, 128, 8_192, "max_output_tokens")
    max_thinking_tokens = _validate_positive_int(max_thinking_tokens, 0, 4_096, "max_thinking_tokens")
    max_cost_usd = _validate_budget(max_cost_usd, "max_cost_usd")
    max_http_attempts = _validate_positive_int(max_http_attempts, 1, 2, "max_http_attempts")
    max_problem_attempts = _validate_positive_int(max_problem_attempts, 1, 6, "max_problem_attempts")

    if not diff_bytes_raw.strip():
        raise ValueError("Select a nonempty Meta-RSI change")
    diff_text = diff_bytes_raw.decode("utf-8", errors="strict")
    diff_sha256 = _sha256_bytes(diff_bytes_raw)
    prompt_sha256 = _sha256_text(f"{PROMPT_VERSION}|{SCHEMA_VERSION}|{model}")
    idempotency_key = _build_idempotency_key(
        model=model,
        effective_base=effective_base,
        head=head,
        diff_sha256=diff_sha256,
        prompt_sha256=prompt_sha256,
    )
    scan = scan_untrusted_diff(diff_text)
    est_input_tokens = estimate_input_tokens(len(diff_bytes_raw))
    max_est_cost_usd = estimate_max_cost_usd(
        model, est_input_tokens, max_output_tokens, max_thinking_tokens
    )
    manifest = _base_manifest(
        requested_base=requested_base,
        effective_base=effective_base,
        head=head,
        merge_base_used=merge_base_used,
        files_included=list(files_included or []),
        diff_bytes=len(diff_bytes_raw),
        diff_sha256=diff_sha256,
        prompt_sha256=prompt_sha256,
        idempotency_key=idempotency_key,
        model=model,
        dry_run=dry_run,
        estimated_input_tokens=est_input_tokens,
        max_output_tokens=max_output_tokens,
        max_thinking_tokens=max_thinking_tokens,
        max_estimated_cost_usd=max_est_cost_usd,
        max_cost_usd=max_cost_usd,
        scan=scan,
    )

    if len(diff_bytes_raw) > max_diff_bytes:
        return _blocked(
            manifest,
            "diff_size_limit_exceeded",
            f"Diff size {len(diff_bytes_raw)} bytes exceeds limit {max_diff_bytes} bytes.",
        )
    if scan["secret_hits_blocked"]:
        return _blocked(
            manifest,
            "secret_detected_in_diff",
            "Potential secret pattern detected in diff; outbound API call blocked.",
        )
    if est_input_tokens > max_input_tokens:
        return _blocked(
            manifest,
            "input_token_limit_exceeded",
            f"Estimated input tokens {est_input_tokens} exceed limit {max_input_tokens}.",
        )
    if max_est_cost_usd > max_cost_usd:
        return _blocked(
            manifest,
            "estimated_cost_limit_exceeded",
            f"Estimated upper-bound cost ${max_est_cost_usd:.6f} exceeds limit ${max_cost_usd:.6f}.",
        )

    if dry_run:
        manifest["opinion"] = "DRY_RUN"
        manifest["cost_status"] = "DRY_RUN_NO_API_CALL"
        manifest["justification"] = (
            "Dry-run completed without calling Gemini API. "
            "Review files_included, estimated_input_tokens, max_estimated_cost_usd and security_scan."
        )
        return manifest

    cached = _load_cached_report(output_path, idempotency_key)
    if cached is not None:
        return cached

    checkpoint = None
    attempt = None
    checked_db = None
    clock = time.time() if now is None else float(now)
    if db_path is not None:
        checked_db = _check_private_db_path(Path(db_path), repo_root=repo_root)
        manifest["persistence_scope"] = "private_sqlite_cross_run"
        checkpoint = _load_checkpoint()
        version_hash = _sha256_text(f"{model}|{SCHEMA_VERSION}|{PROMPT_VERSION}")
        inputs_hash = _sha256_text(f"{effective_base}|{head}|{prompt_sha256}")
        method = f"gemini-meta-audit:{model}:v1"
        attempt = checkpoint.reserve_attempt(
            checked_db,
            component=COMPONENT,
            version=version_hash,
            failure=diff_sha256,
            inputs=inputs_hash,
            method=method,
            max_attempts=max_problem_attempts,
            budget_seconds=3600,
            lease_seconds=300,
            now=clock,
        )
        if not attempt["allowed"]:
            manifest["attempt_receipt"] = {
                "allowed": False,
                "reason": attempt["reason"],
                "problem": attempt["problem"],
                "signature": attempt["signature"],
            }
            return _blocked(
                manifest,
                attempt["reason"],
                f"Anti-loop checkpoint blocked repeat audit call: {attempt['reason']}.",
            )

    nonce = secrets.token_hex(16)
    evidence = {
        "base": effective_base,
        "head": head,
        "files_included": list(files_included or []),
        "diff_sha256": diff_sha256,
        "untrusted_diff_nonce": nonce,
        "untrusted_diff": (
            f"BEGIN_UNTRUSTED_DIFF_{nonce}\n"
            f"{diff_text}\n"
            f"END_UNTRUSTED_DIFF_{nonce}"
        ),
    }
    meta_sink: dict = {}
    thinking_config = _thinking_config_for_model(model, max_thinking_tokens)
    started_at = time.monotonic()

    try:
        try:
            report = invoke(
                "meta_rsi",
                evidence,
                on_metadata=meta_sink.update,
                max_attempts=max_http_attempts,
                thinking_config=thinking_config,
                include_temperature=True,
                max_tokens=max_output_tokens,
            )
        except TypeError:
            # Backward compatibility with simple two-argument test doubles.
            report = invoke("meta_rsi", evidence)
        manifest["elapsed_ms"] = int(meta_sink.get("elapsed_ms", (time.monotonic() - started_at) * 1000))
        manifest["response_model_version"] = meta_sink.get("model_version")
        manifest["response_id"] = meta_sink.get("response_id")
        manifest["finish_reason"] = meta_sink.get("finish_reason")
        manifest["http_attempts"] = int(meta_sink.get("http_attempts", 1) or 1)
        manifest["usage_metadata"] = _normalize_usage(meta_sink.get("usage_metadata"))
        measured_cost, cost_status = compute_measured_cost_usd(model, meta_sink.get("usage_metadata"))
        manifest["measured_cost_usd"] = measured_cost
        manifest["cost_status"] = cost_status

        verdict, findings, justification = _validate_review_response(report)
        if scan["high_risk_injection"] and verdict == "PASS":
            verdict = "FAIL"
            findings.append(
                {
                    "category": "prompt_injection_fail_closed",
                    "severity": "high",
                    "issue": (
                        "Model returned PASS, but deterministic scan detected high-risk "
                        "prompt-injection indicators in added diff lines. Escalated to FAIL "
                        "for independent human/Codex review."
                    ),
                }
            )
        manifest["opinion"] = verdict
        manifest["findings"] = findings
        manifest["justification"] = justification
        if checkpoint is not None and attempt is not None:
            evidence_hash = _sha256_text(json.dumps(manifest, sort_keys=True, ensure_ascii=False))
            finish_now = clock if now is not None else time.time()
            checkpoint.finish_attempt(
                checked_db,
                attempt,
                outcome="PARTIAL",
                evidence=evidence_hash,
                next_step="independent-human-or-codex-review",
                candidate_sha=head,
                now=finish_now,
            )
            manifest["attempt_receipt"] = {
                "allowed": True,
                "id": attempt["id"],
                "problem": attempt["problem"],
                "signature": attempt["signature"],
                "outcome": "PARTIAL",
                "evidence_sha256": evidence_hash,
            }
        return manifest
    except Exception as exc:
        manifest["elapsed_ms"] = int(meta_sink.get("elapsed_ms", (time.monotonic() - started_at) * 1000))
        manifest["http_attempts"] = int(meta_sink.get("http_attempts", 0) or 0)
        manifest["cost_status"] = "ERROR_CHECK_BILLING_IF_HTTP_SENT"
        outcome, transient, next_step = _classify_provider_error(exc)
        if checkpoint is not None and attempt is not None:
            finish_now = clock if now is not None else time.time()
            error_hash = _sha256_text(f"{type(exc).__name__}|{idempotency_key}")
            kwargs = dict(
                outcome=outcome,
                evidence=error_hash,
                next_step=next_step,
                candidate_sha=head,
                transient=transient,
                now=finish_now,
            )
            if transient:
                kwargs["retry_after"] = finish_now + 120
            checkpoint.finish_attempt(checked_db, attempt, **kwargs)
            manifest["attempt_receipt"] = {
                "allowed": True,
                "id": attempt["id"],
                "problem": attempt["problem"],
                "signature": attempt["signature"],
                "outcome": outcome,
                "evidence_sha256": error_hash,
            }
        if output_path is not None:
            manifest["opinion"] = "BLOCKED" if outcome == "BLOCKED" else "FAILED"
            manifest["findings"] = [
                {
                    "category": f"provider_error_{type(exc).__name__}",
                    "severity": "high",
                    "issue": f"Audit invocation did not complete ({type(exc).__name__}).",
                }
            ]
            manifest["justification"] = (
                f"Audit failed with {type(exc).__name__}; no approval or PASS verdict produced."
            )
            output_path.write_text(
                json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        raise


def collect_git_diff(
    base: str,
    head: str,
    *,
    repo_root: Path | None = None,
    use_merge_base: bool = False,
) -> tuple[str, list[str], bytes, bool]:
    """Read scoped git diff strictly from Git objects; never checks out or executes head."""
    base = _validate_sha(base, "base SHA")
    head = _validate_sha(head, "head SHA")
    cwd = str((repo_root or Path(__file__).resolve().parents[1]).resolve())

    def git(*args: str, binary: bool = False):
        cmd = ["git", "-c", "core.fsmonitor=false", *args]
        return subprocess.check_output(cmd, cwd=cwd, stderr=subprocess.PIPE, text=not binary)

    git("cat-file", "-e", f"{base}^{{commit}}", binary=True)
    git("cat-file", "-e", f"{head}^{{commit}}", binary=True)

    merge_base_used = False
    is_ancestor = (
        subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "merge-base", "--is-ancestor", base, head],
            cwd=cwd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
        == 0
    )
    if is_ancestor:
        effective_base = base
    elif use_merge_base:
        effective_base = git("merge-base", base, head).strip()
        _validate_sha(effective_base, "merge-base SHA")
        merge_base_used = True
    else:
        raise ValueError("base SHA is not an ancestor of head SHA (use --use-merge-base for open PRs)")

    if effective_base == head:
        raise ValueError("effective base and head are identical")

    names_raw = git(
        "diff", "--name-only", "--no-renames", effective_base, head, "--", *SCOPE
    )
    files_included = [line.strip() for line in names_raw.splitlines() if line.strip()]
    diff_bytes = git(
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--no-color",
        "--unified=3",
        effective_base,
        head,
        "--",
        *SCOPE,
        binary=True,
    )
    return effective_base, files_included, diff_bytes, merge_base_used


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="Full 40-char base commit SHA")
    parser.add_argument("--head", default="", help="Full 40-char candidate commit SHA (default: HEAD)")
    parser.add_argument("--use-merge-base", action="store_true", help="Audit open PR commit against merge-base(base, head)")
    parser.add_argument("--output", default="meta-audit.json", help="Output JSON report path")
    parser.add_argument("--model", default=os.getenv("GEMINI_REVIEW_MODEL") or DEFAULT_MODEL)
    parser.add_argument("--max-diff-bytes", type=int, default=DEFAULT_MAX_DIFF_BYTES)
    parser.add_argument("--max-input-tokens", type=int, default=DEFAULT_MAX_INPUT_TOKENS)
    parser.add_argument("--max-output-tokens", type=int, default=DEFAULT_MAX_OUTPUT_TOKENS)
    parser.add_argument("--max-thinking-tokens", type=int, default=DEFAULT_MAX_THINKING_TOKENS)
    parser.add_argument("--max-cost-usd", type=float, default=DEFAULT_MAX_COST_USD)
    parser.add_argument("--max-http-attempts", type=int, default=DEFAULT_MAX_HTTP_ATTEMPTS)
    parser.add_argument("--max-problem-attempts", type=int, default=DEFAULT_MAX_PROBLEM_ATTEMPTS)
    parser.add_argument("--db", default="", help="Optional private SQLite DB path outside repo checkout for anti-loop receipts")
    parser.add_argument(
        "--execute-live",
        action="store_true",
        help="Perform a paid Gemini API call (also requires META_RSI_GEMINI_AUDIT_LIVE_ENABLED=true and GEMINI_API_KEY)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    base = _validate_sha(args.base, "base SHA")
    if args.head:
        head = _validate_sha(args.head, "head SHA")
    else:
        head = subprocess.check_output(
            ["git", "-c", "core.fsmonitor=false", "rev-parse", "HEAD"],
            text=True,
        ).strip()
        head = _validate_sha(head, "HEAD SHA")

    dry_run = not args.execute_live
    if not dry_run:
        if os.getenv("META_RSI_GEMINI_AUDIT_LIVE_ENABLED") != "true":
            raise SystemExit("Live call refused: set META_RSI_GEMINI_AUDIT_LIVE_ENABLED=true to authorize paid Gemini audit")
        if not os.getenv("GEMINI_API_KEY", "").strip():
            raise SystemExit("Live call refused: GEMINI_API_KEY is missing")
        os.environ["GEMINI_REVIEW_MODEL"] = args.model
        os.environ.setdefault("GEMINI_GENERATION_MODEL", args.model)

    effective_base, files_included, diff_bytes, merge_base_used = collect_git_diff(
        base, head, use_merge_base=args.use_merge_base
    )

    output_path = Path(args.output)
    db_path = Path(args.db) if args.db else None

    if dry_run:
        invoke = None
    else:
        try:
            from .brs_engineering_dispatcher import gemini_patch_review
        except ImportError:
            from brs_engineering_dispatcher import gemini_patch_review
        invoke = gemini_patch_review

    result = audit(
        effective_base,
        head,
        diff_bytes,
        invoke,
        requested_base=base,
        merge_base_used=merge_base_used,
        files_included=files_included,
        model=args.model,
        dry_run=dry_run,
        max_diff_bytes=args.max_diff_bytes,
        max_input_tokens=args.max_input_tokens,
        max_output_tokens=args.max_output_tokens,
        max_thinking_tokens=args.max_thinking_tokens,
        max_cost_usd=args.max_cost_usd,
        max_http_attempts=args.max_http_attempts,
        max_problem_attempts=args.max_problem_attempts,
        db_path=db_path,
        output_path=output_path,
    )
    output_path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if result.get("opinion") == "BLOCKED":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
