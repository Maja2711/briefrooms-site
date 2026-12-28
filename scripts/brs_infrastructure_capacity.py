"""Read-only Git capacity evidence and bounded incident escalation.

Does not read blob bodies, modify a repository, execute repairs or change trading.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

LIMIT = 100 * 1024 * 1024
LEVELS = ("ok", "watch", "warning", "repair", "critical")
TITLE = "[INFRASTRUCTURE] Git tracked file capacity"
MARKER = "<!-- brs-infrastructure-capacity-v1:"
SHA = re.compile(r"[0-9a-f]{40}")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def gh(endpoint: str, method: str = "GET", payload: dict | None = None) -> Any:
    args = ["gh", "api", "--hostname", "github.com", "--method", method, endpoint]
    if payload is not None:
        args += ["--input", "-"]
    result = subprocess.run(
        args, input=json.dumps(payload) if payload is not None else None,
        capture_output=True, text=True, timeout=90, check=False,
    )
    if result.returncode:
        # Never copy raw HTTP errors, headers or credential-bearing CLI output.
        raise RuntimeError(f"GitHub API {method} failed (exit {result.returncode})")
    return json.loads(result.stdout)


def commit_info(repo: str, sha: str) -> tuple[str, datetime]:
    if not SHA.fullmatch(sha):
        raise ValueError("invalid commit SHA")
    value = gh(f"repos/{repo}/git/commits/{sha}")
    tree = value["tree"]["sha"]
    if value["sha"] != sha or not SHA.fullmatch(tree):
        raise ValueError("commit identity mismatch")
    date = datetime.fromisoformat(value["committer"]["date"].replace("Z", "+00:00"))
    if date.tzinfo is None:
        raise ValueError("commit timestamp lacks timezone")
    return tree, date


def parse_tree(value: dict, expected: str) -> dict[str, int]:
    if value.get("sha") != expected or value.get("truncated") is not False:
        raise ValueError("incomplete or mismatched tree")
    rows = value.get("tree")
    if not isinstance(rows, list) or not rows:
        raise ValueError("missing tree entries")
    output = {}
    seen = set()
    for entry in rows:
        path = entry["path"]
        if not isinstance(path, str) or not path or path in seen:
            raise ValueError("invalid or duplicate tree path")
        seen.add(path)
        if entry["type"] == "blob":
            size = entry.get("size")
            if type(size) is not int or size < 0:
                raise ValueError("missing or invalid blob size")
            output[path] = size
        elif entry["type"] not in {"tree", "commit"}:
            raise ValueError("unknown tree entry type")
    if not output:
        raise ValueError("no tracked blobs")
    return output


def snapshot(repo: str, sha: str) -> tuple[dict[str, int], datetime]:
    tree, date = commit_info(repo, sha)
    return parse_tree(gh(f"repos/{repo}/git/trees/{tree}?recursive=1"), tree), date


def level(size: int, eta: float | None = None) -> str:
    if size >= LIMIT * 95 // 100:
        return "critical"
    if size >= LIMIT * 85 // 100 or (eta is not None and eta <= 24):
        return "repair"
    if size >= LIMIT * 75 // 100 or (eta is not None and eta <= 72):
        return "warning"
    if size >= LIMIT * 60 // 100:
        return "watch"
    return "ok"


def evaluate(current: dict[str, int], baselines: list[tuple[dict[str, int], float]]) -> list[dict]:
    findings = []
    for path, size in sorted(current.items()):
        rates = [(size - old[path]) / hours for old, hours in baselines
                 if path in old and hours >= 1 and size > old[path]]
        eta = max(0, LIMIT - size) / max(rates) if rates else None
        severity = level(size, eta)
        if severity != "ok":
            findings.append({
                "path": path, "bytes": size, "remaining_bytes": LIMIT - size,
                "severity": severity, "estimated_hours_to_limit": round(eta, 2) if eta is not None else None,
                "repair_plan": (
                    "Inspect all readers, writers and append-only validation; design bounded history "
                    "segments, prove exact semantic reconstruction and atomic writes, test concurrency "
                    "and rollback. No automatic data mutation."
                    if path.endswith(".json") else
                    "Inspect owner and file lifecycle; propose bounded storage with verified compatibility."
                ),
            })
    return findings


def observe(repo: str, sha: str) -> dict:
    if not REPO.fullmatch(repo):
        raise ValueError("invalid repository")
    current, date = snapshot(repo, sha)
    baselines, evidence = [], []
    for days in (1, 7):
        until = (date - timedelta(days=days)).isoformat()
        query = urlencode({"sha": sha, "until": until, "per_page": 1})
        values = gh(f"repos/{repo}/commits?{query}")
        if not isinstance(values, list):
            raise ValueError("invalid history response")
        if not values:
            continue
        old_sha = values[0]["sha"]
        old, old_date = snapshot(repo, old_sha)
        hours = (date - old_date).total_seconds() / 3600
        if hours < days * 24:
            raise ValueError("baseline newer than requested")
        baselines.append((old, hours))
        evidence.append({"sha": old_sha, "hours": hours})
    rows = evaluate(current, baselines)
    return {
        "schema_version": 1, "repository": repo, "head": sha,
        "head_committed_at": date.isoformat(), "limit_bytes": LIMIT,
        "tracked_blobs": len(current), "baseline": evidence,
        "status": max((row["severity"] for row in rows), default="ok", key=LEVELS.index),
        "coverage": {"git_tracked_blobs": "checked", "growth": "estimated" if evidence else "unknown",
                     "database": "not_checked", "api_quotas": "not_checked",
                     "actions_quotas": "not_checked", "agent_liveness": "not_checked"},
        "findings": rows,
        "repair_state": "plan_only_no_authority" if rows else "no_plan",
    }


def current_head(repo: str) -> str:
    value = gh(f"repos/{repo}/git/ref/heads/main")["object"]["sha"]
    if not SHA.fullmatch(value):
        raise ValueError("invalid main ref")
    return value


def open_incident(repo: str) -> dict | None:
    matches = []
    for page in range(1, 21):
        rows = gh(f"repos/{repo}/issues?state=open&per_page=100&page={page}")
        if not isinstance(rows, list):
            raise ValueError("invalid issue list")
        matches.extend(row for row in rows if "pull_request" not in row and row.get("title") == TITLE)
        if len(rows) < 100:
            break
    else:
        raise ValueError("issue list pagination limit")
    if len(matches) > 1:
        raise ValueError("duplicate capacity incident; manual reconciliation required")
    if matches and (
        MARKER not in (matches[0].get("body") or "")
        or (matches[0].get("user") or {}).get("login") != "github-actions[bot]"
    ):
        raise ValueError("unrecognized issue identity")
    return matches[0] if matches else None


def incident_payload(report: dict) -> tuple[str, str] | None:
    rows = [r for r in report["findings"] if LEVELS.index(r["severity"]) >= LEVELS.index("warning")]
    if not rows:
        return None
    key = hashlib.sha256(json.dumps([(r["path"], r["severity"]) for r in rows],
                                     ensure_ascii=True).encode()).hexdigest()
    marker = MARKER + key + " -->"
    # JSON escapes control characters. Restrict interpolated Markdown to trusted fields;
    # escape backticks in paths so arbitrary tracked names cannot break code formatting.
    summary = json.dumps(rows[:30], ensure_ascii=True, indent=2).replace("`", "\\u0060")
    body = (f"Verified Git capacity observation at `{report['head']}`."
            f"\n\n{len(rows)} actionable file(s); first 30 shown. "
            "No repair or production recovery is asserted.\n\n"
            f"```json\n{summary}\n```\n\n{marker}")
    return marker, body


def sync_incident(repo: str, report: dict) -> None:
    existing = open_incident(repo)
    plan = incident_payload(report)
    if plan:
        marker, body = plan
        if existing is not None and marker in existing["body"]:
            return
        latest = current_head(repo)
        if latest != report["head"]:
            # The existing health publisher and other authorized writers may
            # advance main every few minutes. Reobserve latest once, but only
            # publish the risk identity independently verified at the prior SHA.
            # No stale recovery claim and no indefinite moving-head retry.
            fresh_plan = incident_payload(observe(repo, latest))
            if fresh_plan is None or fresh_plan[0] != marker or current_head(repo) != latest:
                raise RuntimeError("verified risk changed or main moved again; incident write withheld")
            body += f"\n\nRisk identity rechecked on current main `{latest}`."
        if existing is None:
            gh(f"repos/{repo}/issues", "POST", {"title": TITLE, "body": body})
        else:
            gh(f"repos/{repo}/issues/{existing['number']}", "PATCH", {"body": body})
    elif existing:
        # Never close based on a stale main snapshot, a missing baseline or an
        # unmeasured area. Closing only refers to this tracked-file incident.
        if report["baseline"] and current_head(repo) == report["head"]:
            gh(f"repos/{repo}/issues/{existing['number']}", "PATCH",
               {"state": "closed", "state_reason": "completed"})


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--sync-incident", action="store_true")
    args = parser.parse_args()
    if args.sync_incident and not args.verify:
        parser.error("incident synchronization requires independent observation")
    report = observe(args.repository, args.sha)
    if args.verify:
        if json.loads(args.verify.read_text(encoding="utf-8")) != report:
            raise ValueError("independent observation does not match exact snapshot")
    args.output.write_text(json.dumps(report, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
    print(f"Git capacity: {report['status']}; {report['tracked_blobs']} blobs; "
          f"{len(report['findings'])} findings; no production repair performed")
    if args.sync_incident:
        sync_incident(args.repository, report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
