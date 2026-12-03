"""A replaced price universe leaves the process caches at once (2026-12-03)."""
from __future__ import annotations

import gc

import pytest
from app.services import (
    generic_items,
    meal_prepared_artifacts,
    owner_product_approvals,
    personal_source_facts,
    universe_retirement,
)
from app.services.price_universe_runtime import PreparedPriceUniverseManager

from backend.tests.test_price_universe_runtime import _build_prepared


def _held(products) -> bool:
    return any(
        entry is products
        for entry in (
            *(index.products for index in generic_items._INDEXES.values()),
            *(index.products for index in generic_items._SAME.values()),
            *(held for held, _ in meal_prepared_artifacts._INVENTORY_DIGESTS.values()),
            *(held for held, _ in owner_product_approvals._POSITIONS.values()),
        )
    )


@pytest.mark.asyncio
async def test_replaced_universe_leaves_the_product_caches(monkeypatch):
    _, old, _, _ = await _build_prepared()
    _, new, _, _ = await _build_prepared(snapshot_id="snapshot-2")
    _, other_area_like, _, _ = await _build_prepared(snapshot_id="snapshot-3")
    manager = PreparedPriceUniverseManager()
    manager.activate(old)
    for prepared in (old, other_area_like):
        generic_items.generic_item_index(prepared)
        generic_items.same_product_index(prepared)
        meal_prepared_artifacts._inventory_digest(prepared.universe.products)
        owner_product_approvals._POSITIONS[id(prepared.universe.products)] = (prepared.universe.products, {})
    assert _held(old.universe.products)

    assert manager.activate(new) is old

    assert not _held(old.universe.products)
    # Entries of a universe that was not replaced stay, as before.
    assert generic_items.generic_item_index(other_area_like) is generic_items.generic_item_index(other_area_like)
    assert _held(other_area_like.universe.products)


@pytest.mark.asyncio
async def test_replaced_universe_leaves_the_facts_caches():
    _, old, _, _ = await _build_prepared()
    _, new, _, _ = await _build_prepared(snapshot_id="snapshot-2")
    uid = old.universe.universe_id
    personal_source_facts._RETAINED_CACHE[(id(old), uid, ())] = (float("inf"), {"facts": 1})
    personal_source_facts._RETAINED_CACHE[(id(new), new.universe.universe_id, ())] = (float("inf"), {"facts": 2})
    personal_source_facts._CACHE[("db", "raw", uid, "v", "r")] = {"projected": 1}
    try:
        universe_retirement.retire(old)
        assert (id(old), uid, ()) not in personal_source_facts._RETAINED_CACHE
        assert ("db", "raw", uid, "v", "r") not in personal_source_facts._CACHE
        assert (id(new), new.universe.universe_id, ()) in personal_source_facts._RETAINED_CACHE
    finally:
        personal_source_facts._RETAINED_CACHE.pop((id(new), new.universe.universe_id, ()), None)


def test_a_failing_hook_never_stops_the_others(monkeypatch, caplog):
    seen = []
    monkeypatch.setattr(universe_retirement, "_HOOKS", [lambda p: 1 / 0, seen.append])
    universe_retirement.retire("old")
    assert seen == ["old"] and "universe_retire_hook_failed" in caplog.text
    gc.collect()
