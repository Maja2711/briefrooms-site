"""Transactional local Engineering Harness checkpoints (single SQLite database).

No GitHub writes, execution, or release authority. Keep DB outside tracked files.
"""
import json
import hashlib
import math
import re
import time
import uuid
import sqlite3
from contextlib import closing
try:
    from .brs_engineering_loop import initial, advance
    from .brs_engineering_gate import blockers
except ImportError:
    from brs_engineering_loop import initial, advance
    from brs_engineering_gate import blockers

def connect(path):
    db = sqlite3.connect(path, timeout=15, isolation_level=None)
    db.execute("PRAGMA busy_timeout=15000")
    db.execute("CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, state TEXT NOT NULL)")
    return db


# Additive tables in the SAME private DB as tasks and the engineering DAG.
# Schema and API match PR #1155 so future reconciliation avoids duplication.
# No scheduler, production writer or release authority is introduced.
OUTCOMES = {"SUCCESS_PROVEN", "PARTIAL", "RETRYABLE", "BLOCKED", "FAILED", "NO_OP"}
IDENTIFIER = re.compile(r"[A-Za-z0-9_.:/-]{1,160}")
HEX64 = re.compile(r"[0-9a-f]{64}")


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _number(value, low, high):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def reserve_attempt(path, *, component, version, failure, inputs, method,
                    max_attempts=6, budget_seconds=3600, lease_seconds=300, now=None):
    """Atomically fence an attempt before invoking any external tool.

    Inputs/failure are hashes of sanitized evidence, never logs or credentials.
    Version is a component content hash, not a moving main/data commit.
    An expired attempt has UNKNOWN external effects and blocks blind replay.
    """
    if (not all(isinstance(x, str) and IDENTIFIER.fullmatch(x) for x in (component, method))
            or not all(isinstance(x, str) and HEX64.fullmatch(x) for x in (version, failure, inputs))
            or type(max_attempts) is not int or not 1 <= max_attempts <= 12
            or not _number(budget_seconds, 1, 86400) or not _number(lease_seconds, 1, 3600)):
        raise ValueError("invalid attempt identity or budget")
    now = time.time() if now is None else now
    if not _number(now, 0, 1e12):
        raise ValueError("invalid clock")
    problem = _digest([component, version, failure])
    signature = _digest([problem, inputs])
    with closing(connect(path)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS eng_attempt_scopes
            (problem TEXT PRIMARY KEY, started REAL NOT NULL, deadline REAL NOT NULL,
             max_attempts INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS eng_attempts
            (id TEXT PRIMARY KEY, problem TEXT NOT NULL, signature TEXT NOT NULL,
             method TEXT NOT NULL, started REAL NOT NULL, expires REAL NOT NULL,
             token TEXT NOT NULL, outcome TEXT, result TEXT)""")
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("INSERT OR IGNORE INTO eng_attempt_scopes VALUES (?,?,?,?)",
                       (problem, now, now + budget_seconds, max_attempts))
            started, deadline, limit = db.execute(
                "SELECT started,deadline,max_attempts FROM eng_attempt_scopes WHERE problem=?", (problem,)).fetchone()
            rows = db.execute("SELECT signature,method,expires,outcome,result FROM eng_attempts WHERE problem=? ORDER BY started,rowid", (problem,)).fetchall()
            reason = None
            if now < started:
                reason = "clock_regressed"
            elif any(r[3] is None for r in rows):
                reason = "attempt_in_flight_or_expired_reconcile_external_effects"
            elif any(r[0] == signature and r[3] == "PARTIAL" for r in rows):
                reason = "verified_candidate_requires_handoff"
            elif any(r[0] == signature and r[3] == "BLOCKED" and
                     json.loads(r[4]).get("next_step") == "repair-provider-or-use-alternative-tool" for r in rows):
                reason = "provider_requires_reconciliation"
            elif now >= deadline or len(rows) >= limit:
                reason = "budget_exhausted"
            else:
                same = [r for r in rows if r[0] == signature and r[1] == method]
                if same:
                    last = same[-1]
                    proof = json.loads(last[4])
                    if last[3] == "RETRYABLE" and proof.get("transient") is True and len(same) == 1:
                        if now < proof["retry_after"]:
                            reason = "transient_backoff"
                    else:
                        reason = "method_already_attempted_change_method_or_conditions"
            if reason:
                db.execute("COMMIT")
                return {"allowed": False, "outcome": "BLOCKED", "reason": reason,
                        "problem": problem, "signature": signature}
            token = uuid.uuid4().hex
            attempt_id = uuid.uuid4().hex
            expires = min(now + lease_seconds, deadline)
            db.execute("INSERT INTO eng_attempts VALUES (?,?,?,?,?,?,?,?,?)",
                       (attempt_id, problem, signature, method, now, expires, token, None, None))
            db.execute("COMMIT")
            return {"allowed": True, "id": attempt_id, "token": token, "expires": expires,
                    "problem": problem, "signature": signature, "method": method}
        except BaseException:
            db.execute("ROLLBACK")
            raise


def finish_attempt(path, attempt, *, outcome, evidence, next_step, candidate_sha=None,
                   transient=False, retry_after=None, now=None):
    """Persist bounded sanitized receipts; SUCCESS needs a separate runtime attestation.

    This builder-facing API cannot assert independent runtime success. Such
    results must be collected/authenticated by the existing verifier/release path.
    """
    now = time.time() if now is None else now
    if (outcome not in OUTCOMES or outcome == "SUCCESS_PROVEN"
            or not isinstance(evidence, str) or not HEX64.fullmatch(evidence)
            or not isinstance(next_step, str) or not IDENTIFIER.fullmatch(next_step)
            or not _number(now, 0, 1e12)
            or (candidate_sha is not None and not re.fullmatch(r"[0-9a-f]{40}", candidate_sha))
            or type(transient) is not bool):
        raise ValueError("invalid result; builder cannot prove production success")
    if outcome == "RETRYABLE" and (not transient or not _number(retry_after, now + 60, now + 3600)):
        raise ValueError("transient evidence and bounded backoff required")
    if outcome != "RETRYABLE" and (transient or retry_after is not None):
        raise ValueError("retry metadata only permitted for RETRYABLE")
    result = json.dumps(dict(evidence_sha256=evidence, next_step=next_step,
                             candidate_sha=candidate_sha, transient=transient,
                             retry_after=retry_after, finished_at=now), sort_keys=True)
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute("SELECT outcome,result FROM eng_attempts WHERE id=? AND token=?",
                             (attempt["id"], attempt["token"])).fetchone()
            if row and row[0] == outcome and row[1] == result:
                db.execute("COMMIT")
                return False
            count = db.execute("""UPDATE eng_attempts SET outcome=?,result=?
                WHERE id=? AND token=? AND outcome IS NULL AND started<=? AND expires>?""",
                (outcome, result, attempt["id"], attempt["token"], now, now)).rowcount
            if count != 1:
                raise ValueError("stale, expired or completed attempt")
            db.execute("COMMIT")
            return True
        except BaseException:
            db.execute("ROLLBACK")
            raise


def attempt_history(path, problem):
    with closing(connect(path)) as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='eng_attempts'").fetchone()
        if not exists:
            return []
        return [dict(id=a, signature=s, method=m, outcome=o,
                     result=json.loads(r) if r else None)
                for a, s, m, o, r in db.execute(
                    "SELECT id,signature,method,outcome,result FROM eng_attempts WHERE problem=? ORDER BY started,rowid",
                    (problem,))]

def read(path, task_id):
    with closing(connect(path)) as db:
        row = db.execute("SELECT revision,state FROM tasks WHERE id=?", (task_id,)).fetchone()
        return (row[0], json.loads(row[1])) if row else (0, initial(task_id))

def apply(path, task_id, expected_revision, event):
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError("invalid revision")
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute("SELECT revision,state FROM tasks WHERE id=?", (task_id,)).fetchone()
            revision, state = (row[0], json.loads(row[1])) if row else (0, initial(task_id))
            if revision != expected_revision:
                raise ValueError("stale checkpoint revision")
            if state["stage"] == "VERIFY" and event.get("passed") is True:
                record = event.get("release_evidence")
                if not isinstance(record, dict) or record.get("candidate_sha") != event.get("sha") or blockers(record):
                    raise ValueError("missing or invalid release evidence")
                identities = [record[role]["identity"].strip().casefold() for role in ("tester", "audit", "architect")]
                if len(set(identities + [record["builder"].strip().casefold()])) != 4:
                    raise ValueError("review identities must be distinct")
            updated = advance(state, event)
            db.execute("INSERT INTO tasks(id,revision,state) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,state=excluded.state",
                       (task_id, revision+1, json.dumps(updated, sort_keys=True)))
            db.execute("COMMIT")
            return revision+1, updated
        except BaseException:
            db.execute("ROLLBACK")
            raise
