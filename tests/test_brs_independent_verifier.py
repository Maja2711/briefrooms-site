import os
import subprocess
import sys
import tempfile
from unittest.mock import patch
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from brs_independent_verifier import verify, validate_scope, REPO, MODULES, test_path

FP = "1234567890abcdef"
HEAD = "a"*40
BASE = PARENT = "b"*40
FILES = [{"filename": MODULES[0], "status": "modified"},
         {"filename": test_path(FP), "status": "added"}]

def fixture(stale=False, files=None):
    reads = 0
    def get(path):
        nonlocal reads
        if "/files?" in path:
            return FILES if files is None else files
        if "/commits?" in path:
            return [{"sha":HEAD,"parents":[{"sha":PARENT}]}]
        reads += 1
        return {"state":"open","merged":False,
                "head":{"ref":"brs/self-heal/news-"+FP,"sha":HEAD,"repo":{"full_name":REPO}},
                "base":{"ref":"main","sha":"d"*40 if stale and reads>1 else BASE,"repo":{"full_name":REPO}}}
    return get

def fetch(*args):
    return (HEAD+" "+PARENT+"\n").encode() if args[0]=="rev-list" else b""

class IndependentVerifierTests(unittest.TestCase):
    def test_exact_candidate_verification_not_release(self):
        report=verify(123, get=fixture(), fetch=fetch,
                      test=lambda *args: {"red":True,"green":True})
        self.assertEqual(report["status"],"VERIFIED_CANDIDATE")
        self.assertEqual(report["head_sha"],HEAD)
        self.assertFalse(report["release_authority"])

    def test_stale_base_rejected(self):
        report=verify(123,get=fixture(stale=True),fetch=fetch,
                      test=lambda *args: {"red":True,"green":True})
        self.assertEqual(report["status"],"STALE")

    def test_red_and_green_required(self):
        for red,green in [(False,True),(True,False),(False,False)]:
            report=verify(123,get=fixture(),fetch=fetch,
                          test=lambda *args: {"red":red,"green":green})
            self.assertEqual(report["status"],"FAILED")

    def test_out_of_scope_rejected_before_fetch(self):
        files=FILES+[{"filename":".github/workflows/deploy.yml","status":"modified"}]
        with self.assertRaises(ValueError):
            verify(123,get=fixture(files=files),
                   fetch=lambda *args: self.fail("unexpected fetch"))
        with self.assertRaises(ValueError):
            validate_scope([dict(FILES[0],status="renamed"),FILES[1]],FP)

    def test_parent_mismatch_rejected_before_test(self):
        with self.assertRaises(ValueError):
            verify(123,get=fixture(),fetch=lambda *args: b"wrong",
                   test=lambda *args: self.fail("unexpected test"))

    @unittest.skipUnless(os.environ.get("BR_HEAL_SANDBOX_TEST") == "1", "requires Linux Docker sandbox")
    def test_independent_git_exports_assertion_red_and_scoped_green(self):
        import brs_independent_verifier as verifier
        from brs_self_healing import SUITE
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def repo(*args):
                return subprocess.check_output(["git", *args], cwd=root)
            repo("init", "-q")
            repo("config", "user.name", "Fixture")
            repo("config", "user.email", "fixture@example.invalid")
            (root / "scripts").mkdir()
            (root / "tests").mkdir()
            (root / "tests/__init__.py").touch()
            impl = root / MODULES[0]
            impl.write_text("flag = False\n")
            for name in SUITE:
                (root / (name.replace(".", "/") + ".py")).write_text(
                    "import unittest\nclass Scope(unittest.TestCase):\n    def test_scope(self): self.assertTrue(True)\n")
            repo("add", ".")
            repo("commit", "-qm", "base")
            parent = repo("rev-parse", "HEAD").decode().strip()
            impl.write_text("flag = True\n")
            module = MODULES[0][:-3].replace("/", ".")
            (root / test_path(FP)).write_text("import unittest\nfrom " + module + " import flag\n"
                "class Regression(unittest.TestCase):\n    def test_flag(self): self.assertTrue(flag)\n")
            for source in root.rglob("*.py"):
                compile(source.read_text(), str(source), "exec")
            repo("add", ".")
            repo("commit", "-qm", "repair")
            head = repo("rev-parse", "HEAD").decode().strip()
            with patch.object(verifier, "git", side_effect=repo):
                result = verifier.independent_tests(head, parent, FP, sorted([MODULES[0], test_path(FP)]))
            self.assertEqual(result, {"red": True, "green": True})

    def test_exact_run_selection_and_drift(self):
        from brs_independent_verifier import review_target
        ctx = {"run_id": "1", "workflow_sha": BASE}
        report = {"run_id": "1", "number": 123, "base": BASE, "head": HEAD, "status": "PASS"}
        def changed(number):
            self.assertEqual(number, 123)
            return {"head_sha": "d"*40, "observed_main_sha": BASE, "status": "VERIFIED_CANDIDATE"}
        self.assertEqual(review_target(report, ctx, changed)[0]["status"], "STALE")
        for field, value in (("run_id", "2"), ("base", HEAD), ("number", True), ("status", "ERROR")):
            with self.assertRaises(ValueError):
                review_target(dict(report, **{field: value}), ctx, self.fail)
        self.assertEqual(review_target({"status": "bootstrap_pending"}, ctx, self.fail), [])

    def test_old_parent_rejected_even_with_matching_git_metadata(self):
        get = fixture()
        def behind(path):
            if "/commits?" in path:
                return [{"sha": HEAD, "parents": [{"sha": "d"*40}]}]
            return get(path)
        with self.assertRaisesRegex(ValueError, "current main"):
            verify(123, get=behind, fetch=self.fail, test=self.fail)

if __name__=="__main__":
    unittest.main()
