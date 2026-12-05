"""Is a price refresh running on this machine now? (owner decision 2026-12-05)

On the beta on 2026-12-05 the morning refresh ran from 05:47 to 07:02 UTC.
One refresh process grew to about 6 GB. Over the same stretch the app
reloaded Lund, prepared its product facts and warmed plans with extra plan
processes. The machine's free memory fell to 170 MB around 06:30, the app
barely answered for eight minutes (event-loop pauses of up to 39 s) and was
restarted at 06:38. Free memory had also fallen below 1 GB on 2 and 4 December,
in the same hours.

The refresh holds the shared operation lock for its whole run: an advisory
``flock`` on a file under ``<price universes>/.refresh-locks/`` (see
grocery_data ``production_refresh_lock_path``), a folder the app already
mounts read-only. Taking that lock, even for a moment, could make a refresh
that starts at the same instant give up, so the app never takes it. It only
reads the kernel's table of held locks (``/proc/locks``) and looks for the
lock files there. Unknown means "not running", as before this module.

While a refresh runs, the app holds back what it can postpone:
- the warm-ups (nutrition_prewarm, plan_shape_prewarm) wait until it ends;
- extra plan processes (planner_processes) count the memory the refresh may
  still take as used (``reserve_bytes``).
People's plans still run, with fewer extra cores if memory is short.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

LOCK_FOLDER = ".refresh-locks"
_CACHE_SECONDS = 5.0
# Measured 2026-12-05: the Malmö refresh process held 5.9 GB at its largest.
DEFAULT_RESERVE_MB = 6144

_lock = threading.Lock()
_cached: tuple[float, bool] | None = None


def _root() -> Path:
    return Path(os.getenv("PRICE_UNIVERSE_CACHE_ROOT", "price_universes"))


def _held_files(locks_text: str) -> set[tuple[int, int, int]]:
    """(major, minor, inode) of every file with a lock in a /proc/locks text."""
    held = set()
    for line in locks_text.splitlines():
        fields = line.split()
        if "->" in fields:
            continue  # a process waiting for a lock, not holding one
        for field in fields:
            parts = field.split(":")
            if len(parts) == 3:
                try:
                    held.add((int(parts[0], 16), int(parts[1], 16), int(parts[2])))
                except ValueError:
                    pass
                break
    return held


def refresh_running(root: Path | None = None, locks_path: str = "/proc/locks") -> bool:
    """True while some process holds a refresh operation lock under ``root``."""
    folder = (root if root is not None else _root()) / LOCK_FOLDER
    try:
        files = [path.stat() for path in folder.glob("*.lock")]
        if not files:
            return False
        with open(locks_path) as handle:
            held = _held_files(handle.read())
    except OSError:
        return False  # unknown: as before, nothing is held back
    return any((*_device(f.st_dev), f.st_ino) in held for f in files)


def _device(number: int) -> tuple[int, int]:
    if hasattr(os, "major"):
        return os.major(number), os.minor(number)
    return (number >> 8) & 0xFFF, (number & 0xFF) | ((number >> 12) & 0xFFF00)  # Linux encoding


def running_now() -> bool:
    """``refresh_running()`` for the app's own folder, read at most every 5 s."""
    global _cached
    if os.getenv("SMAKO_REFRESH_AWARE", "1") == "0":
        return False
    now = time.monotonic()
    with _lock:
        if _cached is not None and now - _cached[0] < _CACHE_SECONDS:
            return _cached[1]
    value = refresh_running()
    with _lock:
        _cached = (now, value)
    return value


def reserve_bytes() -> int:
    """Memory to treat as taken while a refresh runs (SMAKO_REFRESH_RESERVE_MB)."""
    if not running_now():
        return 0
    try:
        megabytes = int(os.getenv("SMAKO_REFRESH_RESERVE_MB", str(DEFAULT_RESERVE_MB)))
    except ValueError:
        megabytes = DEFAULT_RESERVE_MB
    return max(0, megabytes) << 20


def clear_cache() -> None:
    global _cached
    with _lock:
        _cached = None
