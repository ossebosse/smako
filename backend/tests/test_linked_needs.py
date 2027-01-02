"""What is written with the list answers exactly as a look-up does (owner request 2027-01-02)."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from app.config import Settings
from app.services import (
    external_recipe_facts,
    linked_needs,
    personal_planner,
    price_list_on_disk,
    receipt_prices,
    recipe_costs,
    store_map,
)
from app.services.campaign_recipes import Links
from app.services.linked_recipe_costs import Pricer, as_recipe
from app.services.personal_source_facts import FactsCollection
from app.services.planner_shared_cache import SHARED_RESOLUTION

from backend.tests.test_personal_planning_v2 import NOW, prepared, product
from backend.tests.test_store_map import deal

GTIN = "7310865004703"
SHOPS = ("ica", "willys", "coop")
# 2026-09-01 is the lists' day; the campaigns begin and end around it.
DAY = NOW.date()
SITE = "https://www.arla.se/recept/"


def offer(price, *days, packages=1):
    return deal(price, packages).model_copy(update={"valid_from": DAY + timedelta(days=days[0]),
                                                    "valid_to": DAY + timedelta(days=days[1])})


@pytest.fixture
def whole():
    return prepared(
        *(product("Mjölk 3 %", 1000, "ml", 15 + n, identity=f"m{n}", store=shop, gtin=GTIN) for n, shop in enumerate(SHOPS)),
        product("Mjölk 1,5 %", 1000, "ml", 14, identity="now", store="ica", offers=[offer(9, -3, 2)]),
        product("Mjölk Lätt", 1000, "ml", 14, identity="soon", store="willys", offers=[offer(5, 2, 9)]),
        product("Mjölk Eko", 1000, "ml", None, identity="only", store="coop", offers=[offer(4, 2, 9)],
                coverage="offers_only"),
        product("Vetemjöl", 1000, "g", 20, identity="v1", store="ica"),
        product("Vetemjöl", 2000, "g", 30, identity="v2", store="willys"),
        product("Smör", 500, "g", 60, identity="s1", store="ica"),
        product("Smör 75%", 500, "g", 30, identity="s2", store="willys"),
        product("Socker", 1000, "g", 20, identity="u", store="ica"),
        product("Ägg 12-p M/L", 12, "st", 40, identity="e", store="ica").model_copy(
            update={"category": "Mejeri, ost & ägg > Ägg"}))


@pytest.fixture
def when(monkeypatch):
    """The day on which the planner asks; also nobody's look-ups from before."""
    day = [NOW]
    planner = personal_planner.PersonalPlanner
    monkeypatch.setattr(personal_planner, "PersonalPlanner", lambda *a, **kw: planner(*a, **{"now": day[0], "facts": {}, **kw}))

    def set_day(days=0):
        day[0] = NOW + timedelta(days=days)
        SHARED_RESOLUTION.clear()
        recipe_costs._checkouts.clear()
    set_day()
    return set_day


@pytest.fixture
def saved(tmp_path, monkeypatch):
    rows = {"pannkakor": ["4 dl mjölk", "2 dl vetemjöl", "50 g smör", "3 äggulor"], "sås": ["2 dl mjölk", "1 dl vetemjöl", "25 g smör", "1 äggula"],
            "kaka": ["100 g socker", "12 dl mjölk"]}
    path = tmp_path / "external-recipes.json"
    path.write_text(json.dumps({"schema": external_recipe_facts.SCHEMA, "recipes": {
        SITE + name: {"url": SITE + name, "site": "Arla", "name": name, "servings": 4, "total_minutes": 30,
                      "lines": lines, "read_on": "2027-01-01"} for name, lines in rows.items()}}), encoding="utf-8")
    monkeypatch.setenv("SMAKO_EXTERNAL_RECIPES", str(path))
    return [external_recipe_facts.draft(SITE + name) for name in rows]


def settings(tmp_path):
    return Settings(price_provider="mock", complete_recipes_enabled=True, plan_store_path=tmp_path / "plans.sqlite3")


def on_disk(whole, tmp_path):
    path = tmp_path / "list.tables"
    price_list_on_disk.write(path, whole, facts=FactsCollection({}), links=Links(whole.universe.universe_id, (), {}),
                             source_sha256="a" * 64, linked=linked_needs.build(whole, settings(tmp_path)))
    return price_list_on_disk.open_list(path, source_sha256="a" * 64)


def needs(area, tmp_path, drafts, choices=None, servings=4):
    pricer = Pricer(area, settings(tmp_path), choices or store_map.MapChoices())
    return [[(n.ingredient, n.unit, [(p, s, t[:1], g) for p, s, t, g in n.prices]) for n in pricer.needs(as_recipe(d, servings)[0])]
            for d in drafts]


@pytest.mark.parametrize("days", [0, 1, 3, 12])
def test_the_answer_is_the_same_on_every_day(whole, tmp_path, when, saved, days):
    read = on_disk(whole, tmp_path)
    assert len(read.ahead.linked) == 3  # Only the cake has sugar.
    when(days)
    looked_up = needs(whole, tmp_path, saved)
    when(days)
    assert needs(read, tmp_path, saved) == looked_up
    milk = {row[0]: row[2] for row in looked_up[0]}["mjölk"]
    prices = {read.universe.products[p].product_id: totals[0] for p, _, totals, _ in milk}
    assert (prices["now"], prices["soon"], prices.get("only")) == {
        0: (9, 14, None), 1: (9, 14, None), 3: (14, 5, 4), 12: (14, 14, None)}[days]


def test_only_what_has_a_campaign_is_looked_up(whole, tmp_path, when, saved, monkeypatch):
    read = on_disk(whole, tmp_path)
    when()
    asked, resolve = [], personal_planner.PersonalPlanner(
        Pricer(read, settings(tmp_path), store_map.MapChoices()).planner.request, settings(tmp_path), read,
        {"id": "x", "revision": 0, "profile": None, "items": [], "reservations": {}, "events": {}}).__class__.resolve
    monkeypatch.setattr(Pricer(read, settings(tmp_path), store_map.MapChoices()).planner.__class__, "resolve",
                        lambda self, name, *a, **kw: asked.append((name, len(kw.get("only") or ()))) or resolve(self, name, *a, **kw))
    needs(read, tmp_path, saved[:2])
    # Egg yolk is made from eggs by rules of its own, so it is looked up.
    assert set(asked) == {("mjölk", 3), ("äggula", 0), ("ägg", 0)}
    asked.clear()
    needs(read, tmp_path, saved[2:])  # Too few recipes have sugar, so it is looked up.
    assert ("socker", 0) in asked


@pytest.mark.parametrize("gone", SHOPS)
def test_a_shop_without_fresh_prices_is_left_out(whole, tmp_path, when, saved, monkeypatch, gone):
    """Without ICA's butter the leaner spread is all there is, as when everything is looked up."""
    from app.services import background_work

    read, ask = on_disk(whole, tmp_path), background_work.plain_request
    monkeypatch.setattr(background_work, "plain_request", lambda area: (request := ask(area)).model_copy(
        update={"allowed_store_ids": [s for s in request.allowed_store_ids if s != gone]}))
    when()
    looked_up = needs(whole, tmp_path, saved)
    when()
    found = needs(read, tmp_path, saved)
    assert found == looked_up
    butter = [read.universe.products[p].product_id for p, *_ in found[0][2][2]]
    assert found[0][2][0] == "smör" and butter == (["s2"] if gone == "ica" else ["s1"])


def test_a_price_from_a_receipt_goes_before_the_written_one(whole, tmp_path, when, saved, monkeypatch):
    read, code = on_disk(whole, tmp_path), receipt_prices.gtin_key(GTIN)
    entry = {"name": "MJÖLK", "price": 7.0, "last_seen": DAY, "store": "Coop", "persistent": True,
             "forget_after": DAY + timedelta(days=3650), "temporary_until": DAY}
    monkeypatch.setattr(receipt_prices, "_state", lambda: {"version": 4, "prices": {("coop", code): entry}, "items": {}})
    when()
    looked_up = needs(whole, tmp_path, saved)
    when()
    found = needs(read, tmp_path, saved)
    assert found == looked_up
    assert {read.universe.products[p].product_id: t[0] for p, _, t, _ in found[0][0][2]}["m2"] == 7


def test_an_item_known_only_from_a_receipt_is_found(whole, tmp_path, when, saved, monkeypatch):
    """ICA's prices are too old when the list is written, and a receipt shows that Willys sells ICA's butter."""
    from app.services import background_work

    ask, code = background_work.plain_request, receipt_prices.gtin_key("7310865001818")
    monkeypatch.setattr(background_work, "plain_request", lambda area: ask(area).model_copy(
        update={"allowed_store_ids": ["willys", "coop"]}))
    products = [p.model_copy(update={"gtin": "7310865001818"}) if p.product_id == "s1" else p for p in whole.universe.products]
    whole = prepared(*products)
    read = on_disk(whole, tmp_path)
    assert read.ahead.linked_shops == {"willys", "coop"}
    entry = {"name": "SMÖR", "price": 44.0, "last_seen": DAY, "store": "Willys", "persistent": True,
             "forget_after": DAY + timedelta(days=3650), "temporary_until": DAY}
    monkeypatch.setattr(receipt_prices, "_state", lambda: {"version": 5, "prices": {}, "items": {code: {"willys": entry}}})
    when()
    looked_up = needs(whole, tmp_path, saved)
    when()
    found = needs(read, tmp_path, saved)
    assert found == looked_up
    assert {read.universe.products[p].product_id: t[0] for p, _, t, _ in found[0][2][2]}["s1"] == 44


def test_a_shop_that_was_not_written_is_looked_up(whole, tmp_path, when, saved, monkeypatch):
    from app.services import background_work

    ask = background_work.plain_request
    with monkeypatch.context() as at_writing:
        at_writing.setattr(background_work, "plain_request", lambda area: ask(area).model_copy(
            update={"allowed_store_ids": ["willys", "coop"]}))
        read = on_disk(whole, tmp_path)
    when()
    looked_up = needs(whole, tmp_path, saved)
    when()
    assert needs(read, tmp_path, saved) == looked_up
    assert "ica" in {whole.universe.products[p].store_id for need in looked_up[0] for p, *_ in need[2]}


def test_who_avoids_something_is_looked_up_for(whole, tmp_path, when, saved):
    read, choices = on_disk(whole, tmp_path), store_map.MapChoices(exclusions=["smör"])
    when()
    looked_up = needs(whole, tmp_path, saved, choices)
    when()
    pricer = Pricer(read, settings(tmp_path), choices)
    assert pricer.ready.prices("mjölk", "ml", 100, as_recipe(saved[0], 4)[0]) is None
    assert needs(read, tmp_path, saved, choices) == looked_up


def test_more_than_any_saved_recipe_asks_for_is_looked_up(whole, tmp_path, when, saved):
    read = on_disk(whole, tmp_path)
    pricer, recipe = Pricer(read, settings(tmp_path), store_map.MapChoices()), as_recipe(saved[0], 4)[0]
    assert pricer.ready.prices("mjölk", "ml", 2_400, recipe)  # The cake for eight.
    assert pricer.ready.prices("mjölk", "ml", 2_401, recipe) is None


def test_a_list_without_the_saved_recipes_answers_as_before(whole, tmp_path, when, saved, monkeypatch):
    monkeypatch.setenv("SMAKO_EXTERNAL_RECIPES", str(tmp_path / "none.json"))
    read = on_disk(whole, tmp_path)
    assert len(read.ahead.linked) == 0
    when()
    looked_up = needs(whole, tmp_path, saved)
    when()
    assert needs(read, tmp_path, saved) == looked_up
