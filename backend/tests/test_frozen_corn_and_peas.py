"""Frozen corn and peas as the chains name them (owner request 2026-12-12).

The chain survey found Hemköp and Willys dinners with frozen corn or peas
unbuyable: the shelves say "Ärter", and frozen kernels are declared
"Förvällda majskorn ... Ursprung: Ungern, Spanien".
"""
from types import SimpleNamespace

import pytest
from app.services.complete_recipes import _whole_food_identity


def fact(text):
    return SimpleNamespace(ingredients=[text], conflicts=(), field_sources={}, ingredients_complete=False)


def frozen(name):
    return SimpleNamespace(name=name, brand=None, category="Fryst > Grönsaker", gtin=None,
                           store_id="context:hemkop:x", product_id="p")


@pytest.mark.parametrize(("food", "name", "declaration"), [
    ("majs", "Majskorn Ekologisk Frysta",
     "INGREDIENSER: Förvällda majskorn* *Ekologisk råvara. Ursprung: Ungern, Spanien, Österrike"),
    ("ärtor", "Ärter Frysta", "INGREDIENSER: Ärter, förvällda och styckfrysta."),
    ("ärtor", "Ärter Svenska Frysta", "INGREDIENSER Ärter, förvällda och styckfrysta."),
    ("ärtor", "Små Fina Ärter", "Små ärter. Svenskt Sigill-råvara."),
])
def test_plain_frozen_corn_and_peas_are_whole_foods(food, name, declaration):
    assert _whole_food_identity(food, "as_sold", frozen(name), fact(declaration), ("plain", "frozen"))


@pytest.mark.parametrize(("food", "name", "declaration"), [
    ("majs", "Majskorn Frysta", "Majskorn, smör, salt"),
    ("majs", "Majskorn Frysta", "Förvällda majskorn, vatten. Ursprung: Ungern"),
    ("ärtor", "Grönsaker Ärtor Majs Paprika Fryst", None),
])
def test_butter_water_and_mixtures_stay_out(food, name, declaration):
    assert not _whole_food_identity(food, "as_sold", frozen(name),
                                    fact(declaration) if declaration else None, ("plain", "frozen"))


def shelf(name):
    return SimpleNamespace(name=name, brand=None, category="Skafferi > Texmex", gtin=None,
                           store_id="context:ica:x", product_id="p")


@pytest.mark.parametrize("name", ["Tortilla Original Medium 8-pack", "Soft tortillas Large 6-p",
                                  "Tortilla Original L 6-p", "Tortilla Mini 8-pack", "Tortillabröd Ekologiskt"])
def test_tortillas_with_a_count_in_the_name_are_tortillas(name):
    # The chain survey found every counted tortilla pack at ICA and Willys rejected.
    assert _whole_food_identity("tortillas", "as_sold", shelf(name), None, ())


@pytest.mark.parametrize("name", ["Tortilla med Lök", "Tortilla Chips Salta", "Dippmix Tortilla", "Sweet Chili Tortilla Strips"])
def test_omelettes_chips_and_mixes_are_not_tortillas(name):
    assert not _whole_food_identity("tortillas", "as_sold", shelf(name), None, ())
