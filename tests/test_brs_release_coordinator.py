import unittest
from copy import deepcopy

from scripts import brs_release_coordinator as rc

HEAD = "a" * 40
BASE = "b" * 40
MERGE = "c" * 40
CFG = rc.Config("auditor", "architect", True, True)
DRY = rc.Config("auditor", "architect", False, True)


def pr(bootstrap=False):
    repo = {"full_name": rc.REPO}
    return {"number": 1132 if bootstrap else 1138, "head": {"sha": HEAD, "ref": rc.PR_BRANCH if bootstrap else "brs/self-heal/news-1234567890abcdef", "repo": repo},
            "base": {"sha": BASE, "ref": "main", "repo": repo}, "draft": False,
            "state": "open", "merged": False, "mergeable": True,
            "mergeable_state": "clean", "user": {"login": "builder"},
            "commits": 1, "changed_files": 1 if bootstrap else 2, "requested_reviewers": []}


def review(name, state="APPROVED", commit=HEAD, id=1):
    return {"user": {"login": name}, "state": state, "commit_id": commit,
            "id": id, "submitted_at": f"2026-11-30T09:{id:02}:00Z",
            "author_association": "COLLABORATOR"}


def rules():
    return [{"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": True,
                "required_status_checks": [{"context": "validate"}]}},
            {"type": "pull_request", "parameters": {
                "required_approving_review_count": 2, "dismiss_stale_reviews_on_push": True}},
            {"type": "non_fast_forward"}, {"type": "deletion"}]


def runs(required=rc.COMMON_CI):
    return [{"name": n, "event": "pull_request", "head_sha": HEAD,
             "pull_requests": [{"number": 1138}], "status": "completed",
             "conclusion": "success", "run_number": 1, "run_attempt": 1, "id": i}
            for i, n in enumerate(sorted(required), 1)]


class FakeAPI:
    def __init__(self):
        self.pr = pr()
        self.files = [{"filename": "scripts/news_semantic_event.py", "status": "modified"},
                      {"filename": "tests/test_brs_heal_1234567890abcdef.py", "status": "added"}]
        self.reviews = [review("auditor"), review("architect")]
        self.runs = runs()
        self.rules = rules()
        self.commits = [{"author": {"login": "builder"}, "committer": {"login": "builder"}}]
        self.actor = "releasebot"
        self.permission = "write"
        self.main = BASE
        self.compare = {"status": "ahead", "behind_by": 0}
        self.runtime = []
        self.mutations = []
        self.pr_reads = 0
        self.new_head_on_second_read = False

    def call(self, path):
        assert path == "/user"
        return {"login": self.actor}

    def get(self, path):
        if path == "/pulls/1132" and self.pr["number"] != 1132:
            return {"merged": True}
        if path == f"/pulls/{self.pr['number']}":
            self.pr_reads += 1
            result = deepcopy(self.pr)
            if self.new_head_on_second_read and self.pr_reads >= 2:
                result["head"]["sha"] = "d"*40
            return result
        if path == "/git/ref/heads/main":
            return {"object": {"sha": self.main}}
        if path.startswith("/compare/"):
            return self.compare
        if path.startswith("/collaborators/"):
            return {"permission": self.permission if self.actor in path else "write"}
        if path == "/branches/main/protection":
            return {}
        raise AssertionError(path)

    def all(self, path, key=None, limit=10):
        if path.endswith("/files"):
            return self.files
        if path == "/rules/branches/main":
            return self.rules
        if path.endswith("/commits"):
            return self.commits
        if path.endswith("/reviews"):
            return self.reviews
        if path.startswith("/actions/runs?"):
            return self.runs
        if path.startswith("/actions/workflows/"):
            return self.runtime
        if path == "/issues?state=all":
            return []
        if path.startswith("/actions/runs/") and "/jobs?" in path:
            return [{"name": "validate-controller", "conclusion": "success"},
                    {"name": "propose", "conclusion": "success"},
                    {"name": "publish-candidate", "conclusion": "skipped"}]
        raise AssertionError(path)

    def mutate(self, path, method, body):
        self.mutations.append((path, method, body))
        if path.endswith("/merge"):
            self.pr.update(merged=True, state="closed", merge_commit_sha=MERGE,
                           merged_at="2026-11-30T09:00:00Z")
            self.main = MERGE
            return {"merged": True, "sha": MERGE}
        return {}


def review_record():
    return {"status":"PASS","number":1138,"head":HEAD,"base":BASE,
            "run_id":"123","human_approval":False,"release_authority":False,
            "evidence_sha256":"d"*64,
            "roles":[{"role":role,"status":"PASS","head":HEAD,"base":BASE,
                      "evidence_sha256":"d"*64,"report_sha256":"e"*64}
                     for role in ("audit","architect")]}


def coordinate_repair(api, config):
    return rc.coordinate(api, 1138, config, review_record(), "123")


class CoordinatorTests(unittest.TestCase):
    def test_dry_run_never_merges(self):
        api = FakeAPI()
        self.assertEqual(coordinate_repair(api, DRY)["status"], "ready_dry_run")
        self.assertEqual(api.mutations, [])

    def test_no_merge_without_trusted_red_green_attestation(self):
        api = FakeAPI()
        report = coordinate_repair(api, CFG)
        self.assertEqual(report["status"], "trusted_repair_attestation_required")
        self.assertEqual(api.mutations, [])

    def test_stale_review_requests_only_missing(self):
        api = FakeAPI()
        api.reviews[0]["commit_id"] = BASE
        result = coordinate_repair(api, CFG)
        self.assertEqual(result["status"], "review_required")
        self.assertEqual(api.mutations, [("/pulls/1138/requested_reviewers", "POST",
                                          {"reviewers": ["auditor"]})])

    def test_existing_review_request_not_duplicated(self):
        api = FakeAPI()
        api.reviews = []
        api.pr["requested_reviewers"] = [{"login": "auditor"}, {"login": "architect"}]
        self.assertEqual(coordinate_repair(api, CFG)["status"], "review_required")
        self.assertEqual(api.mutations, [])

    def test_reviewer_builder_or_unresolved_changes_blocks(self):
        for name in ("builder", "releasebot"):
            api = FakeAPI()
            with self.assertRaisesRegex(rc.Blocked, "reviewer is"):
                coordinate_repair(api, rc.Config(name, "architect", True, True))
            self.assertEqual(api.mutations, [])
        api = FakeAPI()
        api.reviews.append(review("other", "CHANGES_REQUESTED", id=2))
        with self.assertRaisesRegex(rc.Blocked, "unresolved"):
            coordinate_repair(api, CFG)
        self.assertEqual(api.mutations, [])

    def test_missing_failed_and_stale_ci_never_merge(self):
        for change in ("missing", "failed", "stale", "rerun"):
            api = FakeAPI()
            if change == "missing":
                api.runs.pop()
            elif change == "failed":
                api.runs[0]["conclusion"] = "failure"
            elif change == "stale":
                api.runs[0]["head_sha"] = BASE
            else:
                api.runs.append(dict(api.runs[0], run_attempt=2,
                                     status="in_progress", conclusion=None))
            self.assertEqual(coordinate_repair(api, CFG)["status"], "ci_required")
            self.assertEqual(api.mutations, [])

    def test_behind_updates_branch_with_head_lease(self):
        api = FakeAPI()
        api.compare = {"status": "diverged", "behind_by": 594}
        self.assertEqual(coordinate_repair(api, CFG)["status"], "sync_requested")
        self.assertEqual(api.mutations, [("/pulls/1138/update-branch", "PUT",
                                          {"expected_head_sha": HEAD})])

    def test_conflict_handoff_never_overwrites_code(self):
        api = FakeAPI()
        api.pr["mergeable"] = False
        self.assertEqual(coordinate_repair(api, CFG)["status"], "conflict")
        self.assertEqual(len(api.mutations), 1)
        self.assertEqual(api.mutations[0][:2], ("/issues", "POST"))

    def test_main_protection_or_actor_missing_blocks(self):
        for change in ("rules", "actor"):
            api = FakeAPI()
            if change == "rules":
                api.rules = []
            else:
                api.permission = "admin"
            with self.assertRaises(rc.Blocked):
                coordinate_repair(api, CFG)
            self.assertEqual(api.mutations, [])

    def test_sensitive_paths_and_foreign_forks_block(self):
        for path in ("data/investments/state.json", ".github/workflows/trading.yml",
                     "scripts/brs_release_coordinator.py"):
            api = FakeAPI()
            api.files = [{"filename": path, "status": "modified"}, api.files[1]]
            with self.assertRaisesRegex(rc.Blocked, "scope"):
                coordinate_repair(api, CFG)
            self.assertEqual(api.mutations, [])
        api = FakeAPI()
        api.pr["head"]["repo"] = {"full_name": "other/fork"}
        with self.assertRaisesRegex(rc.Blocked, "foreign"):
            coordinate_repair(api, CFG)

    def test_changed_head_and_missing_secrets_block(self):
        api = FakeAPI()
        api.new_head_on_second_read = True
        self.assertEqual(coordinate_repair(api, CFG)["status"], "refresh_snapshot")
        self.assertEqual(api.mutations, [])
        api = FakeAPI()
        with self.assertRaisesRegex(rc.Blocked, "secret"):
            coordinate_repair(api, rc.Config("auditor", "architect", True, False))
        self.assertEqual(api.mutations, [])

    def test_repair_scope_requires_matching_new_regression(self):
        branch = "brs/self-heal/news-1234567890abcdef"
        files = [{"filename": "scripts/news_semantic_event.py", "status": "modified"},
                 {"filename": "tests/test_brs_heal_1234567890abcdef.py", "status": "added"}]
        rc.check_files(files, "repair", 2, branch)
        with self.assertRaises(rc.Blocked):
            rc.check_files(files[:1], "repair", 1, branch)
        with self.assertRaises(rc.Blocked):
            rc.check_files([files[0], dict(files[1], status="modified")], "repair", 2, branch)

    def test_production_only_main_runtime_not_pr(self):
        api = FakeAPI()
        api.pr.update(merged=True, state="closed", merge_commit_sha=MERGE,
                      merged_at="2026-11-30T09:00:00Z")
        api.main = MERGE
        runtime = {"id": 123, "event": "pull_request", "head_sha": MERGE,
                   "head_branch": "main", "created_at": "2026-11-30T09:15:00Z",
                   "status": "completed", "conclusion": "success"}
        api.runtime = [runtime]
        self.assertEqual(coordinate_repair(api, CFG)["status"], "merged")
        api.runtime = [dict(runtime, event="schedule")]
        report = coordinate_repair(api, CFG)
        self.assertEqual(report["status"], "runtime_observed")
        self.assertEqual(report["run_id"], 123)
        self.assertFalse(report["writer_exercised"])
        api.runtime = [dict(runtime, event="schedule", conclusion="failure")]
        self.assertEqual(coordinate_repair(api, CFG)["status"], "runtime_failed")


    def test_automated_review_bound_to_run_and_both_roles(self):
        def record():
            return {"status":"PASS","number":1138,"head":HEAD,"base":BASE,
                    "run_id":"123","human_approval":False,"release_authority":False,
                    "evidence_sha256":"d"*64,
                    "roles":[{"role":role,"status":"PASS","head":HEAD,"base":BASE,
                              "evidence_sha256":"d"*64,"report_sha256":"e"*64}
                             for role in ("audit","architect")]}
        self.assertTrue(rc.verify_ai_review(record(),1138,HEAD,BASE,"123"))
        for field, bad in (("run_id","124"),("head",BASE),("human_approval",True),
                           ("release_authority",True),("status","FAIL"),("roles",[])):
            evidence = record()
            evidence[field] = bad
            with self.assertRaises(rc.Blocked):
                rc.verify_ai_review(evidence,1138,HEAD,BASE,"123")
        evidence = record()
        evidence["roles"][1]["role"] = "audit"
        with self.assertRaises(rc.Blocked):
            rc.verify_ai_review(evidence,1138,HEAD,BASE,"123")

    def test_git_blob_hash_and_size(self):
        import base64, hashlib
        data = b"test content"
        valid = hashlib.sha1(b"blob " + str(len(data)).encode() + bytes([0]) + data).hexdigest()
        class BlobAPI:
            def get(self, path):
                return {"type":"file","encoding":"base64",
                        "content":base64.b64encode(data).decode(),"sha":valid}
        self.assertEqual(rc.read_blob(BlobAPI(),"scripts/news_editorial_guard.py",HEAD),"test content")
        class BadAPI(BlobAPI):
            def get(self,path):
                return dict(super().get(path),sha="f"*40)
        with self.assertRaises(rc.Blocked):
            rc.read_blob(BadAPI(),"scripts/news_editorial_guard.py",HEAD)


    def test_solo_policy_does_not_self_release_bootstrap(self):
        for config in (CFG, DRY, rc.Config("","",True,True,"solo-ai-v1")):
            api = FakeAPI()
            api.pr = pr(bootstrap=True)
            self.assertEqual(rc.coordinate(api,1132,config)["status"],
                             "bootstrap_requires_independent_review")
            self.assertEqual(api.mutations,[])

    def test_solo_policy_native_checks_required(self):
        api = FakeAPI()
        with self.assertRaises(rc.Blocked):
            rc.verify_protection(api,"solo-ai-v1")
        api.rules[0]["parameters"]["required_status_checks"] = [
            {"context":"validate-controller"},{"context":"validate-bootstrap"}]
        api.rules[1]["parameters"]["required_approving_review_count"] = 0
        rc.verify_protection(api,"solo-ai-v1")
        with self.assertRaises(rc.Blocked):
            rc.verify_protection(api,"human-v1")
        api.rules = [r for r in api.rules if r["type"] != "pull_request"]
        with self.assertRaises(rc.Blocked):
            rc.verify_protection(api,"solo-ai-v1")

    def test_solo_policy_explicit_opt_in(self):
        from unittest.mock import patch
        with patch.dict("os.environ",{"BR_RELEASE_POLICY":"solo-ai-v1"},clear=True):
            config = rc.Config.load()
            self.assertEqual(config.policy,"solo-ai-v1")
            self.assertFalse(config.enabled)
        with patch.dict("os.environ",{"BR_RELEASE_POLICY":"solo-ai-v1","BR_RELEASE_AUDITOR":"auditor"},clear=True):
            with self.assertRaises(rc.Blocked):
                rc.Config.load()


    def test_review_rejects_symlink_and_truncated_tree(self):
        path = "scripts/news_editorial_guard.py"
        class TreeAPI:
            def __init__(self, mode="100644", truncated=False):
                self.mode = mode
                self.truncated = truncated
            def get(self, url):
                if url.startswith("/git/commits/"):
                    return {"tree":{"sha":"c"*40}}
                return {"truncated":self.truncated,"tree":[
                    {"path":path,"mode":self.mode,"type":"blob","sha":"d"*40}]}
        self.assertEqual(rc.regular_blob_paths(TreeAPI(),HEAD,{path}),{path:"d"*40})
        for api in (TreeAPI("120000"),TreeAPI("100755"),TreeAPI(truncated=True)):
            with self.assertRaises(rc.Blocked):
                rc.regular_blob_paths(api,HEAD,{path})


if __name__ == "__main__":
    unittest.main()

