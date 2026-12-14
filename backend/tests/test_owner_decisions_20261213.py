"""Owner decisions 2026-12-13: garam masala, crème fraiche, tofu, herb bundles."""
from types import SimpleNamespace

import pytest
from app.models.product import QuantityConfidence
from app.services.complete_recipes import _requirements_compatible
from app.services.intake_product_links import (
    creme_fraiche_grams,
    entries,
    herb_bundle_grams,
    package_weight_alternative,
    project_reviewed_quantity,
)


class Item(SimpleNamespace):
    def model_copy(self, update):
        return Item(**{**vars(self), **update})


def item(name, **more):
    fields = {"name": name, "brand": None, "category": "", "gtin": None, "store_id": "own:ica:1", "product_id": "p",
              "sale_model": "fixed_package", "purchase_terms": None, "package_quantity": 200.0, "package_unit": "ml",
              "usable_quantity": 200.0, "usable_unit": "ml", "quantity_confidence": QuantityConfidence.EXACT,
              "price": 19.95, "comparison_price": None, "comparison_unit": None,
              "source_provenance": SimpleNamespace(source_snapshot_id="s1")}
    return Item(**{**fields, **more})


def test_garam_masala_with_salt_and_sugar_counts():
    key = next(k for k, r in entries().items() if r["name"] == "garam masala" and r["form"] == "dry")
    product = item("Garam Masala Indian Spices", category="Kryddor", package_quantity=33.0, package_unit="g",
                   usable_quantity=33.0, usable_unit="g")
    fact = SimpleNamespace(ingredients=("Kryddor (ingefära, spiskummin, koriander), paprika, salt, lök, vitlök, socker.",),
                           conflicts=(), field_sources={}, product_classification=())
    assert package_weight_alternative(entries()[key], product, fact)
    fact.ingredients = ("Kryddor, vetemjöl, salt.",)
    assert not package_weight_alternative(entries()[key], product, fact)


@pytest.mark.parametrize("name,grams", [("Crème Fraiche 32%", 200.0), ("Crème Fraiche Lätt/Kokbar", 200.0),
                                        ("Laktosfri Créme Fraiche Lätt 13%", 200.0), ("Crème fraiche Paprika & Chili", None),
                                        ("Bearnaise Lätt Crème Fraiche", None), ("Minifraiche 5%", None)])
def test_creme_fraiche_millilitres_count_as_grams(name, grams):
    assert creme_fraiche_grams(item(name)) == grams


def test_creme_fraiche_projection_is_approximate():
    projected = project_reviewed_quantity(item("Crème Fraiche"), None, allow_estimates=True, required_unit="g")
    assert (projected.usable_quantity, projected.usable_unit) == (200.0, "g")
    assert projected.quantity_confidence == QuantityConfidence.ESTIMATED
    assert project_reviewed_quantity(item("Crème Fraiche"), None, allow_estimates=False, required_unit="g").usable_unit == "ml"


@pytest.mark.parametrize("name,ok", [("Tofu Naturell Eko", True), ("Tofu naturell Eko", True), ("Tofu Fast", True),
                                     ("Tofu Silkesmjuk Eko", False), ("Tofu Bokspånsrökt", False), ("Tofu Friterad", False)])
def test_plain_tofu_is_firm(name, ok):
    product = item(name, package_unit="g", usable_unit="g")
    assert _requirements_compatible("tofu", ("firm",), product, None) is ok


def bundle(name, price=19.95, rate=199.5, **more):
    fields = {"category": "Frukt & Grönt > Färska kryddor > Koriander", "sale_model": "unknown", "package_quantity": None,
              "package_unit": None, "usable_quantity": None, "usable_unit": None, "price": price, "comparison_price": rate,
              "comparison_unit": "kg", "quantity_confidence": QuantityConfidence.UNKNOWN}
    return item(name, **{**fields, **more})


def test_herb_bundle_weight_from_price_and_price_per_kilo():
    assert herb_bundle_grams(bundle("Koriander bunt klass 1 ICA")) == 100.0
    projected = project_reviewed_quantity(bundle("Koriander bunt klass 1 ICA"), None, allow_estimates=True, required_unit="g")
    assert (projected.package_quantity, projected.usable_quantity, projected.sale_model) == (100.0, 100.0, "fixed_package")
    assert projected.quantity_confidence == QuantityConfidence.ESTIMATED


@pytest.mark.parametrize("product", [
    bundle("Koriander i kruka Ekologisk 1-p KRAV Klass 1", category="Frukt & Grönt > Färska kryddor > Koriander i kruka"),
    bundle("Koriander i bunt, Mynta i bunt"),
    bundle("Koriander bunt", rate=18.45, comparison_unit_override=True),
    bundle("Koriander bunt", price=60.0, rate=100.0),
])
def test_no_weight_for_pots_mixed_bundles_or_implausible_weights(product):
    if getattr(product, "comparison_unit_override", False):
        product.comparison_unit = "st"
    assert herb_bundle_grams(product) is None


def test_a_weighed_bundle_is_fresh_coriander():
    from app.services.intake_product_links import compatible

    key = next(k for k, r in entries().items() if r["name"] == "koriander" and r["kind"] == "frozen_edible")
    projected = project_reviewed_quantity(bundle("Koriander bunt klass 1 ICA", price=17.12, rate=171.2), None,
                                          allow_estimates=True, required_unit="g")
    assert compatible(key, projected)


@pytest.mark.parametrize("name,category,grams,juice,ml", [
    ("Lime Klass 1", "Frukt & grönt", 75.0, "limejuice", 35.6325),
    ("Lime ca Klass 1 ICA", "Frukt & Grönt > Frukt > Citrusfrukt > Lime", 90.0, "limejuice", 42.759),
    ("Lime 3-pack Eko", "Citrusfrukt", 300.0, "limejuice", 142.53),
    ("Citron Klass 1", "Frukt & grönt", 150.0, "citronjuice", 63.795),
    ("Citroner Klass 2", "Frukt & grönt > Citron & Lime", 500.0, "citronjuice", 212.65),
])
def test_limes_and_lemons_are_bought_for_their_juice(name, category, grams, juice, ml):
    from app.services.complete_recipes import product_form_compatible

    product = item(name, category=category, package_quantity=grams, package_unit="g", usable_quantity=grams, usable_unit="g")
    projected = project_reviewed_quantity(product, None, allow_estimates=True, required_unit="ml")
    assert (projected.usable_quantity, projected.usable_unit) == (ml, "ml")
    assert projected.quantity_confidence == QuantityConfidence.ESTIMATED
    recipe = SimpleNamespace(design=True, preparation=SimpleNamespace(input_forms={juice: "as_sold"}),
                             ingredients=[SimpleNamespace(name=juice, product_requirements=["pure_juice"])])
    assert product_form_compatible(recipe, juice, projected, None)
    other = "citronjuice" if juice == "limejuice" else "limejuice"
    recipe.preparation.input_forms = {other: "as_sold"}
    recipe.ingredients = [SimpleNamespace(name=other, product_requirements=["pure_juice"])]
    assert not product_form_compatible(recipe, other, projected, None)


@pytest.mark.parametrize("name,category", [("Lime Pressad", "Skafferi"), ("Lime Blad Torkade", "Skafferi"),
                                           ("Citron Lime Lättdryck", "Dryck"), ("Lime Klass 1", "Fryst > Frukt")])
def test_other_lime_products_are_not_squeezed_fruit(name, category):
    from app.services.intake_product_links import fresh_citrus_juice

    product = item(name, category=category, package_quantity=75.0, package_unit="g", usable_quantity=75.0, usable_unit="g")
    assert fresh_citrus_juice(product) is None


def test_no_juice_estimate_without_consent():
    product = item("Lime Klass 1", category="Frukt & grönt", package_quantity=75.0, package_unit="g",
                   usable_quantity=75.0, usable_unit="g")
    assert project_reviewed_quantity(product, None, allow_estimates=False, required_unit="ml").usable_unit == "g"


def test_a_fresh_lime_is_a_confident_match_for_lime_juice():
    from app.services.product_semantics import SemanticConfidence, evaluate_product_semantics

    product = item("Lime Klass 1", category="Frukt & grönt", package_quantity=75.0, package_unit="g", usable_quantity=75.0,
                   usable_unit="g", canonical_food="lime klass 1 75g", product_role=None, product_form=None,
                   food_family=None, semantic_confidence="low")
    result = evaluate_product_semantics("limejuice", product)
    assert result.compatible and result.confidence == SemanticConfidence.HIGH
    assert not evaluate_product_semantics("citronjuice", product).compatible


# Owner decision 2026-12-13: "bröd" is any plain soft bread from the bread shelf.
def bread(name, category, ingredients):
    from app.services.complete_recipes import _whole_food_identity

    product = SimpleNamespace(name=name, brand=None, category=category, product_id="b",
                              source_provenance=None, product_form=None)
    fact = SimpleNamespace(ingredients=(ingredients,), product_classification=(), field_sources={})
    return _whole_food_identity("bröd", "as_sold", product, fact)


@pytest.mark.parametrize("name, category, ingredients", [
    ("Fiberfrisk", "Bröd & Bageri > Bröd > Matbröd",
     ("Ingredienser: vatten, vetemjöl*, rågkärnor* (16%), fullkornsmjöl av vete*, surdeg av råg* (3%), "
     "vetegluten, fullkornsmjöl av råg*, rågmjöl*, salt, fermenterat vetemjöl, jäst. *Ekologisk råvara.")),
    ("Surdegsbröd Lantgoda", "Bröd & Bageri > Bröd > Ljust bröd",
     ("vetemjöl, vatten, fullkornsvetemjöl*, surdeg på vete (10%), havregryn*, krossade fullkornskärnor "
     "av dinkelvete* och vete*, vetegluten, linfrö, solrosfrön, salt med jod, jäst, emulgeringsmedel "
     "(mono- och diglycerider av fettsyror), enzymer (amylas, xylanas).")),
    ("Frönuftig", "Mörkt & grovt bröd",
     ("Ingredienser: vetemjöl¹, vatten, surdeg (råg)¹ (7%), fullkornsrågmjöl¹, hampafrö (1,9%), vetegluten, "
     "rapsolja¹, salt, jäst¹. ¹Ekologisk ingrediens.")),
    ("Källarfranska", "Bröd & Bageri > Bröd > Butiksbakat bröd",
     ("Ingredienser: brödmix (vetemjöl, vetegluten, vetemalt, mjölbehandlingsmedel (askorbinsyra, amylas, "
     "xylanas)), vatten, jäst, vegetabilisk olja (raps), salt.")),
])
def test_plain_soft_bread_from_the_bread_shelf(name, category, ingredients):
    assert bread(name, category, ingredients)


PLAIN = "vetemjöl, vatten, jäst, rapsolja, salt"


@pytest.mark.parametrize("name, category, ingredients", [
    ("Vörtbröd med Russin", "Bröd & Bageri > Bröd > Matbröd", "vetemjöl, vatten, vört, russin, jäst, salt"),
    ("Osttriangel", "Ljust bröd", "vetemjöl, vatten, ost 4,8%, jäst, salt"),
    ("Mjölklimpa", "Ljust bröd", "vetemjöl, vatten, mjölk, jäst, salt"),
    ("Långfranska", "Ljust bröd", "vetemjöl, vatten, jäst, vegetabiliskt fett och olja (palm, raps), salt"),
    ("Brioche", "Ljust bröd", "vetemjöl, vatten, ägg, smör, socker, jäst, salt"),
    ("Kavring", "Bröd & Bageri > Bröd > Matbröd", PLAIN),
    ("Korvbröd", "Bröd & Bageri > Snabbmatsbröd > Korvbröd torrt", PLAIN),
    ("Knäckebröd Råg", "Knäckebröd hel", PLAIN),
    ("Grovbröd", "Bröd & Bageri > Glutenfritt > Bröd GF", PLAIN),
    ("Baguette", "Fryst > Fryst bröd & bageri > Bröd", PLAIN),
    ("Frallor", "Bröd & kakor > Matbröd > Grädda hemma", PLAIN),
    ("Grovbröd", "Bröd & Bageri > Fikabröd > Kaffebröd", PLAIN),
    ("Grovbröd", "Ljust bröd", "vetemjöl, vatten, jäst, salt, e621"),
])
def test_other_breads_and_shelves_are_not_plain_bread(name, category, ingredients):
    assert not bread(name, category, ingredients)


def test_a_bread_without_a_declaration_still_needs_its_exact_name():
    from app.services.complete_recipes import _whole_food_identity

    product = SimpleNamespace(name="Fiberfrisk", brand=None, category="Bröd & Bageri > Bröd > Matbröd",
                              product_id="b", source_provenance=None, product_form=None)
    assert not _whole_food_identity("bröd", "as_sold", product, None)


def test_the_bread_shelf_supplies_candidates_only_for_bread():
    from app.services.meal_prepared_artifacts import shelf_positions

    products = [SimpleNamespace(name="Fiberfrisk", category="Bröd & Bageri > Bröd > Matbröd"),
                SimpleNamespace(name="Kanelbulle", category="Bröd & Bageri > Bröd > Matbröd"),
                SimpleNamespace(name="Knäckebröd", category="Knäckebröd hel"),
                SimpleNamespace(name="Gurka", category="Frukt & Grönt")]
    universe = SimpleNamespace(universe=SimpleNamespace(products=products))
    assert shelf_positions(universe, "bröd") == [0]
    assert shelf_positions(universe, "gurka") == ()


@pytest.mark.parametrize("name, category, ok", [
    ("Fiberfrisk", "Bröd & bageri > Bröd > Matbröd", True),
    ("Bergis", "Bröd & bageri > Bröd > Butiksbakat bröd", True),
    ("Kanelbulle", "Bröd & bageri > Bröd > Matbröd", False),
    ("Fiberfrisk", "Bröd & bageri > Fikabröd > Kaffebröd", False),
])
def test_a_bread_shelf_product_is_bread_for_the_matcher(name, category, ok):
    from app.services.product_semantics import SemanticConfidence, evaluate_product_semantics

    product = SimpleNamespace(name=name, category=category, canonical_food=name.casefold(), brand=None,
                              product_role=None, product_form=None, semantic_confidence="low")
    result = evaluate_product_semantics("bröd", product)
    assert result.compatible is ok
    if ok:
        assert result.confidence == SemanticConfidence.HIGH


@pytest.mark.parametrize("category, ok", [
    ("Bröd & Kakor > Matbröd > Mörkt & Grovt bröd > Mörkt skivat bröd", True),
    ("Bröd & Kakor > Matbröd > Ljust bröd > Lantbröd", True),
    ("Bröd & Kakor > Matbröd > Surdegsbröd", True),
    ("Bröd & Kakor > Bageribröd", True),
    ("Bröd & Kakor > Matbröd > Mörkt & Grovt bröd > Vörtbröd", False),
    ("Bröd & Kakor > Matbröd > Mjukt tunnbröd & Vetekakor > Vetekakor", False),
    ("Bröd & Kakor > Matbröd > Fryst bröd", False),
    ("Bröd & Kakor > Glutenfritt bröd & Kakor > Glutenfritt bröd > Glutenfritt färskt bröd", False),
    ("Jul > Julmat > Julbröd & Ost", False),
])
def test_ica_bread_shelves_under_the_bread_and_cakes_department(category, ok):
    from app.services.complete_recipes import soft_bread_shelf

    assert soft_bread_shelf(category, "rågform") is ok


@pytest.mark.parametrize("name,declared,ok", [
    # ICA and Willys: unsalted peanuts roasted in oil, the word "rostade" not written.
    ("Jordnötter osaltade", "JORDNÖTTER (96%), solrosolja, shea-/ kokosolja. Kan innehålla spår av NÖTTER.", True),
    ("Jordnötter Osaltade", "INGREDIENSER: JORDNÖTTER, solrosolja. Kan innehålla spår av CASHEWNÖT.", True),
    ("Rostade Jordnötter Osaltade", None, True),
    ("Jordnötter Salta", "JORDNÖTTER (94%), solrosolja, shea-/ kokosolja, salt.", False),
    ("Jordnötter Torrostade", "JORDNÖTTER 95%, salt, rismjöl, förtjockningsmedel (gummi arabicum)", False),
    ("Jordnötter osaltade", None, False),
    ("Jordnötter med skal", "JORDNÖTTER.", False),
])
def test_unsalted_peanuts_roasted_in_oil_are_roasted_peanuts(name, declared, ok):
    from app.services.complete_recipes import product_form_compatible

    product = item(name, category="Snacks > Nötter", package_quantity=250.0, package_unit="g",
                   usable_quantity=250.0, usable_unit="g")
    fact = None if declared is None else SimpleNamespace(
        ingredients=(declared,), conflicts=(), field_sources={}, product_classification=(),
        source_product_id="p", source_snapshot_id="s1", ingredients_complete=True)
    recipe = SimpleNamespace(design=True, preparation=SimpleNamespace(input_forms={"jordnötter": "as_sold"}),
                             ingredients=[SimpleNamespace(name="jordnötter", product_requirements=["pack:peanuts"])])
    assert bool(product_form_compatible(recipe, "jordnötter", product, fact)) is ok
