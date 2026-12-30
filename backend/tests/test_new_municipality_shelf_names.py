"""Shelf names in the municipalities that went live on 2026-12-30.

Read from the active lists of Vallentuna, Varberg and Uppsala the same day. Each
name is the same food as a product already reviewed for the ingredient; the
near names below stay other foods.
"""
from types import SimpleNamespace

import pytest
from app.models.product import QuantityConfidence
from app.services.intake_product_links import compatible, entries

CHEESE, TOFU = "Mejeri, ost & ägg > Ost > Matlagningsost", "Vegetariskt > Tofu"
SPICES, BAKING = "Skafferi > Kryddor & smaksättare > Kryddor", "Skafferi > Bakning > Baktillbehör"
VINEGAR, TEA = "Skafferi > Kryddor & smaksättare > Vinäger & ättika", "Dryck > Te & choklad > Te"
FLOUR, NUTS = "Skafferiet > Mjöl & bakning > Övrigt mjöl", "Snacks > Snacksnötter > Nötter"


def identity(food, form):
    return next(key for key, row in entries().items() if row["name"] == food and row["form"] == form)


def shelf(name, category, unit="g", amount=200.0, **changes):
    return SimpleNamespace(**({"name": name, "brand": None, "gtin": None, "product_id": "p", "store_id": "context:willys:x",
                               "category": category, "sale_model": "fixed_package", "purchase_terms": None,
                               "package_quantity": amount, "package_unit": unit, "usable_quantity": amount, "usable_unit": unit,
                               "quantity_confidence": QuantityConfidence.EXACT, "source_provenance": None} | changes))


def fact(*ingredients):
    return SimpleNamespace(ingredients=ingredients, conflicts=(), field_sources={})


@pytest.mark.parametrize("food,form,item,declared", [
    ("paneer", "as_sold", shelf("Paneer", CHEESE), None),
    ("paneer", "as_sold", shelf("Ost Paneer 8% Arla", "Mejeri & Ost > Ost > Matlagningsost > Övrig matost", amount=225.0),
     "Pastöriserad MJÖLK, MJÖLKPROTEIN, surhetsreglerande medel (citronsyra)."),
    ("tempeh", "as_sold", shelf("Tempeh Original", "Vegetariskt > Kylt vegetariskt > TOFU KYLD"),
     "SOJABÖNOR (80%), solrosolja, rismjöl, kryddblandning* (bl.a. SOJABÖNOR, salt), fermenteringskultur."),
    ("tempeh", "as_sold", shelf("Tempeh naturell tärnad", "Vegetariskt > Färsk vegetarisk färdigmat > Tofu & tempeh"), None),
    ("tempeh", "as_sold", shelf("Tempeh Färsk Helbit", "Vegetariskt > Färsk vegetarisk färdigmat > Tofu & tempeh"), None),
    ("fänkålsfrön", "dry", shelf("Fänkål Hel Påse", SPICES, amount=17.0), "Fänkål."),
    ("fänkålsfrön", "dry", shelf("Fänkålsfrö Hela Påse", "Skafferi", amount=13.0), None),
    ("fänkålsfrön", "dry", shelf("Fänkålsfrön Hela", SPICES, amount=13.0), "Fänkålsfrö."),
    ("femkryddor", "dry", shelf("Five Spice Kinesisk Stil", SPICES, amount=40.0),
     "INGREDIENSER: Fänkålsfrö, kanel (kassia), kryddnejlika, stjärnanis, kryddextrakt (Sichuanpeppar)."),
    ("femkryddor", "dry", shelf("Five Spice Chinese Påse", SPICES, amount=100.0), None),
    ("kanderade apelsinskal", "as_sold", shelf("Apelsinskal Kanderat", BAKING, amount=100.0),
     "57% Apelsinskal, glukos-fruktossirap, socker, surhetsreglerande medel (citronsyra)."),
    ("kanderade apelsinskal", "as_sold", shelf("Apelsinskal Dr. Oetker", "Skafferi > Mjöl & Bakning > Smaksättning", amount=100.0), None),
    ("svart te", "dry", shelf("Ceylon Te", TEA, amount=350.0), "Te/Tee/Tea/ Thé"),
    ("vitt matlagningsvin", "as_sold", shelf("Matlagningsvin Vitt", VINEGAR, "ml", 250.0), None),
    ("vitt matlagningsvin", "as_sold", shelf("Vitt matlagningsvin 2,2%", VINEGAR, "ml", 250.0),
     "Vitt vin, antioxidationsmedel E220 (SVAVELDIOXID)."),
    ("vitt matlagningsvin", "as_sold", shelf("Matlagningsvin Vit", VINEGAR, "ml", 250.0),
     "INGREDIENSER Ekologiskt vin, antioxidationsmedel (KALIUMDISULFIT)."),
    ("rött matlagningsvin", "as_sold", shelf("Rött matlagningsvin", VINEGAR, "ml", 250.0), None),
    ("rött matlagningsvin", "as_sold", shelf("Matlagningsvin Röd", VINEGAR, "ml", 250.0), None),
    ("förkokt vitt majsmjöl", "dry", shelf("Majsmjöl Vitt Fint", FLOUR, amount=1000.0),
     "Förkokt vitt majsmjöl 100%. Kan innehålla SOJA."),
    ("anchochili", "dry", shelf("Chili Ancho", SPICES, amount=35.0), "Chilipeppar."),
    ("anchochili", "dry", shelf("Chili Ancho Burk", "Skafferi", amount=35.0), None),
    ("rostade jordnötter", "as_sold", shelf("Jordnötter Rostade", NUTS, amount=250.0),
     "JORDNÖTTER (96%), solrosolja, shea-/ kokosolja. Kan innehålla spår av NÖTTER."),
    ("rostade jordnötter", "as_sold", shelf("Jordnötter Osaltade", NUTS),
     "INGREDIENSER: JORDNÖTTER, solrosolja. Kan innehålla spår av CASHEWNÖT.")])
def test_the_same_food_under_another_brands_name(food, form, item, declared):
    assert compatible(identity(food, form), item, fact(declared) if declared else None)


@pytest.mark.parametrize("food,form,item", [
    ("paneer", "as_sold", shelf("Paneer Tikka Masala", CHEESE)),
    ("tempeh", "as_sold", shelf("Tempeh Alspånsrökt Helbit", TOFU)),
    ("tempeh", "as_sold", shelf("Tempeh Teriyaki Marinerad Tärnad", TOFU)),
    # Ground fennel and the fresh bulb are other foods.
    ("fänkålsfrön", "dry", shelf("Fänkål Malen Påse", SPICES, amount=16.0)),
    ("fänkålsfrön", "dry", shelf("Fänkål Hel", "Frukt & Grönt > Grönsaker > Övriga grönsaker")),
    ("fänkålsfrön", "dry", shelf("Fänkål Klass 1", "Frukt & Grönt > Grönsaker > Övriga grönsaker", sale_model="variable_weight_package")),
    ("femkryddor", "dry", shelf("Five Spice Nötter", "Glass, godis & snacks > Nötter")),
    # Candied citron, dried grated peel and a bare "Apelsinskal" are other foods.
    ("kanderade apelsinskal", "as_sold", shelf("Suckat Kanderat", BAKING, amount=100.0)),
    ("kanderade apelsinskal", "as_sold", shelf("Apelsinskal Rivet", SPICES, amount=20.0)),
    ("kanderade apelsinskal", "as_sold", shelf("Apelsinskal", SPICES, amount=20.0)),
    ("svart te", "dry", shelf("Kanel Ceylon Burk", SPICES, amount=27.0)),
    ("vitt matlagningsvin", "as_sold", shelf("Matlagningsvin Rött", VINEGAR, "ml", 250.0)),
    ("vitt matlagningsvin", "as_sold", shelf("Chardonnay Vitt vin Alkoholfri", "Dryck > Vin > Vitt vin", "ml", 750.0)),
    ("rött matlagningsvin", "as_sold", shelf("Matlagningsvin Vitt", VINEGAR, "ml", 250.0)),
    ("paneer", "as_sold", shelf("Paneer", CHEESE, quantity_confidence=QuantityConfidence.ESTIMATED)),
    # Raw white maize flour, and any maize flour without a declaration that says precooked.
    ("förkokt vitt majsmjöl", "dry", shelf("Majsmjöl Vitt Fint", FLOUR, amount=1000.0)),
    ("förkokt vitt majsmjöl", "dry", shelf("Majsmjöl Grovmalet", FLOUR, amount=1000.0)),
    ("anchochili", "dry", shelf("Chilli Ancho Torkad Klass 1", "Frukt & Grönt > Kryddor & smaksättare > Chili", amount=20.0)),
    ("anchochili", "dry", shelf("Ancho chili", SPICES, amount=46.0)),
    # Salted peanuts, peanuts for birds, and a bag without a declaration.
    ("rostade jordnötter", "as_sold", shelf("Jordnötter Rostade", NUTS, amount=250.0)),
    ("rostade jordnötter", "as_sold", shelf("Jordnötter Rostade Saltade", NUTS)),
    ("rostade jordnötter", "as_sold", shelf("Jordnötter Säck", "Husdjur > Smådjur > Utefågel", amount=2500.0))])
def test_near_names_are_still_other_foods(food, form, item):
    assert not compatible(identity(food, form), item)


def test_a_declaration_of_something_else_refuses_the_name():
    assert not compatible(identity("femkryddor", "dry"), shelf("Five Spice Chinese Påse", SPICES), fact("Salt, socker, kanel."))
    assert not compatible(identity("rött matlagningsvin", "as_sold"), shelf("Matlagningsvin rött", VINEGAR, "ml", 250.0),
                          fact("Rött vin, salt."))
    assert not compatible(identity("tempeh", "as_sold"), shelf("Tempeh Original", TOFU), fact("SOJABÖNOR, sirap, ättika, salt."))
    assert not compatible(identity("fänkålsfrön", "dry"), shelf("Fänkålsfrön Hela", SPICES), fact("Fänkål, anis."))
    assert not compatible(identity("förkokt vitt majsmjöl", "dry"), shelf("Majsmjöl Vit", FLOUR, amount=1000.0),
                          fact("Vitt Majsmjöl"))
    assert not compatible(identity("rostade jordnötter", "as_sold"), shelf("Jordnötter Rostade", NUTS, amount=250.0),
                          fact("JORDNÖTTER (94%), solrosolja, salt."))
