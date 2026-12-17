"""Read search results one at a time while the next few are fetched (2026-12-17).

The price build searched every ingredient first and matched afterwards, so all
results were in memory at once: 42 searches that each copied a 40 676-product
catalogue came to about 5 GB, and the beta server ran out of memory almost
every morning. Here at most ``concurrency`` results exist beside the one being
used, and the order is always the order of ``keys``.
"""
from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable


async def ordered_searches[Key, Result](
    keys: Iterable[Key],
    search: Callable[[Key], Awaitable[Result]],
    *,
    concurrency: int,
) -> AsyncIterator[tuple[Key, Result]]:
    """Yield ``(key, await search(key))`` in order; the first failure is raised.

    The caller should drop its own reference before asking for the next result.
    """
    if concurrency < 1:
        raise ValueError("concurrency must be at least one")
    remaining = iter(keys)
    running: deque[tuple[Key, asyncio.Task]] = deque()

    def fill() -> None:
        while len(running) < concurrency:
            try:
                key = next(remaining)
            except StopIteration:
                return
            running.append((key, asyncio.ensure_future(search(key))))

    try:
        fill()
        while running:
            key, task = running[0]
            result = await task
            running.popleft()
            del task
            yield key, result
            del result
            fill()
    finally:
        for _key, task in running:
            task.cancel()
        if running:
            await asyncio.gather(*(task for _key, task in running), return_exceptions=True)
