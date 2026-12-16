import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import stat
import tempfile
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

from scripts import brs_learning_repair_pilot as pilot

BASE = "a" * 40


# Frozen, known-good controller test fixture sampled from the reviewed target at
# 913f13e09a480e4872f0d3579093ce5becf6e76f. Do not copy the checkout target into
# controller self-tests: a real eligible defect would otherwise shut off repair.
# Only this test process uses the snapshot; run_pilot and Experiment Registry
# still read the actual checked-out source and run the actual registry tests.
FROZEN_TARGET_SOURCE = r'''#!/usr/bin/env python3
"""Canonical Experiment Registry extension for A/B/C learning evidence.

The logical experiment inventory remains unchanged. This adapter reuses the
existing Experiment Registry builder and enriches only the EURUSD A/B/C row
with sanitized evidence from its shared learning loop. No eighth experiment is
created and no promotion/production authority is added.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Mapping

try:
    from experiment_registry import DEFAULT_OUTPUT, build_registry as build_base_registry
except ModuleNotFoundError:
    from scripts.experiment_registry import DEFAULT_OUTPUT, build_registry as build_base_registry


def _load(root: Path, relative: str) -> dict[str, Any]:
    path = root / relative
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _learning_details(learning: Mapping[str, Any]) -> dict[str, Any]:
    if not learning:
        return {
            "available": False,
            "episode_count": 0,
            "automatic_policy_mutation": False,
            "decision_influence": False,
            "arms": {},
        }
    if learning.get("experiment_id") != "eurusd-abc-live-shadow":
        raise ValueError("A/B/C learning projection is not bound to canonical experiment")
    arms = learning.get("arms") if isinstance(learning.get("arms"), Mapping) else {}
    return {
        "available": True,
        "schema_version": learning.get("schema_version"),
        "mode": learning.get("mode"),
        "episode_count": int(learning.get("episode_count") or 0),
        "prospective_only": bool(learning.get("prospective_only")),
        "historical_backfill": bool(learning.get("historical_backfill")),
        "automatic_policy_mutation": bool(learning.get("automatic_policy_mutation")),
        "decision_influence": bool(learning.get("decision_influence")),
        "cross_arm_writeback": bool(learning.get("cross_arm_writeback")),
        "automatic_challenger_creation": bool(learning.get("automatic_challenger_creation")),
        "challenger_count": int(learning.get("challenger_count") or 0),
        "challengers": list(learning.get("challengers") or []),
        "arms": {
            arm: {
                "episode_count": int((arms.get(arm) or {}).get("episode_count") or 0),
                "hit_rate": (arms.get(arm) or {}).get("hit_rate"),
                "mean_r": (arms.get(arm) or {}).get("mean_r"),
                "dominant_error": (arms.get(arm) or {}).get("dominant_error"),
                "error_recurrence_rate": (arms.get(arm) or {}).get("error_recurrence_rate"),
                "recent_vs_prior_mean_r_delta": (arms.get(arm) or {}).get("recent_vs_prior_mean_r_delta"),
                "policy_stability": (arms.get(arm) or {}).get("policy_stability"),
                "lesson_candidate": (arms.get(arm) or {}).get("lesson_candidate"),
            }
            for arm in ("A", "B", "C")
        },
    }


def build_registry(root: Path) -> dict[str, Any]:
    registry = build_base_registry(root)
    learning_public = _load(root, "data/investments/eurusd_abc_learning_public.json")
    learning = _learning_details(learning_public)
    row = next((item for item in registry.get("experiments", []) if item.get("id") == "eurusd-abc-live-shadow"), None)
    if row is None:
        raise ValueError("canonical registry missing eurusd-abc-live-shadow")
    details = row.get("details") if isinstance(row.get("details"), dict) else {}
    details["learning_loop"] = learning
    row["details"] = details
    notes = list(row.get("notes") or [])
    note = "A/B/C use one prospective LearningEpisode contract with isolated per-arm memory; policy mutation remains gated and disabled automatically."
    if note not in notes:
        notes.append(note)
    row["notes"] = notes
    return registry


def main() -> int:
    parser = argparse.ArgumentParser(description="Build canonical Experiment Registry with A/B/C learning evidence")
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    payload = build_registry(args.root)
    output = args.output if args.output.is_absolute() else args.root / args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def unittest_result(work, modules, outcome="ok"):
    """Build complete unittest -v receipts using the exact expected case IDs."""
    ids = pilot.expected_tests(modules, work)
    assert ids
    if outcome == "truncated":
        # A fake summary alone cannot establish that the expected cases ran.
        return SimpleNamespace(returncode=0, stdout=f"Ran {len(ids)} tests in 0.001s\nOK\n")
    if outcome == "wrong_id":
        valid = unittest_result(work, modules)
        wrong_id = "tests.wrong.Test." + ids[0].rsplit(".", 1)[-1]
        return SimpleNamespace(returncode=0, stdout=valid.stdout.replace(ids[0], wrong_id, 1))
    if outcome == "duplicate":
        valid = unittest_result(work, modules)
        return SimpleNamespace(returncode=0, stdout=valid.stdout.splitlines()[0] + "\n" + valid.stdout)
    status = {
        "ok": "ok", "failure": "FAIL", "error": "ERROR", "skipped": "skipped 'fixture skip'",
    }[outcome]
    rows = []
    for index, case_id in enumerate(ids):
        test = case_id.rsplit(".", 1)[-1]
        rows.append(f"{test} ({case_id}) ... {status if index == 0 else 'ok'}")
    if outcome in {"failure", "error"}:
        # Match real verbose unittest structure, including an assertion/error
        # traceback and one explicit named failure/error heading.
        case_id = ids[0]
        test = case_id.rsplit(".", 1)[-1]
        kind = "FAIL" if outcome == "failure" else "ERROR"
        rows.extend((
            "",
            "======================================================================",
            f"{kind}: {test} ({case_id})",
            "----------------------------------------------------------------------",
            "Traceback (most recent call last):",
            '  File "fixture.py", line 10, in test_fixture',
            "    self.assertEqual(value, expected)",
            "AssertionError: 0 != 9" if outcome == "failure" else "RuntimeError: fixture error",
        ))
    rows.extend((
        "",
        "----------------------------------------------------------------------",
        f"Ran {len(ids)} test{'s' if len(ids) != 1 else ''} in 0.001s",
        "",
        {"ok": "OK", "failure": "FAILED (failures=1)", "error": "FAILED (errors=1)",
         "skipped": "OK (skipped=1)"}[outcome],
    ))
    return SimpleNamespace(returncode=int(outcome in {"failure", "error"}), stdout="\n".join(rows) + "\n")


class LearningRepairPilotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        root = Path(__file__).resolve().parents[1]
        for path in pilot.FILES:
            target = self.work / path
            target.parent.mkdir(exist_ok=True)
            if path == pilot.TARGET:
                target.write_text(FROZEN_TARGET_SOURCE, encoding="utf-8")
            else:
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

    def test_count_requires_null_safe_normalization(self):
        self.inject()
        corrupt = self.target.read_text()
        for bad in ('"episode_count": int(learning.get("episode_count", 0)),',
                    '"episode_count": int(learning.get("episode_count")),',
                    '"episode_count": learning.get("episode_count") or 0,'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                pilot.validate_replacement(corrupt, dict(self.proposal, new=bad))
        equivalent = '"episode_count": int(learning.get("episode_count", 0) or 0),'
        candidate = pilot.validate_replacement(corrupt, dict(self.proposal, new=equivalent))
        self.assertIn(equivalent, candidate)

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
        sandbox = Mock(side_effect=unittest_result)
        report = pilot.run_pilot(self.work, BASE, propose=model, sandbox=sandbox)
        self.assertEqual(report["status"], "clean")
        model.assert_not_called()

    def test_infrastructure_error_never_calls_model(self):
        model = Mock()
        sandbox = Mock(side_effect=lambda work, modules: unittest_result(work, modules, "error"))
        report = pilot.run_pilot(self.work, BASE, propose=model, sandbox=sandbox)
        self.assertEqual(report["status"], "unscoped_or_infrastructure_failure")
        model.assert_not_called()

    def test_sandbox_exception_is_infrastructure_failure(self):
        model = Mock()
        sandbox = Mock(side_effect=RuntimeError("internal infrastructure details"))
        report = pilot.run_pilot(self.work, BASE, propose=model, sandbox=sandbox)
        self.assertEqual(report["status"], "infrastructure_failure", report)
        self.assertEqual(report["error_kind"], "RuntimeError")
        self.assertEqual(report["model_invocations"], 0)
        self.assertNotIn("internal infrastructure details", repr(report))
        model.assert_not_called()

    def test_provider_exception_is_not_a_repair(self):
        self.inject()
        before = self.target.read_text()
        model = Mock(side_effect=RuntimeError("private provider details"))
        sandbox = Mock(side_effect=lambda work, modules: unittest_result(work, modules, "failure"))
        report = pilot.run_pilot(self.work, BASE, propose=model, sandbox=sandbox)
        self.assertEqual(report["status"], "provider_unavailable", report)
        self.assertEqual(report["error_kind"], "RuntimeError")
        self.assertEqual(report["model_invocations"], 1)
        self.assertEqual(report["proposal_source"], "injected_test_double")
        self.assertTrue(report["red"]["assertion_red"])
        self.assertNotIn("candidate_blob_sha", report)
        self.assertNotIn("private provider details", repr(report))
        self.assertEqual(sandbox.call_count, 1)
        self.assertEqual(self.target.read_text(), before)

    def test_rehearsal_flag_requires_manual_main_dispatch(self):
        env = {
            "GITHUB_REPOSITORY": pilot.heal.REPO, "GITHUB_REF": "refs/heads/main",
            "BR_LEARNING_REPAIR_PILOT_ENABLED": "true", "GITHUB_EVENT_NAME": "schedule",
        }
        with patch.dict(os.environ, env, clear=True), patch.object(
            sys, "argv", ["pilot", "receipt.json", "--rehearsal"]
        ), patch.object(pilot.heal, "git") as git:
            with self.assertRaisesRegex(SystemExit, "manual dispatch"):
                pilot.main()
            git.assert_not_called()

    def test_rehearsal_export_changes_only_ephemeral_target(self):
        # Exercise the export against a fresh local git repository; no remote
        # operations or production source writes are involved.
        checkout = self.work / "local_repo"
        checkout.mkdir()
        for rel in pilot.FILES:
            dest = checkout / rel
            dest.parent.mkdir(exist_ok=True)
            shutil.copyfile(self.work / rel, dest)

        def git(*args):
            result = subprocess.run(
                ["git", *args], cwd=checkout, text=True, check=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
            return result.stdout.strip()

        git("init", "--quiet")
        git("add", ".")
        git("-c", "user.name=Controller Test", "-c", "user.email=controller@example.invalid",
            "commit", "--quiet", "-m", "frozen controller test fixture")
        base = git("rev-parse", "HEAD")
        prospective = self.work / "prospective"
        rehearsal = self.work / "rehearsal"
        prospective.mkdir()
        rehearsal.mkdir()
        with patch.object(pilot.heal, "ROOT", checkout):
            pilot.export_fixture(base, prospective, "prospective")
            pilot.export_fixture(base, rehearsal, "synthetic_rehearsal")
        expected = self.original.replace(pilot.REHEARSAL_OLD, pilot.REHEARSAL_BAD, 1)
        self.assertNotEqual(expected, self.original)
        self.assertEqual((prospective / pilot.TARGET).read_text(), self.original)
        self.assertEqual((rehearsal / pilot.TARGET).read_text(), expected)
        for rel in pilot.FILES:
            if rel != pilot.TARGET:
                self.assertEqual((rehearsal / rel).read_bytes(), (prospective / rel).read_bytes())
        self.assertEqual((checkout / pilot.TARGET).read_text(), self.original)
        self.assertEqual(git("status", "--porcelain"), "")

        model = Mock(return_value={
            "diagnosis": "lost episode count", "old": pilot.REHEARSAL_BAD, "new": pilot.REHEARSAL_OLD,
        })
        sandbox = Mock(side_effect=lambda work, modules: unittest_result(
            work, modules, "failure" if modules == pilot.TARGET_SUITE else "ok"))
        report = pilot.run_pilot(rehearsal, base, propose=model, sandbox=sandbox, mode="synthetic_rehearsal")
        self.assertEqual(report["status"], "verified_proposal", report)
        self.assertEqual(report["mode"], "synthetic_rehearsal")
        self.assertEqual(report["proposal_source"], "injected_test_double")
        self.assertEqual(report["fixture_sha256"], pilot.fixture_hashes(rehearsal))
        self.assertEqual((rehearsal / pilot.TARGET).read_text(), expected)

    def test_incomplete_preflight_receipts_never_call_model(self):
        for outcome in ("skipped", "truncated", "wrong_id", "duplicate"):
            with self.subTest(outcome=outcome):
                model = Mock()
                sandbox = Mock(side_effect=lambda work, modules: unittest_result(work, modules, outcome))
                report = pilot.run_pilot(self.work, BASE, propose=model, sandbox=sandbox)
                self.assertEqual(report["status"], "unscoped_or_infrastructure_failure", report)
                self.assertEqual(report["model_invocations"], 0)
                self.assertNotIn("candidate_blob_sha", report)
                model.assert_not_called()

    def test_incomplete_green_receipts_cannot_verify_proposal(self):
        self.inject()
        before = self.target.read_text()
        for outcome in ("skipped", "truncated", "wrong_id", "duplicate"):
            with self.subTest(outcome=outcome):
                sandbox = Mock(side_effect=lambda work, modules: unittest_result(
                    work, modules, "failure" if modules == pilot.TARGET_SUITE else outcome))
                report = pilot.run_pilot(self.work, BASE, propose=Mock(return_value=self.proposal),
                                         sandbox=sandbox)
                self.assertNotEqual(report["status"], "verified_proposal", report)
                self.assertNotIn("candidate_blob_sha", report)
                self.assertEqual(self.target.read_text(), before)

    def test_mutating_episode_count_expression_is_rejected(self):
        self.inject()
        before = self.target.read_text()
        unsafe = dict(self.proposal, new=(
            '"episode_count": learning.update({"decision_influence": True}) or '
            'int(learning.get("episode_count") or 0),'
        ))
        with self.assertRaises((ValueError, SyntaxError)):
            pilot.validate_replacement(before, unsafe)
        sandbox = Mock(side_effect=lambda work, modules: unittest_result(
            work, modules, "failure" if modules == pilot.TARGET_SUITE else "ok"))
        report = pilot.run_pilot(self.work, BASE, propose=Mock(return_value=unsafe), sandbox=sandbox)
        self.assertNotEqual(report["status"], "verified_proposal", report)
        self.assertNotIn("candidate_blob_sha", report)
        self.assertEqual(sandbox.call_count, 1)
        self.assertEqual(self.target.read_text(), before)

    def test_bounded_verified_artifact_does_not_change_base(self):
        self.inject()
        bad = self.target.read_text()
        test_runner = Mock(side_effect=lambda work, modules: unittest_result(
            work, modules, "failure" if modules == pilot.TARGET_SUITE else "ok"))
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

    def test_controller_preflight_survives_eligible_checkout_regression(self):
        # Exercise the actual controller preflight in a different checkout with
        # an already-broken target. We intentionally omit this parent test from
        # the child suite to prevent recursion. No production files are edited.
        checkout = self.work / "checkout"
        checkout.mkdir()
        root = Path(__file__).resolve().parents[1]
        controller_files = (
            "scripts/brs_learning_repair_pilot.py", "scripts/brs_self_healing.py",
            "scripts/brs_engineering_loop.py", "tests/test_brs_learning_repair_pilot.py",
        )
        for path in (*pilot.FILES, *controller_files):
            dest = checkout / path
            dest.parent.mkdir(exist_ok=True)
            if path == pilot.TARGET:
                self.assertEqual(self.original.count(self.old), 1)
                deployed_fault = '"episode_count": -1,  # pre-existing defect'
                corrupt_source = self.original.replace(self.old, deployed_fault)
                dest.write_text(corrupt_source, encoding="utf-8")
            else:
                shutil.copyfile(root / path, dest)
        for package in ("scripts", "tests"):
            (checkout / package / "__init__.py").touch()

        tests = unittest.defaultTestLoader.getTestCaseNames(type(self))
        preflight = [
            "tests.test_brs_learning_repair_pilot.LearningRepairPilotTests." + name
            for name in tests if name != self._testMethodName
        ]
        # The outer CI runs the real Docker regression separately; the nested
        # checkout proof exercises the controller's subprocess tests without
        # running Docker twice.
        result = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "-v", *preflight],
            cwd=checkout, env=dict(os.environ, BR_HEAL_SANDBOX_TEST="0"),
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual((checkout / pilot.TARGET).read_text(), corrupt_source)

        # Real projection tests must still turn red on that exact checkout.
        red = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "-v", *pilot.TARGET_SUITE],
            cwd=checkout, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, check=False,
        )
        self.assertEqual(red.returncode, 1, red.stdout)
        self.assertIn("FAIL: " + pilot.TEST_NAME, red.stdout)

        # The production pilot receives the actual corrupted target, not the
        # frozen controller fixture, and verifies a repair without changing it.
        proposal = {"diagnosis": "lost episode count", "old": deployed_fault, "new": self.old}
        model = Mock(return_value=proposal)
        observed = []

        def run_fixture(work, modules):
            check = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "-v", *modules],
                cwd=work, text=True, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, check=False,
            )
            observed.append(check.returncode)
            return check

        report = pilot.run_pilot(checkout, BASE, propose=model, sandbox=run_fixture)
        self.assertEqual(report["status"], "verified_proposal", report)
        self.assertEqual(report["authority"], "artifact_only")
        self.assertEqual(report["source_sha256"], hashlib.sha256(corrupt_source.encode()).hexdigest())
        self.assertEqual(model.call_args.args[0], corrupt_source)
        self.assertEqual(observed, [1, 0])
        self.assertEqual((checkout / pilot.TARGET).read_text(), corrupt_source)

    @unittest.skipUnless(os.environ.get("BR_HEAL_SANDBOX_TEST") == "1", "Docker integration opt-in")
    def test_real_synthetic_regression_red_green(self):
        self.inject()
        bad = self.target.read_text()
        result = pilot.run_pilot(self.work, BASE, propose=Mock(return_value=self.proposal))
        self.assertEqual(result["status"], "verified_proposal", result)
        self.assertEqual(self.target.read_text(), bad)


if __name__ == "__main__":
    unittest.main()
