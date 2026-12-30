"""Ordinary shelf names of plain staples, read from live lists on 2026-12-30."""
from types import SimpleNamespace

import pytest
from app.models.product import QuantityConfidence
from app.services.complete_recipes import _whole_food_identity
from app.services.content_pack_requirements import compatible
from app.services.intake_product_links import compatible as plain
from app.services.intake_product_links import entries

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


def identity(food, form):
    return next(key for key, row in entries().items() if row["name"] == food and row["form"] == form)


def shelf(name, category, unit="g", amount=200.0, **changes):
    return SimpleNamespace(**({"name": name, "brand": None, "gtin": None, "product_id": "p", "store_id": "context:willys:x",
                               "category": category, "sale_model": "fixed_package", "purchase_terms": None,
                               "package_quantity": amount, "package_unit": unit, "usable_quantity": amount, "usable_unit": unit,
                               "quantity_confidence": QuantityConfidence.EXACT, "source_provenance": None} | changes))


CANS, FLOUR = "Skafferi > Konserver & burkar > Grönsakskonserver", "Skafferi > Bakning > Mjöl"
VINEGAR = "Skafferi > Kryddor & smaksättare > Vinäger & ättika > Balsamvinäger"


@pytest.mark.parametrize("food,form,item", [
    # The same bag as ICA's "Majsmjöl Polenta Grovmalen" by barcode (8000439101301).
    ("majsgryn", "dry", shelf("Majsmjöl Grovmalet", FLOUR)), ("polenta", "dry", shelf("Majsmjöl Grovmalet", FLOUR)),
    ("polenta", "dry", shelf("Polentagryn", "Smaker från världen > Balkan > Skafferivaror från Balkan")),
    ("bambuskott", "preserved_drained", shelf("Bamboo Shoot Skivor i Vatten", "Skafferi > Asien > Grönsakskonserver")),
    ("bambuskott", "preserved_drained", shelf("Bamboo Shoots Sliced In Water", "Skafferi")),
    ("kronärtskocka", "preserved_drained", shelf("Kronärtskocks- Hjärtan", CANS)),
    ("balsamvinäger", "as_sold", shelf("Balsamvinäger", VINEGAR, "ml")),
    ("balsamvinäger", "as_sold", shelf("Balsamvinäger Från Modena", VINEGAR, "ml")),
    # Willys' search answers name no shelf.
    ("balsamvinäger", "as_sold", shelf("Balsamvinäger Från Modena", None, "ml")),
    ("balsamvinäger", "as_sold", shelf("Balsamvinäger I.G.P. Sigillo rosso", VINEGAR, "ml"))])
def test_the_same_food_under_the_name_on_the_shelf(food, form, item):
    assert plain(identity(food, form), item)


@pytest.mark.parametrize("food,form,item", [
    # Fine maize flour is for baking unless the name says polenta; crumbs and mixes are other foods.
    ("majsgryn", "dry", shelf("Majsmjöl Finmalet", FLOUR)), ("polenta", "dry", shelf("Majsmjöl", FLOUR)),
    ("polenta", "dry", shelf("Ströbröd Instant Majsmjöl Glutenfritt", FLOUR)),
    ("bambuskott", "preserved_drained", shelf("Bamboo Razor Original Rakhyvel", "Hälsa & Skönhet > Rakartiklar")),
    ("bambuskott", "preserved_drained", shelf("Bambumatta", "Asien > Sushi & Japansk smaksättning")),
    ("kronärtskocka", "preserved_drained", shelf("Kronärtskockor i Olja", CANS)),
    ("kronärtskocka", "preserved_drained", shelf("Kronärtskocka Örtmarinad", "Delikatessen")),
    ("balsamvinäger", "as_sold", shelf("Balsamvinäger Vit", VINEGAR, "ml")),
    ("balsamvinäger", "as_sold", shelf("Balsamvinäger Rosé", VINEGAR, "ml")),
    ("balsamvinäger", "as_sold", shelf("Crema Balsamvinäger Original", VINEGAR, "ml")),
    ("balsamvinäger", "as_sold", shelf("Balsamvinäger", VINEGAR, "ml", quantity_confidence=QuantityConfidence.ESTIMATED)),
    # The reviewed ancho is ground mild chili, not the whole dried fruit.
    ("anchochili", "dry", shelf("Chilli Ancho Torkad Klass 1", "Frukt & Grönt > Kryddor & smaksättare > Chili"))])
def test_near_names_are_still_other_foods(food, form, item):
    assert not plain(identity(food, form), item)


def test_a_declaration_of_something_else_refuses_the_name():
    assert not plain(identity("balsamvinäger", "as_sold"), shelf("Balsamvinäger", VINEGAR, "ml"), fact("Vinäger, majsstärkelse, socker."))
    assert not plain(identity("polenta", "dry"), shelf("Majsmjöl Grovmalet", FLOUR), fact("Majsmjöl, salt."))
    assert plain(identity("polenta", "dry"), shelf("Majsmjöl Grovmalet", FLOUR), fact("Gult majsmjöl Kan innehålla spår av SOJA."))
    assert plain(identity("balsamvinäger", "as_sold"), shelf("Balsamvinäger", VINEGAR, "ml"), fact("Vinäger av vin, koncentrerad druvmust 40%."))
