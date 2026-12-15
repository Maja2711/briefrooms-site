# BAES — integrated engineering bootstrap

One integration PR: #1132. Source snapshots: #1128 `27af8ea388d9cf7837576fb9af73a42a4578c53c`, #1129 `07e59b1e58a2cf046847a1505de981b2a28f741f`, #1132 `549ecaf46b5fc16371fbfbe00b4683d195920ca5`, #1133 `7f0fabb4564091890e10b78294047c33433a8a66`, #1137 `c38de739a1d52465089a5a157dfae2a1d7088140`. Main base `573f26045d4d814b937c79f06a55cee8ab93a767`. Preserve the latest Harness distinct-identity gate. Do not merge dependency PRs independently or silently drop subsequent changes.

## Runtime contracts

- CT-01 / IN-01 Guardian and existing health/recovery workflows own detection and publication. No new production data writer.
- Self-Healing uses existing engineering state machine, isolated red/green regression and exact Git candidate; a separately opted-in, protected, ordinary-write identity may open a bounded newsroom PR or incident. Default is artifact-only. No main writes.
- Persistent Orchestrator owns supervised SQLite DAG and Codex role dispatch for the profile-repair pilot. Its advisory role reports and candidate file hashes are not release approvals. Private persistent runner and real Codex authentication are outstanding; no second production repair scheduler is added. It is not yet connected as an authenticated release evidence provider.
- Release Coordinator observes GitHub PRs, exact SHA reviews, CI and main runtime. It cannot merge its own bootstrap under either policy or substitute model verdicts for required human approvals. Automatic repair merges are blocked until a trusted red/green receipt verifier binds the exact base and head. The integrated bootstrap contains the coordinator itself and is intentionally outside its automatic merge allowlist. No weakening of current release gates.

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


## LE-04 learning repair pilot — bounded artifact only

The existing self-healing workflow also contains an opt-in LE-04 adapter
(`BR_LEARNING_REPAIR_PILOT_ENABLED=true`). It can propose a correction only
to the canonical episode-count expression of `_learning_details` in
`scripts/experiment_registry_learning_extension.py`. The initial eligible
signal is an assertion failure in the existing synthetic A/B/C registry test;
infrastructure errors and clean results do not invoke the model. The adapter
exports only four source/test files, reuses the BAES state machine, governed
Gemini transport and no-network sandbox, and runs unchanged registry tests
before accepting an artifact. Maximum two proposals per run. It cannot change
any other expression, existing test, experiment, authority, policy, promotion,
decision, data, workflow or repair-controller code. The read-only numeric expression grammar prohibits arbitrary calls, mutations,
and access outside the episode-count key. Controller preflight uses a frozen
known-good target fixture so actual eligible source corruption cannot disable
its own repair; immutable registry tests still exercise the actual target.
Exact verbose unittest IDs, counts and verdicts must match the trusted fixture
inventory (no skips); output digests identify each actual execution, and are
not required to match independently replayed timing-dependent output. The report binds all four source/test
hashes, candidate Git blob SHA-1 and SHA-256, main SHA, workflow run/attempt,
mode and model-transport attempt count. A separate hosted runner,
without Gemini or writer credentials, downloads the same-run artifact,
reconstructs the candidate from its own exact Git export, checks identities
and independently repeats RED and full GREEN. Only the exact independent
verdict `independently_verified_proposal` is repair evidence for this blob;
it is not a commit, release attestation or human approval. No branch, issue,
PR, merge or production write is available to this adapter. The artifact
requires ordinary independent review before a human-authored release.

A manually dispatched main run may set `learning_rehearsal=true` while
`BR_LEARNING_REPAIR_PILOT_ENABLED=true`: the known-good numeric expression is
corrupted **only in a disposable copy**, labeled `synthetic_rehearsal`, then the
real configured model must propose a repair and a separate runner must verify
it. A rehearsal is not a prospective production fault. Scheduled runs are
always `prospective`; a clean result never calls a model and is not repair
proof. Provider failure, malformed evidence, rejection or unsuccessful
rehearsal does not qualify as success. The verifier binds the trusted dispatch
mode and fails closed on a mismatch. For a one-time rehearsal, disable the
pilot opt-in afterward unless ongoing monitoring is explicitly authorized.
The newsroom proposal job is separately opted in through
`BR_NEWS_SELF_HEAL_PROPOSE_ENABLED=true` or the already governed writer opt-in;
it is excluded from a learning rehearsal. All writers remain disabled by
default. PR validations use an independent concurrency group, preserving the
singleton main runtime.

The newsroom writer additionally requires explicit
`BR_SELF_HEAL_ENABLED=true`, matching dedicated `BR_SELF_HEAL_ACTOR`,
ordinary non-admin write access and verified strict main protection. Default
off; no credentials or owner permission changes are included. The release
coordinator remains incapable of autonomous merge until separately reviewed
trusted red/green attestation verification exists. No new scheduler or
production authority is introduced.
