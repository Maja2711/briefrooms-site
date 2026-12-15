from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from scripts.experiment_registry_learning_extension import build_registry, _learning_details


class ExperimentRegistryABCLearningTests(unittest.TestCase):
    def test_learning_enriches_existing_abc_experiment_without_creating_eighth_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base_path = root / "data/investments/eurusd_abc_public_pl.json"
            base_path.parent.mkdir(parents=True, exist_ok=True)
            base_path.write_text(json.dumps({
                "generated_at": "2026-09-03T09:00:00Z",
                "engine_version": "eurusd-daily-abc-v1.3.0",
                "mode": "LIVE_SHADOW",
                "sample": {"captures": 12},
                "history": [],
            }), encoding="utf-8")
            learning_path = root / "data/investments/eurusd_abc_learning_public.json"
            learning_path.write_text(json.dumps({
                "schema_version": "eurusd-abc-learning-public-v1",
                "generated_at": "2026-09-03T09:00:00Z",
                "experiment_id": "eurusd-abc-live-shadow",
                "mode": "PROSPECTIVE_SHARED_LEARNING_LOOP",
                "episode_count": 9,
                "prospective_only": True,
                "historical_backfill": False,
                "decision_influence": False,
                "automatic_policy_mutation": False,
                "automatic_challenger_creation": True,
                "challenger_count": 1,
                "challengers": [{"challenger_id":"abc-ch-test","arm_id":"B","status":"SHADOW_CANDIDATE"}],
                "cross_arm_writeback": False,
                "arms": {
                    "A": {"episode_count": 3, "mean_r": -0.2, "hit_rate": 0.333, "dominant_error": "DIRECTION_OR_TIMING_FAILURE", "error_recurrence_rate": 1.0, "policy_stability": 1.0, "lesson_candidate": {"eligible": False}},
                    "B": {"episode_count": 3, "mean_r": 0.4, "hit_rate": 0.667, "dominant_error": "FOLLOW_THROUGH_FAILURE", "error_recurrence_rate": 1.0, "policy_stability": 1.0, "lesson_candidate": {"eligible": False}},
                    "C": {"episode_count": 3, "mean_r": 0.1, "hit_rate": 0.667, "dominant_error": None, "error_recurrence_rate": None, "policy_stability": 1.0, "lesson_candidate": {"eligible": False}},
                },
            }), encoding="utf-8")
            registry = build_registry(root)
        self.assertEqual(len(registry["experiments"]), 6)
        row = next(item for item in registry["experiments"] if item["id"] == "eurusd-abc-live-shadow")
        learning = row["details"]["learning_loop"]
        self.assertTrue(learning["available"])
        self.assertEqual(learning["episode_count"], 9)
        self.assertEqual(set(learning["arms"]), {"A", "B", "C"})
        self.assertFalse(learning["automatic_policy_mutation"])
        self.assertTrue(learning["automatic_challenger_creation"])
        self.assertEqual(learning["challenger_count"], 1)
        self.assertEqual(learning["challengers"][0]["status"], "SHADOW_CANDIDATE")
        self.assertFalse(learning["decision_influence"])
        self.assertFalse(row["production_impact"])
        self.assertFalse(row["automatic_promotion"])

    def test_episode_count_uses_actual_input_not_fixture_constant(self):
        missing = object()
        for value, expected in ((missing, 0), (None, 0), ("", 0), (False, 0), (True, 1),
                                (0, 0), (1, 1), (7, 7), (9, 9), (23, 23), ("42", 42)):
            with self.subTest(value=value):
                payload = {"experiment_id": "eurusd-abc-live-shadow",
                           "prospective_only": True, "historical_backfill": False,
                           "automatic_policy_mutation": False, "decision_influence": False,
                           "cross_arm_writeback": False, "automatic_challenger_creation": False,
                           "arms": {"A": {"episode_count": 1}}}
                if value is not missing:
                    payload["episode_count"] = value
                original_payload = copy.deepcopy(payload)
                result = _learning_details(payload)
                self.assertEqual(payload, original_payload)
                self.assertEqual(result["episode_count"], expected)
                self.assertFalse(result["decision_influence"])
                self.assertFalse(result["automatic_policy_mutation"])
                self.assertFalse(result["historical_backfill"])
                self.assertFalse(result["cross_arm_writeback"])
                self.assertFalse(result["automatic_challenger_creation"])
                self.assertTrue(result["prospective_only"])


if __name__ == "__main__":
    unittest.main()
