import unittest
import json
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import investments_wes as wes
import investments_wes_lifecycle as lifecycle
import investments_weekly_v4 as v4
import investments_weekly_v5 as v5

TZ = ZoneInfo('Europe/Warsaw')


class WesTests(unittest.TestCase):
    def test_invalid_sealed_w46_leg_cannot_train_wes_strategy(self):
        leg = {
            "instrument_id": "eurusd", "strategy_id": "weekly_trend",
            "entry_captured_at": "2026-11-13T23:02:32+01:00",
            "exit_captured_at": "2026-11-13T22:00:00+01:00",
            "net_result_percent": -0.002602,
            "risk_plan": {"wes_entry_class": "midweek_trigger"},
        }
        good_leg = {**leg, "exit_captured_at": "2026-11-14T02:00:00+01:00"}
        self.assertFalse(v4.valid_closed_leg_chronology(leg))
        self.assertTrue(v4.valid_closed_leg_chronology(good_leg))
        with TemporaryDirectory() as temp:
            path = Path(temp) / "2026-W46.json"
            path.write_text(json.dumps({"week_id": "2026-W46", "instruments": [
                {"instrument_id": "eurusd", "position_legs": [leg, good_leg]}
            ]}), encoding="utf-8")
            with patch.object(v4, "WEEKLY_DIR", Path(temp)), \
                 patch.object(wes, "WEEKLY", Path(temp)), \
                 patch.object(wes.legacy, "now_local",
                              return_value=datetime(2026, 11, 16, 12, tzinfo=TZ)):
                self.assertEqual([good_leg], list(v4.iter_legs("eurusd", 10)))
                self.assertEqual([good_leg], list(wes.iter_wes_legs()))
                self.assertEqual(1, wes.learning_stats()["classes"]["midweek_trigger"]["count"])

    def test_late_friday_continuous_fill_is_not_closed_at_earlier_week_end(self):
        entry = "2026-11-13T23:02:32+01:00"
        item = {
            "instrument_id": "eurusd", "symbol": "EURUSD=X",
            "direction": "short", "trade_status": "open",
            "entry_price": 1.10277903, "entry_captured_at": entry,
            "entry_decision_id": "verified-entry-1",
            "exit_price": None,
            "risk_distance": {
                "stop_price_distance": 0.0095,
                "take_price_distance": 0.015,
            },
            "risk_plan": {"model_version": "2.0.0", "stop_loss_price": 1.11227903,
                          "take_profit_price": 1.08777903},
            "wes_entry_authorization": {
                "authorization_type": "no_trade_trigger",
                "holding_policy": lifecycle.CONTINUOUS_HOLDING_POLICY,
                "authorized_at": "2026-11-13T23:00:01+01:00",
                "expires_at": "2026-11-14T00:00:01+01:00",
                "candidate": {"direction": "short", "entry_class": "midweek_trigger",
                              "raw_score": 99},
            },
        }
        week = {"week_id": "2026-W46",
                "market_window": {"exit_target_local": "2026-11-13T22:00:00+01:00"},
                "instruments": [item]}
        now = datetime(2026, 11, 14, 3, 27, tzinfo=TZ)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "2026-W46.json"
            path.write_text(json.dumps(week), encoding="utf-8")
            with patch.object(lifecycle, "WEEKLY_DIR", root), \
                 patch.object(lifecycle.wes, "learning_stats", return_value={"classes": {}}), \
                 patch.object(lifecycle.legacy, "now_local", return_value=now), \
                 patch.object(lifecycle.v2, "first_bar_at_or_after") as bar:
                lifecycle.settle_due_positions(now)
                bar.assert_not_called()
            saved = json.loads(path.read_text(encoding="utf-8"))["instruments"][0]
        self.assertIsNone(saved["exit_price"])
        self.assertEqual("open", saved["trade_status"])
        self.assertTrue(saved["wes_continuous_entry_qualified"])
        self.assertEqual("2026-11-20T23:02:32+01:00",
                         saved["wes_holding_deadline_local"])
        self.assertEqual(saved["wes_holding_deadline_local"],
                         saved["risk_plan"]["scheduled_exit"])

    def test_unqualified_post_deadline_entry_never_uses_past_exit_bar(self):
        week = {"week_id": "2026-W46",
                "market_window": {"exit_target_local": "2026-11-13T22:00:00+01:00"},
                "instruments": [{
                    "instrument_id": "eurusd", "symbol": "EURUSD=X",
                    "direction": "short", "trade_status": "open",
                    "entry_price": 1.10278,
                    "entry_captured_at": "2026-11-13T23:02:32+01:00",
                    "exit_price": None,
                }]}
        with TemporaryDirectory() as temp:
            path = Path(temp) / "2026-W46.json"
            path.write_text(json.dumps(week), encoding="utf-8")
            with patch.object(lifecycle, "WEEKLY_DIR", Path(temp)), \
                 patch.object(lifecycle.v2, "first_bar_at_or_after") as bar:
                self.assertTrue(lifecycle.settle_due_positions(
                    datetime(2026, 11, 14, 3, 27, tzinfo=TZ)))
                bar.assert_not_called()
            saved = json.loads(path.read_text(encoding="utf-8"))["instruments"][0]
        self.assertIsNone(saved["exit_price"])
        self.assertEqual("open", saved["trade_status"])
        self.assertEqual("deadline_before_entry_no_close",
                         saved["close_quality_status"])

    def test_pre_entry_market_bar_is_rejected_at_settlement(self):
        week = {"week_id": "2026-W46",
                "market_window": {"exit_target_local": "2026-11-13T22:00:00+01:00"},
                "instruments": [{
                    "instrument_id": "eurusd", "symbol": "EURUSD=X",
                    "direction": "short", "trade_status": "open",
                    "entry_price": 1.10278,
                    "entry_captured_at": "2026-11-13T21:00:00+01:00",
                    "exit_price": None,
                }]}
        with TemporaryDirectory() as temp:
            path = Path(temp) / "2026-W46.json"
            path.write_text(json.dumps(week), encoding="utf-8")
            with patch.object(lifecycle, "WEEKLY_DIR", Path(temp)), \
                 patch.object(lifecycle.v2, "first_bar_at_or_after",
                              return_value={"price": 1.1026, "timestamp":
                                            "2026-11-13T20:55:00+01:00"}) as bar:
                self.assertTrue(lifecycle.settle_due_positions(
                    datetime(2026, 11, 14, 3, 27, tzinfo=TZ)))
                bar.assert_called_once()
            saved = json.loads(path.read_text(encoding="utf-8"))["instruments"][0]
        self.assertIsNone(saved["exit_price"])
        self.assertEqual("exit_bar_before_entry_no_close",
                         saved["close_quality_status"])

    def test_continuous_entry_freezes_seven_day_risk_in_same_atomic_update(self):
        now = datetime(2026, 11, 11, 10, 1, tzinfo=TZ)
        entry_at = "2026-11-11T10:00:00+01:00"
        item = {
            "instrument_id": "eurusd", "direction": "short",
            "entry_price": 1.14, "entry_captured_at": entry_at,
            "entry_decision_id": "synthetic-new-entry-id",
            "exit_price": None,
            "risk_distance": {"stop_price_distance": 0.008,
                              "take_price_distance": 0.012},
            "wes_entry_authorization": {
                "holding_policy": lifecycle.CONTINUOUS_HOLDING_POLICY,
                "authorization_type": "initial_weekly_entry",
                "authorized_at": "2026-11-11T09:59:00+01:00",
                "expires_at": "2026-11-11T10:59:00+01:00",
                "candidate": {"direction": "short", "raw_score": 72,
                              "entry_class": "midweek_trigger"},
            },
        }
        week = {"week_id": "2026-W46", "instruments": [item]}
        with patch.object(lifecycle.v2, "current_week_path", return_value=Path("/tmp/synthetic-week.json")), \
             patch.object(lifecycle.v4, "read", return_value=week), \
             patch.object(lifecycle.v4, "write") as write, \
             patch.object(lifecycle.legacy, "now_local", return_value=now), \
             patch.object(lifecycle.wes, "learning_stats", return_value={"classes": {}}):
            changed = lifecycle.apply_open_reentry_metadata()
        self.assertTrue(changed)
        self.assertEqual("2026-11-18T10:00:00+01:00",
                         item["wes_holding_deadline_local"])
        self.assertEqual(item["wes_holding_deadline_local"],
                         item["risk_plan"]["scheduled_exit"])
        self.assertTrue(item["risk_plan"]["model_version"].startswith("WES-"))
        self.assertGreater(item["risk_plan"]["stop_loss_price"], item["entry_price"])
        self.assertLess(item["risk_plan"]["take_profit_price"], item["entry_price"])
        self.assertTrue(item["wes_continuous_entry_qualified"])
        write.assert_called_once()

    def test_continuous_entry_does_not_move_previously_frozen_sl_tp(self):
        now = datetime(2026, 11, 11, 10, 1, tzinfo=TZ)
        frozen = {"model_version": "WES-1.3.1", "direction": "long",
                  "stop_loss_price": 1.12, "take_profit_price": 1.2}
        item = {
            "instrument_id": "eurusd", "direction": "long",
            "entry_price": 1.15, "entry_captured_at": "2026-11-11T10:00:00+01:00",
            "entry_decision_id": "synthetic-existing-freeze",
            "exit_price": None, "risk_plan": dict(frozen),
            "wes_entry_authorization": {
                "holding_policy": lifecycle.CONTINUOUS_HOLDING_POLICY,
                "authorized_at": "2026-11-11T09:59:00+01:00",
                "expires_at": "2026-11-11T10:59:00+01:00",
                "candidate": {"direction": "long"},
            },
        }
        week = {"week_id": "2026-W46", "instruments": [item]}
        with patch.object(lifecycle.v2, "current_week_path", return_value=Path("/tmp/synthetic-week.json")), \
             patch.object(lifecycle.v4, "read", return_value=week), \
             patch.object(lifecycle.v4, "write"), \
             patch.object(lifecycle.wes, "build_wes_plan") as rebuild:
            lifecycle.apply_open_reentry_metadata()
        rebuild.assert_not_called()
        self.assertEqual(frozen["stop_loss_price"], item["risk_plan"]["stop_loss_price"])
        self.assertEqual(frozen["take_profit_price"], item["risk_plan"]["take_profit_price"])

    def test_friday_uses_same_rolling_horizon_admission(self):
        now = datetime(2026, 8, 14, 20, 45, tzinfo=TZ)
        p = wes.trigger_profile(now, 75)
        self.assertTrue(p["allowed"])
        self.assertEqual(48.0, p["raw"])
        self.assertEqual(2, p["confirmations"])
        self.assertEqual(7, p["holding_horizon_days"])

    def test_friday_late_has_no_clock_veto(self):
        now = datetime(2026, 8, 14, 21, 30, tzinfo=TZ)
        p = wes.trigger_profile(now, 30)
        self.assertTrue(p["allowed"])
        self.assertEqual(48.0, p["raw"])
        self.assertEqual("midweek_trigger", wes.entry_class(now))

    def test_early_reentry_uses_full_horizon_profile_even_on_friday(self):
        now = datetime(2026, 8, 14, 21, 30, tzinfo=TZ)
        p = lifecycle.early_reentry_trigger_profile(now)
        self.assertTrue(p['allowed'])
        self.assertEqual('early_close_reentry', p['profile'])
        self.assertEqual(7, p['holding_horizon_days'])
        self.assertEqual(48.0, p['raw'])

    def test_monday_or_tuesday_close_is_eligible_for_fresh_wes_reentry(self):
        now = datetime(2026, 8, 12, 12, 0, tzinfo=TZ)  # Wednesday
        week = {
            'week_id': '2026-W33',
            'market_window': {'exit_target_local': '2026-08-14T22:00:00+02:00'},
        }
        monday_close = {
            'entry_price': 1.1,
            'exit_price': 1.11,
            'exit_captured_at': '2026-08-10T23:50:00+02:00',
            'exit_reason': 'daily_model_confirmed_opposite_signal',
            'risk_status': 'closed_by_daily_model_review',
        }
        self.assertTrue(lifecycle.early_close_reentry_candidate(monday_close, week, now))
        tuesday_close = {**monday_close, 'exit_captured_at': '2026-08-11T12:00:00+02:00'}
        self.assertTrue(lifecycle.early_close_reentry_candidate(tuesday_close, week, now))

    def test_wednesday_close_can_reenter_only_after_new_wes_qualification(self):
        now = datetime(2026, 8, 12, 15, 0, tzinfo=TZ)
        week = {
            "week_id": "2026-W33",
            "market_window": {"exit_target_local": "2026-08-14T22:00:00+02:00"},
        }
        item = {
            "entry_price": 1.1,
            "exit_price": 1.11,
            "exit_captured_at": "2026-08-12T12:00:00+02:00",
            "exit_reason": "daily_model_confirmed_opposite_signal",
        }
        self.assertTrue(lifecycle.early_close_reentry_candidate(item, week, now))

    def test_material_event_exit_remains_fail_closed(self):
        now = datetime(2026, 8, 12, 12, 0, tzinfo=TZ)
        week = {
            'week_id': '2026-W33',
            'market_window': {'exit_target_local': '2026-08-14T22:00:00+02:00'},
        }
        item = {
            'entry_price': 1.1,
            'exit_price': 1.09,
            'exit_captured_at': '2026-08-10T12:00:00+02:00',
            'exit_reason': 'event_review_material_event_exit_request',
            'risk_status': 'closed_by_material_event_review',
        }
        self.assertFalse(lifecycle.early_close_reentry_candidate(item, week, now))

    def test_rolling_deadline_is_seven_calendar_days_from_actual_entry(self):
        entry = datetime(2026, 8, 13, 14, 25, tzinfo=TZ)
        self.assertEqual(datetime(2026, 8, 20, 14, 25, tzinfo=TZ), lifecycle.rolling_deadline(entry))

    def test_friday_tactical_uses_low_tp_and_positive_rr(self):
        stats = {'classes': {}}
        sl, tp, meta = wes.adaptive_distances(100.0, 160.0, 2.0, 85.0, 'friday_tactical', stats)
        self.assertLessEqual(tp, 160.0 * 0.35 + 1e-9)
        self.assertGreaterEqual(tp / sl, 1.05 - 1e-9)
        self.assertLess(sl, 100.0)
        self.assertEqual(meta['target_min_rr'], 1.05)

    def test_midweek_plan_is_wider_than_friday_for_same_base(self):
        stats = {'classes': {}}
        _, tp_mid, _ = wes.adaptive_distances(100.0, 160.0, 55.0, 70.0, 'midweek_trigger', stats)
        _, tp_fri, _ = wes.adaptive_distances(100.0, 160.0, 2.0, 70.0, 'friday_tactical', stats)
        self.assertGreater(tp_mid, tp_fri)

    def test_weak_history_raises_entry_hurdle(self):
        stats = {'classes': {'midweek_trigger': {'count': 8, 'mean_net_percent': -0.1, 'win_rate': 0.375}}}
        self.assertEqual(wes.learning_threshold_penalty(stats, 'midweek_trigger'), 6.0)

    def test_good_history_can_reduce_hurdle_but_not_force_trade(self):
        stats = {'classes': {'midweek_trigger': {'count': 10, 'mean_net_percent': 0.12, 'win_rate': 0.6}}}
        self.assertEqual(wes.learning_threshold_penalty(stats, 'midweek_trigger'), -3.0)

    def test_governed_candidate_uses_full_contextual_learning_and_candidate_counts(self):
        now = datetime(2026, 8, 17, 18, 0, tzinfo=TZ)
        cfg = {'symbol': 'EURUSD=X'}
        p_cfg = {'default_tie_direction': 'long'}
        week = {'week_id': '2026-W34'}
        policy = {'contextual_learning': {'enabled': True}}
        method = {}
        fresh = {'data_quality': 'passed', 'score': 40.0, 'signals': {'ret5_pct': 1.0, 'ret20_pct': 1.0}}
        weekly = {'data_quality': 'passed', 'score': 20.0, 'regime': 'trend_up:vol_normal'}
        macro_context = {'data_quality': 'passed', 'direction': 'long', 'ma_structure': {'data_quality': 'passed', 'score': 1.0, 'direction': 'long'}}
        selected_learning = {'methods': {'base_v2': {'count': 1, 'adjustment': 0.0}}}
        base_candidates = {'base_v2': {'direction': 'long', 'raw_score': 40.0, 'conviction': 6.0}}
        macro_candidates = {'base_v2': {'direction': 'long', 'raw_score': 40.0, 'conviction': 6.2}}
        adjusted_candidates = {'base_v2': {'direction': 'long', 'raw_score': 40.0, 'conviction': 6.5}}
        contextual = {'methods': {'base_v2': {'candidate_observation_count': 8}}}
        choice_learning = {'methods': {'base_v2': {'count': 8, 'adjustment': 0.0}}}
        decision = {'strategy_id': 'base_v2', 'direction': 'long', 'raw_score': 40.0, 'utility': 8.0}

        with patch.object(wes.v2, 'model_signal', return_value=fresh), \
             patch.object(wes.v3, 'weekly_candle_signal', return_value=weekly), \
             patch.object(wes.macro, 'context', return_value=macro_context), \
             patch.object(wes.v4, 'learning_stats', return_value=selected_learning), \
             patch.object(wes.v4, 'candidate_methods', return_value=base_candidates), \
             patch.object(wes.macro, 'apply_to_candidates', return_value=macro_candidates), \
             patch.object(wes.v5, 'apply_contextual_learning', return_value=(adjusted_candidates, contextual)) as contextual_mock, \
             patch.object(wes.v5, 'learning_with_candidate_observations', return_value=choice_learning) as learning_mock, \
             patch.object(wes.v4, 'choose_governed', return_value=decision) as choose_mock:
            result = wes.governed_candidate('eurusd', cfg, p_cfg, week, policy, method, now)

        contextual_mock.assert_called_once()
        call_args, call_kwargs = contextual_mock.call_args
        self.assertEqual(('eurusd', macro_candidates, fresh, policy), call_args)
        self.assertEqual(weekly, call_kwargs['weekly'])
        actual_macro = call_kwargs['macro_context']
        self.assertEqual(macro_context['data_quality'], actual_macro['data_quality'])
        self.assertEqual(macro_context['direction'], actual_macro['direction'])
        self.assertEqual(macro_context['ma_structure'], actual_macro['ma_structure'])
        learning_mock.assert_called_once_with(selected_learning, contextual)
        choose_mock.assert_called_once_with(adjusted_candidates, choice_learning, policy, 'eurusd')
        self.assertEqual(choice_learning, result['learning'])
        self.assertEqual(selected_learning, result['selected_leg_learning'])

    def test_wes_1_3_1_absolute_strength_bypasses_delta_for_eurusd_like_signal(self):
        profile = {"allowed": True, "raw": 50.0, "utility": 7.5, "confirmations": 2, "delta": 15.0}
        policy = {"directional_admission": {"absolute_strength_delta_bypass": {
            "enabled": True,
            "raw_multiplier": 1.30,
            "utility_multiplier": 1.30,
            "require_daily_weekly_confirmation": True,
        }}}
        eligible, diagnostics = wes.absolute_strength_delta_bypass(
            profile,
            raw=75.0,
            utility=14.455,
            confirmations_count=4,
            confirmation_sources=["daily", "weekly", "macro", "ma_structure"],
            admission_meta={"passed": True},
            policy=policy,
        )
        self.assertTrue(eligible)
        self.assertTrue(diagnostics["eligible"])
        self.assertEqual(65.0, diagnostics["required_raw"])
        self.assertEqual(9.75, diagnostics["required_utility"])

    def test_wes_1_3_1_absolute_strength_bypass_scales_with_trigger_profile(self):
        profile = {"allowed": True, "raw": 50.0, "utility": 7.5, "confirmations": 2, "delta": 15.0}
        policy = {"directional_admission": {"absolute_strength_delta_bypass": {
            "enabled": True,
            "raw_multiplier": 1.30,
            "utility_multiplier": 1.30,
            "require_daily_weekly_confirmation": True,
        }}}
        eligible, diagnostics = wes.absolute_strength_delta_bypass(
            profile,
            raw=60.0,
            utility=9.0,
            confirmations_count=2,
            confirmation_sources=["daily", "weekly"],
            admission_meta={"passed": True},
            policy=policy,
        )
        self.assertFalse(eligible)
        self.assertIn("raw_below_scaled_absolute_strength", diagnostics["reasons"])
        self.assertIn("utility_below_scaled_absolute_strength", diagnostics["reasons"])

    def test_wes_1_1_inverse_is_shadow_and_cannot_win_exact_btc_tie(self):
        policy = {
            'strategy_tournament': {
                'candidate_methods': ['base_v2', 'inverse_v2'],
                'selection_priority': ['base_v2', 'inverse_v2'],
                'exploration_bonus': 2.5,
                'champion_challenger': {
                    'execution_methods': ['base_v2'],
                    'challenger_shadow_methods': ['inverse_v2'],
                    'challenger_execution_enabled': False,
                    'opposing_direction_utility_margin_no_trade': 0.5,
                },
            }
        }
        candidates = {
            'base_v2': {'direction': 'long', 'raw_score': 65.0, 'conviction': 9.75},
            'inverse_v2': {'direction': 'short', 'raw_score': -65.0, 'conviction': 9.75},
        }
        learning = {'methods': {
            'base_v2': {'count': 9, 'adjustment': 0.0},
            'inverse_v2': {'count': 9, 'adjustment': 0.0},
        }}
        decision = v4.choose_governed(candidates, learning, policy, 'btcusd')
        self.assertEqual('base_v2', decision['strategy_id'])
        self.assertEqual('long', decision['direction'])
        self.assertTrue(decision['candidates']['base_v2']['execution_eligible'])
        self.assertFalse(decision['candidates']['inverse_v2']['execution_eligible'])
        self.assertEqual('challenger_shadow', decision['candidates']['inverse_v2']['execution_authority'])

    def test_wes_1_1_opposing_champions_inside_margin_resolve_to_no_trade(self):
        policy = {
            'strategy_tournament': {
                'candidate_methods': ['base_v2', 'weekly_trend'],
                'selection_priority': ['base_v2', 'weekly_trend'],
                'exploration_bonus': 2.5,
                'champion_challenger': {
                    'execution_methods': ['base_v2', 'weekly_trend'],
                    'challenger_shadow_methods': [],
                    'challenger_execution_enabled': False,
                    'opposing_direction_utility_margin_no_trade': 0.5,
                },
            }
        }
        candidates = {
            'base_v2': {'direction': 'long', 'raw_score': 60.0, 'conviction': 9.0},
            'weekly_trend': {'direction': 'short', 'raw_score': -60.0, 'conviction': 9.0},
        }
        learning = {'methods': {
            'base_v2': {'count': 4, 'adjustment': 0.0},
            'weekly_trend': {'count': 4, 'adjustment': 0.0},
        }}
        decision = v4.choose_governed(candidates, learning, policy, 'btcusd')
        self.assertEqual('no_trade', decision['strategy_id'])
        self.assertEqual('neutral', decision['direction'])
        self.assertIn('opposing_execution_candidates_within_utility_margin', decision['reason_codes'])

    def test_wes_1_1_blocks_exact_btc_incident_short_against_daily_and_weekly_long(self):
        policy = {
            'directional_admission': {
                'enabled': True,
                'minimum_confirmations': 2,
                'daily_min_abs_score': 25,
                'weekly_min_abs_score': 15,
                'ma_min_abs_score': 1,
                'block_against_aligned_daily_weekly': True,
            }
        }
        decision = {
            'strategy_id': 'test_short',
            'direction': 'short',
            'raw_score': -65.0,
            'utility': 10.54,
            'execution_authority': 'champion_execution',
            'execution_eligible': True,
        }
        fresh = {'data_quality': 'passed', 'score': 65.0}
        weekly = {'data_quality': 'passed', 'score': 49.0}
        admitted, reasons, diagnostics = v5.directional_admission(decision, fresh, weekly, {}, policy)
        self.assertFalse(admitted)
        self.assertEqual(0, diagnostics['confirmations'])
        self.assertIn('insufficient_directional_confirmations', reasons)
        self.assertIn('candidate_opposes_aligned_daily_weekly', reasons)

    def test_wes_1_1_allows_direction_with_two_independent_confirmations(self):
        policy = {
            'directional_admission': {
                'enabled': True,
                'minimum_confirmations': 2,
                'daily_min_abs_score': 25,
                'weekly_min_abs_score': 15,
                'ma_min_abs_score': 1,
                'block_against_aligned_daily_weekly': True,
            }
        }
        decision = {
            'strategy_id': 'base_v2',
            'direction': 'long',
            'raw_score': 65.0,
            'utility': 10.54,
            'execution_authority': 'champion_execution',
            'execution_eligible': True,
        }
        fresh = {'data_quality': 'passed', 'score': 65.0}
        weekly = {'data_quality': 'passed', 'score': 49.0}
        admitted, reasons, diagnostics = v5.directional_admission(decision, fresh, weekly, {}, policy)
        self.assertTrue(admitted)
        self.assertEqual([], reasons)
        self.assertEqual(['daily', 'weekly'], diagnostics['confirmation_sources'])

    def test_wes_1_1_every_new_entry_requires_matching_non_shadow_authorization(self):
        now = datetime(2026, 9, 21, 9, 24, tzinfo=TZ)
        policy = {'directional_admission': {'require_for_all_new_entries': True}}
        decision = {'strategy_id': 'base_v2', 'direction': 'long'}
        ok, reason = v5.wes_authorization_matches({}, decision, now, policy)
        self.assertFalse(ok)
        self.assertEqual('wes_entry_authorization_missing', reason)

        item = {
            'wes_entry_authorization': {
                'expires_at': '2026-09-21T09:40:00+02:00',
                'directional_admission_passed': True,
                'candidate': {
                    'strategy_id': 'inverse_v2',
                    'direction': 'short',
                    'execution_authority': 'challenger_shadow',
                },
            }
        }
        ok, reason = v5.wes_authorization_matches(item, {'strategy_id': 'inverse_v2', 'direction': 'short'}, now, policy)
        self.assertFalse(ok)
        self.assertEqual('wes_candidate_not_execution_authorized', reason)

    def test_wes_version_upgrade_never_rewrites_existing_frozen_risk_plan(self):
        frozen = {
            'model_version': 'WES-1.0.0',
            'generated_at': '2026-09-21T09:26:26+02:00',
            'direction': 'short',
            'stop_loss_price': 1.15285363,
            'take_profit_price': 1.13786575,
            'wes_entry_class': 'monday_weekly',
        }
        week = {
            'week_id': '2026-W39',
            'instruments': [{
                'instrument_id': 'eurusd',
                'direction': 'short',
                'entry_price': 1.1478420496,
                'exit_price': None,
                'risk_plan': dict(frozen),
                'wes_status': 'open_wes_governed_position',
                'wes_methodology': 'WES-1.0.0',
            }],
        }
        existing_path = ROOT / 'data' / 'investments' / 'multi_instrument_exposure_policy.json'
        with patch.object(wes, 'current_week_path', return_value=existing_path), \
             patch.object(wes, 'read', return_value=week), \
             patch.object(wes, 'write'), \
             patch.object(wes, 'learning_stats', return_value={'classes': {}}), \
             patch.object(wes, 'build_wes_plan') as build:
            wes.postflight()
        build.assert_not_called()
        self.assertEqual(frozen, week['instruments'][0]['risk_plan'])
        self.assertEqual(wes.VERSION, week['instruments'][0]['wes_methodology'])

    def test_wes_1_2_legacy_pending_without_price_plan_is_never_reused(self):
        item = {
            'wes_entry_authorization': {
                'authorized_at': '2026-09-21T12:30:00+02:00',
                'directional_admission_passed': True,
                'candidate': {
                    'strategy_id': 'weekly_trend',
                    'direction': 'long',
                    'execution_authority': 'champion_execution',
                },
            }
        }
        stale = {
            'decided_at': '2026-09-21T09:24:34+02:00',
            'entry_not_before': '2026-09-21T09:24:34+02:00',
            'decision': {'strategy_id': 'weekly_trend', 'direction': 'long'},
        }
        self.assertFalse(v5.pending_matches_wes_authorization(item, stale))

        fresh_but_legacy = {
            'decided_at': '2026-09-21T12:31:00+02:00',
            'entry_not_before': '2026-09-21T12:31:00+02:00',
            'decision': {'strategy_id': 'weekly_trend', 'direction': 'long'},
        }
        self.assertFalse(v5.pending_matches_wes_authorization(item, fresh_but_legacy))

    def test_wes_1_1_pending_must_match_authorized_method_and_direction(self):
        item = {
            'wes_entry_authorization': {
                'authorized_at': '2026-09-21T12:30:00+02:00',
                'candidate': {'strategy_id': 'base_v2', 'direction': 'long'},
            }
        }
        wrong = {
            'decided_at': '2026-09-21T12:31:00+02:00',
            'entry_not_before': '2026-09-21T12:31:00+02:00',
            'decision': {'strategy_id': 'inverse_v2', 'direction': 'short'},
        }
        self.assertFalse(v5.pending_matches_wes_authorization(item, wrong))

    def test_no_trade_monitoring_clears_stale_unfilled_pending_entry(self):
        now = datetime(2026, 9, 29, 20, 32, tzinfo=TZ)
        item = {
            'instrument_id': 'btcusd',
            'direction': 'neutral',
            'trade_status': 'pending',
            'entry_price': None,
            'exit_price': None,
            'pending_entry_decision': {
                'decided_at': '2026-09-29T15:50:55+02:00',
                'decision': {'strategy_id': 'weekly_trend', 'direction': 'long'},
                'entry_price_plan': {'target_price': 83438.45, 'expires_at': '2026-09-29T16:50:55+02:00'},
            },
            'wes_entry_authorization': {'candidate': {'strategy_id': 'weekly_trend', 'direction': 'long'}},
            'next_entry_status': 'waiting_for_entry_target',
        }
        wes.set_monitoring(item, now, datetime(2026, 10, 2, 22, 0, tzinfo=TZ), {}, {})
        self.assertIsNone(item['pending_entry_decision'])
        self.assertIsNone(item['wes_entry_authorization'])
        self.assertEqual('no_trade', item['trade_status'])
        self.assertEqual('no_trade', item['next_entry_status'])
        self.assertEqual('neutral', item['direction'])
        self.assertFalse(item['continuous_exposure_active'])
        self.assertEqual('no_trade', item['continuous_exposure_status'])

    def test_no_trade_monitoring_preserves_closed_historical_leg(self):
        now = datetime(2026, 9, 29, 20, 32, tzinfo=TZ)
        item = {
            'instrument_id': 'btcusd',
            'direction': 'short',
            'trade_status': 'pending',
            'entry_price': 81593.97,
            'exit_price': 84024.33,
            'result_value': -297.86,
            'pending_entry_decision': {
                'decision': {'strategy_id': 'base_v2', 'direction': 'long'},
            },
            'wes_entry_authorization': {'candidate': {'strategy_id': 'base_v2', 'direction': 'long'}},
        }
        wes.set_monitoring(item, now, datetime(2026, 10, 2, 22, 0, tzinfo=TZ), {}, {})
        self.assertIsNone(item['pending_entry_decision'])
        self.assertIsNone(item['wes_entry_authorization'])
        self.assertEqual('closed', item['trade_status'])
        self.assertEqual('short', item['direction'])
        self.assertEqual(81593.97, item['entry_price'])
        self.assertEqual(84024.33, item['exit_price'])
        self.assertEqual(-297.86, item['result_value'])

    def test_repository_policy_marks_inverse_v2_shadow_only(self):
        import json
        policy = json.loads((ROOT / 'data' / 'investments' / 'multi_instrument_exposure_policy.json').read_text(encoding='utf-8'))
        cc = policy['strategy_tournament']['champion_challenger']
        self.assertIn('inverse_v2', cc['challenger_shadow_methods'])
        self.assertNotIn('inverse_v2', cc['execution_methods'])
        self.assertFalse(cc['challenger_execution_enabled'])
        self.assertTrue(policy['directional_admission']['require_for_all_new_entries'])

    def test_wes_workflow_persists_v5_context_state_and_fails_on_unstaged_changes(self):
        workflow = (ROOT / '.github' / 'workflows' / 'investments-wes.yml').read_text(encoding='utf-8')
        self.assertIn('data/investments/multi_instrument_exposure_state_v5.json', workflow)
        self.assertIn('data/investments/multi_instrument_exposure_report_v5.json', workflow)
        self.assertIn('if ! git diff --quiet; then', workflow)
        self.assertIn('Unexpected unstaged WES changes block safe rebase', workflow)


class ConvictionHoldingTests(unittest.TestCase):
    now = datetime(2026, 12, 16, 4, 0, tzinfo=TZ)
    iid = "sp500_futures"

    def item(self):
        entry = self.now - timedelta(days=7)
        return {
            "instrument_id": self.iid, "symbol": "ES=F", "position_id": "spx-old-leg",
            "direction": "short", "entry_price": 7257, "entry_captured_at": entry.isoformat(),
            "entry_decision_id": "original-frozen-id", "trade_status": "open", "exit_price": None,
            "risk_status": "open", "continuous_exposure_active": True, "continuous_exposure_status": "open",
            "wes_holding_policy": lifecycle.CONTINUOUS_HOLDING_POLICY,
            "wes_holding_deadline_local": self.now.isoformat(),
            "wes_continuous_entry_qualified": True, "wes_weekend_carry_allowed": True,
            "wes_entry_authorization": {"holding_policy": lifecycle.CONTINUOUS_HOLDING_POLICY,
                "candidate": {"direction": "short"}, "authorized_at": (entry - timedelta(minutes=5)).isoformat(),
                "expires_at": (entry + timedelta(minutes=5)).isoformat()},
            "risk_plan": {"model_version": "WES-1.3.1", "stop_loss_price": 7400,
                          "take_profit_price": 6800, "scheduled_exit": self.now.isoformat()},
        }

    def week(self, item):
        return {"week_id": "2026-W50", "market_window": {"exit_target_local": "2026-12-11T22:00:00+01:00"}, "instruments": [item]}

    def candidate(self, **updates):
        decision = {"direction": "short", "execution_authority": "champion_execution", "execution_eligible": True,
                    "strategy_id": "weekly_trend", "raw_score": -80, "utility": 20,
                    "directional_admission": {"passed": True}}
        decision.update(updates)
        return {"decision": decision, "confirmation_sources": ["daily", "weekly"],
                "fresh": {"score": -80, "data_quality": "passed", "source_observed_date": "2026-12-15"},
                "weekly": {"score": -60, "data_quality": "passed", "source_observed_date": "2026-12-15"}}

    def test_strong_fresh_champion_only_qualifies_for_renewal(self):
        item = self.item()
        for updates, expected in (({}, "HOLD"), ({"direction": "long"}, "EXIT_PENDING"),
            ({"raw_score": -25}, "EXIT_PENDING"), ({"utility": 4}, "EXIT_PENDING"),
            ({"execution_authority": "challenger_shadow"}, "EXIT_PENDING"), ({"strategy_id": "inverse_v2"}, "EXIT_PENDING")):
            with self.subTest(updates=updates), patch.object(wes, "governed_candidate", return_value=self.candidate(**updates)):
                self.assertEqual(expected, lifecycle._holding_evidence(item, self.week(item), self.now)["decision"])
        stale = self.candidate(); stale["fresh"]["source_observed_date"] = "2026-12-01"
        with patch.object(wes, "governed_candidate", return_value=stale):
            self.assertEqual("DATA_PENDING", lifecycle._holding_evidence(item, self.week(item), self.now)["decision"])

    def test_hold_preserves_original_leg_and_is_renewed_after_24_hours(self):
        item = self.item()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "2026-W50.json"
            path.write_text(json.dumps(self.week(item)))
            with patch.object(lifecycle, "WEEKLY_DIR", Path(tmp)), \
                 patch.object(lifecycle.hard_risk, "audit", return_value={"kept": [{"instrument_id": self.iid, "authority": "yahoo_primary"}]}), \
                 patch.object(wes, "governed_candidate", return_value=self.candidate()) as candidate, \
                 patch.object(lifecycle.v3, "last_completed_5m_bar") as mark, \
                 patch.object(v5.wes_outbox, "emit_weekly_event") as event:
                self.assertTrue(lifecycle.review_due_continuous_positions(self.now))
                saved = json.loads(path.read_text())["instruments"][0]
                self.assertEqual("HOLD", saved["wes_holding_review"]["decision"])
                self.assertEqual(self.now + timedelta(days=1), lifecycle.parse_dt(saved["wes_holding_review"]["next_review_at"]))
                for key in ("entry_price", "entry_captured_at", "position_id", "risk_plan", "wes_entry_authorization", "wes_holding_deadline_local"):
                    self.assertEqual(item[key], saved[key])
                self.assertIsNone(saved["exit_price"])
                self.assertEqual([], lifecycle.holding_guard.lifecycle_errors(self.week(saved), self.now))
                self.assertFalse(lifecycle.review_due_continuous_positions(self.now + timedelta(hours=12)))
                self.assertTrue(lifecycle.review_due_continuous_positions(self.now + timedelta(days=1)))
                self.assertEqual(2, candidate.call_count)
                mark.assert_not_called(); event.assert_not_called()
                self.assertEqual(2, len(json.loads(path.read_text())["instruments"][0]["wes_holding_review_history"]))

    def test_failed_thesis_closes_only_on_fresh_post_decision_bar(self):
        item = self.item()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "2026-W50.json"; path.write_text(json.dumps(self.week(item)))
            with patch.object(lifecycle, "WEEKLY_DIR", Path(tmp)), \
                 patch.object(lifecycle.hard_risk, "audit", return_value={"kept": [{"instrument_id": self.iid, "authority": "yahoo_primary"}]}), \
                 patch.object(wes, "governed_candidate", return_value=self.candidate(raw_score=-20)) as candidate, \
                 patch.object(lifecycle.v3, "last_completed_5m_bar", return_value={"timestamp": (self.now - timedelta(minutes=5)).isoformat(), "price": 7000, "source": "Yahoo:test"}) as mark, \
                 patch.object(v5.wes_outbox, "emit_weekly_event") as event:
                lifecycle.review_due_continuous_positions(self.now)
                saved = json.loads(path.read_text())["instruments"][0]
                self.assertEqual("EXIT_PENDING", saved["wes_holding_review"]["decision"])
                self.assertIsNone(saved["exit_price"]); event.assert_not_called()
                mark.return_value = {"timestamp": self.now.isoformat(), "price": 6998, "source": "Yahoo:test"}
                lifecycle.review_due_continuous_positions(self.now + timedelta(minutes=15))
                self.assertIsNone(json.loads(path.read_text())["instruments"][0]["exit_price"])
                mark.return_value = {"timestamp": (self.now + timedelta(minutes=10)).isoformat(), "price": 6998, "source": "Yahoo:test"}
                lifecycle.review_due_continuous_positions(self.now + timedelta(minutes=15))
                saved = json.loads(path.read_text())["instruments"][0]
                self.assertEqual("closed", saved["trade_status"])
                self.assertEqual(6998, saved["exit_price"])
                self.assertEqual(item["position_id"], saved["position_id"])
                self.assertTrue(v5.invalidation_exit(saved))
                event.assert_called_once(); candidate.assert_called_once()

    def test_risk_data_failure_cannot_grant_hold_or_settle(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "2026-W50.json"; path.write_text(json.dumps(self.week(self.item())))
            with patch.object(lifecycle, "WEEKLY_DIR", Path(tmp)), \
                 patch.object(lifecycle.hard_risk, "audit", return_value={"errors": [{"instrument_id": self.iid, "reason": "missing_data"}]}), \
                 patch.object(wes, "governed_candidate") as candidate, \
                 patch.object(lifecycle.v3, "last_completed_5m_bar") as mark:
                lifecycle.review_due_continuous_positions(self.now)
                saved = json.loads(path.read_text())["instruments"][0]
                self.assertEqual("DATA_PENDING", saved["wes_holding_review"]["decision"])
                self.assertIsNone(saved["exit_price"])
                candidate.assert_not_called(); mark.assert_not_called()



if __name__ == '__main__':
    unittest.main()
