from __future__ import annotations

import unittest

from scripts.finalize_portfolio_10k_html import CANONICAL_VERSIONS, TOURNAMENT_ASSETS, finalize_text


class Portfolio10kHtmlFinalizerTests(unittest.TestCase):
    def test_strips_legacy_tournament_and_normalizes_protected_assets(self) -> None:
        source = (
            '<html><body><button data-tab="agents">AI</button><a href="#agents">AI</a>'
            '<article class="dash-card agents-wide"><div id="agents-preview"></div></article>'
            '<section class="i10k-panel" data-panel="agents"><div id="agent-cards"></div></section>'
            '<section class="i10k-panel" data-panel="overview">10K</section>'
            '<script src="/scripts/portfolio-10k-dashboard.js?v=8" defer></script>'
            + ''.join(f'<script src="/scripts/{name}?v=old" defer></script>' for name in TOURNAMENT_ASSETS)
            + '<script src="/scripts/portfolio-10k-navigation-guard.js?v=3" defer></script>'
            '<script src="/scripts/portfolio-10k-navigation-guard.js?v=5" defer></script>'
            '</body></html>'
        )
        out = finalize_text(source)
        for name in TOURNAMENT_ASSETS:
            self.assertNotIn(name, out)
        for marker in ('data-tab="agents"', 'data-panel="agents"', 'href="#agents"', 'agents-preview', 'agent-cards'):
            self.assertNotIn(marker, out)
        self.assertIn('data-panel="overview"', out)
        self.assertIn(f'portfolio-10k-dashboard.js?v={CANONICAL_VERSIONS["portfolio-10k-dashboard.js"]}', out)
        self.assertEqual(out.count('portfolio-10k-navigation-guard.js'), 1)
        self.assertTrue(out.endswith(f'<script src="/scripts/portfolio-10k-navigation-guard.js?v={CANONICAL_VERSIONS["portfolio-10k-navigation-guard.js"]}" defer></script></body></html>'))
        self.assertEqual(finalize_text(out), out)

    def test_missing_tournament_assets_are_never_restored(self) -> None:
        out = finalize_text('<html><body></body></html>')
        for name in TOURNAMENT_ASSETS:
            self.assertNotIn(name, out)
        self.assertEqual(out.count('portfolio-10k-navigation-guard.js'), 1)


if __name__ == '__main__':
    unittest.main()
