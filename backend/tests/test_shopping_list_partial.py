"""One own item nobody sells does not stop the rest of the shopping list."""
from types import SimpleNamespace

import pytest
from app.models.personal import ExtraNeed
from app.services.personal_policy import PolicyConflict

from backend.tests.test_personal_planning_v2 import prepared, product, request, run


def test_the_list_is_bought_and_the_missing_item_is_named():
    p = prepared(product("mjölk", 1000, "ml", 12), product("bröd", 500, "g", 25))
    req = request(extras=[ExtraNeed(query="mjölk", quantity=1000, unit="ml", confirmed=True),
                          ExtraNeed(query="kattmat", quantity=85, unit="g", confirmed=True)])
    result = run(p, req)
    assert result.optimized_basket.total == 12
    missing = result.personal.checks["missing_extras"]
    assert [m["name"] for m in missing] == ["kattmat"] and "Vi hittar ingen vara" in missing[0]["reason"]


def test_a_list_with_only_unknown_items_still_says_why():
    p = prepared(product("mjölk", 1000, "ml", 12))
    with pytest.raises(PolicyConflict, match="Vi hittar ingen vara att köpa för kattmat"):
        run(p, request(extras=[ExtraNeed(query="kattmat", quantity=85, unit="g", confirmed=True)]))


def test_a_list_with_several_unknown_items_names_them_all():
    p = prepared(product("mjölk", 1000, "ml", 12))
    with pytest.raises(PolicyConflict, match="Vi hittar inga varor i dina butiker för kattmat och lampolja"):
        run(p, request(extras=[ExtraNeed(query=q, quantity=85, unit="g", confirmed=True) for q in ("kattmat", "lampolja")]))


def test_a_list_without_recipes_does_not_read_the_recipe_library(monkeypatch):
    """Reading it with every scaled version took most of a small purchase (2026-12-27)."""
    from app.services import recipe_library

    def read(*_):
        raise AssertionError("the recipe library was read for a list without recipes")

    monkeypatch.setattr(recipe_library, "current_recipes", read)
    result = run(prepared(product("mjölk", 1000, "ml", 12)),
                 request(extras=[ExtraNeed(query="mjölk", quantity=1000, unit="ml", confirmed=True)]))
    assert result.optimized_basket.total == 12


def test_the_recipes_before_the_newest_pack_are_still_known(monkeypatch):
    """A recipe that is qualified is still compared with the library before the newest pack."""
    from app.services import recipe_library
    from app.services.meal_library_content import identity
    from app.services.personal_planner import PersonalPlanner

    recipe, asked = recipe_library.current_recipes(1)[0], []
    monkeypatch.setattr(recipe_library, "current_recipes", lambda generation=None: asked.append(generation) or (recipe,))
    planner = object.__new__(PersonalPlanner)
    planner._generation, planner.current_library_search = 7, False
    planner.spec = SimpleNamespace(slots=None)
    assert planner._prior_recipe_ids == {identity(recipe)} == planner._prior_recipe_ids
    assert asked == [6]  # the generation before the newest, read once
    first = object.__new__(PersonalPlanner)
    first._generation = 2
    assert first._prior_recipe_ids is None and asked == [6]


@pytest.mark.parametrize(("current_search", "slots"), [(True, None), (False, ["a chosen recipe"])])
def test_the_library_is_not_read_when_the_comparison_is_never_made(monkeypatch, current_search, slots):
    """It took two thirds of the time for a list with five chosen recipes (2026-12-27)."""
    from app.services import recipe_library
    from app.services.personal_planner import PersonalPlanner

    def read(*_):
        raise AssertionError("the recipe library was read for a comparison that is never made")

    monkeypatch.setattr(recipe_library, "current_recipes", read)
    planner = object.__new__(PersonalPlanner)
    planner._generation, planner.current_library_search = 7, current_search
    planner.spec = SimpleNamespace(slots=slots)
    assert planner._prior_recipe_ids is None
