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


def test_a_shared_shelf_with_chips_does_not_reject_soft_tortillas():
    from types import SimpleNamespace

    def verdict(name):
        return evaluate_product_semantics("tortillas", SimpleNamespace(
            name=name, category="Skafferi > Texmex > Bröd, chips & skal", brand=None)).compatible

    assert verdict("Tortilla Original Medium 8-pack")
    assert not verdict("Tortilla Chips Salta")


def test_beetroots_are_searched_for_but_cooked_ones_keep_their_name():
    from app.services.ingredient_normalizer import SEARCH_SPELLINGS
    from app.services.ingredient_normalizer import canonicalize_ingredient_name as canonical

    assert "rödbetor" in SEARCH_SPELLINGS["rödbeta"]
    for cooked in ("kokta rödbetor", "kokt rödbetor", "förkokta rödbetor", "inlagda rödbetor", "rödbetssallad"):
        assert canonical(cooked) != "rödbeta"


@pytest.mark.parametrize("name,raw", [("Rödbetor Klass 1", True), ("Rödbeta Klass 1", True), ("Rödbetor Förkokt Klass 1", False),
                                      ("Rödbeta Röd Mangold Klass 1", False), ("Rödbeta Skivad", False)])
def test_raw_beetroot_is_not_cooked_sliced_or_leaves(name, raw):
    from types import SimpleNamespace

    assert evaluate_product_semantics("rödbeta", SimpleNamespace(name=name, category="Frukt & grönt", brand=None)).compatible is raw


@pytest.mark.parametrize("name,ok", [("Kapris Medelstora 100g", True), ("Kapris Små 100g", True), ("Kaprisdressing", False)])
def test_capers_with_their_weight_in_the_name(name, ok):
    from types import SimpleNamespace

    assert evaluate_product_semantics("kapris", SimpleNamespace(name=name, category="Grönsakskonserver", brand=None)).compatible is ok


@pytest.mark.parametrize("name,ok", [("Feta Ekologisk 23%", True), ("Feta Traditionell Smak 23%", True), ("Fetaost", True),
                                     ("Feta Laktosfri 23%", True), ("Salladsost 21%", False), ("Vitost 21%", False),
                                     ("Feta & Soltorkad Tomat Crème Fraiche 28%", False), ("Yoghurt & Feta Röra 21%", False),
                                     ("Fetaostpaj Grekisk Fryst", False)])
def test_feta_by_its_own_name_but_not_salad_cheese_or_feta_dishes(name, ok):
    from types import SimpleNamespace

    result = evaluate_product_semantics("fetaost", SimpleNamespace(name=name, category="Mejeri, ost & ägg", brand=None))
    assert result.compatible is ok
