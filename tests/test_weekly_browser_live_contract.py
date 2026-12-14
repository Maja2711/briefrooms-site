from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "scripts" / "render_weekly_public_pages.py"
LIVE_SCRIPT = ROOT / "scripts" / "investments-weekly-browser-live.js"
COMPACT_SCRIPT = ROOT / "scripts" / "investments-weekly-price-compact.js"
FAST_UPDATER = ROOT / "scripts" / "update_weekly_live_prices_fast.py"
PAGES = [
    ROOT / "pl" / "inwestycje" / "pozycje-tygodniowe.html",
    ROOT / "pl" / "inwestycje" / "prognozy-tygodniowe.html",
    ROOT / "en" / "investing" / "open-weekly-positions.html",
    ROOT / "en" / "investing" / "weekly-forecasts.html",
]
SCRIPT_REF = "/scripts/investments-weekly-browser-live.js?v=20261002-7"
COMPACT_REF = "/scripts/investments-weekly-price-compact.js?v=20260916-4"


class WeeklyBrowserLiveContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        subprocess.run([sys.executable, str(GENERATOR)], cwd=ROOT, check=True)

    def test_authoritative_price_runtime_and_compact_presenter_are_rendered(self) -> None:
        for path in PAGES:
            html = path.read_text(encoding="utf-8")
            self.assertEqual(html.count(SCRIPT_REF), 1)
            self.assertEqual(html.count(COMPACT_REF), 1)
            self.assertNotIn("investments-weekly-sp500-minute-live.js", html)
            self.assertNotIn("investments-weekly-es-delayed.js", html)
            self.assertLess(html.index("investments-weekly-public.js"), html.index("investments-weekly-browser-live.js"))
            self.assertLess(html.index("investments-weekly-browser-live.js"), html.index("investments-weekly-price-compact.js"))

    def test_generated_pages_never_restore_weekly_commentary(self) -> None:
        for path in PAGES:
            html = path.read_text(encoding="utf-8")
            self.assertNotIn("eurusd-cb-risk-public.js", html)
            self.assertIn("investments-weekly-public.js?v=weekly-terminal-20261214-rollover2", html)
            self.assertIn("investments-wes-public.js?v=weekly-executed-only-20261203", html)
            self.assertIn("investments-weekly-position-state.js?v=weekly-tickets-only-20261120", html)

        frontend = (ROOT / "scripts" / "investments-weekly-public.js").read_text(encoding="utf-8")
        decorator = (ROOT / "scripts" / "investments-weekly-position-state.js").read_text(encoding="utf-8")
        self.assertNotIn('class="cell big analysis"', frontend)
        self.assertNotIn("T.analysis", frontend)
        self.assertNotIn("Pokaż opis", decorator)
        self.assertNotIn("collapseAnalysis", decorator)

    def test_terminal_style_is_scoped_and_bilingual(self) -> None:
        ref = "/assets/investments-weekly-terminal.css?v=20261210-1"
        for path in PAGES:
            html = path.read_text(encoding="utf-8")
            self.assertEqual(html.count(ref), 1)
            self.assertIn('<body class="weekly-terminal">', html)
            self.assertGreater(html.index(ref), html.index("/assets/investments-weekly-position-state.css"))
        self.assertEqual(PAGES[0].read_bytes(), PAGES[1].read_bytes())
        self.assertEqual(PAGES[2].read_bytes(), PAGES[3].read_bytes())
        css = (ROOT / "assets" / "investments-weekly-terminal.css").read_text(encoding="utf-8")
        self.assertIn('.card[data-executed-state="flat"] .head h3 { display: block;', css)
        self.assertIn('grid-template-columns: minmax(0, 1fr); gap: 8px; align-items: start;', css)
        self.assertIn('@media (max-width: 650px)', css)

    def test_weekly_uses_shared_trading_room_glass_navigation(self) -> None:
        css = (ROOT / "assets" / "investments-weekly-terminal.css").read_text(encoding="utf-8")
        # Keep terminal styling on weekly data, not the shared area navigation.
        self.assertNotIn(".weekly-terminal .switcher {", css)
        self.assertNotIn(".weekly-terminal .switcher a.active", css)
        self.assertNotIn(".weekly-terminal .switcher a::before", css)
        self.assertNotIn(".weekly-terminal .switcher a::after", css)
        self.assertNotIn(".weekly-terminal .switcher a {", css)
        for path in PAGES:
            html = path.read_text(encoding="utf-8")
            self.assertIn('/assets/investments-hub.css?v=3', html)
            self.assertIn('/assets/trading-room.css?v=1', html)
            nav = html.split('<nav class="switcher"', 1)[1].split('</nav>', 1)[0]
            prefix = '/pl/inwestycje/' if path.parent.name == 'inwestycje' else '/en/investing/'
            weekly = 'pozycje-tygodniowe.html' if prefix.startswith('/pl/') else 'open-weekly-positions.html'
            self.assertIn(f'class="switch-daily" href="{prefix}daily-trading.html">Daily Trading</a>', nav)
            self.assertIn(f'class="switch-weekly active" aria-current="page" href="{prefix}{weekly}">Weekly Trading</a>', nav)
            self.assertIn(f'class="switch-stock" href="{prefix}stock-trading.html">Stock Trading</a>', nav)

    def test_browser_runtime_keeps_s_and_p_delayed_quote_visible_and_labeled(self) -> None:
        source = LIVE_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("/data/investments/live_prices.json", source)
        self.assertIn("CACHE_PREFIX = 'briefrooms:weekly-market-feed:v6:'", source)
        self.assertIn("mode: 'delayed'", source)
        self.assertIn("saveCache(instrumentId, finalQuote)", source)
        self.assertIn("opóźniony ~10 min", source)
        self.assertIn("delayed ~10 min", source)
        self.assertIn("maxAgeMs: 15 * 60_000", source)
        self.assertIn("backendMaxAgeMs: 15 * 60_000", source)
        self.assertIn("backendSnapshotMaxAgeMs: 12 * 60_000", source)
        self.assertIn("timestampFresh(backend.backendObservedAt, cfg.backendSnapshotMaxAgeMs)", source)
        self.assertIn("instrumentId === 'sp500_futures' && !stateFresh", source)

    def test_btc_sources_are_requested_in_parallel_and_freshest_quote_wins(self) -> None:
        source = LIVE_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("Coinbase BTC-USD", source)
        self.assertIn("CoinGecko BTC/USD", source)
        self.assertIn("Promise.allSettled(cfg.sources.map", source)
        self.assertIn("const preferredFreshDirect =", source)
        self.assertIn("pollMs: 15_000", source)
        self.assertIn("REQUEST_TIMEOUT_MS = 6_000", source)
        self.assertIn("backendMaxAgeMs: 15 * 60_000", source)

    def test_backend_refresh_does_not_block_direct_market_round(self) -> None:
        source = LIVE_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("BACKEND_POLL_MS = 60_000", source)
        self.assertIn("void refreshBackend()", source)
        self.assertIn("feedRoundInFlight", source)
        self.assertIn("backendInFlight", source)
        self.assertIn("cache: 'no-store'", source)
        self.assertIn("br:weekly-rendered", source)

    def test_compact_presenter_only_shows_publication_timestamp(self) -> None:
        source = COMPACT_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("function compactTime", source)
        self.assertIn("fmtStamp(liveAt)", source)
        self.assertIn("replace(',', ' ·')", source)
        self.assertIn("MutationObserver", source)
        self.assertNotIn("opóźniony", source.lower())
        self.assertNotIn("delayed", source.lower())
        self.assertNotIn("Coinbase", source)
        self.assertNotIn("CoinGecko", source)
        self.assertNotIn("fetch(", source)

    def test_all_three_instruments_keep_live_sources_and_same_origin_backend(self) -> None:
        source = LIVE_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("https://fxapi.app/api/EUR/USD.json", source)
        self.assertIn("fxapi.app", source)
        eurusd_block = source[source.index("eurusd: {"):source.index("btcusd: {")]
        self.assertNotIn("Currency Exchange Tool", eurusd_block)
        self.assertIn("Yahoo EURUSD=X 1m", eurusd_block)
        self.assertNotIn("Stooq EURUSD", eurusd_block)
        self.assertIn("fxapi.app 5m fallback", eurusd_block)
        self.assertIn("fetchYahooQuote('EURUSD=X', 'corsdev')", eurusd_block)
        self.assertIn("fetchYahooQuote('EURUSD=X', 'allorigins')", eurusd_block)
        self.assertIn("https://proxy.cors.dev/", source)
        self.assertIn("directPriority: 'first-fresh'", eurusd_block)
        self.assertIn("directAuthoritativeWhenFresh: true", eurusd_block)
        self.assertIn("Promise.allSettled(cfg.sources.map", source)
        self.assertIn("if (instrumentId === 'eurusd') return null", source)
        self.assertIn("purgeLegacyEurUsdCache", source)
        self.assertIn("['live', 'fallback'].includes(state?.mode)", source)
        self.assertIn("CNBC @SP.1", source)
        self.assertIn("quote.cnbc.com/quote-html-webservice/restQuote", source)
        self.assertIn("Ostatni dostępny kurs", source)
        self.assertIn("eSignal ES active", source)
        self.assertIn("https://quotes.esignal.com/esignalprod/quote.action", source)
        self.assertIn("fetchEsignalEs", source)
        self.assertIn("Stooq ES.F", source)
        self.assertIn("Yahoo ES=F", source)
        self.assertIn("fetchStooqEs", source)
        self.assertIn("Coinbase BTC-USD", source)
        self.assertIn("CoinGecko BTC/USD", source)
        self.assertIn("pollMs: 15_000", source)
        self.assertIn("maxAgeMs: 3 * 60_000", eurusd_block)
        self.assertIn("backendMaxAgeMs: 5 * 60_000", eurusd_block)
        self.assertIn("maxAgeMs: 15 * 60_000", source)
        self.assertIn("backendMaxAgeMs: 15 * 60_000", source)
        self.assertNotIn("backendMaxAgeMs: 45 * 60_000", source)
        self.assertIn("backendQuotes", source)
        self.assertIn("backendFresh", source)

    def test_all_three_stale_quotes_never_blank_a_known_price(self) -> None:
        source = LIVE_SCRIPT.read_text(encoding="utf-8")
        patch_start = source.index("function patchCard")
        stale_start = source.index("if (!quoteUsable)", patch_start)
        stale_return = source.index("return;", stale_start)
        stale_branch = source[stale_start:stale_return]
        patch_end = source.index("function applyStates", patch_start)
        patch_card = source[patch_start:patch_end]
        self.assertIn("Ostatni dostępny kurs", stale_branch)
        self.assertIn("Quote continuity contract", stale_branch)
        self.assertIn("const displayedPrice =", stale_branch)
        self.assertIn("displayedPrice === '—'", stale_branch)
        self.assertIn("const cardIsEmpty =", stale_branch)
        self.assertIn("const quoteAdvancesBrowserPrice = currentAt > 0 && quoteAt >= currentAt", stale_branch)
        self.assertIn("if (cardIsEmpty || quoteAdvancesBrowserPrice)", stale_branch)
        self.assertIn("priceNode.textContent = fmtPrice(quote.price, item.instrument_id)", stale_branch)
        self.assertNotIn("priceNode.textContent = '—'", patch_card)
        self.assertNotIn("Brak świeżej ceny rynkowej", patch_card)
        self.assertNotIn("No fresh market quote", patch_card)

    def test_sp500_browser_feed_busts_upstream_cache_and_rejects_stale_quotes(self) -> None:
        source = LIVE_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("https://stooq.com/q/l/?s=es.f", source)
        self.assertIn("range=1d&_=${Date.now()}", source)
        self.assertIn("Last available quote", source)
        self.assertIn("Ostatni dostępny kurs", source)
        self.assertIn("opóźniony ~10 min", source)
        self.assertIn("priceNode.textContent", source)

    def test_server_snapshot_uses_same_eurusd_provider_chain_as_daily(self) -> None:
        source = FAST_UPDATER.read_text(encoding="utf-8")
        self.assertIn("def fxapi_eurusd_quote()", source)
        self.assertIn("https://fxapi.app/api/EUR/USD.json", source)
        self.assertIn('if instrument_id == "eurusd":', source)
        self.assertIn("fxapi_eurusd_quote", source)
        provider_block = source[source.index('if instrument_id == "eurusd":'):source.index('if instrument_id == "sp500_futures":')]
        self.assertNotIn('lambda: stooq_quote(instrument_id)', provider_block)
        self.assertIn('lambda: yahoo_quote("eurusd")', provider_block)
        self.assertNotIn('currency_exchange_tool_eurusd_quote', source)
        self.assertIn('fxapi_eurusd_quote', provider_block)
        self.assertIn('with ThreadPoolExecutor(max_workers=len(provider_list)) as executor:', source)
        self.assertIn('fresh_yahoo', source)
        self.assertIn('fresh_fxapi', source)
        self.assertIn('timedelta(minutes=3)', source)
        self.assertIn('timedelta(minutes=5)', source)

    def test_server_snapshot_chooses_newest_es_provider_by_timestamp(self) -> None:
        source = FAST_UPDATER.read_text(encoding="utf-8")
        self.assertIn("active_es_contract", source)
        self.assertIn("active_es_yahoo_symbol", source)
        self.assertIn("cnbc_sp500_quote", source)
        self.assertIn("CNBC delayed:@SP.1", source)
        self.assertIn("esignal_quote", source)
        self.assertIn("eSignal delayed", source)
        self.assertNotIn("lambda: yahoo_quote(instrument_id, active_es_yahoo_symbol())", source)
        self.assertIn("lambda: yahoo_quote(instrument_id)", source)
        self.assertIn("lambda: stooq_quote(instrument_id)", source)
        self.assertIn("candidates.sort", source)
        self.assertIn("reverse=True", source)
        self.assertIn("timedelta(minutes=15)", source)
        self.assertNotIn("timedelta(minutes=45)", source)


if __name__ == "__main__":
    unittest.main()
