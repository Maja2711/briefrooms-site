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
Budgets freeze at first reservation (default six attempts, one hour). A failed method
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

At inspection, main branch metadata reports protected=false; the protection endpoint
returns HTTP 403 to this integration. #1132 has no submitted reviews and is conflicted.
These observations do not prove the absence of every ruleset; live applicable rules
and an authorized non-bypass release route must be independently verified.
No runner, secret availability, Codex/Gemini live authentication, human approval or
prospective production incident is asserted verified.

P0-A: bounded persistent attempt mechanism and runtime consumer implemented; independent
review, Linux CI, trusted persistent deployment and real prospective evidence required.
P0-B: source reconciliation and verifier integration prepared. Bootstrap activation
remains BLOCKED. The coordinator still recognizes #1132 as bootstrap: switching lineage
to an approved successor requires an independently reviewed release-policy update.
Independent verifier artifact consumption as a mandatory release gate is not claimed
complete. Do not enable BR_RELEASE_ENABLED or solo-ai-v1 on this candidate.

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
