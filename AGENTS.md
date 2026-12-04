# BriefRooms AI / Agent Bootstrap

This file is the mandatory entry point for any AI or coding agent working in this repository.

## Canonical navigation authority

Before proposing, designing, or implementing any change that touches architecture, trading, learning, Belief/Epistemic, decision logic, risk, workflows, persistence, promotion/rollback, or execution:

1. Read `docs/ARCHITECTURE_MAP_PL.md` first.
2. Use `docs/ARCHITECTURE_MAP_EN.md` as the synchronized English counterpart.
3. Identify the affected stable `module_id` or `module_id` set.
4. Read the detailed module documentation referenced by the map.
5. Inspect the actual runtime implementation, including relevant readers, writers, workflows, state files, and tests.
6. Search for existing or overlapping capability before creating a new subsystem, engine, bridge, ledger, learning loop, or authority path.
7. Establish the change-impact surface before editing code: contracts, authority, state ownership, upstream/downstream consumers, migration, rollback, and required tests.
8. Preserve all authority and safety invariants from the canonical Architecture Map.
9. If architecture changes, update BOTH `docs/ARCHITECTURE_MAP_PL.md` and `docs/ARCHITECTURE_MAP_EN.md` in the same change.

## Non-negotiable working rule

Do not reconstruct BriefRooms architecture from conversational memory.

The Architecture Map is the canonical navigation source. Runtime code remains the implementation source of truth. Detailed module documents define local design contracts. Tests and CI verify that the resulting implementation still satisfies those contracts.

Before creating a new subsystem, first demonstrate that equivalent or overlapping capability does not already exist in the mapped architecture.

If the Architecture Map cannot be read, do not make an architecture-affecting change until it is available.

## Instrument-scoped change isolation

When a task is explicitly scoped to one instrument or to presentation/quote freshness for one instrument, do not mutate decision state, pending entries, risk plans, results, or lifecycle state for any other instrument.

Repository pushes are validation events only for Weekly/WES/Risk execution workflows. Position mutation is allowed only from scheduled runtime, explicit manual execution, or an explicitly governed workflow-to-workflow execution path. UI, renderer, test, documentation, and live-quote changes must never obtain trade-state write authority as a side effect.

## Branch authority

For Stock Trading v2, branch authority is explicit:

- `main` is the sole production/governance authority. It owns canonical production state, production policy, Champion manifests, production promotion, execution/paper-control paths and architecture documentation.
- `stock-trading-v2` is a research/evidence runtime branch. It may own discovery state, Trigger/Relationship research, targeted Deep BELIEF proxy research, prospective outcomes, regret, Challenger generation and holdout evaluation.
- A workflow running research code may read frozen production snapshots from `main`, but it must not directly push a production mutation to `main`.
- Production promotion of Stock Trading components is owned by the main-branch `Stock Trading Component Promotion` workflow.
- Before changing `stock-trading-v2`, read that branch's `AGENTS.md` and the canonical map on `main`.

## Bootstrap integrity

`scripts/validate_architecture_bootstrap.py` and the `Architecture Bootstrap Guard` workflow protect this bootstrap from silent removal or PL/EN map-version drift. They do not replace architectural review.

## Release Coordinator (bounded release authority)

For the CT-01 / IN-01 newsroom pilot, follow `docs/BRs_RELEASE_COORDINATOR.md`. Builder and Self-Healing never merge or deploy under engineering authority. A separate main-owned Release Coordinator may perform a normal GitHub PR merge only for allowlisted newsroom repair PRs, after authenticated independent exact-SHA review, current required CI and native branch protection. Never bypass gates, directly update main, force push, change trading/policy/state or approve your own work. Bootstrap and changes to the coordinator itself require ordinary independent review.

## BAES integration

The original integrated bootstrap is PR #1132 (includes #1128, #1129, #1133 and #1137). An authorized operator can select the reconciled successor #1155 and pin its independently approved head. Both bootstrap PRs require an external reviewed merge. See `docs/BRs_BAES_INTEGRATION.md`. The coordinator must not authorize or merge its own bootstrap. Explicit solo-ai-v1 policy may consume separate authenticated main-owned automated review evidence only for bounded newsroom repair PRs after the bootstrap, without bypassing native checks or any required human approval. The dispatcher profile-repair pilot is not a production release verifier. Do not confuse advisory Codex reports with authenticated approval. One release lane; do not independently merge the dependency branches. Existing production publishers and trading authorities remain unchanged.

## Frontend design: Taste Skill (advisory only)

For tasks that explicitly design, audit, or revise the BriefRooms public UI or dashboards, read `docs/TASTE_SKILL_BRIEFROOMS.md` and then `.agents/skills/design-taste-frontend/SKILL.md` before proposing frontend changes.

The third-party design skill is a **design aid, not an authority source**. It cannot override this file, the canonical Architecture Map, runtime contracts, factual/provenance rules, accessibility, PL/EN parity, or production safety boundaries. Do not execute vendor scripts automatically on checkout, push, publication, or trading paths. Frontend proposals must be reviewed in preview and opened through PR; no production or execution-state mutation.

## Engineering Harness (Codex)

For substantial tasks, the root coordinator delegates independent discovery to
search and grep in parallel, waits for evidence, then assigns disjoint file
ownership to builders. Use separate worktrees for concurrent writers and tests;
verify isolation before starting. If isolation or agents are unavailable, use
a sequential fallback and disclose it. Never claim delegation that did not occur.
Architect reviews high-risk plans, repeated failures and final release.
Audit reviews the exact final diff independently; tester records exact commands,
exit codes and candidate SHA. Any subsequent code change invalidates the review.
Use deterministic tools for search, routing and test execution where possible.
Stop after two identical failures and escalate to architect; do not retry blindly.
Keep a task checkpoint with scope, base SHA, assigned files, evidence, blockers
and next actions. Do not put credentials or private runtime data in the repo.
Completion requires scoped changes, tests, independent review and a PR;
report unfinished gates honestly. Never auto-merge, deploy or mutate trading
state under engineering authority. Existing canonical rules above take priority.

A legitimate runtime fallback is not permission to force a controller state change merely to pass CI. Diagnose the source and validate against the current base.
