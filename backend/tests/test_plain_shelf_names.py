"""Ordinary shelf names of plain staples, read from live lists on 2026-12-30."""
from types import SimpleNamespace

import pytest
from app.services.complete_recipes import _whole_food_identity
from app.services.content_pack_requirements import compatible

DRY, WHEAT = "Skafferi > Pasta, ris & matgryn > Pasta > Kort pasta", "DURUMVETE. Kan innehålla spår av SOJA, ÄGG och SENAP."


def product(name, brand=None, category=DRY):
    return SimpleNamespace(name=name, brand=brand, category=category, canonical_food="pasta", usable_unit="g",
                           usable_quantity=500, store_id="context:willys:x", product_id="p",
                           source_provenance=None, gtin=None)


def fact(*ingredients):
    return SimpleNamespace(ingredients=ingredients, ingredients_complete=True, conflicts=(), field_sources={},
                           product_classification=(), nutrition={}, nutrition_unit=None, nutrition_preparation=None)


def pasta(name, declared=None, category=DRY, key="pasta"):
    item, facts = product(name, category=category), fact(declared) if declared else None
    return (_whole_food_identity("pasta", "dry", item, facts, [f"pack:{key}"])
            and compatible([key], item, facts))


@pytest.mark.parametrize("name", [
    "Fusilli Pasta", "Penne Rigate Pasta", "Pasta Penne Rigate", "Pasta Penne Ziti Rigate", "Farfalle Nr 78 Pasta",
    "Mezzi Rigatoni Pasta", "Durumpasta Penne Rigate", "Fullkornspasta Fusilli", "Fusilli Fullkornpasta",
    "Makaroner Pasta", "Makaroner Klassiska", "Snabbmakaroner", "Snabbpasta Rigatoni", "Pasta Fusilli Ekologisk"])
@pytest.mark.parametrize("declared", [
    None, WHEAT, "INGREDIENSER: DURUMVETE** (Italien). **KRAV-ekologisk ingrediens.",
    "Mjöl av VETE* och mjöl av durumVETE**. RÅVARUURSPRUNG: *Sverige, **EU."])
def test_plain_dry_pasta_is_pasta_whatever_the_order_of_the_words(name, declared):
    assert pasta(name, declared)


@pytest.mark.parametrize("name", ["Spaghetti Pasta", "Pasta Spaghetti Fullkorn", "Spaghetti Klippt", "Spaghetti Al Bronzo"])
def test_the_shape_still_decides_what_a_recipe_for_spaghetti_gets(name):
    assert pasta(name, key="spaghetti") and not pasta(name)
    assert not pasta("Fusilli Pasta", key="spaghetti")
    assert not pasta(name, key="stewing_macaroni")


@pytest.mark.parametrize("name", [
    "Bönpasta Fusilli", "Fusilli Bönpasta", "Penne Linspasta", "Fusilli Majspasta Glutenfri", "Fusilli Tricolore Pasta",
    "Tagliatelle Ägg", "Pappardelle Ägg Pasta", "Pasta Tagliatelle med ägg", "Tagliatelle Färsk Pasta", "Lasagneplattor Pasta",
    "Pasta Penne Mozzarella", "Fusilli Lax & spenat", "Spaghetti Carbonara", "Pasta Snack Pot Bolognese",
    "Delikatessköttbullar med stuvade makaroner", "Miso Pasta", "Vanilj Pasta", "Pasta Frutta", "Kryddmix Spaghetti bolognese"])
def test_other_pastas_and_ready_meals_are_still_refused(name):
    assert not any(pasta(name, key=key) for key in ("pasta", "spaghetti"))


@pytest.mark.parametrize("declared", [
    "DURUMVETEMJÖL, ÄGG (19 %).", "mjöl av durumVETE, mjöl av vita bönor (30%).", "DURUMVETE, torkad tomat 1,3 %.",
    "Kokt pasta (vatten, DURUMVETEMJÖL), GRÄDDE, salt.", "Majsmjöl 50 %, rismjöl 12 %."])
def test_a_declaration_of_anything_but_wheat_refuses_the_new_names(declared):
    assert not pasta("Pasta Fusilli", declared)


@pytest.mark.parametrize("category", ["Färdigmat > Färsk pasta", "Fryst > Pasta", "Kylda rätter", "Barn > Barnmat > 12 månader"])
def test_only_the_dry_shelf_counts(category):
    assert not pasta("Fusilli Pasta", category=category)


def flour(name, declared=None):
    item = product(name, "Risenta", "Skafferi > Bakning > Mjöl")
    return _whole_food_identity("rismjöl", "dry", item, fact(declared) if declared else None, ["pack:intake_rice_flour"])


def test_rice_flour_named_gluten_free_is_the_same_flour():
    assert flour("Rismjöl") and flour("Rismjöl Glutenfritt") and flour("Rismjöl Glutenfritt", "Rismjöl. Kan innehålla spår av soja.")
    assert not flour("Klibbigt Rismjöl") and not flour("Rismjöl Glutenfritt Mix") and not flour("Rismjöl Glutenfritt", "Rismjöl, socker.")
