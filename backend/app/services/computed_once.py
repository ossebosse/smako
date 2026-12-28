"""A cache where a second thread waits for the first instead of doing the same work.

``lru_cache`` lets two threads that miss at the same moment both compute. The
recipe library takes over ten seconds to read, and two readers slow each other
down: the first recipe search after a start took 98-162 s (2026-12-28). A value
already worked out is returned without any lock.
"""
from __future__ import annotations

import os
from collections.abc import Callable
from functools import wraps
from threading import Lock, RLock


def computed_once(maxsize: int) -> Callable:
    """Keep the latest ``maxsize`` results per positional arguments. Failures are not kept."""

    def decorate(function):
        values: dict = {}
        locks: dict = {}
        guard = [Lock()]

        @wraps(function)
        def call(*args):
            try:
                return values[args]
            except KeyError:
                pass
            with guard[0]:
                lock = locks.setdefault(args, RLock())
            with lock:
                if args in values:
                    return values[args]
                value = function(*args)
                while len(values) >= maxsize:
                    values.pop(next(iter(values)), None)
                values[args] = value
                return value

        def unlocked() -> None:
            # A plan process is forked from the app. A lock held just then by
            # another thread would never be released in the new process.
            guard[0] = Lock()
            locks.clear()

        if hasattr(os, "register_at_fork"):
            os.register_at_fork(after_in_child=unlocked)
        call.cache_clear = values.clear
        return call

    return decorate
