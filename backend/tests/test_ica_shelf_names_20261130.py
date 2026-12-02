"""ICA shelf names (Primat) carry words other chains leave out (owner 2026-11-30)."""
import pytest

from app.services.complete_recipes import _whole_food_identity

from backend.tests.test_personal_planning_v2 import product


def item(name, brand=None, category=""):
    return product(name, 500, "g", 50, store="ica").model_copy(
        update={"name": name, "brand": brand, "category": category})


@pytest.mark.parametrize(("canonical", "form", "name", "brand", "category"), [
    ("nötfärs", "raw_edible", "Nötfärs Färsk Finmald 12% ca", "ICA", "Kött, Chark & Fågel > Köttfärs > Nötfärs"),
    ("vitkål", "raw_edible", "Vitkål ca Klass 1 ICA", "ICA", "Frukt & Grönt > Grönsaker > Kål"),
    ("morot", "raw_edible", "Morötter nyskördade klass 1", "ICA", "Frukt & Grönt > Rotfrukter > Morötter"),
    ("lax", "raw_edible", "Laxfilé Fryst 4-p", "ICA", "Fisk & Skaldjur > Fisk > Lax > Fryst lax"),
    ("kyckling", "raw_edible", "Kycklingfilé Fryst ICA Gott Liv", "ICA Gott Liv", "Kött, Chark & Fågel > Kyckling & Fågel"),
    ("paprika", "raw_edible", "Paprika Mix Ekologisk Klass 1 ICA I", "ICA I love eco", "Frukt & Grönt > Grönsaker > Paprika"),
    ("krossade tomater", "as_sold", "Krossade Tomater KRAV", "ICA I love eco", "Skafferi > Grönsakskonserver > Tomatkonserver"),
])
def test_ica_shelf_words_do_not_hide_the_food(canonical, form, name, brand, category):
    assert _whole_food_identity(canonical, form, item(name, brand, category), None)


@pytest.mark.parametrize(("canonical", "form", "name"), [
    ("nötfärs", "raw_edible", "Nötfärs Färsk Kryddad ca"),
    ("vitkål", "raw_edible", "Vitkålssallad ca"),
    ("krossade tomater", "as_sold", "Krossade Tomater Chili KRAV"),
])
def test_other_foods_still_do_not_match(canonical, form, name):
    assert not _whole_food_identity(canonical, form, item(name, "ICA"), None)
