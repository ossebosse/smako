"""Plans read only the chosen shops once a list's shops are saved (owner decision 2026-12-27)."""
from __future__ import annotations

import os
import time

import pytest
from app.api import plan
from app.config import Settings
from app.models.personal import ExtraNeed
from app.services import (
    campaign_recipes,
    chosen_shops,
    personal_source_facts,
    price_list_saved,
    universe_retirement,
)
from app.services import planner_processes as pp
from app.services.personal_source_facts import FactsCollection

from backend.tests.test_personal_planning_v2 import prepared, product, request, run, state


@pytest.fixture
def whole(tmp_path, monkeypatch):
    universe = prepared(product("Mjölk", 1000, "ml", 12, store="ica"), product("Mjölk", 1000, "ml", 9, store="coop"),
                        product("Bröd", 500, "g", 25, store="willys"))
    monkeypatch.setenv("SMAKO_PREPARED_SNAPSHOT_ROOT", str(tmp_path))
    monkeypatch.setenv("SMAKO_SAVED_SHOP_AREAS", "city:lund")
    monkeypatch.setattr(personal_source_facts, "cached_retained_facts", lambda _p: FactsCollection({}))
    monkeypatch.setitem(campaign_recipes._links, id(universe), campaign_recipes.Links(universe.universe.universe_id, (), {}))
    monkeypatch.setattr(pp, "memory_for", lambda _size: True)
    yield universe
    universe_retirement.retire(universe)
    chosen_shops._open.clear()


def milk(*shops):
    return request(extras=[ExtraNeed(query="mjölk", quantity=500, unit="ml", confirmed=True)]).model_copy(
        update={"allowed_store_ids": list(shops)})


def in_a_plan_process(monkeypatch):
    monkeypatch.setattr(pp, "_parent_channel", (0, 0))


def test_a_plan_process_reads_the_chosen_shops_and_answers_as_the_whole_list(whole, monkeypatch):
    chosen_shops.save(whole)
    saved = chosen_shops.saved_for(whole)
    assert chosen_shops.of_request(whole, milk("ica"), saved) is whole  # In the app itself.
    in_a_plan_process(monkeypatch)
    part = chosen_shops.of_request(whole, milk("ica"), saved)
    assert {p.store_id for p in part.universe.products} == {"ica"}
    assert chosen_shops.of_request(whole, milk("ica"), saved) is part  # Kept for the next plan.
    plans = [run(p, milk("ica")) for p in (whole, part)]
    assert plans[0].optimized_basket == plans[1].optimized_basket and plans[1].optimized_basket.total == 12
    # A saved plan is compared with the published list, which is the same one.
    assert plans[1].data.price_universe_id == whole.universe.universe_id == plans[0].data.price_universe_id
    assert chosen_shops.of_request(whole, milk(), saved) is whole  # No shops named: all of them.


def test_the_whole_list_is_used_when_the_saved_shops_cannot_be(whole, monkeypatch):
    in_a_plan_process(monkeypatch)
    assert chosen_shops.saved_for(whole) is None
    assert chosen_shops.of_request(whole, milk("ica"), None) is whole
    chosen_shops.save(whole)
    saved = chosen_shops.saved_for(whole)
    for file in price_list_saved.Path(saved[0]).glob("*.pickle"):
        if file.name != "frame.pickle":
            file.write_bytes(b"")
    assert chosen_shops.of_request(whole, milk("ica"), saved) is whole
    assert chosen_shops.of_request(whole, milk("another town"), saved) is whole
    monkeypatch.setattr(personal_source_facts, "_source_fingerprint", lambda: "changed since")
    assert chosen_shops.saved_for(whole) is None  # The saved shops have the older product facts.


def test_only_the_named_areas_are_saved_and_a_replaced_list_is_forgotten(whole, monkeypatch, tmp_path):
    for areas in ("", "city:malmö"):
        monkeypatch.setenv("SMAKO_SAVED_SHOP_AREAS", areas)
        chosen_shops.save(whole)
        assert chosen_shops.saved_for(whole) is None and not (tmp_path / "shops").exists()
    monkeypatch.setenv("SMAKO_SAVED_SHOP_AREAS", "all")
    chosen_shops.save(whole)
    assert chosen_shops.saved_for(whole) is not None
    universe_retirement.retire(whole)
    assert chosen_shops.saved_for(whole) is None


def test_a_list_that_cannot_be_saved_does_no_harm(whole, monkeypatch):
    monkeypatch.setattr(price_list_saved, "save", lambda *_a, **_k: 1 / 0)
    chosen_shops.save(whole)
    assert chosen_shops.saved_for(whole) is None


def test_a_changed_plan_can_run_in_a_warm_process_too(whole, monkeypatch):
    chosen_shops.save(whole)
    in_a_plan_process(monkeypatch)
    monkeypatch.setattr(plan.GLOBAL_PREPARED_PRICE_UNIVERSES, "get_for_request", lambda *_a: whole)
    seen = {}

    class Planner:
        def __init__(self, request, settings, prepared, state, **named):
            seen.update(shops={p.store_id for p in prepared.universe.products}, **named)

        def create(self, **named):
            return {**seen, **named}

    monkeypatch.setattr("app.services.personal_planner.PersonalPlanner", Planner)
    name, payload = plan.warm_personal(milk("coop"), Settings(price_provider="mock"), whole, state(),
                                       chosen_shops.saved_for(whole), plan_id="p", replace_slot="s")
    assert pp._WARM_RUNNERS[name](payload) == {"shops": {"coop"}, "plan_id": "p", "replace_slot": "s"}


@pytest.mark.skipif(not pp._fork_supported(), reason="fork")
def test_work_aside_runs_in_a_copy_and_its_failure_is_nothing():
    here = os.getpid()
    assert pp.run_aside(os.getpid, timeout=30) != here
    assert pp.run_aside(lambda: 1 / 0, timeout=30) is None
    started = time.monotonic()
    assert pp.run_aside(lambda: time.sleep(60), timeout=1) is None and time.monotonic() - started < 20
