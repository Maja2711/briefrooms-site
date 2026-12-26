#!/usr/bin/env python3
"""Check successful publisher runs independently from editorial article timestamps.

Uses GitHub Actions API, not an editable heartbeat committed by the watchdog itself.
A run is successful only when the publisher's production verification job passed.
"""
from __future__ import annotations
import argparse
import json
import os
from datetime import datetime, timezone
from urllib.request import Request, urlopen

WORKFLOW = "publish-news.yml"
PRODUCTION_EVENTS = {"schedule", "workflow_dispatch", "push"}
FAILURES = {"failure", "timed_out", "cancelled", "action_required", "startup_failure"}
ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}


def production_runs(runs: list[dict]) -> list[dict]:
    return [r for r in runs if r.get("head_branch") == "main" and r.get("event") in PRODUCTION_EVENTS]


def failure_streak(runs: list[dict]) -> list[dict]:
    """Count distinct completed production failures since the last success."""
    failures, seen = [], set()
    for r in sorted(production_runs(runs), key=lambda x: x.get("updated_at", ""), reverse=True):
        if r.get("status") != "completed":
            continue
        if r.get("conclusion") == "success":
            break
        if r.get("conclusion") in FAILURES and r.get("id") not in seen:
            failures.append(r)
            seen.add(r.get("id"))
    return failures


def failed_stage(jobs: list[dict]) -> str:
    """Read allowlisted phase names, never logs or arbitrary upstream text."""
    phases = {
        "Install dependencies": "dependencies",
        "Install offline EN to PL translation model": "localization_setup",
        "Validate canonical news pipeline": "validation",
        "Build fresh PL and EN news data and pages": "build",
        "Commit one atomic news publication": "publication_commit",
        "Verify production data, static pages and runtime": "production_verification",
    }
    for job in jobs:
        if job.get("name") == "publish":
            for step in job.get("steps", []):
                if step.get("conclusion") in FAILURES and step.get("name") in phases:
                    return phases[step["name"]]
    return "unknown"


def assess_runs(runs: list[dict], now: datetime, max_age_minutes: int = 90) -> dict:
    eligible = production_runs(runs)
    successful = [r for r in eligible if r.get("conclusion") == "success"
                  and r.get("status") == "completed"
                  and r.get("event") in ("schedule", "workflow_dispatch", "push")
                  and r.get("run_started_at") and r.get("updated_at")]
    successful.sort(key=lambda r: r["updated_at"], reverse=True)
    latest = successful[0] if successful else None
    age = None
    if latest:
        completed = datetime.fromisoformat(latest["updated_at"].replace("Z", "+00:00"))
        age = max(0, (now - completed).total_seconds() / 60)
    failures = failure_streak(runs)
    latest_failure = failures[0] if failures else None
    unresolved_failure = bool(latest_failure)
    return {
        "status": "healthy" if age is not None and age <= max_age_minutes and not unresolved_failure else "failed",
        "age_minutes": age,
        "checked_at": now.isoformat(),
        "consecutive_failures": len(failures),
        "failed_run_id": latest_failure.get("id") if latest_failure else None,
        "failed_run_attempt": latest_failure.get("run_attempt") if latest_failure else None,
        "last_successful_run_attempt": latest.get("run_attempt") if latest else None,
        "escalation": "engineering_review" if len(failures) >= 2 else "recovery",
        "last_successful_cycle_at": latest["updated_at"] if latest else None,
        "last_successful_run_url": latest.get("html_url") if latest else None,
        "last_successful_run_id": latest.get("id") if latest else None,
        "reasons": (["successful_cycle_missing_or_stale"] if age is None or age > max_age_minutes else []) +
                   (["publisher_failed_without_later_success"] if unresolved_failure else []),
        "failed_run_url": latest_failure.get("html_url") if unresolved_failure else None,
    }


def verify_production(base_url: str = "https://briefrooms.com", expected_run_id: int | None = None,
                      expected_attempt: int | None = None) -> list[str]:
    """Compare PL/EN production feeds and page markers with the production status."""
    try:
        def get(path: str) -> bytes:
            req = Request(f"{base_url}/{path}?cycle_sla=1",
                          headers={"User-Agent": "BriefRooms-news-watchdog", "Cache-Control": "no-cache"})
            with urlopen(req, timeout=15) as response:
                return response.read()
        status = json.loads(get("data/news/status.json"))
        marker = status.get("marker") if isinstance(status, dict) else None
        if not isinstance(marker, str) or not marker:
            return ["production_marker_missing"]
        reasons = []
        if expected_run_id is not None and not marker.startswith(f"live-news-{expected_run_id}-"):
            reasons.append("production_not_at_last_successful_cycle")
        elif expected_run_id is not None and expected_attempt is not None and marker != f"live-news-{expected_run_id}-{expected_attempt}":
            reasons.append("production_not_at_last_successful_attempt")
        for lang, page in (("pl", "pl/aktualnosci.html"), ("en", "en/news.html")):
            feed = json.loads(get(f"data/news/{lang}.json"))
            if not isinstance(feed, dict):
                reasons.append(f"production_feed_invalid:{lang}")
                continue
            if feed.get("marker") != marker:
                reasons.append(f"production_feed_marker_mismatch:{lang}")
            # Legitimate editorial underfill remains allowed. A genuinely empty
            # homepage is observable, never repaired by extending story age.
            if not isinstance(feed.get("home"), list) or not isinstance(feed.get("home_reserve"), list):
                reasons.append(f"production_home_invalid:{lang}")
            elif feed.get("home") == [] and feed.get("home_reserve") == []:
                reasons.append(f"production_home_empty:{lang}")
            html = get(page).decode("utf-8", "replace")
            if f'name="briefrooms-live-news-marker" content="{marker}"' not in html:
                reasons.append(f"production_page_marker_mismatch:{lang}")
            home = get(f"{lang}/index.html").decode("utf-8", "replace")
            if f'name="briefrooms-live-news-marker" content="{marker}"' not in home:
                reasons.append(f"production_home_marker_mismatch:{lang}")
        return reasons
    except (OSError, ValueError, KeyError) as exc:
        return [f"production_verification_failed:{type(exc).__name__}"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "Maja2711/briefrooms-site"))
    parser.add_argument("--max-age-minutes", type=int, default=90)
    parser.add_argument("--output", default="/tmp/news-publication-sla.json")
    args = parser.parse_args()
    request = Request(
        f"https://api.github.com/repos/{args.repo}/actions/workflows/{WORKFLOW}/runs?branch=main&per_page=50",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "BriefRooms-news-watchdog",
                 **({"Authorization": f"Bearer {os.environ['GH_TOKEN']}"} if os.environ.get("GH_TOKEN") else {})},
    )
    with urlopen(request, timeout=20) as response:
        runs = json.load(response)["workflow_runs"]
    report = assess_runs(runs, datetime.now(timezone.utc), args.max_age_minutes)
    active = any(r.get("status") in ACTIVE for r in production_runs(runs))
    report["publisher_active"] = active
    production_reasons = verify_production(
        expected_run_id=None if active else report["last_successful_run_id"],
        expected_attempt=None if active else report["last_successful_run_attempt"],
    )
    if report["failed_run_id"] is not None:
        try:
            jobs_request = Request(
                f"https://api.github.com/repos/{args.repo}/actions/runs/{report['failed_run_id']}/jobs?per_page=100",
                headers=dict(request.header_items()),
            )
            with urlopen(jobs_request, timeout=20) as response:
                report["failed_stage"] = failed_stage(json.load(response)["jobs"])
        except (OSError, ValueError, KeyError):
            report["failed_stage"] = "unknown"
    if production_reasons:
        report["status"] = "failed"
        report["reasons"].extend(production_reasons)
    with open(args.output, "w", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
    print(json.dumps(report))
    return int(report["status"] == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
