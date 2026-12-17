# Meta-RSI #1154 — bounded implementation and remaining acceptance gates

This is a review candidate, not an activated production system or evidence of improved profitability.

## Reconciliation and lineage

Starting main snapshot: `dc84e9f6715be275f5877c69154b75d8527d06d7`.
Integration source #1132: `321cfd795fca2761dd0de293fb77b2cb5b7355c0`.
Its source baseline: `573f26045d4d814b937c79f06a55cee8ab93a767`.
Independent verifier #1134: `edbc8bc3c1801500d83e4e5ec022723cb72d9f5d`.
Latest dependency heads rechecked: #1128 `27af8ea388d9cf7837576fb9af73a42a4578c53c`,
#1129 `07e59b1e58a2cf046847a1505de981b2a28f741f`,
#1133 `7f0fabb4564091890e10b78294047c33433a8a66`,
#1137 `c38de739a1d52465089a5a157dfae2a1d7088140`.
No dependency PR is closed, merged or rewritten by this candidate.

This successor retains only the scoped engineering/news implementation from #1132,
applies its source changes onto current main files, and retains newer main architecture.
Data/news/public-page and trading-state differences on the old branch are excluded.
The old 45-file description describes intended scope, not the current PR diff.
Map version changes that expected 1.52 were reconciled with current 1.54 and advanced
to synchronized 1.55; the architecture validator follows the same version.

## Impact surface

Modules: existing BAES/Harness within CT-01 / IN-01; LE-08 / LE-09 diagnostics
for TR-05. LE-11 authority and its model promotion gates remain unchanged.
No second governance engine, scheduler, public ledger, production-state writer or
trading authority is introduced. Existing publisher/health readers consume Guardian
findings. Self-Healing consumes attempt receipts; the existing checkpoint owns them.
Independent Verifier consumes candidate Git objects; Release Coordinator remains
main-owned and subject to existing protection/review policy.

The private engineering SQLite schema adds eng_attempt_scopes and eng_attempts.
Reserve under BEGIN IMMEDIATE before invoking a method; finish with a fenced token.
Identity includes component, content version, failure fingerprint and input hash.
Budgets freeze at first reservation (default six attempts, one hour; hourly newsroom caller uses three hours). A failed method
cannot repeat under the same signature; changed inputs/methods share the same problem
budget. Evidenced transient results allow at most one retry after 60..3600 seconds.
Expired/in-flight attempts block new work until an authorized external-effect
reconciliation; there is deliberately no automatic reset or hidden replay.
Only hashes, bounded identifiers, timestamps and candidate SHA enter these receipts;
raw provider logs, credentials and article payloads do not enter the attempt table.

Builder outcomes: PARTIAL, RETRYABLE, BLOCKED, FAILED, NO_OP. SUCCESS_PROVEN is reserved
and rejected by the builder API. A tested candidate and even a merged SHA cannot close
a production incident. The trusted independently authenticated runtime path is still
required to attest deployed behavior. Declared identity and artifact structure alone
are not authentication. Existing COMPLETE means local candidate-stage completion only.

Self-Healing requires a private persistent BRS_ENGINEERING_DB outside its checkout;
the hosted runner is not claimed to provide one. Missing storage blocks provider use.
Unchanged conditions across process restarts select no already-attempted method.
Invalid proposals and provider failures are retained; unknown effects remain blocked.
Clean observations are NO_OP, never fabricated learning events.

WES labels distinguish source, authorization and execution-evidence failures from
valid FLAT and research uncertainty. They grant no unlock/fill authority and do not
assert economic benefit. Actual outcomes and counterfactuals remain separate.

Migration is additive and private; no historical outcomes are imported. Rollback:
disable affected workflow/credential via authorized operations, revert reviewed code,
retain private DB for incident reconciliation. Never clear memory merely to retry.

## Verified blockers and unfinished scope

P0-A source now requires the existing private DB before detection in both rehearsal
and operational modes. A failed preflight produces a blocked report and cannot publish
an exhaustion issue. Read-only and operational main receipts are distinct.

P0-B source requires same-attempt red/green evidence on the exact single-parent repair
in both policies. The coordinator only observes the original or explicitly pinned
successor bootstrap. It cannot merge either bootstrap. See `BRs_RELEASE_COORDINATOR.md`
and `BRs_SELF_HEALING_RUNTIME.md` for the exact variables and the read-only rehearsal.

After a repair merge, advancing another repair requires a clean scoped runtime and
fresh bilingual, marker-matched production health on the runtime commit, with a
publication after the merge. Missing, stale, failed and already-tracked evidence
keep the repair pending. This receipt does not prove a causal improvement.

The Stock Trading browser audit was replayed on the exact main base
`d9b768385c78d091d0aedf09392c62da0f712b65` using the same Ubuntu 24.04 image,
Python 3.11, Playwright 1.54 and unchanged audit. On both runs it timed out after
15 seconds waiting for `.str-overview-position` when GPW and US had zero open
positions. The original Stock validation passed its economics checks and 61 unit
tests before the UI failure. The repair belongs in the audit: wait for a loaded
room, assert empty state and zero cards for flat portfolios, and retain counts
and visibility assertions for open positions in both languages.
[Main baseline](https://github.com/Maja2711/briefrooms-site/actions/runs/47330330234/job/145032037361)
and [PR comparison](https://github.com/Maja2711/briefrooms-site/actions/runs/47327208386/job/145021335223).

| External gate | Action and acceptance evidence |
| --- | --- |
| Native protection | Repository administrator must review the impact on existing main-owned publishers, enforce PRs, strict mandatory `validate-controller` and `validate-bootstrap`, two approvals with stale dismissal, admin enforcement, no bypass by release actor, force pushes or deletion. Inspect effective rules on main using an authorized account. |
| Bootstrap reviews and merge | Two independent authorized reviewers review the final #1155 head and submit GitHub approvals tied to that SHA. The authorized release owner merges via the ordinary protected PR path after required checks pass, then selects #1155 and pins that head. |
| Private runtime | Restrict the persistent runner group to the reviewed main workflow, mount and initialize the existing DB, verify the same checkpoint survives a restart and complete the read-only rehearsal described in the runtime document. |
| Identities and credentials | Owner verifies separate ordinary write release and repair identities with no bypass, configures the two independent reviewer logins and scoped secrets outside Git. Verify Gemini and Codex with actual authorized test calls on their designated paths. Keep release disabled for the dry run. |
| Operational acceptance | Record read-only main run IDs, then, after separate authorization, observe the operational main run and a real prospective newsroom incident. Preserve IDs and SHAs for diagnosis, independent red/green, GitHub review, merge, production health and lesson. A clean run establishes only a clean observation. |

P1: WES diagnostic separation is implemented. Full attempt -> hypothesis -> experiment
-> independently evaluated lesson routing and prospective paired WES economic cases
remain pending. Existing Daily bounded cohorts/manifests/rollback are preserved;
their current effectiveness has not been re-established by these engineering tests.

P2: deliberately NOT activated before empirical P0 foundations, as required by #1154.
LE-11 must receive only authenticated outcomes via a reviewed scoped adapter. Before
any method challenger, freeze baseline version, component/method, future incident cohort,
time window/denominators, diagnosis success, failure/recurrence rates and test-quality
measures; separate engineering from trading metrics. Unknowns stay unknown. Delegate
promotion/monitoring/rollback to existing owning authority; no self-modified PASS gate.
No improvement KPI, successful deployment or economic effect is claimed from commits.

## Advisory review
On main, dispatch Meta-RSI Validation with audit_base (full ancestor SHA).
After validation, the scoped diff (1–90000 bytes) goes to the governed Gemini
reviewer. Check the scope in scripts/brs_engineering_meta_audit.py before
sharing code. The seven-day artifact contains an untrusted opinion only.
A green job means report delivery, never approval. Empty input disables the call.
No queue, state, trading, promotion or release writes. Roll back by reverting this change.
