"""Every size of a dish is shown with its own name and price (owner decision 2026-12-31)."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.models.recipe import RecipeIngredient
from app.services import campaign_recipes, recipe_costs, recipe_sizes, store_map

from backend.tests.test_meal_suggestions import added
from backend.tests.test_meal_suggestions import area as week_area  # noqa: F401
from backend.tests.test_personal_planning_v2 import prepared, product
from backend.tests.test_store_map import deal

CORE = Path(__file__).parents[1] / "app/static/next/core.js"


def recipe(base, variant, *names, name=None):
    design = SimpleNamespace(base_id=base, variant_id=variant, version="1", meal_types=["dinner"], cuisines=["swedish"], active_minutes=20,
                             content_source=None, total_minutes=30, estimated_minutes=30, waiting_minutes=0, scaled_from=None,
                             vegetarian=False, fish=False)
    return SimpleNamespace(name=name or base, ingredients=[RecipeIngredient(name=n, quantity=100, unit="g") for n in names],
                           design=design, servings=2)


@pytest.mark.parametrize(("variant", "expected"), [
    ("simple", ("", "simple")), ("base", ("", "base")), ("6e8c5a64-simple", ("6e8c5a64", "simple")), ("tomato-extended", ("tomato", "extended")),
    ("creme-fraiche", ("creme-fraiche", "base")), ("creme-fraiche-protein", ("creme-fraiche", "protein")), ("th02-kyckling", ("th02-kyckling", "base")),
])
def test_a_variant_is_a_filling_and_a_size(variant, expected):
    assert recipe_sizes.split(variant) == expected


def test_another_filling_is_not_a_size_and_a_single_size_has_no_name():
    library = (recipe("rösti", "a-extended"), recipe("rösti", "a-simple"), recipe("rösti", "b-simple"), recipe("soppa", "base"))
    assert recipe_sizes.siblings(library[0], library) == {"simple": 1, "extended": 0}
    assert [recipe_sizes.size_of(r, library) for r in library] == ["extended", "simple", None, None]


def test_every_size_in_the_library_has_a_name_people_see():
    library = campaign_recipes.library()
    used = {size for sizes in recipe_sizes.of_library(library).values() for size in sizes}
    names = dict(re.findall(r'(\w+): "([^"]+)"', re.search(r"const SIZES = \{(.+?)\};", CORE.read_text(encoding="utf-8"))[1]))
    assert used <= set(names) == set(recipe_sizes.ORDER)
    assert len(set(names.values())) == len(names)
    jacob = next(r for r in library if r.design.base_id == "smako-swedish-flygande-jacob")
    assert list(recipe_sizes.siblings(jacob, library)) == ["simple", "standard", "extended"]


@pytest.fixture
def jacob(monkeypatch):
    """A dish in three sizes; the smallest shop has nothing but what the smallest size needs."""
    p = prepared(product("Kyckling", 1000, "g", 60, identity="k", store="hemkop", offers=[deal(50)]),
                 product("Kyckling", 1000, "g", 70, identity="k2", store="ica"))
    library = (recipe("Jacob", "standard", "kyckling", "fläsk"), recipe("Jacob", "simple", "kyckling"),
               recipe("Jacob", "extended", "kyckling", "fläsk", "morot"))
    monkeypatch.setattr(campaign_recipes, "library", lambda: library)
    monkeypatch.setattr("app.services.recipe_search._summary", lambda r: {"name": r.name, "size": recipe_sizes.size_of(r, library)})
    monkeypatch.setattr("app.services.recipe_popularity.popularity", lambda _base: 5)
    need = campaign_recipes.Need
    links = campaign_recipes.Links(p.universe.universe_id, (
        need("kyckling", "g", ((0, 0), (1, 0), (2, 0)), ("hemkop", "ica")), need("fläsk", "g", ((0, 0), (2, 0)), ("ica",)),
        need("morot", "g", ((2, 0),), ())), {("hemkop", "k"): (0,)})
    monkeypatch.setitem(campaign_recipes._links, id(p), links)
    prices = {0: 237.0, 1: 170.0, 2: 260.0}
    monkeypatch.setattr(recipe_costs.Prices, "of", lambda _self, number, _recipe, _ingredient: prices[number] and {
        "portion": prices[number] / 4, "total": prices[number], "servings": 2, "packages": None})
    store_map._suitable.cache_clear()
    store_map._cache.clear()

    def seen(*shops, **kwargs):
        store_map._cache.clear()
        found = store_map.recipes_for(p, "hemkop", "k", store_map.MapChoices(), 2, store_map.Shopping(store_ids=shops, max_stores=2), **kwargs)
        assert found["total"] == len(found["recipes"]) == 1
        return found["recipes"][0]

    yield seen, prices
    store_map._suitable.cache_clear()
    store_map._cache.clear()


def test_more_shops_never_make_the_shown_dish_dearer_and_every_size_can_be_chosen(jacob):
    """Owner report 2026-12-31: 205 kr in one shop became 271 kr with eight, for "the same" dish."""
    seen, _ = jacob
    one = seen("hemkop")
    assert (one["size"], one["price"]["total"], one["not_sold"]) == ("simple", 170.0, ["standard", "extended"])
    assert "sizes" not in one
    more = seen("hemkop", "ica")
    assert (more["size"], more["price"]["total"], more["not_sold"]) == ("simple", 170.0, ["extended"])
    assert [(s["size"], s["price"]["total"]) for s in more["sizes"]] == [("simple", 170.0), ("standard", 237.0)]


def test_the_cheapest_size_is_shown_first_and_the_smallest_when_no_price_is_known(jacob):
    seen, prices = jacob
    prices[0] = 150.0
    assert seen("hemkop", "ica", sort="price")["size"] == "standard"
    prices.update({0: None, 1: None})
    assert seen("hemkop", "ica")["size"] == "simple"


def test_a_suggestion_has_the_other_sizes_that_fit_with_their_prices(week_area, monkeypatch):  # noqa: F811
    library = campaign_recipes.library()
    small, big = library[0], library[1]  # Pasta with cream, and pasta with salmon.
    for r, size in ((small, "simple"), (big, "extended")):
        monkeypatch.setattr(r.design, "base_id", "Pasta")
        monkeypatch.setattr(r.design, "variant_id", size)
    monkeypatch.setattr("app.services.recipe_search._summary", lambda r: {"name": r.design.base_id, "size": recipe_sizes.size_of(r, library)})
    monkeypatch.setattr(recipe_sizes, "_known", (None, {}))
    _, found = added(week_area)
    pasta = next(s for s in found if s["name"] == "Pasta")
    assert (pasta["size"], pasta["adds"]["total"]) == ("simple", 30.0)
    assert [(s["size"], s["adds"]["total"]) for s in pasta["sizes"]] == [("simple", 30.0), ("extended", 60.0)]
    assert all("sizes" not in s for s in found if s["name"] != "Pasta")
    _, found = added(week_area, fill=True, count=1)
    assert "sizes" not in found[0]


def test_the_search_finds_a_dish_once_with_every_size():
    from app.services.recipe_search import search

    [found] = search("flygande jacob", 4)[:1]
    assert [s["size"] for s in found["sizes"]] == ["simple", "standard", "extended"]
    assert [len(s["ingredients"]) for s in found["sizes"]] == sorted(len(s["ingredients"]) for s in found["sizes"])
    assert found["recipe_id"] in {s["recipe_id"] for s in found["sizes"]}
    assert all(s["servings"] == 4 for s in found["sizes"])
