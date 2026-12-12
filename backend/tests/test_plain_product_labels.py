"""A product whose whole name is the food is that food (owner request 2026-12-12).

ICA, Coop and Hemköp give many plain foods no food class of their own; Smako
kept the whole name as the product's food and rejected "Lagerblad Hela" or
"Haricots Verts Frysta" as another food, in Smako's recipes and in a person's
own recipes alike.
"""
from types import SimpleNamespace

import pytest
from app.services.product_semantics import evaluate_product_semantics


def product(name, brand=None, confidence="low", category=""):
    # Without a store class the name itself is kept as the product's food.
    return SimpleNamespace(name=name, brand=brand, category=category, semantic_confidence=confidence,
                           canonical_food=name.casefold())


@pytest.mark.parametrize(("food", "name", "brand"), [
    ("haricots verts", "Haricots Verts Frysta", None),
    ("ingefära", "Ingefära ca Klass 1 ICA", "ICA"),
    ("mynta", "Mynta Bunt ca Klass 1 ICA", None),
    ("salladslök", "Salladslök Klass 1", None),
    ("fisksås", "Fisksås", "Santa Maria"),
    ("lagerblad", "Lagerblad 4g ICA", None),
    ("koriander", "Koriander bunt klass 1 ICA", None),
])
def test_a_plain_label_is_the_food(food, name, brand):
    result = evaluate_product_semantics(food, product(name, brand))
    assert result.compatible, result.evidence
    assert "complete_plain_product_label" in result.evidence


@pytest.mark.parametrize(("food", "name"), [
    ("ingefära", "Malen Ingefära 25g"),                      # a preparation, not fresh ginger
    ("ingefära", "Tofu Marinerad Sojasås & ingefära"),       # a flavour of another food
    ("fisksås", "Dill Pepparrot Fisksås"),                   # a flavoured sauce
    ("fänkål", "Färskkorv Salsiccia Fänkål 95% Kötthalt"),   # a sausage
    ("koriander", "Koriander Malen 27g"),
    ("fänkål", "Fänkål Hel"),                                # fennel seed, not the bulb
    ("mynta", "Mynta Burk"),                                 # dried mint
])
def test_anything_more_than_neutral_words_keeps_a_product_out(food, name):
    assert not evaluate_product_semantics(food, product(name)).compatible


def test_a_store_class_and_brand_exclusions_still_decide():
    # A store's own confident class of the product as something else wins.
    classified = SimpleNamespace(name="Lagerblad Hela", brand=None, category="", semantic_confidence="high",
                                 canonical_food="lagerblad hela")
    assert not evaluate_product_semantics("lagerblad", classified).compatible
    # Butter keeps its margarine brand exclusions.
    assert not evaluate_product_semantics("smör", product("Smör", "Milda")).compatible
