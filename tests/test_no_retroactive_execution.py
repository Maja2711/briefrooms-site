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


    def test_wes_persisted_pending_authorization_is_not_a_retroactive_decision(self):
        import copy
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from scripts import wes_decision_ledger
        from scripts.verify_no_retroactive_execution import verify_file

        path = "data/investments/weekly/2026-W50.json"
        run = datetime(2026, 12, 8, 8, 39, 44, tzinfo=UTC)
        decided = "2026-12-08T08:19:14Z"
        filled = "2026-12-08T08:39:45Z"
        expiry = "2026-12-08T09:19:14Z"
        plan = {"instrument_id": "eurusd", "direction": "short", "execution_mode": "market_now",
                "entry_not_before": decided, "expires_at": expiry}
        basis = {"direction": "short", "authorized_at": decided, "directional_admission_passed": True}
        auth = {**basis, "candidate": {"direction": "short"}, "expires_at": expiry}
        payload = {"decided_at": decided, "decision": {"direction": "short"},
                   "entry_price_plan": plan, "authorization_basis": basis}
        with TemporaryDirectory() as tmp:
            ledger_path = Path(tmp) / "ledger.json"
            pending = wes_decision_ledger.append_frozen_decision(
                payload, week_id="2026-W50", instrument_id="eurusd", path=ledger_path
            )
            ledger = json.loads(ledger_path.read_text())
        before = {"week_id": "2026-W50", "instruments": [{
            "instrument_id": "eurusd", "trade_status": "pending", "direction": "short",
            "pending_entry_decision": pending, "wes_entry_authorization": auth,
        }]}
        row = {"instrument_id": "eurusd", "trade_status": "open", "direction": "short",
               "entry_price": 1.085, "entry_captured_at": filled, "entry_decision_at": decided,
               "entry_decision_id": pending["decision_id"],
               "entry_decision_payload_hash": pending["payload_hash"],
               "entry_decision_ledger_record_hash": pending["ledger_record_hash"],
               "entry_price_plan_frozen": plan,
               "execution_price_engine": {"verified": True, "status": "VERIFIED", "mode": "MARKET_NOW",
                                          "direction": "short", "execution_price": 1.085,
                                          "observed_at": filled}}
        current = {"week_id": "2026-W50", "instruments": [row]}

        def verify(current_data=current, prior=before, prior_ledger=ledger):
            def load_ref(name, ref):
                self.assertEqual("HEAD", ref)
                return prior_ledger if name.endswith("wes_decision_ledger.json") else prior
            with (patch("scripts.verify_no_retroactive_execution._load_ref", side_effect=load_ref),
                  patch("scripts.verify_no_retroactive_execution._load_worktree", return_value=current_data)):
                return verify_file(path, "HEAD", run)

        self.assertEqual([], verify())
        # No immutable prior proof => still fails closed.
        self.assertTrue(verify(prior_ledger=None))
        damaged_ledger = copy.deepcopy(ledger)
        damaged_ledger["records"][0]["payload"]["decision"]["direction"] = "long"
        self.assertTrue(verify(prior_ledger=damaged_ledger))
        self.assertTrue(verify(prior={"week_id": "2026-W50", "instruments": []}))
        for field in ("entry_decision_id", "entry_decision_payload_hash", "entry_decision_ledger_record_hash"):
            with self.subTest(field=field):
                changed = copy.deepcopy(current)
                changed["instruments"][0][field] = "tampered"
                self.assertTrue(verify(current_data=changed))
        changed = copy.deepcopy(current)
        changed["instruments"][0]["entry_price_plan_frozen"]["expires_at"] = "2026-12-08T10:19:14Z"
        self.assertTrue(verify(current_data=changed))
        changed = copy.deepcopy(current)
        changed["instruments"][0]["execution_price_engine"]["verified"] = False
        self.assertTrue(verify(current_data=changed))
        changed = copy.deepcopy(current)
        changed["instruments"][0]["entry_captured_at"] = "2026-12-08T08:19:15Z"
        changed["instruments"][0]["execution_price_engine"]["observed_at"] = "2026-12-08T08:19:15Z"
        self.assertTrue(verify(current_data=changed))  # older than live data lag
        changed = copy.deepcopy(current)
        changed["instruments"][0]["entry_captured_at"] = "2026-12-08T09:20:00Z"
        changed["instruments"][0]["execution_price_engine"]["observed_at"] = "2026-12-08T09:20:00Z"
        self.assertTrue(verify(current_data=changed))  # expired authorization


    def test_weekly_cb_audit_exact_reference_to_persisted_position_is_not_execution(self):
        import copy
        from unittest.mock import patch
        from scripts.verify_no_retroactive_execution import verify_file

        path = "data/investments/eurusd_cb_audit/weekly/" + "a" * 64 + ".json"
        source = {"entry_price": 1.0866022109985352, "entry_captured_at": "2026-12-08T19:46:11+01:00",
                  "direction": "short", "exit_price": None}
        weekly = {"week_id": "2026-W50", "instruments": [
            {"instrument_id": "eurusd", "trade_status": "open", **source}]}
        payload = {"week_id": "2026-W50", "instrument_id": "eurusd", "mode": "SHADOW",
                   "decision_mode": "SHADOW", "execution_authority": False,
                   "event_exit_request_created": False, "executed_at": None,
                   "execution_price_source": None, "source_position_ref": source}
        run = datetime(2026, 12, 8, 18, 51, 47, tzinfo=UTC)

        def verify(current=payload, baseline=weekly):
            with (patch("scripts.verify_no_retroactive_execution._load_worktree", return_value=current),
                  patch("scripts.verify_no_retroactive_execution._load_ref",
                        side_effect=lambda name, ref: baseline if name.endswith("2026-W50.json") else None)):
                return verify_file(path, "HEAD", run)

        self.assertEqual([], verify())
        self.assertTrue(verify(baseline=None))
        for field, value in (("execution_authority", True), ("mode", "LIVE"),
                             ("event_exit_request_created", True), ("week_id", "../2026-W50")):
            changed = copy.deepcopy(payload)
            changed[field] = value
            self.assertTrue(verify(changed), field)
        changed = copy.deepcopy(payload)
        changed["source_position_ref"]["entry_price"] = 1.09
        self.assertTrue(verify(changed))
        changed = copy.deepcopy(payload)
        changed["new_execution"] = {**source, "position_id": "fake"}
        self.assertTrue(verify(changed))


if __name__ == "__main__":
    unittest.main()
