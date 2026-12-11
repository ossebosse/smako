"""Hand-approved products and whole lemons for lemon juice (owner 2026-11-30)."""
import pytest

from app.services.owner_product_approvals import (
    approval_for,
    juice_nutrition_reference,
    project_quantity,
)
from app.services.recipe_volume_nutrition import volume_evidence

from backend.tests.test_personal_planning_v2 import product


def item(name, brand, gtin, quantity, unit, store="ica"):
    return product(name, quantity, unit, 20, store=store).model_copy(
        update={"name": name, "brand": brand, "gtin": gtin})


@pytest.mark.parametrize(("canonical", "form", "name", "brand", "gtin", "quantity", "unit"), [
    ("olivolja", "as_sold", "Olivolja Extra virgin", "ICA", "7318690001102", 500.0, "ml"),
    ("tofu", "as_sold", "Tofu naturell", "ICA Basic", "7318690501923", 400.0, "g"),
    ("smör", "as_sold", "Smör Normalsaltat Svenskt 82% Arla", "Svenskt smör", "7310865005168", 500.0, "g"),
    ("krossade tomater", "as_sold", "Finkrossade Tomater", "ICA", "7318690105893", 390.0, "g"),
    ("citronjuice", "as_sold", "Citronjuice Från koncentrat", "ICA", "7318690164555", 200.0, "ml"),
    ("spiskummin", "dry", "Spiskummin", "Santa Maria", "7311311015304", 33.0, "g"),
])
def test_approved_products_match_exactly(canonical, form, name, brand, gtin, quantity, unit):
    assert approval_for(canonical, item(name, brand, gtin, quantity, unit), form) is not None


@pytest.mark.parametrize(("canonical", "name", "brand", "gtin", "quantity", "unit"), [
    # Flavoured variant, another package, another label, another ingredient.
    ("krossade tomater", "Finkrossade Tomater Chili", "ICA", "7318690105916", 390.0, "g"),
    ("olivolja", "Olivolja Extra virgin", "ICA", "7318690001102", 1000.0, "ml"),
    ("tofu", "Tofu rökt", "ICA Basic", "7318690501923", 400.0, "g"),
    ("smör", "Tofu naturell", "ICA Basic", "7318690501923", 400.0, "g"),
])
def test_other_products_are_not_approved(canonical, name, brand, gtin, quantity, unit):
    assert approval_for(canonical, item(name, brand, gtin, quantity, unit)) is None


def test_whole_lemons_count_as_estimated_lemon_juice():
    lemons = item("Citron Klass 1", "ICA", "7318690183945", 500.0, "g")
    juice = project_quantity("citronjuice", lemons, "ml")
    assert (juice.usable_quantity, juice.usable_unit, str(juice.quantity_confidence)) == (175.0, "ml", "estimated")
    assert juice.package_quantity == 500.0 and juice.package_unit == "g"
    assert project_quantity("citronjuice", lemons, "g") is lemons
    assert juice_nutrition_reference("citronjuice", lemons) == 645


def test_loose_lemons_are_approved_by_chain_and_name():
    loose = item("Citron ca Klass 1", "ICA", None, 200.0, "g")
    assert approval_for("citronjuice", loose) is not None
    assert approval_for("citronjuice", item("Citron ca Klass 1", "ICA", None, 200.0, "g", store="coop")) is None


def test_lemon_juice_nutrition_from_pressed_lemons():
    lemons = project_quantity("citronjuice", item("Citron Klass 1", "ICA", "7318690183945", 500.0, "g"), "ml")
    evidence = volume_evidence(lemons, "citronjuice", None)
    assert evidence is not None and evidence.nutrition_unit == "ml"


@pytest.mark.parametrize("store,name", [("ica", "Rött matlagningsvin"), ("ica", "Matlagningsvin rött"),
                                        ("coop", "Matlagningsvin Rött 2%")])
def test_ica_and_coop_red_cooking_wine_serve_a_library_lasagne(store, name):
    """2026-12-11: lasagne al ragù found red cooking wine only at Hemköp and Willys."""
    wine = item(name, None, None, 250.0, "ml", store=store)
    assert approval_for("rött matlagningsvin", wine, "as_sold") is not None
    assert approval_for("vitt matlagningsvin", wine, "as_sold") is None
