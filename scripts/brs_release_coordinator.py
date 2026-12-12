#!/usr/bin/env python3
"""Main-owned, fail-closed release coordinator for the BRs newsroom pilot.

No execution of candidate code, self-approval, force-push, admin bypass,
direct push to main, or investment/policy mutation. GitHub owns the merge gate.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urlencode, quote
import base64
import hashlib
import tempfile
from urllib.request import Request, build_opener, HTTPRedirectHandler

REPO = "Maja2711/briefrooms-site"
PREFIX = "/repos/" + REPO
SHA = re.compile(r"[0-9a-f]{40}")
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
PR_BRANCH = "feature/brs-self-healing-runtime"
BOOTSTRAPS = {1132: PR_BRANCH, 1155: "codex/meta-rsi-1154-reconciled"}
RELEASE_WORKFLOW = REPO + "/.github/workflows/brs-release-coordinator.yml@refs/heads/main"
REPAIR_BRANCH = re.compile(r"brs/self-heal/news-[0-9a-f]{16}")
REPAIR_TEST = re.compile(r"tests/test_brs_heal_[0-9a-f]{16}\.py")
REPAIR_FILES = frozenset({
    "scripts/news_editorial_guard.py", "scripts/news_semantic_event.py",
    "scripts/news_story_dedupe.py", "scripts/dedupe_home_brief_stories.py",
})
COMMON_CI = frozenset({
    "Architecture Bootstrap Guard", "Global Provenance Fail-Closed",
    "BRs Self-Healing Runtime",
})


class Blocked(RuntimeError):
    """Explicit fail-closed condition."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class API:
    def __init__(self, token):
        if not token:
            raise Blocked("BR_RELEASE_TOKEN missing")
        self.token = token

    def call(self, path, method="GET", body=None):
        if not (path.startswith(PREFIX + "/") or path == "/user"):
            raise Blocked("API path outside release scope")
        req = Request("https://api.github.com" + path, method=method,
                      data=None if body is None else json.dumps(body).encode(),
                      headers={"Authorization": "Bearer " + self.token,
                               "Accept": "application/vnd.github+json",
                               "X-GitHub-Api-Version": "2022-11-28",
                               "Content-Type": "application/json",
                               "User-Agent": "BRsReleaseCoordinator/1"})
        try:
            with build_opener(NoRedirect()).open(req, timeout=30) as res:
                raw = res.read(16_000_001)
                if len(raw) > 16_000_000:
                    raise Blocked("API response too large")
                return json.loads(raw) if raw else {}
        except HTTPError as exc:
            # Never echo provider bodies or credentials.
            raise Blocked(f"GitHub {method} returned HTTP {exc.code}") from None

    def get(self, path):
        return self.call(PREFIX + path)

    def mutate(self, path, method, body):
        return self.call(PREFIX + path, method, body)

    def all(self, path, key=None, limit=10):
        out = []
        for page in range(1, limit + 1):
            url = path + ("&" if "?" in path else "?") + f"per_page=100&page={page}"
            response = self.get(url)
            rows = response[key] if key else response
            if not isinstance(rows, list):
                raise Blocked("unexpected API collection")
            out.extend(rows)
            if len(rows) < 100:
                return out
        raise Blocked("API pagination exceeds verification bound")


@dataclass(frozen=True)
class Config:
    auditor: str
    architect: str
    enabled: bool
    credentials_present: bool
    policy: str = "human-v1"
    bootstrap: int = 1132
    bootstrap_head: str = ""

    @classmethod
    def load(cls):
        names = [os.environ.get(k, "").strip().lower()
                 for k in ("BR_RELEASE_AUDITOR", "BR_RELEASE_ARCHITECT")]
        policy = os.environ.get("BR_RELEASE_POLICY", "human-v1") or "human-v1"
        if policy not in {"human-v1", "solo-ai-v1"}:
            raise Blocked("unknown release policy")
        if policy == "human-v1" and (any(not LOGIN.fullmatch(x) for x in names) or len(set(names)) != 2):
            raise Blocked("configure two distinct independent GitHub reviewers")
        if policy == "solo-ai-v1" and any(names):
            raise Blocked("do not mix solo AI and human review policy configuration")
        number, head = bootstrap_selection()
        return cls(*names, os.environ.get("BR_RELEASE_ENABLED") == "true",
                   os.environ.get("BR_RELEASE_RUNTIME_SECRETS_PRESENT") == "true", policy, number, head)


def bootstrap_selection():
    choice = os.environ.get("BR_RELEASE_BOOTSTRAP_PR") or "1132"
    pin = os.environ.get("BR_RELEASE_BOOTSTRAP_HEAD", "")
    if choice not in {str(n) for n in BOOTSTRAPS}:
        raise Blocked("unknown bootstrap selection")
    if choice == "1155" or pin:
        sha(pin)
    return int(choice), pin


def bootstrap_record(api, number, pin):
    pr = api.get(f"/pulls/{number}")
    if number not in BOOTSTRAPS or pr.get("number") != number or candidate_kind(pr) != "integration":
        raise Blocked("bootstrap identity mismatch")
    if number == 1155 or pin:
        if sha(pin) != sha(pr["head"]["sha"]):
            raise Blocked("bootstrap head differs from reviewed pin")
    if pr.get("merged") is True:
        head = sha(pr["head"]["sha"])
        excluded = authors(pr, api.all(f"/pulls/{number}/commits", limit=3), "")
        reviews = api.all(f"/pulls/{number}/reviews")
        reviewers = {login(r.get("user")) for r in reviews if r.get("state") == "APPROVED"
                     and r.get("commit_id") == head} - excluded - {""}
        missing = review_status(reviews, reviewers, excluded, head)
        authorized = {who for who in reviewers - missing
                      if api.get(f"/collaborators/{who}/permission").get("permission") in {"write", "maintain", "admin"}}
        if len(authorized) < 2:
            raise Blocked("bootstrap requires two independent approvals of exact head")
        merge = sha(pr["merge_commit_sha"])
        main = sha(api.get("/git/ref/heads/main")["object"]["sha"])
        if api.get(f"/compare/{merge}...{main}").get("status") not in {"ahead", "identical"}:
            raise Blocked("selected bootstrap is not on main")
    return pr


def login(user):
    return str((user or {}).get("login") or "").lower()


def sha(value):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise Blocked("invalid Git SHA")
    return value


def candidate_kind(pr):
    if (pr.get("base", {}).get("ref") != "main"
            or pr.get("base", {}).get("repo", {}).get("full_name") != REPO
            or (pr.get("head", {}).get("repo") or {}).get("full_name") != REPO):
        raise Blocked("foreign repository or base")
    branch = pr["head"]["ref"]
    if pr["number"] in BOOTSTRAPS:
        if branch != BOOTSTRAPS[pr["number"]]:
            raise Blocked("bootstrap branch mismatch")
        return "integration"
    if REPAIR_BRANCH.fullmatch(branch):
        return "repair"
    raise Blocked("PR outside approved release scope")


def check_files(files, kind, count, branch):
    if kind != "repair":
        raise Blocked("release scope permits only newsroom repairs")
    if not files or len(files) != count:
        raise Blocked("incomplete PR file list")
    paths = set()
    for row in files:
        path = row.get("filename")
        if row.get("status") not in {"added", "modified"} or path in paths:
            raise Blocked("unsupported rename, deletion or duplicate path")
        paths.add(path)
        if path in REPAIR_FILES and row["status"] != "modified":
            raise Blocked("repair scope requires existing implementation modules")
        if path not in REPAIR_FILES:
            expected = "tests/test_brs_heal_" + branch.rsplit("-", 1)[-1] + ".py"
            if path != expected or not REPAIR_TEST.fullmatch(path) or row["status"] != "added":
                raise Blocked("repair scope violation")
    if not paths.intersection(REPAIR_FILES) or sum(bool(REPAIR_TEST.fullmatch(p)) for p in paths) != 1:
        raise Blocked("repair missing implementation or new regression")


def authors(pr, commits, actor):
    names = {login(pr.get("user")), actor}
    if not commits or len(commits) != pr.get("commits"):
        raise Blocked("incomplete commit provenance")
    for c in commits:
        # Unattributed commits are not evidence of reviewer independence.
        for role in ("author", "committer"):
            who = login(c.get(role))
            if not who:
                raise Blocked("unattributed commit author or committer")
            names.add(who)
    return names


def review_status(reviews, expected, excluded, head):
    latest = {}
    for row in sorted(reviews, key=lambda x: (x.get("submitted_at") or "", x.get("id") or 0)):
        who = login(row.get("user"))
        state = row.get("state")
        if state in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            latest[who] = row
    if set(expected) & excluded:
        raise Blocked("reviewer is builder, author, committer or release actor")
    if any(r["state"] == "CHANGES_REQUESTED" for r in latest.values()):
        raise Blocked("unresolved changes requested")
    approved = {who for who in expected
                if latest.get(who, {}).get("state") == "APPROVED"
                and latest[who].get("commit_id") == head
                and latest[who].get("author_association") in {"OWNER", "MEMBER", "COLLABORATOR"}}
    return set(expected) - approved


def check_workflows(runs, head, number, required):
    latest = {}
    for run in runs:
        if run.get("head_sha") != head or run.get("event") != "pull_request":
            continue
        if not any(p.get("number") == number for p in run.get("pull_requests", [])):
            continue
        name = run.get("name")
        order = (run.get("run_number", 0), run.get("run_attempt", 0), run.get("id", 0))
        if name not in latest or order > latest[name][0]:
            latest[name] = (order, run)
    missing = required - set(latest)
    failed = sorted(name for name, (_, r) in latest.items()
                    if r.get("status") != "completed" or r.get("conclusion") != "success")
    if missing or failed:
        return {"missing": sorted(missing), "not_successful": failed}
    return {}


def required_pilot_checks(checks):
    # The repair validator and architecture guard must actually be mandatory.
    # Require explicit status contexts, not just a nonempty arbitrary list.
    names = {x.get("context") for x in checks if isinstance(x, dict)}
    names = {n for n in names if isinstance(n, str)}
    return all(any(n == short or n == full for n in names) for short, full in (
        ("validate-controller", "BRs Self-Healing Runtime / validate-controller"),
        ("validate-bootstrap", "Architecture Bootstrap Guard / validate-bootstrap"),
    ))


def protection_gate(protection, policy="human-v1"):
    checks = protection.get("required_status_checks") or {}
    reviews = protection.get("required_pull_request_reviews") or {}
    if policy == "solo-ai-v1":
        if (checks.get("strict") is not True or not required_pilot_checks(checks.get("checks") or [])
                or not isinstance(protection.get("required_pull_request_reviews"), dict)
                or protection.get("enforce_admins", {}).get("enabled") is not True
                or (reviews.get("required_approving_review_count", 0) > 0
                    and reviews.get("dismiss_stale_reviews") is not True)):
            raise Blocked("solo policy requires enforced PR-only main and strict mandatory repair/architecture checks")
    elif (checks.get("strict") is not True or not required_pilot_checks(checks.get("checks") or [])
            or reviews.get("dismiss_stale_reviews") is not True
            or reviews.get("required_approving_review_count", 0) < 2
            or protection.get("enforce_admins", {}).get("enabled") is not True):
        raise Blocked("main requires strict checks, two approvals, stale dismissal and admin enforcement")
    if (protection.get("allow_force_pushes", {}).get("enabled")
            or protection.get("allow_deletions", {}).get("enabled")):
        raise Blocked("unsafe main protection")


def verify_protection(api, policy="human-v1"):
    # Prefer active rulesets: Metadata:read is sufficient for ordinary
    # collaborators. The owner must exclude the release identity from every
    # bypass list (those lists are not visible to non-admin callers).
    rules = api.all("/rules/branches/main")
    checks = [r.get("parameters", {}) for r in rules if r.get("type") == "required_status_checks"]
    reviews = [r.get("parameters", {}) for r in rules if r.get("type") == "pull_request"]
    types = {r.get("type") for r in rules}
    if policy == "solo-ai-v1":
        if (any(x.get("strict_required_status_checks_policy") is True
                and required_pilot_checks(x.get("required_status_checks") or []) for x in checks)
                and any(x.get("required_approving_review_count", 0) == 0
                        or x.get("dismiss_stale_reviews_on_push") is True for x in reviews)
                and {"non_fast_forward", "deletion"} <= types):
            return
    elif (any(x.get("strict_required_status_checks_policy") is True
              and required_pilot_checks(x.get("required_status_checks") or []) for x in checks)
            and any(x.get("required_approving_review_count", 0) >= 2
                    and x.get("dismiss_stale_reviews_on_push") is True for x in reviews)
            and {"non_fast_forward", "deletion"} <= types):
        return
    # Classic protection may be inaccessible to a non-admin token. Failure
    # to read it is a blocker, not permission to assume protection.
    protection_gate(api.get("/branches/main/protection"), policy)


def snapshot(pr):
    return (sha(pr["head"]["sha"]), sha(pr["base"]["sha"]))


def incident(api, number, head, reason, enabled):
    """Deduplicate durable handoff; do not edit conflicting candidate files."""
    if not enabled:
        return
    title = f"BRs release handoff #{number} {head[:12]}"
    rows = api.all("/issues?state=all")
    if any(x.get("title") == title for x in rows):
        return
    api.mutate("/issues", "POST", {"title": title,
        "body": f"Release coordinator blocked for PR #{number} at {head}.\n"
                f"Reason: {reason}\n"
                "Engineering Harness must repair root cause on its own branch, "
                "preserve main changes, and obtain fresh CI and review. No release override."})


def post_merge_health(report, merged_at, run_time, now):
    def timestamp(value):
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("timezone required")
        return stamp
    if not isinstance(report, dict):
        return False
    try:
        checked = timestamp(report["checked_at"])
        published = timestamp(report["published_at"])
        recent = (timestamp(merged_at) < published <= checked <= timestamp(run_time)
                  and 0 <= (now - checked).total_seconds() <= 7200)
        languages = report["languages"]
        marker = report["marker"]
        return (recent and report.get("schema_version") == "news-live-health-v1"
                and report.get("status") == "healthy" and report.get("production_checked") is True
                and report.get("production_matches") is True and isinstance(marker, str) and bool(marker)
                and all(languages[lang]["status"] == "healthy" and
                        languages[lang]["editorial_guard"]["marker"] == marker for lang in ("pl", "en")))
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def merged_status(api, pr, config):
    merge_sha = sha(pr["merge_commit_sha"])
    main = sha(api.get("/git/ref/heads/main")["object"]["sha"])
    relation = api.get(f"/compare/{merge_sha}...{main}").get("status")
    if relation not in {"ahead", "identical"}:
        raise Blocked("merge commit not reachable from main")
    if not config.credentials_present:
        return {"status": "merged", "merge_sha": merge_sha,
                "blocker": "runtime secret presence not confirmed"}
    # A successful PR job is never deployment evidence. Only main-owned runs
    # of the actual runtime after the merge qualify.
    runs = []
    for event in ("schedule", "workflow_dispatch"):
        latest = api.get("/actions/workflows/brs-self-healing.yml/runs?branch=main&event=" + event + "&per_page=1")
        runs.extend(latest["workflow_runs"])
    for run in sorted(runs, key=lambda x: x.get("id", 0), reverse=True):
        if (run.get("event") not in {"schedule", "workflow_dispatch"}
                or run.get("head_branch") != "main"
                or run.get("created_at", "") < pr.get("merged_at", "")):
            continue
        runtime_sha = sha(run.get("head_sha"))
        if api.get(f"/compare/{merge_sha}...{runtime_sha}").get("status") not in {"ahead", "identical"}:
            continue
        if run.get("status") != "completed":
            return {"status": "runtime_pending", "merge_sha": merge_sha, "run_id": run["id"]}
        if run.get("conclusion") != "success":
            return {"status": "runtime_failed", "merge_sha": merge_sha, "run_id": run["id"]}
        jobs = api.all(f"/actions/runs/{run['id']}/jobs?filter=latest", "jobs")
        by_name = {j.get("name"): j.get("conclusion") for j in jobs}
        if (by_name.get("propose") == "success" and by_name.get("validate-controller") == "success"
                and by_name.get("confirm-runtime") == "success"):
            if candidate_kind(pr) == "repair":
                pending = {"status": "post_repair_health_pending", "merge_sha": merge_sha, "run_id": run["id"]}
                if by_name.get("confirm-clean") != "success":
                    return pending
                path = "data/system/news_live_health.json"
                blobs = regular_blob_paths(api, runtime_sha, {path})
                health = json.loads(read_blob(api, path, runtime_sha, blobs[path]))
                if not post_merge_health(health, pr["merged_at"], run["created_at"], datetime.now(timezone.utc)):
                    return pending
            # Clean runs do not exercise Gemini or the write credential.
            return {"status": "runtime_observed", "merge_sha": merge_sha,
                    "run_id": run["id"], "runtime_sha": runtime_sha,
                    "writer_exercised": by_name.get("publish-candidate") == "success"}
        if (by_name.get("confirm-observation") == "success" and by_name.get("propose") == "success"
                and by_name.get("validate-controller") == "success"):
            return {"status": "runtime_dry_run", "merge_sha": merge_sha, "run_id": run["id"],
                    "runtime_sha": runtime_sha, "writer_exercised": False}
        if by_name.get("propose") == "skipped":
            return {"status": "runtime_pending", "merge_sha": merge_sha, "run_id": run["id"],
                    "blocker": "private runner has not completed an operational cycle"}
        return {"status": "runtime_failed", "merge_sha": merge_sha, "run_id": run["id"]}
    # Schedule is the existing production authority. No repeated dispatches.
    return {"status": "merged", "merge_sha": merge_sha, "blocker": "awaiting main runtime"}


def runtime_ready(result, config):
    return result.get("status") == "runtime_observed" or (
        not config.enabled and result.get("status") == "runtime_dry_run")


def regular_blob_paths(api, ref, paths):
    # Contents API can dereference repository symlinks. Verify actual Git
    # tree entries at the same immutable ref before fetching any file.
    commit = api.get("/git/commits/" + sha(ref))
    tree = api.get("/git/trees/" + sha(commit["tree"]["sha"]) + "?recursive=1")
    if tree.get("truncated") is not False:
        raise Blocked("incomplete review tree")
    entries = {row["path"]: row for row in tree.get("tree", []) if row.get("path") in paths}
    if set(entries) != set(paths) or any(row.get("type") != "blob"
            or row.get("mode") != "100644" for row in entries.values()):
        raise Blocked("review paths must be regular non-executable blobs")
    return {path: sha(row["sha"]) for path, row in entries.items()}


def read_blob(api, path, ref, expected_blob=None):
    row = api.get("/contents/" + quote(path, safe="/") + "?ref=" + sha(ref))
    if row.get("type") != "file" or row.get("encoding") != "base64":
        raise Blocked("review source is not a regular file")
    data = base64.b64decode(row["content"], validate=False)
    git_hash = hashlib.sha1(b"blob " + str(len(data)).encode() + bytes([0]) + data).hexdigest()
    if git_hash != row.get("sha") or (expected_blob is not None and git_hash != expected_blob) or len(data) > 100000:
        raise Blocked("review source hash or size mismatch")
    return data.decode("utf-8")


def review_evidence(api, pr):
    if candidate_kind(pr) != "repair" or pr.get("state") != "open" or pr.get("draft") is not False:
        raise Blocked("AI release review supports open newsroom repairs only")
    head, base = snapshot(pr)
    if sha(api.get("/git/ref/heads/main")["object"]["sha"]) != base:
        raise Blocked("review base changed")
    comparison = api.get(f"/compare/{base}...{head}")
    if comparison.get("status") != "ahead" or comparison.get("behind_by") != 0:
        raise Blocked("sync before patch review")
    files = api.all(f"/pulls/{pr['number']}/files", limit=3)
    check_files(files, "repair", pr["changed_files"], pr["head"]["ref"])
    before_hashes = regular_blob_paths(api, base, {f["filename"] for f in files if f["status"] == "modified"})
    after_hashes = regular_blob_paths(api, head, {f["filename"] for f in files})
    sources = {}
    for item in sorted(files, key=lambda x: x["filename"]):
        path = item["filename"]
        sources[path] = {"before": None if item["status"] == "added" else read_blob(api, path, base, before_hashes[path]),
                         "after": read_blob(api, path, head, after_hashes[path])}
    if snapshot(api.get(f"/pulls/{pr['number']}")) != (head, base):
        raise Blocked("review snapshot changed")
    return {"head": head, "base": base, "files": sources,
            "contract": "CT-01 / IN-01: one real event per card, preserve freshness, provenance, language, "
                        "distinct events, source/date, existing tests and no trading or runtime authority."}


def observe(api, run_id):
    """No release token, no mutation, independently invoke reviewer roles."""
    bootstrap = bootstrap_record(api, *bootstrap_selection())
    if bootstrap.get("merged") is not True:
        return {"status": "bootstrap_pending", "human_approval": False}
    prs = api.all("/pulls?state=open&base=main&sort=created&direction=asc")
    for p in prs:
        if REPAIR_BRANCH.fullmatch(p.get("head", {}).get("ref", "")):
            pr = api.get(f"/pulls/{p['number']}")
            if pr.get("mergeable") is not True or pr.get("draft") is not False:
                return {"status": "sync_or_conflict_pending", "number": p["number"]}
            try:
                evidence = review_evidence(api, pr)
            except Blocked as exc:
                if str(exc) in {"sync before patch review", "review base changed", "review snapshot changed"}:
                    return {"status": "sync_required", "number": p["number"]}
                raise
            try:
                from .brs_engineering_dispatcher import patch_review
            except ImportError:
                from brs_engineering_dispatcher import patch_review
            with tempfile.TemporaryDirectory(prefix="brs-review-") as tmp:
                report = patch_review(Path(tmp) / "jobs.db", run_id, p["number"], evidence)
            report["run_id"] = run_id
            return report
    return {"status": "no_candidate", "human_approval": False}


def verify_ai_review(report, number, head, base, run_id):
    if (not isinstance(report, dict) or report.get("status") != "PASS"
            or report.get("number") != number or report.get("head") != head
            or report.get("base") != base or report.get("run_id") != run_id
            or report.get("human_approval") is not False
            or report.get("release_authority") is not False):
        raise Blocked("missing, failed or stale automated review")
    digest = report.get("evidence_sha256")
    roles = report.get("roles")
    if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or not isinstance(roles, list) or len(roles) != 2
            or any(not isinstance(x, dict) for x in roles)
            or {x.get("role") for x in roles} != {"audit", "architect"}):
        raise Blocked("incomplete automated review")
    for x in roles:
        if (x.get("status") != "PASS" or x.get("head") != head or x.get("base") != base
                or x.get("evidence_sha256") != digest
                or not re.fullmatch(r"[0-9a-f]{64}", str(x.get("report_sha256", "")))):
            raise Blocked("invalid automated review role")
    return True


def verify_independent(report, number, head, base, run_id, files):
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    if (not isinstance(run_id, str) or not re.fullmatch(r"[1-9][0-9]*", run_id)
            or not re.fullmatch(r"[1-9][0-9]*", attempt)
            or os.environ.get("GITHUB_RUN_ID") != run_id
            or os.environ.get("GITHUB_WORKFLOW_REF") != RELEASE_WORKFLOW
            or os.environ.get("GITHUB_WORKFLOW_SHA") != base or os.environ.get("GITHUB_SHA") != base):
        raise Blocked("independent verifier workflow context is stale or unavailable")
    expected = {"schema": "brs-independent-verification-v1", "repository": REPO, "workflow_ref": RELEASE_WORKFLOW,
                "workflow_sha": base, "run_id": run_id, "run_attempt": attempt}
    if (not isinstance(report, dict) or any(report.get(k) != v for k, v in expected.items())
            or report.get("release_authority") is not False):
        raise Blocked("missing or stale independent verifier artifact")
    results = report.get("results")
    if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
        raise Blocked("independent verifier must attest exactly one candidate")
    proof = results[0]
    if (type(proof.get("pr")) is not int or proof["pr"] != number
            or proof.get("head_sha") != head or proof.get("observed_main_sha") != base
            or proof.get("parent_sha") != base or proof.get("scope") != sorted(f["filename"] for f in files)
            or proof.get("red") is not True or proof.get("green") is not True
            or proof.get("release_authority") is not False or proof.get("status") != "VERIFIED_CANDIDATE"):
        raise Blocked("independent verifier did not certify the exact candidate and scope")


def coordinate(api, number, config, ai_review=None, run_id=None, verification=None):
    if number in BOOTSTRAPS:
        if number != config.bootstrap:
            raise Blocked("unselected bootstrap")
        pr = bootstrap_record(api, number, config.bootstrap_head)
        if pr.get("merged") is True:
            return merged_status(api, pr, config)
        return {"status": "bootstrap_requires_independent_review", "head": sha(pr["head"]["sha"])}
    pr = api.get(f"/pulls/{number}")
    if pr.get("number") != number or candidate_kind(pr) != "repair":
        raise Blocked("expected allowlisted repair")
    if pr.get("merged") is True:
        return merged_status(api, pr, config)
    if pr.get("state") != "open":
        return {"status": "closed"}
    if pr.get("draft") is not False:
        return {"status": "draft"}
    head, base = snapshot(pr)
    files = api.all(f"/pulls/{number}/files", limit=3)
    check_files(files, "repair", pr.get("changed_files"), pr["head"]["ref"])
    bootstrap = bootstrap_record(api, config.bootstrap, config.bootstrap_head)
    if bootstrap.get("merged") is not True or not runtime_ready(merged_status(api, bootstrap, config), config):
        return {"status": "waiting_integration", "head": head}
    actor = login(api.call("/user"))
    if not actor:
        raise Blocked("release identity unavailable")
    perms = api.get(f"/collaborators/{actor}/permission").get("permission")
    if perms != "write":
        raise Blocked("release identity must have ordinary write access, not admin")
    verify_protection(api, config.policy)
    main = sha(api.get("/git/ref/heads/main")["object"]["sha"])
    if pr.get("mergeable") is None or base != main:
        return {"status": "refresh_snapshot", "head": head}
    compare = api.get(f"/compare/{main}...{head}")
    if pr.get("mergeable") is False or pr.get("mergeable_state") == "dirty":
        incident(api, number, head, "merge conflict; preserve both sides", config.enabled)
        return {"status": "conflict", "head": head}
    if compare.get("behind_by", 0) > 0:
        return {"status": "sync_needed", "head": head,
                "next_step": "Prepare a reviewed single-parent repair on current main"}
    if compare.get("status") != "ahead" or compare.get("behind_by") != 0:
        raise Blocked("PR ancestry not proved")
    verify_ai_review(ai_review, number, head, base, run_id)
    verify_independent(verification, number, head, base, run_id, files)
    commits = api.all(f"/pulls/{number}/commits", limit=3)
    excluded = authors(pr, commits, actor)
    expected = {config.auditor, config.architect} if config.policy == "human-v1" else set()
    for reviewer in expected:
        if api.get(f"/collaborators/{reviewer}/permission").get("permission") not in {"write", "maintain", "admin"}:
            raise Blocked("reviewer lacks repository review authority")
    reviews = api.all(f"/pulls/{number}/reviews")
    missing = review_status(reviews, expected, excluded, head)
    requested = {login(x) for x in pr.get("requested_reviewers", [])}
    if missing:
        to_request = sorted(missing - requested)
        if config.enabled and to_request:
            api.mutate(f"/pulls/{number}/requested_reviewers", "POST", {"reviewers": to_request})
        return {"status": "review_required", "head": head, "missing": sorted(missing)}
    query = urlencode({"event": "pull_request", "head_sha": head})
    runs = api.all("/actions/runs?" + query, "workflow_runs")
    required = COMMON_CI
    if any(f["filename"] in {"scripts/news_editorial_guard.py", "scripts/dedupe_home_brief_stories.py"} for f in files):
        required = required | {"News Editorial Guardian Validation"}
    failures = check_workflows(runs, head, number, required)
    if failures:
        return {"status": "ci_required", "head": head, **failures}
    if not config.credentials_present:
        raise Blocked("runtime secret presence required: GEMINI_API_KEY and BR_SELF_HEAL_TOKEN")
    if pr.get("mergeable_state") != "clean":
        return {"status": "native_gate_pending", "head": head}
    # Re-read live head, base, approval state and protection immediately before
    # merge; native strict rules prevent a concurrent main change from bypassing CI.
    fresh = api.get(f"/pulls/{number}")
    if snapshot(fresh) != (head, main) or fresh.get("mergeable_state") != "clean":
        return {"status": "refresh_snapshot", "head": head}
    if sha(api.get("/git/ref/heads/main")["object"]["sha"]) != main:
        return {"status": "refresh_snapshot", "head": head}
    verify_protection(api, config.policy)
    if review_status(api.all(f"/pulls/{number}/reviews"), expected, excluded, head):
        return {"status": "review_required", "head": head}
    # Recheck latest workflow results as a rerun may have started since initial read.
    failures = check_workflows(api.all("/actions/runs?" + query, "workflow_runs"),
                               head, number, required)
    if failures:
        return {"status": "ci_required", "head": head, **failures}
    if snapshot(api.get(f"/pulls/{number}")) != (head, main) or sha(api.get("/git/ref/heads/main")["object"]["sha"]) != main:
        return {"status": "refresh_snapshot", "head": head}
    verify_ai_review(ai_review, number, head, main, run_id)
    verify_independent(verification, number, head, main, run_id, files)
    if not config.enabled:
        return {"status": "ready_dry_run", "head": head}
    # GitHub's native gate remains authoritative: a repository that still
    # requires human approvals will reject a solo-AI merge until they exist.
    response = api.mutate(f"/pulls/{number}/merge", "PUT", {"sha": head, "merge_method": "merge"})
    if response.get("merged") is not True:
        raise Blocked("native merge rejected")
    confirmed = api.get(f"/pulls/{number}")
    if confirmed.get("merged") is not True or confirmed.get("merge_commit_sha") != response.get("sha"):
        raise Blocked("merge result not confirmed")
    return merged_status(api, confirmed, config)


def latest_merged_repair(api, cutoff):
    last = None
    for page in range(1, 11):
        rows = api.get("/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100&page=" + str(page))
        for pr in rows:
            if pr["updated_at"] < cutoff:
                return last
            head = pr.get("head") or {}
            if ((pr.get("merged_at") or "") >= cutoff and (head.get("repo") or {}).get("full_name") == REPO
                    and REPAIR_BRANCH.fullmatch(head.get("ref", ""))):
                last, cutoff = pr, pr["merged_at"]
        if len(rows) < 100:
            return last
    raise Blocked("latest merged repair cannot be proved within pagination bound")


def run(api, config, ai_review=None, run_id=None, verification=None):
    result = coordinate(api, config.bootstrap, config)
    report = {str(config.bootstrap): result}
    if not runtime_ready(result, config):
        return report
    # Retain visibility of the latest merged repair until its post-merge run
    # is observed. Do not advance the next repair during failed deployment.
    cutoff = api.get(f"/pulls/{config.bootstrap}")["merged_at"]
    last = latest_merged_repair(api, cutoff)
    if last:
        deployed = coordinate(api, last["number"], config)
        report[str(last["number"])] = deployed
        if not runtime_ready(deployed, config):
            return report
    prs = api.all("/pulls?state=open&base=main&sort=created&direction=asc")
    for pr in prs:
        if REPAIR_BRANCH.fullmatch(pr.get("head", {}).get("ref", "")):
            report[str(pr["number"])] = coordinate(api, pr["number"], config, ai_review, run_id, verification)
            break
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--observe", action="store_true")
    parser.add_argument("--ai-review", type=Path)
    parser.add_argument("--verification", type=Path)
    args = parser.parse_args()
    if os.environ.get("GITHUB_REPOSITORY") != REPO or os.environ.get("GITHUB_REF") != "refs/heads/main":
        raise SystemExit("release coordinator must run on main")
    try:
        run_id = os.environ.get("GITHUB_RUN_ID", "")
        if not re.fullmatch(r"[0-9]{1,24}", run_id):
            raise Blocked("missing trusted workflow run ID")
        if args.observe:
            report = observe(API(os.environ.get("GH_TOKEN")), run_id)
        else:
            ai_review = json.loads(args.ai_review.read_text()) if args.ai_review else None
            verification = json.loads(args.verification.read_text()) if args.verification else None
            report = run(API(os.environ.get("BR_RELEASE_TOKEN")), Config.load(), ai_review, run_id, verification)
        code = 0
    except Blocked as exc:
        report = {"status": "blocked", "reason": str(exc)}
        code = 1
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
