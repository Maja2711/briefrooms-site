"""Deterministic no-network private/public Daily ledger parity tests."""
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from saxo_daily_canonical_audit import FILES, MigrationBlocked, verify_same_ledger, read_only_divergence_categories

class AuditTests(unittest.TestCase):
    def _data(self, dir):
        for name in FILES:
            (dir/name).write_text(json.dumps({"status":"NO_TRADE","trades":[],
                  "metadata":{"position":None},"decisions":[]}),encoding="utf-8")
        (dir/FILES[3]).write_text(json.dumps({
            "schema_version":"eurusd-production-decisions-v1","decisions":[]}),encoding="utf-8")

    def test_identical_ledger_is_review_only_not_automatic_migration(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            pa,pb=Path(a),Path(b)
            self._data(pa);self._data(pb)
            self.assertEqual(verify_same_ledger(pa,pb),"MIGRATION_READY_FOR_HUMAN_REVIEW")

    def test_readonly_categories_distinguish_flat_branched_history(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            pa,pb=Path(a),Path(b)
            self._data(pa);self._data(pb)
            h=json.loads((pa/FILES[1]).read_text())
            h["trades"]=[{"trade_id":"legacy","entry":1.12}]
            (pa/FILES[1]).write_text(json.dumps(h))
            k=json.loads((pb/FILES[1]).read_text())
            k["trades"]=[{"trade_id":"private","entry":1.13}]
            (pb/FILES[1]).write_text(json.dumps(k))
            self.assertEqual(read_only_divergence_categories(pa,pb),
                ("BOTH_FLAT","BRANCHED_HISTORY","MATCHED"))
            with self.assertRaisesRegex(MigrationBlocked,"LEDGER_STATE_CONFLICT"):
                verify_same_ledger(pa,pb)

    def test_conflicting_same_trade_id_blocks_migration(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            pa,pb=Path(a),Path(b);self._data(pa);self._data(pb)
            for directory,entry in ((pa,1.12),(pb,1.14)):
                h=json.loads((directory/FILES[1]).read_text())
                h["trades"]=[{"trade_id":"same-id","entry":entry}]
                (directory/FILES[1]).write_text(json.dumps(h))
            self.assertEqual(read_only_divergence_categories(pa,pb)[1],
                             "SHARED_TRADE_CONFLICT")

    def test_history_conflict_refuses_rewrite(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            pa,pb=Path(a),Path(b)
            self._data(pa);self._data(pb)
            changed=json.loads((pb/FILES[1]).read_text())
            changed["trades"]=[{"id":"different"}]
            (pb/FILES[1]).write_text(json.dumps(changed))
            with self.assertRaisesRegex(MigrationBlocked,"LEDGER_STATE_CONFLICT"):
                verify_same_ledger(pa,pb)

    def test_public_decisions_use_logical_reader_only(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            pa,pb=Path(a),Path(b)
            self._data(pa);self._data(pb)
            logical={"schema_version":"eurusd-production-decisions-v1","decisions":[]}
            with patch("daily_eurusd_decision_record.load_ledger", return_value=logical) as load:
                self.assertEqual(verify_same_ledger(pa,pb),"MIGRATION_READY_FOR_HUMAN_REVIEW")
                load.assert_called_once_with(pa/FILES[3])
                self.assertEqual(read_only_divergence_categories(pa,pb)[2],"MATCHED")
                self.assertEqual(load.call_count,2)
            # A different full public ledger, even with identical physical base
            # files, is a divergence. The comparison never silently ignores it.
            different={**logical,"decisions":[{"decision_id":"public-frozen-segment"}]}
            with patch("daily_eurusd_decision_record.load_ledger", return_value=different):
                self.assertEqual(read_only_divergence_categories(pa,pb)[2],"DIVERGENT")
                with self.assertRaisesRegex(MigrationBlocked,"LEDGER_STATE_CONFLICT"):
                    verify_same_ledger(pa,pb)

    def test_corrupt_public_segment_is_blocked_without_detail_leak(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            pa,pb=Path(a),Path(b)
            self._data(pa);self._data(pb)
            with patch("daily_eurusd_decision_record.load_ledger", side_effect=ValueError("private detail")):
                with self.assertRaisesRegex(MigrationBlocked,"STATE_MISSING_OR_UNREADABLE"):
                    verify_same_ledger(pa,pb)

    def test_partitioned_public_matches_monolithic_private_complete_ledger(self):
        import daily_eurusd_decision_record as records
        import daily_eurusd_production_ledger_storage as storage
        import provenance_contract as provenance

        def manifest(index):
            decision=provenance.attach_native(
                {"score":50.0,"direction":"FLAT"},
                artifact_id=f"decision-{index}",artifact_type="decision",
                engine_id="daily_eurusd",created_at=f"2026-12-01T10:{index:02d}:00Z",
                authority="NATIVE_BELIEF_FIRST")
            with patch.object(records,"runtime_code_hash",return_value="c"*64):
                return records.make_manifest({"metadata":{
                    "final_decision":decision,"production_policy":{
                        "version_id":"sample","policy_sha256":"a"*64}}},
                    snapshot_sha256="b"*64)

        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            pa,pb=Path(a),Path(b)
            self._data(pa);self._data(pb)
            public,private=pa/FILES[3],pb/FILES[3]
            first=records.append_manifest(records.empty_ledger(),manifest(1))
            records.save_ledger(public,first,partitioned=False)
            frozen=public.read_bytes()
            second=records.append_manifest(first,manifest(2))
            # Force rollover with a small deterministic fixture. The compact
            # appended manifest fits below the existing pretty-printed base size.
            with patch.object(storage,"SEGMENT_MAX_BYTES",len(frozen)-1):
                records.save_ledger(public,second,partitioned=True)
                records.save_ledger(private,second,partitioned=False)
                self.assertEqual(public.read_bytes(),frozen)
                self.assertEqual(verify_same_ledger(pa,pb),"MIGRATION_READY_FOR_HUMAN_REVIEW")
                self.assertEqual(read_only_divergence_categories(pa,pb)[2],"MATCHED")
                third=records.append_manifest(second,manifest(3))
                records.save_ledger(public,third,partitioned=True)
                self.assertEqual(public.read_bytes(),frozen)
                self.assertEqual(read_only_divergence_categories(pa,pb)[2],"DIVERGENT")
                with self.assertRaisesRegex(MigrationBlocked,"LEDGER_STATE_CONFLICT"):
                    verify_same_ledger(pa,pb)

    def test_missing_public_base_does_not_read_as_empty(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            pa,pb=Path(a),Path(b)
            self._data(pa);self._data(pb)
            (pa/FILES[3]).unlink()
            with patch("daily_eurusd_decision_record.load_ledger") as load:
                with self.assertRaisesRegex(MigrationBlocked,"STATE_MISSING_OR_UNREADABLE"):
                    verify_same_ledger(pa,pb)
                load.assert_not_called()

    def test_missing_policy_epoch_is_blocked(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            pa,pb=Path(a),Path(b)
            self._data(pa);self._data(pb)
            (pb/FILES[2]).unlink()
            with self.assertRaisesRegex(MigrationBlocked,"STATE_MISSING_OR_UNREADABLE"):
                verify_same_ledger(pa,pb)

if __name__=="__main__":
    unittest.main()
