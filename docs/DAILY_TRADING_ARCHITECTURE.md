# BriefRooms Daily Trading architecture — legacy compatibility record

## Status

**SUPERSEDED FOR STOCKS.**

The former user-facing stock architecture:

```text
Daily GPW
Daily US Stocks
```

has been replaced by the unified **Stock Trading v2** product for GPW and US.

The stable historical module IDs remain for traceability:

- `TR-01` — legacy GPW Daily pipeline;
- `TR-02` — legacy US Daily pipeline;
- both are `REPLACED_BY TR-04`.

They are not separate active stock-trading products and do not own production stock admission.

## Current investment boundary

```text
INWESTYCJE
├── STOCK TRADING
│   ├── GPW  -> Stock Trading v2
│   └── US   -> Stock Trading v2
│
├── DAILY EUR/USD SPOT
│   └── separate FX engine / compatibility path
│
├── WEEKLY POSITIONS
│   ├── EUR/USD
│   ├── S&P 500 Futures
│   └── BTC/USD
│
├── PORTFEL 10K
│   └── BRACE / portfolio
│
└── LONG VIEW
    └── SPX and other long-view research
```

## What remains from the former Daily Stock architecture

Legacy GPW/US code, workflows and data may remain while they still serve one of these purposes:

- historical settlement,
- rejected-candidate / MISS research,
- lineage and audit,
- compatibility migration,
- v1 Challenger comparison.

Their existence in the repository does **not** mean that Daily GPW or Daily US are active products.

The production source of truth is `data/investments/stock_trading_policy.json`, which currently sets v2 as Champion and disables legacy candidate admission.

## Daily Engine Contract

`scripts/daily_engine_contract.py` and `scripts/daily_engine_adapters.py` remain compatibility contracts. For stocks they no longer define the active product boundary.

Daily EUR/USD may continue to use the Daily-family contract independently; its lifecycle and promotion status must be evaluated separately from Stock Trading v2.

## Governance invariants

1. Do not reintroduce Daily GPW/US as production stock authorities without an explicit architecture change.
2. Legacy candidate output cannot bypass Stock Trading v2 production admission.
3. Do not rewrite historical Daily GPW/US ledgers during migration.
4. Preserve point-in-time lineage and NO RETROACTIVE execution semantics.
5. Keep GPW and US market-specific data/risk handling inside Stock Trading v2 where market behavior differs.


## Daily EUR/USD v1.9 — Belief-first final decision

Runtime v1.9.1 adds immutable decision/admission records and a bounded, future-only production admission-policy loop. Direction still belongs exclusively to Belief-first. The main monitor owns evaluation, exact-policy promotion, monitoring and rollback; the realtime writer remains exit-only. See [DAILY_EURUSD_PRODUCTION_LOOP.md](DAILY_EURUSD_PRODUCTION_LOOP.md) for state ownership, fixed evidence gates, cost accounting, migration and measurement limitations. Legacy contextual and A/B/C/X learners remain outside production authority.

Daily EUR/USD now follows the same epistemic ordering as the canonical BriefRooms architecture.

```text
RAW / PRIMARY / MARKET SOURCES
        |
        v
SPECIALIZED ADAPTERS
        |
        v
OBSERVATIONS
        |
        v
EVIDENCE ASSESSMENT
        |
        v
BELIEF CORE
        |
        v
EPISTEMIC STATE
        |
        v
CF-07 EPISTEMIC CONSUMER INTERFACE
profile: DAILY_EURUSD
        |
        v
NATIVE DAILY EURUSD BELIEF-FIRST DECISION ENGINE
        |
        v
FINAL LONG / SHORT / FLAT
        |
        +---- FLAT ----------------------> END
        |
        v
EXECUTION ADMISSION / SAFETY
        |
        v
EPE VERIFIED FILL
        |
        v
CANONICAL POSITION LIFECYCLE
```

### Direction authority

There is one final production direction owner:

`NATIVE_DAILY_EURUSD_BELIEF_FIRST_DECISION_ENGINE`.

It does not create a preliminary EUR/USD direction before Belief. Belief Core is projected into the authoritative read-only EpistemicState, and the existing CF-07 Epistemic Consumer Interface exposes only the five governed EUR/USD states through profile `DAILY_EURUSD`. The decision engine cannot override or write back probabilities/confidence; it synthesizes the final `LONG / SHORT / FLAT` only from that bounded projection. Production requires this interface and fails closed to FLAT when the projection is missing, invalid, future-dated or stale.

The former direct path:

`EURUSD trend + UUP + TLT -> score -> LONG/SHORT/FLAT`

is legacy implementation lineage only. It has no v1.9 production direction authority.

UUP and TLT remain useful upstream cross-asset Evidence. They are produced by `belief_wes_assets_adapter.py`, enter Belief Core, preserve their own market timestamps, decay according to freshness, and are never re-stamped with a fresher EUR/USD timestamp.

EUR/USD market Evidence is refreshed across the tradable FX week (approximately Sunday 17:00 New York through Friday 17:00 New York). Closed US-market UUP/TLT observations are allowed to age naturally instead of being treated as current.

### Belief coverage and missing data

v1.9 uses the existing governed EUR/USD Belief family:

- `eurusd.trend.bullish`;
- `eurusd.usd_environment.supportive`;
- `eurusd.us_rates_pressure.supportive`;
- `eurusd.macro_surprise.supportive`;
- `eurusd.policy_differential.supportive`.

The migration intentionally preserves the existing bridge weights as an initial production prior. It does **not** claim those weights are statistically optimal. Tuning remains a future-only calibration/promotion task.

Missing or stale Evidence is not converted into a neutral vote. It reduces coverage. If the required EUR/USD trend anchor is unavailable or total qualified coverage is below the minimum contract, the final decision fails closed to `FLAT`.

Official ECB releases are now collected into the primary-source News/Event intake, so they can become Evidence for the EUR/USD policy-differential belief before the final decision. Fed, macro-release, expectations and broader event inputs follow the same Observation -> Evidence -> Belief path. An LLM interpreter may structure already-observed sourced material but may not invent consensus, release values or forecasts.

### Shadow isolation

The following remain research/shadow and have zero v1.9 production direction **and timing** authority:

- A/B/C;
- FSE;
- EURUSD X;
- legacy `A_TECHNICAL_FALLBACK`;
- legacy `LOW_EDGE_LEARNING_EXPLORATION`.

The v1.8 Contextual Entry Policy is reset to `SHADOW_AFTER_BELIEF_FIRST_MIGRATION`. Its historical/counterfactual state is retained for audit, but it cannot choose NOW/PULLBACK/FLAT in v1.9 production until a future prospective promotion explicitly proves value under the new Belief-first semantics. This also removes the previous indirect FSE influence on production entry timing.

### What remains after the final decision

After `FINAL LONG / SHORT / FLAT`, later layers may not manufacture or reverse market direction.

For a directional final decision, execution admission may block the trade for operational/risk reasons, including:

- missing/stale/failed required macro-calendar source coverage;
- high-impact scheduled event proximity or post-release Evidence still pending;
- re-entry / same-thesis safety;
- invalid or unavailable execution geometry;
- EPE quote-consensus failure.

A blocked execution does not rewrite the epistemic decision. Runtime metadata preserves the final decision separately from the executable candidate.

EPE remains the only new-entry fill authority and requires at least two distinct fresh agreeing EUR/USD quote providers.

Open-position risk remains separate from new-entry direction. SL/TP, dynamic risk, macro-event risk and governed Event Intelligence may close an already-open position when new information invalidates its risk economics. They cannot originate the next LONG/SHORT.

### Migration / history

v1.9 is prospective only.

- Existing v1-v1.8 trades remain immutable historical records.
- No historical trade is re-labelled or recomputed.
- Legacy adaptive Daily component weights are retained for audit but are not applied to the v1.9 direction decision.
- Legacy pending contextual entries are cancelled prospectively on v1.9 activation rather than reinterpreted under new semantics.
- Code pushes remain validation-only; scheduled/manual runtime owns trading-state mutation.

Runtime implementation:

- `scripts/daily_eurusd_belief_decision.py`;
- `scripts/daily_eurusd_spot_v19.py`;
- `scripts/belief_epistemic_state.py`;
- `scripts/epistemic_consumer_interface.py` (`DAILY_EURUSD`);
- upstream Belief adapters / `belief_core_live.py`;
- `scripts/execution_price_engine.py`;
- canonical Daily lifecycle.

## Daily EUR/USD pipeline liveness and staged recovery

TR-03 must remain operationally independent from the Weekly/WES trading engine family. WES workflow cadence is not a liveness prerequisite for Daily EUR/USD.

The production refresh chain is:

```text
independent Cloudflare heartbeat (5m)
        |
        v
Daily EURUSD Cycle Watchdog
        |
        +-- BELIEF stale ------> Belief Core recovery
        |                           |
        |                           v
        |                      Epistemic explicit workflow_dispatch after Belief SUCCESS
        |                           |
        |                           v
        |                      Daily EURUSD when READY
        |
        +-- Epistemic stale --> Epistemic recovery
        |                           |
        |                           v
        |                      Daily EURUSD when READY
        |
        +-- Daily stale ------> Daily recovery
```

GitHub cron remains a fallback scheduler. The independent Cloudflare Worker only dispatches the watchdog and has no direction, position, risk, or execution authority.

The watchdog evaluates pipeline liveness in dependency order and selects exactly one recovery stage:

- Belief runtime target age: 30 minutes;
- Epistemic projection target age: 20 minutes;
- canonical Daily EUR/USD state target age: 15 minutes while the FX market is active.

These are pipeline-liveness thresholds, not Evidence freshness limits. Individual Belief/Evidence TTLs remain governed by their own contracts.

Epistemic projection persists `daily_eurusd_readiness.json`. A fresh projection with `ready=false` is treated as a legitimate epistemic no-trade/unqualified state, not as an infrastructure failure, so the watchdog does not create an infinite recovery loop.

Recovery is sequential, never parallel. The watchdog must not dispatch Belief Core and Daily at the same time. Downstream work is allowed only after the upstream stage succeeds. Belief Core explicitly dispatches the Epistemic projection after a successful refresh, and Epistemic explicitly dispatches Daily EUR/USD only when the `DAILY_EURUSD` envelope is ready. The Daily recovery path therefore does not depend on GitHub `workflow_run` delivery from Belief Core. Before dispatching a recovery workflow, the watchdog checks whether the same workflow is already queued or in progress.

Runtime implementation:

- `scripts/daily_eurusd_cycle_watchdog.py`;
- `.github/workflows/daily-eurusd-cycle-watchdog.yml`;
- `.github/workflows/belief-epistemic-state.yml`;
- `workers/daily-eurusd-heartbeat/`;
- `.github/workflows/deploy-daily-eurusd-heartbeat.yml`.

The Cloudflare heartbeat requires a repository-scoped GitHub credential stored as the deployment secret `DAILY_EURUSD_GITHUB_TOKEN`; the Worker receives it only as `GITHUB_DISPATCH_TOKEN`. The token is used solely to dispatch the watchdog workflow.

## Daily EUR/USD high-impact macro risk

Daily EUR/USD v1.9 makes the new-entry direction only through the Belief-first path above, while open-position risk remains independently event-aware.

For high-impact releases such as Employment Situation/NFP, CPI/PCE, FOMC and ECB events:

- dynamic risk exits have no minimum position-age gate;
- a profitable position with little remaining reward relative to downside can be closed before the release by the macro-event asymmetry overlay;
- sourced institutional expectations can be converted into an auditable distribution and probability proxy before the release;
- the governed EURUSD-only LLM interprets that sourced package but is not allowed to invent consensus or bank forecasts;
- after the release, official BLS/BEA/Eurostat data are re-read and a fresh interpretation is required before the post-release context is marked ready;
- the BLS monthly period contract is `YYYY-MMM`, and NFP comparison uses the monthly payroll change carried in the primary payroll observation metadata;
- missing expectations fail closed and do not create directional LLM influence.

The low-latency runtime is `scripts/daily_eurusd_macro_fast.py`; open-position event-risk authority is `scripts/daily_eurusd_macro_event_risk.py`. Neither component may create a new direction or reverse an existing position.

### Re-entry and weekly-close governance

The active production post-loss safety contract is [DAILY_EURUSD_POST_LOSS_REENTRY.md](DAILY_EURUSD_POST_LOSS_REENTRY.md). Under the initial criteria, each negative same-direction outcome in the active D1 candle requires a 30% daily correction, held technical support/resistance and a strong native signal. The local adaptive re-entry component can tighten or loosen these criteria only through prospective promotion; the active version/hash is frozen with admission. The first hour remains protected across a D1 rollover. This safety gate does not originate direction or affect existing-position exits.

Risk exit and new-entry authority are deliberately separated.

- An open EUR/USD position may still be closed immediately by SL/TP, Dynamic Risk or macro-event risk; there is no minimum position age.
- A new opposite-direction entry within 60 minutes of a recent opposite STOP_LOSS, DYNAMIC_RISK_EXIT or MACRO_EVENT_THESIS_INVALIDATION cannot be created by a secondary fallback alone. It requires either the primary NATIVE direction engine or fresh source-backed macro/event evidence.
- A recent meaningful loss in the same direction cannot be bypassed merely by switching source family from NATIVE_COMPONENTS to A_TECHNICAL_FALLBACK (or vice versa). Cross-family re-entry must show material score/confidence/state change or fresh source-backed external evidence.
- On Friday from 12:00 New York time onward, secondary entry sources A_TECHNICAL_FALLBACK and LOW_EDGE_LEARNING_EXPLORATION are blocked from opening new positions. This does not automatically block a primary NATIVE signal.
- These guards affect only future admission. They never retroactively close, rewrite or reverse an already-open position.

### Realtime open-position lifecycle

Daily EUR/USD keeps the full Belief-first reconciliation cycle on the normal production monitor, but an already persisted OPEN position has a separate low-latency **exit-only** runtime:

```text
persisted OPEN position on main
        |
        v
Daily EURUSD Realtime Lifecycle
5-second probe of 1m EUR/USD observations
        |
        v
same SL/TP + R_PACE + soft-24h/hard-27h exit family
        |
        +---- no exit --------------------> keep watching
        |
        v
refresh current main + re-evaluate trigger
        |
        v
NO RETROACTIVE airlock
        |
        v
persist CLOSED state + history + notification transition
        |
        v
commit-bound /sync-daily by exact main SHA
        |
        v
Web Push
```

Implementation:

- `scripts/daily_eurusd_fast_lifecycle.py`;
- `scripts/daily_eurusd_realtime_watch.sh`;
- `.github/workflows/daily-eurusd-realtime-lifecycle.yml`;
- commit-bound notification handoff in `.github/workflows/daily-eurusd-monitor.yml` and `workers/trading-push/src/index.js`.

The realtime lifecycle has **no direction authority and no entry/fill authority**. It can only close the currently persisted OPEN position under the existing lifecycle rule family. Before every write it fetches the latest `main`, re-evaluates the exit against that fresh state, and abandons the write if another canonical path has already closed the position. The regular Daily monitor remains the full Belief/macro/event reconciliation path and also ensures that a realtime watcher exists whenever Daily EUR/USD is OPEN.

The target observation cadence while a position is OPEN is five seconds. This removes GitHub scheduled-cron latency from ordinary SL/TP/dynamic/time exits. End-to-end Web Push latency is still subject to market-feed freshness, GitHub/network latency, the browser push service and the device OS, so this is a low-latency target rather than a hard external SLA.

### Data and execution admission integrity

A NATIVE LONG/SHORT signal is necessary but not sufficient for a new fill.

- EUR/USD, UUP and TLT model inputs must be timestamp-aligned within 90 minutes. Misaligned cross-asset proxies block new admission rather than being treated as neutral.
- EPE requires at least two independent fresh EUR/USD quotes for a new paper fill.
- With two fresh quotes, cross-feed disagreement above the configured tolerance blocks the fill.
- With three or more feeds, at least two must form an inlier consensus cluster.
- Single-source and degraded-divergence fills are not considered verified.
- Code pushes to `main` are validation-only for Daily EUR/USD. Production state reconciliation runs only from the scheduled market cycle or explicit manual dispatch.


## TR-03 recursive improvement

The local `LE-08` production admission component now owns evidence-backed reflection inside its existing policy state, pre-entry memory review and up to three parallel stricter challengers. `LE-11` contracts, fixed prospective gates, family-wide attempt bounds and monitoring/rollback remain authoritative. No generic controller or shadow learner receives trading authority. Details: `DAILY_EURUSD_RECURSIVE_IMPROVEMENT.md`.

## TR-03 adaptive post-loss criteria

The initial 30% correction, support/MA and strong-signal thresholds are starting parameters. The local `LE-08` re-entry component may tighten or loosen them after prospective paired-admission tests, using the same policy state and canonical writer. Rejected opportunities can obtain verified paper reference geometry and explicitly labelled future counterfactual outcomes, while canonical output remains FLAT. Source truth, native direction, EPE and SL/TP risk retain their authority. See `DAILY_EURUSD_ADAPTIVE_REENTRY.md` for selection, monitoring, rollback and the single-opportunity measurement limit.

## EUR/USD H1 Bollinger 30/2.5 — strong breach + confirmed fast reentry (2026-11-23)

Daily v1.9 already evaluates Bollinger (30 periods, 2.5 standard deviations) on completed H1 candles reconstructed from independently completed Saxo 30m pairs. The new pure `eurusd_h1_bollinger_snapback.py` observes a material wick outside the previous as-of band and a subsequent completed-hour close back inside. It may veto the opposing **new** Daily entry but has no Native Belief direction, EPE, promotion, SL/TP or retroactive fill authority.

For an open Daily EUR/USD position, the existing `daily_eurusd_range_exit.py` reconstructs this same signal from **canonical 1m** candles for the normal monitor and five-second exit-only watcher. Following the established hard SL/TP and hard-time priority, a verified fresh post-signal 1m bar and 15-minute countertrend price action can protect a winning position with executable-side profit >=6 pips and >=0.20R. Data gaps/staleness do not create an exit. This is paper-only experimental risk management; a single chart is insufficient to prove profitability.



## TR-03 / TR-05 — Bollinger extreme favorable excursion profit realization (2026-11-25)

**REDUCE_EXPOSURE ≠ REVERSE_TREND.** The pure `assess_profit_extension` in `scripts/eurusd_h1_bollinger_snapback.py` evaluates a current completed mark against previously known Bollinger 30/2.5. SHORT below lower and LONG above upper: depth must reach max(5 pips, 10% band width = 0.5 sigma, and for H1 0.5 ATR14). H1 uses complete prior hours, D1 prior completed days, never a forming reference candle or historical wick fill. No rebound, countertrend momentum, MFE giveback or reversal thesis is required; the signal has no direction/entry authority.

**Daily:** `daily_eurusd_range_exit.assess_extreme_profit` in canonical v14 evaluator after hard SL/TP/time and before snapback/R_PACE. H1 from own completed 1m data; latest completed minute ≤120 seconds; exit-side profit ≥max(10 pips, 0.50R). **Weekly:** common 5m risk watch `wes_eurusd_profit_protection.assess` (V2) before existing D1-touch and MFE-giveback, H1 or D1, fresh completed 5m mark ≤6 minutes, net profit ≥max(20 pips, 0.50R). Earlier observations, including pre-entry, may supply the H1 reference only, never a historical fill. Existing hard-risk priority and frozen SL/TP, BTC, SPX, direction unchanged. Initial thresholds are experimental and require prospective evaluation.

The recommendation contract `exposure_reduction` explicitly records `requested_reduction_fraction=1.0`, `partial_execution_supported=false`. The current ledger only supports full CLOSE; a fractional request cannot silently close the whole position. Future scale-outs require a separately governed quantity-aware migration (remaining quantity, partial fills, realized/unrealized P/L, costs, idempotency, notifications). Never opens an opposite position.


### TR-03 / TR-05 — Bollinger Dynamics Engine H1 V1 (2026-11-25)
The existing pure `scripts/eurusd_h1_bollinger_snapback.py::assess_dynamics` evaluates completed H1 SMA30 ±2.5σ: 3-hour slopes of both bands, MA30 and bandwidth (pips/hour), acceleration versus the previous 3 hours, percentage bandwidth change and %B. Regimes: EXPANSION, COMPRESSION, EXHAUSTION, TREND_UP/DOWN, CONSOLIDATION, TRANSITION. EXHAUSTION requires opposing contraction following expansion in a contiguous up-to-48h window, a linked outer-edge excursion and >=4 pip completed-hour recovery. Missing/stale/future observations or recent 6h gaps produce no extra action; no gap interpolation. Earlier market sessions may contribute to the rolling 30 observations.

**Consumers:** Daily H1 admission and WES runner/v5 add an exhaustion no-chase veto only near the original favorable outer edge (short %B<=0.35, long %B>=0.65). A correction toward MA30 is not vetoed by this new rule; all other gates remain. WES never applies this veto to a touch preceding the signal. The existing SL/TP-first Daily/Weekly profit evaluators may reduce existing exposure after a post-entry expansion excursion and verified compression/recovery still present at the current fresh completed 1m/5m mark, with >=0.35R and >=10 pips Daily exit-side profit / >=20 pips Weekly net. Extreme extension can still take profit without a rebound. Expansion and other regimes are context, not authority to suppress existing exits. Evidence is included in existing H1 and risk-audit records, Daily runtime fingerprint includes the shared calculator. No new source, direction, independent confirmation, risk mutation, partial fill or other instrument change. Thresholds are starting hypotheses for prospective cost-adjusted validation.


### TR-03 — 2026-11-30 lesson: H1 MA30 Structural Hold
The settled SHORT `eurusd:20261130T101131Z:SHORT` (1.09003 → 1.09114; 11:11:31–11:57:02 CET; -11.1 pips; `DYNAMIC_RISK_EXIT`, -0.6768R) illustrates premature R_PACE exit risk. Owner lesson: a pullback within the favorable half of the H1 Bollinger 30/2.5 does not invalidate exposure. `H1_MA30_STRUCTURAL_HOLD_V1` replaces generic early R_PACE risk/profit/edge-giveback exits in the canonical v14 evaluator. SHORT signals EXIT at the first verified post-entry H1 open above SMA30; LONG mirrors below. SMA30 is frozen at the new hour boundary from 30 complete H1 observations. No additional prior close, outer-band touch, adverse current mark or further H1 close is required. A genuine first M1 open confirms the signal even while forming; a later recross does not veto it in that H1. Execution uses the first available fresh completed post-signal M1 (max 120s lag), not a retrospectively assigned H1 open. Missing open/reference, wicks and intrahour crossing alone do not confirm. `DYNAMIC_H1_MA30_STRUCTURE_EXIT` uses that current completed M1 and existing execution-side cost model. Hard SL/TP, soft-24h/hard-27h, independent macro/event exits and dedicated existing outer-band profit realization (range, snapback, extreme, compression) remain active. R_PACE remains diagnostic and soft-horizon logic, not standalone premature exit authority. Daily EUR/USD only (normal monitor and exit-only watcher), no historical rewriting or Weekly/BTC/SPX changes. Owner lesson is a hypothesis, not proof of optimality; prospective net results and drawdown should be evaluated by existing RSI, without automatic parameter mutation or invented historical P/L.

A material loss from DYNAMIC_H1_MA30_STRUCTURE_EXIT is included in the existing same-thesis reentry guard alongside historical DYNAMIC_RISK_EXIT; the thresholds and post-loss technical protection remain unchanged.

### TR-03 — owner lesson 2026-12-01: trend pullback entry and MA30 risk reduction
Target at least one verified paper entry per active FX day, never force a direction or unsafe fill. Owner H1 observation (SHORT near upper band, subsequent decline across SMA30) is a hypothesis, not a recorded fill. Canonical 15:11 CET native SHORT 46.21, D1/W1 DOWN, NO_TRADE due to H1 middle whipsaw, MTF transition and D1 half-retracement. DAILY_TREND_PULLBACK_V1 requires qualified native direction, strong aligned D1 and aligned W1, current frozen H1 Bollinger 30/2.5 and six contiguous completed M1 with opposite outer-band rejection (20% width reach, 25% entry zone, >=0.5 pip turn). Removes only named timing vetoes, retaining calendar, flip, post-loss, governed margin, multifactor and EPE. EPE requires <=2.5 pip cross-feed gap, fill in zone within 3 pips of proof, proof <=3 minutes before fill. DAILY_MA30_INTRAHOUR_CROSS_V1 closes a single leg on two consecutive completed post-entry M1 closes crossing frozen SMA30 adversely, at fresh mark, without waiting for H1 close; a wick or starting on the adverse side is not a crossing. Existing hourly-open exit, hard SL/TP, deadlines and macro stay. Two-leg partial reduction needs separately governed quantity-aware ledger migration. Existing RSI factor study freezes prospective pullback observations; canonical manifests and reflection label actual closes, no automatic promotion or fabricated trade P/L. Daily participation counter uses actual open/history only. Daily EURUSD exclusively.

Audit follow-up: 10:11–11:32 CET native FLAT, 11:46 and 12:16 native LONG despite D1/W1 DOWN. RSI separately freezes prospective higher-timeframe vs native direction comparisons, including explicitly research-only FLAT hypotheses outside native factor statistics. No CF-07/Belief mutation; new directional authority needs a separate evidence/promotion path. Pullback requires fresh D1/W1. Early exit recovers a verified cross within ten complete minutes through a contiguous path at the current mark, even after recross. A new pullback position is not closed solely for starting in the adverse half at the next H1 open unless a verified post-entry favorable-side observation exists; SL/TP and deadline still govern.

Secondary participation setup: when the best outer-band price was missed, a fresh return through MA30 in native/D1/W1 trend direction can qualify only with a verified pullback in the last three completed H1s against each hour's prior-known band. Completed M1 cross in trend direction, fresh mark between 0.5 pip and 15% band width on the favorable side, >=0.5 pip directional turn; EPE rechecks the current zone. Missing excursion, chasing or direction conflict cannot authorize this setup.
