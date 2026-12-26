"""Architecture guard must accept proven safe fallback, not unauthorized drift."""
import copy
import json
import unittest
from pathlib import Path

from scripts.validate_brace_controller_contract import validate_brace_controller

ROOT = Path(__file__).resolve().parents[1]
def fixture():
    registry = {
        "controller_state": "FALLBACK_BASELINE",
        "baseline_methodology_id": "portfolio-10k-baseline",
        "champion_methodology_id": "portfolio-10k-baseline",
        "challenger_methodology_id": "brace-portfolio-engine",
        "methodologies": [
            {"methodology_id": "portfolio-10k-baseline", "status": "ACTIVE_BASELINE",
             "parameters": {"immutable_source": True},
             "validation_results": {"immutable_baseline": True}},
            {"methodology_id": "brace-portfolio-engine", "status": "FALLBACK_BASELINE",
             "parameters": {"real_broker_access": False},
             "validation_results": {"active_paper_control": False}},
        ],
    }
    history = {"records": [{"methodology_id": "brace-portfolio-engine",
        "previous_status": "PROBATIONARY_CONTROL", "new_status": "FALLBACK_BASELINE",
        "conditions": {"fallback": {"STALE_DATA": True}},
        "reason": "Automatic fallback: STALE_DATA", "code_commit_sha": "a" * 40,
        "data_manifest_sha": "b" * 64, "promotion_id": "promotion-fixture",
        "evaluated_at": "2026-12-26T00:36:09+00:00"}]}
    authorization = {"enabled": True, "controller_status": "PROBATIONARY_CONTROL",
        "authorized_by": "site_owner", "paper_only": True, "real_broker_connected": False,
        "baseline_fallback_required": True}
    return registry, history, authorization


class BraceControllerContractTests(unittest.TestCase):
    def test_valid_fallback_and_existing_probation(self):
        registry, history, authorization = fixture()
        self.assertEqual(validate_brace_controller(registry, history, authorization), [])
        registry["controller_state"] = "PROBATIONARY_CONTROL"
        self.assertEqual(validate_brace_controller(registry, history, authorization), [])

    def test_unknown_state_fails(self):
        registry, history, authorization = fixture()
        registry["controller_state"] = "ACTIVE_PAPER_CONTROL"
        self.assertTrue(validate_brace_controller(registry, history, authorization))

    def test_wrong_champion_fails(self):
        registry, history, authorization = fixture()
        registry["champion_methodology_id"] = "brace-portfolio-engine"
        self.assertTrue(validate_brace_controller(registry, history, authorization))

    def test_duplicate_methodology_fails(self):
        registry, history, authorization = fixture()
        registry["methodologies"].append(copy.deepcopy(registry["methodologies"][0]))
        self.assertTrue(validate_brace_controller(registry, history, authorization))

    def test_invalid_fallback_state_fails(self):
        for field in ("active_paper_control", "real_broker_access", "immutability", "status"):
            with self.subTest(field=field):
                registry, history, authorization = fixture()
                if field == "active_paper_control":
                    registry["methodologies"][1]["validation_results"][field] = True
                elif field == "real_broker_access":
                    registry["methodologies"][1]["parameters"][field] = True
                elif field == "immutability":
                    registry["methodologies"][0]["parameters"]["immutable_source"] = False
                else:
                    registry["methodologies"][0]["status"] = "FALLBACK_BASELINE"
                self.assertTrue(validate_brace_controller(registry, history, authorization))

    def test_invalid_authorization_fails(self):
        registry, history, authorization = fixture()
        authorization["baseline_fallback_required"] = False
        self.assertTrue(validate_brace_controller(registry, history, authorization))

    def test_missing_invalid_or_superseded_transition_fails(self):
        for field in ("missing", "unknown_reason", "false_reason", "hash", "superseded"):
            with self.subTest(field=field):
                registry, history, authorization = fixture()
                record = history["records"][0]
                if field == "missing":
                    history["records"] = []
                elif field == "unknown_reason":
                    record["conditions"]["fallback"] = {"UNAUTHORIZED": True}
                elif field == "false_reason":
                    record["conditions"]["fallback"]["STALE_DATA"] = False
                elif field == "hash":
                    record["data_manifest_sha"] = "bad"
                else:
                    history["records"].append({**record, "new_status": "PROBATIONARY_CONTROL"})
                self.assertTrue(validate_brace_controller(registry, history, authorization))

    def test_repository_snapshot(self):
        def read(name):
            return json.loads((ROOT / "data/portfolio10k" / name).read_text())
        self.assertEqual(validate_brace_controller(read("methodology_registry.json"),
                         read("promotion_history.json"), read("control_authorization.json")), [])


if __name__ == "__main__":
    unittest.main()
