# Meta-RSI — narrow Gemini advisory auditor integration

Scope: `CT-01` / `IN-01` engineering governance only. This change is **intentionally
separated** from the heavier PR #1155 infrastructure bootstrap (persistent runner,
independent Docker verifier, Release Coordinator bootstrap selection, and WES
watchdog labels). It is built directly on current `main` so existing `LE-04`,
`BAES`, `Release Coordinator`, and all trading engines remain unchanged.

## Reused existing components (no parallel architecture)

- `scripts/sitecustomize.py` + `scripts/comment_quality.py`: existing governed Gemini
  transport adapter. Optional opt-in keyword arguments (`include_temperature`,
  `thinking_config`, `max_attempts`, `on_metadata`) preserve **identical** default
  behavior for all other BriefRooms modules (News, AI Outlook, GSE, Self-Healing,
  and Release Coordinator).
- `scripts/brs_engineering_dispatcher.py`: extends `gemini_patch_review()` with
  the `meta_rsi` role while keeping existing `audit` and `architect` prompts and
  behavior unchanged.
- `scripts/brs_engineering_checkpoint.py`: adds the additive `eng_attempt_scopes`
  and `eng_attempts` tables with the same API (`reserve_attempt`, `finish_attempt`,
  `attempt_history`) as PR #1155 to prevent duplication during future reconciliation.
- `scripts/brs_engineering_meta_audit.py`: bounded diff collector, secret/prompt-injection
  scanner, dry-run cost estimator, idempotency/anti-loop guard, and advisory JSON
  manifest writer.
- `.github/workflows/meta-rsi-validation.yml`: read-only PR validation plus manual
  `workflow_dispatch` dry-run (default) and gated live advisory audit running
  exclusively from trusted `main`.

## Safety, independence, and anti-loop guarantees

- **No untrusted code execution:** candidate commits are read strictly from Git
  objects (`git diff --no-ext-diff --no-textconv --no-renames`). Open PRs can be
  audited pre-merge using `--use-merge-base` without checking out or executing
  candidate code.
- **No builder transcript:** Gemini receives only the bounded scoped diff,
  file list, SHA identities, and a random `untrusted_diff_nonce` boundary.
- **Prompt-injection & secret defense:** added/context lines are scanned before
  any outbound API call. Potential secrets block transmission without echoing the
  matched value. High-severity prompt-injection indicators (override instructions,
  fake role headers, hidden bidi/zero-width Unicode, exfiltration hints) force
  `FAIL` (fail-closed) even if the model returns `PASS`.
- **Advisory only:** reports always hardcode `advisory_only: true`,
  `human_approval: false`, and `release_authority: false`. A green workflow or
  `PASS` opinion never approves a PR, merges code, mutates `main`, or touches
  trading/policy/state.
- **Self-review rule:** ChatGPT/Codex remains the primary implementation agent;
  Gemini serves as independent auditor. If Gemini implements a patch, an
  independent Codex or authorized human review is required before merge.
- **Cost & loop control:** CLI and workflow default to `dry_run`. Live calls
  require explicit `--execute-live`, `META_RSI_GEMINI_AUDIT_LIVE_ENABLED=true`,
  and `GEMINI_API_KEY`. Hard caps enforce `max_diff_bytes`, `max_input_tokens`,
  `max_output_tokens`, `max_thinking_tokens`, `max_cost_usd`, and `max_http_attempts`.
  Unknown models fail closed. Missing `usageMetadata` produces
  `measured_cost_usd: null` (`missing != 0`). Repeat calls for an identical
  `idempotency_key` replay the saved result or are blocked by the private SQLite
  checkpoint (when `--db` is supplied outside the repository checkout).

## Running the first real Gemini audit (after owner authorization)

1. Run offline tests and architecture guards (CI runs these automatically on PR):
   - `python -m unittest discover -s tests -p 'test_brs_engineering_*.py' -v`
   - `python -m unittest -v tests.test_ai_provider_preflight`
   - `python scripts/validate_architecture_bootstrap.py`
2. Configure a dedicated project-scoped `GEMINI_API_KEY` with a billing cap in
   Google AI Studio / Google Cloud.
3. Dispatch **Meta-RSI Validation** on `main` with `dry_run=true`, `audit_base`,
   and optional `audit_head` (pre-merge PR SHA). Inspect `meta-rsi-advisory-dry-run`
   (`files_included`, `estimated_input_tokens`, `max_estimated_cost_usd`, `security_scan`).
4. Only after approving the dry-run estimate, set repository variable
   `META_RSI_GEMINI_AUDIT_LIVE_ENABLED=true`, re-dispatch with `dry_run=false`,
   `model=gemini-3.5-flash-lite` (or `gemini-3.5-flash`), `max_cost_usd=0.15`,
   and `max_http_attempts=1`.
5. Review the uploaded `meta-rsi-advisory` artifact (`meta-audit.json`), then
   disable `META_RSI_GEMINI_AUDIT_LIVE_ENABLED` again if running one-off audits.

Rollback: disable or revert `.github/workflows/meta-rsi-validation.yml` and unset
`META_RSI_GEMINI_AUDIT_LIVE_ENABLED`. No production publisher, trading engine, or
existing state migration is affected.
