"""A stopped event loop leaves its threads' stacks in the log (2026-12-04)."""
import asyncio
import logging
import time

import pytest
from app.services import loop_watchdog


@pytest.mark.asyncio
async def test_a_stalled_event_loop_writes_every_threads_stack_and_its_length(tmp_path, caplog):
    path = tmp_path / "stacks.txt"
    # Uvicorn's own logging set-up in an earlier test stops propagation to the root logger.
    logging.getLogger("uvicorn.error").addHandler(caplog.handler)
    with path.open("w") as file, caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        task = asyncio.create_task(loop_watchdog.watch_event_loop(stall=0.4, interval=0.1, file=file))
        await asyncio.sleep(0.3)
        time.sleep(2.6)  # noqa: ASYNC251 - holds the loop, as a long call that keeps the interpreter lock
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    logging.getLogger("uvicorn.error").removeHandler(caplog.handler)
    stacks = path.read_text()
    assert "Timeout" in stacks and "test_a_stalled_event_loop" in stacks
    assert any("event_loop_stall seconds=" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_a_running_loop_writes_nothing(tmp_path):
    path = tmp_path / "stacks.txt"
    with path.open("w") as file:
        task = asyncio.create_task(loop_watchdog.watch_event_loop(stall=0.5, interval=0.05, file=file))
        await asyncio.sleep(1.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    await asyncio.sleep(0.6)  # the cancelled timer must not fire afterwards
    assert path.read_text() == ""

def test_the_web_process_gives_its_event_loop_shorter_waits(monkeypatch):
    import sys
    before = sys.getswitchinterval()
    try:
        monkeypatch.delenv("SMAKO_SWITCH_INTERVAL_MS", raising=False)
        assert loop_watchdog.favour_event_loop() == sys.getswitchinterval() == pytest.approx(0.0005)
        assert "anyio._backends._asyncio" in sys.modules
        monkeypatch.setenv("SMAKO_SWITCH_INTERVAL_MS", "5")
        assert loop_watchdog.favour_event_loop() == pytest.approx(0.005)
    finally:
        sys.setswitchinterval(before)
