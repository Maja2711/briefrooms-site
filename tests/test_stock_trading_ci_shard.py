import unittest
from scripts.run_stock_trading_ci_shard import inventory_hash, partition, verify_manifests


def fake_case(module, name):
    return type(module, (unittest.TestCase,), {
        "__module__": module,
        name: lambda self: None,
    })(name)


class ShardContractTests(unittest.TestCase):
    def test_exact_disjoint_inventory_and_module_fixture_grouping(self):
        cases = [fake_case("alpha", "test_one"), fake_case("alpha", "test_two"),
                 fake_case("beta", "test_one"), fake_case("gamma", "test_one")]
        source = unittest.TestSuite([unittest.TestSuite(cases[:2]), *cases[2:]])
        ids, shards = partition(source, 2)
        self.assertEqual(set(ids), {t.id() for shard in shards for t in shard})
        self.assertEqual(len(ids), sum(len(shard) for shard in shards))
        sets = [{t.__class__.__module__ for t in shard} for shard in shards]
        self.assertFalse(sets[0] & sets[1])
        self.assertEqual(len(shards[0]), 3)

    def test_invalid_or_duplicate_inventory_fails_closed(self):
        case = fake_case("alpha", "test_one")
        for suite, count in [(unittest.TestSuite(), 1),
                             (unittest.TestSuite([case, case]), 1),
                             (unittest.TestSuite([case]), 2)]:
            with self.assertRaises(ValueError):
                partition(suite, count)

    def test_manifest_verifies_exact_union_and_rejects_bad_evidence(self):
        ids = ["alpha.A.test_one", "beta.B.test_one"]
        rows = [{"index": i, "count": 2, "inventory_hash": inventory_hash(ids),
                 "inventory_count": 2, "fixture_sha": "f", "checkout_sha": "h",
                 "test_ids": [test_id], "passed": True} for i, test_id in enumerate(ids)]
        self.assertEqual(verify_manifests(rows, 2), 2)
        for changed in (
            [rows[0]], [rows[0], rows[0]],
            [rows[0], dict(rows[1], fixture_sha="other")],
            [rows[0], dict(rows[1], test_ids=[ids[0]])],
            [rows[0], dict(rows[1], test_ids=["different"])],
            [rows[0], dict(rows[1], passed=False)],
        ):
            with self.assertRaises(ValueError):
                verify_manifests(changed, 2)
