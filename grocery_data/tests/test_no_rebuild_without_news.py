"""A retried shop that gives nothing new must not rebuild an identical price list (2026-12-25)."""

from datetime import timedelta

import pytest

from deploy.scripts import run_daily_refresh as runner
from grocery_data import __main__ as grocery_cli
from grocery_data.tests.test_failed_stores_retry_soon import local
from grocery_data.tests.test_managed_refresh_cli import (
    _args,
    _collection,
    _patch_managed_runtime,
    _UniverseStore,
)

NOW = local(2026, 12, 25, 7, 17)


@pytest.fixture
def published(monkeypatch):
    monkeypatch.setenv("BUILD_ID", "one")
    plan = {"source_fingerprint": "same", "due_sources": [], "reasons": ["coop_municipal_work_due"]}
    return plan, {"published_sources": "same", "published_basis": runner._publication_basis(NOW)}


def test_a_campaign_retry_the_same_day_may_keep_the_price_list(published):
    plan, state = published
    assert runner._reusable_fingerprint(plan, state, NOW) == "same"


@pytest.mark.parametrize("change", [
    {"plan": {"due_sources": ["hemkop"]}},
    {"plan": {"bootstrap": True}},
    {"plan": {"source_fingerprint": "other"}},
    {"plan": {"reasons": ["campaign_transition"]}},
    {"plan": {"reasons": ["source_promotion_pending_publication"]}},
    {"state": {"pending_runtime": {"universe_id": "u"}}},
    {"state": {"published_basis": None}},
    {"state": {"published_sources": None}},
    {"now": NOW + timedelta(days=1)},
    {"build": "two"},
    {"build": ""},
])
def test_anything_that_can_change_prices_still_builds(published, monkeypatch, change):
    plan, state = published
    if "build" in change:
        monkeypatch.setenv("BUILD_ID", change["build"])
    assert runner._reusable_fingerprint(
        {**plan, **change.get("plan", {})}, {**state, **change.get("state", {})}, change.get("now", NOW)
    ) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("published_value", "after_fetch", "active", "builds"), [
    ("same", "same", True, 0),
    ("same", "new campaign", True, 1),
    ("", "same", True, 1),
    ("same", "same", False, 1),
    ("same", None, True, 1),  # an unreadable plan builds as before
])
async def test_refresh_builds_only_when_the_fetch_gave_something(
    monkeypatch, tmp_path, published_value, after_fetch, active, builds,
):
    monkeypatch.setenv(runner.PUBLISHED_FINGERPRINT_ENV, published_value)

    def plan(*, now, environment=None):
        if after_fetch is None:
            raise OSError("unreadable")
        return {"source_fingerprint": after_fetch}

    monkeypatch.setattr(runner, "demand_refresh_plan", plan)
    store = _UniverseStore(initial={"lund": b"active"} if active else None)
    calls: list[str] = []
    emitted = _patch_managed_runtime(monkeypatch, tmp_path, store=store,
                                     collection=_collection(["Lund"]), build_calls=calls)
    await grocery_cli._daily_refresh(_args(tmp_path, ["Lund"]))
    assert len(calls) == builds
    assert emitted[0]["price_universes"][0]["build_skipped_reason"] == (
        None if builds else "sources_unchanged")
