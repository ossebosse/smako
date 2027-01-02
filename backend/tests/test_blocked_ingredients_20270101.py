"""Owner request 2027-01-01: solve the blocked ingredients before the release.

Names, shelves and declarations below are the stores' own (Coop, Willys, Hemköp
and City Gross). A rule may only accept the food itself; the look-alikes that
stand on the same shelves stay out.
"""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.models.product import QuantityConfidence
from app.services.content_pack_requirements import compatible as requirements_compatible
from app.services.intake_product_links import (
    compatible,
    entries,
    fresh_produce_usable,
    project_reviewed_quantity,
    search_positions,
    volume_mass_foods,
    volume_mass_usable,
)

ROOT = Path(__file__).resolve().parents[2]
WATER = re.compile(r"(?<![\d,.])(\d+(?:,\d+)?) ml vatten")


class Item(SimpleNamespace):
    def model_copy(self, *, update):
        return Item(**(vars(self) | update))


def item(name, category, amount=500.0, unit="g", **changes):
    values = {"name": name, "brand": None, "gtin": None, "product_id": "p", "store_id": "context:coop:x",
              "category": category, "sale_model": "fixed_package", "purchase_terms": None, "sale_unit": "st",
              "package_quantity": amount, "package_unit": unit, "usable_quantity": amount, "usable_unit": unit,
              "quantity_confidence": QuantityConfidence.EXACT,
              "source_provenance": SimpleNamespace(source_snapshot_id="s", retailer_product_id=None)}
    return Item(**(values | changes))


def by_weight(name, category, amount):
    """A piece sold by weight, with the store's own approximate weight."""
    return item(name, category, amount, sale_model="variable_weight_package", sale_unit="kg",
                quantity_confidence=QuantityConfidence.ESTIMATED)


def fact(*ingredients):
    return SimpleNamespace(ingredients=list(ingredients), field_sources={}, conflicts=(), ingredients_complete=True,
                           source_product_id="p", source_snapshot_id="s")


def row_key(name, form):
    return next(k for k, row in entries().items() if (row["name"], row["form"]) == (name, form))


DRY = "Torra baljväxter > Ärtor, Linser & Bönor"
FISH = "Övriga skaldjur > Färsk fisk"
COFFEE = "Dryck > Kaffe > Bönkaffe"

ACCEPTED = [
    ("padrónpaprika", "raw_edible", item("Padronpaprika Klass 1", "Frukt & grönt > Grönsaker > Paprika", 200.0), None),
    ("padrónpaprika", "raw_edible", item("Paprika Padron", "Paprika", 200.0), None),
    ("padrónpaprika", "raw_edible", item("Peppar Padron", "Färska örter & smaksättare", 200.0), None),
    ("hirs", "dry", item("Glutenfri Hirs Eko", "Bulgur, Couscous & Matvete"), fact("Ekologisk hirs*, skalad")),
    ("filmjölk", "as_sold", item("Filmjölk 3%", "Naturell fil", 1000.0, "ml"), None),
    ("musslor", "as_sold", item("Blåmusslor", FISH, 1000.0), fact("BLÅMUSSLOR (Mytilus edulis), fångade med skrapor i Nordsjön")),
    ("musslor", "as_sold", by_weight("Blåmusslor", "Fisk & skaldjur", 1000.0), None),
    ("fläsklever", "raw_edible", by_weight("Grislever i Bit Sverige", "Kött, chark & fågel > Kött > Inälvsmat", 350.0), None),
    ("gröna mungbönor", "dry", item("Mungbönor Gröna", DRY, 800.0), fact("Torkade gröna mungbönor.")),
    ("gröna mungbönor", "dry", item("Mungbönor", "Skafferi"), None),
    ("svarta linser", "dry", item("Beluga Linser", DRY), fact("Torkade Belugalinser.")),
    ("svarta linser", "dry", item("Linser Svarta Beluga", "Linser"), fact("Torkade belugalinser.")),
    ("svarta linser", "dry", item("Belugalinser Eko", "Linser"), fact("Ekologiska belugalinser.", "Kan innehålla spår av vete.")),
    ("kaffe", "dry", item("Bryggkaffe Mellanrost", COFFEE, 450.0), None),
    ("kaffe", "dry", item("Prezzo Mellanrost Bryggkaffe", "Skafferi", 450.0), None),
    ("hel varmrökt makrill", "as_sold", by_weight("Varmrökt Makrill", "Fisk & skaldjur > Rökt fisk", 400.0),
     fact("MAKRILL (Scomber scombrus)", "salt")),
]

REJECTED = [
    ("padrónpaprika", "raw_edible", item("Paprika Padron Chips", "Snacks > Paprika", 200.0), None),
    ("padrónpaprika", "raw_edible", item("Paprika Spets", "Frukt & grönt > Grönsaker > Paprika", 200.0), None),
    ("hirs", "dry", item("Flerkorn Bröd Surdeg Hirs Quinoa Glutenfri", "Glutenfritt", 300.0), None),
    ("hirs", "dry", item("Kyckling Hirs Bowl", "Färdigmat", 325.0), None),
    ("hirs", "dry", item("Hirs", "Husdjur > Fågel"), None),
    ("filmjölk", "as_sold", item("Filmjölk Jordgubb 2,6%", "Fruktfil", 1000.0, "ml"), None),
    ("filmjölk", "as_sold", item("Filmjölk 3%", "Naturell fil", 1000.0, "ml"), fact("filmjölk", "socker")),
    ("musslor", "as_sold", item("Blåmusslor Fryst", "Fisk & skaldjur > Frysta skaldjur", 450.0), None),
    ("musslor", "as_sold", item("Blåmusslor", "Fisk & skaldjur", 450.0), fact("Kokta blåmusslor utan skal")),
    ("musslor", "as_sold", item("Blåmusslor i Vitvinssås", FISH, 500.0), None),
    ("fläsklever", "raw_edible", by_weight("Ungnötslever Bit", "Kött > Inälvsmat", 650.0), None),
    ("fläsklever", "raw_edible", item("Leverpastej", "Chark > Pastej", 200.0), None),
    ("gröna mungbönor", "dry", item("Mung Bean Burger Fryst", "Vegetariskt > Fryst vegetariskt", 360.0), None),
    ("gröna mungbönor", "dry", item("Mungbönor", "Bönor & linser", 380.0), fact("mungbönor", "vatten", "salt")),
    # A carton of ready-cooked lentils can have the same plain name.
    ("svarta linser", "dry", item("Belugalinser", "Linser", 380.0), None),
    ("svarta linser", "dry", item("Beluga Linser", "Linser", 500.0), fact("belugalinser", "vatten")),
    ("svarta linser", "dry", item("Linser Gröna", DRY), None),
    ("svarta linser", "dry", item("Linser", DRY), None),
    ("kaffe", "dry", item("Hela Bönor Mellanrost", COFFEE, 450.0), None),
    ("kaffe", "dry", item("Bryggkaffe Koffeinfritt Mellanrost", COFFEE, 425.0), None),
    ("kaffe", "dry", item("Cold Brew Kaffekoncentrat", "Dryck > Kaffe > Snabbkaffe", 500.0, "ml"), None),
    ("hel varmrökt makrill", "as_sold", by_weight("Varmrökt Makrillfilé Jägarkryddad", "Fisk & skaldjur > Rökt fisk", 200.0), None),
    ("hel varmrökt makrill", "as_sold", by_weight("Varmrökt Makrill", "Fisk & skaldjur > Rökt fisk", 400.0),
     fact("MAKRILL (Scomber scombrus)", "salt", "socker", "svartpeppar")),
    ("hel varmrökt makrill", "as_sold", item("Makrillfilé i Tomatsås", "Skafferi > Fiskkonserver", 125.0), None),
]


@pytest.mark.parametrize("name,form,product,declaration", ACCEPTED)
def test_the_food_itself_is_accepted(name, form, product, declaration):
    assert compatible(row_key(name, form), product, declaration)


@pytest.mark.parametrize("name,form,product,declaration", REJECTED)
def test_other_foods_and_forms_stay_out(name, form, product, declaration):
    assert not compatible(row_key(name, form), product, declaration)


def test_only_foods_sold_by_approximate_weight_may_be_estimated():
    assert not compatible(row_key("padrónpaprika", "raw_edible"),
                          by_weight("Padronpaprika", "Frukt & grönt > Grönsaker > Paprika", 200.0))


FRUIT = "Frukt & grönt > Frukt > Melon"


@pytest.mark.parametrize("name,shelf,grams,food,edible", [
    ("Melon Vatten Mini Kärnfri Klass 1", FRUIT, 2100.0, "vattenmelon", 966.0),
    ("Vattenmelon Mini", "Melon", 2200.0, "vattenmelon", 1012.0),
    ("Kokbanan", "Frukt & grönt > Frukt > Exotisk frukt", 300.0, "matbanan", 195.0),
    ("Matbanan", "Banan", 300.0, "matbanan", 195.0),
])
def test_peel_and_rind_are_counted_away(name, shelf, grams, food, edible):
    product = by_weight(name, shelf, grams)
    assert fresh_produce_usable(product) == (food, pytest.approx(edible))
    for wanted in {"matbanan": ("matbanan", "grön matbanan")}.get(food, (food,)):
        planned = project_reviewed_quantity(product, None, allow_estimates=True, required_unit="g", ingredient=wanted)
        assert (planned.usable_quantity, planned.quantity_confidence) == (pytest.approx(edible), QuantityConfidence.ESTIMATED)
        assert compatible(row_key(wanted, "raw_edible"), planned)
    # Without the person's yes to estimates nothing is converted.
    assert project_reviewed_quantity(product, None, allow_estimates=False, required_unit="g") is product


def test_a_recipe_that_weighs_the_plantain_with_its_peel_keeps_the_whole_weight():
    # "Manchamanteles" buys 600 g with the peel on; counting it away would buy twice as many.
    product = by_weight("Kokbanan", "Frukt & grönt > Frukt > Exotisk frukt", 300.0)
    for wanted in ("kokbanan med skal", None):
        assert project_reviewed_quantity(product, None, allow_estimates=True, required_unit="g", ingredient=wanted) is product


@pytest.mark.parametrize("name,shelf", [
    ("Vattenmelon", "Godispåsar"), ("Banan", "Banan"), ("Banan Eko", "Frukt & grönt > Frukt > Banan"),
    ("Melon Honung", FRUIT), ("Kokbanan Chips", "Snacks"),
])
def test_candy_and_ordinary_bananas_are_other_foods(name, shelf):
    produce = fresh_produce_usable(by_weight(name, shelf, 300.0))
    assert produce is None or produce[0] not in {"vattenmelon", "matbanan"}


def test_coconut_oil_in_millilitres_covers_a_recipe_in_grams():
    oil = item("Kokosolja Neutral", "Skafferi > Olja & vinäger > Övriga oljor", 500.0, "ml")
    assert volume_mass_usable(oil) == ("kokosolja", 450.0, "g")
    planned = project_reviewed_quantity(oil, None, allow_estimates=True, required_unit="g")
    assert (planned.usable_quantity, planned.usable_unit, planned.quantity_confidence) == (450.0, "g", QuantityConfidence.ESTIMATED)
    assert compatible(row_key("kokosolja", "as_sold"), planned)
    assert not compatible(row_key("kokosolja", "as_sold"), oil)
    assert project_reviewed_quantity(oil, None, allow_estimates=False, required_unit="g") is oil


def test_cultured_milk_in_grams_covers_a_recipe_in_millilitres():
    milk = item("Filmjölk Original 3%", "Mejeri, ost & ägg > Filmjölk & yoghurt > Filmjölk", 1500.0)
    planned = project_reviewed_quantity(milk, None, allow_estimates=True, required_unit="ml")
    assert (planned.usable_quantity, planned.usable_unit) == (1500.0, "ml")
    key = next(k for k, row in entries().items() if (row["name"], row["form"], row["unit"]) == ("filmjölk", "as_sold", "ml"))
    assert compatible(key, planned) and not compatible(key, milk)


@pytest.mark.parametrize("product,declaration", [
    (item("Kokosfett", "Skafferi > Matfett", 250.0, "ml"), None),
    (item("Kokosolja", "Hår & hud > Hudvård", 200.0, "ml"), None),
    (item("Kokosolja Neutral", "Skafferi", 500.0, "ml"), fact("kokosolja", "solrosolja")),
    (item("Kokosolja", "Skafferi", 500.0, "ml"), fact("fullhärdat kokosfett")),
    (item("Fil Blåbär", "Fruktfil", 1000.0), None),
    (item("Filmjölk Original", "Naturell fil", 1000.0), fact("filmjölk", "jordgubbar", "socker", "arom")),
])
def test_other_fats_and_sweetened_milk_are_not_converted(product, declaration):
    assert volume_mass_usable(product, declaration) is None


def test_the_published_weights_are_the_ones_used():
    assert {name: food["g_per_dl"] for name, food in volume_mass_foods().items()} == {"kokosolja": 90, "filmjölk": 100}
    edible = json.loads((ROOT / "backend/app/data/nutrition/fresh-produce-edible-20261212.json").read_bytes())["foods"]
    assert (edible["vattenmelon"]["edible_percent"], edible["matbanan"]["edible_percent"]) == (46, 65)


TORTILLA = "Skafferi > Texmex > Bröd, chips & skal"


@pytest.mark.parametrize("name,brand,declaration,accepted", [
    ("Tortilla Original Medium 8-pack", "Santa Maria", None, True),
    ("Tortilla Original Large 6-pack", "Garant", None, True),
    ("Tortilla Original Large", "GARANT", fact(), True),
    ("Tortilla Original Medium", "Santa Maria", fact("VETEMJÖL 72 %", "vatten", "rapsolja"), True),
    # A declaration always wins over the name.
    ("Tortilla Original Medium", "Santa Maria", fact("majsmjöl", "vatten"), False),
    # City Gross sells a gluten-free bread as plain "Tortilla Medium".
    ("Tortilla Medium", "Old El Paso", None, False),
    ("Tortilla Original Medium", "Old El Paso", None, False),
    ("Tortilla Corn Medium", "Santa Maria", None, False),
    ("Tortilla Original Glutenfri", "Santa Maria", None, False),
])
def test_wheat_tortillas_without_a_declaration(name, brand, declaration, accepted):
    product = item(name, TORTILLA, 320.0, brand=brand, canonical_food="tortillas", semantic_confidence="high")
    assert requirements_compatible(("tortilla",), product, declaration) is accepted


def test_products_are_found_under_the_recipe_name():
    shelf = [item("Melon Vatten Mini Klass 1", FRUIT), item("Kokbanan", "Frukt"), item("Grislever i Bit", "Kött"),
             item("Beluga Linser", DRY), item("Kokosolja Neutral", "Skafferi", 500.0, "ml"), item("Peppar Padron", "Paprika"),
             item("Bryggkaffe Mellanrost", COFFEE), item("Mjölk", "Mejeri")]
    prepared = SimpleNamespace(universe=SimpleNamespace(products=shelf),
                               product_search_cache=SimpleNamespace(get_or_compute=lambda _key, compute: compute()))
    found = search_positions(prepared)
    for n, names in enumerate([("vattenmelon",), ("matbanan", "grön matbanan"), ("fläsklever",), ("svarta linser",),
                               ("kokosolja",), ("padrónpaprika",), ("kaffe",)]):
        assert all(n in found[name] for name in names), names
    assert not any(7 in positions for positions in found.values())


def review():
    return json.loads((ROOT / "docs/reviews/blocked-ingredients-20270101/recipe-review.json").read_bytes())


def test_the_new_recipe_versions_cook_what_the_stores_sell():
    from app.services.meal_library_content import identity, load_entries, manifest_entries
    from app.services.recipe_library import current_recipes

    manifest = manifest_entries()
    issued = {identity(r): r for r in load_entries([*manifest["current"], *manifest["history"]])}
    active = {identity(r) for r in current_recipes()}
    rows = review()["corrected"]
    assert len(rows) == 21
    unavailable = {("kokta ägg", "cooked_drained"), ("ägg", "cooked_drained"), ("gröna mungbönor", "cooked_drained"),
                   ("svarta linser", "cooked_drained"), ("kaffe", "as_sold"), ("runda risnudlar", "dry"),
                   ("apelsinskal", "raw_edible")}
    for row in rows:
        old, new = issued[row["previous_id"]], issued[row["runtime_id"]]
        assert row["runtime_id"] in active and row["previous_id"] not in active
        assert (old.design.content_sha256, new.design.content_sha256) == (row["previous_content_sha256"], row["content_sha256"])
        assert {(i.canonical_name, i.form) for i in old.ingredients} & unavailable
        assert not {(i.canonical_name, i.form) for i in new.ingredients} & unavailable
        assert new.name == old.name and new.design.provenance.cooking_test == "not_cooked"
        assert new.design.total_minutes >= old.design.total_minutes


@pytest.mark.parametrize("base,name,text", [
    ("smako-thai-double-cooked-eggs-tamarind", "ägg", "Koka tills de är hårdkokta"),
    ("smako-swedish-snack-filled-egg-halves", "ägg", "Koka tills de är hårdkokta"),
    ("smako-indian-mungbean-coconut-soup", "gröna mungbönor", "Koka mungbönorna kraftigt i tio minuter"),
    ("smako-thai-mushroom-mung-congee", "gröna mungbönor", "Koka mungbönorna kraftigt i tio minuter"),
    ("smako-indian-black-lentil-cashew-pot", "svarta linser", "Sjud linserna under lock cirka 25 minuter"),
    ("smako-italian-snack-coffee-dipped-sponge-layer-cup", "kaffe", "Brygg starkt kaffe"),
])
def test_the_raw_food_is_cooked_before_it_is_used(base, name, text):
    from app.services.recipe_library import current_recipes

    recipes = [r for r in current_recipes() if r.design and r.design.base_id == base]
    assert recipes
    for recipe in recipes:
        cooked = next(s for s in recipe.design.steps if text in s.text)
        assert any(k.startswith(name + "|") for k in cooked.ingredient_keys)
        later = [s for s in recipe.design.steps if cooked.id in s.depends_on]
        assert later and all(recipe.design.steps.index(s) > recipe.design.steps.index(cooked) for s in later)


SUBSTITUTES = {"bittergurka": "zucchini", "mungbönsstärkelse": "potatismjöl", "sattu": "kikärtsmjöl", "fjälster": None,
               "mangold": "grönkål", "rökt makrill": "hel varmrökt makrill"}


def test_the_six_substitutes_are_written_out_and_never_silent():
    """The owner accepted these six on 2027-01-01; the texts and names must say what is used."""
    from app.services.meal_library_content import identity, load_entries, manifest_entries
    from app.services.recipe_library import current_recipes

    manifest = manifest_entries()
    issued = {identity(r): r for r in load_entries([*manifest["current"], *manifest["history"]])}
    active = {identity(r): r for r in current_recipes()}
    rows = json.loads((ROOT / "docs/reviews/unsold-substitutes-20270101/recipe-review.json").read_bytes())["corrected"]
    assert len(rows) == 20
    for row in rows:
        old, new = issued[row["previous_id"]], active[row["runtime_id"]]
        assert row["previous_id"] not in active
        assert (old.design.content_sha256, new.design.content_sha256) == (row["previous_content_sha256"], row["content_sha256"])
        before, after = ({i.canonical_name for i in r.ingredients} for r in (old, new))
        gone = before - after
        assert len(gone) == 1 and after - before == {SUBSTITUTES[next(iter(gone))]} - {None}
        text = " ".join([new.name, *new.instructions, *(c.name for c in new.design.components)]).casefold()
        assert not any(word in text for word in ("bittergurk", "mungb", "sattu", "fjälst", "mangold", "glasnudlar med"))
        assert new.design.provenance.cooking_test == "not_cooked"
    assert not {i.canonical_name for r in active.values() for i in r.ingredients} & set(SUBSTITUTES)


def test_a_whole_smoked_mackerel_is_fish_and_claims_no_edible_share():
    from app.services.diet_policy import (
        FINFISH_INGREDIENTS,
        ingredient_is_excluded,
        recipe_contains_fish,
    )
    from app.services.intake_product_links import gross_purchase_input
    from app.services.recipe_library import current_recipes

    assert "hel varmrökt makrill" in FINFISH_INGREDIENTS
    recipes = [r for r in current_recipes() if any(i.canonical_name == "hel varmrökt makrill" for i in r.ingredients)]
    assert recipes
    for recipe in recipes:
        assert gross_purchase_input(recipe, "hel varmrökt makrill")
        assert recipe_contains_fish(recipe) and ingredient_is_excluded("hel varmrökt makrill", ["fisk"])


def test_the_water_in_the_new_versions_follows_the_portions():
    """CI 2027-01-01: nine versions kept the earlier recipe's water amounts, so the text never scaled."""
    from app.services.meal_library_content import identity
    from app.services.recipe_library import _scaled, current_recipes, supports_servings

    active = {identity(r): r for r in current_recipes()}
    ids = [row["runtime_id"] for name in ("blocked-ingredients-20270101", "unsold-substitutes-20270101")
           for row in json.loads((ROOT / f"docs/reviews/{name}/recipe-review.json").read_bytes())["corrected"]]
    checked = 0
    for recipe in (active[i] for i in ids):
        doubled = recipe.servings * 2
        assert supports_servings(recipe, doubled)
        scaled = _scaled(recipe, doubled)
        for step, larger in zip(recipe.design.steps, scaled.design.steps, strict=True):
            water = [float(n.replace(",", ".")) for n in WATER.findall(step.text)]
            assert [float(n.replace(",", ".")) for n in WATER.findall(larger.text)] == [2 * n for n in water], (recipe.name, step.id)
            checked += len(water)
    assert checked > 60
