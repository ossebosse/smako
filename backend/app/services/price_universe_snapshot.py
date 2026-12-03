"""Binary snapshot of a restored price universe (owner decision 2026-11-17).

Loading an area's prepared price universe from its JSON artifact parses and
validates every product (Malmö: 27 s) and then builds the meal-ready
projection and the product-search index (35 s). Every app start and every
activation did this for every configured city. A snapshot stores the finished,
already validated objects in Python's binary format, so the next load takes a
few seconds.

Trust and freshness:
- A snapshot belongs to one exact JSON artifact (its SHA-256, which also
  names the content-addressed artifact) and one exact code version (a digest
  of the model and service sources whose objects it holds). Any difference
  means the JSON is loaded and validated as before, and a new snapshot is
  written.
- The header records the digest of the binary payload, checked before it is
  read. The folder is the app's own runtime folder; only the app writes it.
- Caches, locks and process registrations are never stored: a loaded universe
  starts with empty caches, exactly as after a JSON load.

``SMAKO_PREPARED_SNAPSHOT_ROOT`` names the folder (unset: no snapshots).
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import os
import pickle
import threading
from datetime import date, datetime
from pathlib import Path
from types import MappingProxyType

from app.models.compact import pooled_reduce
from pydantic import BaseModel

FORMAT = "smako-prepared-universe-snapshot-v1"
_MAGIC = b"SMAKO-SNAPSHOT\n"
logger = logging.getLogger(__name__)
# Code and the data files read with it (reviewed facts, references): a
# release that changes any of them writes new snapshots on its first start.
_SOURCES = ("backend/app", "grocery_data/app")
_SKIP = ("__pycache__", "/static/")
_fingerprint: str | None = None


def snapshot_root() -> Path | None:
    raw = os.environ.get("SMAKO_PREPARED_SNAPSHOT_ROOT", "").strip()
    return Path(raw) if raw else None


def code_fingerprint() -> str:
    """Digest of the code and data files whose objects a snapshot can hold."""
    global _fingerprint
    if _fingerprint is None:
        root = Path(__file__).resolve().parents[3]
        digest = hashlib.sha256(FORMAT.encode())
        for folder in _SOURCES:
            for path in sorted((root / folder).rglob("*")):
                name = path.relative_to(root).as_posix()
                if not path.is_file() or any(part in f"/{name}" for part in _SKIP):
                    continue
                digest.update(name.encode())
                digest.update(path.read_bytes())
        _fingerprint = digest.hexdigest()
    return _fingerprint


def snapshot_path(root: Path, source_sha256: str, *, kind: str = "universe") -> Path:
    prefix = "" if kind == "universe" else f"{kind}-"
    return root / f"{prefix}{source_sha256}-{code_fingerprint()[:24]}.pickle"


def read_only(values: dict) -> MappingProxyType:
    """Rebuilds a read-only view from a snapshot (pickle needs a named function)."""
    return MappingProxyType(values)


_SHARED_VALUE_TYPES = (str, datetime, date)


class _Pickler(pickle.Pickler):
    """Read-only views and locks are rebuilt, never stored.

    Equal immutable values are written once (2026-12-03). Pickle shares an
    object only by identity, and a JSON load leaves every product with its own
    copies of the same text ("g", "online_store", store names, ...): 2.3
    million strings with 188 000 distinct values in the Malmö reference.
    Products whose supplied-field metadata is still pooled
    (``compact.pooled_reduce``) keep it pooled, instead of 289 000 separate
    sets (377 MB) after loading. Loaded objects compare equal to before.
    """

    def __init__(self, file, protocol):
        super().__init__(file, protocol=protocol)
        self._protocol = protocol
        self._values: dict = {}

    def _shared(self, value):
        if type(value) in _SHARED_VALUE_TYPES:
            return self._values.setdefault((type(value), value), value)
        return value

    def reducer_override(self, obj):
        if type(obj) is MappingProxyType:
            return read_only, (dict(obj),)
        if isinstance(obj, type(threading.RLock())):
            return threading.RLock, ()
        if isinstance(obj, type(threading.Lock())):
            return threading.Lock, ()
        if isinstance(obj, BaseModel):
            return self._model(obj)
        params = getattr(type(obj), "__dataclass_params__", None)
        if params is not None and params.frozen and not isinstance(obj, type):
            return self._frozen_dataclass(obj)
        return NotImplemented

    def _deep(self, value):
        """One object per equal immutable value, nested tuples and dicts too.

        Frozen dataclasses (product facts) hold their evidence as plain dicts
        in tuples, never changed once built: 570 000 records with 100 000
        distinct values in Malmö's facts. Dicts are shared only with the same
        keys in the same order; floats by their exact text (0.0 and -0.0
        stay apart); lists and other mutable values are left as they are.
        """
        kind = type(value)
        if kind in _SHARED_VALUE_TYPES:
            return self._shared(value)
        if kind is float:
            return value if math.isnan(value) else self._values.setdefault((float, repr(value)), value)
        if kind is tuple:
            shared = tuple(self._deep(item) for item in value)
            key = (tuple, *map(id, shared))
        elif kind is dict:
            shared = {self._deep(k): self._deep(v) for k, v in value.items()}
            key = (dict, *(id(part) for pair in shared.items() for part in pair))
        else:
            return value
        # Keys hold ids of values kept alive here or by the object being written.
        return self._values.setdefault(key, shared)

    def _frozen_dataclass(self, obj):
        reduced = obj.__reduce_ex__(self._protocol)
        state = reduced[2] if len(reduced) > 2 else None
        if type(state) is not dict:
            return reduced
        return (*reduced[:2], {key: self._deep(value) for key, value in state.items()}, *reduced[3:])

    def _model(self, obj):
        values = getattr(obj, "__dict__", None)
        if isinstance(values, dict):
            pooled = pooled_reduce(obj, {key: self._shared(value) for key, value in values.items()})
            if pooled is not None:
                return pooled
        reduced = obj.__reduce_ex__(self._protocol)
        state = reduced[2] if len(reduced) > 2 else None
        if not isinstance(state, dict) or not isinstance(state.get("__dict__"), dict):
            return reduced
        state = dict(state)
        state["__dict__"] = {key: self._shared(value) for key, value in state["__dict__"].items()}
        return (*reduced[:2], state, *reduced[3:])


def write(prepared, path: Path, *, source_sha256: str) -> int:
    """Write atomically; returns the number of bytes."""
    buffer = io.BytesIO()
    _Pickler(buffer, protocol=pickle.HIGHEST_PROTOCOL).dump(prepared)
    payload = buffer.getvalue()
    header = json.dumps({"format": FORMAT, "source_sha256": source_sha256, "code": code_fingerprint(),
                         "payload_sha256": hashlib.sha256(payload).hexdigest(),
                         "payload_bytes": len(payload)}, sort_keys=True).encode() + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("wb") as out:
            out.write(_MAGIC)
            out.write(header)
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return len(payload)


def read(path: Path, *, source_sha256: str):
    """The restored universe, or None when the snapshot is absent or not this one."""
    try:
        with path.open("rb") as source:
            if source.readline() != _MAGIC:
                return None
            header = json.loads(source.readline())
            if (header.get("format") != FORMAT or header.get("source_sha256") != source_sha256
                    or header.get("code") != code_fingerprint()):
                return None
            payload = source.read()
    except (OSError, ValueError):
        return None
    if len(payload) != header.get("payload_bytes") or hashlib.sha256(payload).hexdigest() != header.get(
            "payload_sha256"):
        logger.warning("prepared_snapshot_rejected path=%s reason=digest", path.name)
        return None
    import gc
    enabled = gc.isenabled()
    gc.disable()  # millions of new objects: collections during the load only slow it
    try:
        return pickle.loads(payload)  # the app's own digest-checked file
    finally:
        if enabled:
            gc.enable()


def remove_others(root: Path, keep: set[Path]) -> None:
    """Drop universe snapshots of artifacts or code versions no longer loaded."""
    for path in root.glob("*.pickle"):
        if path not in keep and len(path.name.split("-")[0]) == 64:
            path.unlink(missing_ok=True)


def keep_newest(root: Path, kind: str, count: int = 8) -> None:
    """Snapshots of one other kind: the newest few (cities × recent sources)."""
    paths = sorted(root.glob(f"{kind}-*.pickle"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in paths[count:]:
        path.unlink(missing_ok=True)
