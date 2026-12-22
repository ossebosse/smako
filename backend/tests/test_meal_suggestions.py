"""Suggestions beside the chosen recipes (owner decision 2026-12-22): the price of adding one more dish."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.models.personal import PantryItem
from app.models.recipe import RecipeIngredient
from app.services import campaign_recipes, meal_suggestions, recipe_costs, store_map
from app.services.meal_suggestions import Week

from backend.tests.test_personal_planning_v2 import key_for, prepared, product

# Position in the universe -> what it is sold for in the tests: (size, totals for 1, 2, ... packages, packages)
ITEMS = [("Grädde ICA", "ml", 500, 20, "ica"), ("Grädde Coop", "ml", 500, 30, "coop"),
         ("Pasta ICA", "g", 500, 10, "ica"), ("Lax ICA", "g", 400, 80, "ica"),
         ("Lax Coop", "g", 400, 50, "coop"), ("Linser ICA", "g", 500, 25, "ica")]


def dish(base, main, **amounts):
    items = [RecipeIngredient(name=n, quantity=q, unit="ml" if n == "grädde" else "g",
                              role="primary" if n == main else "sauce") for n, q in amounts.items()]
    design = SimpleNamespace(base_id=base, variant_id="a", version="1", meal_types=["dinner"], cuisines=["swedish"],
                             active_minutes=20, content_source=None, total_minutes=30, estimated_minutes=30,
                             waiting_minutes=0, scaled_from=None, vegetarian=False, fish=False)
    return SimpleNamespace(name=base, ingredients=items, design=design, servings=2)


DISHES = (dish("Gräddpasta", "pasta", grädde=250, pasta=200), dish("Laxpasta", "lax", lax=300, pasta=200),
          dish("Linsgryta", "linser", linser=200, grädde=100), dish("Pasta med linser", "pasta", pasta=200, linser=100))


@pytest.fixture
def area(monkeypatch):
    p = prepared(*(product(n, size, unit, price, store=store) for n, unit, size, price, store in ITEMS))
    place = {item.name: n for n, item in enumerate(p.universe.products)}
    needs = []
    for food, unit in (("grädde", "ml"), ("pasta", "g"), ("lax", "g"), ("linser", "g")):
        sold = [row for row in ITEMS if row[0].casefold().startswith(food)]
        needs.append(campaign_recipes.Need(
            food, unit, tuple((n, 0) for n, d in enumerate(DISHES) if any(i.name == food for i in d.ingredients)),
            tuple(sorted(r[4] for r in sold)),
            tuple((place[r[0]], float(r[2]), tuple(float(r[3] * k) for k in range(1, 5)), 1) for r in sold)))
    links = campaign_recipes.Links(p.universe.universe_id, tuple(needs), {})
    monkeypatch.setattr(campaign_recipes, "library", lambda: DISHES)
    monkeypatch.setattr(recipe_costs, "amounts", lambda r: {(i.name, i.unit): i.quantity for i in r.ingredients})
    monkeypatch.setattr(recipe_costs, "in_portions", lambda r, _servings: r)
    monkeypatch.setattr("app.services.recipe_search._summary",
                        lambda r: {"base_id": r.design.base_id, "name": r.name, "servings": r.servings})
    monkeypatch.setattr("app.services.recipe_popularity.popularity", lambda _base: 5)
    monkeypatch.setitem(campaign_recipes._links, id(p), links)
    store_map._suitable.cache_clear()
    meal_suggestions._kinds.cache_clear()
    yield p
    store_map._suitable.cache_clear()
    meal_suggestions._kinds.cache_clear()


def added(area, **kwargs):
    kwargs.setdefault("popularity_floor", 1)
    kwargs.setdefault("mixed", False)
    choices = kwargs.pop("choices", store_map.MapChoices())
    found = meal_suggestions.suggest(area, choices, **kwargs)
    assert found["ready"]
    return {s["name"]: s["adds"]["total"] for s in found["suggestions"]}, found["suggestions"]


def test_without_a_choice_every_dish_costs_what_it_takes_to_buy_it(area):
    prices, _ = added(area)
    # Both shops may be used: the salmon is bought at Coop and the pasta at ICA.
    assert prices == {"Gräddpasta": 30, "Laxpasta": 60, "Linsgryta": 45, "Pasta med linser": 35}


def test_what_a_chosen_dish_leaves_over_is_free(area):
    prices, _ = added(area, week=Week(recipes=(DISHES[0],), store_ids=("ica",)))
    # 250 ml cream and 300 g pasta are left in the packages the cream pasta needs.
    assert prices == {"Laxpasta": 50, "Linsgryta": 25, "Pasta med linser": 25}


def test_more_than_the_leftover_is_bought(area):
    week = Week(recipes=(DISHES[0], DISHES[1]), store_ids=("ica",))
    prices, _ = added(area, week=week, shopping=store_map.Shopping(max_stores=1))
    assert prices["Pasta med linser"] == 25 + 10  # 400 of 500 g pasta is taken, so one more package.


def test_the_pantry_is_used_and_told(area):
    pantry = [PantryItem(name="linser", quantity=500, unit="g"), PantryItem(name="grädde", quantity=50, unit="ml")]
    prices, rows = added(area, pantry=pantry)
    assert (prices["Linsgryta"], prices["Pasta med linser"]) == (20, 10)
    lentils = next(r for r in rows if r["name"] == "Linsgryta")
    assert lentils["from_pantry"] == [{"name": "grädde", "enough": False}, {"name": "linser", "enough": True}]


def test_the_pantry_is_not_counted_twice(area):
    pantry = [PantryItem(name="linser", quantity=200, unit="g")]
    prices, rows = added(area, pantry=pantry, week=Week(recipes=(DISHES[2],), store_ids=("ica",)))
    assert prices["Pasta med linser"] == 35
    assert next(r for r in rows if r["name"] == "Pasta med linser")["from_pantry"] == []


def test_a_chosen_product_in_the_pantry_covers_what_it_is_sold_for(area):
    pantry = [PantryItem(name="Linser ICA", quantity=500, unit="g", product_key=key_for(area, "Linser ICA"))]
    assert added(area, pantry=pantry)[0]["Pasta med linser"] == 10


def test_unusable_or_cooked_food_at_home_is_not_counted(area):
    pantry = [PantryItem(name="linser", quantity=500, unit="g", unusable=True),
              PantryItem(name="linser", quantity=500, unit="g", form="cooked_drained")]
    assert added(area, pantry=pantry)[0]["Pasta med linser"] == 35


def test_with_an_allergy_a_typed_pantry_name_proves_nothing(area, monkeypatch):
    monkeypatch.setattr(store_map, "_checker", lambda *_: lambda _product: True)
    pantry = [PantryItem(name="linser", quantity=500, unit="g")]
    assert added(area, pantry=pantry, choices=store_map.MapChoices(allergies=["ägg"]))[0]["Pasta med linser"] == 35


def test_a_product_against_the_persons_choices_is_never_priced(area, monkeypatch):
    monkeypatch.setattr(store_map, "_checker", lambda *_: lambda p: p.name != "Lax Coop")
    assert added(area, choices=store_map.MapChoices(exclusions=["ägg"]))[0]["Laxpasta"] == 90


def test_no_more_shops_than_the_plan_may_use(area):
    week = Week(recipes=(DISHES[0],), store_ids=("ica",))
    assert added(area, week=week, shopping=store_map.Shopping(max_stores=1))[0]["Laxpasta"] == 80
    assert added(area, week=week, shopping=store_map.Shopping(max_stores=2))[0]["Laxpasta"] == 50


def test_another_shop_has_to_save_ten_kronor(area, monkeypatch):
    monkeypatch.setattr("app.services.personal_planner.extra_store_saving", lambda: 31.0)
    assert added(area, week=Week(recipes=(DISHES[0],), store_ids=("ica",)))[0]["Laxpasta"] == 80


def test_a_dish_nobody_sells_is_not_suggested(area):
    prices, _ = added(area, shopping=store_map.Shopping(store_ids=["coop"]))
    assert prices == {}  # Coop has no pasta and no lentils.


def test_chosen_disliked_and_unsuitable_dishes_are_left_out(area):
    prices, _ = added(area, week=Week(recipes=(DISHES[0],)), disliked=["Laxpasta"], skip=["Linsgryta"])
    assert list(prices) == ["Pasta med linser"]
    assert added(area, meal_type="breakfast")[0] == {}


def test_the_same_main_ingredient_twice_gives_way(area):
    names = list(added(area, count=2)[0])
    assert names == ["Gräddpasta", "Linsgryta"]  # Not two dishes of pasta, though the second is cheaper.


def test_nothing_is_guessed_before_the_prices_are_ready(area):
    campaign_recipes._links.pop(id(area))
    assert meal_suggestions.suggest(area, store_map.MapChoices()) == {"ready": False, "suggestions": []}


def test_the_list_mixes_fish_meat_chicken_and_vegetarian(area, monkeypatch):
    kinds = {"Gräddpasta": "vegetarian", "Laxpasta": "shellfish", "Linsgryta": "chicken", "Pasta med linser": "vegetarian"}
    monkeypatch.setattr("app.services.personal_policy.protein_category", lambda r: kinds[r.name])
    assert list(added(area, count=3, mixed=False)[0]) == ["Gräddpasta", "Pasta med linser", "Linsgryta"]
    # Fish though it costs the most, and chicken before a second vegetarian dish.
    assert list(added(area, count=3, mixed=True)[0]) == ["Gräddpasta", "Linsgryta", "Laxpasta"]


@pytest.mark.parametrize(("kinds", "count", "expected"), [
    ({"fish": 9, "meat": 9, "chicken": 9, "vegetarian": 9}, 6, (1, 1, 1, 3)),
    ({"fish": 9, "meat": 9, "chicken": 9, "vegetarian": 90}, 12, (2, 2, 2, 6)),
    ({"vegetarian": 90}, 6, (0, 0, 0, 6)),  # A vegetarian's list.
    ({"fish": 9, "vegetarian": 2}, 6, (4, 0, 0, 2)),
    ({"meat": 1}, 6, (0, 1, 0, 0)),
])
def test_the_places_of_the_mix(kinds, count, expected):
    places = meal_suggestions._places(kinds, count)
    assert tuple(places[k] for k in ("fish", "meat", "chicken", "vegetarian")) == expected


# ---- Through the API --------------------------------------------------------

from backend.tests.test_store_map import (  # noqa: F401 -- the fixture is used by name
    api,
    milk_dinner,
)


def test_the_api_says_when_the_prices_are_not_ready(api):  # noqa: F811
    found = api.post("/api/personal/suggestions", json={"postal_code": "223 50"})
    assert (found.status_code, found.json()) == (200, {"ready": False, "suggestions": []})
    assert found.headers["cache-control"] == "private, no-store"
    assert api.post("/api/personal/suggestions", json={"postal_code": "11122"}).status_code == 404


def test_the_api_uses_the_plan_its_shops_and_the_free_pantry(api, monkeypatch):  # noqa: F811
    asked = {}
    monkeypatch.setattr("app.services.meal_suggestions.suggest",
                        lambda prepared, choices, **kw: asked.update(kw, choices=choices) or {"ready": True, "suggestions": []})
    made = api.post("/api/plans", json=milk_dinner().model_dump(mode="json"))
    assert made.status_code == 201, made.text
    state = api.get("/api/personal/state").json()
    state = api.put("/api/personal/pantry", json={"revision": state["revision"], "items": [
        {"name": "ris", "quantity": 300, "unit": "g"}]})
    assert state.status_code == 200, state.text
    body = {"postal_code": "22350", "plan_id": made.json()["plan_id"], "servings": 3, "skip": ["x"], "at_home": ["salt"],
            "shopping": {"store_ids": ["coop"], "max_stores": 1}, "choices": {"diet": "vegetarian"}}
    found = api.post("/api/personal/suggestions", json=body)
    assert found.status_code == 200, found.text
    assert [r.name for r in asked["week"].recipes] == ["Mjölk och bröd"] and asked["week"].store_ids == ("coop",)
    assert [(p.name, p.quantity) for p in asked["pantry"]] == [("ris", 300)]
    assert (asked["servings"], asked["skip"], asked["shopping"].max_stores, asked["choices"].diet) == (3, ["x"], 1, "vegetarian")
    api.cookies.clear()  # Somebody else.
    assert api.post("/api/personal/suggestions", json=body).status_code == 404


def test_the_api_refuses_a_recipe_that_is_gone(api):  # noqa: F811
    assert api.post("/api/personal/suggestions", json={"postal_code": "22350", "recipe_ids": ["gone"]}).status_code == 422
