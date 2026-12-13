from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.briefrooms_evolution_contracts import EvolutionCandidate, PromotionGate
from scripts.briefrooms_evolution_controller import run, _default_state, _ingest_experience_store, _current_hypotheses


class EvolutionContractsTests(unittest.TestCase):
    def test_candidate_cannot_carry_execution_authority(self):
        row = EvolutionCandidate(
            candidate_id="c1",
            candidate_type="test",
            source_module="LE-01",
            target_module="EP-05",
            component_id="x",
            created_at="2026-09-28T20:00:00Z",
            activation_boundary="2026-09-28T20:00:00Z",
            status="DISCOVERED",
            evaluator_profile="test",
            promotion_route="test",
            baseline_version=None,
            challenger_version="v1",
            proposed_change={},
            source_ref="test://c1",
            source_sha256="abc",
            trade_execution_authority=True,
        )
        with self.assertRaises(ValueError):
            row.validate()

    def test_gate_pass_requires_minimum_sample(self):
        gate = PromotionGate(
            gate_id="g1",
            candidate_id="c1",
            evaluated_at="2026-09-28T20:00:00Z",
            status="PASS",
            evaluator_profile="test",
            prospective_only=True,
            minimum_sample=50,
            observed_sample=49,
            criteria={},
            metrics={},
        )
        with self.assertRaises(ValueError):
            gate.validate()


class EvolutionControllerTests(unittest.TestCase):
    def _paths(self, root: Path):
        return {
            "state": root / "evolution.json",
            "public": root / "public.json",
            "audit": root / "audit.jsonl",
            "belief_state": root / "belief-state.json",
            "closed": root / "closed.json",
            "lab": root / "lab.json",
            "experience": root / "experience.jsonl",
            "regret": root / "regret.json",
            "policy": root / "policy.json",
            "v3": root / "v3.json",
        }

    def _write_base_policy(self, p: Path):
        p.write_text(json.dumps({
            "schema_version":"belief-core-production-overrides-v1",
            "updated_at":None,
            "authority":{},
            "overrides":{},
            "history":[],
        }), encoding="utf-8")

    def _write_base_v3(self, p: Path):
        p.write_text(json.dumps({
            "schema_version":"belief-v3-production-registry-v1",
            "updated_at":None,
            "authority":{},
            "active":{},
            "history":[],
        }), encoding="utf-8")

    def test_belief_candidate_promotes_only_after_controller_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = self._paths(root)
            self._write_base_policy(p["policy"])
            self._write_base_v3(p["v3"])

            forecasts, verifications = [], []
            from datetime import datetime, timedelta, timezone
            start=datetime(2026,9,29,tzinfo=timezone.utc)
            for i in range(60):
                fid=f"f{i}"
                at_dt=start+timedelta(hours=i)
                at=at_dt.isoformat().replace("+00:00","Z")
                outcome=bool(i%2)
                forecasts.append({
                    "forecast_id":fid,
                    "belief_id":"spx.trend.bullish",
                    "entity":"SPX",
                    "forecast_at":at,
                    "target_at":(at_dt+timedelta(hours=24)).isoformat().replace("+00:00","Z"),
                    "horizon_hours":24,
                    "predicted_probability":.90,
                    "metadata":{"raw_probability":.90},
                })
                verifications.append({
                    "forecast_id":fid,
                    "belief_id":"spx.trend.bullish",
                    "predicted_probability":.90,
                    "forecast_at":at,
                    "outcome":outcome,
                    "calibration_eligible":True,
                })
            p["belief_state"].write_text(json.dumps({
                "forecasts":forecasts,
                "verifications":verifications,
            }), encoding="utf-8")
            p["closed"].write_text(json.dumps({
                "generated_at":"2026-10-10T00:00:00Z",
                "challengers":{
                    "spx.trend.bullish":{
                        "status":"ready_for_evolution_controller",
                        "created_at":"2026-09-28T20:00:00Z",
                        "frozen_at":"2026-09-28T20:00:00Z",
                        "transform":{"type":"logit_affine_v1","intercept":0.0,"slope":0.0},
                        "trigger_reasons":["material_calibration_bias"],
                        "prospective":{
                            "n":60,
                            "control":{"brier":.41,"log_loss":1.20,"ece":.40,"accuracy":.50},
                            "challenger":{"brier":.25,"log_loss":.693,"ece":0.0,"accuracy":.50},
                            "brier_relative_improvement":.39024,
                            "stability":{"improved":4,"blocks":4},
                        },
                    }
                },
            }), encoding="utf-8")
            p["lab"].write_text(json.dumps({"evidence_patterns":[]}), encoding="utf-8")

            payload=run(
                state_path=p["state"], public_path=p["public"], audit_path=p["audit"],
                belief_state_path=p["belief_state"], belief_closed_loop_path=p["closed"],
                decision_lab_public_path=p["lab"], experience_store_path=None,
                trading_regret_path=None, belief_policy_path=p["policy"],
                v3_registry_path=p["v3"], now="2026-10-10T00:00:00Z",
            )
            policy=json.loads(p["policy"].read_text())
            active=policy["overrides"]["spx.trend.bullish"]
            self.assertTrue(active["active"])
            self.assertEqual(payload["summary"]["active_production_versions"],1)
            self.assertEqual(payload["summary"]["gate_pass"],1)
            self.assertFalse(payload["authority"]["trade_execution"])

    def test_pattern_experience_and_regret_create_only_governed_hypotheses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=self._paths(root)
            self._write_base_policy(p["policy"])
            self._write_base_v3(p["v3"])
            p["belief_state"].write_text(json.dumps({"forecasts":[],"verifications":[]}),encoding="utf-8")
            p["closed"].write_text(json.dumps({"challengers":{}}),encoding="utf-8")
            p["lab"].write_text(json.dumps({
                "evidence_patterns":[{
                    "pattern_id":"BRP-1","pattern_key":"abc","belief_id":"spx.trend.bullish",
                    "status":"REPLICATED","atoms":["e::momentum::+1","r::risk_on"],
                    "expected_outcome":True,"horizon_bucket":"6-24h",
                    "discovery":{"n":12,"lift":.10,"mdl_gain_bits":2.0},
                    "holdout":{"n":6,"lift":.08,"success_rate":.75},
                }]
            }),encoding="utf-8")
            exp=[]
            for i in range(20):
                exp.append(json.dumps({
                    "status":"SETTLED","engine":"test_engine","action":"LONG",
                    "decision":{"regime":"risk_on"},
                    "outcome":{"net_return_fraction":-.01,"exit_reason":"STOP_LOSS"},
                }))
            p["experience"].write_text("\n".join(exp)+"\n",encoding="utf-8")
            p["regret"].write_text(json.dumps({
                "challenger_hypotheses":[{
                    "component":"entry_score_below_threshold",
                    "horizon_sessions":5,
                    "status":"ELIGIBLE_FOR_CHALLENGER_HOLDOUT",
                    "evidence":{"observations":35,"mean_incremental_r_vs_champion":.12},
                    "suggested_experiment":{"type":"conditional_score_challenger"},
                }]
            }),encoding="utf-8")

            payload=run(
                state_path=p["state"], public_path=p["public"], audit_path=p["audit"],
                belief_state_path=p["belief_state"], belief_closed_loop_path=p["closed"],
                decision_lab_public_path=p["lab"], experience_store_path=p["experience"],
                trading_regret_path=p["regret"], belief_policy_path=p["policy"],
                v3_registry_path=p["v3"], now="2026-10-10T00:00:00Z",
            )
            kinds={x["kind"] for x in payload["hypotheses"]}
            self.assertIn("evidence_pattern_modifier",kinds)
            self.assertIn("recurring_decision_failure",kinds)
            self.assertIn("opportunity_regret_component",kinds)
            self.assertGreaterEqual(payload["summary"]["delegated_actions"],1)
            self.assertEqual(json.loads(p["policy"].read_text())["overrides"],{})

    def test_experience_hypothesis_replay_preserves_identity_and_learning_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "experience.jsonl"
            sample = {
                "status": "SETTLED", "engine": "gpw", "action": "LONG",
                "decision": {"regime": "unknown"},
                "outcome": {"net_return_fraction": -.01, "exit_reason": "SL"},
            }
            path.write_text("\n".join(json.dumps(dict(sample, experience_id=i)) for i in range(20)) + "\n")
            state = _default_state()
            first_at = "2026-10-10T00:00:00Z"
            _ingest_experience_store(state, path, first_at)
            hid = next(iter(state["hypotheses"]))
            state["hypotheses"][hid]["status"] = "REVIEWED"
            state["hypotheses"][hid]["attempts"] = ["attempt-1"]
            _ingest_experience_store(state, path, "2026-10-11T00:00:00Z")
            row = state["hypotheses"][hid]
            self.assertEqual(row["created_at"], first_at)
            self.assertEqual(row["status"], "REVIEWED")
            self.assertEqual(row["attempts"], ["attempt-1"])
            self.assertEqual(len(row["evidence_versions"]), 1)
            with path.open("a") as out:
                out.write(json.dumps(dict(sample, experience_id=20)) + "\n")
            _ingest_experience_store(state, path, "2026-10-12T00:00:00Z")
            self.assertEqual(list(state["hypotheses"]), [hid])
            row = state["hypotheses"][hid]
            self.assertEqual(row["created_at"], first_at)
            self.assertEqual(row["status"], "REVIEWED")
            self.assertEqual(row["attempts"], ["attempt-1"])
            self.assertEqual(row["evidence"]["n"], 21)
            self.assertEqual([x["evidence"]["n"] for x in row["evidence_versions"]], [20, 21])
            self.assertFalse(row["production_authority"])

    def test_experience_hypothesis_legacy_duplicates_are_retained_not_reissued(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "experience.jsonl"
            sample = {
                "status": "SETTLED", "engine": "gpw", "action": "LONG",
                "decision": {"regime": "unknown"},
                "outcome": {"net_return_fraction": -.01, "exit_reason": "SL"},
            }
            path.write_text("\n".join(json.dumps(dict(sample, experience_id=i)) for i in range(22)) + "\n")
            state = _default_state()
            legacy = {
                "kind": "recurring_decision_failure",
                "source_ref": "experience-store://gpw/LONG/unknown",
                "production_authority": False,
            }
            state["hypotheses"] = {
                "oldest": {**legacy, "hypothesis_id": "oldest", "created_at": "2026-10-10T00:00:00Z", "status": "REVIEWED", "evidence": {"n": 20}},
                "later": {**legacy, "hypothesis_id": "later", "created_at": "2026-10-11T00:00:00Z", "status": "AUTO_CREATED", "evidence": {"n": 21}},
            }
            later_snapshot = dict(state["hypotheses"]["later"])
            _ingest_experience_store(state, path, "2026-10-12T00:00:00Z")
            self.assertEqual(set(state["hypotheses"]), {"oldest", "later"})
            self.assertEqual(state["hypotheses"]["later"], later_snapshot)
            self.assertEqual(state["hypotheses"]["oldest"]["evidence"]["n"], 22)
            self.assertEqual(state["hypotheses"]["oldest"]["status"], "REVIEWED")
            self.assertEqual([x["hypothesis_id"] for x in _current_hypotheses(state)], ["oldest"])

    def test_v3_requires_frozen_discovery_then_new_matched_oos_before_activation(self):
        with tempfile.TemporaryDirectory() as tmp:
            from datetime import datetime, timedelta, timezone
            root=Path(tmp)
            p=self._paths(root)
            self._write_base_policy(p["policy"])
            self._write_base_v3(p["v3"])
            p["closed"].write_text(json.dumps({"challengers":{}}),encoding="utf-8")
            p["lab"].write_text(json.dumps({"evidence_patterns":[]}),encoding="utf-8")

            forecasts=[]
            verifications=[]
            def add_pair(idx, at):
                target=at+timedelta(hours=24)
                target_text=target.isoformat().replace("+00:00","Z")
                at_text=at.isoformat().replace("+00:00","Z")
                control_id=f"control-{idx}"
                candidate_id=f"candidate-{idx}"
                forecasts.extend([
                    {
                        "forecast_id":control_id,
                        "belief_id":"spx.trend.bullish",
                        "entity":"SPX",
                        "forecast_at":at_text,
                        "target_at":target_text,
                        "horizon_hours":24,
                        "predicted_probability":.55,
                        "metadata":{"outcome_spec":{"kind":"price_above","symbol":"SPY","reference":700.0}},
                    },
                    {
                        "forecast_id":candidate_id,
                        "belief_id":"spx.rates.supportive",
                        "entity":"SPX",
                        "forecast_at":at_text,
                        "target_at":target_text,
                        "horizon_hours":24,
                        "predicted_probability":.80,
                        "metadata":{"outcome_spec":{"kind":"price_above","symbol":"SPY","reference":700.0}},
                    },
                ])
                for fid,bid,pred in ((control_id,"spx.trend.bullish",.55),(candidate_id,"spx.rates.supportive",.80)):
                    verifications.append({
                        "forecast_id":fid,
                        "belief_id":bid,
                        "predicted_probability":pred,
                        "forecast_at":at_text,
                        "outcome":True,
                        "calibration_eligible":True,
                    })

            start=datetime(2026,9,20,tzinfo=timezone.utc)
            for i in range(50):
                add_pair(i,start+timedelta(hours=i))
            p["belief_state"].write_text(json.dumps({"forecasts":forecasts,"verifications":verifications}),encoding="utf-8")

            first=run(
                state_path=p["state"], public_path=p["public"], audit_path=p["audit"],
                belief_state_path=p["belief_state"], belief_closed_loop_path=p["closed"],
                decision_lab_public_path=p["lab"], experience_store_path=None,
                trading_regret_path=None, belief_policy_path=p["policy"],
                v3_registry_path=p["v3"], now="2026-10-01T00:00:00Z",
            )
            v3_candidates=[x for x in first["candidates"] if x["candidate_type"]=="belief_v3"]
            self.assertEqual(len(v3_candidates),1)
            self.assertEqual(v3_candidates[0]["status"],"OOS_RUNNING")
            self.assertEqual(json.loads(p["v3"].read_text())["active"],{})

            future=datetime(2026,10,2,tzinfo=timezone.utc)
            for i in range(50,100):
                add_pair(i,future+timedelta(hours=i-50))
            p["belief_state"].write_text(json.dumps({"forecasts":forecasts,"verifications":verifications}),encoding="utf-8")

            second=run(
                state_path=p["state"], public_path=p["public"], audit_path=p["audit"],
                belief_state_path=p["belief_state"], belief_closed_loop_path=p["closed"],
                decision_lab_public_path=p["lab"], experience_store_path=None,
                trading_regret_path=None, belief_policy_path=p["policy"],
                v3_registry_path=p["v3"], now="2026-10-10T00:00:00Z",
            )
            registry=json.loads(p["v3"].read_text())
            self.assertIn("spx.rates.supportive",registry["active"])
            active=registry["active"]["spx.rates.supportive"]
            self.assertFalse(active["trade_execution"])
            promoted=[x for x in second["candidates"] if x["component_id"]=="belief_v3:spx.rates.supportive"][0]
            self.assertEqual(promoted["status"],"PROMOTED")

    def test_central_monitor_rolls_back_degrading_belief_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p=self._paths(root)
            self._write_base_v3(p["v3"])
            p["policy"].write_text(json.dumps({
                "schema_version":"belief-core-production-overrides-v1",
                "updated_at":None,
                "authority":{},
                "overrides":{
                    "__GLOBAL__":{
                        "active":True,
                        "belief_id":"__GLOBAL__",
                        "version":"prod-1",
                        "candidate_id":"cand-1",
                        "transform":{"type":"logit_affine_v1","intercept":0.0,"slope":1.0},
                        "promoted_at":"2026-09-28T00:00:00Z",
                    }
                },
                "history":[],
            }),encoding="utf-8")
            forecasts,verifications=[],[]
            for i in range(30):
                fid=f"r{i}"
                at=f"2026-09-29T{(i%24):02d}:{(i//24)*10:02d}:00Z"
                y=bool(i%2)
                forecasts.append({
                    "forecast_id":fid,"belief_id":"spx.trend.bullish","entity":"SPX",
                    "forecast_at":at,"target_at":"2026-10-01T00:00:00Z","horizon_hours":24,
                    "predicted_probability":.90,
                    "metadata":{"raw_probability":.50},
                })
                verifications.append({
                    "forecast_id":fid,"belief_id":"spx.trend.bullish",
                    "predicted_probability":.90,"forecast_at":at,"outcome":y,
                    "calibration_eligible":True,
                })
            p["belief_state"].write_text(json.dumps({"forecasts":forecasts,"verifications":verifications}),encoding="utf-8")
            p["closed"].write_text(json.dumps({"challengers":{}}),encoding="utf-8")
            p["lab"].write_text(json.dumps({"evidence_patterns":[]}),encoding="utf-8")

            payload=run(
                state_path=p["state"], public_path=p["public"], audit_path=p["audit"],
                belief_state_path=p["belief_state"], belief_closed_loop_path=p["closed"],
                decision_lab_public_path=p["lab"], experience_store_path=None,
                trading_regret_path=None, belief_policy_path=p["policy"],
                v3_registry_path=p["v3"], now="2026-10-10T00:00:00Z",
            )
            policy=json.loads(p["policy"].read_text())
            self.assertFalse(policy["overrides"]["__GLOBAL__"]["active"])
            self.assertEqual(payload["summary"]["rollback_events"],1)
            self.assertEqual(payload["summary"]["retirement_actions"],1)



class ShadowDiscoveryBridgeTests(unittest.TestCase):
    def _snapshot(self):
        from scripts.hypothesis_shadow_engine_v2 import ZERO_AUTHORITY, PUBLIC_SCHEMA
        freeze = "2026-12-01T00:00:00Z"
        done = "2026-12-10T00:00:00Z"
        exp = {
            "experiment_id": "e1", "source_engine": "FSE", "source_active": True,
            "status": "SUPPORTED", "target_n": 40, "prospective_n": 41,
            "frozen_at": freeze, "completed_at": done, "result_id": "r1",
            "lesson_id": "l1", "claim": "Frozen challenger improves control",
            "champion": "control", "challenger": "v3", "metric_name": "paired_brier",
            "methodology_version": "FSE-PHASE-3.0", "instrument": "SPX",
        }
        result = {
            "experiment_id": "e1", "result_id": "r1", "source_engine": "FSE",
            "verdict": "SUPPORTED", "sample_n": 40, "evidence_blocks": 40,
            "mean_edge": .03, "success_mean_edge": .02, "formal_evaluation_number": 1,
            "completed_at": done, "claim": exp["claim"], "champion": "control",
            "challenger": "v3", "metric_name": "paired_brier",
            "authority": dict(ZERO_AUTHORITY),
        }
        return {"schema_version": PUBLIC_SCHEMA, "mode": "SHADOW_ONLY",
                "production_impact": False, "authority": dict(ZERO_AUTHORITY),
                "generated_at": done, "sources": {"FSE": {"available": True}},
                "experiments": [exp], "current_supported_results": [result]}

    def test_shadow_positive_result_is_routed_once_without_production_authority(self):
        from scripts.briefrooms_evolution_controller import _ingest_shadow_discoveries
        s = _default_state()
        raw = self._snapshot()
        _ingest_shadow_discoveries(s, raw, "2026-12-13T00:00:00Z")
        _ingest_shadow_discoveries(s, raw, "2026-12-13T01:00:00Z")
        self.assertEqual(len(s["candidates"]), 1)
        self.assertEqual(len(s["hypotheses"]), 1)
        self.assertEqual(len(s["delegated_actions"]), 1)
        c = next(iter(s["candidates"].values()))
        self.assertEqual(c["target_module"], "IN-09")
        self.assertEqual(c["activation_boundary"], "2026-12-13T00:00:00Z")
        self.assertEqual(c["status"], "DISCOVERED")
        self.assertFalse(c["automatic_promotion_allowed"])
        self.assertEqual(c["metrics"]["discovery"]["sample_n"], 40)
        self.assertFalse(s["promotion_gates"])
        self.assertFalse(s["production_versions"])

    def test_unqualified_evidence_cannot_enter_queue(self):
        from scripts.briefrooms_evolution_controller import _ingest_shadow_discoveries
        for field, value in [("sample_n", 39), ("mean_edge", .001),
                             ("mean_edge", float("nan")), ("verdict", "REJECTED"),
                             ("experiment_id", "wrong"), ("completed_at", "2026-11-30T00:00:00Z")]:
            with self.subTest(field=field, value=value):
                s = _default_state()
                raw = self._snapshot()
                raw["current_supported_results"][0][field] = value
                _ingest_shadow_discoveries(s, raw, "2026-12-13T00:00:00Z")
                self.assertFalse(s["candidates"])
        s = _default_state()
        raw = self._snapshot()
        raw["authority"]["automatic_promotion"] = True
        _ingest_shadow_discoveries(s, raw, "2026-12-13T00:00:00Z")
        self.assertFalse(s["candidates"])

    def test_disabled_source_retires_pending_candidate_without_rewriting_history(self):
        from scripts.briefrooms_evolution_controller import _ingest_shadow_discoveries
        s = _default_state()
        raw = self._snapshot()
        _ingest_shadow_discoveries(s, raw, "2026-12-13T00:00:00Z")
        raw["experiments"][0]["source_active"] = False
        _ingest_shadow_discoveries(s, raw, "2026-12-13T01:00:00Z")
        self.assertEqual(next(iter(s["candidates"].values()))["status"], "RETIRED")
        self.assertEqual(len(s["hypotheses"]), 1)
        self.assertFalse(s["production_versions"])

if __name__ == "__main__":
    unittest.main()
