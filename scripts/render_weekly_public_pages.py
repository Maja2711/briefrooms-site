#!/usr/bin/env python3
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
HEADER_VERSION = "20260719-1"
ASSET_VERSION = "weekly-23"
PUBLIC_SCRIPT_VERSION = "weekly-terminal-20261214-rollover2"
WES_PUBLIC_SCRIPT_VERSION = "weekly-executed-only-20261203"
PUBLIC_STYLE_VERSION = "20260916-2"
TERMINAL_STYLE_VERSION = "20261210-1"
POSITION_STATE_VERSION = "weekly-tickets-only-20261120"
BROWSER_LIVE_VERSION = "20261002-7"
PRICE_COMPACT_VERSION = "20260916-4"
PWA_VERSION = "6"
MANIFEST_VERSION = "2"
TRADING_NOTIFICATIONS_VERSION = "6"
TRADING_NOTIFICATIONS_STYLE_VERSION = "7"
TZ = ZoneInfo("Europe/Warsaw")

PAGES = {
    ROOT / "pl/inwestycje/pozycje-tygodniowe.html": {
        "lang": "pl",
        "title": "Weekly Trading — Trading Room — BriefRooms",
        "desc": "Weekly Trading w Trading Room BriefRooms: pozycje EUR/USD, S&P 500 futures i BTC/USD wraz z historią wyników.",
        "invest": "/pl/inwestycje.html",
        "daily": "/pl/inwestycje/daily-trading.html",
        "weekly": "/pl/inwestycje/pozycje-tygodniowe.html",
        "stock": "/pl/inwestycje/stock-trading.html",
        "h1": "Trading Room",
        "lead": "Jedno miejsce dla trzech obszarów: Daily Trading, Weekly Trading i Stock Trading. Każdy silnik zachowuje własne dane, zasady ryzyka i pamięć.",
        "section_label": "Weekly Trading",
        "loading": "Ładowanie tygodni…",
        "back": "← Wróć do Trading Room",
        "daily_label": "Daily Trading",
        "weekly_label": "Weekly Trading",
        "stock_label": "Stock Trading",
        "legal": "Treści mają charakter edukacyjny i analityczny. Nie stanowią rekomendacji ani rzeczywistych zleceń.",
    },
    ROOT / "en/investing/open-weekly-positions.html": {
        "lang": "en",
        "title": "Weekly Trading — Trading Room — BriefRooms",
        "desc": "Weekly Trading in the BriefRooms Trading Room: EUR/USD, S&P 500 futures and BTC/USD positions with result history.",
        "invest": "/en/investing.html",
        "daily": "/en/investing/daily-trading.html",
        "weekly": "/en/investing/open-weekly-positions.html",
        "stock": "/en/investing/stock-trading.html",
        "h1": "Trading Room",
        "lead": "One place for three areas: Daily Trading, Weekly Trading and Stock Trading. Each engine keeps its own data, risk rules and learning memory.",
        "section_label": "Weekly Trading",
        "loading": "Loading weeks…",
        "back": "← Back to Trading Room",
        "daily_label": "Daily Trading",
        "weekly_label": "Weekly Trading",
        "stock_label": "Stock Trading",
        "legal": "Content is educational and analytical. It is not a recommendation or a real broker order.",
    },
}

ALIASES = {
    ROOT / "pl/inwestycje/prognozy-tygodniowe.html": ROOT / "pl/inwestycje/pozycje-tygodniowe.html",
    ROOT / "en/investing/weekly-forecasts.html": ROOT / "en/investing/open-weekly-positions.html",
}

ROOM_LINKS = {
    ROOT / "pl/inwestycje.html": ("/pl/inwestycje/prognozy-tygodniowe.html", "/pl/inwestycje/pozycje-tygodniowe.html"),
    ROOT / "en/investing.html": ("/en/investing/weekly-forecasts.html", "/en/investing/open-weekly-positions.html"),
}


def shell_week_id() -> str:
    now = datetime.now(TZ)
    if now.weekday() == 6:
        now += timedelta(days=1)
    iso = now.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def page(cfg: dict) -> str:
    return f'''<!doctype html><html lang="{cfg['lang']}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{cfg['title']}</title><meta name="description" content="{cfg['desc']}"><link rel="icon" href="/assets/favicon.svg"><link rel="manifest" href="/manifest.webmanifest?v={MANIFEST_VERSION}"><meta name="theme-color" content="#06131f"><meta name="application-name" content="BriefRooms"><meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-status-bar-style" content="black-translucent"><meta name="apple-mobile-web-app-title" content="BriefRooms"><link rel="apple-touch-icon" href="/assets/briefrooms-app-icon-180-v2.svg"><script src="/scripts/pwa.js?v={PWA_VERSION}" defer></script><link rel="stylesheet" href="/assets/investments-weekly-public.css?v={PUBLIC_STYLE_VERSION}"><link rel="stylesheet" href="/assets/investments-weekly-governance.css?v={ASSET_VERSION}"><link rel="stylesheet" href="/assets/investments-hub.css?v=3"><link rel="stylesheet" href="/assets/trading-room.css?v=1"><link rel="stylesheet" href="/assets/investments-weekly-position-state.css?v={POSITION_STATE_VERSION}"><link rel="stylesheet" href="/assets/site-header.css?v={HEADER_VERSION}"><script src="/scripts/site-header.js?v={HEADER_VERSION}" defer></script><link rel="stylesheet" href="/assets/trading-notifications.css?v={TRADING_NOTIFICATIONS_STYLE_VERSION}"><link rel="stylesheet" href="/assets/investments-weekly-terminal.css?v={TERMINAL_STYLE_VERSION}"></head><body class="weekly-terminal"><header id="site-header"></header><div class="wrap"><section class="hero"><span class="pill">EUR/USD · S&amp;P 500 · BTC/USD</span><h1>{cfg['h1']}</h1><p id="updated" class="lead">{cfg['lead']}</p></section><nav class="switcher" aria-label="Trading area"><a class="switch-daily" href="{cfg['daily']}">{cfg['daily_label']}</a><a class="switch-weekly active" aria-current="page" href="{cfg['weekly']}">{cfg['weekly_label']}</a><a class="switch-stock" href="{cfg['stock']}">{cfg['stock_label']}</a></nav><h2 class="section-title">{cfg['section_label']}</h2><main id="app"><section class="panel"><h2>{shell_week_id()}</h2><p>{cfg['loading']}</p></section><p class="legal">{cfg['legal']}</p></main><a class="back" href="{cfg['daily']}">{cfg['back']}</a></div><footer>© BriefRooms</footer><script>window.BR_WEEKLY={{lang:'{cfg['lang']}'}};</script><script src="/scripts/investments-weekly-freshness-public.js?v={ASSET_VERSION}" defer></script><script src="/scripts/investments-weekly-public.js?v={PUBLIC_SCRIPT_VERSION}" defer></script><script src="/scripts/investments-weekly-browser-live.js?v={BROWSER_LIVE_VERSION}" defer></script><script src="/scripts/investments-weekly-price-compact.js?v={PRICE_COMPACT_VERSION}" defer></script><script src="/scripts/investments-weekly-trade-times.js?v=1" defer></script><script src="/scripts/investments-weekly-governance.js?v={ASSET_VERSION}" defer></script><script src="/scripts/investments-wes-public.js?v={WES_PUBLIC_SCRIPT_VERSION}" defer></script><script src="/scripts/investments-weekly-position-state.js?v={POSITION_STATE_VERSION}" defer></script><script src="/scripts/trading-notifications.js?v={TRADING_NOTIFICATIONS_VERSION}" defer></script></body></html>\n'''


def update_room_links() -> None:
    for path, (old, new) in ROOM_LINKS.items():
        text = path.read_text(encoding="utf-8")
        updated = text.replace(old, new)
        if updated != text:
            path.write_text(updated, encoding="utf-8", newline="\n")
            print(f"updated weekly link in {path}")


def main() -> None:
    for path, cfg in PAGES.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page(cfg), encoding="utf-8", newline="\n")
        print(f"wrote {path}")
    for alias, canonical in ALIASES.items():
        alias.write_text(canonical.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        print(f"updated alias {alias}")
    update_room_links()


if __name__ == "__main__":
    main()
