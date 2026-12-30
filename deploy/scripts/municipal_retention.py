"""Expire unused municipal attempt groups, preserving the current reference graph."""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import stat
import tarfile
import time
from datetime import timedelta
from pathlib import Path

from deploy.scripts.municipal_backup import SOURCE_ROOTS, current_files, recovery_roots
from deploy.scripts.storage_maintenance import (
    inventory,
    read_json,
    remove_owned,
    safe_root,
    setting,
    sha256,
)
from grocery_data.app.services.snapshot_retention import TOMBSTONE, strings

PACKED = ".tar.xz"
ATTEMPT = re.compile(r"^(\d{8}T\d{6}-[0-9a-f]{8}(?:[0-9a-f]{4})?)"
                     r"(?:\.sqlite(?:-wal|-shm|-journal)?|(?:-raw)?(?:\.tar\.xz)?)?$")
DATABASE = re.compile(r"\.sqlite(?:-wal|-shm|-journal)?$")
# A source's state grows with its shops: Göteborg's 18 Willys shops passed the
# ordinary 4 MB on 2026-12-26 and nothing was cleaned. Lund and Malmö were at 3 MB.
STATE_LIMIT = 64 * 1024 * 1024
IDENTITY = re.compile(r"\d{8}T\d{6}-[0-9a-f]{8}(?:[0-9a-f]{4})?")
# Packing holds the caller's lock. What is left when the time is up is packed next time.
PACK_SECONDS = 600


def pack(path, tree, newest):
    """Put a finished round in one compressed file and return its size; the caller removes the folder.

    Every file is read back and compared first. The file keeps the round's own time, so it is
    removed on the same day as the folder would have been.
    """
    target = path.with_name(path.name + PACKED)
    staged = target.with_name(target.name + ".incoming")
    with tarfile.open(staged, "w:xz", preset=1) as archive:
        archive.add(path, arcname=path.name)
    kept = {}
    with tarfile.open(staged, "r:xz") as archive:
        for member in archive:
            if member.isfile():
                digest = hashlib.sha256()
                stream = archive.extractfile(member)
                for block in iter(lambda: stream.read(1024 * 1024), b""):  # noqa: B023 - used at once
                    digest.update(block)
                kept[member.name.removeprefix(path.name + "/")] = digest.hexdigest()
    if kept != {name: sha256(path / name) for name, info in tree.items() if stat.S_ISREG(info[4])}:
        staged.unlink()
        raise ValueError("packed round differs from its folder")
    with staged.open("rb+") as stream:
        os.fsync(stream.fileno())
    os.utime(staged, (newest, newest))
    os.replace(staged, target)
    return target.stat().st_size


def holds_required_raw(inspected, required_raw):
    """Copied source databases can still refer to an older attempt's raw bodies.

    Protect their owner group even if the current pointer does not mention its directory name.
    """
    for path, (tree, _, _) in inspected:
        for name, info in tree.items():
            if stat.S_ISREG(info[4]):
                parts = (path / name).parts
                if any(parts[offset:] in required_raw for offset in range(len(parts))):
                    return True
    return False


def prune_scope(root, *, protected_tokens, required_raw, now, apply=False, until=None):
    """Handle both flat ICA groups and other adapters' attempts directories."""
    root = safe_root(root)
    groups = {}
    if not root.exists():
        return {"removed": [], "packed": [], "reclaimable_bytes": 0}
    for parent in (root, root / "attempts"):
        safe_root(parent)
        if not parent.exists():
            continue
        for path in sorted(parent.iterdir()):
            match = ATTEMPT.fullmatch(path.name)
            if match:
                groups.setdefault(match[1], []).append(path)
    protected = set(protected_tokens) | set(sorted(groups, reverse=True)[:2])
    cutoff = (now - timedelta(days=setting("STORAGE_SOURCE_RETENTION_DAYS", 14, 7, 365))).timestamp()
    copies = (now - timedelta(days=setting("STORAGE_COPY_RETENTION_DAYS", 3, 2, 365))).timestamp()
    packing = (now - timedelta(days=setting("STORAGE_PACK_AFTER_DAYS", 1, 1, 365))).timestamp()
    candidates, folders = [], []
    # Oldest first: what the time does not reach is the newest.
    for identity, paths in sorted(groups.items()):
        if identity in protected:
            continue
        inspected = [(path, inventory(path)) for path in paths]
        if any(info[2] >= cutoff for _, info in inspected):
            # The attempt itself is recent, but its database copy holds the
            # whole history and every later attempt copied it: 14 days of
            # them were 60 GB for Lund and Malmö (2026-12-26). The raw bodies
            # and reports stay the full time.
            candidates.extend((path, info) for path, info in inspected
                              if DATABASE.search(path.name) and path.is_file() and info[2] < copies)
            # A round nothing refers to is only evidence. City Gross's 19 municipalities
            # wrote 3 GB every morning, a tenth of that when packed (2026-12-30).
            rounds = [(path, info) for path, info in inspected if path.is_dir() and info[2] < packing]
            if rounds and not holds_required_raw(inspected, required_raw):
                folders.extend(rounds)
            continue
        if not holds_required_raw(inspected, required_raw):
            candidates.extend(inspected)
        else:
            # Only the raw bodies are still needed. The attempt's own database
            # copy is not: every later attempt copied its rows, and the current
            # ones are protected by name above. Each copy holds the whole
            # history, so keeping them filled the disk (120 GB, 2026-12-17).
            candidates.extend((path, info) for path, info in inspected
                              if DATABASE.search(path.name) and path.is_file())
    result = {"removed": [], "packed": [], "reclaimable_bytes": 0}
    for path, (tree, size, _) in candidates:
        remove_owned(path.parent, path, tree, apply=apply)
        result["removed"].append(path.name)
        result["reclaimable_bytes"] += size
    for path, (tree, size, newest) in folders:
        if until is not None and time.monotonic() > until:
            break
        # A trial run cannot know the packed size, so it names the round and counts nothing.
        smaller = size - pack(path, tree, newest) if apply else 0
        remove_owned(path.parent, path, tree, apply=apply)
        result["packed"].append(path.name)
        result["reclaimable_bytes"] += smaller
    return result


def maintain(*, now, apply=False):
    # Validate hashes, WAL absence and every accepted reference using the same
    # graph as backup/restore. Missing or unreadable authority fails closed.
    recovery = current_files()
    roots = recovery_roots()
    required_raw, protected = set(), set()
    for path in recovery.values():
        if path.suffix == ".json":
            for value in strings(read_json(path, limit=STATE_LIMIT)):
                protected.update(IDENTITY.findall(value))
        elif path.suffix in {".sqlite", ".sqlite3", ".db"}:
            with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if "raw_snapshots" not in tables:
                    continue
                for (location,) in db.execute(
                    "SELECT r.payload_location FROM raw_snapshots r "
                    "JOIN catalog_snapshots s ON s.id=r.catalog_snapshot_id "
                    "WHERE json_extract(s.metrics,?) IS NULL", ("$." + TOMBSTONE,)):
                    relative = Path(location)
                    if relative.is_absolute() or ".." in relative.parts:
                        raise ValueError("unsafe municipal raw dependency")
                    required_raw.add(relative.parts)
    result = {"kind": "municipal_attempts", "removed": [], "packed": [], "reclaimable_bytes": 0,
              "applied": apply}
    until = time.monotonic() + PACK_SECONDS
    for variable, default in SOURCE_ROOTS.items():
        base = safe_root(Path(os.getenv(variable, str(roots["grocery"] / default))))
        if not base.exists():
            continue
        for scope in base.iterdir():
            if not re.fullmatch(r"\d{4}", scope.name):
                continue
            safe_root(scope)
            states = [scope / name for name in ("source-state.json", "structured-source.json", "latest-failure.json")
                      if (scope / name).exists()]
            if not states:
                continue
            # Preserve diagnostic/partial references as well as approved ones.
            tokens = protected.copy()
            for state in states:
                for value in strings(read_json(state, limit=STATE_LIMIT)):
                    tokens.update(IDENTITY.findall(value))
            row = prune_scope(scope, protected_tokens=tokens, required_raw=required_raw,
                              now=now, apply=apply, until=until)
            for kind in ("removed", "packed"):
                result[kind].extend(f"{default}/{scope.name}/{name}" for name in row[kind])
            result["reclaimable_bytes"] += row["reclaimable_bytes"]
    return result
