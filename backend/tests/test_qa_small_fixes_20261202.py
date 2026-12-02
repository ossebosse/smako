"""Small fixes from the QA pass of 2026-12-02."""
import pytest
from app.config import Settings
from app.models import PlanRequest
from app.models.personal import MealSettings, PersonalPlanning
from app.models.recipe_preferences import RecipePreferences
from app.services.personal_planner import PersonalPlanner
from pydantic import ValidationError

from backend.tests.test_personal_planning_v2 import NOW, prepared, state


def test_null_ingredient_bounds_mean_no_bound_and_omitted_bounds_keep_the_legacy_range():
    open_ended = RecipePreferences(mode="complete", min_ingredients=None, max_ingredients=None)
    assert open_ended.allows_ingredient_count(3) and open_ended.allows_ingredient_count(40)
    legacy = RecipePreferences(mode="complete")
    assert (legacy.min_ingredients, legacy.max_ingredients) == (10, 15)
    assert not legacy.allows_ingredient_count(9) and legacy.allows_ingredient_count(15)
    assert not legacy.allows_ingredient_count(16)
    assert RecipePreferences(min_ingredients=12, max_ingredients=None).allows_ingredient_count(30)
    with pytest.raises(ValidationError):
        RecipePreferences(min_ingredients=14, max_ingredients=12)


def _planner(postal_code):
    request = PlanRequest(postal_code=postal_code, recipes=1, servings=2,
                          personal=PersonalPlanning(meals=[MealSettings(count=1, servings=2)]))
    return PersonalPlanner(request, Settings(), prepared(), state(), facts={}, now=NOW)


@pytest.mark.parametrize(("postal_code", "name"), [("21119", "Malmö"), ("22350", "Lund")])
def test_a_personal_plan_names_the_municipality_of_its_postcode(postal_code, name):
    assert _planner(postal_code)._location_name() == name
