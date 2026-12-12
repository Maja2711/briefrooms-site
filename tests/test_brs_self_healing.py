import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import brs_self_healing as heal


class SelfHealingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.chmod(0o755)
        (self.root / "scripts").mkdir()
        (self.root / "tests").mkdir()
        self.path = heal.MODULES[0]
        (self.root / self.path).write_text("def match():\n    return False\n")
        self.fp = "1234567890abcdef"
        self.sha = "a" * 40
        self.raw = {
            "diagnosis": "missed duplicate",
            "edits": [{"path": self.path, "old": "return False", "new": "return True"}],
            "regression": "import unittest\nfrom scripts.news_editorial_guard import match\n"
                          "class Regression(unittest.TestCase):\n"
                          "    def test_match(self):\n        self.assertTrue(match())\n",
        }

    def test_native_required_controller_check_is_not_path_filtered(self):
        workflow = (Path(__file__).resolve().parents[1] /
                    ".github/workflows/brs-self-healing.yml").read_text()
        # A filtered workflow never emits a required check for an unrelated PR.
        self.assertRegex(workflow, r"(?m)^  pull_request:\n  workflow_dispatch:$")

    def test_apply_only_scoped_source_and_new_test(self):
        plan = heal.prepare_plan(self.raw, self.root, self.sha, self.fp)
        self.assertEqual(heal.apply_plan(plan, self.root),
                         sorted([self.path, heal.test_path(self.fp)]))
        self.assertIn("return True", (self.root / self.path).read_text())
        self.assertTrue((self.root / heal.test_path(self.fp)).is_file())
        self.assertIn("tests.test_brs_heal_" + self.fp, heal.suite(self.root))

    def test_reject_unscoped_paths(self):
        for path in ("../outside.py", ".github/workflows/publish-news.yml",
                     "data/news/pl.json", "tests/test_news_editorial_guard.py",
                     "scripts/brs_self_healing.py", "scripts/stock_trading.py"):
            with self.subTest(path=path):
                raw = dict(self.raw, edits=[dict(self.raw["edits"][0], path=path)])
                with self.assertRaises(ValueError):
                    heal.prepare_plan(raw, self.root, self.sha, self.fp)

    def test_reject_stale_and_ambiguous_snippets(self):
        for old in ("not present", "r"):
            raw = dict(self.raw, edits=[dict(self.raw["edits"][0], old=old)])
            with self.assertRaises(ValueError):
                heal.prepare_plan(raw, self.root, self.sha, self.fp)

    def test_reject_symlink_and_existing_regression(self):
        plan = heal.prepare_plan(self.raw, self.root, self.sha, self.fp)
        test = self.root / heal.test_path(self.fp)
        test.write_text("# original")
        with self.assertRaises(ValueError):
            heal.apply_plan(plan, self.root)
        self.assertIn("return False", (self.root / self.path).read_text())
        target = self.root / self.path
        target.unlink()
        target.symlink_to(test)
        with self.assertRaises(ValueError):
            heal.prepare_plan(self.raw, self.root, self.sha, self.fp)

    def test_reject_invalid_python_and_incident(self):
        with self.assertRaises(SyntaxError):
            heal.prepare_plan(dict(self.raw, regression="def :"), self.root, self.sha, self.fp)
        with self.assertRaises(ValueError):
            heal.prepare_plan(self.raw, self.root, self.sha, "../../main")

    def test_reject_new_unsafe_code(self):
        for new in ("return __import__('os').system('id')", "return open('/tmp/data')"):
            raw = dict(self.raw, edits=[dict(self.raw["edits"][0], new=new)])
            with self.assertRaises(ValueError):
                heal.prepare_plan(raw, self.root, self.sha, self.fp)

    def test_commit_identity_reproducible_and_no_ref_movement(self):
        def git(*args):
            return subprocess.run(["git", *args], cwd=self.root, check=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True).stdout.strip()
        git("init", "-q")
        git("config", "user.name", "test")
        git("config", "user.email", "test@example.invalid")
        git("add", self.path)
        git("commit", "-qm", "base")
        base = git("rev-parse", "HEAD")
        plan = heal.prepare_plan(self.raw, self.root, base, self.fp)
        paths = heal.apply_plan(plan, self.root)
        stamp = "1795795200 +0000"
        with patch.object(heal, "ROOT", self.root):
            a = heal.candidate_commit(self.root, paths, base, self.fp, stamp)
            b = heal.candidate_commit(self.root, paths, base, self.fp, stamp)
        self.assertEqual(a, b)
        self.assertEqual(git("rev-parse", "HEAD"), base)
        self.assertEqual(sorted(git("diff", "--name-only", base, a).splitlines()), paths)
        self.assertEqual(git("show", a + ":" + self.path).splitlines()[-1].strip(), "return True")

    @unittest.skipUnless(os.environ.get("BR_HEAL_SANDBOX_TEST") == "1", "Docker integration opt-in")
    def test_real_isolated_regression_red_then_green(self):
        (self.root / "scripts/__init__.py").touch()
        (self.root / "tests/__init__.py").touch()
        plan = heal.prepare_plan(self.raw, self.root, self.sha, self.fp)
        regression = self.root / heal.test_path(self.fp)
        module = "tests.test_brs_heal_" + self.fp
        regression.write_text(plan["regression"])
        red = heal.sandbox(self.root, (module,))
        self.assertNotEqual(red.returncode, 0, red.stdout)
        self.assertIn("FAIL: test_match", red.stdout)
        regression.unlink()
        heal.apply_plan(plan, self.root)
        green = heal.sandbox(self.root, (module,))
        self.assertEqual(green.returncode, 0, green.stdout)
        self.assertIn("Ran 1 test", green.stdout)

    def test_sandbox_has_no_network_or_write_mount(self):
        with patch.object(heal, "cmd", return_value=SimpleNamespace(returncode=0, stdout="OK")) as run:
            heal.sandbox(self.root, ("tests.test_example",))
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--network") + 1], "none")
        self.assertIn("--read-only", args)
        self.assertIn(str(self.root) + ":/repo:ro", args)
        self.assertNotIn("GH_TOKEN", args)
        self.assertNotIn("GEMINI_API_KEY", args)

    def test_only_named_failed_tests_are_extracted(self):
        result = SimpleNamespace(stdout="FAIL: test_match (tests.foo.Bar.test_match)\n"
                                       "secret-like debug output\nRan 3 tests\n")
        self.assertEqual(heal.failures(result), ["test_match (tests.foo.Bar.test_match)"])

    def test_marker_mismatch_does_not_trigger_repair(self):
        (self.root / "data/system").mkdir(parents=True)
        (self.root / "data/news").mkdir()
        report = {"checked_at": datetime.now(timezone.utc).isoformat(), "status": "failed",
                  "marker": "old", "languages": {}}
        (self.root / "data/system/news_live_health.json").write_text(json.dumps(report))
        for lang in ("pl", "en"):
            (self.root / ("data/news/" + lang + ".json")).write_text(json.dumps({"marker": "new"}))
        self.assertEqual(heal.health_evidence(self.root), [])

    def test_writer_rejects_wrong_base_before_edit(self):
        report = self.root / "report.json"
        plan = heal.prepare_plan(self.raw, self.root, self.sha, self.fp)
        report.write_text(json.dumps({"status": "candidate", "plan": plan}))
        with patch.object(heal, "seen", return_value=False), patch.object(heal, "git", return_value="b"*40):
            with self.assertRaisesRegex(RuntimeError, "base mismatch"):
                heal.publish(report)

    def test_writer_never_edits_when_clean(self):
        report = self.root / "report.json"
        report.write_text(json.dumps({"status": "clean"}))
        with patch.object(heal, "git") as git, patch.object(heal, "gh") as gh:
            heal.publish(report)
        git.assert_not_called()
        gh.assert_not_called()

    def test_persistent_failed_methods_are_not_reinvoked_after_restart(self):
        # A real tracked export exercises the runtime consumer of the SAME DB.
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=self.root, text=True).strip()
        for path in heal.MODULES:
            (self.root / path).write_text('def example():\n    return False\n')
        git('init', '-q')
        git('config', 'user.name', 'test')
        git('config', 'user.email', 'test@example.invalid')
        git('add', 'scripts')
        git('commit', '-qm', 'fixture')
        head = git('rev-parse', 'HEAD')
        report = self.root / 'report.json'
        from scripts.brs_engineering_checkpoint import connect
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        db = Path(storage.name) / "attempts.db"
        connect(db).close()
        db.chmod(0o600)
        baseline = SimpleNamespace(returncode=0, stdout='Ran 1 test\nOK\n')
        with patch.object(heal, 'ROOT', self.root), patch.object(heal, 'git', return_value=head), \
             patch.object(heal, 'sandbox', return_value=baseline), \
             patch.object(heal, 'health_evidence', return_value=[{'reason':'fixture'}]), \
             patch.object(heal, 'seen', return_value=False), \
             patch.object(heal, 'propose', return_value={}) as propose:
            heal.run(report, db, observe_only=True)
            self.assertEqual(json.loads(report.read_text())["status"], "observed")
            propose.assert_not_called()
            heal.run(report, db)
            self.assertEqual(propose.call_count, 2)
            propose.reset_mock()
            heal.run(report, db)
            propose.assert_not_called()
            self.assertEqual(json.loads(report.read_text())['status'], 'exhausted')

    def test_resume_exact_pushed_candidate_without_new_provider_attempt(self):
        report = self.root / "report.json"
        candidate = "c" * 40
        receipt = {"signature": "sig", "problem": "prob"}
        history = [{"id": "attempt", "signature": "sig", "outcome": "PARTIAL",
                    "result": {"candidate_sha": candidate, "next_step": "independent-verifier"}}]
        ref = "refs/heads/" + heal.name_for(self.fp)
        with patch.object(heal, "attempt_history", return_value=history), \
             patch.object(heal, "git", return_value=candidate + "\t" + ref), \
             patch.object(heal, "reserve_attempt", return_value={"allowed": True}), \
             patch.object(heal, "finish_attempt"):
            self.assertTrue(heal.resume_pushed_candidate(report, "db", receipt, self.fp, self.sha))
        result = json.loads(report.read_text())
        self.assertEqual(result["status"], "candidate")
        self.assertTrue(result["resume_pushed"])
        self.assertEqual(result["candidate_sha"], candidate)
        self.assertEqual(result["attempt_id"], "attempt")
        with patch.object(heal, "attempt_history", return_value=history), \
             patch.object(heal, "git", return_value="b" * 40 + "\t" + ref):
            self.assertFalse(heal.resume_pushed_candidate(report, "db", receipt, self.fp, self.sha))

    def test_runtime_reuses_partial_receipt_after_restart(self):
        import hashlib
        from scripts.brs_engineering_checkpoint import connect, reserve_attempt, finish_attempt
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()
        for path in heal.MODULES:
            (self.root / path).write_text("def example():\n    return False\n")
        git("init", "-q")
        git("config", "user.name", "test")
        git("config", "user.email", "test@example.invalid")
        git("add", "scripts")
        git("commit", "-qm", "base")
        head = git("rev-parse", "HEAD")
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        db = Path(storage.name) / "attempts.db"
        connect(db).close()
        db.chmod(0o600)
        observed = [{"reason": "fixture"}]
        evidence = {"failed_tests": [], "public_pairs": observed}
        fp = heal.fingerprint(evidence)
        source = {p: (self.root / p).read_text() for p in heal.MODULES}
        digest = lambda value: hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
        candidate = "c" * 40
        receipt = reserve_attempt(db, component="CT-01.IN-01", version=digest(source),
                                  failure=digest(evidence), inputs=digest([evidence, ""]),
                                  method="gemini-source-first-v1", budget_seconds=10800)
        finish_attempt(db, receipt, outcome="PARTIAL", evidence="d" * 64,
                       next_step="independent-verifier", candidate_sha=candidate)
        report = self.root / "report.json"
        baseline = SimpleNamespace(returncode=0, stdout="Ran 1 test\nOK\n")
        with patch.object(heal, "ROOT", self.root), \
             patch.object(heal, "git", return_value=head), \
             patch.object(heal, "sandbox", return_value=baseline), \
             patch.object(heal, "health_evidence", return_value=observed), \
             patch.object(heal, "seen", return_value=False), \
             patch.object(heal, "remote_candidate", return_value=candidate), \
             patch.object(heal, "propose") as propose, \
             patch.dict(os.environ, {"BRS_ENGINEERING_CONDITIONS": ""}):
            heal.run(report, db)
            result = json.loads(report.read_text())
            self.assertEqual(result["status"], "candidate")
            self.assertEqual(result["incident"], fp)
            self.assertEqual(result["candidate_sha"], candidate)
            propose.assert_not_called()
            # A second failed handoff is escalated, not repeated each hour.
            heal.run(report, db)
            self.assertEqual(json.loads(report.read_text())["status"], "blocked")
            propose.assert_not_called()

    def test_resumed_writer_creates_pr_only_for_exact_scoped_branch(self):
        report = self.root / "report.json"
        candidate = "c" * 40
        branch = heal.name_for(self.fp)
        ref = "refs/heads/" + branch
        report.write_text(json.dumps({"status": "candidate", "resume_pushed": True,
                                     "incident": self.fp, "candidate_sha": candidate}))
        def git(*args):
            if args[0] == "ls-remote":
                return candidate + "\t" + ref
            if args[0] == "fetch":
                return ""
            if args[0] == "rev-list":
                return candidate + " " + self.sha
            if args[0] == "rev-parse":
                return candidate
            if args[0] == "diff":
                return "M\t" + self.path + "\nA\t" + heal.test_path(self.fp)
            raise AssertionError(args)
        with patch.object(heal, "seen", return_value=False), \
             patch.object(heal, "git", side_effect=git) as calls, \
             patch.object(heal, "gh", return_value="https://example.invalid/pr") as gh, \
             patch.dict(os.environ, {"GITHUB_SERVER_URL": "https://github.com", "GITHUB_RUN_ID": "42"}):
            heal.publish(report)
            self.assertEqual(gh.call_args.args[:6], ("pr", "create", "--base", "main", "--head", branch))
            self.assertFalse(any(c.args[0] == "push" for c in calls.call_args_list))
            def unsafe(*args):
                if args[0] == "diff":
                    return "M\tdata/news/pl.json\nA\t" + heal.test_path(self.fp)
                return git(*args)
            calls.side_effect = unsafe
            gh.reset_mock()
            with self.assertRaises(RuntimeError):
                heal.publish(report)
            gh.assert_not_called()

    def test_recovery_rejects_missing_or_malformed_remote_before_reservation(self):
        receipt = {"signature": "sig", "problem": "prob"}
        history = [{"id": "attempt", "signature": "sig", "outcome": "PARTIAL",
                    "result": {"candidate_sha": "c" * 40, "next_step": "independent-verifier"}}]
        report = self.root / "report.json"
        with patch.object(heal, "attempt_history", return_value=history), \
             patch.object(heal, "reserve_attempt") as reserve, \
             patch.object(heal, "git", return_value=""):
            self.assertFalse(heal.resume_pushed_candidate(report, "db", receipt, self.fp, self.sha))
            reserve.assert_not_called()
            self.assertFalse(report.exists())
        with patch.object(heal, "attempt_history", return_value=history), \
             patch.object(heal, "reserve_attempt") as reserve, \
             patch.object(heal, "git", return_value="c" * 40 + "\\trefs/heads/main"):
            with self.assertRaisesRegex(RuntimeError, "unexpected repair branch identity"):
                heal.resume_pushed_candidate(report, "db", receipt, self.fp, self.sha)
            reserve.assert_not_called()
            self.assertFalse(report.exists())

    def test_resumed_writer_rejects_branch_change_after_fetch(self):
        candidate = "c" * 40
        result = {"incident": self.fp, "candidate_sha": candidate}
        with patch.object(heal, "remote_candidate", return_value=candidate), \
             patch.object(heal, "git", side_effect=["", "d" * 40]) as git, \
             patch.object(heal, "create_repair_pr") as create:
            with self.assertRaisesRegex(RuntimeError, "changed during fetch"):
                heal.publish_resumed(result)
            create.assert_not_called()
            self.assertEqual(git.call_count, 2)

    def test_resumed_writer_rejects_branch_change_before_pr_creation(self):
        candidate = "c" * 40
        result = {"incident": self.fp, "candidate_sha": candidate}
        changes = "M\t" + self.path + "\nA\t" + heal.test_path(self.fp)
        with patch.object(heal, "remote_candidate", side_effect=[candidate, "d" * 40]), \
             patch.object(heal, "git", side_effect=["", candidate, candidate + " " + self.sha, changes]), \
             patch.object(heal, "create_repair_pr") as create:
            with self.assertRaisesRegex(RuntimeError, "changed before PR handoff"):
                heal.publish_resumed(result)
            create.assert_not_called()

    def test_missing_persistent_store_blocks_provider(self):
        report = self.root / 'report.json'
        baseline = SimpleNamespace(returncode=0, stdout='Ran 1 test\nOK\n')
        # Export is irrelevant to this guard; source files are read only later.
        with patch.object(heal, 'git', return_value=self.sha), \
             patch.object(heal, 'sandbox', return_value=baseline), \
             patch.object(heal, 'health_evidence', return_value=[{'reason':'fixture'}]), \
             patch.object(heal, 'seen', return_value=False), \
             patch.object(heal, 'propose') as propose, \
             patch.object(heal.subprocess, 'run'), \
             patch.object(heal, 'safe_file', return_value=self.root / self.path):
            heal.run(report)
            propose.assert_not_called()
            result = json.loads(report.read_text())
            self.assertEqual(result['status'], 'blocked')
            self.assertEqual(result['outcome'], 'BLOCKED')
            with patch.object(heal, 'gh') as writer:
                heal.publish(report)
                writer.assert_not_called()
            self.assertIn('persistent', result['feedback'][0])


if __name__ == "__main__":
    unittest.main()
