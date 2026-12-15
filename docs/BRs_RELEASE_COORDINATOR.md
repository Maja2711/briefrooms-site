# BRs Release Coordinator — controlled production release v1

## Purpose and authority

A main-owned engineering **release** lane, separate from repair authority.
Pilot scope: CT-01 / IN-01 and the integrated Engineering Harness + Guardian +
Self-Healing PR #1132. It is not an investment engine, publisher, policy
promoter, or replacement for GitHub branch protection.

The user authorizes repair and release **after** gates. Builder and
Self-Healing still never merge, approve, deploy, alter policy or trading state.
Only the trusted Release Coordinator may request a normal GitHub PR merge
under the explicit scope below. It never pushes directly to main or uses a
bypass. Bootstrap this coordinator through a normally reviewed PR; it cannot
approve or merge its own bootstrap.

## One release lane

- Observe bootstrap #1132 by default. To select the reconciled #1155 after its external
  reviewed merge, the owner sets `BR_RELEASE_BOOTSTRAP_PR=1155` and
  `BR_RELEASE_BOOTSTRAP_HEAD` to the independently approved 40-character head.
  The fixed repository, branch, exact approvals from two independent collaborators,
  and merge ancestry on main are verified. Changes to the pin require a new review.
- Once the selected bootstrap has a confirmed operational main run, admit only
  same-repository `brs/self-heal/news-<16 hex>` branches, with one matching
  new regression and changes restricted to the four permitted dedupe modules.
- No rename/deletion, unapproved path, foreign repository, production data,
  trading engine, policy, secrets, or release-coordinator self-modification.
  A change outside the allowlist requires a reviewed scope revision.
- If main advances, submit a fresh single-parent repair against the new base for CI
  and review. A merge commit from updating the candidate branch fails the verifier.
  Conflicts go to the existing Engineering Harness handoff.
- Request actual GitHub reviews from two owner-designated independent
  collaborators (audit, architect). They must be different from the PR author,
  candidate commit authors/committers and release identity. Approval must
  reference the exact current head SHA; unresolved changes requested block.
  An AI text review, self-review or structural evidence record is not approval.
- Require named CI workflows from the trusted main policy plus every observed
  PR workflow at the head SHA to succeed. Independently require GitHub native
  merge state clean and strict up-to-date required status checks, stale review
  dismissal and at least two approvals. New head invalidates evidence.
- Before native merge, refresh head/base, main ref, review, protection and CI.
  Submit a normal merge with expected head SHA; confirm returned commit
  via GitHub. No admin override or direct ref update. Native strict protection
  must reject a concurrent incompatible base change. A repo that continuously
  writes main may require a coordinated release window or a separately reviewed
  native merge-queue integration; this v1 does not bypass strict freshness.
- After merge, verify ancestry on main and real scheduled/manual
  `brs-self-healing.yml` runs after merge. CI is never deployment evidence.
  Only a successful `confirm-runtime` job proves an operational cycle. A read-only
  `confirm-observation` can qualify only for a dry run. Verify provider and writer access separately. The next release additionally needs a clean post-merge cycle and fresh bilingual, marker-matched live production health for a publication after the previous repair merged.
  No automatic rollback or repeated workflow dispatch.

## Operational setup (owner)

**2026-12-04 compatibility preflight:** Daily EUR/USD (`daily-eurusd-monitor.yml`),
WES (`investments-wes.yml`), Stock v2 (`stock-trading-v2-production.yml`)
and PL/EN news (`publish-news.yml`) all contain direct main pushes under
existing production authority. These are confirmed examples, not an exhaustive
writer inventory. Do not enforce a blanket PR-only rule until the full writer
inventory and scoped protection design have been reviewed and exercised outside
production. Do not add repair/release actors to a bypass list. Preserve
risk monitoring, immutable ledgers and publication freshness during any
migration. Required `validate-controller` now runs on every PR, with the
existing runtime jobs remaining main-only. A required workflow with a path
filter would otherwise leave unrelated PRs pending.
[GitHub required checks documentation](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks).


This is not active until merged, configured, and observed. The main workflow
runs approximately every 15 minutes (GitHub cron is best effort).
PR validation is read-only and has no release secret. Start in dry-run mode.

1. Create a dedicated **non-admin ordinary write collaborator** identity for
   releases, distinct from builders/reviewers. Configure a repository-scoped
   expiring fine-grained token as Actions secret `BR_RELEASE_TOKEN`:
   Metadata read, Contents read/write, Pull requests read/write,
   Actions read, Issues read/write. Do not grant admin write or bypass rights.
   A workflow-file-changing PR may require additional GitHub permissions;
   if GitHub rejects the merge, stop and review permissions with the owner.
   Never use the owner/admin token as a workaround.
2. Set Actions variables `BR_RELEASE_AUDITOR` and
   `BR_RELEASE_ARCHITECT` to two actual independent GitHub collaborators with
   review authority. Do not use fabricated accounts or builder identities.
3. Confirm existing `GEMINI_API_KEY` and `BR_SELF_HEAL_TOKEN` presence.
   Only a boolean is passed to the coordinator, not their values. Presence
   does not establish validity or a successful repair write.
4. Audit existing main rules and production-owned writer workflows before
   changing protection. Require strict status checks, at least two approving
   reviews, dismissal of stale approvals, no force pushes/deletions. Classic
   protection must enforce admins; active rulesets can be read by Metadata
   permission. Exclude the release identity from every bypass list. A
   non-admin token cannot inspect all bypass actors, so the owner must verify
   that condition. Preserve separately authorized publisher/trading writer
   contracts; do not change those workflows to make this pilot pass.
5. Run the workflow on main in dry-run with `BR_RELEASE_ENABLED=false`.
   Inspect the artifact. After independent review of the bootstrap and
   confirmation that the actor cannot bypass protection, set
   `BR_RELEASE_ENABLED=true`. In dry-run no API mutation is performed.

The workflow writes a sanitized per-run artifact, retained 30 days. GitHub
PR reviews, CI, merge commit, and runtime IDs remain the durable evidence.
HTTP errors, unavailable protection evidence, missing reviewers, conflicts,
unattributed commits, or incomplete API pagination fail closed. A green unit
test is not a real API integration test. No model service is invoked by this
coordinator. GitHub authentication uses the fixed api.github.com origin only.

## Rollback

Set BR_RELEASE_ENABLED=false or disable the workflow, revoke the dedicated
token if necessary. No data migration or trading state writes. Revert a
released code change through the ordinary reviewed PR process.

## Executable automated review bridge

The existing dispatcher and SQLite DAG now execute two separate Gemini review calls for the exact allowlisted newsroom repair PR snapshot (full before/after files, Git blob hash verified), without builder transcripts or executing candidate code. The read-only main-owned Release Coordinator observation job runs even without release credentials and uploads sanitized same-run evidence. The writer rechecks both roles, exact head/base, PR and run ID; stale/missing evidence blocks repair merges. The queue is local to this runner invocation; no cross-run persistent database is claimed for this Actions adapter. Gemini checks are technical evidence, not independent human approvals or proof of distinct model providers. The original human/native protection gates remain; solo-owner auto-release is not enabled. The bootstrap cannot approve itself. Live Gemini invocation and production runs remain unverified before merge.

## Explicit solo-owner policy (not enabled by default)

`BR_RELEASE_POLICY=solo-ai-v1` supports only bounded newsroom repair PRs after independently reviewed selected bootstrap has been merged and its runtime observed. It never releases its own bootstrap. Requires both separate main-owned automated reviews, exact SHA/base/current-run evidence, existing mandatory CI, ordinary non-admin release actor, live protection with enforced pull requests, strict required `validate-controller` and `validate-bootstrap` contexts and no force pushes or deletion. Any existing native human approvals remain enforced by GitHub. Do not remove existing protection to activate. Human-v1 remains the default. No human review is fabricated. For solo mode leave BR_RELEASE_AUDITOR/ARCHITECT unset. The owner must explicitly configure the mode and verify non-bypass protection and the current production writer paths; branch-wide strict checks may block current data publishers. Do not enable the writer until a separately reviewed protection design preserves those writers. This is not proof of independent human review or full autonomy.

Set `BR_RELEASE_DRY_RUN=true` with `BR_RELEASE_ENABLED=false` to exercise the full read-only coordinator gate (requires release identity for permission inspection). Without these variables, only the read-only observation job runs. Exact Git tree mode and blob identity are verified before review; symlinks and executable files are excluded.


## Independent reproduction at release

The isolated `verify-repair` job runs trusted main code with read-only permissions. It receives
the selected PR number and immutable snapshot from the current observation, exports the parent
and candidate from Git, and runs the regression and scoped suite in separate Docker sandboxes.
Only the credentialed coordinator consumes the same workflow run and attempt's immutable
artifact. Both policies require the exact PR, parent/current main, head, changed paths and
two successful reproduction checks before dry-run readiness or a merge. Failed, skipped,
empty, stale or foreign evidence cannot authorize a merge. The separate hourly verifier
provides diagnostics. Its artifact cannot substitute for this run's evidence.
