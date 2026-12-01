# Daily EURUSD: recursive improvement and trader reflection

Scope: `TR-03`, local learner `LE-08`, existing `LE-11` contracts. This extends
`daily_eurusd_production_policy.py`; it does not create another trading engine,
state writer, generic Evolution Controller adapter or execution authority.

## Operating mode

`AGGRESSIVE_BOUNDED` runs at every completed canonical Daily monitor cycle.
Actual closures, including realtime-watcher closures, enter persistent reflection
on the next full monitor. Every candidate entry consumes a time-causal memory
review. Each newly known outcome or changed candidate/gate/rollback produces a
hash-linked improvement iteration. An unchanged refresh creates no fictitious
learning event.

The loop is: actual entry and outcome -> observed failure context -> tentative
lesson -> bounded hypotheses -> parallel prospective tests -> exact winning
policy -> post-promotion monitoring -> rollback or next research generation.
Failed tests, protected-slice blockers and rollback IDs feed the next iteration.
The mechanism learns a bounded admission policy; it does not rewrite its own
source code or claim unrestricted model training.

## Persistent experience and pre-entry reflection

Memory is `recursive_improvement` inside the existing
`eurusd_production_policy_state.json`. The main Daily monitor remains its sole
writer. No new ledger or scheduled writer is introduced. The existing post-trade
audit and exit research keep their diagnostic ownership.

Each native EURUSD closed trade freezes its canonical trade hash, unchanged
entry-manifest hash, actual close, initial entry/risk, independently recomputed
net R, original evidence fingerprint, entry confidence/coverage and observed
context. Examples: narrow directional margin; low Belief confidence; re-entry
within one hour of a same-direction loss; unchanged original source evidence.
Unknown evidence is recorded as unknown. An outcome does not prove causation,
and a losing high-quality setup is not automatically called a bad decision.

Winning trades are retained in every relevant context. Research hypotheses
count both avoided losses and lost winners. A single example remains
`HYPOTHESIS_ONLY`; repeated association is still not promotion proof.
Historical trades may seed discovery only. Old runtime cohorts never become
current-code OOS evidence. Legacy trades without native entry manifests are
counted separately and never reconstructed.

Before entry, `execution_admission.agent_reflection` records similar known
actual trades, mean net R, recent loss IDs, relevant lessons, source-evidence
change and the memory iteration hash. The immutable admission manifest freezes
that review. It is explanatory memory; approved policy is the decision mechanism
that may abstain. Reflection alone cannot bypass a gate. The production writer consumes the exact prospectively approved criteria version; native source truth, EPE and position risk retain their authority.

## Parallel research with bounded production authority

Instead of waiting for sequential `3 -> 4 -> 5 -> 6` promotions, the factory
tests every stricter remaining minimum score distance from 50 in parallel.
A baseline of 3 can test 4, 5 and 6 on the same prospectively frozen opportunities.
A candidate can only increase the active floor, never exceed 6 or reduce it.
The approved parent remains available for governed rollback.

All votes and sample membership are frozen before future outcomes. Every target
floor has at most three attempts per exact runtime/evaluator cohort, shared
across parent-policy changes. Three target floors times three attempts bounds
the entire statistical family at nine. The existing family-wise confidence
adjustment, 30-day retry cooldown and sample requirements remain intact.

Each candidate needs the first 40 canonical actual admissions, purged by 27h,
minimum 15 independent days, positive multiplicity-adjusted day-block lower CI,
at least +0.05 stressed mean net R, temporal stability, protected slices and no
drawdown increase. Counterfactual, historical-discovery and partial-sample
results cannot authorize promotion.

When several independently passing candidates compete, select the highest lower
CI, then highest stressed mean improvement, then the least restrictive floor.
Each sibling keeps its own complete gate; only one exact evaluated hash is
materialized. A failed candidate is never promoted because discovery preferred
it. An unselected sibling is terminal with an explicit parent-replacement reason.
The validator independently replays selection and the governed version timeline.

Fixed 20-observation monitoring windows, actual/counterfactual separation,
automatic rollback, code-cohort parking/censoring and exit-only handling of
invalid governance remain in force. After rejection or rollback, later generations
can be created within the same attempt budget and cooldown; unsuccessful evidence
cannot be discarded to restart an easier test.

## Hard boundaries

The final direction remains Belief Core -> EpistemicState -> CF-07 -> native
LONG/SHORT/FLAT. Research cannot change direction, position size, SL/TP, execution
costs, other instruments or source facts. Post-loss correction, support, strength, new-evidence and waiting criteria are learnable starting parameters. The same local writer may tighten or loosen them only after the separate prospective re-entry component gate; see `DAILY_EURUSD_ADAPTIVE_REENTRY.md`. Calendar, same-thesis memory, technical safety, current
policy and verified EPE all remain mandatory.

The reflection implementation joins the runtime code hash and evaluator identity.
An upgrade parks incompatible research cohorts and uses the existing future-only
rollback rules. The optional memory field migrates additively on the next scheduled
monitor. Existing history, manifests and outcomes are unchanged. Once introduced,
memory records and recursive iterations are append-only; disappearance fails
closed for new admissions. Existing OPEN positions retain risk-exit handling.

## Validation and meaning of success

Deterministic tests cover actual R reconciliation, LONG/SHORT loss symmetry,
first-hour repetition, genuine original-source changes, unknown data, wins,
no future leakage, cohort isolation, memory integrity, recursive feedback,
parallel ex-ante votes, fixed-sample gating, selection, attempt budgets and
hard-gate precedence. A read-only CI rehearsal also reflects the repository's
actual canonical history and reports its findings without persisting trading
state. Code pushes and pull requests remain validation-only.

Passing CI verifies the mechanism and its boundaries. It does not establish
improved profitability. Production learning starts collecting new-code
prospective evidence after deployment; a genuinely passing promotion and its
subsequent monitored results are separate operational evidence.

## As-of four-family learning segregation (2026-11-11)

The local recursive reflection derives an explicit family from the frozen
original entry-time MTF strategy: UPTREND_LONG, DOWNTREND_SHORT, HORIZONTAL_RANGE,
and TRANSITION_ABSTAIN. Missing original regime evidence remains UNVERIFIED.
Per-family canonical actual R, errors and lessons are separate, additive,
source-trade-bound observations. Existing frozen reflection rows, policy cohorts,
manifests, winners, losers and rolling sample budgets are not rewritten.
Pre-entry reflection now compares only the same family when a verified family
is available. Prospective margin cases freeze the family as an additional
protected slice; no future-only outcome is reconstructed for a blocked transition.

TRANSITION_ABSTAIN intentionally has no actual trade P&L observations until a
separately frozen, verified nonexecuting prospective comparison is available.
The four-family statistics and hypotheses are DISCOVERY ONLY, not four
independently approved production policies. Family-specific promotion remains
unavailable without sufficiently powered, prospectively evaluated gates. The
existing global policy gate, Belief direction, calendar, H1, EPE and risk remain
authoritative.

## Both-sided Bollinger reversal review (2026-11-17)

For every native Daily cycle, `daily_eurusd_spot_v19.build_output()` evaluates both
LONG and SHORT technical H1 hypotheses from the same completed 30m source
candles, regardless of the directional Belief decision. The existing
`daily_eurusd_regime_policy.review_band_reversal()` then checks whether the
last **completed** D1 candle is extended at the relevant outer Bollinger band.
After a D1 downtrend near the lower band, it explicitly considers a **LONG
rebound hypothesis**; after an uptrend near the upper band, it considers SHORT.

`metadata.band_reversal_review` distinguishes D1 extension without an H1
reversal, exhaustion of the old H1 trend without a verified reversal, an
oppositely aligned H1 confirmation still requiring a **new authoritative
Belief decision**, and unavailable/unverifiable source evidence. All statuses
are diagnostic: `RESEARCH_ONLY`, no new direction/entry/execution/writeback,
no automatic promotion or fabricated historical fills. Last completed H1/D1
source timestamps must both be valid; both H1 sides must be available and
aligned to the same closed-H1 timestamp. This observation is a prospective
research input, **not** yet a validated counterfactual P&L or proof of edge.

The sole directional owner remains native Belief-first. To allow the native
engine itself to select an early contrarian LONG, technical reversal evidence
would need to be integrated through the upstream Evidence/Belief route and
independently validated; the research review must not silently override
Belief or existing calendar, H1/MTF, D1-touch, EPE and risk gates.

## Research interpretation: entry-factor effectiveness (2026-11-18)

TR-03 admission now freezes an interpretable candidate factor vector
(`execution_admission.entry_multifactor`) on prospective strong-H1
opportunities. Four distinct non-Bollinger groups represent native
Belief source quality, raw completed-H1 momentum, raw five-interval D1 closes with weekly SMA (not D1 Bollinger), and
prospective reward/risk. At least 3/4 must confirm when verified.
Bollinger entry location is a separate price-location safety factor,
not a vote that can compensate for missing independent evidence.
The initial thresholds are fixed, *not calibrated to profitability*.

The existing policy writer additionally maintains optional
`entry_factor_study` cases in its own state, sampling no more than
one native directional opportunity every three hours. Each case
freezes its factors, reference closed-M1 price, original decision ID
and exact runtime cohort **before** any forward label exists. A
verified completed M1 close at +3h measures only future directional
mid-price movement in pips; missing terminal prices are `DATA_GAP`,
not zeros or losses. These are neither executable broker fills nor
spread-adjusted paper P&L. They never receive execution or
automatic-promotion authority. The existing fixed-sample
production-margin counterfactual cases remain separate.

Observed factors are compared descriptively only after a floor of
40 prospective labelled signals, at least 15 different days and
10 observations on each side of each factor. This minimum is **not**
an OOS validation or statistical significance test; regime/confounder,
multiple-comparison, costs and execution bias remain. Actual net R
is independently sourced only from canonical manifest-bound closed
trades and reported separately. Until a separately predeclared,
cost-aware, independent prospective promotion gate passes,
`validated_best_factor` remains `null` and weights do not change.

Open positions, historical entry manifests, Belief direction,
EPE, calendar/re-entry safety, hard SL/TP, research/production
authority and NO RETROACTIVE remain unchanged.

### TR-03 — owner lesson 2026-12-01: trend pullback entry and MA30 risk reduction
Target at least one verified paper entry per active FX day, never force a direction or unsafe fill. Owner H1 observation (SHORT near upper band, subsequent decline across SMA30) is a hypothesis, not a recorded fill. Canonical 15:11 CET native SHORT 46.21, D1/W1 DOWN, NO_TRADE due to H1 middle whipsaw, MTF transition and D1 half-retracement. DAILY_TREND_PULLBACK_V1 requires qualified native direction, strong aligned D1 and aligned W1, current frozen H1 Bollinger 30/2.5 and six contiguous completed M1 with opposite outer-band rejection (20% width reach, 25% entry zone, >=0.5 pip turn). Removes only named timing vetoes, retaining calendar, flip, post-loss, governed margin, multifactor and EPE. EPE requires <=2.5 pip cross-feed gap, fill in zone within 3 pips of proof, proof <=3 minutes before fill. DAILY_MA30_INTRAHOUR_CROSS_V1 closes a single leg on two consecutive completed post-entry M1 closes crossing frozen SMA30 adversely, at fresh mark, without waiting for H1 close; a wick or starting on the adverse side is not a crossing. Existing hourly-open exit, hard SL/TP, deadlines and macro stay. Two-leg partial reduction needs separately governed quantity-aware ledger migration. Existing RSI factor study freezes prospective pullback observations; canonical manifests and reflection label actual closes, no automatic promotion or fabricated trade P/L. Daily participation counter uses actual open/history only. Daily EURUSD exclusively.

Audit follow-up: 10:11–11:32 CET native FLAT, 11:46 and 12:16 native LONG despite D1/W1 DOWN. RSI separately freezes prospective higher-timeframe vs native direction comparisons, including explicitly research-only FLAT hypotheses outside native factor statistics. No CF-07/Belief mutation; new directional authority needs a separate evidence/promotion path. Pullback requires fresh D1/W1. Early exit recovers a verified cross within ten complete minutes through a contiguous path at the current mark, even after recross. A new pullback position is not closed solely for starting in the adverse half at the next H1 open unless a verified post-entry favorable-side observation exists; SL/TP and deadline still govern.

Secondary participation setup: when the best outer-band price was missed, a fresh return through MA30 in native/D1/W1 trend direction can qualify only with a verified pullback in the last three completed H1s against each hour's prior-known band. Completed M1 cross in trend direction, fresh mark between 0.5 pip and 15% band width on the favorable side, >=0.5 pip directional turn; EPE rechecks the current zone. Missing excursion, chasing or direction conflict cannot authorize this setup.
