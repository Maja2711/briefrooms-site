import unittest
from scripts.brs_engineering_gate import blockers

class GateTests(unittest.TestCase):
    def record(self):
        sha = "a"*40
        return dict(candidate_sha=sha, builder="builder", unresolved_blockers=[],
                    **{role: dict(identity=role, sha=sha, passed=True, reference="test-ref")
                       for role in ("tester", "audit", "architect")})
    def test_valid_structure(self):
        self.assertEqual(blockers(self.record()), [])
    def test_stale(self):
        r = self.record()
        r["audit"]["sha"] = "b"*40
        self.assertTrue(blockers(r))
    def test_self_review(self):
        r = self.record()
        r["audit"]["identity"] = "builder"
        self.assertTrue(blockers(r))
    def test_missing(self):
        self.assertTrue(blockers({}))
    def test_unresolved(self):
        r = self.record()
        r["unresolved_blockers"] = ["regression"]
        self.assertTrue(blockers(r))

    def test_all_identity_pairs_normalized(self):
        roles = ("builder", "tester", "audit", "architect")
        for i, first in enumerate(roles):
            for second in roles[i + 1:]:
                with self.subTest(first=first, second=second):
                    r = self.record()
                    r[second]["identity"] = "  " + first.upper() + "\t"
                    self.assertIn("missing independent " + second, blockers(r))

    def test_blank_and_non_string_identity(self):
        for role in ("tester", "audit", "architect"):
            for identity in ("  ", None, 123):
                with self.subTest(role=role, identity=identity):
                    r = self.record()
                    r[role]["identity"] = identity
                    self.assertIn("missing independent " + role, blockers(r))

    def test_distinct_normalized_identities(self):
        r = self.record()
        r["builder"] = " BUILDER "
        for role in ("tester", "audit", "architect"):
            r[role]["identity"] = " " + role.upper() + " "
        self.assertEqual(blockers(r), [])
