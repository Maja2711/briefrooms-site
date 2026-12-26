#!/usr/bin/env python3
"""Create one actionable GitHub issue per ongoing news publication incident."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path

TITLE = "[NEWS SLA] Publication stale or production mismatch"


def fingerprint(report: dict) -> str:
    fields = [report.get("reasons"), report.get("failed_run_id"), report.get("failed_run_attempt"),
              report.get("consecutive_failures"), report.get("failed_stage")]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def issue_body(report: dict, repository: str, run_id: str) -> str:
    reasons = report.get("reasons") or ["health validation failed before report completion"]
    details = "\n".join("- " + str(reason) for reason in reasons)
    return (
        "Automated publication SLA incident.\n\n"
        f"Checked at: {report.get('checked_at', 'unknown')} UTC\n"
        f"Publication age: {report.get('age_minutes', 'unknown')} minutes (limit: 90)\n"
        f"Marker: {report.get('marker', 'unknown')}\n"
        f"Health: {report.get('status', 'failed')}\n"
        f"Failed publisher: {report.get('failed_run_url') or 'unknown'}\n"
        f"Failed phase: {report.get('failed_stage', 'unknown')}\n"
        f"Consecutive failed production runs: {report.get('consecutive_failures', 0)}\n"
        f"Escalation: {report.get('escalation', 'recovery')}\n"
        f"Reasons:\n{details}\n\n"
        f"Workflow: https://github.com/{repository}/actions/runs/{run_id}\n"
        f"<!-- news-incident:{fingerprint(report)} -->\n"
        + ("Repeated failure: engineering agent/owner must inspect the failed phase, reproduce and verify a scoped repair PR. Do not broaden repair permissions.\n"
           if report.get("escalation") == "engineering_review" else "")
    )


def gh(*args: str) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True, check=True)
    return result.stdout


def notify(report: dict, repository: str, run_id: str) -> str:
    issues = json.loads(gh("issue", "list", "--repo", repository, "--state", "open",
                           "--limit", "100", "--json", "number,title,body"))
    existing = next((issue for issue in issues if issue["title"] == TITLE), None)
    body = issue_body(report, repository, run_id)
    if existing:
        if f"<!-- news-incident:{fingerprint(report)} -->" in existing.get("body", ""):
            return "unchanged"
        gh("issue", "comment", str(existing["number"]), "--repo", repository, "--body", body)
        gh("issue", "edit", str(existing["number"]), "--repo", repository, "--body", body)
        return "updated"
    gh("issue", "create", "--repo", repository, "--title", TITLE, "--body", body)
    return "created"


def resolve(report: dict, repository: str, run_id: str) -> str:
    if report.get("status") != "healthy" or report.get("reasons") or not report.get("last_successful_run_id"):
        raise ValueError("Resolution requires verified successful production")
    if report.get("publisher_active"):
        return "verification_pending"
    issues = json.loads(gh("issue", "list", "--repo", repository, "--state", "open",
                           "--limit", "100", "--json", "number,title"))
    for issue in issues:
        if issue["title"] == TITLE:
            gh("issue", "close", str(issue["number"]), "--repo", repository, "--comment",
               f"Verified production cycle: {report.get('last_successful_run_url')}. Watchdog run {run_id}.")
            return "resolved"
    return "no_open_incident"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--resolve", action="store_true")
    args = parser.parse_args()
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = {"status": "failed", "reasons": ["health_check_failed_without_valid_report"]}
    if args.resolve:
        print(resolve(report, os.environ["GH_REPO"], os.environ["GITHUB_RUN_ID"]))
        return
    if report.get("status") != "failed":
        raise SystemExit("Refusing to open incident without failed health status")
    print(notify(report, os.environ["GH_REPO"], os.environ["GITHUB_RUN_ID"]))


if __name__ == "__main__":
    main()
