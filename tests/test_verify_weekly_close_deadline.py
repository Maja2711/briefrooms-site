import importlib.util
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "scripts" / "verify_weekly_close_deadline.py"
SPEC = importlib.util.spec_from_file_location("verify_weekly_close_deadline", MODULE_PATH)
assert SPEC and SPEC.loader
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)

TZ = ZoneInfo("Europe/Warsaw")


def row(**updates):
    value = {
        "instrument_id": "eurusd",
        "direction": "short",
        "entry_price": 1.15,
        "exit_price": None,
        "exit_captured_at": None,
        "trade_status": "open",
        "continuous_exposure_active": True,
        "continuous_exposure_status": "open",
        "risk_status": "open_multi_instrument_continuous_exposure",
        "pending_entry_decision": None,
    }
    value.update(updates)
    return value


def rolling_row(**updates):
    value = row(
        entry_price=1.15,
        entry_captured_at="2026-08-07T16:00:00+02:00",
        wes_early_reentry_qualified=True,
        wes_weekend_carry_allowed=True,
        wes_holding_policy="early_close_reentry_7_calendar_days",
        wes_holding_deadline_local="2026-08-14T16:00:00+02:00",
        wes_early_reentry_source_exit_at="2026-08-04T12:00:00+02:00",
    )
    value.update(updates)
    return value


def continuous_row(**updates):
    value = row(
        entry_price=1.15,
        entry_captured_at="2026-08-07T21:00:00+02:00",
        entry_decision_id="synthetic-frozen-decision",
        wes_continuous_entry_qualified=True,
        wes_weekend_carry_allowed=True,
        wes_holding_policy="wes_continuous_7_calendar_days",
        wes_holding_deadline_local="2026-08-14T21:00:00+02:00",
        wes_entry_authorization={
            "holding_policy": "wes_continuous_7_calendar_days",
            "authorized_at": "2026-08-07T20:55:00+02:00",
            "expires_at": "2026-08-07T21:55:00+02:00",
            "candidate": {"direction": "short"},
        },
    )
    value.update(updates)
    return value


def week(item, week_id="2026-W32"):
    return {
        "week_id": week_id,
        "market_window": {
            "exit_target_local": "2026-08-07T22:00:00+02:00",
        },
        "instruments": [item],
    }


class WeeklyCloseDeadlineTests(unittest.TestCase):
    def test_open_position_is_allowed_before_deadline(self):
        now = datetime(2026, 8, 7, 21, 59, tzinfo=TZ)
        self.assertEqual([], guard.lifecycle_errors(week(row()), now))

    def test_open_position_is_rejected_after_deadline(self):
        now = datetime(2026, 8, 7, 22, 1, tzinfo=TZ)
        errors = guard.lifecycle_errors(week(row()), now)
        self.assertTrue(any("has no numeric exit" in error for error in errors))
        self.assertTrue(any("continuous_exposure_active remains true" in error for error in errors))

    def test_continuous_entry_can_carry_after_friday_and_into_next_week(self):
        for day in (9, 13):
            self.assertEqual([], guard.lifecycle_errors(
                week(continuous_row()), datetime(2026, 8, day, 17, 0, tzinfo=TZ)))

    def test_continuous_position_must_close_after_seven_days(self):
        errors = guard.lifecycle_errors(
            week(continuous_row()), datetime(2026, 8, 14, 21, 1, tzinfo=TZ))
        self.assertTrue(any("has no numeric exit" in error for error in errors))

    def test_old_qualified_open_leg_remains_in_scan_but_unqualified_history_does_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            eligible = directory / "2026-W32.json"
            eligible.write_text(json.dumps(week(continuous_row())))
            legacy = directory / "2026-W31.json"
            legacy.write_text(json.dumps(week(row(), "2026-W31")))
            for i in range(33, 42):
                (directory / f"2026-W{i:02}.json").write_text(json.dumps({"instruments": []}))
            paths = guard.active_and_recent_paths(directory)
            self.assertIn(eligible, paths)
            self.assertNotIn(legacy, paths)

    def test_forged_hold_without_strength_evidence_does_not_bypass_review(self):
        item = continuous_row(position_id="leg")
        now = datetime(2026, 8, 14, 21, 5, tzinfo=TZ)
        item["wes_holding_review"] = {"policy": guard.HOLD_REVIEW_POLICY,
            **{k: item.get(k) for k in ("instrument_id", "position_id", "entry_captured_at", "direction")},
            "decision": "HOLD", "reviewed_at": now.isoformat(), "next_review_at": "2026-08-15T21:05:00+02:00",
            "champion_confirmed": True, "fresh_evidence": True}
        self.assertTrue(guard.lifecycle_errors(week(item), now))

    def test_unverified_continuous_carry_is_rejected(self):
        errors = guard.lifecycle_errors(
            week(continuous_row(wes_continuous_entry_qualified=False)),
            datetime(2026, 8, 8, 12, 0, tzinfo=TZ))
        self.assertTrue(any("has no numeric exit" in error for error in errors))

    def test_qualified_early_reentry_may_remain_open_over_weekend(self):
        now = datetime(2026, 8, 9, 14, 0, tzinfo=TZ)
        self.assertEqual([], guard.lifecycle_errors(week(rolling_row()), now))

    def test_qualified_early_reentry_may_remain_open_next_week_before_rolling_deadline(self):
        now = datetime(2026, 8, 13, 15, 59, tzinfo=TZ)
        self.assertEqual([], guard.lifecycle_errors(week(rolling_row()), now))

    def test_qualified_early_reentry_is_rejected_after_rolling_deadline(self):
        now = datetime(2026, 8, 14, 16, 1, tzinfo=TZ)
        errors = guard.lifecycle_errors(week(rolling_row()), now)
        self.assertTrue(any("has no numeric exit" in error for error in errors))
        self.assertTrue(any("2026-08-14T16:00:00" in error for error in errors))

    def test_forged_weekend_carry_without_qualification_is_rejected_at_friday_deadline(self):
        now = datetime(2026, 8, 8, 12, 0, tzinfo=TZ)
        forged = rolling_row(wes_early_reentry_qualified=False)
        errors = guard.lifecycle_errors(week(forged), now)
        self.assertTrue(any("has no numeric exit" in error for error in errors))

    def test_placeholder_exit_is_not_treated_as_a_close(self):
        now = datetime(2026, 8, 7, 22, 1, tzinfo=TZ)
        errors = guard.lifecycle_errors(week(row(exit_price="week_in_progress")), now)
        self.assertTrue(any("has no numeric exit" in error for error in errors))

    def test_closed_position_requires_consistent_closed_metadata(self):
        now = datetime(2026, 8, 7, 22, 1, tzinfo=TZ)
        closed = row(
            exit_price=1.16,
            exit_captured_at="2026-08-07T22:00:00+02:00",
            trade_status="closed",
            continuous_exposure_active=False,
            continuous_exposure_status="closed",
            risk_status="closed",
        )
        self.assertEqual([], guard.lifecycle_errors(week(closed), now))

    def test_stale_exposure_metadata_is_rejected_even_with_exit_price(self):
        now = datetime(2026, 8, 7, 22, 1, tzinfo=TZ)
        stale = row(
            exit_price=1.16,
            exit_captured_at="2026-08-07T22:00:00+02:00",
            trade_status="closed",
        )
        errors = guard.lifecycle_errors(week(stale), now)
        self.assertTrue(any("continuous_exposure_active remains true" in error for error in errors))
        self.assertTrue(any("continuous_exposure_status remains" in error for error in errors))
        self.assertTrue(any("risk_status remains" in error for error in errors))

    def test_pending_entry_is_rejected_after_deadline(self):
        now = datetime(2026, 8, 7, 22, 1, tzinfo=TZ)
        pending = row(
            entry_price=None,
            trade_status="planned",
            continuous_exposure_active=False,
            continuous_exposure_status="pending",
            risk_status="closed",
            pending_entry_decision={"decision": {"direction": "short"}},
        )
        errors = guard.lifecycle_errors(week(pending), now)
        self.assertTrue(any("pending directional entry" in error for error in errors))

    def test_missing_current_ledger_is_rejected_after_deadline(self):
        now = datetime(2026, 8, 7, 22, 1, tzinfo=TZ)
        with tempfile.TemporaryDirectory() as temp_dir:
            errors = guard.verify_directory(Path(temp_dir), now)
        self.assertTrue(any("current weekly ledger is missing" in error for error in errors))

    def test_directory_scan_accepts_a_closed_current_week(self):
        now = datetime(2026, 8, 7, 22, 1, tzinfo=TZ)
        closed = row(
            exit_price=1.16,
            exit_captured_at="2026-08-07T22:00:00+02:00",
            trade_status="closed",
            continuous_exposure_active=False,
            continuous_exposure_status="closed",
            risk_status="closed",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "2026-W32.json"
            path.write_text(json.dumps(week(closed)), encoding="utf-8")
            errors = guard.verify_directory(Path(temp_dir), now)
        self.assertEqual([], errors)


if __name__ == "__main__":
    unittest.main()
