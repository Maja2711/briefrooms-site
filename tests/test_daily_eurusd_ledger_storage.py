from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import daily_eurusd_decision_record as records
import daily_eurusd_production_ledger_storage as storage
import provenance_contract as provenance


def manifest(index):
    native = provenance.attach_native(
        {"direction": "FLAT", "score": 50, "evidence_note": "ż" * 250},
        artifact_id=f"native-verified-{index}", artifact_type="decision",
        engine_id="daily_eurusd", created_at=f"2026-12-01T12:{index:02d}:00Z",
        authority="decision", decision_id=f"native-verified-{index}",
    )
    payload = {"metadata": {"final_decision": native, "production_policy": {
        "version_id": "test-version", "policy_sha256": "a" * 64}}}
    # Storage test has no dependence on the unrelated strategy code checkout.
    # The actual provenance, ID and manifest hash validation still runs.
    with patch.object(records, "runtime_code_hash", return_value="b" * 64):
        return records.make_manifest(payload, snapshot_sha256="c" * 64)


def ledger(count):
    return {"schema_version": records.LEDGER_SCHEMA, "decisions": [manifest(i) for i in range(count)]}


class DailyLedgerStorageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.rel = "data/investments/eurusd_production_decisions.json"
        self.path = self.root / self.rel
        self.directory = self.path.with_name(self.path.stem + "_segments")
        self.cap = 9000
        limit = patch.object(storage, "SEGMENT_MAX_BYTES", self.cap)
        limit.start()
        self.addCleanup(limit.stop)

    def save(self, payload):
        records.save_ledger(self.path, payload, partitioned=True)

    def migrate(self):
        old = ledger(6)
        records.save_ledger(self.path, old, partitioned=False)
        raw = self.path.read_bytes()
        self.assertGreater(len(raw), self.cap)
        self.save(ledger(7))
        self.assertEqual(self.path.read_bytes(), raw)
        return old, raw

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, stderr=subprocess.STDOUT).decode().strip()

    def init_git(self):
        self.git("init", "-q")
        self.git("config", "user.name", "Storage regression")
        self.git("config", "user.email", "storage-test@example.invalid")
        self.git("config", "core.autocrlf", "false")

    def commit(self, msg):
        self.git("add", ".")
        self.git("commit", "-qm", msg)
        return self.git("rev-parse", "HEAD")

    def test_existing_large_base_is_frozen_and_new_decisions_rotate(self):
        old, raw = self.migrate()
        for count in range(8, 24):
            self.save(ledger(count))
        self.assertEqual(self.path.read_bytes(), raw)
        current = records.load_ledger(self.path)
        self.assertEqual(current, ledger(23))
        records.validate_ledger_transition(old, current)
        index = json.loads((self.directory / "index.json").read_bytes())
        self.assertGreater(len(index["segments"]), 1)
        self.assertEqual(index["base"]["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(index["base"]["count"], len(old["decisions"]))
        for segment in index["segments"]:
            self.assertLessEqual((self.directory / segment["name"]).stat().st_size, self.cap)
        before = records.ledger_snapshot(self.path)
        self.save(current)
        self.assertEqual(records.ledger_snapshot(self.path), before)

    def test_small_base_keeps_legacy_format_then_freezes(self):
        self.save(ledger(1))
        self.assertFalse(self.directory.exists())
        original = self.path.read_bytes()
        self.save(ledger(6))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(records.load_ledger(self.path), ledger(6))

    def test_large_initial_batch_segments_without_losing_rows(self):
        self.save(ledger(12))
        self.assertEqual(json.loads(self.path.read_bytes())["decisions"], [])
        self.assertEqual(records.load_ledger(self.path), ledger(12))

    def test_private_codec_remains_single_file_even_at_public_rotation_limit(self):
        records.save_ledger(self.path, ledger(12), partitioned=False)
        self.assertFalse(self.directory.exists())
        self.assertGreater(self.path.stat().st_size, self.cap)
        self.assertEqual(records.load_ledger(self.path), ledger(12))

    def test_tampering_missing_index_and_missing_shard_are_not_empty_history(self):
        self.migrate()
        index_path = self.directory / "index.json"
        index_raw = index_path.read_bytes()
        segment = self.directory / "000001.json"
        original = segment.read_bytes()
        segment.write_bytes(original + b" ")
        with self.assertRaisesRegex(ValueError, "hash, size or count"):
            records.load_ledger(self.path)
        segment.write_bytes(original)
        index_path.unlink()
        with self.assertRaisesRegex(ValueError, "without their hash index"):
            records.load_ledger(self.path)
        index_path.write_bytes(index_raw)
        segment.unlink()
        with self.assertRaisesRegex(ValueError, "missing production decision file"):
            records.load_ledger(self.path)
        segment.write_bytes(original)
        self.path.unlink()
        with self.assertRaisesRegex(ValueError, "require the original base"):
            records.load_ledger(self.path)

    def test_duplicate_identity_rejected_across_legacy_and_segment(self):
        old, _ = self.migrate()
        forged = copy.deepcopy(records.load_ledger(self.path))
        forged["decisions"].append(old["decisions"][0])
        # Only the physical layer receives this intentionally forged logical
        # input; the ordinary governed writer and reader must reject it.
        storage.save(self.path, forged, partitioned=True)
        with self.assertRaisesRegex(ValueError, "duplicate decision identity"):
            records.load_ledger(self.path)

    def test_rewrite_or_remove_old_row_rejected_before_any_file_change(self):
        self.migrate()
        before = records.ledger_snapshot(self.path)
        with self.assertRaisesRegex(ValueError, "append-only"):
            self.save(ledger(5))
        self.assertEqual(records.ledger_snapshot(self.path), before)

    def test_private_writer_cannot_reset_partitioned_ledger(self):
        self.migrate()
        before = records.ledger_snapshot(self.path)
        with self.assertRaisesRegex(ValueError, "cannot discard"):
            records.save_ledger(self.path, ledger(8), partitioned=False)
        self.assertEqual(records.ledger_snapshot(self.path), before)

    def test_exact_git_baseline_loads_old_and_new_formats_and_snapshots(self):
        self.init_git()
        old = ledger(6)
        records.save_ledger(self.path, old, partitioned=False)
        old_ref = self.commit("legacy")
        self.save(ledger(10))
        new_ref = self.commit("rotate")
        self.assertEqual(records.load_ledger_at_ref(self.root, old_ref, self.rel), old)
        self.assertEqual(records.load_ledger_at_ref(self.root, new_ref, self.rel), ledger(10))
        self.assertEqual(records.ledger_snapshot_at_ref(self.root, new_ref, self.rel),
                         records.ledger_snapshot(self.path))
        records.validate_ledger_transition(records.load_ledger_at_ref(self.root, old_ref, self.rel),
                                           records.load_ledger(self.path))
        with self.assertRaisesRegex(ValueError, "cannot read production decision baseline"):
            records.load_ledger_at_ref(self.root, "no-such-ref", self.rel)
        # Exit-only check observes corruption bytes without attempting to parse.
        (self.directory / "index.json").write_text("{broken", encoding="utf-8")
        self.assertNotEqual(records.ledger_snapshot_at_ref(self.root, new_ref, self.rel),
                            records.ledger_snapshot(self.path))

    def test_oversize_single_record_does_not_change_any_committable_file(self):
        self.migrate()
        before = records.ledger_snapshot(self.path)
        huge = copy.deepcopy(records.load_ledger(self.path))
        huge["decisions"].append({"decision_id": "too-large", "payload": "x" * self.cap})
        with self.assertRaisesRegex(ValueError, "cannot fit"):
            storage.save(self.path, huge, partitioned=True)
        self.assertEqual(records.ledger_snapshot(self.path), before)

    def test_unknown_file_is_rejected(self):
        self.migrate()
        (self.directory / "unknown.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unexpected file"):
            records.load_ledger(self.path)

    def test_repository_production_base_rollover_rehearsal_read_only(self):
        # On real repository CI, rehearse the actual near-limit production
        # base in a temporary directory. No tracked files, market sources,
        # policy, positions or outcomes are mutated. Local partial checkouts
        # cannot run this evidence and must report the skip explicitly.
        if os.environ.get("GITHUB_EVENT_NAME") not in {"pull_request", "push"} and os.environ.get(
                "BRS_DAILY_REAL_LEDGER_REHEARSAL") != "1":
            self.skipTest("real-ledger rehearsal is restricted to code-validation runs")
        original = Path(__file__).resolve().parents[1] / self.rel
        if not original.is_file():
            self.skipTest("real production ledger unavailable in partial checkout")
        source_segments = original.with_name(original.stem + "_segments")
        # Use the real size bound for this rehearsal, not the small fixture cap.
        with patch.object(storage, "SEGMENT_MAX_BYTES", 16 * 1024 * 1024):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, self.path)
            if source_segments.exists():
                shutil.copytree(source_segments, self.directory)
            initial = records.load_ledger(self.path)
            original_hash = records.ledger_snapshot(original)[original.name]
            synthetic = manifest(59)
            updated = records.append_manifest(initial, synthetic)
            self.assertEqual(len(updated["decisions"]), len(initial["decisions"]) + 1)
            self.save(updated)
            actual = records.load_ledger(self.path)
            records.validate_ledger_transition(initial, actual)
            self.assertEqual(actual, updated)
            if original.stat().st_size >= storage.SEGMENT_MAX_BYTES or source_segments.exists():
                self.assertEqual(records.ledger_snapshot(self.path)[self.path.name], original_hash)
                self.assertTrue((self.directory / "index.json").is_file())
            self.assertEqual(records.ledger_snapshot(original)[original.name], original_hash)


if __name__ == "__main__":
    unittest.main()

