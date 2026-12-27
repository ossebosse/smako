"""Owner decision 2026-12-12: fresh vegetables count as their estimated edible weight."""
from types import SimpleNamespace

import pytest
from app.models.product import QuantityConfidence
from app.services.intake_product_links import (
    compatible,
    entries,
    fresh_produce_usable,
    project_reviewed_quantity,
)

LEEK = "intake_all_dc8e01654150"
MINT_LEAVES = "intake_all_3f61df003596"
MINT = "intake_all_shape_trimmed_mint"


class Shelf(SimpleNamespace):
    def model_copy(self, update):
        return Shelf(**{**vars(self), **update})


def shelf(name, grams, category="Frukt & Grönt > Grönsaker", model="fixed_package", **more):
    fields = {"name": name, "brand": None, "category": category, "gtin": None, "store_id": "own:willys:1",
              "product_id": "p", "package_quantity": grams, "package_unit": "g", "usable_quantity": grams,
              "usable_unit": "g", "sale_model": model, "purchase_terms": None, "source_provenance": SimpleNamespace(source_snapshot_id="s1"),
              "quantity_confidence": QuantityConfidence.EXACT}
    return Shelf(**{**fields, **more})


@pytest.mark.parametrize("name,grams,category,food,edible", [
    ("Purjolök Klass 1", 360, "Frukt & Grönt > Potatis & rotsaker > Rotsaker", "purjolök", 298.8),
    ("Purjolök ca Klass 1 ICA Eko", 280, "Frukt & Grönt > Lök > Purjolök", "purjolök", 232.4),
    ("Purjolök", 400, "Lök", "purjolök", 332),
    ("Salladslök Knippe", 100, "Frukt & grönt", "salladslök", 96),
    ("Rödbetor Eko Klass 1", 600, "Frukt & grönt", "rödbeta", 516),
    ("Fänkål ca Klass 1 ICA I love", 300, "Frukt & Grönt > Kål > Fänkål", "fänkål", 279),
    ("Mynta", 25, "Färska örter & Smaksättare", "mynta", 21.25),
    ("Grön jalapeño Klass 1", 40, "Frukt & Grönt > Färska kryddor > Färsk chilipeppar", "grön chili", 36.8),
    ("Jalapeño Grön", 50, "Färska örter & Smaksättare", "grön chili", 46),
])
def test_plain_fresh_vegetables_get_their_edible_weight(name, grams, category, food, edible):
    assert fresh_produce_usable(shelf(name, grams, category)) == (food, edible)


@pytest.mark.parametrize("name,grams,category", [
    ("Fänkål Hel", 17, "Kryddor A - J"),
    ("Mynta", 9, "Kryddor K - P"),
    ("Mynta Klass 1", 429, "Frukt & grönt"),
    ("Rödbetor Förkokt Klass 1", 500, "Frukt & grönt"),
    ("Rödbeta Röd Mangold Klass 1", 150, "Frukt & grönt"),
    ("Rödbetssallad", 200, "Färdigmat > Krämiga sallader"),
    ("Purjolök Fryst", 250, "Fryst > Grönsaker"),
    ("Jalapeño skivad het", 225, "Övrig Tex Mex"),
    ("Jalapeño Röd Klass 1", 40, "Frukt & Grönt > Färska kryddor > Färsk chilipeppar"),
])
def test_dried_cooked_mixed_frozen_and_pots_do_not(name, grams, category):
    assert fresh_produce_usable(shelf(name, grams, category)) is None


def test_the_recipe_gets_the_estimate_only_when_estimates_are_allowed():
    leek = shelf("Purjolök Klass 1", 360, model="variable_weight_package", quantity_confidence=QuantityConfidence.ESTIMATED)
    assert project_reviewed_quantity(leek, None, required_unit="g") is leek
    assert not compatible(LEEK, leek)
    counted = project_reviewed_quantity(leek, None, allow_estimates=True, required_unit="g")
    assert (counted.usable_quantity, counted.package_quantity) == (298.8, 360)
    assert counted.quantity_confidence == QuantityConfidence.ESTIMATED
    assert compatible(LEEK, counted)
    # Counting twice must not trim twice.
    assert project_reviewed_quantity(counted, None, allow_estimates=True, required_unit="g").usable_quantity == 298.8


def test_whole_mint_is_not_picked_leaves():
    mint = project_reviewed_quantity(shelf("Mynta", 100), None, allow_estimates=True, required_unit="g")
    assert MINT_LEAVES in entries()
    assert compatible(MINT, mint)
    assert not compatible(MINT_LEAVES, mint)


def test_the_source_must_be_known_and_facts_must_belong_to_the_product():
    def fact(**more):
        return SimpleNamespace(**{"source_product_id": "p", "source_snapshot_id": "s1", "ingredients": (),
                                  "conflicts": (), "field_sources": {}, **more})

    leek = shelf("Purjolök", 400, "Lök")
    assert fresh_produce_usable(leek, fact()) == ("purjolök", 332)
    assert fresh_produce_usable(leek, fact(source_snapshot_id="older")) is None
    assert fresh_produce_usable(leek, fact(ingredients=("Purjolök, salt",))) is None
    assert fresh_produce_usable(shelf("Purjolök", 400, "Lök", source_provenance=None)) is None


@pytest.mark.parametrize("name,edible", [("Äpple Granny Smith ca Klass 1", 171), ("Äpplen Röda", 180)])
def test_an_apple_of_a_named_variety_is_an_apple(name, edible):
    assert fresh_produce_usable(shelf(name, 190 if "Granny" in name else 200, "Frukt & Grönt > Frukt > Äpple")) == ("äpple", edible)


@pytest.mark.parametrize("name", ["Äppelmos", "Äpple Kanel Yoghurt", "Äppelchips", "Lättdryck Äpple"])
def test_apple_products_are_not_apples(name):
    assert fresh_produce_usable(shelf(name, 200, "Frukt & Grönt > Frukt > Äpple")) is None


@pytest.mark.parametrize("name", ["Äpple Granny Smith ca Klass 1", "Äpplen Svenska Olika Sorter ca Klass 1 ICA"])
def test_apple_with_the_stores_whole_name_as_its_food(name):
    from app.services.product_semantics import evaluate_product_semantics

    product = shelf(name, 190, "Frukt & Grönt > Frukt > Äpple", canonical_food=name.casefold() + " 190g ica",
                    product_role=None, product_form=None, food_family=None, semantic_confidence="low")
    assert evaluate_product_semantics("äpple", product).compatible


def test_a_recipe_that_weighs_frozen_chili_keeps_the_frozen_product():
    from app.services.intake_product_links import frozen_chili_recipe

    def recipe(*steps):
        return SimpleNamespace(instructions=list(steps))

    assert frozen_chili_recipe(recipe("Koka riset.", "Väg upp fryst hackad grön jalapeño och tillsätt direkt."))
    assert frozen_chili_recipe(recipe("Dela blomkålen och väg upp den frysta hackade gröna jalapeñon."))
    assert not frozen_chili_recipe(recipe("Hacka löken, tomaterna och chilin.", "Lägg i löken och chilin och fräs 4 minuter."))
    assert not frozen_chili_recipe(recipe("Tina den frysta fisken. Hacka chilin."))


def test_what_is_remembered_for_a_frozen_chili_is_not_used_for_a_fresh_one():
    """Beta data 2026-12-27: the first recipe decided whether anybody's green chili could be bought fresh."""
    from app.models.recipe import Recipe, RecipeIngredient
    from app.services.recipe_computation_cache import RecipeComputationCache

    def forms(name, step):
        return RecipeComputationCache().forms_for(Recipe(
            name="Curry", servings=2, instructions=[step], ingredients=[
                RecipeIngredient(name=n, quantity=10, unit="g") for n in ("grön chili", "gul lök")]), name)

    fresh, frozen = "Hacka chilin och fräs den.", "Väg upp fryst hackad grön jalapeño och tillsätt direkt."
    assert forms("grön chili", fresh) != forms("grön chili", frozen)
    assert forms("gul lök", fresh) == forms("gul lök", frozen)


@pytest.mark.parametrize("chain,name,brand,approved", [
    ("hemkop", "Karré Benfri Bit av Gris Sverige", "Dalsjöfors", True),
    ("ica", "Fläskkarré Färsk Benfri ca", "Scan", True),
    ("ica", "Fläskkarré Färsk Skivad med ben ca", "Scan", False),
    ("hemkop", "Fläskkarré med Ben Skivad Sverige", "Garant", False),
])
def test_only_boneless_pork_collar_is_approved(chain, name, brand, approved):
    from app.services.owner_product_approvals import approval_for

    product = shelf(name, 1100, "Kött", brand=brand, store_id=f"context:{chain}:1", chain=chain)
    assert (approval_for("fläskkarré", product, "raw_edible") is not None) is approved
