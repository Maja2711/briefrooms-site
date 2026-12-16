import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import brs_learning_repair_pilot as pilot
from scripts import brs_learning_repair_verifier as verifier

BASE = "a" * 40
RUN = "1234"
ATTEMPT = "2"
GOOD = 'int(learning.get("episode_count") or 0)'
BAD = '0'
# Frozen synthetic controller fixture; deliberately independent of live source.
SOURCE = '''
def _learning_details(learning):
    return {
        "schema_version": 1,
        "arms": [],
        "episode_count": COUNT,
        "historical_backfill": False,
    }
'''.replace("COUNT", BAD)
TARGET_TEST = '''
import unittest
from scripts.experiment_registry_learning_extension import _learning_details
class ExperimentRegistryABCLearningTests(unittest.TestCase):
    def test_learning_enriches_existing_abc_experiment_without_creating_eighth_row(self):
        self.assertEqual(_learning_details({"episode_count": 9})["episode_count"], 9)
    def test_varied_counts(self):
        for count in (0, 3, 17):
            self.assertEqual(_learning_details({"episode_count": count})["episode_count"], count)
'''
FULL_TEST = '''
import unittest
from scripts.experiment_registry_learning_extension import _learning_details
class RegistryTests(unittest.TestCase):
    def test_output_is_read_only(self):
        data = {"episode_count": 4}
        self.assertFalse(_learning_details(data)["historical_backfill"])
        self.assertEqual(data, {"episode_count": 4})
'''


class LearningRepairVerifierTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inputs = {pilot.TARGET: SOURCE, pilot.FILES[1]: "# fixture only\n",
                       pilot.FILES[2]: TARGET_TEST, pilot.FILES[3]: FULL_TEST}
        self.manifest = {path: hashlib.sha256(data.encode()).hexdigest()
                         for path, data in self.inputs.items()}
        self.raw = {"diagnosis": "lost count", "old": '"episode_count": 0,',
                    "new": '"episode_count": ' + GOOD + ","}
        self.candidate = SOURCE.replace(self.raw["old"], self.raw["new"]).encode()
        # Explicit synthetic test-double metadata only; no provider is used.
        red_ids = list(pilot.TARGET_SUITE)
        green_ids = sorted(red_ids + [
            pilot.SUITE[0] + ".ExperimentRegistryABCLearningTests.test_varied_counts",
            pilot.SUITE[1] + ".RegistryTests.test_output_is_read_only",
        ])
        self.report = {
            "status": "verified_proposal", "base_sha": BASE, "run_id": RUN,
            "run_attempt": ATTEMPT, "mode": "synthetic_rehearsal",
            "authority": "artifact_only", "target": pilot.TARGET,
            "fixture_sha256": self.manifest,
            "source_sha256": self.manifest[pilot.TARGET],
            "test_sha256": self.manifest[pilot.FILES[2]],
            "diagnosis": self.raw["diagnosis"],
            "replacement": {key: self.raw[key] for key in ("old", "new")},
            "candidate_sha256": verifier.digest(self.candidate),
            "candidate_blob_sha": verifier.blob_identity(self.candidate),
            "proposal_source": "governed_model", "model_invocations": 1,
            "red": {"passed": False, "assertion_red": True, "test_count": 1,
                    "output_sha256": "b" * 64, "returncode": 1,
                    "expected_ids": red_ids, "observed_ids": red_ids},
            "green": {"passed": True, "assertion_red": False, "test_count": 3,
                      "output_sha256": "c" * 64, "returncode": 0,
                      "expected_ids": green_ids, "observed_ids": green_ids},
        }
        self.calls = []

    def export(self, base, work, mode):
        self.assertEqual((base, mode), (BASE, "synthetic_rehearsal"))
        for path, text in self.inputs.items():
            dest = work / path
            dest.parent.mkdir(exist_ok=True)
            dest.write_text(text, encoding="utf-8")

    def sandbox(self, work, modules):
        self.calls.append((work, modules))
        return subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", *modules],
                              cwd=work, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, check=False)

    def verify(self, report=None, **kwargs):
        return verifier.verify_report(self.report if report is None else report,
                                      BASE, RUN, ATTEMPT,
                                      event=kwargs.pop("event", "workflow_dispatch"),
                                      expected_mode=kwargs.pop("expected_mode", "synthetic_rehearsal"),
                                      export=kwargs.pop("export", self.export),
                                      sandbox=kwargs.pop("sandbox", self.sandbox), **kwargs)

    def test_fresh_separate_red_green_replay(self):
        outcome = self.verify()
        self.assertEqual(outcome["status"], "independently_verified_proposal", outcome)
        self.assertEqual(outcome["candidate_blob_sha"], self.report["candidate_blob_sha"])
        self.assertEqual(outcome["candidate_sha256"], self.report["candidate_sha256"])
        self.assertEqual(outcome["fixture_sha256"], self.manifest)
        self.assertEqual(outcome["mode"], "synthetic_rehearsal")
        self.assertTrue(outcome["red"]["assertion_red"])
        self.assertTrue(outcome["green"]["passed"])
        self.assertEqual(outcome["green"]["test_count"], 3)
        self.assertEqual([item[1] for item in self.calls], [pilot.TARGET_SUITE, pilot.SUITE])
        self.assertNotEqual(self.calls[0][0], self.calls[1][0])
        self.assertTrue(all(not path.exists() for path, _ in self.calls))

    def test_stale_identity_and_wrong_scope_fail_before_execution(self):
        for field, value in (("base_sha", "b" * 40), ("run_id", "5678"),
                             ("run_attempt", "1"), ("mode", "invalid"),
                             ("target", "scripts/another.py"), ("authority", "release"),
                             ("proposal_source", "injected_test_double"),
                             ("model_invocations", 0), ("model_invocations", True)):
            with self.subTest(field=field):
                report = dict(self.report, **{field: value})
                export = Mock()
                result = self.verify(report, export=export)
                self.assertEqual(result["status"], "rejected", result)
                export.assert_not_called()

    def test_synthetic_rehearsal_never_replayed_on_schedule(self):
        for expected_mode in ("prospective", "synthetic_rehearsal"):
            export = Mock()
            result = self.verify(event="schedule", expected_mode=expected_mode, export=export)
            self.assertEqual(result["reason"], "synthetic_rehearsal_requires_manual_dispatch")
            export.assert_not_called()

    def test_report_mode_matches_trusted_dispatch_input(self):
        export = Mock()
        result = self.verify(expected_mode="prospective", export=export)
        self.assertEqual(result["reason"], "report_mode_mismatch")
        result = self.verify(dict(self.report, mode="prospective"), export=export)
        self.assertEqual(result["reason"], "report_mode_mismatch")
        export.assert_not_called()

    def test_builder_receipt_test_ids_must_match_actual_replay(self):
        report = copy.deepcopy(self.report)
        fake_ids = sorted("fake." + test_id for test_id in report["green"]["expected_ids"])
        report["green"]["expected_ids"] = fake_ids
        report["green"]["observed_ids"] = fake_ids
        result = self.verify(report)
        self.assertEqual(result["reason"], "independent_full_green_not_proven")
        self.assertEqual(len(self.calls), 2)

    def test_non_candidate_is_not_proof_and_never_executed(self):
        export = Mock()
        result = self.verify(dict(self.report, status="clean"), export=export)
        self.assertEqual(result["status"], "not_applicable")
        export.assert_not_called()

    def test_bad_manifest_and_candidate_hash_rejected(self):
        bad = copy.deepcopy(self.report)
        bad["fixture_sha256"][pilot.FILES[3]] = "d" * 64
        result = self.verify(bad)
        self.assertEqual(result["reason"], "reconstructed_fixture_hash_mismatch")
        self.assertEqual(self.calls, [])
        for field, value in (("candidate_blob_sha", "f" * 40),
                             ("candidate_sha256", "e" * 64)):
            with self.subTest(field=field):
                result = self.verify(dict(self.report, **{field: value}))
                self.assertEqual(result["reason"], "reconstructed_candidate_hash_mismatch")
                self.assertEqual(self.calls, [])

    def test_mutation_outside_projection_rejected_even_with_correct_hashes(self):
        old = '"historical_backfill": False,'
        new = '"historical_backfill": True,'
        changed = SOURCE.replace(old, new).encode()
        report = dict(self.report, replacement={"old": old, "new": new},
                      candidate_sha256=verifier.digest(changed),
                      candidate_blob_sha=verifier.blob_identity(changed))
        result = self.verify(report)
        self.assertEqual(result["reason"], "replacement_out_of_scope")
        self.assertEqual(self.calls, [])

    def test_preexisting_green_is_not_a_valid_red_regression(self):
        report = copy.deepcopy(self.report)
        report["red"]["test_count"] = 2
        result = self.verify(report)
        self.assertEqual(result["reason"], "invalid_builder_test_receipts")
        self.assertEqual(self.calls, [])
        def false_red(work, modules):
            return subprocess.CompletedProcess(
                [], 0, stdout="Ran 1 test in 0.000s\n\nOK\n")
        result = self.verify(sandbox=false_red)
        self.assertEqual(result["reason"], "independent_assertion_red_not_proven")

    def test_hardcoded_single_fixture_answer_fails_independent_full_suite(self):
        report = copy.deepcopy(self.report)
        report["replacement"]["new"] = '"episode_count": 9,'
        blob = SOURCE.replace(self.raw["old"], report["replacement"]["new"]).encode()
        report["candidate_sha256"] = verifier.digest(blob)
        report["candidate_blob_sha"] = verifier.blob_identity(blob)
        result = self.verify(report)
        self.assertEqual(result["status"], "rejected", result)
        # A stricter expression grammar can reject the literal before replay.
        self.assertIn(result["reason"], {"replacement_out_of_scope",
                                          "independent_full_green_not_proven"})

    def test_infrastructure_error_not_proven(self):
        result = self.verify(sandbox=Mock(side_effect=subprocess.TimeoutExpired("docker", 1)))
        self.assertEqual(result["status"], "infra")
        self.assertNotIn("candidate_blob_sha", result)

    def test_cli_fails_closed_for_non_candidate_except_prospective_clean(self):
        env = {
            "GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": verifier.heal.REPO,
            "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch",
            "BR_LEARNING_REPAIR_PILOT_ENABLED": "true", "GITHUB_SHA": BASE,
            "GITHUB_RUN_ID": RUN, "GITHUB_RUN_ATTEMPT": ATTEMPT,
        }
        report_path, output_path = self.root / "report.json", self.root / "out.json"
        with patch.dict(os.environ, env, clear=True), patch.object(sys, "argv", [
                "verifier", str(report_path), str(output_path)]), patch.object(
                    verifier.heal, "git", return_value=BASE):
            for mode in ("prospective", "synthetic_rehearsal"):
                for status in verifier.NONCANDIDATE_STATUSES:
                    with self.subTest(mode=mode, status=status):
                        os.environ["BR_LEARNING_REPAIR_REHEARSAL"] = (
                            "true" if mode == "synthetic_rehearsal" else "false")
                        report_path.write_text(json.dumps(dict(self.report, mode=mode, status=status)))
                        expected_exit = 0 if mode == "prospective" and status == "clean" else 1
                        self.assertEqual(verifier.main(), expected_exit)
                        output = json.loads(output_path.read_text())
                        self.assertEqual(output["status"], "not_applicable")
                        self.assertEqual(output["builder_status"], status)
                        self.assertEqual(output["mode"], mode)

    def test_cli_requires_explicit_trusted_mode_and_disallows_scheduled_rehearsal(self):
        env = {
            "GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": verifier.heal.REPO,
            "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "schedule",
            "BR_LEARNING_REPAIR_PILOT_ENABLED": "true", "GITHUB_SHA": BASE,
            "GITHUB_RUN_ID": RUN, "GITHUB_RUN_ATTEMPT": ATTEMPT,
        }
        report_path, output_path = self.root / "report.json", self.root / "out.json"
        with patch.dict(os.environ, env, clear=True), patch.object(sys, "argv", [
                "verifier", str(report_path), str(output_path)]), patch.object(
                    verifier.heal, "git") as git:
            for rehearsal in ("", "true", "False"):
                os.environ["BR_LEARNING_REPAIR_REHEARSAL"] = rehearsal
                self.assertEqual(verifier.main(), 1)
                self.assertEqual(json.loads(output_path.read_text())["reason"],
                                 "invalid_trusted_workflow_mode")
            git.assert_not_called()

    def test_duplicate_and_oversized_report_rejected(self):
        report = self.root / "report.json"
        report.write_text('{"status":"clean","status":"verified_proposal"}')
        with self.assertRaises(ValueError):
            verifier.load_report(report)
        report.write_text("x" * (verifier.MAX_REPORT_BYTES + 1))
        with self.assertRaises(ValueError):
            verifier.load_report(report)


if __name__ == "__main__":
    unittest.main()
