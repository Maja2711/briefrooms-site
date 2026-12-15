# BAES — integrated engineering bootstrap

One integration PR: #1132. Source snapshots: #1128 `27af8ea388d9cf7837576fb9af73a42a4578c53c`, #1129 `07e59b1e58a2cf046847a1505de981b2a28f741f`, #1132 `549ecaf46b5fc16371fbfbe00b4683d195920ca5`, #1133 `7f0fabb4564091890e10b78294047c33433a8a66`, #1137 `c38de739a1d52465089a5a157dfae2a1d7088140`. Main base `573f26045d4d814b937c79f06a55cee8ab93a767`. Preserve the latest Harness distinct-identity gate. Do not merge dependency PRs independently or silently drop subsequent changes.

## Runtime contracts

- CT-01 / IN-01 Guardian and existing health/recovery workflows own detection and publication. No new production data writer.
- Self-Healing uses existing engineering state machine, isolated red/green regression and exact Git candidate; opens bounded repair PR or incident. No main writes.
- Persistent Orchestrator owns supervised SQLite DAG and Codex role dispatch for the profile-repair pilot. Its advisory role reports and candidate file hashes are not release approvals. Private persistent runner and real Codex authentication are outstanding; no second production repair scheduler is added. It is not yet connected as an authenticated release evidence provider.
- Release Coordinator observes GitHub PRs, exact SHA reviews, CI and main runtime. It cannot merge its own bootstrap or substitute model verdicts for human approvals. The integrated bootstrap contains the coordinator itself and is intentionally outside its automatic merge allowlist. No weakening of current release gates.

## Activation sequence

1. Validate all component suites on this combined SHA, confirm production data paths unchanged, independent audit and architecture review. No self-approval.
2. Bootstrap with the owner-authorized, independently reviewed PR procedure. Current owner-only repository has no configured collaborators or branch rules; do not claim these exist. Before automatic code releases, design a separately reviewed solo-owner automated evidence policy, verify real independent agent invocations, and protect code releases without breaking existing data writers. Do not enable or remove protection indiscriminately.
3. Verify scoped Gemini and self-heal credentials, trusted persistent Codex runner, and dedicated release identity. No secrets in repo. Start read-only/dry-run; no live service credential is asserted configured.
4. Observe actual scheduled/manual main runs, then one prospective newsroom incident from detection through repaired PR, independent evidence, merge and production health. CI alone is not proof of activation. Do not auto-enable the release writer until all gates are satisfied.

Rollback: disable new workflows or revoke dedicated credentials; revert code by normal reviewed PR. No data or trading state migration. Keep existing publisher, trading, risk and promotion authority intact.

## Executable automated review bridge

The existing dispatcher and SQLite DAG now execute two separate Gemini review calls for the exact allowlisted newsroom repair PR snapshot (full before/after files, Git blob hash verified), without builder transcripts or executing candidate code. The read-only main-owned Release Coordinator observation job runs even without release credentials and uploads sanitized same-run evidence. The writer rechecks both roles, exact head/base, PR and run ID; stale/missing evidence blocks repair merges. The queue is local to this runner invocation; no cross-run persistent database is claimed for this Actions adapter. Gemini checks are technical evidence, not independent human approvals or proof of distinct model providers. The original human/native protection gates remain; solo-owner auto-release is not enabled. The bootstrap cannot approve itself. Live Gemini invocation and production runs remain unverified before merge.

## Explicit solo-owner policy (not enabled by default)

`BR_RELEASE_POLICY=solo-ai-v1` supports only bounded newsroom repair PRs after independently reviewed bootstrap #1132 has been merged and its runtime observed. It never releases its own bootstrap. Requires both separate main-owned automated reviews, exact SHA/base/current-run evidence, existing mandatory CI, ordinary non-admin release actor, live protection with enforced pull requests, strict required `validate-controller` and `validate-bootstrap` contexts and no force pushes or deletion. Any existing native human approvals remain enforced by GitHub. Do not remove existing protection to activate. Human-v1 remains the default. No human review is fabricated. For solo mode leave BR_RELEASE_AUDITOR/ARCHITECT unset. The owner must explicitly configure the mode and verify non-bypass protection and the current production writer paths; branch-wide strict checks may block current data publishers. Do not enable the writer until a separately reviewed protection design preserves those writers. This is not proof of independent human review or full autonomy.

## Reconciliation against current main (2026-12-15)

Reconciled the existing integrated branch against main `699ec44c8843ad30e2cee919c467e76bf6cabb1b` without force-push or replacing current production state. Both architecture maps retain version 1.54 and all newer main-owned entries. This synchronization does not constitute independent review, runtime activation, secret configuration or authorization to widen the repair allowlist. LAB recovery is owned by the existing health/registry workflows; BAES code repair remains newsroom-only until a separately reviewed learning-plane adapter and release policy are available.
