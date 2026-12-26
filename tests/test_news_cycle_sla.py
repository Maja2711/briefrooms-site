from __future__ import annotations
import unittest
import json
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from scripts.validate_news_cycle_sla import assess_runs, verify_production, failed_stage

NOW = datetime(2026, 10, 20, 8, tzinfo=timezone.utc)


def run(minutes_ago, conclusion="success", event="schedule", branch="main"):
    timestamp = (NOW - timedelta(minutes=minutes_ago)).isoformat()
    return {"id": minutes_ago, "head_branch": branch, "status": "completed", "conclusion": conclusion, "event": event,
            "run_started_at": timestamp, "updated_at": timestamp,
            "html_url": "https://github.com/example/actions/runs/1"}


class NewsCycleSlaTests(unittest.TestCase):
    def test_night_without_new_articles_is_healthy_after_successful_cycle(self):
        self.assertEqual("healthy", assess_runs([run(15)], NOW)["status"])

    def test_missing_cycle_over_90_minutes_fails(self):
        result = assess_runs([run(91)], NOW)
        self.assertEqual("failed", result["status"])
        self.assertIn("successful_cycle_missing_or_stale", result["reasons"])

    def test_failure_after_last_success_is_incident(self):
        result = assess_runs([run(40), run(10, "failure")], NOW)
        self.assertEqual("failed", result["status"])
        self.assertIn("publisher_failed_without_later_success", result["reasons"])

    def test_production_feed_mismatch_fails(self):
        class Response:
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.data
        def fake_open(request, timeout=15):
            url = request.full_url
            if 'status.json' in url: return Response(json.dumps({'marker': 'expected'}).encode())
            if 'pl.json' in url: return Response(json.dumps({'marker': 'wrong', 'home': [{}], 'home_reserve': []}).encode())
            if 'en.json' in url: return Response(json.dumps({'marker': 'expected', 'home': [{}], 'home_reserve': []}).encode())
            return Response(b'<meta name="briefrooms-live-news-marker" content="expected">')
        with patch('scripts.validate_news_cycle_sla.urlopen', side_effect=fake_open):
            self.assertIn('production_feed_marker_mismatch:pl', verify_production())

    def test_production_marker_must_match_successful_run(self):
        class Response:
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.data
        def fake_open(request, timeout=15):
            url = request.full_url
            if 'status.json' in url: return Response(json.dumps({'marker': 'live-news-111-1'}).encode())
            if '.json' in url: return Response(json.dumps({'marker': 'live-news-111-1'}).encode())
            return Response(b'<meta name="briefrooms-live-news-marker" content="live-news-111-1">')
        with patch('scripts.validate_news_cycle_sla.urlopen', side_effect=fake_open):
            self.assertIn('production_not_at_last_successful_cycle', verify_production(expected_run_id=222))

    def test_new_success_resolves_prior_failure(self):
        self.assertEqual("healthy", assess_runs([run(10), run(40, "failure")], NOW)["status"])

    def test_pr_success_and_feature_dispatch_do_not_hide_production_failure(self):
        response = assess_runs([run(60), run(30, "failure"), run(10, event="pull_request"),
                                run(5, event="workflow_dispatch", branch="feature")], NOW)
        self.assertEqual("failed", response["status"])
        self.assertEqual(30, response["failed_run_id"])

    def test_repeated_distinct_failures_escalate_and_success_resets(self):
        failed = run(10, "failure")
        runs = [run(80), run(40, "timed_out"), failed, failed]
        result = assess_runs(runs, NOW)
        self.assertEqual(2, result["consecutive_failures"])
        self.assertEqual("engineering_review", result["escalation"])
        self.assertEqual(0, assess_runs(runs + [run(1)], NOW)["consecutive_failures"])

    def test_failed_phase_is_allowlisted(self):
        self.assertEqual("build", failed_stage([{"name": "publish", "steps": [
            {"name": "Build fresh PL and EN news data and pages", "conclusion": "failure"}]}]))
        self.assertEqual("unknown", failed_stage([{"name": "publish", "steps": [
            {"name": "arbitrary unsafe text", "conclusion": "failure"}]}]))

    def test_empty_home_and_stale_homepage_marker_detected(self):
        class Response:
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.data
        def fake_open(request, timeout=15):
            url = request.full_url
            if "status.json" in url:
                return Response(b'{"marker":"live-news-111-1"}')
            if ".json" in url:
                return Response(b'{"marker":"live-news-111-1","home":[],"home_reserve":[]}')
            if "/pl/index.html" in url:
                return Response(b'<meta name="briefrooms-live-news-marker" content="old">')
            return Response(b'<meta name="briefrooms-live-news-marker" content="live-news-111-1">')
        with patch("scripts.validate_news_cycle_sla.urlopen", side_effect=fake_open):
            reasons = verify_production(expected_run_id=111, expected_attempt=2)
        self.assertIn("production_home_empty:pl", reasons)
        self.assertIn("production_home_marker_mismatch:pl", reasons)
        self.assertIn("production_not_at_last_successful_attempt", reasons)

    def test_partial_or_malformed_home_is_not_verified(self):
        class Response:
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.data
        for invalid in ({}, {"home": None, "home_reserve": []}, {"home": [], "home_reserve": "bad"}):
            def fake_open(request, timeout=15):
                if ".json" in request.full_url:
                    return Response(json.dumps({"marker": "expected", **invalid}).encode())
                return Response(b'<meta name="briefrooms-live-news-marker" content="expected">')
            with patch("scripts.validate_news_cycle_sla.urlopen", side_effect=fake_open):
                self.assertIn("production_home_invalid:pl", verify_production())


if __name__ == "__main__":
    unittest.main()
