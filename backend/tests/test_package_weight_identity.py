"""Owner decision 2026-11-07: plan firm avocado and brine-free mozzarella on
exact package mass when no edible/drained declaration exists."""
from types import SimpleNamespace

import pytest
from app.models.product import QuantityConfidence
from app.services.intake_product_links import compatible, entries, package_weight_alternative


def key_for(name, form):
    return next(k for k, row in entries().items()
                if row["name"] == name and row["form"] == form and row["kind"] == "definition_only")


AVOCADO = key_for("avokado", "raw_edible")
MOZZARELLA = key_for("mozzarella", "as_sold")


def item(name, category, grams=300.0, **changes):
    values = {"name": name, "brand": None, "gtin": None, "product_id": "p", "store_id": "context:citygross:x",
              "category": category, "sale_model": "fixed_package", "purchase_terms": None,
              "package_quantity": grams, "package_unit": "g", "usable_quantity": grams, "usable_unit": "g",
              "quantity_confidence": QuantityConfidence.EXACT, "source_provenance": None}
    return SimpleNamespace(**(values | changes))


FRUIT = "Frukt & grönt > Frukt > Avokado"
SHREDDED = "Mejeri, ost & ägg > Matlagningsost > Riven ost"


@pytest.mark.parametrize("key,product", [
    (AVOCADO, item("Avokado 2-Pack Eko Hass", FRUIT)), (AVOCADO, item("Avokado 3-Pack", FRUIT)),
    (AVOCADO, item("Avokado Hass", FRUIT, 700.0)), (AVOCADO, item("Avokado Klass 1", FRUIT)),
    (MOZZARELLA, item("Mozzarella Riven", SHREDDED, 150.0)),
    (MOZZARELLA, item("Mozzarella Familjefavoriter Riven 21%", SHREDDED, 500.0)),
])
def test_exact_package_mass_of_the_plain_identity_is_accepted(key, product):
    assert compatible(key, product)


@pytest.mark.parametrize("key,product", [
    (AVOCADO, item("Avokado Tärningar", "Fryst > Frysta grönsaker & kryddor > Grönsaker")),
    (AVOCADO, item("Avokado Ätmogen", FRUIT)),
    (AVOCADO, item("Avokado Stor", FRUIT, quantity_confidence=QuantityConfidence.ESTIMATED)),
    (AVOCADO, item("Avokado", FRUIT, sale_model="sold_by_piece", package_unit="st", usable_unit="st")),
    (AVOCADO, item("Guacamole Avokado", "Kylt > Dipp")),
    (MOZZARELLA, item("Mozzarella", "Mejeri, ost & ägg > Matlagningsost > Mozzarella", 125.0)),
    (MOZZARELLA, item("Mozzarella Bufala Campana", "Mejeri > Matlagningsost > Mozzarella", 260.0,
                      usable_quantity=125.0, quantity_confidence=QuantityConfidence.DERIVED)),
    (MOZZARELLA, item("Mozzarella Sticks", "Fryst färdigmat > Flerportionsrätter")),
    (MOZZARELLA, item("Pizzaost Mozzarella Riven", SHREDDED)),
])
def test_other_forms_estimates_and_composites_stay_rejected(key, product):
    assert not compatible(key, product)


def test_composition_with_brine_or_seasoning_is_rejected():
    assert not compatible(MOZZARELLA, item("Mozzarella Riven", SHREDDED), SimpleNamespace(ingredients=["mozzarella", "lag"], field_sources={}, conflicts=()))
    assert not compatible(AVOCADO, item("Avokado Hass", FRUIT), SimpleNamespace(ingredients=["avokado", "citronsyra"], field_sources={}, conflicts=()))


def test_only_listed_identities_use_package_mass():
    other = next(r for r in entries().values() if r["kind"] == "definition_only" and r["name"] == "purjolök")
    assert not package_weight_alternative(other, item("Purjolök Klass 1", "Frukt & grönt", 200.0))


def row_key(name, form):
    return next(k for k, row in entries().items() if row["name"] == name and row["form"] == form)


SHELF = [
    ("rispapper", "dry", "Rispapper", "Skafferi > Asien > Tillbehör", None),
    ("rispapper", "as_sold", "Rispapper Rund 22 cm", "Tillbehör", None),
    ("bambuskott", "preserved_drained", "Bambuskott Skivade", "Konserver > Grönsakskonserver", None),
    ("varmrökt lax", "as_sold", "Varmrökt Lax Naturell Portionsbit", "Fisk & skaldjur > Fisk > Rökt & gravat", None),
    ("ädelost", "as_sold", "Ädelost Danablu", "Mejeri > Ädelost > Mjuka dessertostar",
     ["pastöriserad komjölk", "salt", "penicillium roqueforti"]),
    # Owner request 2026-12-11: dry sheets and grated parmesan in every chain.
    ("lasagneplattor", "dry", "Lasagneplattor", "Lasagne", None),
    ("lasagneplattor", "dry", "Lasagne Pasta", "Skafferi > Pasta", None),
    ("lasagneplattor", "dry", "Lasagneplattor Eko", "Skafferi > Pasta, ris & matgryn > Pasta", None),
    ("parmesan", "as_sold", "Parmigiano Reggiano 22mån Riven", "Mejeri, ost & ägg > Ost > Riven ost", None),
    ("parmesan", "as_sold", "Riven Parmigiano Reggiano", "Riven ost", None),
    ("parmesan", "as_sold", "Riven Parmigiano Regggiano", "Riven ost", None),
    ("parmesan", "as_sold", "Grovriven Parmesanost", "Riven ost", None),
]


@pytest.mark.parametrize("name,form,label,category,ingredients", SHELF)
def test_shelf_items_on_exact_package_mass(name, form, label, category, ingredients):
    fact = SimpleNamespace(ingredients=ingredients, field_sources={}, conflicts=()) if ingredients else None
    assert compatible(row_key(name, form), item(label, category, 200.0), fact)


@pytest.mark.parametrize("name,form,label,category,ingredients", [
    ("rispapper", "dry", "Rispapper Rullar Räkor", "Kylt > Färdigmat", None),
    ("bambuskott", "preserved_drained", "Bambuskott i Sötsur Sås", "Konserver", None),
    ("varmrökt lax", "as_sold", "Varmrökt Lax Citronpeppar Portionsbit", "Fisk & skaldjur > Fisk > Rökt & gravat", None),
    ("varmrökt lax", "as_sold", "Kallrökt Lax Skivad", "Fisk & skaldjur > Fisk > Rökt & gravat", None),
    ("ädelost", "as_sold", "Ädelost Mjukost", "Mejeri, ost & ägg > Mjukost", None),
    ("ädelost", "as_sold", "Ädelost Päron", "Mejeri, ost & ägg > Mjukost", None),
    ("ädelost", "as_sold", "Ädelost", "Mjukost", ["grönmögelost", "vatten", "hårdost", "smältsalter"]),
    ("lasagneplattor", "dry", "Färsk Pasta Lasagneplattor", "Lasagne > Färsk pasta", None),
    ("lasagneplattor", "dry", "Lasagneplattor Spenat", "Lasagne", None),
    ("lasagneplattor", "dry", "Middagskit Lasagne", "Lasagne", None),
    ("lasagneplattor", "dry", "Lasagne Pasta Glutenfri", "Skafferi > Glutenfritt > Glutenfri pasta", None),
    ("parmesan", "as_sold", "Parmigiano Reggiano 22månader", "Mejeri, ost & ägg > Ost > Matlagningsost", None),
    ("parmesan", "as_sold", "Parmesan Chips", "Glass, godis & snacks > Chips", None),
    ("parmesan", "as_sold", "Riven Grana Padano", "Riven ost", None),
    ("parmesan", "as_sold", "Riven Pizzaost", "Riven ost", None),
])
def test_flavoured_processed_or_other_products_stay_rejected(name, form, label, category, ingredients):
    fact = SimpleNamespace(ingredients=ingredients, field_sources={}, conflicts=()) if ingredients else None
    assert not compatible(row_key(name, form), item(label, category, 200.0), fact)


def bottle(name, category, ml=500.0, **changes):
    return item(name, category, ml, **({"package_unit": "ml", "usable_unit": "ml"} | changes))


OLIVE_OIL = key_for("olivolja", "as_sold")


@pytest.mark.parametrize("name,category", [
    # Owner request 2026-12-11: Coop's own olive oils were missing from the reviewed list.
    ("Olivolja", "Olivolja"), ("Olivolja Extra virgin Eko", "Olivolja"),
    ("Olivolja Classico", "Olivolja"), ("Olivolja Arbequina", "Olivolja"),
    ("Extra virgin Olivolja Florens", "Skafferi > Kryddor & smaksättare > Olja"),
    ("Olivolja Grekisk", "Skafferi > Olja & vinäger > Olivolja"),
])
def test_plain_olive_oil_is_bought_by_its_declared_volume(name, category):
    assert compatible(OLIVE_OIL, bottle(name, category))


@pytest.mark.parametrize("product", [
    bottle("Olivolja Extra virgin Spray", "Olivolja", 200.0),
    bottle("Raps- & olivolja", "Olja & vinäger", 1000.0),
    bottle("Olivolja Citron", "Olivolja"),
    item("Tonfisk i Olivolja", "Konserver", 160.0),
    item("Digestive Olivolja", "Kex", 400.0),
    # A bottle sold without a declared volume (or by weight) is not planned on a guess.
    item("Olivolja", "Olivolja", 460.0),
    bottle("Olivolja", "Olivolja", quantity_confidence=QuantityConfidence.ESTIMATED),
])
def test_olive_oil_rule_keeps_blends_flavours_foods_and_unknown_volumes_out(product):
    assert not compatible(OLIVE_OIL, product)


def test_olive_oil_declared_with_another_oil_is_rejected():
    fact = SimpleNamespace(ingredients=["olivolja", "rapsolja"], field_sources={}, conflicts=())
    assert not package_weight_alternative(entries()[OLIVE_OIL], bottle("Olivolja", "Olivolja"), fact)



ICA_SAUCE = "Skafferi > Smaker från världen > Asien > Asiatiska såser > Fisksås"
ICA_VINEGAR = "Skafferi > Kryddor & smaksättare > Vinäger & ättika > Vinäger"
ICA_SPICE = "Skafferi > Kryddor & smaksättare > Kryddor > Krydda, påse"


@pytest.mark.parametrize("food,form,product", [
    # Owner request 2026-12-12: the chain survey found these plain packs
    # rejected at Coop and ICA while Willys and Hemköp could use them.
    ("fisksås", "as_sold", bottle("Fisksås", ICA_SAUCE, 200.0)),
    ("fisksås", "as_sold", bottle("Fisksås", "Sås", 700.0)),
    ("äppelcidervinäger", "as_sold", bottle("Äppelcidervinäger", ICA_VINEGAR, 300.0)),
    ("äppelcidervinäger", "as_sold", bottle("Äppelcidervinäger ofiltrerad KRAV", ICA_VINEGAR, 500.0)),
    ("rödvinsvinäger", "as_sold", bottle("Rödvinsvinäger Reserva", "Vinäger", 250.0)),
    ("lagerblad", "dry", item("Krydda Lagerblad Hela påse", ICA_SPICE, 4.0)),
    ("lagerblad", "dry", item("Lagerblad Hela", "Kryddor", 6.0)),
    ("garam masala", "dry", item("Garam Masala Indian Spices", "Skafferi", 33.0)),
])
def test_plain_packs_of_the_chain_survey_are_bought_by_their_declared_amount(food, form, product):
    assert compatible(row_key(food, form), product)


@pytest.mark.parametrize("food,form,product", [
    ("fisksås", "as_sold", bottle("Dill Pepparrot Fisksås", "Sås", 250.0)),
    ("fisksås", "as_sold", bottle("Fisksås", ICA_SAUCE, 200.0, quantity_confidence=QuantityConfidence.ESTIMATED)),
    ("äppelcidervinäger", "as_sold", bottle("Äppelcidervinäger Shot Ingefära", "Dryck", 60.0)),
    ("rödvinsvinäger", "as_sold", bottle("Rödvinsvinäger Balsamico Kräm", "Vinäger", 250.0)),
    ("lagerblad", "dry", item("Lagerblad Malen", ICA_SPICE, 10.0)),
    ("garam masala", "dry", bottle("Garam Masala Sås", "Skafferi", 400.0)),
    ("garam masala", "dry", item("Garam Masala Curry Paste", "Skafferi", 200.0)),
])
def test_flavoured_ground_or_estimated_packs_stay_out(food, form, product):
    assert not compatible(row_key(food, form), product)


@pytest.mark.parametrize("name,category", [("Vispgrädde 36%", "Mejeri > Grädde"), ("Laktosfri Vispgrädde 35%", "Laktosfri grädde"),
                                           ("Vispgrädde 3Dl", "Mejeri & ägg > Grädde")])
def test_whipping_cream_is_cream_in_every_chain(name, category):
    assert _cream(name, category, ("GRÄDDE.",))


@pytest.mark.parametrize("name,category,declared", [
    ("Kaffegrädde 10%", "Kaffegrädde & Mellangrädde", ("GRÄDDE.",)),
    ("Havre Vispgrädde", "Växtbaserad grädde", ("Havrebas",)),
    ("Vispgrädde 36%", "Mejeri > Grädde", ("Grädde, vegetabiliskt fett",)),
])
def test_other_creams_and_imitations_are_not(name, category, declared):
    assert not _cream(name, category, declared)


def _cream(name, category, declared):
    row = entries()["intake_all_2ba6bda1d4b2"]
    product = SimpleNamespace(name=name, category=category, sale_model="fixed_package", purchase_terms=None,
                              package_unit="ml", usable_unit="ml", package_quantity=500, usable_quantity=500,
                              quantity_confidence=QuantityConfidence.EXACT)
    fact = SimpleNamespace(ingredients=declared, conflicts=(), field_sources={}, product_classification=())
    return package_weight_alternative(row, product, fact)
