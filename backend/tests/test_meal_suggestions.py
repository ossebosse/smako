"""Suggestions beside the chosen recipes (owner decision 2026-12-22): the price of adding one more dish."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import replace
from itertools import combinations
from types import SimpleNamespace

import pytest
from app.models.personal import PantryItem
from app.models.recipe import RecipeIngredient
from app.services import campaign_recipes, meal_suggestions, recipe_costs, store_map
from app.services.meal_suggestions import Week
from app.services.planning_rules import DEFAULTS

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


def test_a_dish_is_bought_in_the_same_shops_as_the_chosen_ones(area):
    """Beta trial 2026-12-23: each dish alone fitted in two shops, the whole week in none."""
    one = store_map.Shopping(max_stores=1)
    # Alone the salmon is bought at Coop; the chosen dish needs pasta, which only ICA sells.
    assert added(area, week=Week(recipes=(DISHES[0],)), shopping=one)[0] == {
        "Laxpasta": 80, "Linsgryta": 25, "Pasta med linser": 25}
    assert added(area, week=Week(recipes=(DISHES[0],)), shopping=store_map.Shopping(max_stores=2))[0]["Laxpasta"] == 50


def test_the_empty_meals_are_filled_from_shops_the_plan_may_use_together(area, monkeypatch):
    seen = []
    real = meal_suggestions._cheapest
    monkeypatch.setattr(meal_suggestions, "_cheapest", lambda adding, *a: seen.append(adding.only) or real(adding, *a))
    prices, _ = added(area, fill=True, count=4, shopping=store_map.Shopping(max_stores=1))
    assert prices == {"Gräddpasta": 30, "Laxpasta": 90, "Linsgryta": 45, "Pasta med linser": 35}
    assert seen and all(len(shops) == 1 for shops in seen)
    prices, _ = added(area, fill=True, count=4, shopping=store_map.Shopping(max_stores=2))
    assert prices["Laxpasta"] == 60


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
    assert meal_suggestions.suggest(area, store_map.MapChoices()) == {"ready": False, "progress": None, "suggestions": []}
    campaign_recipes._progress[id(area)] = 42
    try:
        assert meal_suggestions.suggest(area, store_map.MapChoices())["progress"] == 42
    finally:
        campaign_recipes._progress.pop(id(area))


def test_the_list_mixes_fish_meat_chicken_and_vegetarian(area, monkeypatch):
    kinds = {"Gräddpasta": "vegetarian", "Laxpasta": "shellfish", "Linsgryta": "chicken", "Pasta med linser": "vegetarian"}
    monkeypatch.setattr("app.services.personal_policy.protein_category", lambda r: kinds[r.name])
    assert list(added(area, count=3, mixed=False)[0]) == ["Gräddpasta", "Pasta med linser", "Linsgryta"]
    # Fish though it costs the most, and chicken before a second vegetarian dish.
    assert list(added(area, count=3, mixed=True)[0]) == ["Gräddpasta", "Linsgryta", "Laxpasta"]


def test_one_kind_of_dish_can_be_asked_for(area, monkeypatch):
    """Alternativ D: the person has said that this meal is to be fish."""
    monkeypatch.setattr(meal_suggestions, "_kind", lambda r: "fish" if r.name == "Laxpasta" else "vegetarian")
    meal_suggestions._kinds.cache_clear()
    assert list(added(area, protein="fish", mixed=True)[0]) == ["Laxpasta"]
    assert added(area, protein="chicken", mixed=True)[0] == {}


def test_a_dish_with_only_fish_sauce_is_not_fish(area, monkeypatch):
    """Found on beta 2026-12-25: a Thai omelette was suggested as "Fisk och skaldjur"."""
    seasoned = dish("Thaiomelett", "pasta", grädde=250, pasta=200)
    seasoned.ingredients.append(RecipeIngredient(name="fisksås", quantity=15, unit="ml", role="flavour"))
    monkeypatch.setattr(meal_suggestions, "_kind", lambda r: "fish" if r.name in {"Laxpasta", "Thaiomelett"} else "vegetarian")
    dishes = (seasoned, *DISHES[1:])
    monkeypatch.setattr(campaign_recipes, "library", lambda: dishes)
    meal_suggestions._kinds.cache_clear()
    store_map._suitable.cache_clear()
    assert meal_suggestions._kinds(id(dishes)) == ("seasoned", "fish", "vegetarian", "vegetarian")
    assert list(added(area, protein="fish")[0]) == ["Laxpasta"]
    assert "Thaiomelett" in added(area, mixed=True)[0]  # Still there without a wish.
    assert "Thaiomelett" not in added(area, fill=True, count=3)[0]


def test_the_wishes_for_a_meal_apply_to_breakfasts_too(area):
    """The kitchens are otherwise a choice for dinners only."""
    DISHES[2].design.meal_types = ["breakfast"]
    try:
        for every_meal, found in ((False, ["Linsgryta"]), (True, [])):
            choices = store_map.MapChoices(cuisines=["thai"], every_meal=every_meal)
            assert list(added(area, choices=choices, meal_type="breakfast")[0]) == found
    finally:
        DISHES[2].design.meal_types = ["dinner"]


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

# ---- Filling a week and the person's other choices (owner decision 2026-12-23)
@pytest.mark.parametrize(("have", "count", "diet", "distribution", "expected"), [
    ({}, 1, "mixed", {}, {"meat": 1}),
    ({}, 3, "mixed", {}, {"meat": 1, "vegetarian": 1, "fish": 1}),
    ({}, 7, "mixed", {}, {"meat": 2, "chicken": 1, "fish": 1, "vegetarian": 3}),
    ({"chicken": 2}, 2, "mixed", {}, {"fish": 1, "vegetarian": 1}),
    ({}, 4, "pescetarian", {}, {"fish": 2, "vegetarian": 2}),
    ({}, 3, "meat", {}, {"meat": 2, "chicken": 1}),
    ({}, 3, "vegan", {}, {"vegetarian": 3}),
    ({"fish": 1}, 3, "mixed", {"fish": 2, "meat": 0}, {"fish": 1, "vegetarian": 2}),
])
def test_the_empty_meals_follow_the_rules_for_a_week(have, count, diet, distribution, expected):
    places, _must, _free = meal_suggestions._week_places(Counter(have), count, diet, distribution, DEFAULTS)
    assert {k: n for k, n in places.items() if n} == expected


def test_a_liked_food_gets_a_place(area, monkeypatch):
    meal_suggestions._naming.cache_clear()
    monkeypatch.setattr("app.services.personal_policy.recipe_names", lambda t, r: any(t in i.name for i in r.ingredients))
    found = meal_suggestions.suggest(area, store_map.MapChoices(), count=1, popularity_floor=1, mixed=False,
                                     likes=["linser", "hummer"])
    assert found["likes"] == [{"term": "linser", "status": "included"}, {"term": "hummer", "status": "not_available"}]
    assert found["suggestions"][0]["likes"] == ["linser"]
    # The dearest dish of all, but a liked one.
    found = meal_suggestions.suggest(area, store_map.MapChoices(), count=1, popularity_floor=1, mixed=False, likes=["lax"])
    assert [s["name"] for s in found["suggestions"]] == ["Laxpasta"]
    meal_suggestions._naming.cache_clear()


def test_a_like_that_would_break_the_weeks_rules_is_told(area, monkeypatch):
    monkeypatch.setattr(meal_suggestions, "_kind", lambda r: "fish" if r.name == "Laxpasta" else "vegetarian")
    meal_suggestions._naming.cache_clear()
    monkeypatch.setattr("app.services.personal_policy.recipe_names", lambda t, r: any(t in i.name for i in r.ingredients))
    found = meal_suggestions.suggest(area, store_map.MapChoices(), count=1, popularity_floor=1, fill=True,
                                     distribution={"vegetarian": 1}, likes=["lax"])
    assert found["likes"] == [{"term": "lax", "status": "not_included"}]
    assert [s["name"] for s in found["suggestions"]] != ["Laxpasta"]
    meal_suggestions._naming.cache_clear()


def test_liked_chicken_may_take_the_meat_place_unless_the_person_has_shared_out_the_week(area, monkeypatch):
    monkeypatch.setattr(meal_suggestions, "_kind", lambda r: "chicken" if r.name == "Laxpasta" else "meat")
    meal_suggestions._naming.cache_clear()
    monkeypatch.setattr("app.services.personal_policy.recipe_names", lambda t, r: any(t in i.name for i in r.ingredients))
    def fill(distribution):
        return meal_suggestions.suggest(area, store_map.MapChoices(), count=1, popularity_floor=1, fill=True,
                                        distribution=distribution, likes=["lax"])
    assert [s["name"] for s in fill({})["suggestions"]] == ["Laxpasta"]
    assert fill({"meat": 1})["likes"] == [{"term": "lax", "status": "not_included"}]
    meal_suggestions._naming.cache_clear()


@pytest.mark.parametrize(("share", "expected"), [
    (0.0, (30.0, 30.0)), (0.25, (35.0, 35.0)), (0.5, (40.0, 40.0)), (1.0, None)])
def test_the_organic_share_is_reached_as_cheaply_as_possible(share, expected):
    plain, organic = [(10.0, 10.0), (15.0, 15.0), (5.0, 5.0)], [(15.0, 15.0), (25.0, 25.0), None]
    assert meal_suggestions._with_share(plain, organic, share) == expected


def test_a_dish_without_organic_goods_is_not_suggested(area, monkeypatch):
    monkeypatch.setattr(store_map, "product_facts",
                        lambda _p: lambda product: SimpleNamespace(organic=product.name in {"Linser ICA", "Pasta ICA"}))
    prices, _ = added(area, organic_percent=100)
    assert prices == {"Pasta med linser": 35.0}


def test_dishes_outside_the_nutrition_limits_are_left_out(area, monkeypatch):
    from app.models.personal import PortionLimits

    protein = {"grädde": 2, "pasta": 12, "lax": 20, "linser": 24}  # Per 100.

    class Planner:
        def __init__(self, *_args, **_kwargs):
            self.nutrition_cache = {}

        def _nutrition_recipe_key(self, recipe, name, requested):
            return name

        def nutrition_evidence(self, product, name, unit, requested, recipe):
            if product.name == "Lax Coop":
                return None  # The cheapest one declares nothing: the next one counts.
            return SimpleNamespace(nutrition_unit=unit, nutrition_basis="100", nutrition_preparation="as_sold",
                                   nutrition={"protein_g": protein[name]})

    monkeypatch.setattr("app.services.personal_planner.PersonalPlanner", Planner)
    monkeypatch.setattr("app.services.background_work.plain_request", lambda _p: None)
    prices, rows = added(area, limits=PortionLimits(min_protein_g=24))
    assert set(prices) == {"Laxpasta", "Linsgryta", "Pasta med linser"}
    assert {r["name"]: r["nutrition"]["protein_g"] for r in rows} == {
        "Laxpasta": 42.0, "Linsgryta": 25.0, "Pasta med linser": 24.0}
    assert set(added(area, limits=PortionLimits(min_protein_g=24.5, max_protein_g=30))[0]) == {"Linsgryta"}
    assert prices["Laxpasta"] == 90  # The undeclared salmon at Coop is not one the plan buys.
    # The first reading of a city takes most of a minute: the page is told to ask again.
    from app.services import suggestion_nutrition

    monkeypatch.setattr(suggestion_nutrition.Evidence, "ready", lambda _self: False)
    assert meal_suggestions.suggest(area, store_map.MapChoices(), limits=PortionLimits(min_protein_g=24)) == {
        "ready": False, "suggestions": []}


from backend.tests.test_store_map import (  # noqa: F401 -- the fixture is used by name
    api,
    milk_dinner,
)


def test_the_api_says_when_the_prices_are_not_ready(api):  # noqa: F811
    found = api.post("/api/personal/suggestions", json={"postal_code": "223 50"})
    assert (found.status_code, found.json()) == (200, {"ready": False, "progress": None, "suggestions": []})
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


def test_the_api_fills_beside_the_plan_and_adds_several_at_once(api, monkeypatch):  # noqa: F811
    """One calculation for all the new meals; a swapped meal is not part of the week."""
    asked = {}
    monkeypatch.setattr("app.services.meal_suggestions.suggest",
                        lambda prepared, choices, **kw: asked.update(kw) or {"ready": True, "suggestions": []})
    made = api.post("/api/plans", json=milk_dinner().model_dump(mode="json"))
    assert made.status_code == 201, made.text
    made = made.json()
    slot = made["plan"]["personal"]["slots"][0]
    body = {"postal_code": "22350", "plan_id": made["plan_id"], "swap_slot": slot["id"], "fill": True, "count": 2,
            "likes": ["lax"], "limits": {"min_protein_g": 20}, "organic_percent": 25, "use_pantry": False,
            "distribution": {"fish": 1}, "varied": True, "popularity_floor": 2}
    assert api.post("/api/personal/suggestions", json=body).status_code == 200
    assert asked["week"].recipes == asked["week"].dinners == () and asked["pantry"] == []
    assert (asked["fill"], asked["likes"], asked["limits"].min_protein_g, asked["organic_percent"]) == (True, ["lax"], 20, 25)
    assert (asked["distribution"], asked["varied"], asked["popularity_floor"]) == ({"fish": 1}, True, 2)
    change = {"revision": made["revision"], "pantry_revision": api.get("/api/personal/state").json()["revision"], "action": "add_recipes"}
    path = f"/api/personal/plans/{made['plan_id']}/change"
    assert api.post(path, json=change).status_code == 422  # Nothing to add.
    done = api.post(path, json={**change, "added": [{"recipe": slot["recipe"], "meal_type": k} for k in ("breakfast", "snack")]})
    assert done.status_code == 200, done.text
    saved = done.json()["saved"]
    assert saved["revision"] == made["revision"] + 1  # Worked out once.
    assert [s["meal_type"] for s in saved["plan"]["personal"]["slots"]] == ["dinner", "breakfast", "snack"]


def test_a_food_nobody_has_or_needs_yet_costs_the_same_as_the_full_comparison(area):
    """The short way for most foods (2026-12-27) gives what the comparison with the week gives."""
    links = campaign_recipes.current(area)
    for week in (Week(), Week(recipes=(DISHES[0],), store_ids=("ica",))):
        adding = meal_suggestions.Adding(area, links, week, store_map.ANYWHERE)
        for number, need in enumerate(links.needs):
            if (need.ingredient, need.unit) in adding.needed:
                continue
            for amount in (0.0, 120, 650, 1e9):
                alone = adding._in_shops(number, amount, DISHES[2])
                nothing = adding._in_shops(number, 0.0, DISHES[2])
                full = [min((o for o in (a, (a[0] - n[0], a[1] - n[1]) if a else None) if o), default=None)
                        for a, n in zip(alone, nothing, strict=True)]
                assert adding.row(number, amount, DISHES[2]) == full


def test_what_a_dish_needs_is_worked_out_once_per_household(area, monkeypatch):
    worked_out, original = [], recipe_costs.to_buy
    monkeypatch.setattr(recipe_costs, "to_buy", lambda recipe, needs, home: worked_out.append(home) or original(recipe, needs, home))
    first = added(area)
    assert len(worked_out) == len(DISHES)
    assert added(area) == first and len(worked_out) == len(DISHES)
    added(area, at_home=["pasta"])  # Another household has its own amounts.
    assert len(worked_out) == 2 * len(DISHES) and added(area) == first
    links = campaign_recipes.current(area)
    for number in range(campaign_recipes.KEPT_HOUSEHOLDS + 3):
        links.to_buy(0, DISHES[0], frozenset({f"staple {number}"}))
    assert len(links._to_buy) == campaign_recipes.KEPT_HOUSEHOLDS


def test_the_cheapest_purchases_are_shared_but_never_a_product_somebody_avoids(area, monkeypatch):
    """What one person's dishes cost is kept for the next (2026-12-28), except what the next one may not have."""
    asked, original = [], recipe_costs.buy
    monkeypatch.setattr(recipe_costs, "buy", lambda terms, amount: asked.append(amount) or original(terms, amount))
    first = added(area)
    assert asked
    asked.clear()
    assert added(area) == first and not asked
    # The cheapest cream is refused, so the other shop's is used; the first answer is unchanged.
    monkeypatch.setattr(store_map, "_checker", lambda *_: lambda product: product.name != "Grädde ICA")
    without = added(area, choices=store_map.MapChoices(allergies=["ägg"]))[0]
    assert without["Gräddpasta"] == 40 and first[0]["Gräddpasta"] == 30
    assert added(area) == first


def test_another_product_in_the_same_shop_is_used_when_the_cheapest_is_avoided(area, monkeypatch):
    links = campaign_recipes.current(area)
    place = {item.name: n for n, item in enumerate(area.universe.products)}
    cream = links.needs[0]
    dear = (place["Pasta ICA"], 500.0, (33.0, 66.0), 1)  # Stands in for a dearer cream at ICA.
    monkeypatch.setitem(campaign_recipes._links, id(area), campaign_recipes.Links(
        links.universe_id, (replace(cream, prices=(*cream.prices, dear)), *links.needs[1:]), {}))
    monkeypatch.setattr(store_map, "_checker", lambda *_: lambda product: product.name != "Grädde ICA")
    adding = meal_suggestions.Adding(area, campaign_recipes.current(area), Week(), store_map.ANYWHERE,
                                     accepted=store_map._checker(area, None))
    ica, coop = (adding.column[s] for s in ("ica", "coop"))
    row = adding.row(0, 250, DISHES[0])
    assert (row[ica][0], row[coop][0], row.least) == (33, 30, 30)


def test_the_first_suggestions_are_prepared_for_a_usual_household(area, monkeypatch):
    meal_suggestions.warm(area)
    links = campaign_recipes.current(area)
    monkeypatch.setattr(recipe_costs, "to_buy", lambda *_: pytest.fail("worked out again"))
    monkeypatch.setattr(recipe_costs, "buy", lambda *_: pytest.fail("priced again"))
    assert added(area, at_home=("salt", "svartpeppar", "rapsolja"))[0]["Gräddpasta"] == 30
    for number in range(campaign_recipes.KEPT_AMOUNTS + 1):
        links._lowest[0, number] = ()
    monkeypatch.undo()
    links.lowest(0, 0.5, area.universe.products)
    assert len(links._lowest) == 1


def test_the_campaigns_are_read_once_for_each_price_list(area, monkeypatch):
    read, original = [], campaign_recipes.is_campaign
    monkeypatch.setattr(campaign_recipes, "is_campaign", lambda *a: read.append(1) or original(*a))
    other = prepared(*(product(n, size, unit, price, store=store) for n, unit, size, price, store in ITEMS))
    for _ in range(2):
        assert campaign_recipes.once(area, "test", lambda: read.append(1) or [1]) == [1]
        assert campaign_recipes.once(other, "test", lambda: read.append(1) or [2]) == [2]
    assert len(read) == 2
    campaign_recipes._drop(area)
    campaign_recipes.once(area, "test", lambda: read.append(1))
    campaign_recipes.once(other, "test", lambda: read.append(1))
    assert len(read) == 3


def _every_group(adding, rows, organic=None):
    """The slow way: every group of shops, as it was done before 2026-12-28."""
    first, best = (0,) if adding.has_week else (), None
    groups = [(*first, *more) for size in range(0 if adding.has_week else 1, adding.most + 1)
              for more in combinations(range(1, adding.columns), size)]
    chosen = {here: cost for here in groups if (cost := adding.chosen_cost(here)) is not None}
    if not chosen:
        return "forgotten"

    def rank(here):
        return chosen[here] + adding.extra * (len(here) - len(first))

    least = chosen[min(chosen, key=lambda here: (rank(here), chosen[here]))]
    for here, cost in chosen.items():
        plain = adding._bought(rows, here)
        if None in plain:
            continue
        found = (sum(p[0] for p in plain), sum(p[1] for p in plain)) if organic is None else (
            meal_suggestions._with_share(plain, adding._bought(organic, here), adding.share))
        if found is not None and (best is None or rank(here) + found[0] < best[0]):
            best = rank(here) + found[0], (found[0] + max(0.0, cost - least), found[1])
    return best and best[1]


@pytest.mark.parametrize("share", [0, 0.4])
def test_the_best_shops_are_the_same_as_when_every_group_is_tried(monkeypatch, share):
    dice, seen = random.Random(20261228), Counter()
    for _ in range(700):
        columns, has_week = dice.randint(2, 9), dice.random() < 0.5
        chains = [[(dice.uniform(5, 60), dice.uniform(1, 5)) if dice.random() < 0.85 else None for _ in range(9)] for _ in range(3)]

        def row(number, columns=columns, has_week=has_week, chains=chains):
            """One price per column; shops of a chain differ in some goods only."""
            own = [chain[number] if dice.random() < 0.8 else (dice.uniform(3, 60), 1.0) for chain in dice.choices(chains, k=columns)]
            return meal_suggestions.Row(own if has_week else [None, *own[1:]])

        adding = object.__new__(meal_suggestions.Adding)
        adding.__dict__.update(columns=columns, has_week=has_week, extra=dice.choice([0, 10]), limit=dice.choice([None, 0, 1, 2, 5]),
                               only=None, _least=None, home=(), share=share, together=[row(n) for n in range(dice.randint(1, 4))])
        rows = [(n, row(4 + n)) for n in range(dice.randint(1, 5))]
        organic = {n: row(4 + n) for n, _ in rows} if share else None
        expected = _every_group(adding, [r for _, r in rows], list(organic.values()) if share else None)
        if share:
            adding.links = SimpleNamespace(to_buy=lambda *_a, rows=rows: [(n, 1) for n, _ in rows])
            monkeypatch.setattr(adding, "_organic_row", lambda number, *_a, organic=organic: organic[number], raising=False)
            found = adding.organic_total(0, None, rows)
        else:
            found = adding.total(rows)
        seen[expected if expected in (None, "forgotten") else "price"] += 1
        if expected == "forgotten":
            assert adding.together == []
        else:
            assert found == (expected and pytest.approx(expected))
    assert seen["price"] > 300 and seen["forgotten"] and seen[None]


def test_a_city_with_many_shops_is_answered_without_trying_every_group():
    dice, tried = random.Random(7), Counter()
    chains = [[(dice.uniform(10, 60), 1.0) for _ in range(20)] for _ in range(6)]

    def shop():
        own = list(dice.choice(chains))
        for n in dice.sample(range(20), 2):  # This shop's own campaigns.
            own[n] = (own[n][0] * 0.7, 1.0)
        return own

    def price(column):
        tried["groups"] += 1
        return sum(p[0] for p in column)

    shops = [[None] * 20, *(shop() for _ in range(200))]
    found = recipe_costs.best_shops(shops, 2, 10, price=price)
    assert found and found == recipe_costs.best_shops(shops, 2, 10)
    assert tried["groups"] < 1_000  # Of 20,100.
