# BRs Engineering Harness — Self-Healing Runtime v1

## Authority and activation

Engineering maintenance in CT-01 / IN-01 only; extends the state machine
`scripts/brs_engineering_loop.py` from PR #1128. The News Editorial Guardian
and its tests from PR #1129 are prerequisites. This is a runtime actuator, not
another news publisher, investment engine, or general release authority.

`.github/workflows/brs-self-healing.yml` runs hourly at minute 51 UTC after it
is on main, plus manual dispatch on main. GitHub cron is best effort. PR events
perform read-only validation, never model calls or writes. No ChatGPT session
is needed for the scheduled runtime.

Required runtime configuration:
- existing `GEMINI_API_KEY` and approved Gemini adapter/models;
- `BR_SELF_HEAL_TOKEN`: dedicated, expiring repository-scoped fine-grained
  bot credential, Contents/Pull requests/Issues read-write for candidate refs,
  no Actions/admin/workflows permission. Keep main protected from this actor.
  A normal GITHUB_TOKEN-generated push/PR may suppress required CI events;
  use the dedicated credential to trigger normal PR validation.
- GitHub-hosted CI; private main-only Docker runner for the persistent controller; Python 3.11 image and existing adapter
  dependency requests. No new provider endpoint or production data writer.

Do not store credentials in repository files. Missing configuration fails
closed; do not claim that the runtime is operational merely because CI passes.

## Cycle

1. DETECT: run the immutable scoped regression suite (including retained
   generated tests); inspect current marker-matched PL/EN public Guardian
   findings. No action on a clean or previously tracked incident.
2. DIAGNOSE: use the existing governed Gemini JSON adapter on bounded public
   code and evidence; never send raw CI logs, private records or credentials.
3. REPAIR: allow exact, unique text replacements in four explicitly listed
   deduplication modules and one new incident-specific unittest file. Existing
   tests, workflows, risk/policy and data are not editable. No shell from model. AST checks reject new unsafe imports or operations; isolation and independent review remain mandatory.
4. VERIFY: new test must fail by assertion on the unchanged base; candidate
   must pass the scoped suite including the new test. Run both in a read-only
   container without network, credentials, runner home or Git metadata.
5. LEARN: persist checkpoint and content fingerprint in a run artifact; keep the
   new regression test in the repair PR. At most two proposals per incident;
   exhausted incidents become deduplicated architect-review issues.
6. PUBLISH CANDIDATE: isolated writer revalidates paths, exact base, exact
   verified Git commit SHA and checkpoint. Create a unique branch and PR; never push
   main, force-push, or execute candidate code with write credentials.

A passed candidate is not a release. Independent exact-commit tests, audit,
architect review and existing branch protection remain mandatory. A verified candidate Git SHA is not an authenticated release attestation. The engine
does not auto-approve, auto-merge, deploy, reset timestamps or dispatch trading.
Existing newsroom publisher/recovery owns operational publication.

## Limits / rollback

Initial adapter repairs reproducible errors in deterministic news duplicate
logic; other failures (publisher orchestration, freshness, missing source,
language quality, investment engines) are not silently treated as repairable.
Unknown semantic errors and model false positives remain possible; independent
review must establish the factual regression, not merely a green test.
Model/infrastructure errors fail visibly; no candidate is written on failure.
A closed repair PR/incident prevents blind retry of the same fingerprint.
Artifacts retained 30 days; PR/issue and committed regression provide durable
lineage. Do not commit raw model logs.

Disable workflow or revoke its dedicated credential to stop automated writes;
close or revert an affected repair PR using ordinary reviewed GitHub process.
No runtime data migration. Before enabling on main, independently verify
negative cases, actual sandbox red/green reproduction and normal CI triggering.


## Persistent runner and read-only rehearsal

**Deployment gate for the current public, personal-account repository.**
At the 2026-12-04 preflight, `Maja2711/briefrooms-site` was public and
owned by a User, not an Organization. GitHub's restricted runner groups are
organization/enterprise facilities. The required group and workflow-ref ACL
cannot be assumed to exist for this repository. Do not register an unrestricted
repository-level self-hosted runner or replace the group with a label-only
selector: a public PR must not be able to access the private DB or runner host.
Keep `BRS_SELF_HEAL_RUNNER_READY` unset until an administrator demonstrates
the required isolation. A reviewed organization runner design or a separately
reviewed private control-plane design is required; the latter also needs
authenticated run/artifact binding and cannot reuse a foreign receipt as proof.
Do not transfer or change repository visibility as part of this candidate.
[GitHub runner group documentation](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/manage-access).


Provision a Linux runner group `brs-engineering-private` with the label
`brs-engineering-persistent`. Restrict its use to this repository's reviewed
`.github/workflows/brs-self-healing.yml@refs/heads/main`. On its persistent volume,
create a private directory (0700), then initialize the existing Harness checkpoint as the runner
identity with `umask 077` and `python -c "from scripts.brs_engineering_checkpoint import connect; connect('/private/path/engineering.db').close()"`.
Use the actual durable mount instead of the example path. The file must have mode 0600
and survive runner restarts outside the checkout and runner temp. Set the repository
variable `BRS_ENGINEERING_DB` to its absolute path.

Set `BRS_SELF_HEAL_RUNNER_READY=true` only after restricting runner access. With
`BRS_SELF_HEAL_WRITER_ENABLED` unset, dispatch the main workflow twice across
a runner restart and verify the same DB, report and `confirm-observation`.
This reads the DB and tests the baseline without reserving attempts or calling Gemini.
Infrastructure blocks suppress publication. If the same incident and conditions recur
after a successful candidate push but failed PR creation, the existing controller
reads the PARTIAL SQLite receipt and hands off only the exact matching remote
commit, without another model call. The writer fetches without checkout, verifies
the exact head, single parent and allowed diff (modified newsroom modules and one
new incident regression), then creates the ordinary repair PR; independent
verification and release gates are unchanged. One recovery dispatch per verified
candidate is fenced in the same SQLite checkpoint; repeated failures, missing or
divergent branches, expired leases and candidates never pushed remain blocked
for reconciliation.
For a provider configuration repair, record the verified operations change ID in
`BRS_ENGINEERING_CONDITIONS`. It changes the input signature within the original budget.
Only an authorized operator can separately enable the bounded repair writer after review.
The operational receipt is `confirm-runtime`; clean runs do not exercise provider credentials.
