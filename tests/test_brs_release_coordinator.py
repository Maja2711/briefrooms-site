import unittest
import os
from unittest.mock import patch
from copy import deepcopy

from scripts import brs_release_coordinator as rc

HEAD = "a" * 40
BASE = "b" * 40
MERGE = "c" * 40
CFG = rc.Config("auditor", "architect", True, True)
DRY = rc.Config("auditor", "architect", False, True)


def pr():
    repo = {"full_name": rc.REPO}
    return {"number": 1200, "head": {"sha": HEAD, "ref": "brs/self-heal/news-1234567890abcdef", "repo": repo},
            "base": {"sha": BASE, "ref": "main", "repo": repo}, "draft": False,
            "state": "open", "merged": False, "mergeable": True,
            "mergeable_state": "clean", "user": {"login": "builder"},
            "commits": 1, "changed_files": 2, "requested_reviewers": []}


def review(name, state="APPROVED", commit=HEAD, id=1):
    return {"user": {"login": name}, "state": state, "commit_id": commit,
            "id": id, "submitted_at": f"2026-11-30T09:{id:02}:00Z",
            "author_association": "COLLABORATOR"}


def rules():
    return [{"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": True,
                "required_status_checks": [{"context": "validate-controller"}, {"context": "validate-bootstrap"}]}},
            {"type": "pull_request", "parameters": {
                "required_approving_review_count": 2, "dismiss_stale_reviews_on_push": True}},
            {"type": "non_fast_forward"}, {"type": "deletion"}]


def runs(required=rc.COMMON_CI):
    return [{"name": n, "event": "pull_request", "head_sha": HEAD,
             "pull_requests": [{"number": 1200}], "status": "completed",
             "conclusion": "success", "run_number": 1, "run_attempt": 1, "id": i}
            for i, n in enumerate(sorted(required), 1)]


class FakeAPI:
    def __init__(self):
        self.pr = pr()
        self.files = [{"filename": "scripts/news_semantic_event.py", "status": "modified"},
                      {"filename": "tests/test_brs_heal_1234567890abcdef.py", "status": "added"}]
        self.bootstrap = deepcopy(self.pr)
        self.bootstrap.update(number=1132, merged=True, state="closed", merge_commit_sha="f"*40,
                              merged_at="2026-10-01T00:00:00Z")
        self.bootstrap["head"]["ref"] = rc.PR_BRANCH
        self.bootstrap_reviews = [review("one"), review("two")]
        self.reviews = [review("auditor"), review("architect")]
        self.runs = runs()
        self.rules = rules()
        self.commits = [{"author": {"login": "builder"}, "committer": {"login": "builder"}}]
        self.actor = "releasebot"
        self.permission = "write"
        self.observers = set()
        self.main = BASE
        self.compare = {"status": "ahead", "behind_by": 0}
        self.runtime = [{"id": 789, "event": "schedule", "head_sha": BASE, "head_branch": "main",
                         "created_at": "2026-11-01T00:00:00Z", "status": "completed", "conclusion": "success"}]
        self.mutations = []
        self.pr_reads = 0
        self.new_head_on_second_read = False

    def call(self, path):
        assert path == "/user"
        return {"login": self.actor}

    def get(self, path):
        if path == f"/pulls/{self.bootstrap['number']}":
            return deepcopy(self.bootstrap)
        if path == "/pulls/1200":
            self.pr_reads += 1
            result = deepcopy(self.pr)
            if self.new_head_on_second_read and self.pr_reads >= 2:
                result["head"]["sha"] = "d"*40
            return result
        if path.startswith("/actions/workflows/"):
            return {"workflow_runs": [r for r in self.runtime if "event=" + r["event"] + "&" in path]}
        if path == "/git/ref/heads/main":
            return {"object": {"sha": self.main}}
        if path.startswith("/compare/" + "f"*40):
            return {"status": "ahead"}
        if path.startswith("/compare/"):
            return self.compare
        if path.startswith("/collaborators/"):
            who = path.split("/")[2]
            return {"permission": "read" if who in self.observers else self.permission if who == self.actor else "write"}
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
        if path == f"/pulls/{self.bootstrap['number']}/reviews":
            return self.bootstrap_reviews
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
                    {"name": "confirm-runtime", "conclusion": "success"},
                    {"name": "confirm-clean", "conclusion": "success"},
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


def ai_report():
    return {"status": "PASS", "number": 1200, "head": HEAD, "base": BASE, "run_id": "123",
            "human_approval": False, "release_authority": False, "evidence_sha256": "d"*64,
            "roles": [{"role": r, "status": "PASS", "head": HEAD, "base": BASE,
                       "evidence_sha256": "d"*64, "report_sha256": "e"*64} for r in ("audit", "architect")]}


def certification(api):
    return {"schema": "brs-independent-verification-v1", "repository": rc.REPO,
            "workflow_ref": rc.RELEASE_WORKFLOW, "workflow_sha": BASE, "run_id": "123",
            "run_attempt": "1", "release_authority": False,
            "results": [{"status": "VERIFIED_CANDIDATE", "pr": 1200, "parent_sha": BASE, "observed_main_sha": BASE,
                         "head_sha": HEAD, "scope": sorted(f["filename"] for f in api.files),
                         "red": True, "green": True, "release_authority": False}]}


def repair(api, config):
    return rc.coordinate(api, 1200, config, ai_report(), "123", certification(api))


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1",
                         "GITHUB_WORKFLOW_REF": rc.RELEASE_WORKFLOW, "GITHUB_WORKFLOW_SHA": BASE, "GITHUB_SHA": BASE})
        env.start()
        self.addCleanup(env.stop)

    def test_dry_run_never_merges(self):
        api = FakeAPI()
        self.assertEqual(repair(api, DRY)["status"], "ready_dry_run")
        self.assertEqual(api.mutations, [])

    def test_native_merge_exact_sha_and_not_deployed(self):
        api = FakeAPI()
        report = repair(api, CFG)
        self.assertEqual(report["status"], "merged")
        self.assertEqual(report["merge_sha"], MERGE)
        self.assertEqual(api.mutations, [("/pulls/1200/merge", "PUT",
                                          {"sha": HEAD, "merge_method": "merge"})])

    def test_stale_review_requests_only_missing(self):
        api = FakeAPI()
        api.reviews[0]["commit_id"] = BASE
        result = repair(api, CFG)
        self.assertEqual(result["status"], "review_required")
        self.assertEqual(api.mutations, [("/pulls/1200/requested_reviewers", "POST",
                                          {"reviewers": ["auditor"]})])

    def test_existing_review_request_not_duplicated(self):
        api = FakeAPI()
        api.reviews = []
        api.pr["requested_reviewers"] = [{"login": "auditor"}, {"login": "architect"}]
        self.assertEqual(repair(api, CFG)["status"], "review_required")
        self.assertEqual(api.mutations, [])

    def test_reviewer_builder_or_unresolved_changes_blocks(self):
        for name in ("builder", "releasebot"):
            api = FakeAPI()
            with self.assertRaisesRegex(rc.Blocked, "reviewer is"):
                repair(api, rc.Config(name, "architect", True, True))
            self.assertEqual(api.mutations, [])
        api = FakeAPI()
        api.reviews.append(review("other", "CHANGES_REQUESTED", id=2))
        with self.assertRaisesRegex(rc.Blocked, "unresolved"):
            repair(api, CFG)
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
            self.assertEqual(repair(api, CFG)["status"], "ci_required")
            self.assertEqual(api.mutations, [])

    def test_stale_repair_requires_fresh_single_parent(self):
        api = FakeAPI()
        api.compare = {"status": "diverged", "behind_by": 594}
        self.assertEqual(repair(api, CFG)["status"], "sync_needed")
        self.assertEqual(api.mutations, [])

    def test_conflict_handoff_never_overwrites_code(self):
        api = FakeAPI()
        api.pr["mergeable"] = False
        self.assertEqual(repair(api, CFG)["status"], "conflict")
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
                repair(api, CFG)
            self.assertEqual(api.mutations, [])

    def test_sensitive_paths_and_foreign_forks_block(self):
        for path in ("data/investments/state.json", ".github/workflows/trading.yml",
                     "scripts/brs_release_coordinator.py"):
            api = FakeAPI()
            api.files[0] = {"filename": path, "status": "modified"}
            with self.assertRaisesRegex(rc.Blocked, "scope"):
                repair(api, CFG)
            self.assertEqual(api.mutations, [])
        api = FakeAPI()
        api.pr["head"]["repo"] = {"full_name": "other/fork"}
        with self.assertRaisesRegex(rc.Blocked, "foreign"):
            repair(api, CFG)

    def test_changed_head_and_missing_secrets_block(self):
        api = FakeAPI()
        api.new_head_on_second_read = True
        self.assertEqual(repair(api, CFG)["status"], "refresh_snapshot")
        self.assertEqual(api.mutations, [])
        api = FakeAPI()
        self.assertEqual(repair(api, rc.Config("auditor", "architect", True, False))["status"], "waiting_integration")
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

    def test_repair_cannot_add_missing_implementation_module(self):
        api = FakeAPI()
        api.files[0]["status"] = "added"
        with self.assertRaisesRegex(rc.Blocked, "scope"):
            repair(api, CFG)
        self.assertEqual(api.mutations, [])

    def test_production_only_main_runtime_not_pr(self):
        api = FakeAPI()
        api.pr.update(merged=True, state="closed", merge_commit_sha=MERGE,
                      merged_at="2026-11-30T09:00:00Z")
        api.main = MERGE
        runtime = {"id": 123, "event": "pull_request", "head_sha": MERGE,
                   "head_branch": "main", "created_at": "2026-11-30T09:15:00Z",
                   "status": "completed", "conclusion": "success"}
        api.runtime = [runtime]
        self.assertEqual(repair(api, CFG)["status"], "merged")
        api.runtime = [dict(runtime, event="schedule")]
        with patch.object(rc, "regular_blob_paths", return_value={"data/system/news_live_health.json": HEAD}), \
             patch.object(rc, "read_blob", return_value="{}"), patch.object(rc, "post_merge_health", return_value=True):
            report = repair(api, CFG)
        self.assertEqual(report["status"], "runtime_observed")
        self.assertEqual(report["run_id"], 123)
        self.assertFalse(report["writer_exercised"])
        api.runtime = [dict(runtime, event="schedule", conclusion="failure")]
        self.assertEqual(repair(api, CFG)["status"], "runtime_failed")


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


    def test_bootstraps_are_observed_only_and_require_independent_review(self):
        for number, branch in rc.BOOTSTRAPS.items():
            for policy in ("human-v1", "solo-ai-v1"):
                api = FakeAPI()
                api.bootstrap["number"] = number
                api.bootstrap["head"]["ref"] = branch
                cfg = rc.Config("auditor", "architect", True, True, policy, number, HEAD)
                api.bootstrap["merged"] = False
                self.assertEqual(rc.run(api, cfg)[str(number)]["status"], "bootstrap_requires_independent_review")
                api.bootstrap["merged"] = True
                api.bootstrap_reviews = [review("builder"), review("auditor")]
                with self.assertRaisesRegex(rc.Blocked, "two independent"):
                    rc.run(api, cfg)
                api.bootstrap_reviews = [review("auditor"), review("architect")]
                api.observers = {"architect"}
                with self.assertRaisesRegex(rc.Blocked, "two independent"):
                    rc.coordinate(api, number, cfg)
                api.observers.clear()
                self.assertEqual(rc.coordinate(api, number, cfg)["status"], "runtime_observed")
                api.bootstrap["head"]["ref"] = "other"
                with self.assertRaises(rc.Blocked):
                    rc.coordinate(api, number, cfg)
                self.assertEqual(api.mutations, [])

    def test_successor_requires_explicit_pinned_head(self):
        with patch.dict(os.environ, {"BR_RELEASE_BOOTSTRAP_PR": "1155", "BR_RELEASE_BOOTSTRAP_HEAD": ""}):
            with self.assertRaises(rc.Blocked):
                rc.bootstrap_selection()
        api = FakeAPI()
        api.bootstrap["number"] = 1155
        api.bootstrap["head"]["ref"] = rc.BOOTSTRAPS[1155]
        for pin in ("", "e"*40):
            with self.assertRaises(rc.Blocked):
                rc.bootstrap_record(api, 1155, pin)

    def test_merged_repair_health_blocks_recurrence(self):
        api = FakeAPI()
        api.pr.update(merged=True, state="closed", merge_commit_sha=MERGE, merged_at="2026-10-01T00:00:00Z")
        original = api.all
        def jobs(path, *args, **kwargs):
            rows = original(path, *args, **kwargs)
            return [r for r in rows if r.get("name") != "confirm-clean"] if "/jobs?" in path else rows
        api.all = jobs
        self.assertEqual(rc.coordinate(api, 1200, CFG)["status"], "post_repair_health_pending")

    def test_real_post_merge_health_requires_fresh_bilingual_live_evidence(self):
        stamp = "2026-12-01T10:10:00Z"
        report = {"schema_version": "news-live-health-v1", "checked_at": stamp,
                  "published_at": "2026-12-01T10:08:00Z", "status": "healthy", "marker": "m",
                  "languages": {lang: {"status": "healthy", "editorial_guard": {"marker": "m"}} for lang in ("pl", "en")},
                  "production_checked": True, "production_matches": True}
        def valid(r):
            return rc.post_merge_health(r, "2026-12-01T10:00:00Z", stamp, rc.datetime.fromisoformat(stamp))
        self.assertTrue(valid(report))
        for key, value in (("published_at", "2026-12-01T09:00:00Z"), ("production_matches", None),
                           ("status", "degraded"), ("marker", "wrong"), ("languages", {})):
            self.assertFalse(valid(dict(report, **{key: value})))

    def test_latest_repair_beyond_first_hundred(self):
        rows = [{"updated_at": "2026-11-20T00:00:00Z"}] * 100
        expected = dict(pr(), updated_at="2026-11-12T00:00:00Z", merged_at="2026-11-10T00:00:00Z")
        class Pages:
            def get(self, path):
                return rows if path.endswith("page=1") else [expected]
        self.assertEqual(rc.latest_merged_repair(Pages(), "2026-10-01T00:00:00Z"), expected)

    def test_observation_only_unlocks_dry_run(self):
        api = FakeAPI()
        original = api.all
        def jobs(path, *args, **kwargs):
            rows = original(path, *args, **kwargs)
            if "/jobs?" in path:
                return [dict(j, name="confirm-observation") if j["name"] == "confirm-runtime" else j for j in rows]
            return rows
        api.all = jobs
        self.assertEqual(repair(api, DRY)["status"], "ready_dry_run")
        self.assertEqual(repair(api, CFG)["status"], "waiting_integration")
        self.assertEqual(api.mutations, [])

    def test_verifier_fail_closed_for_both_policies(self):
        for policy in ("human-v1", "solo-ai-v1"):
            api = FakeAPI()
            api.rules[0]["parameters"]["required_status_checks"] = [
                {"context":"validate-controller"}, {"context":"validate-bootstrap"}]
            for enabled in (False, True):
                cfg = rc.Config("auditor", "architect", enabled, True, policy)
                for key, value in (("run_id", "122"), ("run_attempt", "2"), ("repository", "fork"),
                                   ("workflow_sha", HEAD), ("workflow_ref", "other"), ("results", [])):
                    report = certification(api)
                    report[key] = value
                    with self.assertRaises(rc.Blocked):
                        rc.coordinate(api, 1200, cfg, ai_report(), "123", report)
                for key, value in (("pr", 1201), ("parent_sha", HEAD), ("observed_main_sha", HEAD),
                                   ("head_sha", BASE), ("scope", []), ("red", 1), ("green", False),
                                   ("status", "STALE"), ("release_authority", True)):
                    report = certification(api)
                    report["results"][0][key] = value
                    with self.assertRaises(rc.Blocked):
                        rc.coordinate(api, 1200, cfg, ai_report(), "123", report)
            self.assertEqual(api.mutations, [])

    def test_foreign_private_receipt_cannot_authorize_release(self):
        # Private control-plane evidence is not yet an authenticated release input.
        for policy in ("human-v1", "solo-ai-v1"):
            api = FakeAPI()
            report = certification(api)
            report["repository"] = "Maja2711/briefrooms-meta-rsi"
            cfg = rc.Config("auditor", "architect", True, True, policy)
            with self.assertRaisesRegex(rc.Blocked, "independent verifier artifact"):
                rc.coordinate(api, 1200, cfg, ai_report(), "123", report)
            self.assertEqual(api.mutations, [])

    def test_solo_policy_native_checks_required(self):
        api = FakeAPI()
        api.rules[0]["parameters"]["required_status_checks"] = [{"context": "unrelated"}]
        with self.assertRaises(rc.Blocked):
            rc.verify_protection(api, "human-v1")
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
