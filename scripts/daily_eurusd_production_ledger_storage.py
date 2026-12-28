"""Physical storage for the existing TR-03 decision ledger (no decision authority).

Legacy/public base is frozen byte-for-byte before it gets too large for Git.
Only the latest small segment may grow; a hash index binds the entire logical
v1 ledger. The private four-file Saxo codec remains monolithic.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

LEDGER_SCHEMA = "eurusd-production-decisions-v1"
INDEX_SCHEMA = "eurusd-production-decisions-segments-v1"
SEGMENT_MAX_BYTES = 16 * 1024 * 1024
GIT_FILE_MAX_BYTES = 100 * 1024 * 1024


def _sidecar(name: str) -> str:
    return Path(name).stem + "_segments"


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _decode(raw: bytes) -> dict[str, Any]:
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("decision ledger JSON must be an object")
    return value


def _rows(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    if payload.get("schema_version") != LEDGER_SCHEMA or not isinstance(payload.get("decisions"), list):
        raise ValueError("invalid physical production decision ledger")
    return payload["decisions"]


def _descriptor(raw: bytes, rows: list[Any]) -> dict[str, Any]:
    return {"sha256": _hash(raw), "bytes": len(raw), "count": len(rows)}


def _verify_descriptor(raw: bytes, rows: list[Any], expected: Any) -> None:
    if expected != _descriptor(raw, rows):
        raise ValueError("production decision segment hash, size or count mismatch")


def _atomic(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(raw)
    temporary.replace(path)


def _pretty(payload: Mapping[str, Any]) -> bytes:
    return (json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


class _WorkingSource:
    def __init__(self, path: Path):
        self.parent = path.parent
        self.base = path.name
        self.directory = _sidecar(self.base)
        paths = []
        if path.exists() or path.is_symlink():
            paths.append(path)
        directory = self.parent / self.directory
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            paths.append(directory)
        elif directory.is_dir():
            paths.extend(p for p in directory.rglob("*") if not p.is_dir() or p.is_symlink())
        self.names = {p.relative_to(self.parent).as_posix() for p in paths}

    def read(self, name: str, *, raw_snapshot: bool = False) -> bytes:
        if name not in self.names:
            raise ValueError(f"missing production decision file: {name}")
        path = self.parent / name
        if path.is_symlink():
            if raw_snapshot:
                return b"symlink:" + os.fsencode(os.readlink(path))
            raise ValueError("production decision files must not be symbolic links")
        try:
            return path.read_bytes()
        except OSError as exc:
            raise ValueError(f"unreadable production decision file: {name}") from exc


class _GitSource:
    def __init__(self, root: Path, ref: str, relative_path: str):
        path = PurePosixPath(relative_path)
        if path.is_absolute() or ".." in path.parts or path.as_posix() != relative_path:
            raise ValueError("invalid decision ledger repository path")
        self.root, self.ref, self.parent = root, ref, path.parent
        self.base = path.name
        self.directory = _sidecar(self.base)
        self.modes: dict[str, str] = {}
        # A missing baseline ref is an error, never an empty ledger.
        result = self._git("ls-tree", "-r", "-z", "--full-tree", ref, "--",
                           path.as_posix(), (path.parent / self.directory).as_posix())
        for entry in result.split(b"\0"):
            if not entry:
                continue
            meta, filename = entry.split(b"\t", 1)
            mode, kind, _ = meta.decode("ascii").split()
            name = PurePosixPath(filename.decode("utf-8")).relative_to(path.parent).as_posix()
            if kind != "blob":
                raise ValueError("non-blob production decision baseline")
            self.modes[name] = mode
        self.names = set(self.modes)

    def _git(self, *args: str) -> bytes:
        result = subprocess.run(["git", *args], cwd=self.root, capture_output=True)
        if result.returncode:
            raise ValueError(f"cannot read production decision baseline {self.ref}")
        return result.stdout

    def read(self, name: str, *, raw_snapshot: bool = False) -> bytes:
        if name not in self.names:
            raise ValueError(f"missing production decision baseline file: {name}")
        raw = self._git("show", f"{self.ref}:{(self.parent / name).as_posix()}")
        if self.modes[name] == "120000":
            if raw_snapshot:
                return b"symlink:" + raw
            raise ValueError("production decision baseline contains a symbolic link")
        return raw


def _load(source: _WorkingSource | _GitSource) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    index_name = f"{source.directory}/index.json"
    if source.base not in source.names:
        if source.names:
            raise ValueError("decision segments require the original base ledger")
        return None, None
    base_raw = source.read(source.base)
    base = _decode(base_raw)
    base_rows = _rows(base)
    if index_name not in source.names:
        if source.names != {source.base}:
            raise ValueError("production decision segments exist without their hash index")
        return base, None

    index = _decode(source.read(index_name))
    if (set(index) != {"schema_version", "base", "segments"}
            or index.get("schema_version") != INDEX_SCHEMA
            or not isinstance(index.get("segments"), list) or not index["segments"]):
        raise ValueError("invalid production decision segment index")
    _verify_descriptor(base_raw, base_rows, index["base"])
    del base_raw
    expected = {source.base, index_name}
    decisions = list(base_rows)
    for position, descriptor in enumerate(index["segments"], 1):
        segment_name = f"{position:06d}.json"
        name = f"{source.directory}/{segment_name}"
        if not isinstance(descriptor, dict) or descriptor.get("name") != segment_name:
            raise ValueError("production decision segment sequence is not contiguous")
        expected.add(name)
        raw = source.read(name)
        if len(raw) > SEGMENT_MAX_BYTES:
            raise ValueError("production decision segment exceeds configured size bound")
        physical = _decode(raw)
        rows = _rows(physical)
        if set(physical) != {"schema_version", "decisions"} or not rows:
            raise ValueError("invalid production decision segment contents")
        _verify_descriptor(raw, rows, {k: v for k, v in descriptor.items() if k != "name"})
        decisions.extend(rows)
    if source.names != expected:
        raise ValueError("unexpected file in production decision segment directory")
    return {**base, "decisions": decisions}, index


def load(path: Path) -> dict[str, Any] | None:
    return _load(_WorkingSource(path))[0]


def load_at_ref(root: Path, ref: str, relative_path: str) -> dict[str, Any] | None:
    return _load(_GitSource(root, ref, relative_path))[0]


def snapshot(path: Path) -> dict[str, str]:
    source = _WorkingSource(path)
    return {name: _hash(source.read(name, raw_snapshot=True)) for name in sorted(source.names)}


def snapshot_at_ref(root: Path, ref: str, relative_path: str) -> dict[str, str]:
    source = _GitSource(root, ref, relative_path)
    return {name: _hash(source.read(name, raw_snapshot=True)) for name in sorted(source.names)}


_SEGMENT_PREFIX = ('{"schema_version":"' + LEDGER_SCHEMA + '","decisions":[').encode("utf-8")
_SEGMENT_SUFFIX = b"]}\n"


def _row_bytes(row: Mapping[str, Any]) -> bytes:
    return json.dumps(row, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _segment_bytes(encoded: list[bytes]) -> bytes:
    return _SEGMENT_PREFIX + b",".join(encoded) + _SEGMENT_SUFFIX


def save(path: Path, ledger: Mapping[str, Any], *, partitioned: bool) -> None:
    """Append to existing logical state; publish files as one existing Git transaction."""
    source = _WorkingSource(path)
    if not partitioned:
        if source.names - {source.base}:
            raise ValueError("monolithic decision ledger cannot discard public segments")
        _atomic(path, _pretty(ledger))
        return
    if not 0 < SEGMENT_MAX_BYTES < GIT_FILE_MAX_BYTES:
        raise ValueError("invalid production decision segment size bound")
    prior, index = _load(source)
    old_rows = _rows(prior) if prior is not None else []
    new_rows = _rows(ledger)
    if new_rows[:len(old_rows)] != old_rows:
        raise ValueError("frozen production decisions are append-only")
    if prior is not None and {k: v for k, v in prior.items() if k != "decisions"} != {
            k: v for k, v in ledger.items() if k != "decisions"}:
        raise ValueError("frozen decision ledger metadata changed")
    pending = new_rows[len(old_rows):]
    if prior is not None and not pending:
        return

    if index is None:
        # Keep small legacy fixtures/first-generation files compatible. Avoid
        # ever serializing and rewriting the existing ~100 MiB production base.
        if prior is None or path.stat().st_size < SEGMENT_MAX_BYTES:
            raw = _pretty(ledger)
            if len(raw) <= SEGMENT_MAX_BYTES:
                _atomic(path, raw)
                return
        if prior is None:
            base = {**ledger, "decisions": []}
            base_raw = _pretty(base)
            if len(base_raw) > SEGMENT_MAX_BYTES:
                raise ValueError("production decision ledger metadata exceeds segment bound")
        else:
            base = prior
            base_raw = source.read(source.base)
        if len(base_raw) >= GIT_FILE_MAX_BYTES:
            raise ValueError("original production decision ledger exceeds Git size bound")
        index = {"schema_version": INDEX_SCHEMA, "base": _descriptor(base_raw, _rows(base)), "segments": []}
    else:
        base_raw = None

    directory = path.parent / source.directory
    segments = list(index["segments"])
    planned: dict[str, bytes] = {}
    if segments:
        ordinal = len(segments)
        last_path = f"{source.directory}/{segments[-1]['name']}"
        current = [_row_bytes(row) for row in _rows(_decode(source.read(last_path)))]
    else:
        ordinal, current = 1, []
    size = len(_SEGMENT_PREFIX) + len(_SEGMENT_SUFFIX) + sum(map(len, current)) + max(0, len(current) - 1)
    dirty = False

    def finish() -> None:
        name = f"{ordinal:06d}.json"
        raw = _segment_bytes(current)
        if not current or len(raw) > SEGMENT_MAX_BYTES:
            raise ValueError("production decision record cannot fit in a bounded segment")
        descriptor = {"name": name, **_descriptor(raw, current)}
        if ordinal == len(segments):
            segments[-1] = descriptor
        elif ordinal == len(segments) + 1:
            segments.append(descriptor)
        else:
            raise ValueError("production decision segment ordinal mismatch")
        planned[name] = raw

    for row in pending:
        encoded = _row_bytes(row)
        added = len(encoded) + bool(current)
        if current and size + added > SEGMENT_MAX_BYTES:
            if dirty:
                finish()
            ordinal += 1
            current, dirty = [], False
            size = len(_SEGMENT_PREFIX) + len(_SEGMENT_SUFFIX)
            added = len(encoded)
        if size + added > SEGMENT_MAX_BYTES:
            raise ValueError("production decision record cannot fit in a bounded segment")
        current.append(encoded)
        size += added
        dirty = True
    if dirty:
        finish()
    if not segments:
        raise ValueError("empty production decision segment index")
    # Every byte is planned before writing. The workflow validates all files
    # and commits atomically; an interrupted local write is never published.
    index_raw = _pretty({**index, "segments": segments})
    if len(index_raw) > SEGMENT_MAX_BYTES:
        raise ValueError("production decision segment index exceeds configured size bound")
    if prior is None:
        assert base_raw is not None
        _atomic(path, base_raw)
    for name, raw in planned.items():
        _atomic(directory / name, raw)
    _atomic(directory / "index.json", index_raw)

