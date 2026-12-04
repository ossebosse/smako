"""Show where the app is when its event loop stops answering (2026-12-04).

Owner report 2026-12-04: after a plan reached its time limit, a new plan start
went unanswered for 120 s and two page loads timed out at the proxy, while the
server itself was idle. One uvicorn process serves every request, so something
held its event loop (or the interpreter lock) that long, and nothing recorded
what.

The loop re-arms ``faulthandler.dump_traceback_later`` every second. If it does
not get to run for ``STALL_SECONDS``, faulthandler's own thread (which needs
no interpreter lock) writes every thread's Python stack to the log; when the
loop runs again it logs how long it was away. Only stack frames are written:
function names, files and line numbers, never values or request contents.

Forked plan processes leave through ``os._exit`` and never touch this timer.
"""
from __future__ import annotations

import asyncio
import contextlib
import faulthandler
import logging
import os
import sys
import time

STALL_SECONDS = 10.0
INTERVAL_SECONDS = 1.0
LOGGED_LAG_SECONDS = 2.0

# First finding (beta, 2026-12-04): the loop stopped for 21.5 s while the
# source-facts prewarm thread ran Python code and the first request imported a
# module. Every system call on the loop thread (a file stat, a socket read)
# gives up the interpreter lock, and getting it back from a busy thread waits
# for the switch interval: 5 ms by default, so an import's thousands of stats
# took seconds. A shorter interval in the web process lets the loop back in
# about ten times sooner; forked plan processes return to the default.
DEFAULT_SWITCH_INTERVAL = 0.005
WEB_SWITCH_INTERVAL = 0.0005


def favour_event_loop() -> float:
    """Shorter interpreter-lock turns in the web process; import what requests use."""
    interval = WEB_SWITCH_INTERVAL
    configured = os.getenv("SMAKO_SWITCH_INTERVAL_MS")
    if configured:
        with contextlib.suppress(ValueError):
            interval = max(float(configured), 0.1) / 1000
    sys.setswitchinterval(interval)
    # anyio imports its asyncio backend on the first request (starlette's
    # middleware); import it before any background thread starts.
    with contextlib.suppress(ImportError):
        import anyio._backends._asyncio  # noqa: F401
    return interval


def enabled() -> bool:
    return os.getenv("SMAKO_LOOP_WATCHDOG", "1") != "0"


def _stderr():
    try:
        sys.stderr.fileno()
        return sys.stderr
    except (AttributeError, OSError, ValueError):  # a replaced stream (tests)
        return sys.__stderr__


async def watch_event_loop(*, stall=STALL_SECONDS, interval=INTERVAL_SECONDS, file=None):
    logger = logging.getLogger("uvicorn.error")
    file = file or _stderr()
    try:
        while True:
            faulthandler.dump_traceback_later(stall, repeat=False, file=file, exit=False)
            before = time.monotonic()
            await asyncio.sleep(interval)
            lag = time.monotonic() - before - interval
            if lag >= LOGGED_LAG_SECONDS:
                logger.warning("event_loop_stall seconds=%.1f", lag)
    finally:
        faulthandler.cancel_dump_traceback_later()


def start(application) -> str:
    if not enabled():
        return "disabled"
    application.state.loop_watchdog = asyncio.get_running_loop().create_task(watch_event_loop())
    return "started"


async def stop(application) -> None:
    task = getattr(application.state, "loop_watchdog", None)
    if task is not None:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
