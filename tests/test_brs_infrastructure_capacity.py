import unittest
from unittest.mock import patch
from scripts import brs_infrastructure_capacity as cap

SHA = "a" * 40
OTHER = "b" * 40
REPO = "Maja2711/briefrooms-site"


class CapacityTests(unittest.TestCase):
    def test_exact_thresholds(self):
        for p, expected in [(59, "ok"), (60, "watch"), (75, "warning"),
                            (85, "repair"), (95, "critical"), (100, "critical")]:
            with self.subTest(p=p):
                self.assertEqual(cap.level(cap.LIMIT * p // 100), expected)

    def test_real_incident(self):
        row = cap.evaluate({"history.json": 104850931}, [])[0]
        self.assertEqual(row["remaining_bytes"], 6669)
        self.assertEqual(row["severity"], "critical")
        self.assertIsNone(row["estimated_hours_to_limit"])

    def test_forecast_upgrades(self):
        row = cap.evaluate({"x": cap.LIMIT // 2}, [({"x": 0}, 24)])[0]
        self.assertEqual(row["severity"], "repair")
        self.assertEqual(row["estimated_hours_to_limit"], 24)

    def test_conservative_fastest_recent_growth(self):
        current = {"x": cap.LIMIT // 2}
        row = cap.evaluate(current, [({"x": cap.LIMIT // 4}, 24), ({"x": 0}, 168)])[0]
        self.assertEqual(row["estimated_hours_to_limit"], 48)
        self.assertEqual(row["severity"], "warning")

    def test_shrink_no_forecast(self):
        self.assertEqual(cap.evaluate({"x": 30}, [({"x": 60}, 24)]), [])

    def test_missing_path_unknown(self):
        rows = cap.evaluate({"new": cap.LIMIT * 80 // 100}, [({"old": 1}, 24)])
        self.assertIsNone(rows[0]["estimated_hours_to_limit"])

    def test_tree_valid(self):
        self.assertEqual(cap.parse_tree({"sha": SHA, "truncated": False, "tree": [
            {"type": "tree", "path": "dir"}, {"type": "blob", "path": "dir/x", "size": 0},
            {"type": "commit", "path": "submodule"}]}, SHA), {"dir/x": 0})

    def test_truncated_tree_not_healthy(self):
        with self.assertRaises(ValueError):
            cap.parse_tree({"sha": SHA, "truncated": True, "tree": []}, SHA)

    def test_wrong_sha(self):
        with self.assertRaises(ValueError):
            cap.parse_tree({"sha": OTHER, "truncated": False, "tree": []}, SHA)

    def test_missing_size(self):
        with self.assertRaises(ValueError):
            cap.parse_tree({"sha": SHA, "truncated": False, "tree": [
                {"type": "blob", "path": "x"}]}, SHA)

    def test_duplicate_path(self):
        with self.assertRaises(ValueError):
            cap.parse_tree({"sha": SHA, "truncated": False, "tree": [
                {"type": "blob", "path": "x", "size": 1},
                {"type": "blob", "path": "x", "size": 2}]}, SHA)

    def report(self, size, baseline=True):
        return {"head": SHA, "baseline": [True] if baseline else [],
                "findings": cap.evaluate({"x.json": size}, [])}

    @patch.object(cap, "gh")
    @patch.object(cap, "open_incident", return_value=None)
    def test_create_incident(self, opened, api):
        with patch.object(cap, "current_head", return_value=SHA):
            cap.sync_incident(REPO, self.report(cap.LIMIT))
        self.assertEqual(api.call_count, 1)
        self.assertEqual(api.call_args.args[1], "POST")
        self.assertIn("No repair", api.call_args.args[2]["body"])

    @patch.object(cap, "gh")
    @patch.object(cap, "open_incident", return_value=None)
    @patch.object(cap, "current_head", return_value=OTHER)
    def test_stale_snapshot_cannot_create_incident_after_risk_cleared(self, head, opened, api):
        with patch.object(cap, "observe", return_value=self.report(0)):
            with self.assertRaises(RuntimeError):
                cap.sync_incident(REPO, self.report(cap.LIMIT))
        api.assert_not_called()

    @patch.object(cap, "gh")
    @patch.object(cap, "open_incident", return_value=None)
    @patch.object(cap, "current_head", return_value=OTHER)
    def test_busy_main_same_risk_rechecked(self, head, opened, api):
        with patch.object(cap, "observe", return_value=self.report(cap.LIMIT + 1)) as observe:
            cap.sync_incident(REPO, self.report(cap.LIMIT))
        observe.assert_called_once_with(REPO, OTHER)
        self.assertIn(OTHER, api.call_args.args[2]["body"])

    @patch.object(cap, "gh")
    @patch.object(cap, "open_incident", return_value=None)
    @patch.object(cap, "current_head", side_effect=[OTHER, "c" * 40])
    def test_repeated_main_movement_blocks_mutation(self, head, opened, api):
        with patch.object(cap, "observe", return_value=self.report(cap.LIMIT)):
            with self.assertRaises(RuntimeError):
                cap.sync_incident(REPO, self.report(cap.LIMIT))
        api.assert_not_called()

    @patch.object(cap, "gh")
    def test_same_capacity_risk_no_retry(self, api):
        report = self.report(cap.LIMIT)
        _, body = cap.incident_payload(report)
        with patch.object(cap, "open_incident", return_value={"number": 7, "body": body}):
            cap.sync_incident(REPO, self.report(cap.LIMIT+1))
        api.assert_not_called()

    @patch.object(cap, "gh")
    @patch.object(cap, "open_incident", return_value={"number": 7, "body": cap.MARKER})
    @patch.object(cap, "current_head", return_value=OTHER)
    def test_no_close_stale(self, head, opened, api):
        cap.sync_incident(REPO, self.report(0))
        api.assert_not_called()

    @patch.object(cap, "gh")
    @patch.object(cap, "open_incident", return_value={"number": 7, "body": cap.MARKER})
    @patch.object(cap, "current_head", return_value=SHA)
    def test_close_only_current_verified_clean(self, head, opened, api):
        cap.sync_incident(REPO, self.report(0, baseline=False))
        api.assert_not_called()
        cap.sync_incident(REPO, self.report(0))
        self.assertEqual(api.call_args.args[2]["state"], "closed")

    @patch.object(cap, "gh")
    def test_duplicate_incidents_blocked(self, api):
        api.return_value = [{"title": cap.TITLE, "number": 1}, {"title": cap.TITLE, "number": 2}]
        with self.assertRaises(ValueError):
            cap.open_incident(REPO)

    @patch.object(cap, "gh")
    def test_unrecognized_issue_blocked(self, api):
        api.return_value = [{"title": cap.TITLE, "number": 1, "body": "human"}]
        with self.assertRaises(ValueError):
            cap.open_incident(REPO)

    @patch.object(cap, "gh")
    def test_spoofed_marker_blocked(self, api):
        api.return_value = [{"title": cap.TITLE, "number": 1, "body": cap.MARKER,
                             "user": {"login": "not-the-bot"}}]
        with self.assertRaises(ValueError):
            cap.open_incident(REPO)

    @patch.object(cap, "snapshot")
    @patch.object(cap, "gh", return_value=[])
    def test_unknown_coverage(self, api, snapshot):
        from datetime import datetime, timezone
        snapshot.return_value = ({"a": 1}, datetime(2026, 12, 21, tzinfo=timezone.utc))
        report = cap.observe(REPO, SHA)
        self.assertEqual(report["coverage"]["growth"], "unknown")
        self.assertEqual(report["coverage"]["database"], "not_checked")
        self.assertEqual(report["repair_state"], "no_plan")


if __name__ == "__main__":
    unittest.main()
