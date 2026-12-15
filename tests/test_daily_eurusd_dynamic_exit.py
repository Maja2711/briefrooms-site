from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from scripts.belief_market_data_adapter import Bar
from scripts import daily_eurusd_spot_v14 as v14

UTC = timezone.utc
OPENED = datetime(2026, 8, 24, 9, 0, tzinfo=UTC)


def position(direction: str = "LONG") -> dict:
    if direction == "LONG":
        entry, stop, target = 1.10000, 1.09000, 1.11800
    else:
        entry, stop, target = 1.10000, 1.11000, 1.08200
    return {
        "schema_version": "eurusd-daily-position-v1",
        "trade_id": f"test-{direction.lower()}",
        "status": "OPEN",
        "direction": direction,
        "opened_at": OPENED.isoformat().replace("+00:00", "Z"),
        "expires_at": (OPENED + timedelta(hours=24)).isoformat().replace("+00:00", "Z"),
        "entry": entry,
        "stop": stop,
        "target": target,
        "entry_score": 65.0 if direction == "LONG" else 35.0,
        "entry_confidence": 0.3,
        "entry_components": {},
        "entry_weights": {},
        "engine_version": "test",
    }


def bar(hours: float, close: float, *, high: float | None = None, low: float | None = None) -> Bar:
    return Bar(
        timestamp=OPENED + timedelta(hours=hours),
        open=close,
        high=close if high is None else high,
        low=close if low is None else low,
        close=close,
    )


class DailyEURUSDDynamicExitTests(unittest.TestCase):
    def test_existing_24h_position_is_upgraded_to_soft_24h_hard_27h(self):
        upgraded = v14.normalize_position(position())
        self.assertEqual(upgraded["soft_expires_at"], "2026-08-25T09:00:00Z")
        self.assertEqual(upgraded["expires_at"], "2026-08-25T12:00:00Z")
        self.assertEqual(upgraded["dynamic_exit_policy"], "R_PACE_V1")

    def test_generic_profit_giveback_without_h1_confirmation_holds(self):
        bars = [
            bar(0, 1.1000),
            bar(3, 1.1070, high=1.1080),
            bar(5, 1.1060),
            bar(6, 1.1035),
        ]
        pos = v14.normalize_position(position("LONG"))
        diag = v14.dynamic_exit_diagnostics(pos,bars,bars[-1].timestamp)
        self.assertGreaterEqual(diag["giveback_r"], 0.25)
        self.assertGreater(diag["current_r"],0)
        self.assertIsNone(v14.evaluate_position(pos,bars,bars[-1].timestamp))

    def test_losing_long_without_h1_confirmation_holds(self):
        bars = [
            bar(0, 1.1000),
            bar(3, 1.0990),
            bar(5, 1.0980),
            bar(6, 1.0960),
        ]
        pos = v14.normalize_position(position("LONG"))
        diag = v14.dynamic_exit_diagnostics(pos,bars,bars[-1].timestamp)
        self.assertLessEqual(diag["current_r"],v14.LOSS_CONTAINMENT_R)
        self.assertGreater(diag["current_r"],-1.0)
        self.assertIsNone(v14.evaluate_position(pos,bars,bars[-1].timestamp))

    def test_losing_short_without_h1_confirmation_holds(self):
        bars = [
            bar(0, 1.1000),
            bar(3, 1.1010),
            bar(5, 1.1020),
            bar(6, 1.1040),
        ]
        pos = v14.normalize_position(position("SHORT"))
        diag = v14.dynamic_exit_diagnostics(pos,bars,bars[-1].timestamp)
        self.assertLessEqual(diag["current_r"],v14.LOSS_CONTAINMENT_R)
        self.assertGreater(diag["current_r"],-1.0)
        self.assertIsNone(v14.evaluate_position(pos,bars,bars[-1].timestamp))

    def test_pace_deterioration_before_four_hours_not_structural_invalidation(self):
        bars = [
            bar(0, 1.1000),
            bar(1.0, 1.1010),
            bar(2.0, 1.1030),
            bar(3.0, 1.1040),
        ]
        pos = v14.normalize_position(position("SHORT"))
        diag = v14.dynamic_exit_diagnostics(pos,bars,bars[-1].timestamp)
        self.assertLess(diag["age_hours"],4.0)
        self.assertLessEqual(diag["current_r"],v14.LOSS_CONTAINMENT_R)
        self.assertIsNone(v14.evaluate_position(pos,bars,bars[-1].timestamp))

    def test_first_hour_pace_deterioration_not_structural_invalidation(self):
        bars = [
            bar(0, 1.1000),
            bar(0.20, 1.1010),
            bar(0.40, 1.1040),
        ]
        pos = v14.normalize_position(position("SHORT"))
        diag = v14.dynamic_exit_diagnostics(pos,bars,bars[-1].timestamp)
        self.assertLess(diag["age_hours"],1.0)
        self.assertLessEqual(diag["current_r"],v14.LOSS_CONTAINMENT_R)
        self.assertIsNone(v14.evaluate_position(pos,bars,bars[-1].timestamp))

    def test_large_edge_giveback_without_h1_confirmation_is_diagnostic(self):
        bars = [
            bar(0, 1.1000),
            bar(1.5, 1.0930, low=1.0920),
            bar(2.5, 1.1010, high=1.1015),
        ]
        pos = v14.normalize_position(position("SHORT"))
        diag = v14.dynamic_exit_diagnostics(pos,bars,bars[-1].timestamp)
        self.assertGreaterEqual(diag["mfe_r"],0.5)
        self.assertGreaterEqual(diag["giveback_r"],0.5)
        self.assertIsNone(v14.evaluate_position(pos,bars,bars[-1].timestamp))

    def test_soft_24h_horizon_extends_when_hold_economics_remain_positive(self):
        bars = [
            bar(0, 1.1000),
            bar(21.0, 1.1060),
            bar(23.0, 1.1085),
            bar(24.1, 1.1120),
        ]
        trade = v14.evaluate_position(position("LONG"), bars, bars[-1].timestamp)
        self.assertIsNone(trade)
        diag = v14.dynamic_exit_diagnostics(v14.normalize_position(position("LONG")), bars, bars[-1].timestamp)
        self.assertTrue(diag["soft_horizon_reached"])
        self.assertGreaterEqual(diag["hold_score"], v14.SOFT_EXTENSION_MIN_HOLD_SCORE)
        self.assertGreaterEqual(diag["tp_feasibility_ratio"], v14.SOFT_EXTENSION_MIN_FEASIBILITY)

    def test_soft_24h_horizon_closes_when_extension_is_not_justified(self):
        bars = [
            bar(0, 1.1000),
            bar(21.0, 1.1030),
            bar(23.0, 1.1020),
            bar(24.1, 1.1005),
        ]
        trade = v14.evaluate_position(position("LONG"), bars, bars[-1].timestamp)
        self.assertIsNotNone(trade)
        self.assertEqual(trade["exit_reason"], "SOFT_HORIZON_EXIT")

    def test_hard_27h_horizon_always_closes(self):
        bars = [
            bar(0, 1.1000),
            bar(24.0, 1.1020),
            bar(26.0, 1.1040),
            bar(27.0, 1.1050),
        ]
        trade = v14.evaluate_position(position("LONG"), bars, bars[-1].timestamp)
        self.assertIsNotNone(trade)
        self.assertEqual(trade["exit_reason"], "TIME_EXIT_27H")

    def test_monitor_gap_settles_at_first_hard_horizon_bar_not_later_market_move(self):
        bars = [
            bar(0, 1.1000),
            bar(26.9, 1.1010),
            bar(27.0, 1.1020),
            bar(72.0, 1.1200),
        ]
        trade = v14.evaluate_position(position("LONG"), bars, bars[-1].timestamp)
        self.assertIsNotNone(trade)
        self.assertEqual(trade["exit_reason"], "TIME_EXIT_27H")
        self.assertEqual(trade["closed_at"], "2026-08-25T12:00:00Z")
        self.assertEqual(trade["exit_price"], 1.102)
        diagnostics = trade["monitor"]["dynamic_exit"]
        self.assertEqual(diagnostics["age_hours"], 27.0)
        self.assertEqual(diagnostics["bar_timestamp"], "2026-08-25T12:00:00Z")
        self.assertEqual(diagnostics["mark_price"], 1.102)


if __name__ == "__main__":
    unittest.main()
