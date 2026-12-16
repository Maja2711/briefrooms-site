#!/usr/bin/env python3
"""Independent, read-only replay of one LE-04 source-blob proposal.

This verifier is an engineering evidence consumer, not a release coordinator.
It never uses a model, production data, or Git write/publish authority.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

try:
    from . import brs_learning_repair_pilot as pilot
    from . import brs_self_healing as heal
except ImportError:
    import brs_learning_repair_pilot as pilot
    import brs_self_healing as heal

SHA256_RE = re.compile(r"[0-9a-f]{64}")
RUN_RE = re.compile(r"[1-9][0-9]{0,20}")
MODES = {"prospective", "synthetic_rehearsal"}
NONCANDIDATE_STATUSES = {"clean", "unscoped_or_infrastructure_failure", "exhausted",
                         "provider_unavailable", "infrastructure_failure"}
MAX_REPORT_BYTES = 256 * 1024


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def blob_identity(blob):
    return hashlib.sha1(b"blob " + str(len(blob)).encode("ascii") + b"\0" + blob).hexdigest()


def _is_digest(value):
    return isinstance(value, str) and SHA256_RE.fullmatch(value) is not None


def _receipt_ok(value, *, red):
    """Validate metadata; execution is independently repeated below."""
    if not isinstance(value, dict):
        return False
    expected, observed = value.get("expected_ids"), value.get("observed_ids")
    return (
        value.get("passed") is (not red)
        and value.get("assertion_red") is red
        and type(value.get("returncode")) is int
        and value["returncode"] == (1 if red else 0)
        and type(value.get("test_count")) is int
        and value["test_count"] >= 1
        and isinstance(expected, list)
        and expected == observed
        and all(isinstance(test_id, str) and test_id for test_id in expected)
        and expected == sorted(set(expected))
        and len(expected) == value["test_count"]
        and (not red or expected == list(pilot.TARGET_SUITE))
        and _is_digest(value.get("output_sha256"))
    )


def verify_report(report, base, run_id, run_attempt, *,
                  event, expected_mode, export=None, sandbox=None, receipt=None):
    """Rebuild only the four fixture files, then re-run red and green independently."""
    evidence = {"base_sha": base, "run_id": run_id, "run_attempt": run_attempt,
                "authority": "artifact_only", "target": pilot.TARGET,
                "verifier": "independent_read_only_replay_v1", "event": event,
                "expected_mode": expected_mode}

    def result(status, reason, **fields):
        return dict(evidence, status=status, reason=reason, **fields)

    if (not isinstance(base, str) or not heal.SHA_RE.fullmatch(base)
            or not isinstance(run_id, str) or not RUN_RE.fullmatch(run_id)
            or not isinstance(run_attempt, str) or not RUN_RE.fullmatch(run_attempt)
            or event not in {"workflow_dispatch", "schedule"}
            or expected_mode not in MODES):
        return result("rejected", "invalid_trusted_execution_identity")
    if event == "schedule" and expected_mode != "prospective":
        return result("rejected", "synthetic_rehearsal_requires_manual_dispatch")
    if not isinstance(report, dict):
        return result("rejected", "invalid_report")
    if (report.get("base_sha") != base or report.get("run_id") != run_id
            or report.get("run_attempt") != run_attempt
            or report.get("authority") != "artifact_only"
            or report.get("target") != pilot.TARGET
            or not isinstance(report.get("mode"), str)
            or report["mode"] not in MODES):
        return result("rejected", "report_identity_mismatch")
    evidence["mode"] = report["mode"]
    if report["mode"] == "synthetic_rehearsal" and event != "workflow_dispatch":
        return result("rejected", "synthetic_rehearsal_requires_manual_dispatch")
    if report["mode"] != expected_mode:
        return result("rejected", "report_mode_mismatch")
    status = report.get("status")
    if status != "verified_proposal":
        if not isinstance(status, str) or status not in NONCANDIDATE_STATUSES:
            return result("rejected", "invalid_report_status")
        return result("not_applicable", "no_verified_proposal_to_replay", builder_status=status)

    if (report.get("proposal_source") != "governed_model"
            or type(report.get("model_invocations")) is not int
            or not 1 <= report["model_invocations"] <= heal.MAX_ATTEMPTS):
        return result("rejected", "unproved_governed_model_invocation")
    # These are same-run builder claims, not a second provider call; the
    # verifier independently proves only the source and the red/green replay.
    evidence["proposal_source"] = report["proposal_source"]
    evidence["model_invocations"] = report["model_invocations"]

    manifest = report.get("fixture_sha256")
    if (not isinstance(manifest, dict) or set(manifest) != set(pilot.FILES)
            or not all(_is_digest(value) for value in manifest.values())
            or report.get("source_sha256") != manifest[pilot.TARGET]
            or report.get("test_sha256") != manifest[pilot.FILES[2]]
            or not _is_digest(report.get("candidate_sha256"))
            or not isinstance(report.get("candidate_blob_sha"), str)
            or not heal.SHA_RE.fullmatch(report["candidate_blob_sha"])):
        return result("rejected", "invalid_fixture_or_candidate_identity")
    if (not _receipt_ok(report.get("red"), red=True)
            or not _receipt_ok(report.get("green"), red=False)):
        return result("rejected", "invalid_builder_test_receipts")
    replacement = report.get("replacement")
    if (not isinstance(replacement, dict) or set(replacement) != {"old", "new"}
            or not isinstance(report.get("diagnosis"), str)):
        return result("rejected", "invalid_replacement")
    raw = {"diagnosis": report["diagnosis"], **replacement}

    export = pilot.export_fixture if export is None else export
    sandbox = heal.sandbox if sandbox is None else sandbox
    receipt = pilot.test_receipt if receipt is None else receipt
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_root = root / "export"
            source_root.mkdir()
            # This export reads from the verifier's own exact commit, not
            # from an uploaded candidate tree or from model-supplied paths.
            export(base, source_root, report["mode"])
            if pilot.fixture_hashes(source_root) != manifest:
                return result("rejected", "reconstructed_fixture_hash_mismatch")

            source = heal.safe_file(source_root, pilot.TARGET).read_text(encoding="utf-8")
            try:
                candidate = pilot.validate_replacement(source, raw)
            except (ValueError, SyntaxError, TypeError):
                return result("rejected", "replacement_out_of_scope")
            encoded = candidate.encode("utf-8")
            if (digest(encoded) != report["candidate_sha256"]
                    or blob_identity(encoded) != report["candidate_blob_sha"]):
                return result("rejected", "reconstructed_candidate_hash_mismatch")

            # Separate read-only/no-network sandbox invocations. Export
            # parent stays private; prepare_fixture creates readable roots.
            red_root = root / "red"
            pilot.prepare_fixture(source_root, red_root)
            if pilot.fixture_hashes(red_root) != manifest:
                return result("rejected", "red_fixture_hash_mismatch")
            red_result = receipt(sandbox(red_root, pilot.TARGET_SUITE),
                                 pilot.TARGET_SUITE, red_root)
            if (not _receipt_ok(red_result, red=True)
                    or red_result["expected_ids"] != report["red"]["expected_ids"]):
                return result("rejected", "independent_assertion_red_not_proven",
                              red=red_result)

            if pilot.fixture_hashes(red_root) != manifest:
                return result("rejected", "red_fixture_changed_during_replay")

            green_root = root / "green"
            pilot.prepare_fixture(source_root, green_root)
            heal.safe_file(green_root, pilot.TARGET).write_bytes(encoded)
            candidate_manifest = {**manifest, pilot.TARGET: digest(encoded)}
            if pilot.fixture_hashes(green_root) != candidate_manifest:
                return result("rejected", "candidate_fixture_hash_mismatch", red=red_result)
            green_result = receipt(sandbox(green_root, pilot.SUITE), pilot.SUITE, green_root)
            if (not _receipt_ok(green_result, red=False)
                    or green_result["expected_ids"] != report["green"]["expected_ids"]):
                return result("rejected", "independent_full_green_not_proven",
                              red=red_result, green=green_result)

            if pilot.fixture_hashes(green_root) != candidate_manifest:
                return result("rejected", "green_fixture_changed_during_replay", red=red_result)

            # Runtime/output digests identify the two new observations;
            # elapsed times in unittest output need not match builder logs.
            return result(
                "independently_verified_proposal", "red_green_replayed",
                fixture_sha256=manifest, source_sha256=manifest[pilot.TARGET],
                test_sha256=manifest[pilot.FILES[2]],
                candidate_blob_sha=report["candidate_blob_sha"],
                candidate_sha256=report["candidate_sha256"],
                red=red_result, green=green_result,
            )
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return result("infra", "fixture_or_replay_execution_failed")


def _unique_pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate report key")
        value[key] = item
    return value


def load_report(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("report must be a regular file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_REPORT_BYTES + 1)
    if len(raw) > MAX_REPORT_BYTES:
        raise ValueError("oversized report")
    return json.loads(raw, object_pairs_hook=_unique_pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("GITHUB_REPOSITORY") != heal.REPO
            or os.environ.get("GITHUB_REF") != "refs/heads/main"
            or os.environ.get("GITHUB_EVENT_NAME") not in {"workflow_dispatch", "schedule"}
            or os.environ.get("BR_LEARNING_REPAIR_PILOT_ENABLED") != "true"):
        raise SystemExit("LE-04 verifier requires an opted-in main-owned GitHub Actions run")
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("BR_SELF_HEAL_TOKEN"):
        raise SystemExit("LE-04 verifier must not receive model or writer credentials")
    base = os.environ.get("GITHUB_SHA", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    rehearsal = os.environ.get("BR_LEARNING_REPAIR_REHEARSAL", "")
    expected_mode = {"true": "synthetic_rehearsal", "false": "prospective"}.get(rehearsal)
    fields = {"base_sha": base, "run_id": run_id, "run_attempt": attempt,
              "authority": "artifact_only", "target": pilot.TARGET,
              "verifier": "independent_read_only_replay_v1", "event": event,
              "expected_mode": expected_mode}
    if expected_mode is None or (event == "schedule" and rehearsal != "false"):
        outcome = dict(fields, status="rejected", reason="invalid_trusted_workflow_mode")
        heal.write_report(args.output, **outcome)
        return 1
    try:
        checkout = heal.git("rev-parse", "HEAD")
    except (OSError, subprocess.SubprocessError):
        outcome = dict(fields, status="infra", reason="checkout_identity_unavailable")
    else:
        if checkout != base:
            outcome = dict(fields, status="rejected", reason="checkout_identity_mismatch")
        else:
            try:
                report = load_report(args.report)
            except (ValueError, UnicodeError, OSError, RecursionError):
                outcome = dict(fields, status="rejected", reason="report_unreadable_or_invalid")
            else:
                outcome = verify_report(report, base, run_id, attempt, event=event,
                                        expected_mode=expected_mode)
    heal.write_report(args.output, **outcome)
    return 0 if (
        outcome["status"] == "independently_verified_proposal"
        or (outcome["status"] == "not_applicable" and outcome.get("mode") == "prospective"
            and outcome.get("builder_status") == "clean")
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
