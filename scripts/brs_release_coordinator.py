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
REPAIR_BRANCH = re.compile(r"brs/self-heal/news-[0-9a-f]{16}")
REPAIR_TEST = re.compile(r"tests/test_brs_heal_[0-9a-f]{16}\.py")
REPAIR_FILES = frozenset({
    "scripts/news_editorial_guard.py", "scripts/news_semantic_event.py",
    "scripts/news_story_dedupe.py", "scripts/dedupe_home_brief_stories.py",
})
INTEGRATION_FILES = REPAIR_FILES | frozenset({
    ".codex/agents/architect.toml", ".codex/agents/audit.toml",
    ".codex/agents/builder.toml", ".codex/agents/grep.toml",
    ".codex/agents/search.toml", ".codex/agents/tester.toml",
    ".codex/agents/news_editorial_guard.toml", "AGENTS.md",
    ".github/workflows/automation-health-audit.yml",
    ".github/workflows/brs-engineering-harness-validation.yml",
    ".github/workflows/brs-self-healing.yml",
    ".github/workflows/news-editorial-guardian-validation.yml",
    ".github/workflows/publish-news.yml",
    "docs/ARCHITECTURE_MAP_EN.md", "docs/ARCHITECTURE_MAP_PL.md",
    "docs/BRs_ENGINEERING_EXECUTOR.md", "docs/BRs_ENGINEERING_LOOP.md",
    "docs/BRs_SELF_HEALING_RUNTIME.md", "docs/NEWS_EDITORIAL_GUARDIAN.md",
    "scripts/brs_engineering_checkpoint.py", "scripts/brs_engineering_executor.py",
    "scripts/brs_engineering_gate.py", "scripts/brs_engineering_graph.py",
    "scripts/brs_engineering_loop.py", "scripts/brs_self_healing.py",
    "scripts/publish_source_expansion_v3.py", "scripts/validate_architecture_reconciliation.py",
    "scripts/validate_live_news_health.py", "tests/test_brs_engineering_executor.py",
    "tests/test_brs_engineering_gate.py", "tests/test_brs_engineering_loop.py",
    "tests/test_brs_self_healing.py", "tests/test_news_editorial_guard.py",
    "tests/test_validate_live_news_health.py",
})
COMMON_CI = frozenset({
    "Architecture Bootstrap Guard", "Global Provenance Fail-Closed",
    "BRs Self-Healing Runtime",
})
INTEGRATION_CI = COMMON_CI | frozenset({
    "Engineering Harness Validation", "News Publication SLA Watchdog",
    "News Editorial Guardian Validation",
    "Homepage News Policy Validation",
})
TERMINAL = {"merged", "deployed", "runtime_observed", "runtime_failed", "closed"}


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
        return cls(*names, os.environ.get("BR_RELEASE_ENABLED") == "true",
                   os.environ.get("BR_RELEASE_RUNTIME_SECRETS_PRESENT") == "true", policy)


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
    if pr["number"] == 1132 and branch == PR_BRANCH:
        return "integration"
    if REPAIR_BRANCH.fullmatch(branch):
        return "repair"
    raise Blocked("PR outside approved release scope")


def check_files(files, kind, count, branch):
    if not files or len(files) != count:
        raise Blocked("incomplete PR file list")
    paths = set()
    for row in files:
        path = row.get("filename")
        if row.get("status") not in {"added", "modified"} or path in paths:
            raise Blocked("unsupported rename, deletion or duplicate path")
        paths.add(path)
        if kind == "integration":
            if path not in INTEGRATION_FILES:
                raise Blocked("integration scope violation")
        elif path not in REPAIR_FILES:
            expected = "tests/test_brs_heal_" + branch.rsplit("-", 1)[-1] + ".py"
            if path != expected or not REPAIR_TEST.fullmatch(path) or row["status"] != "added":
                raise Blocked("repair scope violation")
    if kind == "repair" and (not paths.intersection(REPAIR_FILES)
                             or sum(bool(REPAIR_TEST.fullmatch(p)) for p in paths) != 1):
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


def solo_checks(checks):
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
        if (checks.get("strict") is not True or not solo_checks(checks.get("checks") or [])
                or not isinstance(protection.get("required_pull_request_reviews"), dict)
                or protection.get("enforce_admins", {}).get("enabled") is not True
                or (reviews.get("required_approving_review_count", 0) > 0
                    and reviews.get("dismiss_stale_reviews") is not True)):
            raise Blocked("solo policy requires enforced PR-only main and strict mandatory repair/architecture checks")
    elif (checks.get("strict") is not True or not (checks.get("checks") or checks.get("contexts"))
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
                and solo_checks(x.get("required_status_checks") or []) for x in checks)
                and any(x.get("required_approving_review_count", 0) == 0
                        or x.get("dismiss_stale_reviews_on_push") is True for x in reviews)
                and {"non_fast_forward", "deletion"} <= types):
            return
    elif (any(x.get("strict_required_status_checks_policy") is True and x.get("required_status_checks") for x in checks)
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
    runs = api.all("/actions/workflows/brs-self-healing.yml/runs?branch=main", "workflow_runs")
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
        if by_name.get("propose") == "success" and by_name.get("validate-controller") == "success":
            # Clean runs do not exercise Gemini or the write credential.
            return {"status": "runtime_observed", "merge_sha": merge_sha,
                    "run_id": run["id"], "runtime_sha": runtime_sha,
                    "writer_exercised": by_name.get("publish-candidate") == "success"}
        return {"status": "runtime_failed", "merge_sha": merge_sha, "run_id": run["id"]}
    # Schedule is the existing production authority. No repeated dispatches.
    return {"status": "merged", "merge_sha": merge_sha, "blocker": "awaiting main runtime"}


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
    bootstrap = api.get("/pulls/1132")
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


def coordinate(api, number, config, ai_review=None, run_id=None):
    pr = api.get(f"/pulls/{number}")
    kind = candidate_kind(pr)
    if pr.get("merged") is True:
        return merged_status(api, pr, config)
    if pr.get("state") != "open":
        return {"status": "closed"}
    if pr.get("draft") is not False:
        return {"status": "draft"}
    head, base = snapshot(pr)
    # The integrated bootstrap changes the coordinator itself. No automated
    # policy may grant this code authority to release its own bootstrap.
    if kind == "integration" and config.policy == "solo-ai-v1":
        return {"status": "bootstrap_requires_independent_review", "head": head}
    files = api.all(f"/pulls/{number}/files", limit=3)
    check_files(files, kind, pr.get("changed_files"), pr["head"]["ref"])
    if kind == "repair" and api.get("/pulls/1132").get("merged") is not True:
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
        if config.enabled:
            api.mutate(f"/pulls/{number}/update-branch", "PUT", {"expected_head_sha": head})
        return {"status": "sync_requested" if config.enabled else "sync_needed", "head": head}
    if compare.get("status") != "ahead" or compare.get("behind_by") != 0:
        raise Blocked("PR ancestry not proved")
    if kind == "repair":
        verify_ai_review(ai_review, number, head, base, run_id)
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
    required = INTEGRATION_CI if kind == "integration" else COMMON_CI
    if kind == "repair" and any(f["filename"] in {"scripts/news_editorial_guard.py", "scripts/dedupe_home_brief_stories.py"} for f in files):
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
    if not config.enabled:
        return {"status": "ready_dry_run", "head": head}
    if kind == "repair":
        verify_ai_review(ai_review, number, head, main, run_id)
    # GitHub's native gate remains authoritative: a repository that still
    # requires human approvals will reject a solo-AI merge until they exist.
    response = api.mutate(f"/pulls/{number}/merge", "PUT", {"sha": head, "merge_method": "merge"})
    if response.get("merged") is not True:
        raise Blocked("native merge rejected")
    confirmed = api.get(f"/pulls/{number}")
    if confirmed.get("merged") is not True or confirmed.get("merge_commit_sha") != response.get("sha"):
        raise Blocked("merge result not confirmed")
    return merged_status(api, confirmed, config)


def run(api, config, ai_review=None, run_id=None):
    # #1132 is the only explicitly authorized integration. #1128/#1129 are
    # dependencies, never separate merge targets. One mutation lane at a time.
    result = coordinate(api, 1132, config)
    report = {"1132": result}
    if result.get("status") != "runtime_observed":
        return report
    # Retain visibility of the latest merged repair until its post-merge run
    # is observed. Do not advance the next repair during failed deployment.
    closed = api.get("/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100")
    repairs = [p for p in closed if p.get("merged_at") and REPAIR_BRANCH.fullmatch(p.get("head", {}).get("ref", ""))]
    if repairs:
        last = max(repairs, key=lambda p: p["merged_at"])
        deployed = coordinate(api, last["number"], config)
        report[str(last["number"])] = deployed
        if deployed.get("status") != "runtime_observed":
            return report
    prs = api.all("/pulls?state=open&base=main&sort=created&direction=asc")
    for pr in prs:
        if REPAIR_BRANCH.fullmatch(pr.get("head", {}).get("ref", "")):
            report[str(pr["number"])] = coordinate(api, pr["number"], config, ai_review, run_id)
            break
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--observe", action="store_true")
    parser.add_argument("--ai-review", type=Path)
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
            report = run(API(os.environ.get("BR_RELEASE_TOKEN")), Config.load(), ai_review, run_id)
        code = 0
    except Blocked as exc:
        report = {"status": "blocked", "reason": str(exc)}
        code = 1
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
