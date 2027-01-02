from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from scripts import stock_trading_v2_admission_ledger as ledger
from scripts import stock_trading_v2_contracts as contracts
from scripts import stock_trading_v2_exact_challenger_eval as evaluator
from scripts import stock_trading_v2_experience_store as store
from scripts import stock_trading_v2_incremental_evidence as incremental
from scripts import stock_trading_v2_policy_learner as learner
from tests import test_stock_trading_v2_admission_ledger as admission_fixture
from tests import test_stock_trading_v2_cash_edge_learning as cohort_fixture

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/stock-trading-v2-continuous-discovery.yml"


def put(path: Path, row) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row), encoding="utf-8")
    return path


def tree(root: Path) -> dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


class IncrementalAdmissionTests(unittest.TestCase):
    def build(self, base: Path) -> dict[str, Path]:
        """Legacy, already frozen, fresh and too-late events in one store."""
        events, admission = base / "experience", base / "admission"
        policy = put(base / "policy.json", admission_fixture.POLICY)
        frozen = admission_fixture.formal_event()
        legacy = admission_fixture.event(selected=True)
        for row in (frozen, legacy):
            put(store.event_path(events, row), row)
        ledger.ensure_epoch(admission, ledger.portfolio.load_policy(policy), now="2026-10-23T09:00:00Z")
        ledger.freeze_all(experience_root=events, admission_root=admission, policy_path=policy, now="2026-10-23T10:00:02Z")
        old = ledger.make_observation(legacy, policy=admission_fixture.POLICY, recorded_at="2026-09-16T08:00:02Z")
        ledger.persist(admission, old)
        for stamp in ("2026-10-23T11:00:00Z", "2026-10-23T10:30:00Z"):  # fresh, then too late
            row = admission_fixture.formal_event(decision_at=stamp, recorded_at=stamp)
            put(store.event_path(events, row), row)
        return {"experience_root": events, "admission_root": admission, "policy_path": policy}

    def test_writes_exactly_what_the_full_history_pass_writes(self):
        now = "2026-10-23T11:00:05Z"
        with tempfile.TemporaryDirectory() as tmp:
            full, staged = Path(tmp) / "full", Path(tmp) / "staged"
            roots = self.build(full)
            shutil.copytree(full, staged)
            expected = ledger.freeze_all(now=now, **roots)
            mine = {key: staged / path.relative_to(full) for key, path in roots.items()}
            actual = incremental.freeze_admission(now=now, **mine)
            self.assertEqual(tree(full), tree(staged))
            for key in ("observations_written", "retrospective_excluded", "actions", "reasons", "epoch_activated_at"):
                self.assertEqual(expected[key], actual[key], key)
            self.assertEqual((1, 1), (actual["observations_written"], actual["retrospective_excluded"]))
            self.assertEqual((4, 1), (actual["events_total"], actual["events_already_frozen"]))
            self.assertEqual(3, actual["events_seen"])
            self.assertFalse(any(path.is_symlink() for path in staged.rglob("*")))

            before = tree(staged)
            again = incremental.freeze_admission(now="2026-10-23T11:00:09Z", **mine)
            self.assertEqual(0, again["observations_written"])
            self.assertEqual(before, tree(staged))

    def test_frozen_history_is_not_read_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = self.build(Path(tmp))
            incremental.freeze_admission(now="2026-10-23T11:00:05Z", **roots)
            read: list[str] = []
            original = ledger._read_json
            with patch.object(ledger, "_read_json", side_effect=lambda path: read.append(path.stem) or original(path)):
                incremental.freeze_admission(now="2026-10-23T11:00:09Z", **roots)
            formal = {path.stem for path in roots["admission_root"].rglob("*.json")
                      if original(path)["schema_version"] == ledger.FORMAL_SCHEMA_VERSION}
            self.assertEqual(2, len(formal))
            self.assertFalse(formal & set(read))

    def test_publishing_never_replaces_an_existing_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            staged, target = Path(tmp) / "staged", Path(tmp) / "target"
            put(staged / "gpw/2026-10-23/a.json", {"v": 2})
            put(target / "gpw/2026-10-23/a.json", {"v": 1})
            before = tree(target)
            with self.assertRaises(FileExistsError):
                incremental._collect_new(staged, target)
            self.assertEqual(before, tree(target))


class IncrementalCohortTests(unittest.TestCase):
    def test_enrolls_exactly_what_the_full_history_pass_enrolls(self):
        start, item = cohort_fixture.START, cohort_fixture.challenger()
        first = cohort_fixture.event_at()
        second = cohort_fixture.event_at(start + timedelta(days=8))
        unrelated = cohort_fixture.event_at(start + timedelta(days=3), score=80)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "full"
            learner.persist(base / "challengers", item)
            item = json.loads((base / "challengers" / f"{item['challenger_id']}.json").read_text(encoding="utf-8"))
            for event in (first, second, unrelated):
                put(store.event_path(base / "experience", event), event)
                row = cohort_fixture.admitted(event)
                put(ledger.observation_path(base / "admission", row), row)
            for frame in cohort_fixture.native_frames(first, second):
                put(base / "frames" / frame["observed_at"][:10] / f"{frame['frame_sha256']}.json", frame)
            foreign = {**cohort_fixture.native_frames(unrelated)[0], "production_code_sha256": "0" * 64}
            put(base / "frames" / foreign["observed_at"][:10] / "foreign.json", foreign)
            (base / "outcomes").mkdir()
            other = Path(tmp) / "staged"
            shutil.copytree(base, other)
            supplied = []
            # The second pass also re-checks the member frozen by the first.
            for now in (start + timedelta(hours=2), start + timedelta(days=8, hours=1)):
                def roots(root):
                    return dict(challenger_root=root / "challengers", experience_root=root / "experience",
                                admission_root=root / "admission", outcome_root=root / "outcomes",
                                output_root=root / "evaluations", replay_frame_root=root / "frames",
                                trial_receipts=cohort_fixture.trial_receipts(item), now=now)
                expected = evaluator.run(**roots(base), freeze_cohorts_only=True)
                actual = incremental.freeze_cohorts(**roots(other))
                self.assertEqual(expected, {key: actual[key] for key in expected})
                self.assertEqual(tree(base), tree(other))
                supplied.append((actual["frozen_members"], actual["events_supplied"], actual["frames_usable"]))
            self.assertEqual([(1, 1, 2), (2, 2, 2)], supplied)

    def test_closed_trials_need_no_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, item = Path(tmp), cohort_fixture.challenger()
            learner.persist(root / "challengers", item)
            put(root / "evaluations" / f"{item['challenger_id']}.json", {"state": "FORMAL_HOLDOUT_FAIL"})
            self.assertEqual([], incremental._collecting(root / "challengers", root / "evaluations"))


class IncrementalVerificationTests(unittest.TestCase):
    def test_new_records_are_validated_and_history_must_match_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            roots = IncrementalAdmissionTests().build(repo)

            def git(*args):
                subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                               check=True, capture_output=True)

            def verify():
                return incremental.verify_new(repo=repo, experience_root=roots["experience_root"],
                                              admission_root=roots["admission_root"])
            git("init", "-q"); git("add", "-A"); git("commit", "-qm", "history")
            self.assertEqual((0, 0), (verify()["new_events_verified"], verify()["new_admissions_verified"]))

            fresh = admission_fixture.formal_event(decision_at="2026-10-24T11:00:00Z", recorded_at="2026-10-24T11:00:00Z")
            fresh_path = put(store.event_path(roots["experience_root"], fresh), fresh)
            incremental.freeze_admission(now="2026-10-24T11:00:05Z", **roots)
            report = verify()
            self.assertEqual(1, report["new_events_verified"])
            self.assertEqual(1, report["new_admissions_verified"])
            git("add", "-A")  # Staged-but-uncommitted records are still new.
            self.assertEqual(1, verify()["new_events_verified"])

            put(fresh_path, {**fresh, "symbol": "TAMPERED"})
            with self.assertRaises(contracts.ContractError):
                verify()
            put(fresh_path, fresh)
            copy = put(fresh_path.parent.parent / "2026-10-25" / fresh_path.name, fresh)
            with self.assertRaisesRegex(contracts.ContractError, "duplicate immutable record id"):
                verify()
            copy.unlink()

            old = next(path for path in roots["admission_root"].rglob("*.json"))
            body = old.read_bytes()
            for damage in (lambda: old.write_bytes(body + b"\n"), old.unlink):
                damage()
                with self.assertRaisesRegex(contracts.ContractError, "immutable history changed"):
                    verify()
                old.write_bytes(body)
            self.assertTrue(verify()["history_unchanged"])


class DiscoveryWorkflowContractTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")
        self.discover = self.text.split("\n  discover:\n", 1)[1].split("\n  freeze_native_cohorts:\n", 1)[0]

    def test_scheduled_path_never_rereads_the_full_history(self):
        runs = self.text.split("\n  validate_push:\n", 1)[1]
        self.assertNotIn("stock_trading_v2_exact_challenger_eval.py", runs)
        self.assertNotRegex(runs, r"stock_trading_v2_(experience_store|admission_ledger)\.py --verify")
        self.assertEqual(["--policy /tmp/stock-trading-v2-production-policy.json --activate-epoch"],
                         re.findall(r"stock_trading_v2_admission_ledger\.py (.*)", runs))
        for stage, count in (("admission", 2), ("cohorts", 2), ("verify", 1)):
            self.assertEqual(count, len(re.findall(rf"stock_trading_v2_incremental_evidence\.py {stage}\b", runs)), stage)

    def test_experiment_failure_cannot_discard_market_data_or_pass_silently(self):
        steps = self.discover.split("\n      - name: ")
        names = [step.split("\n", 1)[0] for step in steps]
        cohort = next(step for step in steps if "\n        id: experiment_members\n" in step)
        self.assertIn("continue-on-error: true", cohort)
        self.assertRegex(cohort, r"timeout-minutes: \d+")
        commit = next(i for i, name in enumerate(names) if name.startswith("Commit materialized"))
        report = next(i for i, name in enumerate(names) if name.startswith("Report experiment enrollment failure"))
        self.assertGreater(report, commit)
        self.assertIn("steps.experiment_members.outcome != 'success'", steps[report])
        self.assertIn("exit 1", steps[report])
        # Only an immutable, complete enrollment may be committed.
        self.assertIn("EXPERIMENT_MEMBERS: ${{ steps.experiment_members.outcome }}", steps[commit])
        self.assertIn('git clean -fdq -- "$cohorts"', steps[commit])


if __name__ == "__main__":
    unittest.main()
