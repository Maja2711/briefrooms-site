#!/usr/bin/env python3
"""Split the existing unittest discovery suite, never omit a discovered test."""
import argparse
import hashlib
import json
import sys
import unittest
from pathlib import Path


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def partition(suite, count):
    if count < 1:
        raise ValueError("invalid shard count")
    tests = list(flatten(suite))
    ids = [test.id() for test in tests]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("empty or duplicated test inventory")
    groups = {}
    for test in tests:
        groups.setdefault(test.__class__.__module__, []).append(test)
    if len(groups) < count:
        raise ValueError("not enough test modules for nonempty shards")
    shards = [[] for _ in range(count)]
    # Keep module and class fixtures together. Stable assignment for all runners.
    for index, key in enumerate(sorted(groups)):
        shards[index % count].extend(groups[key])
    return ids, shards


def inventory_hash(ids):
    return hashlib.sha256(json.dumps(sorted(ids), separators=(",", ":")).encode()).hexdigest()


def verify_manifests(manifests, count):
    if len(manifests) != count or {m["index"] for m in manifests} != set(range(count)):
        raise ValueError("missing or duplicate shard manifest")
    first = manifests[0]
    all_ids = []
    for m in manifests:
        for key in ("inventory_hash", "inventory_count", "fixture_sha", "checkout_sha"):
            if m[key] != first[key]:
                raise ValueError(f"shards disagree on {key}")
        if m["count"] != count or not m["test_ids"] or not m["passed"]:
            raise ValueError("incomplete shard")
        all_ids.extend(m["test_ids"])
    if len(all_ids) != first["inventory_count"] or len(set(all_ids)) != len(all_ids):
        raise ValueError("missing or duplicated tests")
    if inventory_hash(all_ids) != first["inventory_hash"]:
        raise ValueError("shard union differs from discovery inventory")
    return len(all_ids)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--count", type=int, required=True)
    p.add_argument("--index", type=int)
    p.add_argument("--fixture-sha")
    p.add_argument("--checkout-sha")
    p.add_argument("--manifest", type=Path)
    p.add_argument("--verify-dir", type=Path)
    args = p.parse_args()
    if args.verify_dir is not None:
        paths = sorted(args.verify_dir.rglob("stock-ci-shard-*.json"))
        count = verify_manifests([json.loads(path.read_text()) for path in paths], args.count)
        print(f"All {count} discovered tests passed across {args.count} shards.")
        return 0
    if (args.index is None or not 0 <= args.index < args.count
            or not args.fixture_sha or not args.checkout_sha or args.manifest is None):
        p.error("shard index, fixture/checkout SHA and manifest required")
    loader = unittest.TestLoader()
    discovered = loader.discover("tests", pattern="test_stock_trading*.py")
    if loader.errors:
        print("\n".join(loader.errors), file=sys.stderr)
        return 1
    ids, shards = partition(discovered, args.count)
    selected = shards[args.index]
    selected_ids = [test.id() for test in selected]
    print(f"Shard {args.index}: {len(selected_ids)}/{len(ids)} tests; "
          f"modules={sorted({test.__class__.__module__ for test in selected})}", flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(selected))
    passed = result.wasSuccessful() and result.testsRun == len(selected_ids)
    args.manifest.write_text(json.dumps({
        "index": args.index, "count": args.count,
        "fixture_sha": args.fixture_sha, "checkout_sha": args.checkout_sha,
        "inventory_hash": inventory_hash(ids), "inventory_count": len(ids),
        "test_ids": selected_ids, "passed": passed,
    }, indent=2) + "\n")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
