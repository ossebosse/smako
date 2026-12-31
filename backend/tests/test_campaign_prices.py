"""Prices for only the campaign items on a list, in shops without ordinary prices (owner request 2026-12-31)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from app.models.personal import ExtraNeed
from app.models.recipe import RecipeIngredient
from app.services import campaign_prices, campaign_recipes, store_map

from backend.tests.test_personal_planning_v2 import (
    NOW,
    Settings,
    key_for,
    prepared,
    product,
    recipe,
)
from backend.tests.test_store_map import api, deal  # noqa: F401 - api is a fixture

SETTINGS = Settings(price_provider="mock", complete_recipes_enabled=True)


def row(name, quantity, unit="g"):
    return SimpleNamespace(name=name, quantity=quantity, unit=unit)


def dish(base, *ingredients):
    design = SimpleNamespace(base_id=base, variant_id="a", version="1")
    return SimpleNamespace(name=base, servings=2, design=design,
                           ingredients=[RecipeIngredient(name=n, canonical_name=c, quantity=q, unit=u) for n, c, q, u in ingredients])


@pytest.fixture
def shops(monkeypatch):
    """ICA and Coop: minced meat on campaign in both, crushed tomatoes only at the ordinary price."""
    p = prepared(product("Nötfärs 12 %", 500, "g", 70, identity="f", store="ica", offers=[deal(100, 2)]),
                 product("Nötfärs 10 %", 500, "g", 75, identity="f2", store="coop", offers=[deal(45)]),
                 product("Krossade tomater", 400, "g", 12, identity="t", store="ica"))
    at = {x.product_id: i for i, x in enumerate(p.universe.products)}
    dishes = (dish("Biffar", ("nötfärs", "nötfärs", 400, "g"), ("krossade tomater", "krossade tomater", 400, "g")),
              dish("Soppa", ("färs", "nötfärs", 200, "g")))
    monkeypatch.setattr(campaign_recipes, "library", lambda: dishes)
    monkeypatch.setattr("app.services.ingredient_preparations.method_for", lambda recipe, name: None)
    Need = campaign_recipes.Need
    monkeypatch.setitem(campaign_recipes._links, id(p), campaign_recipes.Links(p.universe.universe_id, (
        Need("nötfärs", "g", ((0, 0), (1, 0)), ("ica", "coop"), ((at["f"], 500.0, (70.0, 100.0, 170.0), 1), (at["f2"], 500.0, (45.0, 90.0), 1))),
        Need("krossade tomater", "g", ((0, 5),), ("ica",), ((at["t"], 400.0, (12.0,), 1),))), {}))
    store_map._cache.clear()
    return p


def priced(p, rows, **kwargs):
    kwargs.setdefault("recipe_ids", ("Biffar:1:a",))
    return campaign_prices.prices(p, SETTINGS, rows, **kwargs)["rows"]


def test_only_the_goods_on_campaign_in_the_chosen_shop_get_a_price(shops):
    [meat] = priced(shops, [row("krossade tomater", 400), row("nötfärs", 400)], store_ids=["ica"])
    # "2 för 100" when one would do is told, but nobody has to buy more than the list needs.
    assert (meat["row"], meat["store_id"], meat["name"], meat["total"], meat["deal"]) == (1, "ica", "Nötfärs 12 %", None, {"packages": 2, "price": 100, "needed": 1})
    assert meat["valid_to"] and not meat["member"] and not meat["estimated"]


def test_the_cheapest_campaign_wins_unless_the_item_was_picked_on_the_map(shops):
    rows = [row("nötfärs", 400)]
    assert priced(shops, rows, store_ids=["ica", "coop"])[0]["store_id"] == "coop"
    pick = SimpleNamespace(store_id="ica", product_key=key_for(shops, "Nötfärs 12 %"))
    # Chosen for its campaign, so its two packages are what it costs.
    [meat] = priced(shops, rows, store_ids=["ica", "coop"], picks=[pick])
    assert (meat["store_id"], meat["packages"], meat["total"], meat["deal"]) == ("ica", 2, 100, None)


def test_goods_sold_only_in_a_group_are_told_when_one_would_do(planner):
    """Measured on Malmö's prices of 2026-10-23: 8 g of garlic became four jars for 60 kr."""
    p = prepared(product("mjölk 3 %", 1000, "ml", None, store="ica", offers=[deal(40, 4)]))
    own = recipe(ingredients=[RecipeIngredient(name="mjölk", quantity=200, unit="ml")])
    [milk] = priced(p, [row("mjölk", 200, "ml")], recipe_ids=(), recipes=[own], store_ids=["ica"])
    assert (milk["total"], milk["deal"]) == (None, {"packages": 4, "price": 40, "needed": 1})
    [milk] = priced(p, [row("mjölk", 3500, "ml")], recipe_ids=(), recipes=[own], store_ids=["ica"])
    assert (milk["total"], milk["packages"], milk["deal"]) == (40, 4, None)


def test_enough_for_the_campaign_gets_its_price(shops):
    [meat] = priced(shops, [row("nötfärs", 900)], store_ids=["ica"])
    assert (meat["packages"], meat["total"], meat["deal"]) == (2, 100, None)


def test_a_row_shared_by_two_recipes_counts_both_amounts(shops):
    found = priced(shops, [row("nötfärs", 800)], store_ids=["coop"])
    assert (found[0]["packages"], found[0]["total"]) == (2, 90)


def test_what_cannot_be_priced_honestly_has_no_price(shops):
    assert priced(shops, [row("nötfärs", 400)], store_ids=["willys"]) == []
    assert priced(shops, [row("nötfärs", 400, "ml")], store_ids=["coop"]) == []
    assert priced(shops, [row("nötfärs", 400)], store_ids=["coop"], recipe_ids=("Okänd:1:a",)) == []
    campaign_recipes._links.pop(id(shops))
    assert campaign_prices.prices(shops, SETTINGS, [row("nötfärs", 400)], recipe_ids=("Biffar:1:a",), store_ids=["coop"]) == {"ready": False, "rows": [], "extras": []}


def test_more_than_the_household_limit_has_no_price(shops, monkeypatch):
    links = campaign_recipes._links[id(shops)]
    meat, tomatoes = links.needs
    at, size, totals, group = meat.prices[1]
    one_each = campaign_recipes.Need("nötfärs", "g", meat.recipes, meat.stores, ((at, size, (totals[0], None), group),))
    monkeypatch.setitem(campaign_recipes._links, id(shops), campaign_recipes.Links(shops.universe.universe_id, (one_each, tomatoes), {}))
    assert priced(shops, [row("nötfärs", 400)], store_ids=["coop"])[0]["total"] == 45
    assert priced(shops, [row("nötfärs", 800)], store_ids=["coop"]) == []


def test_allergies_hide_a_campaign_whose_contents_are_unknown(shops):
    assert priced(shops, [row("nötfärs", 400)], store_ids=["coop"], choices=store_map.MapChoices(allergies=["mjölk"])) == []


@pytest.fixture
def planner(monkeypatch):
    """The planner with this file's shelf only: no stored product facts, today as the campaigns are.
    The register of the recipe library is worked out but not saved: thousands of files, new for each change of code."""
    from app.services import meal_prepared_artifacts, personal_planner

    monkeypatch.setattr(meal_prepared_artifacts, "atomic_write", lambda path, data: None)
    real = personal_planner.PersonalPlanner
    monkeypatch.setattr(personal_planner, "PersonalPlanner", lambda *a, **kw: real(*a, facts={}, now=planner_time(), **kw))


def planner_time():
    return datetime.now(UTC)


def test_an_ordinary_price_is_never_called_a_campaign(planner, monkeypatch):
    """When the checkout does not take the campaign, here for its date, the item gets no price."""
    monkeypatch.setitem(globals(), "planner_time", lambda: NOW)
    p = prepared(product("mjölk 3 %", 1000, "ml", 15, store="ica", offers=[deal(12)]))
    own = recipe(ingredients=[RecipeIngredient(name="mjölk", quantity=200, unit="ml")])
    assert priced(p, [row("mjölk", 200, "ml")], recipe_ids=(), recipes=[own], store_ids=["ica"]) == []


def test_a_persons_own_recipe_gets_the_planners_products_for_it(planner):
    p = prepared(product("mjölk 3 %", 1000, "ml", 15, store="ica", offers=[deal(12)]), product("ägg", 10, "st", 30, store="ica"))
    own = recipe(ingredients=[RecipeIngredient(name="mjölk", quantity=200, unit="ml")])
    [milk] = priced(p, [row("mjölk", 200, "ml")], recipe_ids=(), recipes=[own], store_ids=["ica"])
    assert (milk["name"], milk["packages"], milk["total"]) == ("mjölk 3 %", 1, 12)


def test_a_persons_own_goods_on_campaign_get_a_price_too(planner):
    p = prepared(product("mjölk 3 %", 1000, "ml", 15, store="ica", offers=[deal(12)]), product("mjölk 1,5 %", 1000, "ml", 9, store="ica"),
                 product("havregryn", 1000, "g", 20, store="ica"))
    wanted = [ExtraNeed(id="m", query="mjölk", quantity=1500, unit="ml", confirmed=True), ExtraNeed(id="h", query="havregryn", quantity=500, unit="g", confirmed=True)]
    found = campaign_prices.prices(p, SETTINGS, [], extras=wanted, store_ids=["ica"])
    # The cheaper milk is not on campaign, and here only the campaigns have a price.
    assert [(r["extra"], r["name"], r["packages"], r["total"]) for r in found["extras"]] == [("m", "mjölk 3 %", 2, 24)]


def test_the_list_is_priced_through_the_api(api, planner, monkeypatch):  # noqa: F811
    from app.api import store_map as map_api

    monkeypatch.setattr(map_api, "get_settings", lambda: SETTINGS)
    own = recipe(ingredients=[RecipeIngredient(name="mjölk", quantity=200, unit="ml")]).model_dump(mode="json")
    body = {"postal_code": "22350", "store_ids": ["ica"], "rows": [{"name": "mjölk", "quantity": 200, "unit": "ml"}, {"name": "bröd", "quantity": 100, "unit": "g"}],
            "recipes": [own]}
    answer = api.post("/api/store-map/campaign-prices", json=body)
    assert answer.status_code == 200, answer.text
    assert [(r["row"], r["store_id"], r["total"]) for r in answer.json()["rows"]] == [(0, "ica", 12)]
    assert api.post("/api/store-map/campaign-prices", json={**body, "store_ids": []}).status_code == 422
