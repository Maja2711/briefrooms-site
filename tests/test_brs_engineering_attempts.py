import concurrent.futures
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from brs_engineering_checkpoint import attempt_history, finish_attempt, reserve_attempt


class AttemptsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "engineering.db"

    def reserve(self, **kw):
        spec = dict(
            component="CT-01",
            version="a" * 64,
            failure="b" * 64,
            inputs="c" * 64,
            method="source-first-v1",
            now=1000,
        )
        spec.update(kw)
        return reserve_attempt(self.db, **spec)

    def finish(self, attempt, **kw):
        spec = dict(
            outcome="FAILED",
            evidence="d" * 64,
            next_step="alternative-tool",
            now=1010,
        )
        spec.update(kw)
        return finish_attempt(self.db, attempt, **spec)

    def test_restart_blocks_identical_failed_method(self):
        attempt = self.reserve()
        self.finish(attempt)
        self.assertFalse(self.reserve(now=1020)["allowed"])
        self.assertEqual(len(attempt_history(self.db, attempt["problem"])), 1)

    def test_changed_conditions_or_method_allowed_but_budget_shared(self):
        attempt = self.reserve(max_attempts=2)
        self.finish(attempt)
        second = self.reserve(inputs="e" * 64, now=1020)
        self.assertTrue(second["allowed"])
        self.finish(second, now=1030)
        self.assertEqual(self.reserve(method="different", now=1040)["reason"], "budget_exhausted")

    def test_new_component_version_or_failure_has_own_identity(self):
        attempt = self.reserve()
        self.finish(attempt)
        other_version = self.reserve(version="e" * 64)
        other_failure = self.reserve(failure="f" * 64)
        self.assertNotEqual(attempt["problem"], other_version["problem"])
        self.assertTrue(other_version["allowed"] and other_failure["allowed"])

    def test_expired_unknown_effect_blocks_replay_and_stale_finish(self):
        attempt = self.reserve(lease_seconds=10)
        self.assertFalse(self.reserve(now=1011)["allowed"])
        with self.assertRaises(ValueError):
            self.finish(attempt, now=1011)

    def test_transient_retry_bounded_and_backoff(self):
        attempt = self.reserve()
        self.finish(attempt, outcome="RETRYABLE", transient=True, retry_after=1070)
        self.assertFalse(self.reserve(now=1069)["allowed"])
        second = self.reserve(now=1070)
        self.assertTrue(second["allowed"])
        self.finish(second, outcome="RETRYABLE", transient=True, retry_after=1140, now=1080)
        self.assertFalse(self.reserve(now=1140)["allowed"])

    def test_fenced_concurrent_writers(self):
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            rows = list(pool.map(lambda _: self.reserve(), range(2)))
        self.assertEqual(sum(r["allowed"] for r in rows), 1)

    def test_idempotent_finish_and_conflicting_writer(self):
        attempt = self.reserve()
        self.assertTrue(self.finish(attempt))
        self.assertFalse(self.finish(attempt))
        with self.assertRaises(ValueError):
            self.finish(dict(attempt, token="other"))
        with self.assertRaises(ValueError):
            self.finish(attempt, outcome="PARTIAL")

    def test_no_builder_asserted_success_or_ci_only_closure(self):
        attempt = self.reserve()
        with self.assertRaises(ValueError):
            self.finish(attempt, outcome="SUCCESS_PROVEN")
        self.finish(
            attempt,
            outcome="PARTIAL",
            candidate_sha="a" * 40,
            next_step="independent-runtime-verification",
        )
        self.assertEqual(attempt_history(self.db, attempt["problem"])[0]["outcome"], "PARTIAL")

    def test_no_op_is_not_replayed_as_progress(self):
        attempt = self.reserve()
        self.finish(attempt, outcome="NO_OP")
        self.assertFalse(self.reserve(now=1020)["allowed"])

    def test_deadline_and_clock_regression(self):
        attempt = self.reserve(budget_seconds=20)
        self.finish(attempt)
        self.assertEqual(self.reserve(method="other", now=1020)["reason"], "budget_exhausted")
        self.assertEqual(self.reserve(method="other", now=999)["reason"], "clock_regressed")

    def test_reject_raw_evidence_and_unbounded_retry(self):
        with self.assertRaises(ValueError):
            self.reserve(failure="Bearer secret")
        attempt = self.reserve()
        for extra in (
            {"evidence": "token=secret"},
            {"outcome": "RETRYABLE"},
            {"outcome": "RETRYABLE", "transient": True, "retry_after": 1011},
            {"retry_after": {"secret": "value"}},
        ):
            with self.assertRaises(ValueError):
                self.finish(attempt, **extra)


if __name__ == "__main__":
    unittest.main()
