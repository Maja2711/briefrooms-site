import unittest
from scripts.wes_blocker_watchdog import diagnostic_classes


class DiagnosticClassesTests(unittest.TestCase):
    def classify(self, **kw):
        args = dict(item_present=True, quote_fresh=True, authorization_active=False,
                    pending=False, executed=False, reasons=[])
        args.update(kw)
        return diagnostic_classes(**args)

    def test_valid_flat_is_not_failure_or_foregone_profit(self):
        labels = self.classify()
        self.assertIn('VALID_FLAT', labels)
        self.assertFalse(any(x.endswith('_FAILURE') for x in labels))
        self.assertIn('RESEARCH_REQUIRED_ECONOMIC_EFFECT_UNKNOWN', labels)

    def test_source_authorization_and_execution_separate(self):
        self.assertIn('SOURCE_FAILURE', self.classify(quote_fresh=False))
        self.assertIn('AUTHORIZATION_FAILURE', self.classify(pending=True))
        self.assertIn('EXECUTION_EVIDENCE_FAILURE', self.classify(pending=True,
            authorization_active=True, reasons=['EXECUTION_EVIDENCE_MISSING_EPE_MUST_REMAIN_ENFORCED']))
        self.assertNotIn('VALID_FLAT', self.classify(pending=True))

    def test_exposure_is_observation_not_profit(self):
        labels = self.classify(executed=True)
        self.assertEqual(labels, ['ACTUAL_EXPOSURE_OBSERVED'])


if __name__ == '__main__':
    unittest.main()
