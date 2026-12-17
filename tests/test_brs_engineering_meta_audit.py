import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from brs_engineering_meta_audit import audit


class AdvisoryTest(unittest.TestCase):
    def test_isolation(self):
        invoke = Mock(return_value=dict(verdict="FAIL", findings=["missing test"], justification="gap"))
        args = ("a"*40, "b"*40)
        for diff in (b"", b"x"*90001):
            with self.assertRaises(ValueError):
                audit(*args, diff, invoke)
        invoke.assert_not_called()
        result = audit(*args, b"change", invoke)
        self.assertTrue(result["advisory_only"])
        self.assertEqual(result["opinion"], "FAIL")
        self.assertEqual(invoke.call_args.args[0], "meta_rsi")
        invoke.return_value["verdict"] = "PASS"
        with self.assertRaises(ValueError):
            audit(*args, b"change", invoke)
