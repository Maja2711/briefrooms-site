import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_intraday_risk_exits as risk


class BTCReplay(unittest.TestCase):
    def test_replay(self):
        start = risk.datetime(2026, 12, 16, 16, tzinfo=risk.UTC)
        end = start + 3 * risk.BAR
        ticker = risk.PricePoint(end, 42732, "Coinbase")
        def bar(i, low, high=43000):
            return risk.PriceBar(start + i * risk.BAR, high, low, "test")
        for primary, yahoo, expected, conflict in [
            ([], [bar(1, 42450)], "take_profit", False),
            ([bar(2, 42600, 50100)], [bar(1, 42450)], "take_profit", False),
            ([bar(1, 42600)], [bar(1, 42450)], None, True),
            ([], [bar(1, 42450, 50100)], "stop_loss", False),
            ([], [bar(0, 42000), bar(3, 42000), bar(4, 42000)], None, False),
            ([bar(1, 42000)], [], "take_profit", False),
        ]:
            with self.subTest(primary=primary, yahoo=yahoo), patch.object(
                risk, "fetch_coinbase_bars", return_value=primary
            ), patch.object(risk, "fetch_coinbase_ticker", return_value=ticker), patch.object(
                risk, "fetch_yahoo_bars", return_value=yahoo
            ):
                diag = {}
                hit, errors, _ = risk._btc_evidence(start, end, "short", 49832.73, 42469.09, diag)
                self.assertEqual(errors, [])
                self.assertEqual(hit and hit[0], expected)
                self.assertEqual(diag["same_bar_disagreement"], conflict)
