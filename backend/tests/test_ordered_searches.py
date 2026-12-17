"""The price build keeps few search results in memory, with the same order."""

import asyncio
import gc
import subprocess
import sys
import weakref

import pytest
from app.services.ordered_searches import ordered_searches


class Result(list):
    """A list that can be followed with a weak reference."""


@pytest.mark.asyncio
@pytest.mark.parametrize("concurrency", [1, 3])
async def test_results_come_in_order_and_are_released(concurrency):
    alive: list[weakref.ref] = []

    async def search(key):
        await asyncio.sleep(0.001 * (5 - key % 5))  # later keys may finish first
        result = Result([key])
        alive.append(weakref.ref(result))
        return result

    seen = []
    async for key, result in ordered_searches(range(12), search, concurrency=concurrency):
        seen.append((key, list(result)))
        del result
        gc.collect()
        # The current one and at most the ones fetched ahead.
        assert sum(ref() is not None for ref in alive) <= concurrency + 1
    assert seen == [(key, [key]) for key in range(12)]


@pytest.mark.asyncio
async def test_failure_is_raised_and_waiting_searches_stop():
    cancelled = []

    async def search(key):
        if key == 1:
            raise LookupError("no such store")
        try:
            await asyncio.sleep(0 if key == 0 else 60)
        except asyncio.CancelledError:
            cancelled.append(key)
            raise
        return key

    seen = []
    with pytest.raises(LookupError):
        async for key, _ in ordered_searches(range(9), search, concurrency=3):
            seen.append(key)
    assert seen == [0]
    assert cancelled == [2]  # 3 was stopped before it began; 4-8 never asked for


@pytest.mark.asyncio
async def test_no_searches_and_invalid_concurrency():
    async def search(key):
        return key

    assert [row async for row in ordered_searches((), search, concurrency=2)] == []
    with pytest.raises(ValueError):
        await anext(ordered_searches((1,), search, concurrency=0))


@pytest.mark.skipif(sys.platform != "linux", reason="the kernel setting is Linux only")
def test_refresh_process_is_stopped_before_the_app():
    from deploy.scripts.run_daily_refresh import _stop_before_the_app

    shown = subprocess.run(
        ["cat", "/proc/self/oom_score_adj"],
        capture_output=True, check=True, text=True, preexec_fn=_stop_before_the_app,
    )
    assert shown.stdout.strip() == "500"
