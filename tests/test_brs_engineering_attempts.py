import concurrent.futures
import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from brs_engineering_checkpoint import reserve_attempt, finish_attempt, attempt_history


class AttemptsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'engineering.db'

    def reserve(self, **kw):
        spec = dict(component='CT-01', version='a'*64, failure='b'*64,
                    inputs='c'*64, method='source-first-v1', now=1000)
        spec.update(kw)
        return reserve_attempt(self.db, **spec)

    def finish(self, a, **kw):
        spec = dict(outcome='FAILED', evidence='d'*64, next_step='alternative-tool', now=1010)
        spec.update(kw)
        return finish_attempt(self.db, a, **spec)

    def test_restart_blocks_identical_failed_method(self):
        a = self.reserve()
        self.finish(a)
        self.assertFalse(self.reserve(now=1020)['allowed'])
        self.assertEqual(len(attempt_history(self.db, a['problem'])), 1)

    def test_changed_conditions_or_method_allowed_but_budget_shared(self):
        a = self.reserve(max_attempts=2)
        self.finish(a)
        b = self.reserve(inputs='e'*64, now=1020)
        self.assertTrue(b['allowed'])
        self.finish(b, now=1030)
        self.assertEqual(self.reserve(method='different', now=1040)['reason'], 'budget_exhausted')

    def test_new_component_version_or_failure_has_own_identity(self):
        a = self.reserve()
        self.finish(a)
        b = self.reserve(version='e'*64)
        c = self.reserve(failure='f'*64)
        self.assertNotEqual(a['problem'], b['problem'])
        self.assertTrue(b['allowed'] and c['allowed'])

    def test_expired_unknown_effect_blocks_replay_and_stale_finish(self):
        a = self.reserve(lease_seconds=10)
        self.assertFalse(self.reserve(now=1011)['allowed'])
        with self.assertRaises(ValueError):
            self.finish(a, now=1011)

    def test_transient_retry_bounded_and_backoff(self):
        a = self.reserve()
        self.finish(a, outcome='RETRYABLE', transient=True, retry_after=1070)
        self.assertFalse(self.reserve(now=1069)['allowed'])
        b = self.reserve(now=1070)
        self.assertTrue(b['allowed'])
        self.finish(b, outcome='RETRYABLE', transient=True, retry_after=1140, now=1080)
        self.assertFalse(self.reserve(now=1140)['allowed'])

    def test_fenced_concurrent_writers(self):
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            rows = list(pool.map(lambda _: self.reserve(), range(2)))
        self.assertEqual(sum(r['allowed'] for r in rows), 1)

    def test_idempotent_finish_and_conflicting_writer(self):
        a = self.reserve()
        self.assertTrue(self.finish(a))
        self.assertFalse(self.finish(a))
        with self.assertRaises(ValueError):
            self.finish(dict(a, token='other'))
        with self.assertRaises(ValueError):
            self.finish(a, outcome='PARTIAL')

    def test_no_builder_asserted_success_or_ci_only_closure(self):
        a = self.reserve()
        with self.assertRaises(ValueError):
            self.finish(a, outcome='SUCCESS_PROVEN')
        self.finish(a, outcome='PARTIAL', candidate_sha='a'*40, next_step='independent-runtime-verification')
        self.assertEqual(attempt_history(self.db, a['problem'])[0]['outcome'], 'PARTIAL')

    def test_no_op_is_not_replayed_as_progress(self):
        a = self.reserve()
        self.finish(a, outcome='NO_OP')
        self.assertFalse(self.reserve(now=1020)['allowed'])

    def test_deadline_and_clock_regression(self):
        a = self.reserve(budget_seconds=20)
        self.finish(a)
        self.assertEqual(self.reserve(method='other', now=1020)['reason'], 'budget_exhausted')
        self.assertEqual(self.reserve(method='other', now=999)['reason'], 'clock_regressed')

    def test_reject_raw_evidence_and_unbounded_retry(self):
        with self.assertRaises(ValueError):
            self.reserve(failure='Bearer secret')
        a = self.reserve()
        for extra in ({'evidence':'token=secret'}, {'outcome':'RETRYABLE'},
                      {'outcome':'RETRYABLE','transient':True,'retry_after':1011},
                      {'retry_after':{'secret':'value'}}):
            with self.assertRaises(ValueError):
                self.finish(a, **extra)


if __name__ == '__main__':
    unittest.main()
