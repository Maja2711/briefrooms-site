"""Deterministic tests for prospective EUR/USD Daily H1 range exits."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from scripts.belief_market_data_adapter import Bar
from scripts import daily_eurusd_range_exit as range_exit
from scripts import daily_eurusd_lifecycle as lifecycle
from scripts import daily_eurusd_spot_v14 as v14

UTC = timezone.utc
START = datetime(2026, 10, 22, 0, tzinfo=UTC)
OPENED = START + timedelta(hours=24)


def bar(stamp, close, *, low=None, high=None, opened=None):
    return Bar(timestamp=stamp, open=close if opened is None else opened, close=close,
               high=close if high is None else high,
               low=close if low is None else low)


def history(*, last=1.1004, trend=False, complete=True):
    rows = []
    for hour in range(24):
        price = (1.1000 + 0.00035 * hour
                 if trend else 1.1000 + (0.00025 if hour % 2 else -0.00025))
        for minute in range(60 if complete else 10):
            rows.append(bar(START + timedelta(hours=hour, minutes=minute), price))
    for minute in range(31):
        rows.append(bar(OPENED + timedelta(minutes=minute), last))
    return rows


def position(direction="LONG", *, entry=None):
    if direction == "LONG":
        entry = 1.0995 if entry is None else entry
        stop, target = entry - 0.00318, entry + 0.00400
    else:
        entry = 1.1009 if entry is None else entry
        stop, target = entry + 0.00318, entry - 0.00400
    return {
        "status": "OPEN", "direction": direction, "trade_id": "range-test-" + direction,
        "opened_at": OPENED.isoformat().replace("+00:00", "Z"),
        "expires_at": (OPENED + timedelta(hours=24)).isoformat().replace("+00:00", "Z"),
        "entry": entry, "stop": stop, "target": target,
        "entry_score": 70.0, "entry_confidence": 0.5,
    }


class RangeAwareProductionExitTests(unittest.TestCase):
    def assess(self, pos, rows, when=None):
        return range_exit.assess(
            pos, rows, when or rows[-1].timestamp,
            exit_price_at_mid=lifecycle.execution_risk_price,
        )

    def test_profitable_long_exits_near_upper_band_in_range(self):
        rows = history()
        signal = self.assess(position(), rows)
        self.assertTrue(signal["close"], signal)
        self.assertEqual(signal["regime"], "RANGE")
        self.assertGreaterEqual(signal["profit_pips"], 7)
        exit_trade = v14.evaluate_position(position(), rows, rows[-1].timestamp)
        self.assertIsNotNone(exit_trade)
        self.assertEqual(exit_trade["exit_reason"], "DYNAMIC_RANGE_PROFIT_EXIT")
        self.assertGreater(exit_trade["r_multiple"], 0)
        self.assertEqual(exit_trade["monitor"]["dynamic_exit"]["policy"], "H1_RANGE_AWARE_V1")

    def test_profitable_short_exits_near_lower_band_in_range(self):
        rows = history(last=1.1000)
        signal = self.assess(position("SHORT"), rows)
        self.assertTrue(signal["close"], signal)
        trade = v14.evaluate_position(position("SHORT"), rows, rows[-1].timestamp)
        self.assertEqual(trade["exit_reason"], "DYNAMIC_RANGE_PROFIT_EXIT")
        self.assertGreater(trade["r_multiple"], 0)

    def test_trending_h1_stays_with_original_exit_logic(self):
        rows = history(last=1.1080, trend=True)
        pos = position(entry=1.1071)
        signal = self.assess(pos, rows)
        self.assertFalse(signal["close"], signal)
        self.assertEqual(signal["reason"], "trend_or_unreliable_range")

    def test_incomplete_h1_falls_back_to_legacy(self):
        rows = history(complete=False)
        signal = self.assess(position(), rows)
        self.assertFalse(signal["close"])
        self.assertEqual(signal["reason"], "insufficient_complete_h1")

    def test_insufficient_profit_does_not_force_exit(self):
        rows = history(last=1.1004)
        signal = self.assess(position(entry=1.1002), rows)
        self.assertFalse(signal["close"])
        self.assertEqual(signal["reason"], "not_profitable_near_outer_band")

    def test_future_bars_not_used(self):
        rows = history()
        asof = rows[-1].timestamp
        expected = self.assess(position(), rows, asof)
        rows.append(bar(asof + timedelta(hours=1), 1.1400))
        observed = self.assess(position(), rows, asof)
        self.assertEqual(expected, observed)

    def test_hard_stop_loss_priority_over_range_profit(self):
        rows = history()
        last = rows[-1]
        rows[-1] = bar(last.timestamp, 1.1004, low=1.0960)
        trade = v14.evaluate_position(position(), rows, last.timestamp)
        self.assertEqual(trade["exit_reason"], "STOP_LOSS")

    def test_closed_h1_age_must_be_recent(self):
        rows = history()[:-30]
        now = rows[-1].timestamp + timedelta(hours=3)
        signal = self.assess(position(), rows, now)
        self.assertFalse(signal["close"])

    def test_sparse_history_cannot_authorize_discretionary_loss(self):
        rows = [
            bar(OPENED, 1.1000),
            bar(OPENED + timedelta(minutes=20), 1.0970),
            bar(OPENED + timedelta(minutes=30), 1.0969),
        ]
        self.assertIsNone(v14.evaluate_position(position(), rows, rows[-1].timestamp))
        rows.append(bar(OPENED+timedelta(minutes=31),1.0960))
        self.assertEqual("STOP_LOSS", v14.evaluate_position(position(),rows,rows[-1].timestamp)["exit_reason"])


    def test_live_h1_range_outer_band_allows_only_belief_aligned_bounce(self):
        from scripts import daily_eurusd_bollinger_h1 as h1
        now = OPENED + timedelta(hours=40)
        candles = []
        for index in range(40):
            price = 1.1000 + (0.0006 if index % 2 else -0.0006)
            for minute in (0, 30):
                candles.append(bar(OPENED + timedelta(hours=index, minutes=minute), price))
        baseline = h1.evaluate(candles, "LONG", now)
        self.assertTrue(baseline["range_structure"], baseline)
        self.assertFalse(baseline["allowed"])  # no completed 1m evidence
        lower = baseline["lower"]
        sample = [bar(now - timedelta(minutes=6 - i), lower + .00002) for i in range(6)]
        sample[-1] = bar(now - timedelta(minutes=1), lower + .00010)
        confirmed = h1.evaluate(candles, "LONG", now, minute_bars=sample)
        self.assertTrue(confirmed["allowed"], confirmed)
        self.assertEqual(confirmed["reason"], "h1_range_outer_band_bounce")
        self.assertFalse(h1.evaluate(candles, "SHORT", now, minute_bars=sample)["allowed"])

    def test_incomplete_minute_cannot_authorize_range_entry(self):
        from scripts import daily_eurusd_bollinger_h1 as h1
        now = OPENED + timedelta(hours=40)
        candles = []
        for index in range(40):
            price = 1.1000 + (0.0006 if index % 2 else -0.0006)
            for minute in (0, 30):
                candles.append(bar(OPENED + timedelta(hours=index, minutes=minute), price))
        lower = h1.evaluate(candles, "LONG", now)["lower"]
        minute = [bar(now - timedelta(minutes=6 - i), lower + .00002) for i in range(6)]
        minute[-1] = bar(now, lower + .00010)  # uncompleted candle: forbidden
        proof = h1.evaluate(candles, "LONG", now, minute_bars=minute)
        self.assertFalse(proof["range_edge_entry"]["allowed"])

    def test_early_rpace_grace_only_for_new_verified_band_position(self):
        now = OPENED + timedelta(minutes=10)
        pos = position("LONG", entry=1.1000)
        pos["opened_at"] = OPENED.isoformat().replace("+00:00", "Z")
        proof = {"range_structure": True, "range_edge_entry": {
            "allowed": True, "direction": "LONG", "lower": 1.0990, "upper": 1.1010}}
        pos["decision_manifest"] = {"execution_admission": {"bollinger_h1": proof}}
        minutes = [bar(now - timedelta(minutes=3-i), 1.0998) for i in range(3)]
        self.assertTrue(v14._range_edge_whipsaw_grace(pos, minutes, now, -.40))
        self.assertFalse(v14._range_edge_whipsaw_grace(pos, minutes, now, -.71))
        pos.pop("decision_manifest")
        self.assertFalse(v14._range_edge_whipsaw_grace(pos, minutes, now, -.40))

    def test_range_break_cancels_rpace_grace(self):
        now = OPENED + timedelta(minutes=10)
        pos = position("SHORT", entry=1.1000)
        pos["opened_at"] = OPENED.isoformat().replace("+00:00", "Z")
        pos["decision_manifest"] = {"execution_admission": {"bollinger_h1": {
            "range_structure": True, "range_edge_entry": {
                "allowed": True, "direction": "SHORT", "lower": 1.0990, "upper": 1.1010}}}}
        minutes = [bar(now - timedelta(minutes=3-i), 1.1030) for i in range(3)]
        self.assertFalse(v14._range_edge_whipsaw_grace(pos, minutes, now, -.40))



class MA30StructureLessonTests(unittest.TestCase):
    def fixture(self, *, side="SHORT", current=1.0998, close_h1=None, next_open=None):
        # Owner lesson: price moves adversely within the favorable half band.
        # All timestamps are minute opens. No future OHLC is needed.
        anchor=START+timedelta(hours=32)
        rows=[]
        for h in range(32):
            px=1.1+(.0008 if h%2 else -.0008)
            for m in range(60):
                rows.append(bar(START+timedelta(hours=h,minutes=m),px))
        transform=lambda p: p if side=="SHORT" else 2.2-p
        opened=anchor+timedelta(minutes=10)
        pos=position(side,entry=transform(1.0990))
        pos.update(opened_at=opened.isoformat(),
                   stop=transform(1.1010),target=transform(1.0950))
        n=60 if next_open is not None else 31
        for m in range(n):
            px=1.0990+(current-1.0990)*max(0,m-10)/max(1,n-11)
            if m==59 and close_h1 is not None:
                px=close_h1
            rows.append(bar(anchor+timedelta(minutes=m),px))
        if next_open is not None:
            rows.append(bar(anchor+timedelta(hours=1),next_open))
        if side=="LONG":
            rows=[bar(b.timestamp,transform(b.close),
                      low=transform(b.high),high=transform(b.low)) for b in rows]
        return pos,rows,rows[-1].timestamp+timedelta(minutes=1)

    def test_short_and_long_hold_inside_favorable_half_despite_negative_rpace(self):
        for side in ("SHORT","LONG"):
            with self.subTest(side=side):
                p,rows,now=self.fixture(side=side)
                evidence=range_exit.assess_ma30_structure(p,rows,now)
                self.assertTrue(evidence["available"],evidence)
                self.assertFalse(evidence["confirmed"],evidence)
                self.assertIsNone(v14.evaluate_position(p,rows,now))

    def test_completed_close_and_next_h1_open_confirm_invalidation_both_sides(self):
        for side in ("SHORT","LONG"):
            with self.subTest(side=side):
                p,rows,now=self.fixture(side=side,current=1.1002,
                    close_h1=1.1002,next_open=1.1003)
                evidence=range_exit.assess_ma30_structure(p,rows,now)
                self.assertTrue(evidence["confirmed"],evidence)
                trade=v14.evaluate_position(p,rows,now)
                self.assertEqual("DYNAMIC_H1_MA30_STRUCTURE_EXIT",trade["exit_reason"])
                self.assertEqual(now,datetime.fromisoformat(trade["closed_at"].replace("Z","+00:00")))
                self.assertAlmostEqual(rows[-1].close,trade["exit_price"],places=5)
                self.assertFalse(trade["monitor"]["dynamic_exit"]["execution_authority"])

    def test_intrahour_cross_and_reopening_back_inside_without_fresh_cross(self):
        for side in ("SHORT","LONG"):
            p,rows,now=self.fixture(side=side,current=1.0998)
            transform=lambda px: px if side=="SHORT" else 2.2-px
            rows[-2]=bar(rows[-2].timestamp,transform(1.0998))
            rows[-1]=bar(rows[-1].timestamp,transform(1.1002))
            self.assertFalse(range_exit.assess_ma30_structure(p,rows,now)["confirmed"])
            trade=v14.evaluate_position(p,rows,now)
            self.assertEqual("DYNAMIC_H1_MA30_STRUCTURE_EXIT",trade["exit_reason"])
            self.assertEqual("DAILY_MA30_INTRAHOUR_CROSS_V1",trade["monitor"]["dynamic_exit"]["policy"])
            self.assertFalse(range_exit.assess_ma30_intrahour(p,rows,now-timedelta(seconds=1))["confirmed"])
            self.assertFalse(range_exit.assess_ma30_intrahour(p,rows,now+timedelta(minutes=3))["confirmed"])
            # Recover a cross with the current mark, not the old crossing price.
            rows.append(bar(rows[-1].timestamp+timedelta(minutes=1),transform(1.0998)))
            proof=range_exit.assess_ma30_intrahour(p,rows,now+timedelta(minutes=1))
            self.assertTrue(proof["confirmed"])
            self.assertAlmostEqual(proof["mark_price"],rows[-1].close)
            # Entry already on adverse side does not arm a crossover.
            p["opened_at"]=rows[-3].timestamp.isoformat()
            rows[-3]=bar(rows[-3].timestamp,transform(1.1001))
            self.assertFalse(range_exit.assess_ma30_intrahour(p,rows,now+timedelta(minutes=1))["confirmed"])
        p,rows,now=self.fixture(current=1.1002,close_h1=1.1002,next_open=1.0998)
        self.assertFalse(range_exit.assess_ma30_structure(p,rows,now)["confirmed"])
        # A fresh signal from the preceding hour may be recovered on the
        # actual new mark, not a fictional old fill.
        proof=range_exit.assess_ma30_intrahour(p,rows,now)
        if proof["confirmed"]:
            self.assertEqual(now.isoformat(),proof["mark_completed_at"])

    def test_open_confirms_immediately_but_unfinished_mark_cannot_execute(self):
        p,rows,now=self.fixture(current=1.1002,close_h1=1.1002,next_open=1.1003)
        evidence=range_exit.assess_ma30_structure(p,rows,now-timedelta(seconds=1))
        self.assertTrue(evidence["confirmed"],evidence)
        self.assertFalse(evidence["execution_ready"])
        self.assertFalse(range_exit.assess_ma30_structure(p,rows[:-1],now)["confirmed"])
        stale=range_exit.assess_ma30_structure(p,rows,now+timedelta(minutes=3))
        self.assertTrue(stale["confirmed"])
        self.assertFalse(stale["execution_ready"])

    def test_adverse_open_is_decisive_even_after_gap_and_recross(self):
        for side in ("SHORT","LONG"):
            p,rows,now=self.fixture(side=side,current=1.0998,
                close_h1=1.0998,next_open=1.1003)
            op=rows[-1].open
            close=1.0998 if side=="SHORT" else 1.1002
            rows[-1]=bar(rows[-1].timestamp,close,opened=op,
                         low=min(op,close),high=max(op,close))
            evidence=range_exit.assess_ma30_structure(p,rows,now)
            self.assertTrue(evidence["execution_ready"],evidence)
            trade=v14.evaluate_position(p,rows,now)
            self.assertEqual("DYNAMIC_H1_MA30_STRUCTURE_EXIT",trade["exit_reason"])
            self.assertAlmostEqual(close,trade["exit_price"],places=5)

    def test_hard_stop_remains_first_even_with_confirmed_break(self):
        p,rows,now=self.fixture(current=1.1002,close_h1=1.1002,next_open=1.1003)
        rows[-1]=bar(rows[-1].timestamp,rows[-1].close,high=p["stop"]+.0001)
        self.assertEqual("STOP_LOSS",v14.evaluate_position(p,rows,now)["exit_reason"])

    def test_favorable_outer_band_profit_still_available_after_holding(self):
        p,rows,now=self.fixture(current=1.0998)
        self.assertIsNone(v14.evaluate_position(p,rows,now))
        # Price later reaches the favorable lower band. Existing profit
        # realization remains allowed without an adverse MA30 crossing.
        p["entry"]=1.0992
        for m in range(31,51):
            rows.append(bar(rows[0].timestamp+timedelta(hours=32,minutes=m),1.09835))
        now=rows[-1].timestamp+timedelta(minutes=1)
        result=v14.evaluate_position(p,rows,now)
        self.assertIsNotNone(result)
        self.assertGreater(result["r_multiple"],0)
        self.assertIn(result["exit_reason"],{"DYNAMIC_RANGE_PROFIT_EXIT",
                     "DYNAMIC_H1_BOLLINGER_EXTREME_PROFIT_EXIT"})


if __name__ == "__main__":
    unittest.main()
