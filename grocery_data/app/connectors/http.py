from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from random import random
from time import monotonic

import httpx


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    attempts: int = 3
    base_delay_seconds: float = 0.5
    max_delay_seconds: float = 5.0


# A short outage on the retailer's side (server errors, dropped connections)
# is waited out with these pauses before a full-catalogue run fails closed.
# Rate limits and access challenges are never retried here, and nothing about
# the request identity changes between attempts. Seen in the Stockholm pilot
# (2026-12-20/21), where single-minute network drops stopped multi-hour runs.
DEFAULT_OUTAGE_RETRY_DELAYS: tuple[float, ...] = (30.0, 60.0, 120.0, 240.0)
MAX_OUTAGE_RETRIES = 6
MAX_OUTAGE_DELAY_SECONDS = 900.0


def configured_outage_delays(
    value: Iterable[float] | str | None,
    *,
    env_name: str,
    error: type[Exception] = ValueError,
) -> tuple[float, ...]:
    """Bounded outage pauses from an argument or ``env_name``; empty disables them."""

    if value is None:
        raw = os.getenv(env_name)
        if raw is None:
            return DEFAULT_OUTAGE_RETRY_DELAYS
        value = raw
    if isinstance(value, str):
        parts = [part.strip() for part in value.split(",") if part.strip()]
        try:
            delays = tuple(float(part) for part in parts)
        except ValueError as exc:
            raise error(f"{env_name} must be comma-separated seconds") from exc
    else:
        delays = tuple(float(delay) for delay in value)
    if len(delays) > MAX_OUTAGE_RETRIES or any(
        not 0 <= delay <= MAX_OUTAGE_DELAY_SECONDS for delay in delays
    ):
        raise error(
            f"{env_name} allows at most {MAX_OUTAGE_RETRIES} pauses of "
            f"0-{MAX_OUTAGE_DELAY_SECONDS:.0f} seconds"
        )
    return delays


async def wait_out_outage[T](
    call: Callable[[], Awaitable[T]],
    *,
    delays: tuple[float, ...],
    is_transient: Callable[[BaseException], bool],
    sleep: Callable[[float], Awaitable[object]],
    on_wait: Callable[[], None] | None = None,
) -> T:
    """Run ``call``; on a transient outage pause and repeat, then fail closed."""

    for attempt in range(len(delays) + 1):
        try:
            return await call()
        except Exception as exc:
            if attempt >= len(delays) or not is_transient(exc):
                raise
        if on_wait is not None:
            on_wait()
        await sleep(delays[attempt])
    raise RuntimeError("outage retry exhausted without a result")  # pragma: no cover


class AsyncRateLimiter:
    """Small per-connector limiter; it never disguises request identity."""

    def __init__(self, requests_per_second: float) -> None:
        if requests_per_second <= 0:
            raise ValueError("requests_per_second must be positive")
        self._interval = 1.0 / requests_per_second
        self._lock = asyncio.Lock()
        self._last_request = 0.0

    async def wait(self) -> None:
        async with self._lock:
            delay = self._interval - (monotonic() - self._last_request)
            if delay > 0:
                await asyncio.sleep(delay)
            self._last_request = monotonic()


def retry_after_seconds(response: httpx.Response, maximum: float) -> float | None:
    raw = response.headers.get("Retry-After")
    if not raw:
        return None
    try:
        return min(float(raw), maximum)
    except ValueError:
        try:
            seconds = (
                parsedate_to_datetime(raw) - parsedate_to_datetime(response.headers["Date"])
            ).total_seconds()
            return max(0.0, min(seconds, maximum))
        except (KeyError, TypeError, ValueError):
            return None


async def bounded_request(
    client: httpx.AsyncClient,
    limiter: AsyncRateLimiter,
    retry: RetryPolicy,
    method: str,
    url: str,
    *,
    on_attempt: Callable[[int | None], None] | None = None,
    stop_retry: Callable[[httpx.Response], bool] | None = None,
    retry_rate_limits: bool = True,
    **kwargs: object,
) -> httpx.Response:
    response: httpx.Response | None = None
    for attempt in range(retry.attempts):
        await limiter.wait()
        try:
            response = await client.request(method, url, **kwargs)
        except (httpx.ConnectError, httpx.ReadTimeout):
            if on_attempt is not None:
                on_attempt(None)
            if attempt + 1 >= retry.attempts:
                raise
        else:
            if on_attempt is not None:
                on_attempt(response.status_code)
            if stop_retry is not None and stop_retry(response):
                return response
            if response.status_code == 429 and not retry_rate_limits:
                return response
            if response.status_code != 429 and response.status_code < 500:
                return response
            if attempt + 1 >= retry.attempts:
                return response
        retry_after = retry_after_seconds(response, retry.max_delay_seconds) if response else None
        exponential = min(retry.max_delay_seconds, retry.base_delay_seconds * (2**attempt))
        await asyncio.sleep(
            retry_after if retry_after is not None else exponential + random() * 0.1
        )
    if response is None:  # pragma: no cover - loop always returns or raises
        raise RuntimeError("bounded request exhausted without a response")
    return response
