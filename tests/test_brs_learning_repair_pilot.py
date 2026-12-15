import os
from pathlib import Path
import shutil
import subprocess
import sys
import stat
import tempfile
import unittest
from unittest.mock import Mock
from types import SimpleNamespace

from scripts import brs_learning_repair_pilot as pilot

BASE = "a" * 40


class LearningRepairPilotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        root = Path(__file__).resolve().parents[1]
        for path in pilot.FILES:
            target = self.work / path
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(root / path, target)
        for package in ("scripts", "tests"):
            (self.work / package / "__init__.py").touch()
        self.target = self.work / pilot.TARGET
        self.original = self.target.read_text()
        self.old = '"episode_count": int(learning.get("episode_count") or 0),'
        self.bad = '"episode_count": 0,  # injected synthetic regression'
        self.proposal = {"diagnosis": "lost episode count", "old": self.bad, "new": self.old}

    def inject(self):
        self.assertEqual(self.original.count(self.old), 1)
        self.target.write_text(self.original.replace(self.old, self.bad))

    def test_exact_projection_body_only(self):
        self.inject()
        self.assertEqual(pilot.validate_replacement(self.target.read_text(), self.proposal), self.original)
        for old, new in (("import json", "import os"),
                         ("registry = build_base_registry(root)", "registry = {}"),
                         ('"decision_influence": bool(learning.get("decision_influence")),', '"decision_influence": True,'),
                         (self.bad, '"episode_count": open("data"),')):
            with self.assertRaises((ValueError, SyntaxError)):
                pilot.validate_replacement(self.target.read_text(), dict(self.proposal, old=old, new=new))

    def test_clean_never_calls_model(self):
        model = Mock()
        sandbox = Mock(return_value=SimpleNamespace(returncode=0, stdout="Ran 1 test\nOK"))
        report = pilot.run_pilot(self.work, BASE, propose=model, sandbox=sandbox)
        self.assertEqual(report["status"], "clean")
        model.assert_not_called()

    def test_infrastructure_error_never_calls_model(self):
        model = Mock()
        sandbox = Mock(return_value=SimpleNamespace(returncode=1, stdout="ERROR: test_unknown\nRan 1 test"))
        report = pilot.run_pilot(self.work, BASE, propose=model, sandbox=sandbox)
        self.assertEqual(report["status"], "unscoped_or_infrastructure_failure")
        model.assert_not_called()

    def test_bounded_verified_artifact_does_not_change_base(self):
        self.inject()
        bad = self.target.read_text()
        red = SimpleNamespace(returncode=1, stdout="FAIL: " + pilot.TEST_NAME + " (tests.synthetic)\nRan 1 test")
        green = SimpleNamespace(returncode=0, stdout="Ran 12 tests\nOK")
        test_runner = Mock(side_effect=[red, green])
        result = pilot.run_pilot(self.work, BASE, propose=Mock(return_value=self.proposal), sandbox=test_runner)
        self.assertEqual(result["status"], "verified_proposal")
        self.assertEqual(result["authority"], "artifact_only")
        self.assertEqual(test_runner.call_args.args[1], pilot.SUITE)
        self.assertEqual(self.target.read_text(), bad)

    def test_scoped_fixture_permissions_and_real_assertion_red_green(self):
        self.inject()
        private = self.work / "private-token"
        private.write_text("not a fixture")
        observed = []
        def check_fixture(root, modules):
            self.assertNotEqual(root, self.work)
            self.assertEqual(stat.S_IMODE(root.stat().st_mode), 0o755)
            for rel in pilot.FILES:
                path = root / rel
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
                self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o755)
            self.assertFalse((root / private.name).exists())
            result = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "-v", *modules],
                cwd=root, text=True, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, check=False,
            )
            observed.append(result.returncode)
            return result
        result = pilot.run_pilot(self.work, BASE, propose=Mock(return_value=self.proposal),
                                 sandbox=check_fixture)
        self.assertEqual(result["status"], "verified_proposal", result)
        self.assertEqual(observed, [1, 0])
        self.assertIn(self.bad, self.target.read_text())

    def test_hardcoded_fixture_answer_is_not_verified(self):
        self.inject()
        cheat = dict(self.proposal, new='"episode_count": 9,')
        def run_fixture(root, modules):
            return subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "-v", *modules],
                cwd=root, text=True, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, check=False,
            )
        report = pilot.run_pilot(self.work, BASE, propose=Mock(return_value=cheat),
                                 sandbox=run_fixture)
        self.assertEqual(report["status"], "exhausted", report)
        self.assertNotIn("candidate_blob_sha", report)

    @unittest.skipUnless(os.environ.get("BR_HEAL_SANDBOX_TEST") == "1", "Docker integration opt-in")
    def test_real_synthetic_regression_red_green(self):
        self.inject()
        bad = self.target.read_text()
        result = pilot.run_pilot(self.work, BASE, propose=Mock(return_value=self.proposal))
        self.assertEqual(result["status"], "verified_proposal", result)
        self.assertEqual(self.target.read_text(), bad)


if __name__ == "__main__":
    unittest.main()
