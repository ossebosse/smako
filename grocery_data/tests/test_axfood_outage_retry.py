"""Hemköp and Willys wait out a short outage; refusals still stop at once.

Seen in the Stockholm pilot (2026-12-20/21): a one-minute network drop stopped
multi-hour full-catalogue runs. Each request is retried after bounded pauses
only for server errors and dropped connections, never for 429, challenges or
missing pages, and the request identity never changes.
"""

from __future__ import annotations

import httpx
import pytest

from grocery_data.app.connectors.hemkop.client import (
    HemkopAccessChallenge,
    HemkopClient,
    HemkopHttpError,
    HemkopRateLimitStop,
    HemkopSourcePolicyError,
)
from grocery_data.app.connectors.http import RetryPolicy
from grocery_data.app.connectors.willys.client import WillysClient, WillysHttpError

DELAYS = (30.0, 60.0, 120.0, 240.0)


def _failing_then_ok(failures: list[object]):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if failures:
            failure = failures.pop(0)
            if isinstance(failure, int):
                return httpx.Response(failure, json={"error": True})
            if failure == "html":
                return httpx.Response(200, text="<html>maintenance</html>",
                                      headers={"content-type": "text/html"})
            raise httpx.ReadError("simulated drop", request=request)
        return httpx.Response(200, json=[])

    return handler, calls


def _record(client) -> list[float]:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    client._sleep = sleep
    return waits


def _hemkop(handler) -> HemkopClient:
    return HemkopClient(
        requests_per_second=10_000,
        retry_policy=RetryPolicy(attempts=1),
        outage_retry_delays=DELAYS,
        client=httpx.AsyncClient(base_url="https://public.example",
                                 transport=httpx.MockTransport(handler)),
    )


def _willys(handler) -> WillysClient:
    return WillysClient(
        requests_per_second=10_000,
        retry_policy=RetryPolicy(attempts=1),
        outage_retry_delays=DELAYS,
        client=httpx.AsyncClient(base_url="https://public.example",
                                 transport=httpx.MockTransport(handler)),
    )


@pytest.mark.parametrize("failures", [["drop", "drop"], [503, 502], ["drop", 500]])
async def test_hemkop_short_outage_is_waited_out(failures) -> None:
    handler, calls = _failing_then_ok(list(failures))
    client = _hemkop(handler)
    waits = _record(client)
    raw = await client._request("GET", "/axfood/rest/store", kind="stores")
    assert raw.http_status == 200
    assert waits == [30.0, 60.0]
    assert calls["n"] == 3
    assert client.outage_wait_count == 2


async def test_hemkop_long_outage_fails_closed_after_every_pause() -> None:
    handler, calls = _failing_then_ok([503] * 10)
    client = _hemkop(handler)
    waits = _record(client)
    with pytest.raises(HemkopHttpError):
        await client._request("GET", "/axfood/rest/store", kind="stores")
    assert waits == list(DELAYS)
    assert calls["n"] == 5


@pytest.mark.parametrize(("status", "error"), [(429, HemkopRateLimitStop), (404, HemkopHttpError),
                                               (403, HemkopHttpError)])
async def test_hemkop_refusals_and_missing_pages_are_never_retried(status, error) -> None:
    handler, calls = _failing_then_ok([status])
    client = _hemkop(handler)
    waits = _record(client)
    with pytest.raises(error):
        await client._request("GET", "/axfood/rest/store", kind="stores")
    assert waits == []
    assert calls["n"] == 1


@pytest.mark.parametrize("failures", [["drop", "drop"], [503, 502], ["html", 500]])
async def test_willys_short_outage_is_waited_out(failures) -> None:
    handler, calls = _failing_then_ok(list(failures))
    client = _willys(handler)
    waits = _record(client)
    raw = await client._request("GET", "/axfood/rest/v1/store", kind="stores")
    assert raw.http_status == 200
    assert waits == [30.0, 60.0]
    assert calls["n"] == 3


@pytest.mark.parametrize("status", [404, 403, 429])
async def test_willys_refusals_and_missing_pages_are_never_retried(status) -> None:
    handler, calls = _failing_then_ok([status])
    client = _willys(handler)
    waits = _record(client)
    with pytest.raises(WillysHttpError):
        await client._request("GET", "/axfood/rest/v1/store", kind="stores")
    assert waits == []
    assert calls["n"] == 1


async def test_willys_long_outage_fails_closed() -> None:
    handler, calls = _failing_then_ok(["drop"] * 10)
    client = _willys(handler)
    waits = _record(client)
    with pytest.raises(httpx.ReadError):
        await client._request("GET", "/axfood/rest/v1/store", kind="stores")
    assert waits == list(DELAYS)
    assert calls["n"] == 5


@pytest.mark.parametrize(("env", "value", "expected"), [
    ("HEMKOP_OUTAGE_RETRY_DELAYS", "", ()),
    ("HEMKOP_OUTAGE_RETRY_DELAYS", "5,10", (5.0, 10.0)),
    ("WILLYS_OUTAGE_RETRY_DELAYS", None, DELAYS),
])
def test_outage_delays_are_configurable(monkeypatch, env, value, expected) -> None:
    if value is None:
        monkeypatch.delenv(env, raising=False)
    else:
        monkeypatch.setenv(env, value)
    client = HemkopClient() if env.startswith("HEMKOP") else WillysClient()
    assert client._outage_delays == expected


def test_outage_delays_are_bounded(monkeypatch) -> None:
    monkeypatch.setenv("HEMKOP_OUTAGE_RETRY_DELAYS", "901")
    with pytest.raises(HemkopSourcePolicyError):
        HemkopClient()
    monkeypatch.setenv("WILLYS_OUTAGE_RETRY_DELAYS", "1,1,1,1,1,1,1")
    with pytest.raises(ValueError):
        WillysClient()


async def test_hemkop_html_server_error_page_is_an_outage_not_a_refusal() -> None:
    """Pilot 2026-12-21: an HTTP 500 page mid-category was read as a challenge."""
    pages = [httpx.Response(500, text="<html>Internal error</html>",
                            headers={"content-type": "text/html"})]

    def handler(request: httpx.Request) -> httpx.Response:
        return pages.pop(0) if pages else httpx.Response(200, json=[])

    client = _hemkop(handler)
    waits = _record(client)
    raw = await client._request("GET", "/c/skafferi", kind="catalog_page")
    assert raw.http_status == 200
    assert waits == [30.0]


async def test_hemkop_server_error_page_is_stored_without_its_content() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="<html>trace-secret</html>",
                              headers={"content-type": "text/html"})

    client = HemkopClient(
        requests_per_second=10_000, retry_policy=RetryPolicy(attempts=1),
        outage_retry_delays=(),
        client=httpx.AsyncClient(base_url="https://public.example",
                                 transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(HemkopHttpError) as caught:
        await client._request("GET", "/c/skafferi", kind="catalog_page")
    assert caught.value.raw.payload == b'{"reason":"server_error_page"}'
    assert caught.value.raw.content_type == "application/json"
    assert caught.value.raw.kind == "catalog_page"


@pytest.mark.parametrize(("status", "body"), [
    (500, b"<html>Verify you are human</html>"),
    (503, b"<html>/cdn-cgi/challenge-platform/ x</html>"),
    (403, b"<html>plain</html>"),
    (200, b"<html>login</html>"),
])
async def test_hemkop_real_refusals_still_stop_at_once(status, body) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(status, content=body, headers={"content-type": "text/html"})

    client = _hemkop(handler)
    waits = _record(client)
    with pytest.raises(HemkopAccessChallenge) as caught:
        await client._request("GET", "/c/skafferi", kind="catalog_page")
    assert waits == [] and calls["n"] == 1
    assert caught.value.raw.payload == b'{"reason":"access_challenge"}'
    assert f"HTTP {status}," in str(caught.value)
