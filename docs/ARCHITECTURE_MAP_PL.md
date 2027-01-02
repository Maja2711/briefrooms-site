# Kanoniczna mapa architektury BriefRooms — PL

**Wersja mapy:** 1.56

**Stan na:** 2026-11-11

**Bazowy commit `main`:** `7dff7b1d71b333f9029c661b251b01243a189897`

**Repozytorium:** `Maja2711/briefrooms-site`

## 0. Rola tego dokumentu

Ten dokument jest **kanoniczną mapą nawigacyjną architektury BriefRooms**. Ma odpowiadać na pytania: jakie moduły istnieją, kto ma authority (władzę decyzyjną), jaki jest przepływ danych, gdzie znajduje się kod i dokumentacja oraz które granice bezpieczeństwa są nienaruszalne.

Kod runtime pozostaje źródłem prawdy implementacyjnej. Jeżeli mapa i kod się rozchodzą, jest to **architecture drift** i wymaga poprawy mapy albo implementacji. Mapa nie zastępuje szczegółowych dokumentów modułów; wskazuje ich miejsce w całym systemie.

### Obowiązkowa zasada utrzymania

Każdy PR zmieniający architekturę BriefRooms MUSI w tym samym PR zaktualizować:

- `docs/ARCHITECTURE_MAP_PL.md`,
- `docs/ARCHITECTURE_MAP_EN.md`.

Za zmianę architektury uważa się w szczególności: zmianę kontraktu, authority, przepływu danych, adaptera, silnika, pętli learning/verification, semantyki persystencji, granicy production/shadow, reguł promocji/rollbacku albo invariantów bezpieczeństwa.

### Obowiązkowy bootstrap AI / agentów

Każdy AI/agent pracujący nad zmianą architektury lub logiki inwestycyjnej musi zacząć od repozytoryjnego `AGENTS.md`, a następnie otworzyć tę mapę, wskazać dotknięte `module_id`, przeczytać dokumentację szczegółową i dopiero potem wejść w kod. Nie wolno rekonstruować architektury z pamięci rozmowy ani tworzyć nowego subsystemu bez sprawdzenia istniejących, nakładających się możliwości. `scripts/validate_architecture_bootstrap.py` oraz workflow `Architecture Bootstrap Guard` chronią trwałość tego mechanizmu.

## 1. L0 — mapa całego systemu

```text
EXTERNAL / PRIMARY / MARKET SOURCES
        |
        v
SOURCE + EVIDENCE ADAPTERS
        |
        v
OBSERVATIONS / NORMALIZED EVIDENCE
        |
        +-------------------------------+
        |                               |
        v                               v
EVENT / DOMAIN INTELLIGENCE      CANONICAL MARKET FACTS
News / Events / GSE / BRACE      InstrumentRegistry
Entity / Macro / Technical       CanonicalMarketSnapshot
        |                               |
        +---------------+---------------+
                        v
                 EPISTEMIC LAYER
        EpistemicState / Causal Graph
                        |
                        v
                   BELIEF CORE
        probability != evidence confidence
                        |
              frozen forecasts / audit
                        |
        +---------------+----------------+
        |                                |
        v                                v
READ-ONLY BRIDGES / CONSUMERS       VERIFICATION
        |                            + calibration
        v                                |
DECISION / RESEARCH ENGINES              |
Stock Trading v2 / EURUSD / WES /         |
Portfolio10K / BRACE                      |
        |                                 |
        v                                 |
CANONICAL DECISION ENVELOPE               |
        |                                 |
        v                                 |
PER-ENGINE RISK POLICY                    |
        |                                 |
        v                                 |
EXECUTION / PAPER / SHADOW / PUBLICATION  |
        |                                 |
        v                                 |
OUTCOMES ---------------------------------+
        |
        v
SHARED LEARNING / EVOLUTION FABRIC
Experience Store / Learning Ledger / MISS / Regret
Hypotheses / Experiments / Replay / Counterfactuals
Statistical Gates / Shadow / Promotion / Rollback
        |
        +---- future-only policy/component changes ----> engines
```

**Najważniejsze:** BriefRooms nie jest jednym modelem AI. Jest zestawem kontraktów, adapterów, silników epistemicznych, silników decyzji, ledgerów doświadczenia, pętli uczenia i kontrolowanych bramek promocji.

## 2. Kanoniczne kontrakty i identity layer

| ID | Moduł | Odpowiedzialność | Główna implementacja / dokumentacja | Stan / authority |
|---|---|---|---|---|
| `CF-01` | Instrument Registry | Stabilna tożsamość instrumentów i routing symboli | `scripts/instrument_registry.py`, `docs/CANONICAL_INSTRUMENT_REGISTRY.md` | Authority dla zarządzanych statycznych instrumentów; dynamiczne akcje mają deterministyczne scoped IDs podczas migracji |
| `CF-02` | Canonical MarketSnapshot | Immutable point-in-time fakt rynkowy, provenance, timestamp lineage i DataQuality | `scripts/canonical_market_snapshot.py`, `scripts/market_snapshot_adapters.py`, `docs/CANONICAL_MARKET_SNAPSHOT.md` | Nie rankuje i nie decyduje; fail-closed dla złej jakości danych |
| `CF-03` | Daily Engine Contract (legacy compatibility) | Historyczny kontrakt normalizacji dawnych GPW/US Daily oraz Daily EUR/USD | `scripts/daily_engine_contract.py`, `scripts/daily_engine_adapters.py`, `docs/DAILY_TRADING_ARCHITECTURE.md` | Compatibility/migration only dla stocków; aktywnym stock product authority jest `TR-04` Stock Trading v2 |
| `CF-04` | Canonical Epistemic State | Kanoniczny snapshot stanu epistemicznego dla konsumentów | `scripts/canonical_epistemic_state.py`, `scripts/canonical_epistemic_state_builder.py`, dokumenty canonical epistemic state | Warstwa informacyjna, nie execution authority |
| `CF-05` | DecisionEnvelope | Wiąże decyzję z engine/version/time/snapshot/risk/lineage | `scripts/decision_envelope.py`, `scripts/decision_envelope_adapters.py`, `docs/CANONICAL_DECISION_ENVELOPE.md` | Standaryzuje rekord decyzji, ale nie tworzy decyzji |
| `CF-06` | RiskPolicy Contract | Wspólny shape oceny ryzyka przy zachowaniu niezależnych limitów per-engine | `scripts/risk_policy_contract.py` + polityki GPW/US itd. | Nie istnieje jeden globalny próg ryzyka BriefRooms |
| `CF-07` | Epistemic Consumer Interface | Kontrolowany interfejs między epistemic state a konsumentem | `scripts/epistemic_consumer_interface.py`, `scripts/epistemic_consumer_live.py`, `docs/EPISTEMIC_CONSUMER_INTERFACE.md` | Ogranicza coupling między Belief a silnikami decyzyjnymi |

### Aktualny rollout DecisionEnvelope / MarketSnapshot

- Legacy GPW Daily final-decision path: **canonicalized**, ale nie jest już aktywnym produktem tradingowym.
- Legacy US Daily new-entry / FLAT path: **canonicalized**; post-entry HOLD/CLOSE: **partial**. Nie jest już aktywnym stock product authority.
- Stock Trading v2: **production Champion**; produkcyjny routing i portfolio state są obsługiwane przez `stock_trading_v2_production_bridge.py`, `stock_trading_portfolio.py` oraz NO RETROACTIVE airlock. Pełny rollout P0.2/P0.3 dla każdego wewnętrznego eventu v2 jest osobnym zadaniem migracyjnym i nie należy utożsamiać go ze starymi nazwami Daily GPW/US.
- Daily EUR/USD: **partial**.
- WES: **partial**.
- BRACE-SPX: **not yet canonicalized** dla DecisionEnvelope/MarketSnapshot path.

Migracja jest prospektywna. Stare rekordy nie dostają sztucznie wygenerowanych identyfikatorów ani timestampów.

## 3. Adapter layer — rzeczywiste adaptery BriefRooms

Adapter nie jest silnikiem decyzji. Jego podstawowym zadaniem jest tłumaczenie źródła na obserwację, Evidence albo kanoniczny kontrakt z zachowaniem provenance i jakości danych.

| ID | Adapter / rodzina | Główne pliki | Kontrakt / rola |
|---|---|---|---|
| `AD-01` | Belief Adapter Contract | `scripts/belief_adapter_contract.py` | `RAW SOURCE -> Observation -> EvidenceAssessment -> Evidence` |
| `AD-02` | Market Data Adapter | `scripts/belief_market_data_adapter.py` | OHLCV i fakty rynkowe; nie fabrykuje bid/ask |
| `AD-03` | Technical Adapter | `scripts/belief_technical_adapter.py` | Momentum, RSI, MA, breakout, VWAP, ATR, deterministic trend evidence |
| `AD-04` | Liquidity Adapter | `scripts/belief_liquidity_adapter.py` | RVOL, turnover, price-impact proxy, credit/liquidity evidence |
| `AD-05` | Regime / Cross-Asset Adapter | `scripts/belief_regime_adapter.py` | breadth, volatility, financial conditions, `risk_on/neutral/risk_off/high_vol` |
| `AD-06` | News / Event Adapter | `scripts/belief_news_event_adapter.py` | News/event observations z provenance; authority zależy od downstream assessment |
| `AD-07` | Macro adapters | `scripts/belief_macro_calendar_adapter.py`, `scripts/belief_macro_data_adapter.py`, `scripts/belief_macro_expectations_collector.py`, `scripts/belief_macro_expectations_adapter.py`, `scripts/belief_macro_forecaster_skill.py`, `scripts/daily_eurusd_macro_fast.py` | Kalendarz, official actuals i source-first expectations; BriefRooms prowadzi prospektywny skill ledger per instytucja × wskaźnik (MAE/RMSE/bias), a zewnętrzny ranking może być tylko źródłowym cold-start prior. Po publikacji fast lane wymaga świeżych official actuals |
| `AD-08` | Geopolitical adapter | `scripts/belief_geopolitical_forecast_adapter.py`, `scripts/belief_geopolitical_live.py` | Translacja GSE/geopolityki do kontrolowanej warstwy Belief |
| `AD-09` | WES Assets Adapter | `scripts/belief_wes_assets_adapter.py` | Pokrycie aktywów WES dla warstwy Belief |
| `AD-10` | Data Quality Adapter | `scripts/belief_data_quality_adapter.py` | Jawna jakość/braki; brak danych nie jest sygnałem neutralnym |
| `AD-11` | Daily Engine Adapters (legacy) | `scripts/daily_engine_adapters.py` | Compatibility normalization dawnych GPW/US; nie jest aktywnym stock decision path |
| `AD-12` | Market/Decision canonical adapters | `scripts/market_snapshot_adapters.py`, `scripts/decision_envelope_adapters.py` | Przejście natywnych payloadów do kanonicznych kontraktów bez zmiany decyzji |
| `AD-13` | Legacy GPW / US Daily domain adapters | `scripts/daily_stock_gpw_adapter.py`, `scripts/daily_stock_us_adapter.py` | Utrzymanie historycznych kontraktów, lineage, settlement i compatibility; bez production stock authority po promocji v2 |

### Twarde zasady adapterów

- Observation sama nie zmienia Belief; potrzebny jest jawny EvidenceAssessment.
- `unavailable`, `stale`, `invalid` nie stają się Evidence.
- Brakujące pola nie są wymyślane.
- Provenance i `observed_at` muszą przeżyć transformację.
- Adapter nie otrzymuje authority do trade execution tylko dlatego, że dostarcza sygnał.

## 4. Epistemic / Belief architecture

| ID | Moduł | Funkcja | Implementacja / uwagi |
|---|---|---|---|
| `EP-01` | Observation + Evidence Store | Trwały, audytowalny zapis obserwacji i Evidence | `belief_adapter_contract.py`, Belief Core state/ledger |
| `EP-02` | Provenance & Independence Audit | Deduplikacja klastrów, source-ref collisions, lineage cycles, conflict, look-ahead rejection | część `belief_core.py` / audit path |
| `EP-03` | Epistemic State | Strukturyzuje aktualny stan wiedzy niezależnie od decyzji | `belief_epistemic_state.py`, `belief_epistemic_live.py` |
| `EP-04` | Epistemic Causal Graph | Jawne relacje i semantyka przyczynowa/relacyjna w epistemic layer | `belief_epistemic_causal_graph.py`, `belief_epistemic_causal_graph_semantic.py` |
| `EP-05` | Belief Core v2 | Probability, oddzielna evidence confidence, freshness decay, support/opposition, alternatives | `belief_core.py`, `belief_core_live.py`, `docs/BELIEF_CORE.md`; engineering-complete dla shadow data collection |
| `EP-06` | Frozen Forecast + Verification | Zamraża probability/evidence przed outcome i później weryfikuje; outcome contracts rozróżniają czas zegarowy od ekwiwalentu regularnej sesji USA, bez retroaktywnego przepisywania targetów | `belief_core_shadow.py`, `belief_core_verify.py`, `belief_core_live.py`, `docs/BELIEF_CORE.md` |
| `EP-07` | Calibration | Brier, log loss, ECE/MCE, slices, drift, source diagnostics; osobne bucket-y dla horyzontów zegarowych i sesyjnych (`1S_US_SESSION` itd.) | `belief_calibration.py`, `belief_calibration_foundation.py`; rekomendacje bez silent auto-tuning |
| `EP-08` | Read-only Belief Bridges | Dostarczają epistemic/belief state do wybranych silników w trybach kontrolowanych | WES/BRACE/SPX bridge files; wpływ decyzji zależy od konkretnego gate |
| `EP-09` | Belief ARIS Research | Read-only badanie reprezentacji Evidence oraz prospektywne ARIS-PATTERN-1: kombinacje frozen Evidence -> późniejszy outcome, MDL gain, residual, chronological holdout/OOS | `scripts/belief_aris_shadow.py`, `scripts/belief_aris_pattern.py`, `docs/BELIEF_ARIS_SHADOW.md`, `docs/BELIEF_ARIS_PATTERN.md`; `research_shadow`, `ASSOCIATION_ONLY`, bez Belief/causal writeback, consumer export, decision influence i auto-promotion |

### Belief Core nie jest „konstytucją”

`Belief Core` jest **epistemic engine**: utrzymuje i kalibruje przekonania na podstawie Evidence. Zasady bezpieczeństwa i authority są osobną warstwą governance. Belief Core nie ma prawa samodzielnie handlować, zmieniać sizingu ani cicho dostrajać własnych wag.

## 5. Intelligence / world-model layer

| ID | Moduł | Rola | Implementacja / status |
|---|---|---|---|
| `IN-01` | News Claim / Event Intelligence | Ekstrakcja i strukturyzacja claimów/eventów, źródła, jakość, dedupe | `news_claim_intelligence.py`, `news_event_intelligence_v4.py`, source architecture |
| `IN-02` | Investment Event Intelligence | Eventy korporacyjne/rynkowe i bridge do stock/weekly | `investment_event_intelligence.py`, `investment_corporate_event_intelligence.py`, `investment_event_stock_bridge.py`, `investment_event_weekly_bridge.py` |
| `IN-03` | Geopolitical Scenario Engine (GSE) | Dwie rozdzielone warstwy probabilistyczne: `Evidence -> precursor features -> P(event) -> frozen event forecast -> verification -> Brier/log loss` oraz istniejące `Scenario -> Transmission Graph -> Multi-Asset Forecast -> Verification -> Calibration`; dalej prospective GSE v2 learning i sanitizowana publikacja | `geopolitical_scenario_engine.py` pozostaje fundamentem reakcji rynkowej v1; `gse_event_probability_threat_engine.py` dodaje shadow-only Event Probability / Threat Engine z horyzontami 7d/30d/90d i Brierem vs stored prior; aktywny runtime: `.github/workflows/gse-hourly-cycle-v2.yml`; szczegóły: `docs/GEOPOLITICAL_SCENARIO_ENGINE.md`, `docs/GSE_EVENT_PROBABILITY_THREAT_ENGINE.md`; brak execution/decision/Belief writeback/auto-promotion authority |
| `IN-04` | BRACE Entity Intelligence | Company entity framework, primary-source evidence, disagreement, interpretation, belief-state forecast, calibration | rodzina `brace_entity_*` |
| `IN-05` | Broad/Sector Market Beliefs | Broad market i sector/factor beliefs dla BRACE | `brace_broad_market_belief.py`, `brace_sector_factor_belief.py` |
| `IN-06` | Investment Semantics / World State | Semantyczne odwzorowanie stanu inwestycyjnego | `INVESTMENT_SEMANTICS_WORLD_STATE.md` i powiązane moduły |
| `IN-07` | TimesFM Shadow Forecaster | Niezależny forecaster badawczy/shadow i benchmark | `timesfm_shadow_forecaster.py`, `timesfm3_internal_benchmark.py`; nie jest samodzielnym production authority |
| `IN-08` | Market Relationship / Trigger Engine | `EVENT × ENTITY × PEERS × MARKET REACTION × TIME -> ATTENTION`; scarce research routing dla Stock Trading v2 | Research branch `stock-trading-v2`: `scripts/briefrooms_market_relationship_trigger.py`, `briefrooms_market_relationship_outcomes.py`, `briefrooms_trigger_deep_belief.py`, `briefrooms_trigger_deep_belief_learning.py`; max 6 attention (4 trigger + 2 exploration), max 2 Deep BELIEF proxy, zero production decision authority |\n| `IN-09` | FSE — Fractal Structure Engine | Rdzeń: wieloskalowa geometria `scale + persistence + multifractality proxy + tails -> structural risk/regime` oraz Fractal Memory. Komponent `FSE-PHASE`: `1m -> 5m -> 15m -> 1h -> 4h -> 1d -> 1w`, Phase Engine, Intrabar Formation, Cross-Scale Alignment, Phase Fractal Memory i bounded Regime-Phase P Calibration Challenger; `FSE-ADAPTIVE-3.0`: zamrożony prospective Adaptive Ensemble (Deep/Phase/Regime-Phase) oraz osobny skalibrowany P(large move) z immutable resolution, blokami bez nakładania i HSE2 OOS | `scripts/fractal_structure_engine.py`, `scripts/fractal_structure_engine_v2.py`, workflowy `fse-fractal-structure-engine.yml` + `fse-v2-deep-fractal-memory.yml`; lekka projekcja 1m/5m/15m/1h ma Edge-primary runtime `workers/fse-fast-edge` (Cloudflare Worker, target 5 min, on-demand cache) oraz statyczny fallback `scripts/fse_intraday_fast.py` + `.github/workflows/fse-intraday-fast.yml`; oba są odseparowane od WES/Weekly i nie zapisują durable Evidence/HSE2; `docs/FRACTAL_STRUCTURE_ENGINE_PL.md`; cały moduł `SHADOW_ONLY`; HSE2 czyta core + phase jako jedno źródło FSE i zalicza wyłącznie forward evidence po freeze; `P_challenger` ma cap ±6 pp, brak source-P overwrite; promotion tylko `READY_FOR_MANUAL_REVIEW` -> jawny per-engine bridge/gate; zero execution/policy/ranking/sizing/stop write authority |


### IN-09 — kontrakt FSE po naprawie audytowej

**Zachowany kontrakt czasu i integralności po audycie 2.0:** `FSE-CORE-2.0`, `FSE-PHASE-2.0`, `FSE-ADAPTIVE-2.0` i prezentacyjne `FSE-FAST-2.0`. Kanoniczny timestamp oznacza otwarcie świecy; czas kwotowania, zamrożenia i zamknięcia wyniku są rozdzielone. Adapter normalizuje i deduplikuje OHLC, resampling zachowuje stałe granice/sesję SPY, a rozliczenie czeka na faktyczne zamknięcie wszystkich czterech przyszłych świec. Kontekst dzienny analogów zawiera wyłącznie ówcześnie zakończone dni. P Phase na cztery kolejne świece jest oddzielone od opisowego P do końca motywu. Nowe wersje nie uczą się na wcześniejszych kohortach: ich ledgery pozostają niezmienione, a nowe ID/metodologie rozpoczynają własny pomiar. HSE2 archiwizuje wcześniejsze oceny FSE poza bieżącymi formalnymi statystykami, bez przepisywania epok/evidence/wyników. Kolektor ASD zależy od kontroli backendu i nie jest blokowany przez test widoku; istniejące Shadow Observatory monitoruje również świeżość katalogu ASD. Fast wybiera świeże źródła per instrument/skala z limitem czasu i nie przypisuje starej pamięci nowemu deskryptorowi. Wszystkie komponenty zachowują `SHADOW_ONLY` i zero production authority. Szczegóły: `FRACTAL_STRUCTURE_ENGINE_PL.md`, sekcja kontraktu 2.0.

### IN-09 — wyszukiwanie struktur 3.0 / ASD 2.0

HSE odczytuje cały kontrakt FSE (6 metryk Core + 15 Phase/Adaptive/ablation); publiczny instrument pochodzi z jawnego `details.instrument`, bez wyprowadzania go z tekstu hipotezy.

Aktualne wersje badawcze to `FSE-CORE-3.0`, `FSE-PHASE-3.0`, `FSE-ADAPTIVE-3.0` i `FSE-ASD-2.0`; transport pozostaje `FSE-FAST-2.0`. Okna cech i wyników analogów nie mogą nachodzić na bieżący wzorzec, a wiele okien jednego epizodu nie tworzy niezależnego wsparcia. Deep/Phase/Core wymagają co najmniej ośmiu niezależnych dopasowań i jakości ustalonej na wcześniejszych danych bez optymalizacji na wynikach. Brak dopasowania daje jawne `ABSTAIN` i `P=null`, bez zastępowania przez 50% lub zaliczania kierunkowego Brier. Pełna geometria jest porównywana z prostym, dokładnym profilem odległości euklidesowych po normalizacji kształtu; jest to wariant query/history, nie pełny all-pairs Matrix Profile. Sparowana ablacja zamraża oba P i ocenia ten sam przyszły target; formalne N liczy rozłączne bloki wyników. ASD używa gęstych rdzeni klastrów, niezależnego wsparcia, odstępu od query i progu niejednoznaczności. Rejestr selekcji zamraża próbę i wspólny budżet 24 testów × 2 zastosowania, bez resetu co cykl. Istniejące rodziny, snapshoty, wyniki i lekcje zachowują definicje oraz hashe; wcześniejsze kohorty i katalog są archiwum, a bieżące HSE ma nowy freeze. Moduł pozostaje SHADOW_ONLY i nie zmienia produkcyjnego EURUSD, Belief, pozycji ani promocji. Szczegóły: `FRACTAL_STRUCTURE_ENGINE_PL.md`, sekcja 13.

**IN-03 / LE-08 / LE-09 — GSE prospective freeze v2:** kandydat musi być zamrożony przed targetem i przed znanym wynikiem; rozliczenie wymaga zgodnego hasha oraz autentycznych timestampów. Dawne rekordy bez dowodu freeze pozostają w ledgerze, ale nie są liczone w nowej kohorcie `GSE-V2-PROSPECTIVE-FREEZE-2`. HSE2 otrzymuje osobny identyfikator eksperymentu, bez resetu historycznych prób. Brak zmian authority, execution i polityki produkcyjnej.

### L3 — autonomiczne zdobywanie doświadczenia

| ID | Moduł | Funkcja | Authority |
|---|---|---|---|
| `L3-01` | Production Question Engine | Epistemic State -> ranking pytań według proxy Expected Information Value | Może wybierać pytania i inicjować research; bez probability override, trade execution i policy writeback |
| `L3-02` | Autonomous Experience Acquisition Orchestrator / Executor | Question -> preregistered research intent -> wykonanie przez istniejące zatwierdzone source/Evidence adapters -> deterministyczny diff nowego Evidence | Max 3 aktywne intencje/cykl; może uruchamiać zatwierdzony research, ale nie może bezpośrednio ustawiać P, zmieniać modelu/policy, kodu ani wykonywać transakcji |
| `L3-03` | Existing Research / Experiment Fabric | Research Lab, Lesson/Hypothesis Registry, Experiment Compiler/Registry, Learning Ledger, Statistical Gates; niewspierane intencje kończą jako WAITING_FOR_CAPABILITY | Prospektywne evidence/outcomes i ocena; production promotion wyłącznie przez istniejący właściwy controller |
| `L3-04` | Experience Lineage / Value Attribution | `question_id -> intent_id -> new Evidence IDs -> P_before/P_after/DeltaP -> frozen forecast -> real Verification -> Brier/log-loss -> counterfactual Brier starego P`; implementacja: `scripts/l3a_research_executor.py`, `scripts/l3a_experience_lineage.py`, `scripts/l3a_settlement.py`, workflowy `L3 Autonomous Experience Acquisition` i `L3-A Experience Value Settlement` | Pomiar/provenance dla przyszłego L3-B. Brier jest brany wyłącznie z kanonicznego realnego Verification; L3-A nie ma probability/policy/trade/promotion authority |

Kanoniczna pętla L3-A: `Epistemic State -> Question Engine -> research intent -> approved adapters -> Observation/Evidence -> Belief Core recompute -> attributed frozen forecast -> canonical Verification -> Brier/log-loss -> experience value`. **Belief Core może normalnie zmienić P na podstawie nowego zaakceptowanego Evidence; L3-01/L3-02 nie mogą nadpisać P bezpośrednio.** Przed research zapisywany jest point-in-time stan Belief; attribution obejmuje wyłącznie Evidence ID nieobecne w tym stanie. Forecast jest zamrażany prospektywnie, a settlement nigdy nie wiąże wyniku retroaktywnie. Brak nowego Evidence, outcome contractu lub capability jest jawnie zapisywany i nie jest zamieniany w sztuczny wynik.


## 6. Decision / trading engines

| ID | Silnik | Horyzont / rola | Stan architektoniczny |
|---|---|---|---|
| `TR-01` | Legacy GPW Daily pipeline | Historyczny GPW Daily: candidate research, settlement, lineage i MISS/rejected-candidate memory | **DEPRECATED AS PRODUCT / REPLACED_BY `TR-04`**. Kod i workflow mogą działać jako legacy research/settlement compatibility, ale nie są production Championem i nie mają prawa przyjmować pozycji do portfela v2 |
| `TR-02` | Legacy US Daily pipeline | Historyczny US Daily lifecycle/risk/memory | **DEPRECATED AS PRODUCT / REPLACED_BY `TR-04`**. Zachowany jako migration/history compatibility; aktywny stock authority należy do v2 |
| `TR-03` | Daily EUR/USD Spot | Intraday–27h; Belief-first final decision + canonical lifecycle | **Runtime v1.9 BELIEF_FIRST**: produkcyjny przepływ nowej decyzji jest `RAW SOURCES -> SPECIALIZED ADAPTERS -> Observation -> EvidenceAssessment -> Belief Core -> EpistemicState -> CF-07 Epistemic Consumer Interface (DAILY_EURUSD) -> NATIVE Daily EUR/USD Belief-First Decision Engine -> FINAL LONG/SHORT/FLAT -> execution admission -> EPE -> lifecycle`. Stary bezpośredni `EURUSD + UUP + TLT -> score` nie ma już direction authority; UUP/TLT występują wyłącznie jako upstream Evidence i zachowują własne timestampy źródłowe. EUR/USD market Evidence jest odświeżane przez tydzień FX 24x5, a stare cross-asset Evidence naturalnie wygasa. Brak/starość Evidence obniża coverage; nie tworzy neutralnego głosu. Jeżeli kwalifikowany Epistemic State jest niedostępny przy braku pozycji, nowy 50/0 FLAT pozostaje stanem diagnostycznym i nie może nadpisać ostatniego kanonicznego stanu Daily. Oficjalne Fed/ECB/news/macro trafiają przez adaptery/Belief przed finalną decyzją. A/B/C, FSE, EURUSD X, A_TECHNICAL_FALLBACK i LOW_EDGE_LEARNING_EXPLORATION mają zero production direction/timing authority. Legacy Contextual Entry Policy v1.8 jest po migracji resetowany do SHADOW; FSE nie wpływa już pośrednio na produkcyjny timing. Po finalnej decyzji pozostają tylko wykonawcze/safety gate'y (m.in. świeżość kalendarza/re-entry) i EPE z minimum dwoma niezależnymi zgodnymi feedami. Open-position risk może nadal zamknąć pozycję na przyszłej informacji; nie tworzy nowego kierunku. Dla już zapisanej pozycji OPEN działa dodatkowo `scripts/daily_eurusd_fast_lifecycle.py` uruchamiany przez `.github/workflows/daily-eurusd-realtime-lifecycle.yml`: jest to **exit-only authority**, bez prawa tworzenia LONG/SHORT lub nowego fillu. Gdy watcher jest aktywny, sprawdza istniejącą pozycję co 5 sekund na tej samej rodzinie reguł SL/TP, R_PACE dynamic exit, soft-24h i hard-27h; przed każdym zapisem odświeża `main`, ponownie ocenia warunek i podlega NO RETROACTIVE. Główny monitor pozostaje pełnym reconciliation / Belief / macro-event path oraz recovery dla watchera. **Liveness TR-03 jest niezależne od WES/TR-05**: ma własny Cloudflare heartbeat co 5 minut, a GitHub cron jest fallbackiem. Watchdog sprawdza kolejno Belief (30 min), Epistemic (20 min) i canonical Daily (15 min) i uruchamia dokładnie jeden etap recovery `BELIEF -> EPISTEMIC -> DAILY`; po udanym Belief refresh Epistemic jest jawnie uruchamiany przez `workflow_dispatch`, a po `DAILY_EURUSD ready=true` Epistemic jawnie uruchamia Daily, więc recovery TR-03 nie zależy od dostarczenia GitHub `workflow_run` z Belief Core. Świeży Epistemic z `ready=false` jest legalnym stanem unqualified/no-trade, nie awarią. Heartbeat nie ma direction, risk ani execution authority. **TR-03 Daily (2026-11-11):** ochrona nowych wejść Fed/EBC jest skuteczna tylko w dniu danego zdarzenia według Europe/Warsaw, a po zweryfikowanym oficjalnym komunikacie przechodzi do niezależnej oceny Belief/post-release; przedawnione CB veto jest osobnym incydentem decision-liveness watchdog (bez handlowego write authority). Nowe wejście wymaga kompletnego H1/MTF; audit-only aktywności zapisuje długość ciągłej blokady. RSI przechowuje odrębne, związane z manifestem rodziny UPTREND_LONG / DOWNTREND_SHORT / HORIZONTAL_RANGE / TRANSITION_ABSTAIN; bez nadawania im samodzielnej authority promocji. Od 2026-11-17 Daily zapisuje w kanonicznym metadanym `band_reversal_review` niezależny, as-of audyt obu kierunków H1 względem skrajnego pasma D1 (LONG po spadku lub SHORT po wzroście); wynik jest RESEARCH_ONLY i nie zmienia natywnego Belief, risk, admission, EPE ani wykonania. Od 2026-11-18 silny, potwierdzony i świeży trend H1 jest podstawą oceny lokalizacji wejścia: przy zgodności kierunku Belief, H1, MTF i D1 dotychczasowa blokada 50% korekty po dotknięciu pasma D1 jest zastępowana godzinowym wymogiem powrotu ceny do wnętrza pasma H1 (%B ≥ 0,12 dla SHORT lub ≤ 0,88 dla LONG). Blokada historyczna D1 nie jest kasowana i znów obowiązuje przy braku mocnego potwierdzenia H1; wyczerpanie, brak świeżych danych, niezgodny trend i pozostałe zabezpieczenia nadal blokują wejście. Wynik `strong_h1_entry_priority` jest auditowalny w admission i nie ma direction/risk/exit authority. Od 2026-11-18 nowe wejścia w zweryfikowanym silnym trendzie H1 mają dodatkową, jawną ocenę `entry_multifactor`: minimum 3 z 4 przesłanek niebędących Bollingerem (siła/proweniencja Belief, surowa dynamika zamknięć H1, surowe zamknięcia D1 i potwierdzenie średniej W1 (bez Bollingera D1), wstępny reward/risk); Bollinger i kontrscenariusz są osobnymi czynnikami pomocniczymi i nie mogą samodzielnie spełnić kworum. Stałe progi startowe nie są empirycznie skalibrowane. Lokalny `LE-08` z pojedynczym writerem TR-03 prowadzi rzadko próbkowany, zamrożony prospektywnie `entry_factor_study` z 3h etykietą przesunięcia ceny z przyszłych zamkniętych M1, jawnie niebędącą wypełnieniem ani PnL; rzeczywiste zakończone transakcje analizowane są osobno z manifestów. Brak automatycznej zmiany wag/promocji przed właściwą walidacją, zachowane wszystkie hard-gate, exit i EPE. Historia jest immutable / NO RETROACTIVE, a push kodu jest validation-only. |
| `TR-04` | Stock Trading v2 | Wspólny aktywny stock engine dla GPW i US: Dynamic Universe, Opportunity Frontier, Trigger research, Deep Evidence, Fixed Notional Sizing, Portfolio Opportunity Engine | **PRODUCTION CHAMPION — FULL**. Każda nowa pozycja ma `FIXED_NOTIONAL_V1`: 5 000 PLN na GPW lub 5 000 USD na US; `champion_engine=v2`, `challenger_engine=v1`, `legacy_candidate_admission_enabled=false`; `main` jest production authority, `stock-trading-v2` research/evidence runtime |
| `TR-05` | Weekly Positions / WES family | EUR/USD, S&P 500 futures, BTC/USD; governed paper/research + WES memory/counterfactual/belief bridges | Runtime policy v5.9.1 / **WES 1.3.1**: każde nowe wejście wymaga Directional Admission, ale `delta` może zostać ominięte przez skalowany absolute-strength gate; kierunek i sposób wejścia są oddzielnymi decyzjami; `inverse_v2` pozostaje Challenger/Shadow; Entry Engine jest Weekly-primary: bazowy scoring tworzą Weekly/utility/confirmations/momentum z karą za overextension, a Daily pozostaje niezależnym silnikiem i działa wyłącznie jako ograniczony confirmation/timing modifier; persistent LIMIT odnawia tylko czas ważności, nigdy nie przesuwa ceny; przed refresh najpierw rozlicza niedawne dotknięcie poprzedniego zamrożonego planu w globalnym oknie NO RETROACTIVE; normalny WES entry cycle jest wyzwalany po 5-minutowym risk watch, z niezależnym 15-minutowym fallbackiem; SL/TP safety path działa co 5 minut 24/7 |
| `TR-06` | Portfolio 10K baseline | Długoterminowy portfel, historyczny champion/baseline | Zachowywany jako production baseline i fallback dla BRACE |
| `TR-07` | BRACE Portfolio Engine | Portfolio research/control z optimizerem, governance i oddzielnym modelowym paper portfolio | **PROBATIONARY_CONTROL** (autoryzowany tryb); udokumentowany **FALLBACK_BASELINE** przy aktywnej metodologii bazowej; paper-only, deterministic controller, immutable Portfolio10K baseline jako fallback; LLM nie może promować |
| `TR-08` | BRACE-SPX / Long View | Read-only/forecasting oriented SPX long-view family | Konsumuje własny point-in-time state + epistemic state; canonical DecisionEnvelope rollout nieukończony |

### TR-05 — EUR/USD dynamiczna ochrona zysku W48 / kanoniczny risk watch 5m (2026-11-24)

WES EUR/USD nie czeka wyłącznie na statyczny TP. Kanoniczny `scripts/audit_intraday_risk_exits.py` obsługuje teraz **tylko dla autentycznej otwartej pozycji WES EUR/USD**, po wcześniejszym rozliczeniu zamrożonych SL/TP, dodatkowy `scripts/wes_eurusd_profit_protection.py`. Analizuje zamknięte, świeże 5m Yahoo po właściwej dacie wejścia; konserwatywny MFE wyznacza z **zamknięć 5m**, nie pojedynczych knotów. Progi początkowe: peak netto ≥65 pips, take-profit przy dotknięciu/zatrzymaniu w pobliżu **dolnego D1 Bollingera dla SHORT / górnego dla LONG** wyliczanego ze starej, skończonej historii 30/2,5 przy bieżącym zysku netto ≥65 pips; alternatywnie oddanie co najmniej `min(32, max(18, 0,28×MFE_brutto))` pips przy bieżącym zysku netto ≥4 pips. H1 MA30 z ukończonych 5m jest dokumentowany jako sygnał kontekstowy, nie bezwarunkowy powód sprzedaży/kupna. Koszt EUR/USD pochodzi z obowiązującej `multi_instrument_exposure_policy.json`.

**Authority:** SL/TP ma pierwszeństwo, zamrożone poziomy pozostają nietknięte, zdarzenie CLOSE jest emitowane przez istniejący outbox. Wyjście odbywa się po **bieżącym, ukończonym 5m close**, bez dopisywania ex-post fillu przy dawnym szczycie MFE lub paśmie D1. Przy nieświeżej cenie, braku historycznych OHLC, niespójnym ryzyku lub nieznanym koszcie dodatkowe zamknięcie jest blokowane. Oba niezależne 5-minutowe workflowy (Exposure Watch i WES Live Execution) wykonują teraz wspólny monitor; WES Live renderuje publiczną kartę bez oczekiwania na 15-minutowy WES. BTC, S&P 500, Daily EUR/USD, kierunki Champion i polityka EPE pozostają niezmienione. Pierwotnie (przed zmianą 2026-12-16) stały limit 7 dni był górną granicą, nie celem utrzymywania zysku. Skuteczność wymaga dalszego prospektywnego porównania wyników netto i przeciwnych scenariuszy trendowych.

### TR-03 / TR-05 — EUR/USD H1 Bollinger 30/2,5: przekroczenie i szybki powrót (2026-11-23)

Wspólnym, **bezdecyzyjnym** prymitywem cenowym jest `scripts/eurusd_h1_bollinger_snapback.py`: ocenia wyłącznie zamknięte, kompletne godzinne OHLC, 30 okresów, 2,5 odchylenia, znaczący knot poniżej/powyżej **ówczesnego** pasma i potwierdzony powrót do pasma w następnym lub kolejnym H1. Wymaga świeżości ≤90 minut, ciągłości godzin, minimalnej głębokości i odbicia. Nie odgaduje transakcji, nie określa kierunku, nie miesza feedów Saxo/Yahoo/Bloomberg i nie posiada execution authority. Wzorzec stanowi hipotezę wyczerpania ruchu, nie zapewnia odwrócenia.

**Daily TR-03:** istniejący `daily_eurusd_bollinger_h1.py` z prywatnych, kompletnych par Saxo 30m uwzględnia wzorzec jako dodatkowe veto wejścia przeciw potwierdzonemu odbiciu, bez naruszania jedynego kierunku Native Belief, H1/MTF, EPE lub pozostałych bramek. Wspólny istniejący `daily_eurusd_range_exit.py` agreguje własne kanoniczne 1m do H1 również dla 5-sekundowego fast watchera; po SL/TP i hard time, potwierdzenie 15-minutowego przeciwnego ruchu i dodatni wynik ≥0,20R/6 pips może uruchomić `DYNAMIC_H1_BOLLINGER_SNAPBACK_EXIT`. Wykonanie odbywa się wyłącznie na zamkniętej minucie **po sygnale H1**, przez istniejący kosztowy model wyjścia i kanoniczny writer.

**Weekly WES TR-05:** już wykorzystywany Yahoo H1 we `investments_weekly_ma_structure.py` dostarcza odrębny, świeży kontekst do `investments_wes_runner.py` i `investments_weekly_v5.py`. Potwierdzony powrót do pasma wbrew kierunkowi kwalifikowanej tezy zatrzymuje **nowe** wejście EUR/USD, ale sygnał, który pojawił się dopiero po wcześniej uprawnionym fillu, nie działa wstecz. Niezależny risk watch SL/TP ma bezwarunkowe pierwszeństwo. Istniejąca otwarta pozycja EUR/USD może zostać zamknięta przez `investments_wes_lifecycle.py` wyłącznie na świeżej, ukończonej 5m świecy po H1, przy zysku ≥0,20R i minimum 6 pips *netto* po kosztach strategii. BTC i S&P nie korzystają z tej zmiany; żadna wcześniejsza cena, zamrożony SL/TP, decyzja ani historia nie jest przepisywana. Zyskowność reguły wymaga osobnego prospektywnego badania, nie można jej wywnioskować z pojedynczego wykresu.

**Tożsamość transakcji TR-05 (2027-01-02):** wiersz instrumentu jest używany ponownie przez kolejne nogi tego samego tygodnia ISO, ale `position_id` nazywa jedną transakcję. Jedynym miejscem zmiany tożsamości jest `investments_weekly_v4.open_leg()`: przy przyjętym wejściu usuwa identyfikator zamkniętej poprzedniczki, a `wes_notification_outbox` wyprowadza nowy z `week_id:instrument_id:entry_captured_at`. Niewypełnione ponowne wejście zachowuje identyfikator zamkniętej nogi. Nie zmienia to warunków wejścia, SL/TP, EPE, historii ani zapisanych zdarzeń outbox.

### TR-05 / LE-08 / LE-09 — WES continuous + RSI blocker watchdog

**Korekta W46 (2026-11-16):** faktyczne wejście EUR/USD W46 z 13 listopada 23:02:32 i wcześniej zapisane zamknięcie 22:00 tego samego dnia naruszają chronologię, dlatego wynik jest nieuprawniony. `public_quarantine.json` pozwala pokazać wyłącznie ten rekord jako publiczne `NO TRADE` i wykluczyć z wyniku i statystyk, pod warunkiem niezależnej weryfikacji `exit_before_entry` w kliencie. Oryginalny zamknięty leg i niezmienne seal pozostają dostępne do audytu i nie są przepisywane. Prospektywnie `settle_due_positions()` zamraża +7d przed rozliczeniem i nie akceptuje ani terminu, ani bara wyjścia sprzed rzeczywistego wejścia. Korekta prezentacji **nie jest** zmianą historycznego wykonania ani dowodem, że W46 nie miało wejścia. Ponadto nieprawidłowa chronologia unieważnia wynik w `investments_weekly_v4.iter_legs`, `investments_wes.learning_stats` i pochodnej `investments_wes_memory` (klasa D, bez dopuszczenia do learningu), bez naruszania oryginalnych plików.


Wcześniejsza reguła (zmieniona 2026-12-16): od 2026-11-11: nowe autoryzowane przez Championa pozycje WES w EUR/USD, BTC/USD i S&P 500 mają horyzont **7 dni kalendarzowych od rzeczywistego wykonania**; prognoza ISO-week pozostaje odrębnym zamrożonym rekordem, nie automatyczną datą zamknięcia nowej pozycji. Autoryzacja koduje `wes_continuous_7_calendar_days`, a `investments_wes_lifecycle.py` wymaga zgodności kierunku, ID decyzji, terminu autoryzacji i rzeczywistego wejścia. Stare pozycje zachowują pierwotne zamrożone zasady; `verify_weekly_close_deadline.py` sprawdza osobny termin nowej pozycji, a `investments_weekly_v5.py` blokuje podwójną ekspozycję na przenoszonym instrumencie. Piątkowy clock-veto, wzrost progów w końcówce tygodnia i zakaz kwalifikowanego re-entry w środę–piątek nie dotyczą już nowego WES. Cena EPE, SL/TP, niezależne potwierdzenia, aktualne timestampy i NO RETROACTIVE pozostają niezmiennikami.

`scripts/wes_blocker_watchdog.py` (TR-05 + LE-08 + LE-09) prowadzi samodiagnozę przy każdym 15-minutowym cyklu i na niezależnym 10-minutowym watchdogu. Raportuje brak transakcji, źródła stale, prawdziwą przyczynę blokady, zamrożoną autoryzację oraz hipotezy do testów. Zapis `data/investments/wes_blocker_learning.json` ma **wyłącznie OBSERVE_ONLY authority**. Stare, niepotwierdzone okna ECB wyłącznie w WES wygasają po 24h; nierozstrzygnięte Fed i Daily pozostają chronione, a wyłącznie WES może dopuścić po 120min nieświeży, lecz ważny wire bez aktywnego wydarzenia, zachowując alarm i recovery; Daily pozostaje odrębny. Użyteczność historycznych blokad pozostaje **UNPROVEN** do czasu wiarygodnego prospektywnego porównania z kosztami. Watchdog nie może sam zmieniać strategii, ustawiać kierunku, wyłączać EPE ani SL/TP czy promować challengera. Po zatwierdzeniu wejścia audyt musi używać obowiązującej czasowo zamrożonej `wes_entry_authorization.candidate`, nie starej `wes_trigger_candidate` z monitoringu NO_TRADE; oczekujący plan z wygasłą autoryzacją wymaga recovery i nie zezwala na retroaktywne wykonanie.

### TR-03 v1.9.1 — zamknięta pętla produkcyjnej polityki admission

Watchdog odczytuje oczekiwaną wersję runtime z tego samego kontraktu `daily_eurusd_decision_record.ENGINE_VERSION`, którego używa kanoniczny writer. Świeży stan bieżącej wersji, zarówno OPEN, jak i NO_TRADE, przy zdrowym upstream nie powoduje alarmu SLA ani recovery. Nieaktualna/nieznana wersja i rzeczywiste przekroczenie 15 minut nadal są odrzucane. Walidacja PR sprawdza proponowany kod; produkcyjny watchdog pozostaje na `main`.

Kontrola re-entry i zapis pozycji używają tej samej rodziny tezy `NATIVE_BELIEF_FIRST` i ostatniej istotnej straty. `daily_eurusd_reentry_safety.py` stosuje wersjonowane kryteria z lokalnego `LE-08`: początkowo korekta 30%, SMA60/100/200 lub strukturalne D1, score 60/40 i confidence 0,50. Te wartości są punktem startowym, a nie niezmiennikami. `daily_eurusd_reentry_learning.py` może prospektywnie poluzować lub zaostrzyć korektę, definicję/parametry wsparcia, siłę i nowe źródłowe Evidence, czas/potwierdzenie oraz wymogi poprawy tezy. Ma do sześciu równoległych challengerów; zachowuje kierunek Native, EPE, prawdziwe timestampy i ryzyko SL/TP. Domyślny kontrakt i pełna kontrola źródeł/potwierdzenia obowiązują do formalnej promocji alternatywy. Szczegóły: `docs/DAILY_EURUSD_POST_LOSS_REENTRY.md`, `docs/DAILY_EURUSD_ADAPTIVE_REENTRY.md`.

`TR-03` zachowuje jeden kierunkowy authority Belief-first. `daily_eurusd_decision_record.py` zamraża identyfikator decyzji, natywną proweniencję, wersję/hash polityki, hash kodu i danych, EPE oraz początkową geometrię ryzyka. Manifest przechodzi bez zmian z OPEN do historii; stare transakcje nie dostają rekonstrukcji. Nowe wejścia mają jawny `DAILY_EURUSD_BID_ASK_V1`, a świeżość Evidence używa czasu źródła, nie czasu odświeżenia projekcji.

`daily_eurusd_production_policy.py` jest komponentem lokalnego uczenia `LE-08`, wykorzystującym istniejące kontrakty `LE-11` i wspólną statystykę. Może wyłącznie zwiększać minimalny dystans score od 50 w rodzinie `3/4/5/6`; testuje równolegle maksymalnie trzy ściślejsze warianty i nie zmienia kierunku, ryzyka ani wykonania. Promocja wymaga pierwszych 40 wcześniej wybranych, rozłączonych przez 27h wyników rzeczywistych kanonicznych wejść pod dokładnie tym samym kodem. Stała bramka sprawdza wynik netto, niepewność, segmenty i obsunięcie. Po promocji działa monitoring kolejnych stałych okien po 20 obserwacji oraz automatyczny rollback. Zmiana kodu wycofuje niezgodne polityki przed nowym wejściem; nierozliczone pominięte okazje starego kodu są oznaczane `CENSORED`, bez wymyślonego wyniku.

Tryb `AGGRESSIVE_BOUNDED` dodaje pamięć refleksji w istniejącym stanie polityki: kanoniczne rzeczywiste wyniki -> obserwowane błędy i wygrane -> hipotezy -> równoległe testy -> dokładna promocja -> monitoring/rollback -> kolejna iteracja. `daily_eurusd_reflection.py` nie ma authority wykonania; native admission zamraża odwołanie do znanych podobnych strat i oryginalnych Evidence. Historyczne dane służą wyłącznie discovery. Wspólny budżet to trzy próby dla każdego target floor w jednym code/evaluator cohort, łącznie najwyżej dziewięć, bez resetu przy zmianie parent policy. Wybór spośród PASS: najwyższy dolny CI, potem mean delta, potem najmniej restrykcyjna polityka. Kryteria re-entry są uczone przez osobny komponent w tym samym stanie/writerze; 30% i pozostałe progi są wartościami początkowymi. Odrzucone okazje są prospektywnie zamrażane z weryfikacją EPE i jawnie wirtualnym wynikiem. Promocja kryteriów wymaga 40 purged okazji, 15 dni, korekty na 18 testów, segmentów i predeklarowanego limitu przyrostowego drawdown 2R; monitoring ma okna 20 obserwacji. Historyczne wyniki nie są OOS. Szczegóły: `docs/DAILY_EURUSD_ADAPTIVE_REENTRY.md`. Szczegóły: `docs/DAILY_EURUSD_RECURSIVE_IMPROVEMENT.md`.

Jedynym writerem `eurusd_production_policy_state.json` i `eurusd_production_decisions.json` jest główny monitor na `main`. Wyjścia realtime nie zmieniają tych plików. `validate_daily_eurusd_persistence.py` kontroluje ten sam zapis, retry i rebase: append-only historię/ledger, zgodność rzeczywistych wyników, polityki i zdarzeń promocji/rollback. Niezmienione uszkodzone dane uczenia dopuszczają tylko zarządzanie już zapisaną pozycją, bez nowych wejść. A/B/C, FSE i X nie uczestniczą w tej pętli. Szczegóły i ograniczenia pomiaru: [DAILY_EURUSD_PRODUCTION_LOOP.md](DAILY_EURUSD_PRODUCTION_LOOP.md).

**TR-03 / LE-08 / LE-09 — ciągłość dziennika decyzji (2026-12-28).** Publiczny monitor zachowuje oryginalny plik `eurusd_production_decisions.json` bajt w bajt po osiągnięciu progu 16 MiB. Nowe manifesty trafiają do kolejnych numerowanych segmentów 16 MiB w `eurusd_production_decisions_segments/`, z indeksem SHA-256, rozmiaru i liczby rekordów. Odczyt składa oryginalny prefiks i wszystkie segmenty w ten sam logiczny ledger v1, bez utraty, przestawiania lub rekonstrukcji decyzji. Jedyny writer i istniejący atomowy commit Git pozostają; walidator porównuje referencję bazową oraz pełną historię i zabezpiecza zamknięte segmenty. W trybie exit-only wszystkie pliki dziennika muszą pozostać bajtowo niezmienione. Prywatny kodek Saxo D1 nadal ma cztery pliki. Aktualizacja kodu uruchamia istniejące reguły prospektywnej zmiany kohorty; nie resetuje historii ani uprawnień decyzji, EPE, SL/TP czy promocji. Wdrożenie i odnowienie SLA wymagają dowodu z normalnego cyklu produkcyjnego.

### EURUSD X — adaptive shadow track

`EURUSD X` należy do `TR-03`, ale nie jest Arm D eksperymentu A/B/C i nie ma authority produkcyjnego. Pełny widok znajduje się w istniejącym EUR/USD A/B/C Research Lab, gdzie X jest oznaczony czerwoną typografią.

Stały kontrakt X: MA30/60/100/200 na H1/D1/W1/M1, classic daily Pivot, Bollinger(20, 2.5σ) na H1/D1 oraz read-only BriefRooms Belief Core. Kalibracja nie może zmieniać tych parametrów. X może prospektywnie tworzyć dodatkowe techniczne challengery/anomaly setups, ale nowy setup dostaje credit dopiero od capture wykonanych po jego utworzeniu. Co godzinę w dni robocze X zbiera świeży stan, a po rozliczeniu primary 4h porównuje Championa i Challengera na wspólnej zamrożonej próbce. Pogorszenie może uruchomić rollback do ostatniego sprawdzonego setupu. Wszystkie promocje/rollbacki są wyłącznie X-local shadow.

Implementacja: `scripts/daily_eurusd_x_shadow.py`, `.github/workflows/daily-eurusd-x-shadow.yml`, `data/investments/eurusd_x_public_pl.json`, `docs/DAILY_EURUSD_X_SHADOW.md`.

### Stock Trading v2 — wewnętrzny podział

```text
Dynamic Universe
 -> Broad Discovery / Fast Scan
 -> Opportunity Frontier / Ranking
 -> Market Relationship / Trigger research (US)
      max 6 attention = max 4 trigger + 2 exploration
      max 2 targeted Deep BELIEF proxy
 -> Broad Deep Evidence Champion
 -> Research Risk Plan
 -> Fixed Notional Sizing
      GPW = 5 000 PLN / spółkę
      US  = 5 000 USD / spółkę
 -> Portfolio Opportunity Engine
      BUY / REPLACE / HOLD / CASH
 -> Experience Freeze (selected + rejected)
 -> Outcome Replay
 -> Opportunity Regret
 -> Challenger learning/evaluation
 -> Statistical promotion gate
```

Główne implementacje: `stock_trading_v2_*`, `stock_trading_component_*`, `stock_trading_portfolio.py`. Kontrakt sizingu i normalizacji historii: `docs/STOCK_TRADING_FIXED_NOTIONAL_PL.md` / `_EN.md`. Historia publiczna pokazuje nominał 5K, ułamkową quantity i P&L liczony od tej wspólnej bazy.

**Polityka execution/paper TR-04:** nowe wejścia pozostają prospektywne i tylko w sesji `REGULAR`. US zachowuje maksymalny wiek kursu wykonawczego 2 minuty. GPW, jako paper trading, dopuszcza obserwację Yahoo lub innego kwalifikowanego providera z bieżącej sesji do 20 minut i zapisuje fill jako `DELAYED_PAPER`; starszy kurs, kurs po zamknięciu sesji lub research reference price nie może otworzyć pozycji. Zmiana nie daje authority innym rynkom ani instrumentom.

**Polityka realizacji zysków TR-04:** produkcja używa `LET_WINNERS_RUN_THESIS_CONTROLLED`. `target` jest checkpointem zysku, a nie bezwarunkowym take-profit. Jeżeli checkpoint zostaje osiągnięty i thesis score nadal przekracza próg profit-runnera, pozycja pozostaje otwarta, SL/risk jest ratchetowany, a kolejny target przesuwany ponad bieżący high. Nie ma stałego limitu upside; pozycję nadal mogą zamknąć SL, invalidacja thesis albo istotny reversal momentum. Dzięki temu silny winner nie jest automatycznie ucinany przy kilku lub kilkunastu procentach zysku.

### Stock Trading v2 — branch/runtime authority

```text
main
  = production + governance + default-branch orchestration
        |
        | frozen production snapshots
        v
stock-trading-v2
  = research/evidence runtime
  = discovery / Trigger / Deep BELIEF proxy / outcomes / regret / Challengers
        |
        | exact bounded evaluated candidate
        v
main: Stock Trading Component Promotion
  = jedyny component production-promotion authority
```

Scheduled definicje workflowów są utrzymywane na `main`, ale research jobs jawnie checkoutują `stock-trading-v2`. Research branch nie może bezpośrednio pushować produkcyjnej mutacji do `main`.
Po udanym aktywnym cyklu `Stock Trading v2 Continuous Discovery` workflow wykonuje jawny dispatch `stock-trading-v2-production.yml` na `main`; liveness watchdog i harmonogram Production Champion pozostają ścieżkami recovery. Osobny trigger `workflow_run` jest celowo wyłączony, aby jeden discovery cycle nie uruchamiał dwóch produkcyjnych runów. Dispatch nie daje research branchowi authority do zapisu portfela — canonical mutation nadal wykonuje wyłącznie production bridge na `main`.

## 7. Shared Learning / Evolution Fabric

**Obecny stan:** istnieje rozproszona, rzeczywiście zaimplementowana warstwa uczenia oraz wspólny runtime governance/orchestration `BriefRooms Evolution Controller`. Controller nie zastępuje lokalnych pętli ani engine-owned writerów i nie jest monolitycznym modelem `AXIOM Evolution Kernel`.

| ID | Moduł | Odpowiedzialność | Przykładowa implementacja |
|---|---|---|---|
| `LE-01` | Experience Store | Prospektywne doświadczenia, selected/rejected/position experiences | `experience_store.py`, `experience_store_multi_source.py`, `stock_trading_v2_experience_store.py` |
| `LE-02` | Learning Ledger / Outcome Loop | Immutable decyzja/forecast przed outcome, późniejsze outcome binding | `learning_ledger.py`, `learning_outcome_loop.py`, `LEARNING_OUTCOME_LOOP_INTEGRATION.md` |
| `LE-03` | MISS / Regret | Analiza błędów także dla NIEwybranych kandydatów | `daily_stock_miss_engine.py`, `stock_trading_v2_regret_engine.py`, rejected-candidate outcome/attribution modules |
| `LE-04` | Hypothesis / Experiment Registry | Hipoteza -> eksperyment -> lesson | `lesson_hypothesis_registry.py`, `hypothesis_experiment_compiler.py`, `experiment_registry.py`, `experiment_result_lesson_loop.py` |
| `LE-05` | Replay / Counterfactual Labs | Ocena alternatyw bez przepisywania prawdziwej historii | `stock_trading_v2_outcome_replay.py`, `gpw_loco_counterfactual_replay.py`, `investments_wes_counterfactual.py`, `brace_portfolio_counterfactual_lab.py`, `counterfactual_decision_gate_diagnostics.py` |
| `LE-06` | Champion / Challenger + Statistical Gate | Porównuje przyszłościowe challengery, sample gates, OOS/holdout i kontrolowaną promocję | `stock_trading_component_champion.py`, `stock_trading_component_candidate_intake.py`, `stock_trading_component_bound_promotion.py`, `statistical_promotion_gate.py`, `statistical_promotion_gate_v2.py`; dla Stock Trading produkcyjna promocja jest main-owned |
| `LE-07` | Autonomous Policy Loop (legacy/research) | PR35/PR36 observatory, prospective calibration research i zachowany lineage historycznego actuatora | `autonomous_policy_observatory.py`, `autonomous_policy_promotion.py`, `autonomous_policy_closed_loop.py`; po Reconciliation 1.5 `automatic_materialization_enabled=false` dla Stock Trading — brak production write authority |
| `LE-08` | Engine-specific self-learning | Lokalna pętla dla BRACE, Daily Stock, EURUSD, WES itd. | `brace_portfolio_self_learning.py`, `daily_stock_self_improvement.py`, `daily_eurusd_abc_learning.py`, `gse_v2_learning_loop.py` |
| `LE-09` | Integrity / anti-hindsight | Zero retroactive live history, timestamp integrity, activation boundaries, workflow airlocks | `no_retroactive_execution.py`, `daily_stock_timestamp_integrity.py`, `promotion_learning_integrity.py`, verification scripts |
| `LE-10` | Shared Learning Loop v2 Diagnostics | Wspólne read-only primitive: ex-ante decision quality, ex-post outcome quality, near-miss/shadow, calibration/model-ablation/evidence-delta diagnostics | `scripts/learning_loop_v2.py`, `scripts/learning_loop_v2_observer.py`; challenger/observer ma zero production authority i nie przepisuje decyzji ani progów |
| `LE-11` | BriefRooms Evolution Controller | Kanoniczny lifecycle ponad fabric: `EvolutionCandidate -> PromotionGate -> ProductionVersion -> monitor -> RollbackEvent/retirement`; łączy Belief calibration, v3, Evidence Patterns, Experience Store i trading regret bez przejmowania execution authority | `scripts/briefrooms_evolution_contracts.py`, `scripts/briefrooms_evolution_controller.py`, `.github/workflows/briefrooms-evolution-controller.yml`, `docs/BRIEFROOMS_EVOLUTION_CONTROLLER_PL.md`; bounded write dla Belief overlay/v3 registry, Stock Trading wyłącznie przez main-owned Component Promotion |

### Kanoniczna pętla ewolucji

```text
Experience
 -> Outcome / Verification
 -> MISS / Regret / Attribution
 -> Hypothesis
 -> Challenger
 -> Replay / Counterfactual
 -> OOS / Holdout
 -> Shadow / Canary
 -> Statistical / Governance Gate
 -> Promotion OR Reject
 -> Champion
 -> Monitor
 -> Rollback if invariants fail
```

Nie każdy silnik implementuje dziś każdy krok w identyczny sposób. `LE-11` implementuje wspólny lifecycle i routing authority ponad tymi lokalnymi pętlami. Discovery/OOS pozostają w source modules, a produkcyjna materializacja jest wykonywana wyłącznie przez uprawnionego writera danego komponentu.

**Naprawa operacyjna LE-04 (bez authority promocji):** LAB Health może jednokrotnie w oknie minimum 2h zlecić istniejącemu writerowi `Experiment Registry` ponowne zbudowanie projekcji, wyłącznie gdy ostatni run zakończył się sukcesem, rejestr jest przeterminowany i rzeczywiste źródło ma nowszy, nadal aktualny timestamp. Brak danych, przyszły timestamp, aktywny lub nieudany run nie powodują automatycznego replay. `generated_at` rejestru jest maksymalnym czasem źródła, również WES, nie czasem uruchomienia; brak czasów oznacza `null`. Próbka, polityka, promocja i execution pozostają niezmienione. Framework lokalnego uczenia mapuje też EURUSD X na odrębną partycję `eurusd_x`, bez writeback i bez kopiowania stanu A/B/C. Kolejki walidacji PR są oddzielone od singletonów publikacji main dla Registry, LAB Health i Engine Learning; PR nie uruchamia publikacji health po swoim ukończeniu.

### TR-04 / LE-01 — przyrostowe zamrażanie dowodów discovery (2027-01-02)

Workflow Continuous Discovery nie czyta już przy każdym cyklu całej niezmiennej historii. `scripts/stock_trading_v2_incremental_evidence.py` **nie ma własnych reguł ani authority**: wybiera wejścia i wywołuje niezmienione `stock_trading_v2_admission_ledger.freeze_all`, `stock_trading_v2_exact_challenger_eval.run(freeze_cohorts_only)` oraz istniejące walidatory. `admission` podaje tylko zdarzenia bez formalnej obserwacji; `cohorts` kwalifikuje wyłącznie przez ramki bieżącego kodu produkcyjnego i polityki Championa od startu zbierających prób, podaje ich zdarzenia oraz wszystkie późniejsze ramki niezależnie od kodu, bo mogą one dowodzić, że wynik był już znany; `verify` wymaga, aby historia była bajtowo równa HEAD, i w pełni waliduje nowe rekordy. `verify` nie wykryje błędnego rekordu już obecnego w HEAD, dlatego cykle discovery poza godzinami giełd uruchamiają dodatkowo obie pełne weryfikacje historii. Błąd lub limit czasu przypisania do eksperymentów nie usuwa gotowego skanu rynku: dane są zapisywane, niepełne kohorty odrzucane, a job kończy się jawnym błędem. Rejestracje prób, ich odciski kodu, protokoły, progi wejścia i polityka ryzyka są niezmienione.

### TR-04 / LE-01..06, LE-09, LE-11 — naprawa uczenia CASH v2

Decyzje HOLD/EXIT i terminalne rozliczenia są niezmienne. Zmienny `portfolio_updated_at` trafia do odrębnych append-only obserwacji odczytu; nie zmienia źródłowej decyzji. Nowy epoch admission powstaje przed discovery; dawne admission pozostają historyczne i nie uzyskują prospektywnej eligibility. `stock_trading_v2_learning_health.py` rozdziela rzeczywisty postęp outcome, regret i ocen Challengerów od ponownego zapisu czasu raportu.

Jedyną automatycznie uczoną zmianą v2 jest `markets.<GPW|US>.minimum_cash_edge_points`: jeden rynek, jedna zmienna, krok ±1 w granicach 1..15. Nie zmienia ona hard gates, wag rankingu ani rotacji. Pełna polityka, manifest i kontekst okazji są zamrożone przed wynikiem. Rejestr prób i potwierdzenia kohort są main-owned; rodzina ma dożywotni budżet 24 testów i alpha 0,05/24. Każdy wymagany horyzont 1/2 sesji ma stałe N≥30, rozłączne epizody 168h i pojedynczy terminalny werdykt. Brak wyniku nie pozwala wymienić członka próby.

Powyższy protokół v1 pozostaje niezmienny dla istniejących prób. Nowe próby protokołu v2 zamrażają pierwszą kwalifikowaną okazję i całą przyszłą taśmę 60 sesji z wcześniej zapisanym oficjalnym kalendarzem GPW/NYSE. Dwie książki portfela są prowadzone ciągle; horyzonty 1/2 sesji dają 60/30 okien bez resetów pozycji i wymuszonych wyjść. Jedyny końcowy test używa tygodniowych przyrostów netto całego portfela i e-value dla jawnie ograniczonej warunkowej średniej, bez założenia niezależności spółek. Wynik ekonomiczny, koncentracja i obsunięcie mają osobne bramki; bootstrap blokowy jest analizą wrażliwości. Budżet 24 prób i alpha nie resetują się. Brak zamknięcia oczekiwanej sesji lub rozbieżny kalendarz daje PENDING.

Monitor odróżnia zamrożone kohorty od ocen oraz zbieranie przyszłej taśmy od ocenionych próbek. Workflow zachowuje diagnostykę także po błędzie zapisu, a zmiana istniejących niezmiennych rekordów blokuje commit. `stock_trading_sourced_metadata.py` zapisuje źródłowe obserwacje sektora i dostępnego bid/ask osobno od historii; risk view korzysta z nich prospektywnie. Brak potwierdzonego spreadu nie staje się kosztem zerowym. Dla v2 wspólne pozycje początkowe mogą być oceniane od zamrożonej wyceny początkowej, z jawnymi przyszłymi kosztami stresowymi, bez odtwarzania nieznanych kosztów historycznych. Szczegóły i dowody operacyjne: `STOCK_TRADING_STAGE2_ACCEPTANCE_PL.md`.

`stock_trading_us_sector_collector.py` uzupełnia istniejący adapter metadanych: przed pobraniem dużego skanera weryfikuje małe endpointy Nasdaq `company-profile` i `summary`, wiążąc ticker, nazwę emitenta, giełdę i zgodny sektor z oficjalnym universe. Zapisuje wyłącznie nowe obserwacje w tym samym ledgerze, z hashami obu odpowiedzi i rzeczywistym czasem odbioru. Świeże obserwacje są ponownie używane; niepowodzenie pozwala dotychczasowemu kolektorowi spróbować skanera. Ręczny workflow `Stock Trading Risk Metadata Refresh` zapisuje tylko metadane i raporty pod wspólnym lockiem writera oraz sprawdza niezmienność portfela, polityki i rejestru prób. Nie wywołuje admission ani lifecycle. Kontrakt walidacji sektorów, 25 audytowanych plików CASH i budżet prób pozostają identyczne. Szczegóły: `STOCK_TRADING_US_SECTOR_RECOVERY.md`.

`stock_trading_component_evidence.py` niezależnie odtwarza pełny dowód na przejrzanym kodzie main i main-owned natywnych danych, sprawdza kompletną chronologię okazji, wcześniejsze przyjęcie kohorty, pełny aktualny hash Championa, wynik netto i statystykę. Flaga PASS i hash nie upoważniają do promocji. Research nie dostarcza wykonywalnego kodu produkcji.

`stock_trading_v2_production_replay.py` wywołuje rzeczywisty bridge/lifecycle, uwzględnia CANARY/FULL, sloty, ratchet SL, profit-runner i jawne koszty. Natywne ramy i ograniczony watchlist służą wyłącznie obserwacji; provider potwierdza zamknięcia sesji, nie upływ 24h. Braki danych, nieznane koszty legacy i brak wymaganych danych wirtualnego re-entry pozostają PENDING. Portfolio admission kontroluje sumę straty przy SL oraz zweryfikowane sektory. Znaczne oddalenie kursu od analizy wymaga odświeżenia.

`stock_trading_component_monitor.py` zamraża kontrakt przyszłych wyników przy promocji: 30 dni, minimum 2 porównania, rollback przy DD≥5% lub końcowym pogorszeniu netto >1 pp. Jedynie uprawniony writer main może przywrócić poprzedni komponent entry i skalar CASH w nowej rewizji manifestu; historia i pozycje pozostają identyczne. Wszystkie produkcyjne ścieżki zapisu korzystają ze wspólnego locka. Szczegóły: `STOCK_TRADING_LEARNING_PERSISTENCE.md`, `STOCK_TRADING_CASH_EDGE_LEARNING.md`, `STOCK_TRADING_PORTFOLIO_EVALUATION.md`.

## 8. Content / research publication layer

| ID | Moduł | Rola | Główne elementy |
|---|---|---|---|
| `CT-01` | News pipeline | Bilingual news ingestion, quality, dedupe, summaries/publication + globalny hard cap publicznej ekspozycji 24 h | `publish_source_expansion_v3.py`, `enforce_homepage_max_age.py`, `render_live_news_static.py`, `news-live.js`, news source/quality/intelligence modules |
| `CT-02` | AI Outlook | Governed daily outlook, provider/freshness/status/metrics | `ai_outlook_engine.py` + `ai-outlook-*` workflows/data |
| `CT-03` | AI Tournament | Niezależna warstwa porównania/submission/rounds/public UI | `ai_tournament_engine.py`, intake/bootstrap/UI modules |
| `CT-04` | AXIOM Thought | Publikacja myśli/motta z guardem jakości | `axiom_thought_guard.py`, `publish_axiom_thought.py` |
| `CT-05` | Public projections / UI | Sanitized JSON/JS -> PL/EN pages | liczne `*_public_projection.py`, JS renderers, `pl/`, `en/` |
| `CT-06` | Home / editorial | Home brief, market signal, Hot X, editorial rules | home build pipelines, `briefrooms_editorial_rules.md`, content contracts |

**IN-03 / CT-05 — GSE Weekly Geopolitics Editorial (PL/EN):** odrębny publikator `scripts/gse_weekly_editorial.py` odczytuje publiczną, świeżą projekcję GSE v2 w trybie read-only, a temat wybiera wyłącznie z objętych nią rodzin scenariuszy. Niezależne i świeże materiały UN News, BBC i Guardian dostarczają fakty. Istniejący adapter Gemini generuje i recenzuje artykuł PL/EN; każdy akapit wymagający źródła ma wskazany identyfikator i kotwicę. Zdjęcie Commons wymaga dozwolonej licencji, autora i atrybucji. `.github/workflows/gse-weekly-editorial.yml` planuje niedzielną publikację, kontroluje jakość, repozytorium zapisuje wyłącznie `data/geo_weekly/`, nowe strony `pl/geo/briefing-YYYY-Www.html` oraz `en/geo/briefing-YYYY-Www.html` i wpisy biblioteki `pl/geopolityka.html`/`en/geopolitics.html`. Immutable tydzień, kontrola powtórzeń, fail-closed przy braku źródeł/zdjęcia/API, brak autorytetu forecastów/kalibracji/polityki/tradingu. Szczegóły: `docs/GSE_WEEKLY_EDITORIAL_PL.md` i `_EN.md`.

**CT-05 / TR-08 — miesięczna publikacja S&P 500 House View (research-only):** v2: scripts/publish_monthly_house_view.py utrzymuje obowiązkowe, źródłowe serie FRED i niezmieniony bilans makro 1M/6M/12M. scripts/house_view_research_v2.py tworzy deterministyczną polsko-angielską analizę z odczytów publicznych GSE (geopolityka), FSE (struktura/ryzyko), BRACE-SPX (bramka reżimu) i zamrożonego WES SPX (momentum). Żaden GSE/FSE/BRACE nie ma kierunkowego vote ani production authority; prywatny Belief Core nie jest rekonstruowany. Jawnie brak feedu EPS/forward P/E, dopuszczona tylko kuratela źródłowa. Każdy miesiąc ma zamrożony raport, source IDs, SHA-256 lokalnych projekcji, daty i statusy świeżości. scripts/house-view-monthly.js renderuje cały bieżący House View, zachowując październikowy artykuł w rozwijanym archiwum. Workflow .github/workflows/house-view-monthly.yml zapisuje wyłącznie house_view_monthly_current.json i house_view_monthly_archive/YYYY-MM.json; brak jakiegokolwiek trade/Belief/policy/engine writeback, samopromocji i automatycznej zmiany metody. Kontrakt i ograniczenia: docs/HOUSE_VIEW_MONTHLY_PL.md oraz _EN.md. **Warstwa redakcyjna v2.1:** na podstawie zamrożonych inputs/views i kwalifikowanych flag ryzyka formułuje kierunkową tezę o S&P 500, wpływ stóp na P/E, konsekwencje braków EPS, scenariusze i warunki odwrócenia tezy. Nie interpretuje raportów technicznych jako sygnałów transakcyjnych. Frontend renderuje bieżący immutable snapshot z aktualną, jawnie wersjonowaną interpretacją językową (bez backfillu lub zmiany historycznego JSON); surowe statusy i scoring są przeniesione do rozwijanej sekcji metodologicznej. Nie powstaje nowy silnik decyzji, source adapter, źródło authority ani writer. **Synchronizacja homepage CT-05 (v2.2, read-only):** nowa projekcja tekstowa `scripts/house-view-home-summary.js` bazuje tylko na kanonicznym `data/investments/house_view_monthly_current.json` i prezentuje w `scripts/home-lab.js`/`pl/index.html`/`en/index.html` aktualną krótką tezę 1M, wyniki 6M/12M, uzasadnienie momentum/UST 10Y/core PCE i rzeczywistą datę as_of. Stary parser `.lv-snapshot` nie jest źródłem bieżącej tezy. Klient odrzuca nieprawidłowy/przyszły raport, po 45 dniach oznacza go archiwalnym; do jednego korzenia home-lab jest podpięty jeden renderer. `scripts/sync_home_lab.py` wymusza unikalność loadera; `tests/test_house_view_home_card.cjs` weryfikuje rollover miesiąca. Publikator nie zyskuje nowych uprawnień ani writerów. **Kalendarz publikacji od 2026-12-01:** `house-view-monthly.yml` uruchamia miesięczny research 1. dnia miesiąca o 09:17 UTC (PL zimą 10:17, latem 11:17), bez ponownych prób 8./10./12.; `push` obejmujący wyłącznie workflow umożliwia pierwszodniowe uruchomienie przy wdrożeniu, ale nie może publikować po 1. dniu w Europe/Warsaw. Ręczne `workflow_dispatch` nadal dostępne. Data raportu pochodzi z Europe/Warsaw, archiwum danego miesiąca jest immutable, FRED/provenance fail-closed, a publikacja pisze tylko dane House View. `current` zasila Long View i homepage; brak mutation trading/GSE/FSE/BRACE/WES. **CT-05 korekta czasu zamknięcia rynku (2026-12-01, v2.3):** do punktacji 1M i głównej narracji dochodzi *indeks kasowy* S&P 500 z nowej obowiązkowej serii FRED `SP500`, 21 datowanych zamknięć (20 sesji), z bramką wieku ostatniego zamknięcia <=5 dni; WES `ret20_pct` jest osobnym historycznym kontekstem futures, nie current spot ani timestampem ceny. Błędny snapshot grudniowy pozostaje immutable w `house_view_monthly_archive/2026-12.json`; korekta `house_view_monthly_corrections/2026-12-r1.json` i bieżący pointer są jawnie powiązane z Git blob historii. Widoki PL/EN i homepage eksponują to źródło, daty i korektę. Nie ma zmiany modelu TR-05, pozycji, risk policy ani uprawnień tradingowych. Przyszły miesięczny publisher zachowuje jedyny writer w tym samym zakresie danych House View.

Warstwa publikacyjna **nie może stać się ukrytym źródłem authority dla silnika decyzyjnego**. Publiczny renderer pokazuje stan; nie powinien tworzyć lub retroaktywnie zmieniać decyzji ekonomicznej.

### CT-01 — twardy invariant świeżości publicznych wiadomości

**CT-01 / IN-01 — News Editorial Guardian (Autonomiczny nadzór BRs):** `scripts/news_editorial_guard.py` kontroluje zakwalifikowane materiały PL/EN przed rankingiem (w tym last-good/carry), sekcje po selekcji oraz połączoną homepage i rezerwę. Rozpoznaje ten sam URL/kanoniczne zdarzenie, znane ramy faktów, silnie zakotwiczone parafrazy oraz zapowiedź wywiadu zastąpioną rzeczywistą wypowiedzią (gość, program, kolejność publikacji, okno czasu, cytat/atrybucja). Potwierdzone duplikaty są usuwane przez istniejący publikator; niedobór kart nie zatrzymuje wydania. Cogodzinny `validate_live_news_health.py` niezależnie sprawdza gotowe feedy i zapisuje uzasadnione znaleziska wraz z markerem publikacji w istniejącym raporcie zdrowia. Istniejący audit/recovery pozostaje właścicielem alarmów i ponownych uruchomień. Brak samodzielnego zapisu newsów, zmiany źródeł/dat, uprawnień tradingu lub automatycznego promowania reguł. Cel: jeden realny materiał na zdarzenie, nie jeden materiał na osobę. Testy: `tests/test_news_editorial_guard.py`; szczegóły `docs/NEWS_EDITORIAL_GUARDIAN.md`. `.codex/agents/news_editorial_guard.toml` definiuje odrębnego recenzenta Engineering Harness (read-only, nie jest harmonogramem runtime).

**Pilne wiadomości — odrębna ścieżka co 15 minut:** `.github/workflows/publish-urgent-news.yml` uruchamia `scripts/publish_urgent_news.py` o minutach UTC 02/17/32/47. Pobiera tylko wskazane RSS PL/EN; stosuje redakcyjny filtr jakości, wymóg źródłowego czasu (nie starszego niż 75 minut), klasyfikację rzeczywistych wydarzeń i istniejące source lineage / Event Intelligence v4 / Claim Intelligence. Do publikacji potrzeba źródła pierwotnego instytucjonalnego albo co najmniej dwóch niezależnych ścieżek Evidence. Wyniki trafiają wyłącznie do `data/news/urgent.json` oraz ledgeru `data/news/urgent_state.json`. `scripts/urgent-news-live.js` pokazuje maksymalnie 3 pilne karty w osobnym pasie PL/EN, odpytywanym co 3 minuty, ważnym przy aktualnym heartbeat (do 45 min) i ekspozycji maksymalnie 90 min. Pas nie nadpisuje sekcji 6–15, homepage 12 kart, kanonicznego godzinowego publikatora ani Belief/trading. Brak zweryfikowanych zdarzeń daje pusty pas (fail-closed). Cron GitHub Actions to próba harmonogramowa, nie gwarantowany 15-minutowy SLA.



**Wspólny kontrakt liczby kart w sekcjach PL i EN:** `scripts/news_section_limits.py` definiuje minimum redakcyjne **6** i twarde maksimum **15** kart na każdy dział aktualności. Generator, filtrowanie, publiczny guard, watchdog i produkcyjny weryfikator współdzielą te wartości; niedobór jest raportowany jako `underfilled/degraded` (bez dopisywania starych lub niesprawdzonych treści), maksimum jest egzekwowane. Oddzielne limity: **12** kart homepage oraz różnorodność źródeł.



Każda karta wiadomości widoczna publicznie — zarówno w sekcjach `/pl/aktualnosci` / `/en/news`, jak i na homepage oraz w rezerwie homepage — podlega jednemu współdzielonemu zegarowi ekspozycji. Maksymalny czas publicznego wyświetlania wynosi **24 godziny**. Dodatkowo źródłowy `published_at` nie może być starszy niż 24 godziny. Kanoniczne pola to `news_first_seen_at` oraz `news_expires_at`; starsze pola homepage pozostają wyłącznie kompatybilnością. Po przekroczeniu limitu materiał jest usuwany, a nie utrzymywany w celu zachowania liczby kart. **Freshness > fullness**: underfill sekcji/homepage jest dozwolony, stale backfill jest zabroniony. Guard działa serwerowo przed statycznym renderem oraz ponownie w `news-live.js`, aby awaria kolejnego odświeżenia nie utrzymywała przeterminowanej wiadomości w przeglądarce.

## 9. Runtime / automation layer

**BAES — zintegrowany pilotaż inżynieryjny:** PR #1132 obejmuje Harness (#1128), Guardian (#1129), Self-Healing, Persistent Orchestrator (#1133) i Release Coordinator (#1137). Jeden DAG i trwała kolejka SQLite dla nadzorowanego pilotażu profili agentów; runtime newsroomu tworzy ograniczone PR, a odrębny release lane sprawdza bramki. Pilotaż Codex nie jest dowodem zatwierdzenia ani aktywacji. Szczegóły i otwarte bramki: `docs/BRs_BAES_INTEGRATION.md`.

**BRs Release Coordinator (CT-01 / IN-01):** `scripts/brs_release_coordinator.py`, `.github/workflows/brs-release-coordinator.yml`. Odrębna ścieżka weryfikacji gotowości PR i obserwacji main; żadna polityka nie scala własnego bootstrapu #1132. Automatyczny merge napraw zablokowany do weryfikacji zaufanego dowodu red/green dla dokładnych base/head. Wymaga aktualnego CI, niezależnych recenzji i ochrony GitHub. Bez force push, zapisu na main, danych, policy/trading i promocji. Szczegóły: `docs/BRs_RELEASE_COORDINATOR.md`.

`GitHub Actions` jest istotną częścią runtime BriefRooms. Workflowy obejmują m.in.:

- Belief Core / Epistemic / causal graph / calibration,
- BRACE entity + portfolio,
- legacy GPW/US Daily compatibility i settlement,
- Daily EUR/USD,
- Stock Trading v2 discovery/learning/validation/production,
- Weekly/WES,
- GSE,
- Autonomous Policy Observatory/Promotion/Closed Loop,
- Learning Outcome Loop,
- BriefRooms Evolution Controller,
- AI Outlook,
- AI Tournament,
- AXIOM Thought,
- publication, freshness guardians i automation health.

**Shadow Engines Observatory (`scripts/build_shadow_engines_public.py`, `.github/workflows/shadow-engines-observatory.yml`) jest statusem/read-only observatory.** Może czytać workflow statusy i publikować sanitizowany `shadow_engines_public.json`, ale nie może uruchamiać WES/Weekly execution, zmieniać pozycji, risk state ani innego engine-owned lifecycle. Brak wpisu w registry i niedostępny pojedynczy workflow są widocznie raportowane, lecz nie blokują publikacji pozostałych statusów. `scripts/publish_shadow_snapshot.py` publikuje wyłącznie plik `data/investments/shadow_engines_public.json` przez atomową aktualizację SHA z ochroną przed zastąpieniem nowszego raportu starszym. Niezależny logicznie workflow `.github/workflows/shadow-engines-watchdog.yml` co 5 minut czyta ten plik z `main` oraz historię GitHub Actions; po 20 minutach braku świeżej publikacji utrzymuje deduplikowane zgłoszenie GitHub Issue i zamyka je po odzyskaniu świeżości. Watchdog ma `contents: read`, `actions: read`, `issues: write`; nie ma prawa do wykonania transakcji ani modyfikowania stanów silników. Ponieważ oba workflow korzystają z GitHub Actions, nie jest to niezależny od GitHub zewnętrzny monitoring dostępności całej platformy.

**P2 source-slot recovery (`EP-05`, `EP-06`, `LE-06`, `LE-09`)**: niezależny read-only watchdog może wyłącznie zlecić istniejącemu collectorowi Belief zebranie bieżącego, niezapisanego slotu NYSE od planowanej godziny +2 min do końca oryginalnej fazy minus 2 min. Dla regularnego zamknięcia próby przypadają na 16:02/07/12/17 NY; alarm nadal dojrzewa po +55 min. Trwający/oczekujący collector blokuje duplikację, a zakończona próba z tej samej fazy ma 5-minutowy cooldown; starszy heartbeat nie blokuje nowego slotu. Monitor sprawdza także nieudane zakończenia workflow. Dodatkowe harmonogramy 20/21 UTC pokrywają EDT/EST, ale GitHub Actions nie gwarantuje twardego SLA. Jedynym writerem source/forecast pozostaje istniejący collector z własnymi gate'ami i lockiem. Historyczne luki pozostają `FAIL`; brak backdating, nadpisywania receipt, promotion, Belief writeback lub execution authority. Szczegóły: `docs/P2_SHADOW_WATCHDOG_P21.md`.

**CT-01 / IN-01 — Engineering Harness Self-Healing Runtime (pilotaż):** `scripts/brs_self_healing.py` rozszerza `brs_engineering_loop.py` o wykonawczy cykl DETECT → DIAGNOSE → REPAIR → VERIFY → LEARN. Workflow `brs-self-healing.yml` na main co godzinę bada regresje i zgodne z markerem znaleziska Guardian; istniejący adapter Gemini proponuje ograniczone zmiany tylko w czterech modułach deduplikacji i nowy test. Izolowany kontener wymaga nieudanej asercji przed poprawką oraz PASS zestawu po poprawce; osobny writer sprawdza zakres, bazę i dokładny zweryfikowany SHA commita, tworzy wyłącznie PR naprawczy lub deduplikowane zgłoszenie po maks. dwóch próbach. Brak automatycznej promocji, deploymentu, uprawnień do danych, tradingu i main. Wymaga PR #1128/#1129, konfiguracji sekretów i niezależnej recenzji; szczegóły `docs/BRs_SELF_HEALING_RUNTIME.md`.

**BAES — most recenzji wykonawczej:** istniejący Dispatcher i DAG SQLite wykonują osobne wywołania Gemini Audit/Architect dla dokładnego SHA ograniczonego PR newsroomu. Read-only job Release Coordinator na main dostarcza raport związany z head/base i ID bieżącego uruchomienia; writer odrzuca brak/stare dowody. Nie jest to zatwierdzenie ludzkie, a bramki native GitHub pozostają. Bez produkcyjnego uruchomienia nie ma dowodu działania.

**BAES / LE-04 — pilotaż naprawy uczenia:** istniejący runtime BAES, `scripts/brs_learning_repair_pilot.py`, opcjonalna projekcja episode_count A/B/C; niezmienny test syntetyczny red/green, izolacja bez sieci, maks. dwie próby, tylko artefakt z tożsamością blobu. Brak PR/merge, zmiany danych, polityki, promocji i egzekucji. Writer newsroomu domyślnie wyłączony i wymaga dedykowanego zwykłego aktora oraz ochrony main. Szczegóły: `docs/BRs_BAES_INTEGRATION.md`. Kontroler testuje zamrożoną dobrą fixture niezależnie od awarii kodu, ogranicza AST do czystego odczytu episode_count i wymaga dokładnego inwentarza testów bez skip. Osobny read-only job `verify-learning-repair` (`scripts/brs_learning_repair_verifier.py`) bez sekretów ponawia RED/GREEN po odtworzeniu czterech plików z exact main SHA, weryfikuje manifest/blob/run/attempt i tryb. Jawny ręczny `learning_rehearsal=true` wprowadza błąd wyłącznie do kopii syntetycznej; nie jest to incydent produkcyjny. `BR_NEWS_SELF_HEAL_PROPOSE_ENABLED` rozdziela aktywację newsroomu od LE-04. Dowód niezależnego replay nie jest zgodą na wydanie.

**Tryb solo-ai-v1 (domyślnie wyłączony):** wyłącznie ograniczone PR naprawcze newsroomu po niezależnie sprawdzonym bootstrapie; dwa odrębne wywołania recenzji AI, dokładny SHA, CI i aktywne natywne reguły PR/status checks. Brak prawa do obejścia istniejących wymaganych zatwierdzeń. Wymaga jawnej konfiguracji właściciela i bezpiecznej ochrony kodu z zachowaniem bieżących writerów danych.

### State boundaries

1. **Public repo state** — tylko dane przeznaczone do wersjonowania/publicznej projekcji.
2. **Private GitHub Actions artifacts** — m.in. surowa/cumulative learning history i shadow state tam, gdzie dokumentacja tego wymaga.
3. **Append-only / hash-chained ledgers** — tam, gdzie integralność historii jest częścią kontraktu.
4. **Cache** — nie jest authority dla historii decyzji.
5. **Public projection** — sanitized derivative, nigdy pierwotny ledger decyzji.

Przykłady prywatnego durable state: Learning Outcome Loop oraz GSE/Belief shadow artifacts. Portfolio10K/BRACE posiada jawnie opisane pliki registry, shadow log, promotion history i paper portfolio.

## 10. Nienaruszalne invarianty systemowe

1. **NO RETROACTIVE LIVE HISTORY.** Trade/forecast/decision może być uznany za rzeczywisty tylko wtedy, gdy został zamrożony prospektywnie przed outcome. Replay po fakcie jest `SIMULATED/COUNTERFACTUAL`, nigdy `LIVE/EXECUTED`.
2. **Point-in-time lineage.** `observed_at <= received_at <= created_at <= decision_at` w obowiązującym kanonicznym path, z tylko jawnie zdefiniowaną tolerancją clock skew.
3. **Frozen means immutable.** Frozen forecast, admission, closed trade history i immutable decision event nie mogą być przepisywane po poznaniu wyniku.
4. **Missing != neutral.** Brak danych nie staje się `0`, neutralnym evidence ani syntetycznym quote.
5. **Source engine owns the decision.** Adapter, DecisionEnvelope, renderer i Learning Ledger nie przejmują authority silnika źródłowego.
6. **Risk remains per-engine.** Wspólny kontrakt nie homogenizuje limitów GPW, US, EURUSD, WES, BRACE itd.
7. **Belief influence is gated.** Sam fakt istnienia Belief Core nie daje mu prawa zmienić decyzji konkretnego engine. `TR-03` v1.9 ma jawny produkcyjny gate `Belief Core -> EpistemicState -> CF-07 DAILY_EURUSD -> NATIVE`, przy czym Belief/CF-07 pozostają read-only i nie mają execution authority.
8. **No silent auto-tuning.** Belief calibration może rekomendować; zmiana produkcyjnej polityki wymaga jawnej pętli challenger/promotion odpowiedniej dla danego modułu. W `TR-03` v1.9 legacy Contextual Entry Policy v1.8 jest po migracji wyłącznie SHADOW i nie ma production timing/direction authority.
9. **No hindsight learning.** Outcome może być związany z decyzją/forecastem tylko, jeśli upstream event istniał przed poznaniem outcome zgodnie z activation boundary.
10. **Selected AND rejected matter.** Tam, gdzie wspiera to engine, odrzucone kandydaty są zamrażane i analizowane pod kątem MISS/opportunity regret.
11. **Production vs shadow is explicit.** Shadow output nie może być prezentowany jako historycznie wykonana transakcja produkcyjna.
12. **PL/EN architecture sync.** Zmiana architektury aktualizuje obie wersje mapy i wymaganą dokumentację.
13. **Stock Trading fixed notional + normalized history.** Każda nowa pozycja `TR-04` ma stały nominalny rozmiar 5 000 PLN (GPW) albo 5 000 USD (US), zapisany przez `FIXED_NOTIONAL_V1`. Zamknięta historia — także legacy — jest porównywana przez jawne derived analytics `FIXED_NOTIONAL_HISTORY_V1`, gdzie `history_normalized_quantity = 5000 / entry`. Ceny, timestampy i execution facts pozostają immutable.
14. **Architecture bootstrap before architecture work.** AI/agent rozpoczyna zmianę od `AGENTS.md` i kanonicznej mapy, a nie od pamięci rozmowy ani izolowanego wyszukiwania kodu.
15. **Main owns Stock Trading production; research branch owns research only.** `stock-trading-v2` może tworzyć evidence, Trigger state i Challengerów, ale nie może bezpośrednio mutować produkcyjnego `main`.
16. **Single Stock Trading promotion writer.** Produkcyjna promocja komponentu Stock Trading przechodzi wyłącznie przez main-owned `Stock Trading Component Promotion`; legacy Autonomous Policy Loop ma `automatic_materialization_enabled=false`.
17. **Trigger attention is research authority, not trade authority.** `IN-08` może alokować max 6 miejsc uwagi i max 2 targeted Deep BELIEF proxy, ale nie może otwierać pozycji, pisać policy ani promować się do produkcji.
18. **Frozen Weekly risk must be recoverable.** Dla `TR-05` SL/TP są zamrożone przed outcome, monitorowane co 5 minut 24/7 i ponownie skanowane od momentu aktywacji risk planu. Opóźnienie schedulera nie może zgubić przejściowego dotknięcia progu; brak danych oznacza retry/fail-closed, nigdy domniemanie `no hit`.
19. **WES 1.1 Directional Admission jest obowiązkowy dla każdego nowego wejścia.** Forecast, ranking badawczy ani wynik Challengera nie są autoryzacją wykonania. Wejście wymaga execution-authorized metody Champion-pool, ważnej autoryzacji dokładnego kierunku/metody i minimum dwóch niezależnych kierunkowych potwierdzeń; kandydat przeciwny do zgodnych Daily+Weekly jest blokowany.
20. **Nazwa metody nigdy nie rozstrzyga kierunku rynku.** W `TR-05` remis lub near-tie przeciwnych execution candidates przechodzi do `NO_TRADE`; `inverse_v2` pozostaje Challenger/Shadow do jawnej, kontrolowanej promocji.
21. **WES 1.3.1 Adaptive Entry Plan jest obowiązkowy.** Directional Admission autoryzuje tezę LONG/SHORT, ale nie natychmiastowy fill. Przed każdym nowym wejściem WES zamraża target ceny z wykorzystaniem ceny referencyjnej z chwili decyzji, ATR14, EMA20, ret5/ret20, pozycji w 55-dniowym zakresie oraz stanu po stop-lossie. Executor może wykonać świeży MARKET na zakończonej świecy 5m po pozytywnym scoringu albo zamrożony price-improving BUY LIMIT / SELL LIMIT po dotknięciu przez świecę 5m. Aktywny target LIMIT nie może być przesuwany za rynkiem; ta sama teza może jedynie przedłużyć czas planu albo awansować jednokierunkowo LIMIT → MARKET. Absolute-strength bypass dotyczy tylko `delta`, nie omija Directional Admission ani EPE.
22. **Zmiana scoped do instrumentu nie może mutować innych instrumentów.** Dla `TR-05` push kodu/UI/testu/dokumentacji jest validation-only. Produkcyjny/paper state pozycji może być zmieniany wyłącznie przez harmonogram, jawny manual dispatch lub kontrolowany workflow-run execution path. Zmiana feedu/ceny S&P nie może jako side effect przeliczać BTC ani EUR/USD.
23. **Stały core EURUSD X jest niezmienny.** W `TR-03` kalibracja X nie może zmieniać MA30/60/100/200, H1/D1/W1/M1, classic daily Pivot ani Bollinger(20, 2.5σ) H1/D1. Champion/Challenger, anomaly discovery i rollback są wyłącznie X-local shadow i nie mają production/A-B-C/Belief writeback.
24. **Evolution Controller nie przejmuje authority source engine.** `LE-11` może normalizować lifecycle, oceniać prospective/OOS, materializować wyłącznie jawnie bounded Belief overlay/v3 registry i delegować akcje. Nie może wykonywać trade, zmieniać sizingu/risk limitów ani bezpośrednio mutować Stock Trading production.
25. **Promotion wymaga prospective boundary i segment safety.** Dane discovery sprzed `activation_boundary` nie mogą być formalnym OOS promotion evidence; centralny gate musi również blokować materialną degradację chronionych slice, nawet gdy agregat się poprawia.
26. **EURUSD v1.9 podejmuje kierunek po warstwie epistemicznej.** `TR-03` nie może tworzyć produkcyjnego LONG/SHORT przed `Belief Core -> EpistemicState -> CF-07 DAILY_EURUSD`. Legacy Contextual Entry Policy pozostaje SHADOW do czasu nowej prospektywnej promocji pod semantyką v1.9; FSE nie ma w tym okresie pośredniego production timing influence.

## 11. Authority map — kto czego NIE może robić

```text
Adapter              -> może tłumaczyć/oceniać dane; NIE handluje
Belief Core           -> może utrzymywać beliefs/forecasts; NIE wykonuje trade
Epistemic Bridge      -> może dostarczyć state; NIE przejmuje decyzji bez gate
DecisionEnvelope      -> zapisuje lineage; NIE rankuje i NIE wybiera instrumentu
RiskPolicy Contract   -> standaryzuje assessment; NIE narzuca jednego globalnego limitu
Learning Ledger       -> obserwuje/freeze/outcome; NIE przepisuje source state
Replay/Counterfactual -> symuluje alternatywę; NIE tworzy historycznej transakcji
LLM                   -> może interpretować/proponować; NIE może samodzielnie promować tam,
                         gdzie governance wymaga deterministic/statistical gate
Research branch       -> może generować evidence/challengers; NIE mutuje bezpośrednio produkcyjnego main
Public UI             -> renderuje stan; NIE jest źródłem decyzji
```

## 12. Status ważniejszych subsystemów na snapshot 1.5

- **Belief Core v2:** engineering-complete dla shadow data collection; decision-independent.
- **Evidence adapters:** rzeczywista modularna warstwa; podstawowe market/technical/liquidity/regime adapters są deterministyczne.
- **GSE:** v1 pozostaje fundamentem forecasting; aktywny hourly research/learning runtime to **GSE v2**, nadal bez execution authority.
- **Legacy Daily GPW / US:** nie są już aktywnymi produktami stock-tradingowymi; pozostają śledzalne jako deprecated migration/research/settlement paths.
- **Daily EUR/USD:** runtime v1.9 jest produkcyjnym `BELIEF_FIRST`: adaptery budują Observation/Evidence, Belief Core utrzymuje beliefs, EpistemicState + CF-07 `DAILY_EURUSD` dostarczają bounded read-only projection, a dopiero NATIVE v1.9 emituje finalne `LONG/SHORT/FLAT`. Legacy Contextual Entry Policy, FSE, A/B/C i EURUSD X pozostają bez production direction/timing authority.
- **Stock Trading v2:** **aktywny production Champion w fazie FULL** dla GPW i US. `main` jest production/governance authority, `stock-trading-v2` jest research/evidence runtime; v1 pozostaje Challenger/rollback lineage.
- **Weekly/WES:** experimental governed paper layer; aktualny policy v5.6.x, `NO_TRADE` aktywne, pozycja nie jest obowiązkowa.
- **Portfolio 10K:** zachowany baseline/champion.
- **BRACE Portfolio:** autoryzowany **PROBATIONARY_CONTROL**, paper-only; udokumentowany **FALLBACK_BASELINE** oznacza brak sterowania BRACE i bazę jako champion. Walidator wymaga spójnej rejestracji przejścia, niezmiennej bazy i autoryzacji paper-only; nie reaktywuje kontrolera.
- **Market Relationship / Trigger:** aktywny US research/shadow runtime w `stock-trading-v2`, prospective 1/3/5/20 learning, bez production authority.
- **Belief ARIS Research:** aktywny read-only `research_shadow`; reprezentacje + ARIS-PATTERN-1 na frozen forecast/outcome, `ASSOCIATION_ONLY`, bez Belief/causal/decision writeback.
- **Shared Learning Loop v2:** aktywne read-only diagnostics; zero production authority.
- **Shared learning fabric:** istnieje i jest aktywnie rozwijany; `LE-11 BriefRooms Evolution Controller` jest wspólnym runtime lifecycle/governance nad fabric. Nie jest jednym modelem decyzyjnym ani `AXIOM Evolution Kernel`.

## 13. Warstwa ponad Evolution Controller

### `FUT-01` — AXIOM Meta-Exploration

Status: **dalszy kierunek architektoniczny ponad wdrożonym `LE-11`; nie jest production authority**.

`LE-11` realizuje już wspólny lifecycle, promotion routing, monitoring, rollback i retirement. `FUT-01` dotyczy przyszłego wyboru, **który** moduł warto eksplorować jako następny na podstawie expected improvement, a nie ponownego budowania lifecycle:

```text
Experience Graph / Learning Fabric
 -> Regret & failure attribution
 -> wybór modułu o największym expected improvement
 -> bounded Challenger Factory dla tego modułu
 -> Replay / Holdout / Shadow
 -> component-level Promotion Gate
 -> Composite Champion
```

Potencjalne moduły ewolucji: adaptery, evidence assessment, belief update/calibration, candidate discovery, ranking, entry, risk, exit, portfolio, event intelligence. Każdy moduł musi mieć lokalną metrykę jakości oraz end-to-end metrykę wpływu na system.

## 14. Jak AXIOM i inni agenci mają korzystać z mapy

Każda nowa sesja lub agent pracujący nad architekturą BriefRooms zaczyna od repozytoryjnego `AGENTS.md`. Następnie:

1. Otwiera tę kanoniczną mapę przed projektowaniem zmiany.
2. Identyfikuje dotknięte `module_id`.
3. Otwiera wskazane dokumenty szczegółowe zamiast rekonstruować architekturę z pamięci rozmowy.
4. Sprawdza rzeczywisty kod runtime, readers/writers, workflowy, state i testy oraz wyszukuje istniejące/nakładające się możliwości.
5. Określa impact surface: kontrakty, authority, state ownership, upstream/downstream, migrację, rollback i wymagane testy.
6. Przy zmianie architektury aktualizuje odpowiednie sekcje mapy PL+EN w tym samym PR.
7. Nowy subsystem powstaje dopiero po wykazaniu braku równoważnej funkcji; dostaje stabilny `module_id` oraz responsibility, authority, inputs, outputs, state, learning mode, safety invariants i code/docs.

## 15. Dokumenty źródłowe mapy

Najważniejsze dokumenty szczegółowe użyte do budowy i utrzymania aktualnej mapy:

- `AGENTS.md`
- `scripts/validate_architecture_bootstrap.py`
- `ARCHITECTURE_DOCUMENTATION_POLICY_EN.md` / `_PL.md`
- `ARCHITECTURE_RECONCILIATION_1_5_PL.md` / `_EN.md`
- `scripts/validate_architecture_reconciliation.py`
- `BELIEF_CORE.md`
- `BELIEF_ARIS_SHADOW.md`
- `BELIEF_ARIS_PATTERN.md`
- `BELIEF_EVIDENCE_ADAPTERS.md`
- `BELIEF_EPISTEMIC_STATE.md`
- `BELIEF_EPISTEMIC_CAUSAL_GRAPH.md`
- `CANONICAL_INSTRUMENT_REGISTRY.md`
- `CANONICAL_MARKET_SNAPSHOT.md`
- `CANONICAL_DECISION_ENVELOPE.md`
- `DAILY_TRADING_ARCHITECTURE.md`\n- `DAILY_EURUSD_X_SHADOW.md`
- `stock-trading-v2-architecture.md`
- `stock-trading-v2-production-promotion.md`
- `STOCK_TRADING_FIXED_NOTIONAL_PL.md` / `_EN.md`
- `LEARNING_OUTCOME_LOOP_INTEGRATION.md`
- `CHAMPION_CHALLENGER_STATISTICAL_GATE_V1.md`
- `AUTONOMOUS_POLICY_OBSERVATORY_V1.md`
- `AUTONOMOUS_POLICY_PROMOTION_V1.md`
- `BRACE_SELF_LEARNING.md`
- `BRACE_PORTFOLIO_ENGINE.md`
- `GEOPOLITICAL_SCENARIO_ENGINE.md`
- `GSE_V2_ADVANCED_LEARNING_LOOP.md`
- `WES_HISTORICAL_MEMORY.md`
- `WES_COUNTERFACTUAL_INCREMENTAL_ALPHA.md`
- `weekly_trading_methodology_v4.md`
- `ai-outlook-engine-v1.md`
- `ai-tournament-methodology-v1.md`
- `BRIEFROOMS_CHANGE_RULES.md`
- `HOUSE_VIEW_MONTHLY_PL.md` / `HOUSE_VIEW_MONTHLY_EN.md`

## 16. Migration record — Stock Trading consolidation

- 2026-09-18: aktywna architektura stock trading została skonsolidowana pod `TR-04 Stock Trading v2`.
- `TR-01 Daily GPW` i `TR-02 Daily US` zachowują stabilne ID wyłącznie dla traceability i są oznaczone `DEPRECATED AS PRODUCT / REPLACED_BY TR-04`.
- Nie usuwamy ich kodu ani historycznych ledgerów w ramach tej zmiany, ponieważ część ścieżek nadal pełni funkcje research, settlement, compatibility lub rollback lineage. Ich output nie może być traktowany jako production admission do portfela v2.
- Produkcyjny authority określa `data/investments/stock_trading_policy.json`: `champion_engine=v2`, `challenger_engine=v1`, `legacy_candidate_admission_enabled=false`.
- 2026-09-19: Architecture Reconciliation 1.5 rozdzieliło authority: `main` = production/governance/orchestration, `stock-trading-v2` = research/evidence runtime.
- Trigger/Relationship + targeted Deep BELIEF proxy zostały podłączone do default-branch schedulerów bez nadania im production decision authority.
- Bezpośredni research-branch auto-promoter został usunięty; Stock Trading Component Promotion na `main` jest jedynym production-promotion authority.
- Legacy Autonomous Policy Closed Loop zachowuje research lineage, ale stockowe `automatic_materialization_enabled=false`.
- 2026-09-21: `TR-05` otrzymał kanoniczny 5-minutowy, 24/7 risk safety path. Stary lifecycle deleguje do tego samego monitora; dla BTC primary execution evidence to Coinbase, a opóźniony run odzyskuje historyczne dotknięcie zamrożonego SL/TP z 5-minutowych danych zamiast polegać na bieżącym ticku.
- 2026-09-21: WES 1.1 usunął arbitralny tie-break po `method_id`, wprowadził Directional Admission dla wszystkich wejść oraz rozdzielił Champion execution authority od Challenger/Shadow research; `inverse_v2` nie może otworzyć pozycji bez jawnej promocji.
- 2026-10-10: zewnętrzny eksperyment **DeepBook Predict Shadow** został wycofany z aktywnej architektury (`DECOMMISSION ACTIVE / RETAIN RESEARCH EVIDENCE`). Usunięto automatyczny cron/push collection, wpis aktywnego Shadow Engine oraz dedykowane zależności `@mysten/deepbook-v3` / `@mysten/sui`. `data/investments/deepbook_predict_shadow.json` pozostaje zamrożonym artefaktem audytowym z historycznym wynikiem `n=37`; brak frontend, Belief Core, execution i promotion authority. Workflow o tej nazwie jest wyłącznie ręcznym verifierem archiwalnego evidence i nie pobiera live DeepBook.

---

**Maintenance invariant:** ten plik i `ARCHITECTURE_MAP_EN.md` są jednym logicznym artefaktem. Nie wolno aktualizować tylko jednej wersji.
- 2026-09-21: WES 1.3.1 rozdzielił kierunek od ceny wejścia. Każdy nowy trade wymaga zamrożonego price-aware Entry Price Plan, a executor nie ma prawa brać pierwszej dostępnej ceny rynkowej.
- 2026-09-29: WES domknął boundary expiry dla Entry Price Plan: przed odświeżeniem planu rozlicza niedawne dotknięcie poprzedniego zamrożonego targetu w globalnym oknie `NO RETROACTIVE EXECUTION`; `Weekly Engine Star` zachowuje primary trigger po 5-minutowym risk watch i dostał niezależny fallback co 15 minut.

- 2026-09-21: Push zmian Weekly/WES/Risk jest validation-only; wykonanie pozycji zostało odseparowane od zmian UI, feedów, testów i dokumentacji. Wprowadzono instrument-scoped change isolation.


## 13. Powiadomienia tradingowe

| ID | Moduł | Rola | Implementacja / authority |
|---|---|---|---|
| `NT-01` | Trading Notifications | Read-only projekcja zmian stanu pozycji do eventów OPEN/CLOSE, preferencji per urządzenie i background Web Push | `scripts/build_trading_notification_events.py`, `scripts/trading-notifications.js`, `br-trading-sw.js`, `workers/trading-push/*`, `data/notifications/*`, `docs/TRADING_NOTIFICATIONS_PL.md` / `_EN.md`; **zero execution/decision/risk authority** |

`NT-01` czyta wyłącznie już zapisane stany `TR-03`, `TR-04` i `TR-05`. Nie może wywoływać lifecycle, tworzyć filli, modyfikować pozycji ani wpływać na modele. Produkcyjna ścieżka Web Push jest commit-bound dla **wszystkich kanałów**: Daily EUR/USD, Weekly EUR/USD, Weekly BTC/USD, Weekly S&P 500 futures oraz Stock Trading GPW/USA. Każdy kanoniczny writer po udanym zapisie przekazuje przez wspólny `scripts/sync_trading_push_commit.sh` do `/sync-trading` wyłącznie dokładne SHA commita i kanał. Worker dopuszcza aktualny head lub niedawnego przodka aktualnego `main`, porównuje stan tego commita z jego bezpośrednim rodzicem i emituje tylko rzeczywiste przejścia `brak -> OPEN` / `OPEN -> CLOSED`. Weekly jest podpięty we wszystkich writerach mogących zmienić stan pozycji: WES, pełnym maintenance, freshness recovery, live-price/risk writerze, Event Intelligence i 5-minutowym risk path; Stock Trading w v2 production admission, canonical portfolio lifecycle i Event Intelligence overlay; Daily używa tej samej ścieżki także w realtime watcherze. Deterministyczne `event_id = engine + event_type + position_id` chroni przed duplikacją. Język i docelowy URL są wybierane per subskrypcja urządzenia (PL/EN). Publiczny `/ingest` jest wyłączony; internal-only ingest + kanoniczny feed pozostają wyłącznie recovery. Konfiguracja dostępu przewiduje `PUBLIC | AUTHENTICATED | PAID`. GitHub Pages pozostaje frontendem; background Web Push obsługuje odseparowany Cloudflare Worker z Durable Object, a prywatny VAPID pozostaje wyłącznie w Worker Secrets.


### NT-01 — natychmiastowy handoff i trwałe ponawianie

Uwierzytelniony `GET /verify-commit?sha=...` jest wyłącznie odczytową kontrolą połączenia Actions → Cloudflare → GitHub, bez zapisu stanu, synchronizacji lub wysyłki. Deployment sprawdza tę kontrolę, a parity publikacji obejmuje oba skrypty powiadomień. Niepowodzenie handoff ma osobny czas i kod z zamkniętego katalogu; nie nadpisuje ostatniego potwierdzonego sukcesu ani nie ujawnia tokenu lub surowej odpowiedzi.

Po zapisie kanonicznego commita writer natychmiast wykonuje ograniczony czasowo `/sync-trading`. Token GitHub Actions jest przekazywany wyłącznie przez HTTPS do własnego Workera i używany tylko w ramach tego żądania do odczytu stałego repozytorium z API GitHub; nie jest zapisywany ani logowany. Rozwiązuje to ograniczenie anonimowych odczytów API (`403`) bez zmiany authority modeli. Odpowiedź potwierdza dokładne SHA i kanały oraz przyjęcie przez usługę push albo trwałą kolejkę z zaplanowanym ponowieniem. Jawne odrzucenia `429/5xx` mają bounded retry przez Durable Object alarm, niezależnie od powodzenia feedów recovery; brak ACK telefonu nigdy nie upoważnia do ponownego wysłania przyjętego alertu. Wysyłki i inicjalizacja odbiorców są serializowane, a ACK oznacza zakończone wyświetlenie, nie samą rezerwację identyfikatora. Do 5 minut włącznie treść PL/EN nie zawiera dopisku o opóźnieniu; oryginalne czasy i diagnostyka pozostają. Deployment nie wysyła zdarzeń testowych i zachowuje istniejącą parę VAPID; niepełna para blokuje rotację. Push zmian powiadomień uruchamia wyłącznie walidację writerów, bez wejść lub wyjść transakcyjnych. Szczegóły: `TRADING_NOTIFICATIONS_PL.md` / `_EN.md`.

## LE-12 — History Integrity Guard (etap kodu, bez niezależnego archiwum)

`scripts/history_integrity_guard.py`, `tests/test_history_integrity_guard.py`, `docs/HISTORY_INTEGRITY_GUARD.md`. Wyłącznie odczytowe SHA-256 snapshot/verify dla jawnie wskazanych zamrożonych plików. **Nie jest jeszcze aktywnym zabezpieczeniem WORM**: brak niezależnego magazynu, zaufanego timestampu i integracji blokującej promocje. Manifest w repo nie stanowi niezależnego dowodu. Bez prawa do trading/execution, zmian historii, kalibracji, promocji ani rollbacku. Przed uznaniem za production control wymagane niezależne uprawnienia do archiwum, rzeczywisty zapis/odczyt i test end-to-end fail-closed.

**Company Logo Resolver — UI-only cache:** `scripts/company_logo_resolver.py`, `data/investments/company_logo_cache.json`, `assets/company-logos/{gpw,us}/*.png` oraz `.github/workflows/stock-company-logo-resolver.yml`. Odczyt tylko z kanonicznych otwartych pozycji TR-04, identyfikacja po spółce + tickerze + GPW/US z Wikidata P414/P249/P856, kontrola PNG i lokalny cache GitHub Pages. Bez prawa zapisu pozycji, cen, decyzji, execution czy Belief. Nierozpoznana spółka → literowy fallback.

### TR-03 — Bollinger H1 admission (proponowana zmiana)

Po finalnym kierunku Belief-first silnik Daily EUR/USD ocenia zamknięte świece H1 i Bollinger SMA(30) ± 2.5σ przez `scripts/daily_eurusd_bollinger_h1.py`. Jest to główny filtr techniczny nowych wejść: może zablokować admission przy braku potwierdzenia trendu, wyczerpaniu impulsu lub niepełnych/starych danych. Nie tworzy ani nie odwraca kierunku, nie zmienia EPE, SL/TP, open-position lifecycle ani innych instrumentów. Kod modułu jest objęty manifestem runtime hash. Wdrożenie do `main` wymaga testów i przeglądu PR; brak automatycznej promocji.

Dodatkowy filtr obserwacyjny D1: `scripts/daily_eurusd_bollinger_d1.py` wylicza SMA(30) ± 2,5σ na zakończonych świecach dziennych, przecięcia średniej, nachylenie i położenie przy bandach. Zapisuje wynik w `metadata.bollinger_d1`; nie ma prawa blokowania wejść, zmiany kierunku ani zamykania pozycji. Brak danych oznacza `available=false`, bez zastępczego sygnału.

Nowa reguła TR-03 D1-touch: gdy wiarygodna zamknięta świeca M1 dotknie górnej bandy D1, zabronione jest otwieranie LONG aż do późniejszej korekty o ≥50% bieżącego odstępu Upper–Middle; dla dolnej bandy analogicznie blokowany jest SHORT do odbicia ≥50% Lower–Middle. Przy każdej nowej zamkniętej świecy D1 silnik oblicza nowe bandy i aktualizuje poziomy odblokowania; utrwala wyłącznie stan blokady, czas dotknięcia oraz watermark ostatniej zweryfikowanej M1 w publicznym artefakcie EURUSD Daily. Nie tworzy transakcji kontrariańskich, nie zmienia kierunku Belief i nie wpływa na pozycje już otwarte. Osiągnięcie progu oznacza wyłącznie zdjęcie veta; aktualny Belief i EPE muszą nadal dopuścić nowe wejście. Błąd przetwarzania blokuje nowe wejścia (fail-closed), a przy niedostępności D1 zachowywana jest już istniejąca blokada.



### AD-06 / AD-07 → TR-03 / TR-05 — wspólny kanał Fed/EBC dla EURUSD

Jeden `eurusd_central_bank_wire.py` dostarcza wersjonowane publikacje oficjalne, weryfikację dokumentów, kalendarz i receipt-time lineage do dwóch niezależnych adapterów EURUSD. `eurusd_central_bank_event_risk.py` ocenia własną geometrię i wykonywalność ceny każdego silnika; nowe CLOSE/PROTECT pozostają wyłącznie SHADOW, bez execution/stop authority i bez automatycznej promocji. Osobna flaga admission guard jest przygotowana, początkowo wyłączona; po walidacji blokuje nowe wejścia przy oknie high impact lub krytycznie nieświeżych danych, zachowując exit-only i EPE. Brak potwierdzonego końca konferencji wymaga jawnego recovery/manual review, a nie samego upływu 30 minut. Daily rozróżnia `AWAITING_OFFICIAL_DECISION` i prawdziwe official `POST_RELEASE/READY`; direction authority nadal należy do Belief/CF-07. Audyt jest prospektywny i odrębny od historii pozycji. BTC, S&P500 i pozostałe instrumenty nie otrzymują nowego kanału ani zmiany polityki. Dedykowany collector/cache EURUSD nie dzieli namespace ze wspólnymi Workerami; brak wdrożenia w tym PR. Kontrakt, flagi, źródła i wymagania aktywacji: `docs/EURUSD_CENTRAL_BANK_EVENT_RISK.md`.

### TR-03 — migracja obserwacji cenowych Saxo Chart (etap przed cutover)

Docelowe źródło prawdy dla prywatnego Daily EUR/USD to jeden stan w Cloudflare D1 (jedna historia, pozycja, manifest decyzji i policy ledger), z prywatnymi obserwacjami świecowymi Saxo OpenAPI Chart oraz aktualnymi BID/ASK Saxo WebSocket w EPE. Odczyt chart jest wyłącznie wewnętrzny, uwierzytelniony, EUR/USD FxSpot UIC 21, Horizon 1/30/1440 (1m, 30m, D1), w zakresach prywatnego TR-03 5d/1m, 10d/30m (pełne H1 wymagane przez filtry) i 6mo+2y/1d; paginowane 60d/30m pozostaje zablokowane z powodu materialnej rozbieżności próbek na granicy stron; prywatny watcher wyjść korzysta z tej samej serii. Świece mają czas **otwarcia**, a niewygasłe świece nie mogą udawać zamkniętych obserwacji. Brak świeżości, luka, opóźnienie, błąd OAuth lub niedozwolony instrument blokuje decyzję/wykonanie, bez domyślnego Yahoo/Stooq fallback. Fed/EBC/makro i rate Evidence pozostają w Belief, nie zastępuje ich API Saxo. Zachowujemy 2 niezależne źródła kontroli ceny w EPE.

**Etap przejściowy:** po pozytywnym teście 5d/1m, 10d/30m, 6mo/1d i 2y/1d prywatny cykl D1 używa `SAXO_CHART_PRIMARY=1` dla świec technicznych i monitorowania wyjść. Globalne market-derived Belief EUR/USD nadal wymaga prywatnego przeliczenia na Saxo; publiczna historia i writer nie zostały jeszcze przełączone. Publiczny proces Daily nadal jest legacy writerem; nie wolno go odłączać i uznawać prywatnego D1 za jedyny Champion bez atomowego porównania historii, decyzji, otwartych pozycji oraz migracji epoch. Dwa aktywne writery nie mogą zmieniać jednej historii. Z uwagi na status `redistributable=false` nie wolno przenosić cen Saxo, sygnałów umożliwiających rekonstrukcję danych ani zależnej od nich historii do publicznego GitHub/Pages bez zgody licencyjnej. Publikacja końcowa wymaga legalnego, read-only, zminimalizowanego kontraktu projekcji i osobnego przeglądu. Szczegóły: `docs/DAILY_EURUSD_SAXO_CANONICAL_CUTOVER.md`.


### TR-03 / TR-05 — realizacja zysku przy ekstremalnym odchyleniu Bollingera (2026-11-25)

**REDUCE_EXPOSURE ≠ REVERSE_TREND.** Wspólny bezdecyzyjny kalkulator `assess_profit_extension` w `scripts/eurusd_h1_bollinger_snapback.py` sprawdza bieżący, zamknięty kurs poza wcześniej znaną wstęgą 30/2,5. SHORT poniżej dolnej i LONG powyżej górnej: głębokość musi osiągnąć maksimum z 5 pips, 10% szerokości wstęgi (0,5σ) oraz dla H1 0,5 ATR14. H1 z pełnych wcześniejszych godzin, D1 z uprzednio zamkniętych dni; żadnej formującej się świecy odniesienia ani ceny dawnego knota. Sygnał nie wymaga odbicia, zmiany momentum, MFE giveback ani prognozy odwrócenia, nie posiada authority kierunkowego/wejścia.

**Daily:** `daily_eurusd_range_exit.assess_extreme_profit` w kanonicznym evaluatorze v14 po SL/TP i hard time, przed dotychczasowym snapback/R_PACE. H1 z własnych zamkniętych 1m; najnowsza ukończona minuta ≤120 s; zysk wg istniejącej ceny strony zamykającej ≥max(10 pips, 0,50R). **Weekly:** wspólny 5m risk watch `wes_eurusd_profit_protection.assess` (V2) przed dotychczasowymi D1-touch i MFE-giveback, H1 lub D1, świeży ukończony 5m close ≤6 min, netto ≥max(20 pips, 0,50R). Historyczne H1 potrzebują wcześniejszych danych (także sprzed wejścia), bez uprawnień do retrospektywnego fillu. Obowiązuje dotychczasowy hard-risk priority, bez zmian SL/TP, BTC, S&P lub kierunku. Progi początkowe są eksperymentalne, do pomiaru prospektywnego.

Kontrakt rekomendacji `exposure_reduction` jawnie zawiera `requested_reduction_fraction=1.0` i `partial_execution_supported=false`. Obecna księga obsługuje tylko pełne CLOSE; ułamkowa rekomendacja nie może zostać potraktowana jako pełne zamknięcie. Przyszłe częściowe zamknięcie wymaga osobnej migracji quantity-aware: ilość pozostała, fill częściowy, zrealizowany/niezrealizowany P/L, koszty, idempotencja i powiadomienia. Zmiana nie tworzy pozycji przeciwnej.


### TR-03 / TR-05 — Bollinger Dynamics Engine H1 V1 (2026-11-25)
Wspólny kalkulator `assess_dynamics` w istniejącym `scripts/eurusd_h1_bollinger_snapback.py` analizuje SMA30 ±2,5σ na zamkniętych H1. Wykorzystuje nachylenie obu pasm, MA30 i szerokości (pips/h z 3h), przyspieszenie (różnica względem poprzednich 3h), zmianę szerokości i %B. Klasyfikuje EXPANSION, COMPRESSION, EXHAUSTION, TREND_UP/DOWN, CONSOLIDATION, TRANSITION. Potwierdzony EXHAUSTION wymaga kompresji po ekspansji z ciągłego okna do 48h oraz odejścia o >=4 pips od wcześniejszej strefy skrajnej, przy odbiciu na zamkniętym H1. Brak danych, luki w ostatnich 6h, stare lub przyszłe obserwacje nie tworzą nowego sygnału. Nie interpoluje luk; starsze sesje w SMA30 są obserwacjami rynkowymi, nie czasem kalendarzowym.

**Wykorzystanie:** Daily H1 admission i WES runner/v5 wykorzystują EXHAUSTION jako dodatkowy filtr przeciw gonieniu ceny przy właściwym skrajnym paśmie (SHORT %B<=0,35, LONG %B>=0,65); powrót ku MA30 nie jest blokowany przez tę nową regułę, ale istniejące bramki pozostają. WES stosuje veto wyłącznie od czasu potwierdzonego H1, nigdy wstecz. Dla otwartej pozycji Daily i WES, po hard SL/TP/time, nowa ścieżka ochrony zysku wymaga post-entry ekstremum z okresu ekspansji, aktualnej kompresji i utrzymania odbicia; minimum 0,35R oraz 10 pips Daily (model ceny zamykającej) / 20 pips Weekly netto. Wykonanie tylko przy bieżącej ukończonej świecy 1m / 5m zgodnie z dotychczasowym writerem. Ekstremalne przebicie nadal może realizować zysk przed odbiciem. Ekspansja i pozostałe reżimy są kontekstem, nie uprawnieniem do obejścia dotychczasowych wyjść. Dowody w metadanych H1 oraz audycie zysku, hash kodu Daily obejmuje wspólny kalkulator. Żadnych nowych źródeł, kierunku, niezależnych potwierdzeń, zmian SL/TP, partial fills lub innych instrumentów. Początkowe progi eksperymentalne; wymagana walidacja prospektywna netto.



### TR-03 — lekcja 2026-11-30: H1 MA30 Structural Hold
Zrealizowany SHORT `eurusd:20261130T101131Z:SHORT` (1,09003 → 1,09114; 11:11:31–11:57:02 CET; -11,1 pips; `DYNAMIC_RISK_EXIT`, -0,6768R) ujawnił ryzyko przedwczesnego wyjścia przez R_PACE. Wniosek właściciela: korekta wewnątrz właściwej połowy Bollingera H1 30/2,5 nie unieważnia pozycji. `H1_MA30_STRUCTURAL_HOLD_V1` zastępuje zwykłe wcześniejsze wyjścia R_PACE (risk, profit, edge giveback) w kanonicznym evaluatorze v14. SHORT: pierwsze zweryfikowane otwarcie H1 po wejściu nad SMA30 jest sygnałem EXIT; LONG lustrzanie poniżej. SMA30 zamrożona na granicy nowej godziny z 30 kompletnych H1. Bez dodatkowego wymogu poprzedniego zamknięcia, dotknięcia przeciwległego pasma, utrzymania ceny za średnią lub zamknięcia kolejnej H1. Faktyczny open pierwszej M1 potwierdza sygnał także podczas formowania; późniejszy recross nie anuluje go w tej H1. Wykonanie na pierwszej dostępnej świeżej ukończonej M1 po sygnale (maks. 120 s opóźnienia), bez fikcyjnego historycznego fillu na open. Brak open/referencji, knot i samo chwilowe przecięcie nie potwierdzają. Nowe wyjście `DYNAMIC_H1_MA30_STRUCTURE_EXIT` wykorzystuje aktualny ukończony M1 po kosztach istniejącego modelu wykonania. Nadrzędne SL/TP, soft-24h/hard-27h, niezależne makro/event i istniejące dedykowane wyjścia realizacji zysku przy skrajnym paśmie (range, snapback, extreme, compression) pozostają aktywne. R_PACE pozostaje diagnostyką i regułą soft horizon, nie samodzielnym sygnałem wcześniejszego zamknięcia. Dotyczy wyłącznie Daily EUR/USD (normalny monitor i exit-only watcher); bez przepisywania incydentu, bez wpływu na Weekly, BTC, SPX. Lekcja to hipoteza właściciela, nie dowód optymalności: ocena przyszłych wyników netto i obsunięcia przez istniejący RSI; brak automatycznej zmiany progów lub wyliczania hipotetycznego P/L historycznej transakcji.

Strukturalne wyjście H1 ze znaczącą stratą jest uwzględniane w istniejącym guardzie ponownego wejścia na tej samej tezie (tak jak historyczne DYNAMIC_RISK_EXIT); progi i ochrona techniczna po stracie bez zmian.



### TR-05 — Weekly EUR/USD: H1 MA30 Structural Hold + obserwacja D1 (2026-11-30)
W kanonicznym risk watch 5m dla otwartej pozycji WES EUR/USD zwykły giveback MFE nie zamyka samodzielnie pozycji; pozostaje audytowalnym sygnałem poprzedniej polityki. SHORT: pierwsze zweryfikowane otwarcie H1 po wejściu nad SMA30 uruchamia EXIT; LONG lustrzanie poniżej. SMA30 zamrożona na granicy nowej H1 z 30 pełnych godzin; faktyczny open Yahoo 5m (nie close zastępczy) potwierdza sygnał nawet przed ukończeniem 5m. Nie ma dodatkowego wymogu poprzedniego zamknięcia, przeciwległego pasma, utrzymania ceny za średnią ani kolejnego zamknięcia H1. Recross nie anuluje sygnału w tej H1. Wykonanie wymaga świeżej ukończonej 5m po sygnale (maks. 6 min opóźnienia), bez fikcyjnego historycznego fillu na open. Brak/duplikat dowodu, niepełna poprzednia H1 i sam knot nie potwierdzają. Potwierdzenie może zamknąć pozycję z zyskiem lub stratą, wyłącznie po istniejącym SL/TP i po aktualnym ukończonym 5m; powód wes_eurusd_h1_ma30_structure_exit. D1 Bollinger 30/2,5 z ukończonych D1, położenie ostatniego D1 close i świeżej ceny względem SMA30, reżim H1 oraz kontrfaktyczny trigger giveback są raportowane w istniejącym risk audit; D1 kontekst, nie dodatkowa samodzielna authority. Dotychczasowe dedykowane wyjścia outer-band/extreme/compression/snapback, niezależne makro, EPE, zamrożony SL/TP i 7 dni pozostają. Bez zmiany Daily, BTC, SPX, kierunku, wielkości lub historii. Hipoteza wymaga prospektywnej walidacji netto, MAE, MFE, drawdown i częstotliwości SL; brak automatycznej promocji lub zmiany progów.

Audyt `audit_weekly_model.py` rozpoznaje istniejący status `no_trade_invalid_settlement` tylko przy dokładnie zgodnych timestampach, pojedynczym naruszeniu `exit_before_entry` oraz jawnej decyzji o zachowaniu niezmiennej historii. Nowe lub dodatkowe naruszenia nadal FAIL; weryfikacja seal jest niezależna. Nie zmieniono W46 ani manifestu.

### TR-05 / LE-08 — SPX Continuous Paper Exposure V1 (2026-11-30)
Cel: możliwie ciągła pojedyncza ekspozycja LONG/SHORT S&P 500 futures, paper-only. Przełącznik tylko sp500_futures; EUR/USD i BTC bez zmian. Przy aktualnych źródłowo D1/W1 (maks. 4 dni kalendarzowe), poprawnym ATR i geometrii ryzyka, kierunek 0,6×W1+0,4×D1; zero lub brak wiarygodnych danych pozostają NO_TRADE. Tylko istniejąca zgodna metoda Champion z niezerowym raw score, nigdy inverse_v2 lub kierunek domyślny. Nowy jawny kontrakt paper-only zastępuje dla SPX kworum i progi raw/utility/delta; nie udaje niezależności D1/W1. House View 1M i status promocji BRACE-SPX to odczytowy kontekst, nie głosy. Preferencja MARKET z zamrożoną autoryzacją; świeża cena kanoniczna lub jawny ukończony 5m paper proxy po decyzji w globalnym oknie NO RETROACTIVE, bez starego LIMIT jako bramki MARKET. Uprawnienia, SL/TP, 7 dni, brak rynku, ryzyko, zakaz historycznych filli pozostają. RSI korzysta z istniejących rzeczywistych zamkniętych paper legs netto. Brak gwarancji 100% uptime i skuteczności, konieczna ocena prospektywna coverage, wyniku i drawdown.

Nadzór LE-08 zapisuje prospektywny udział rzeczywistych OPEN w odrębnych, zweryfikowanych próbkach 5m istniejącego okna watchdog (nie jest to pełny czas sesji); oddziela FLAT, brak świeżej ceny, duplikaty oraz autentyczny carry. Brak interpolacji, brak prawa wykonania. Cooldown SPX 15 minut po SL i 5 minut po innym rozliczeniu chroniony również w bezpośrednim v5.

### TR-05 / LE-08 / LE-09 — uczestnictwo Weekly wszystkich trzech instrumentów (2026-12-01)
Właściciel ustala cel **co najmniej jednej zweryfikowanej ekspozycji paper w każdym tygodniu ISO osobno dla EUR/USD, BTC/USD i S&P 500 futures**, w tym legalnie przeniesionej pozycji. WEEKLY_PAPER_PARTICIPATION_V1 rozszerza wcześniejszą propozycję SPX: każda pusta pozycja jest ponownie oceniana w istniejącym cyklu WES; W1 60% + D1 40% (W1 musi potwierdzić znak, |composite|>=3, silna opozycja D1>=55 blokuje), oba źródła passed, data obserwacji max 4 dni, dodatnia geometria ATR/SL/TP; tylko istniejący execution-eligible Champion, brak wymuszenia kierunku przy remisie lub braku danych. Rezygnuje z ogólnego wymogu wysokiej użyteczności, delta i 2 niezależnych potwierdzeń wyłącznie w jawnie paper profilu, nie przypisuje fikcyjnych potwierdzeń. Preferuje MARKET przy bezpiecznej lokalizacji, zachowuje LIMIT przy silnej opozycji momentum / nadmiernym rozciągnięciu. EPE wymaga aktualnego post-decision marku, Coinbase ticker BTC jako fallback; ukończone Yahoo 5m EUR/USD i ES=F to jawne proxy paper, nie cena broker fill. Zabezpieczenia CB/makro, H1 EURUSD, autoryzacja, cooldown 15m SL/5m pozostałe wyjścia, zakaz re-entry po materialnym unieważnieniu, pierwsza ponowna ocena po 7 dniach (od 2026-12-16) i brak duplikacji pozostają. RSI w istniejącym watchdogu liczy faktyczne ekspozycje i próbki pokrycia per instrument i ISO week, carry i niepoprawne timestampy odróżniane od wykonania; zero sztucznych filli/P&L i promocji. Cel nie jest gwarancją wykonania w braku wiarygodnych źródeł. Daily i rzeczywista historia bez zmian.

**TR-05 — naprawa spójności zegara wykonania Weekly (2026-12-03):** aktywna autoryzacja tej samej wersjonowanej tezy paper pozostaje ważna do własnego terminu; odnowienie LIMIT nie przesuwa ceny. Executor przed EPE odrzuca cenę lub otwarcie świecy sprzed bieżącej autoryzacji albo decyzji następcy oraz cenę po wygaśnięciu autoryzacji; nie zmienia timestampów. Ścieżki walidacji WES Live Execution i Weekly Engine Star mają osobne grupy kolejki, a oba writery pozostają pod wspólnym lockiem. WES Live pobiera main z rodzicem zamiast całej historii wszystkich gałęzi. EPE, SL/TP, seal, macro, deadline i Daily bez zmian.

2 grudnia 2026 — odzyskanie uczestnictwa: 5-minutowy executor może ocenić świeżą tezę mimo dokładnie rozpoznanej blokady obserwacyjnej `wes_no_trade_monitoring` bez aktywnego pending; sama ocena nie zwalnia blokady. Dopiero świeża kwalifikacja profilu paper, autoryzacja, cooldown, CB/H1 i bramki walidacji pozwalają ją zwolnić. Twarde blokady, invalidation i historia pozostają. Nowy profil wymaga autoryzacji własnej wersji; MARKET plan uczestnictwa ma do 60 minut zamiast 15, z bieżącym dowodem po decyzji, bez rozszerzenia limitu wieku ceny. Walidacja powiadomień PR ma odrębną kolejkę od produkcyjnego writera, bez zmiany jego serializacji. Nie ma gwarancji realizacji przy awarii źródła lub schedulera.

### TR-05 — kontynuacja pozycji po 7 dniach (2026-12-16)

Właściciel zmienił regułę: **7 dni to obowiązkowa pierwsza ponowna ocena tezy, nie automatyczny CLOSE** dla autentycznie otwartych pozycji WES EUR/USD, BTC/USD i S&P 500 futures (paper-only). Pierwotne `wes_holding_deadline_local`, `risk_plan.scheduled_exit`, identyfikator, cena, autoryzacja wejścia i SL/TP pozostają zamrożonym zapisem historycznym pierwszego horyzontu. `investments_wes_lifecycle.py` w istniejącym cyklu WES wywołuje bieżący `governed_candidate` z aktualnym ISO week i potwierdzonymi D1/W1 (dane passed, daty źródłowe ≤4 dni); tylko Champion execution-eligible w tym samym kierunku, obie potwierdzone ramy, istniejąca bramka absolute-strength (skalowane raw/utility, obecnie 62,4/10,4) i brak błędu kanonicznego SL/TP pozwalają na HOLD na 24h. Po 24h obowiązkowo ponowna ocena. Nie tworzy się fillu, nowego position_id ani zdarzeń OPEN/CLOSE przy HOLD. Brak danych to DATA_PENDING (ponowna próba, niezależne ryzyko nadal aktywne), a brak mocnej tezy przy wiarygodnych danych to EXIT_PENDING: CLOSE wyłącznie po świeżej ukończonej 5m po rzeczywistej decyzji (≤6 min); zawsze pierwszeństwo SL/TP i materialnego unieważnienia, brak historycznej realizacji. `wes_holding_review` oraz historia rzeczywistych decyzji trafiają do istniejącej księgi i nowo archiwizowanej nogi. Verifier rozpoznaje ważny receipt lub aktualny retry; writer hard-risk nie jest blokowany przez oczekującą ocenę innego instrumentu. Aktywne pozycje są skanowane także poza ostatnimi 8 tygodniami (ryzyko, kontrola duplikacji, review, projekcja publiczna). Legacy bez autentycznej autoryzacji zachowuje dotychczasowe zasady. Brak zmiany SL/TP, EPE, nominału, historycznych zamknięć, Daily lub Stock Trading. Parametry i rezultaty podlegają prospektywnej ocenie LE-08; zależność od dostępności i retencji źródłowych OHLC pozostaje.

