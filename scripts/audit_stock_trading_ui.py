#!/usr/bin/env python3
"""Viewport regression audit for the public Stock Trading room."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "internal" / "stock_trading_ui_audit.json"
SHOT_DIR = ROOT / "data" / "internal" / "stock_trading_ui_screenshots"
BASE = "http://127.0.0.1:8000"
PAGES = {
    "pl": "/pl/inwestycje/stock-trading.html",
    "en": "/en/investing/stock-trading.html",
}
VIEWPORTS = [(1600, 900), (1366, 768)]
PORTFOLIO_PATH = ROOT / "data" / "investments" / "stock_trading_portfolio.json"


def canonical_open_symbols(payload: dict, market: str) -> list[str]:
    positions = ((payload.get("markets") or {}).get(market) or {}).get("open_positions") or []
    symbols: list[str] = []
    for position in positions:
        if not isinstance(position, dict) or str(position.get("status") or "OPEN").upper() != "OPEN":
            continue
        symbol = str(position.get("ticker") or position.get("symbol") or "").upper().removesuffix(".WA")
        if symbol:
            symbols.append(symbol)
    return symbols


def parse_percent_text(value: str) -> float:
    normalized = (
        str(value)
        .replace("\u00a0", "")
        .replace(" ", "")
        .replace("+", "")
        .replace("%", "")
        .replace(",", ".")
    )
    return float(normalized)


def open_positions_from_payload(payload: dict, market: str) -> list[dict]:
    positions = ((payload.get("markets") or {}).get(market) or {}).get("open_positions") or []
    return [
        position
        for position in positions
        if isinstance(position, dict) and str(position.get("status") or "OPEN").upper() == "OPEN"
    ]


def position_key(position: dict) -> str:
    return str(position.get("symbol") or position.get("ticker") or "").strip().upper()


def visible_count(page, selector: str) -> int:
    return page.locator(selector).evaluate_all(
        "els => els.filter(el => { const s=getComputedStyle(el); const r=el.getBoundingClientRect(); return s.display!=='none' && s.visibility!=='hidden' && r.width>0 && r.height>0; }).length"
    )


def card_widths(page, selector: str) -> list[float]:
    return page.locator(selector).evaluate_all(
        """els => els.filter(el => {
          const s=getComputedStyle(el), r=el.getBoundingClientRect();
          return s.display!=='none' && s.visibility!=='hidden' && r.width>0 && r.height>0;
        }).map(el => Math.round(el.getBoundingClientRect().width*10)/10)"""
    )


def text_overflow_count(page, selector: str) -> int:
    return page.locator(selector).evaluate_all(
        "els => els.filter(el => el.scrollWidth > el.clientWidth + 2).length"
    )


def child_outside_card_count(page, child_selector: str) -> int:
    return page.locator(child_selector).evaluate_all(
        """els => els.filter(el => {
          const child = el.getBoundingClientRect();
          const cardEl = el.closest('.str-position');
          if (!cardEl) return true;
          const card = cardEl.getBoundingClientRect();
          return child.left < card.left - 1 || child.right > card.right + 1 ||
                 child.top < card.top - 1 || child.bottom > card.bottom + 1;
        }).length"""
    )


def audit_case(context, portfolio_payload, scenario, failures, rows):
    expected_us_symbols = canonical_open_symbols(portfolio_payload, "US")
    expected_us_count = len(expected_us_symbols)
    counts = {m: len(open_positions_from_payload(portfolio_payload, m)) for m in ("GPW", "US")}
    total = sum(counts.values())
    # Regression: overview must refresh current_mark without opening the detailed tickets.
    refresh_target = None
    for market in ("GPW", "US"):
        positions = open_positions_from_payload(portfolio_payload, market)
        if positions:
            refresh_target = (market, positions[0])
            break
    if refresh_target:
        market, target_position = refresh_target
        key = position_key(target_position)
        entry = float(target_position.get("entry") or target_position.get("entry_price") or target_position.get("open_price") or 0)
        if key and entry > 0:
            page = context.new_page()
            page.set_viewport_size({"width": 1600, "height": 900})
            calls = {"portfolio": 0}

            def route_portfolio(route):
                calls["portfolio"] += 1
                payload = copy.deepcopy(portfolio_payload)
                if calls["portfolio"] >= 2:
                    for candidate in open_positions_from_payload(payload, market):
                        if position_key(candidate) != key:
                            continue
                        mark = dict(candidate.get("current_mark") or {})
                        mark["price"] = entry * 1.10
                        candidate["current_mark"] = mark
                        break
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(payload, ensure_ascii=False),
                )

            try:
                page.route("**/data/investments/stock_trading_portfolio.json*", route_portfolio)
                page.goto(BASE + PAGES["pl"], wait_until="domcontentloaded", timeout=30000)
                selector = f'.str-overview-position[data-summary-market="{market}"][data-position-symbol="{key}"]'
                page.wait_for_selector(selector, timeout=15000)
                page.wait_for_timeout(1800)
                displayed = parse_percent_text(page.locator(selector).locator(".str-overview-pnl strong").inner_text())
                if calls["portfolio"] < 2:
                    failures.append("live-refresh-overview: refresher did not request a second portfolio snapshot")
                if abs(displayed - 10.0) > 0.02:
                    failures.append(
                        f"live-refresh-overview: {key} expected +10.00% from refreshed current_mark, got {displayed:.2f}%"
                    )
            finally:
                page.close()

    for language, path in PAGES.items():
        for width, height in VIEWPORTS:
            page = context.new_page()
            page.set_viewport_size({"width": width, "height": height})
            label = f"{scenario}-{language}-{width}x{height}"
            try:
                page.goto(BASE + path, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_selector(".str-position-overview-grid", timeout=15000)
                page.wait_for_timeout(600)

                nav_rects = page.locator(".stock-room-hero-switcher a").evaluate_all(
                    "els => els.map(el => { const r=el.getBoundingClientRect(); return {left:r.left, top:r.top, right:r.right, width:r.width, height:r.height}; })"
                )
                if len(nav_rects) != 3:
                    failures.append(f"{label}: expected 3 Trading Room hero buttons, got {len(nav_rects)}")
                elif max(abs(item["top"] - nav_rects[0]["top"]) for item in nav_rects) > 2:
                    failures.append(f"{label}: Trading Room hero buttons are not in one horizontal row")
                elif any(item["width"] < 86 for item in nav_rects):
                    failures.append(f"{label}: Trading Room hero button too narrow")

                expected_motto = (
                    "Przewaga nie bierze się z aktywności. Bierze się z selekcji."
                    if language == "pl"
                    else "The edge is not activity. The edge is selection."
                )
                motto = " ".join(page.locator(".stock-room-quote p").inner_text().split())
                normalized_motto = motto.strip('„”“”"')
                if normalized_motto != expected_motto:
                    failures.append(f"{label}: unexpected hero motto: {motto}")

                overview_total = page.locator(".str-overview-position").count()
                overview_visible = visible_count(page, ".str-overview-position")
                us_overview = page.locator('.str-overview-position[data-summary-market="US"]').count()
                if overview_total != overview_visible:
                    failures.append(f"{label}: overview hides {overview_total-overview_visible} open positions")
                if overview_total != total:
                    failures.append(f"{label}: expected {total} open cards, found {overview_total}")
                empty_text = "Brak aktywnej pozycji" if language == "pl" else "No active position"
                if not total:
                    empty = page.locator(".str-position-overview-grid .str-position-empty h3")
                    if empty.all_inner_texts() != [empty_text, empty_text] or visible_count(page, ".str-position-overview-grid .str-position-empty") != 2:
                        failures.append(f"{label}: missing localized empty state for both markets")
                if us_overview != expected_us_count:
                    failures.append(
                        f"{label}: expected at least {expected_us_count} visible canonical US positions, got {us_overview}"
                    )
                for symbol in expected_us_symbols:
                    card = page.locator('.str-overview-position[data-summary-market="US"]').filter(has_text=symbol)
                    if card.count() != 1:
                        failures.append(f"{label}: canonical US overview card missing for {symbol}")
                    else:
                        card_text = card.inner_text()
                        if "5" not in card_text or "000" not in card_text:
                            failures.append(f"{label}: {symbol} overview does not show 5K notional")

                # Every overview P&L must use current_mark.price when available.
                for market in ("GPW", "US"):
                    for position in open_positions_from_payload(portfolio_payload, market):
                        key = position_key(position)
                        current_mark = position.get("current_mark") if isinstance(position.get("current_mark"), dict) else {}
                        mark = current_mark.get("price")
                        entry = position.get("entry") or position.get("entry_price") or position.get("open_price")
                        if not key or mark is None or entry in (None, 0):
                            continue
                        expected_pct = ((float(mark) - float(entry)) / float(entry)) * 100.0
                        selector = f'.str-overview-position[data-summary-market="{market}"][data-position-symbol="{key}"]'
                        card = page.locator(selector)
                        if card.count() != 1:
                            failures.append(f"{label}: overview identity card missing for {key}")
                            continue
                        displayed_pct = parse_percent_text(card.locator(".str-overview-pnl strong").inner_text())
                        if abs(displayed_pct - expected_pct) > 0.02:
                            failures.append(
                                f"{label}: {key} overview uses stale mark: expected {expected_pct:.2f}%, got {displayed_pct:.2f}%"
                            )

                summary_widths = card_widths(page, ".str-overview-position")
                if summary_widths and min(summary_widths) < 300:
                    failures.append(f"{label}: overview card too narrow: {min(summary_widths)}px")

                overview_shot = SHOT_DIR / f"stock-trading-overview-{label}.png"
                page.screenshot(path=str(overview_shot), full_page=True)

                # Market tab is navigation into that market's complete ticket view.
                page.locator('[data-market-jump="US"]').click()
                page.wait_for_selector("#str-market-us .str-position", timeout=5000)
                page.wait_for_timeout(200)
                us_detail_visible = visible_count(page, "#str-market-us .str-position[data-position-symbol]")
                if not expected_us_count and page.locator("#str-market-us .str-position-empty h3").all_inner_texts() != [empty_text]:
                    failures.append(f"{label}: missing US empty state")
                gpw_detail_count = page.locator("#str-market-gpw .str-position").count()
                if us_detail_visible != expected_us_count:
                    failures.append(
                        f"{label}: US market view shows {us_detail_visible}/{expected_us_count} canonical tickets"
                    )
                if gpw_detail_count != 0:
                    failures.append(f"{label}: US market view unexpectedly contains GPW ticket panel")

                detail_widths = card_widths(page, "#str-market-us .str-position")
                if detail_widths and min(detail_widths) < 300:
                    failures.append(f"{label}: detailed ticket too narrow: {min(detail_widths)}px")

                # Return to overview, then the generic ticket button must show all tickets.
                page.locator("[data-back-overview]").click()
                page.wait_for_selector(".str-position-overview-grid", timeout=5000)
                all_us_visible = 0
                if total:
                    page.locator("[data-show-details]").click()
                    page.wait_for_selector("#str-market-us", timeout=5000)
                    all_us_visible = visible_count(page, "#str-market-us .str-position[data-position-symbol]")
                    for market, count in counts.items():
                        if visible_count(page, f"#str-market-{market.lower()} .str-position[data-position-symbol]") != count:
                            failures.append(f"{label}: all-ticket count mismatch for {market}")
                elif page.locator("[data-show-details]").count():
                    failures.append(f"{label}: empty portfolio offers open tickets")

                overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                if overflow > 2:
                    failures.append(f"{label}: page horizontal overflow {overflow}px")

                metric_overflows = text_overflow_count(page, "#str-market-us .str-position .str-metrics strong")
                if metric_overflows:
                    failures.append(f"{label}: {metric_overflows} metric values overflow their tiles")

                pnl_outside = child_outside_card_count(page, "#str-market-us .str-position .str-pnl")
                if pnl_outside:
                    failures.append(f"{label}: {pnl_outside} P&L panels escape their ticket boundary")

                pnl_text_overflows = text_overflow_count(page, "#str-market-us .str-position .str-pnl")
                if pnl_text_overflows:
                    failures.append(f"{label}: {pnl_text_overflows} P&L panels contain clipped text")

                detail_shot = SHOT_DIR / f"stock-trading-details-{label}.png"
                page.screenshot(path=str(detail_shot), full_page=True)
                rows.append({
                    "case": label,
                    "hero_nav_rects": nav_rects,
                    "motto": motto,
                    "overview_total": overview_total,
                    "overview_visible": overview_visible,
                    "us_overview_positions": us_overview,
                    "overview_card_widths": summary_widths,
                    "us_market_detail_visible": us_detail_visible,
                    "detail_card_widths": detail_widths,
                    "all_ticket_us_visible": all_us_visible,
                    "horizontal_overflow_px": overflow,
                    "metric_overflow_count": metric_overflows,
                    "pnl_outside_card_count": pnl_outside,
                    "pnl_text_overflow_count": pnl_text_overflows,
                    "overview_screenshot": str(overview_shot.relative_to(ROOT)),
                    "detail_screenshot": str(detail_shot.relative_to(ROOT)),
                })
            finally:
                page.close()


def run() -> int:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    failures, rows = [], []
    portfolio = json.loads(PORTFOLIO_PATH.read_text(encoding="utf-8"))
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            for scenario in ("canonical", "flat", "open"):
                payload = copy.deepcopy(portfolio)
                context = browser.new_context()
                try:
                    if scenario != "canonical":
                        for market, symbol in (("GPW", "AUDIT.WA"), ("US", "FIXTURE")):
                            payload["markets"][market]["open_positions"] = [] if scenario == "flat" else [{
                                "symbol": symbol, "ticker": symbol, "status": "OPEN", "entry": 100,
                                "current_mark": {"price": 102}, "quantity": 50, "entry_notional": 5000,
                                "target_position_notional": 5000, "market": market,
                            }]
                        context.route("**/data/investments/stock_trading_portfolio.json*",
                                      lambda route: route.fulfill(json=payload))
                    audit_case(context, payload, scenario, failures, rows)
                finally:
                    context.close()
        finally:
            browser.close()

    report = {
        "schema_version": "stock-trading-ui-audit-v2",
        "passed": not failures,
        "failures": failures,
        "cases": rows,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(run())
