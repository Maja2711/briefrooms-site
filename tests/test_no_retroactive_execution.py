#!/usr/bin/env python3
from __future__ import annotations

import unittest
from datetime import datetime, timezone

from scripts.no_retroactive_execution import (
    RetroactiveExecutionError,
    assert_live_decision,
    assert_live_fill,
    assert_recovery_execution_allowed,
    assert_shadow_cannot_publish_live,
)

from scripts.verify_no_retroactive_execution import (
    _is_eurusd_open_summary,
    _path_is_canonical,
    _path_is_non_live,
)

UTC = timezone.utc
RUN = datetime(2026, 9, 17, 19, 19, tzinfo=UTC)


class NoRetroactiveExecutionTests(unittest.TestCase):
    def test_preexisting_sealed_weekly_plan_is_not_a_backdated_decision(self):
        import copy
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from scripts import verify_no_retroactive_execution as guard
        from scripts import wes_decision_ledger as ledger
        prior_at = "2026-09-17T18:50:00Z"
        entry_at = "2026-09-17T19:20:00Z"
        expiry = "2026-09-17T19:50:00Z"
        path = "data/investments/weekly/2026-W38.json"
        admission = {"version": "WEEKLY_PAPER_PARTICIPATION_V1", "passed": True}
        decision = {"direction": "short", "strategy_id": "weekly_trend", "execution_authority": "champion_execution",
                    "weekly_paper_participation": {"policy": "WEEKLY_PAPER_PARTICIPATION_V1", "paper_only": True},
                    "directional_admission": admission}
        plan = {"direction": "short", "instrument_id": "eurusd", "execution_mode": "market_now",
                "entry_not_before": prior_at, "expires_at": expiry}
        with tempfile.TemporaryDirectory() as folder:
            ledger_path = Path(folder) / "ledger.json"
            pending = ledger.append_frozen_decision({"decided_at": prior_at, "decision": decision,
                "entry_price_plan": plan}, week_id="2026-W38", instrument_id="eurusd", path=ledger_path)
            baseline_ledger = ledger.verify_ledger(ledger_path)
        before = {"week_id": "2026-W38", "instruments": [{"instrument_id": "eurusd", "entry_price": None,
                   "pending_entry_decision": pending, "wes_entry_authorization": {
                       "authorized_at": prior_at, "expires_at": expiry, "directional_admission_passed": True,
                       "candidate": {"direction": "short", "strategy_id": "weekly_trend", "directional_admission": admission}}}]}
        row = {"instrument_id": "eurusd", "direction": "short", "entry_price": 1.1, "entry_captured_at": entry_at,
               "entry_decision_at": prior_at, "entry_decision_id": pending["decision_id"],
               "entry_decision_payload_hash": pending["payload_hash"], "entry_decision_ledger_record_hash": pending["ledger_record_hash"],
               "entry_price_plan_frozen": plan, "execution_price_engine": {"verified": True, "status": "VERIFIED",
                   "direction": "short", "mode": "MARKET_NOW", "execution_price": 1.1, "observed_at": entry_at, "checked_at": entry_at}}
        def verify(candidate, baseline=before, chain=baseline_ledger, filepath=path):
            with patch.object(guard, "_load_worktree", return_value={"week_id": "2026-W38", "instruments": [candidate]}), \
                 patch.object(guard, "_load_ref", side_effect=lambda p, ref: chain if p.endswith("wes_decision_ledger.json") else baseline):
                return guard.verify_file(filepath, "HEAD", RUN)
        self.assertEqual([], verify(row))
        # No current-run-claimed flag, mismatched hash, stale fill, wrong price,
        # expired authorization, or missing baseline ledger may pass.
        for field, value in (("entry_decision_id", "wrong"), ("entry_decision_payload_hash", "wrong"),
                             ("entry_decision_ledger_record_hash", "wrong"), ("entry_price", 1.2)):
            with self.subTest(field=field):
                self.assertTrue(verify({**row, field: value}))
        self.assertTrue(verify(row, chain=None))
        tampered = copy.deepcopy(baseline_ledger)
        tampered["records"][0]["payload"]["decided_at"] = entry_at
        self.assertTrue(verify(row, chain=tampered))
        self.assertTrue(verify(row, baseline={"week_id": "2026-W38", "instruments": []}))
        bad = copy.deepcopy(before)
        bad["instruments"][0]["wes_entry_authorization"]["expires_at"] = "2026-09-17T19:10:00Z"
        self.assertTrue(verify(row, baseline=bad))
        stale = {**row, "entry_captured_at": prior_at, "execution_price_engine": {**row["execution_price_engine"], "observed_at": prior_at}}
        self.assertTrue(verify(stale))
        self.assertTrue(verify(row, filepath="data/investments/eurusd_daily_spot.json"))

    def test_exact_sp500_incident_is_blocked(self):
        with self.assertRaises(RetroactiveExecutionError):
            assert_live_fill(
                decision_at="2026-09-14T17:40:55+02:00",
                entry_at="2026-09-14T17:45:00+02:00",
                run_started_at=RUN,
                fill_persisted_before_run=False,
                decision_persisted_before_run=False,
                mode="LIVE",
            )

    def test_old_preexisting_decision_cannot_receive_historical_fill_later(self):
        with self.assertRaises(RetroactiveExecutionError):
            assert_live_fill(
                decision_at="2026-09-14T17:40:55+02:00",
                entry_at="2026-09-14T17:45:00+02:00",
                run_started_at=RUN,
                fill_persisted_before_run=False,
                decision_persisted_before_run=True,
                mode="LIVE",
            )

    def test_old_preexisting_decision_may_execute_prospectively(self):
        assert_live_fill(
            decision_at="2026-09-14T17:40:55+02:00",
            entry_at="2026-09-17T21:10:00+02:00",
            run_started_at=RUN,
            fill_persisted_before_run=False,
            decision_persisted_before_run=True,
            mode="LIVE",
        )

    def test_current_decision_and_current_fill_pass(self):
        assert_live_fill(
            decision_at="2026-09-17T21:18:00+02:00",
            entry_at="2026-09-17T21:20:00+02:00",
            run_started_at=RUN,
            fill_persisted_before_run=False,
            decision_persisted_before_run=False,
            mode="LIVE",
        )

    def test_new_old_decision_is_blocked_even_before_fill(self):
        with self.assertRaises(RetroactiveExecutionError):
            assert_live_decision(
                decision_at="2026-09-14T17:40:55+02:00",
                run_started_at=RUN,
                persisted_before_run=False,
                mode="LIVE",
            )

    def test_existing_fill_is_grandfathered(self):
        assert_live_fill(
            decision_at="2026-09-14T17:40:55+02:00",
            entry_at="2026-09-14T17:45:00+02:00",
            run_started_at=RUN,
            fill_persisted_before_run=True,
            decision_persisted_before_run=True,
            mode="LIVE",
        )

    def test_shadow_replay_can_use_historical_time(self):
        assert_live_fill(
            decision_at="2020-01-01T10:00:00+00:00",
            entry_at="2020-01-01T10:05:00+00:00",
            run_started_at=RUN,
            fill_persisted_before_run=False,
            decision_persisted_before_run=False,
            mode="SHADOW",
        )

    def test_shadow_cannot_publish_live(self):
        with self.assertRaises(RetroactiveExecutionError):
            assert_shadow_cannot_publish_live(source_mode="SHADOW", target_mode="LIVE")

    def test_recovery_cannot_create_new_live_fill(self):
        with self.assertRaises(RetroactiveExecutionError):
            assert_recovery_execution_allowed(recovery_mode=True, fill_persisted_before_run=False, mode="LIVE")

    def test_brace_analysis_json_is_explicitly_non_executable(self):
        path = "data/portfolio10k/analysis.json"
        self.assertTrue(_path_is_non_live(path))
        self.assertFalse(_path_is_canonical(path, {"optimization": {"rebalance_plan": [{"action": "OPEN"}]}}))

    def test_brace_immutable_baseline_is_non_executable_benchmark(self):
        path = "data/portfolio10k/baseline_portfolio.json"
        self.assertTrue(_path_is_non_live(path))
        self.assertFalse(_path_is_canonical(path, {"positions": [{"status": "active", "entry_price": 100.0}]}))

    def test_brace_paper_portfolio_remains_canonical_execution_state(self):
        path = "data/portfolio10k/paper_portfolio.json"
        self.assertFalse(_path_is_non_live(path))
        self.assertTrue(_path_is_canonical(path, {"positions": []}))

    def test_eurusd_root_open_snapshot_is_not_a_second_execution(self):
        summary = {
            "status": "OPEN",
            "direction": "SHORT",
            "entry": 1.1801,
            "stop": 1.1841,
            "target": 1.1729,
            "metadata": {
                "position": {
                    "status": "OPEN",
                    "direction": "SHORT",
                    "opened_at": "2026-09-22T10:14:50Z",
                    "entry": 1.1801,
                    "stop": 1.1841,
                    "target": 1.1729,
                }
            },
        }
        self.assertTrue(
            _is_eurusd_open_summary("data/investments/eurusd_daily_spot.json", "$", summary)
        )
        self.assertFalse(
            _is_eurusd_open_summary("data/investments/eurusd_daily_spot.json", "$.metadata.position", summary["metadata"]["position"])
        )
        self.assertFalse(
            _is_eurusd_open_summary("data/investments/wes_report.json", "$", summary)
        )

    def test_eurusd_summary_mismatch_still_fails_closed(self):
        summary = {
            "status": "OPEN",
            "direction": "SHORT",
            "entry": 1.1801,
            "stop": 1.1841,
            "target": 1.1729,
            "metadata": {
                "position": {
                    "status": "OPEN",
                    "direction": "SHORT",
                    "opened_at": "2026-09-22T10:14:50Z",
                    "entry": 1.1802,
                    "stop": 1.1841,
                    "target": 1.1729,
                }
            },
        }
        self.assertFalse(
            _is_eurusd_open_summary("data/investments/eurusd_daily_spot.json", "$", summary)
        )

    def test_entry_before_decision_is_blocked(self):
        with self.assertRaises(RetroactiveExecutionError):
            assert_live_fill(
                decision_at="2026-09-17T21:18:00+02:00",
                entry_at="2026-09-17T21:17:00+02:00",
                run_started_at=RUN,
                fill_persisted_before_run=False,
                decision_persisted_before_run=False,
                mode="LIVE",
            )


if __name__ == "__main__":
    unittest.main()
