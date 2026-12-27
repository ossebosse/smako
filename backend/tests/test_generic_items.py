"""Generic shopping-list rows are bought as the goods they name, at the lowest price."""
import pytest
from app.models.personal import ExtraNeed
from app.models.product import Product
from app.services.generic_items import (
    counted_amount,
    generic_item_index,
    generic_search_positions,
    same_word,
    usual_amount,
    word_forms,
)
from app.services.personal_policy import PolicyConflict

from backend.tests.test_personal_planning_v2 import prepared, request, run
from backend.tests.test_personal_planning_v2 import product as base_product


def product(name, quantity, unit, price, *, store="willys", category="Skafferi", brand=None, gtin=None, **extra):
    row = base_product(name, quantity, unit, price, store=store, identity=f"{store}:{brand}:{name}").model_dump()
    row.update(category=category, brand=brand, gtin=gtin, chain=store, **extra)
    return Product(**row)


def loose(name, grams, kilo_price, **kwargs):
    return product(name, grams, "g", kilo_price, sale_model="variable_weight_package", usable_quantity=grams,
                   usable_unit="g", sale_price=kilo_price, sale_unit="kg", comparison_price=kilo_price,
                   comparison_unit="kg", quantity_confidence="estimated", variable_weight=True, **kwargs)


def bought(result):
    return sorted(row.product_name for store in result.optimized_basket.stores for row in store.items)


def plan(p, *extras, **kwargs):
    req = request(extras=[ExtraNeed(confirmed=True, **extra) for extra in extras], **kwargs)
    req.purchase_planning_mode = "estimated"
    return run(p, req)


def test_banana_is_fruit_not_banana_yoghurt():
    p = prepared(
        loose("Banan Klass 1", 180, 21.9, category="Frukt & Grönt > Frukt > Bananer"),
        product("Banan & Vanilj Yo-ghurt 0,1%", 1000, "g", 18.45, category="Mejeri, ost & ägg > Filmjölk & Yoghurt > Smaksatt yoghurt"),
        product("Smoothie Banan, äpple & kokos", 90, "g", 9.42, store="coop", category="Mellanmål"),
        product("Banan Familjefavoriter Yoghurt 1,8%", 1500, "g", 24.9, category="Mejeri, ost & ägg > Filmjölk & Yoghurt > Smaksatt yoghurt"),
    )
    result = plan(p, {"query": "banan", "quantity": 500, "unit": "g"})
    assert bought(result) == ["Banan Klass 1"]
    assert result.optimized_basket.total == pytest.approx(11.83, abs=0.02)
    assert bought(plan(p, {"query": "bananer", "quantity": 500, "unit": "g"})) == ["Banan Klass 1"]


def test_coffee_includes_ground_coffee_compounds_and_takes_the_cheapest():
    p = prepared(
        product("Bryggkaffe Mellanrost", 500, "g", 44.5, store="coop", category="Bryggkaffe", brand="Xtra"),
        product("Kaffe Espresso Rossa", 250, "g", 53.42, store="coop", category="Espressokaffe", brand="Lavazza"),
        product("Glass Kaffe", 400, "g", 54.85, store="coop", category="Glasspaket", brand="Häagen-Dazs"),
        product("Choklad Kaffe Dadelboll", 90, "g", 23.9, category="Skafferi > Torkad frukt"),
        product("Havredryck Till Kaffe", 1000, "g", 19.9, store="coop", category="Kaffemjölk & baristamjölk"),
    )
    result = plan(p, {"query": "kaffe", "quantity": 500, "unit": "g"})
    assert bought(result) == ["Bryggkaffe Mellanrost"] and result.optimized_basket.total == 44.5


def test_butter_is_not_a_blend_a_flavour_or_peanut_butter():
    p = prepared(
        product("Havssalt med Smör 70%", 500, "g", 33.5, brand="Flora", category="Mejeri, ost & ägg > Smör, margarin & jäst > Matfett"),
        product("Smör & Raps Normalsaltat", 500, "g", 30, store="coop", brand="Coop", category="Bordsask smör & Margarin"),
        product("Mikropopcorn Extra Stora Smör 3-pack", 270, "g", 18.5, category="Glass, godis & snacks > Chips, snacks & dip > Popcorn & salta pinnar"),
        product("Chips Brynt smör & chili", 275, "g", 20, store="coop", category="Okategoriserad"),
        product("Jordnötssmör Crunchy", 500, "g", 25, store="coop", category="Jordnötssmör"),
        product("Smör Normalsaltat 82%", 500, "g", 49.9, brand="Garant", category="Mejeri, ost & ägg > Smör, margarin & jäst > Matfett"),
    )
    assert bought(plan(p, {"query": "smör", "quantity": 500, "unit": "g"})) == ["Smör Normalsaltat 82%"]


def test_category_evidence_follows_the_product_to_a_chain_with_broad_categories():
    p = prepared(
        product("Mikropopcorn Smör", 270, "g", 18.5, gtin="7310000000017", category="Glass, godis & snacks > Popcorn"),
        product("Mikropopcorn Smör", 270, "g", 17, store="hemkop", gtin="7310000000017", category="Godis, snacks & glass"),
        product("Smör Normalsaltat", 500, "g", 52, store="hemkop", category="Mejeri, ost & ägg"),
        product("Fusilli Pasta", 500, "g", 7.9, brand="Monte Castello", category="Skafferi > Pasta, ris & matgryn > Pasta > Kort pasta"),
        product("Pasta Bolognese", 390, "g", 5, store="coop", brand="Findus", category="Övrig färdigmat"),
    )
    index = generic_item_index(p)
    by_name = {(row.name, row.store_id): i for i, row in enumerate(p.universe.products)}
    assert not index.accepts("smör", by_name["Mikropopcorn Smör", "hemkop"])
    assert index.accepts("smör", by_name["Smör Normalsaltat", "hemkop"])
    assert bought(plan(p, {"query": "pasta", "quantity": 500, "unit": "g"})) == ["Fusilli Pasta"]


def test_curated_generic_leaves_out_preserved_forms_also_when_typed_in_plural():
    p = prepared(
        product("Tomater Krossade", 390, "g", 7.84, store="coop", brand="Xtra", category="Tomat"),
        product("Passerade tomater", 500, "g", 11.95, store="coop", category="Tomat"),
        product("Tomater Kvist", 500, "g", 24.9, store="coop", category="Tomat"),
        product("Gurka Tunnskivad Mor Annas", 590, "g", 9, store="coop", category="Gurka"),
        product("Gurka", 280, "g", 15.9, store="coop", category="Gurka"),
    )
    assert bought(plan(p, {"query": "tomat", "quantity": 500, "unit": "g"})) == ["Tomater Kvist"]
    assert bought(plan(p, {"query": "tomater", "quantity": 500, "unit": "g"})) == ["Tomater Kvist"]
    assert bought(plan(p, {"query": "gurka", "quantity": 250, "unit": "g"})) == ["Gurka"]


def test_brand_rows_and_plain_variant_at_the_same_price():
    cola = {"brand": "Coca-cola", "category": "Dryck > Läsk > Läsk stor"}
    p = prepared(
        product("Coca-cola Lemon Zero Läsk Pet", 1500, "ml", 19.4, **cola),
        product("Coca-cola Läsk Pet", 1500, "ml", 19.4, **cola),
        product("Coca-cola Zero Läsk Pet", 1500, "ml", 19.4, **cola),
        product("Cola Läsk", 1500, "ml", 9.9, brand="Eldorado", category="Dryck > Läsk > Läsk stor"),
        product("Bryggkaffe Mörkrost Skånerost", 500, "g", 79, brand="ZOÉGAS", store="coop", category="Bryggkaffe"),
    )
    assert bought(plan(p, {"query": "coca cola", "quantity": 1500, "unit": "ml"})) == ["Coca-cola Läsk Pet"]
    assert bought(plan(p, {"query": "Zoégas Skånerost", "quantity": 500, "unit": "g"})) == ["Bryggkaffe Mörkrost Skånerost"]


def test_generic_without_any_matching_goods_is_reported_not_substituted():
    p = prepared(product("Yoghurt Päron & äpple 0,1%", 1000, "g", 19.68, category="Smaksatt yoghurt", store="coop"))
    with pytest.raises(PolicyConflict, match="äpple"):
        plan(p, {"query": "äpple", "quantity": 500, "unit": "g"})


def test_word_forms_and_usual_amount():
    assert same_word("banan", "bananer") and same_word("gurka", "gurkor") and same_word("apple", "applen")
    assert not same_word("smor", "smorgas") and not same_word("ris", "risotto") and not same_word("ost", "ostkaka")
    assert {"banan", "bananer"} <= set(word_forms("bananer"))
    assert {"kaffe", "bryggkaffe"} <= set(word_forms("kaffe"))
    p = prepared(
        product("Pasta Penne", 500, "g", 7.95, category="Formpasta", store="coop"),
        product("Pasta Fusilli", 500, "g", 7.95, category="Formpasta", store="coop"),
        product("Pasta Gnocchi", 1000, "g", 20, category="Formpasta", store="coop"),
        loose("Banan Klass 1", 180, 21.9, category="Frukt & Grönt > Frukt > Bananer"),
    )
    assert usual_amount(p, "pasta") == {"quantity": 500.0, "unit": "g"}
    assert usual_amount(p, "banan") == {"quantity": 500.0, "unit": "g"}
    assert usual_amount(p, "tvättmedel") is None


def test_cuts_count_as_the_goods_and_equal_offers_keep_the_plain_name():
    p = prepared(
        product("Laxportioner skinnfri", 400, "g", 73.77, store="coop", category="Färsk & Fryst lax > Fryst lax"),
        product("Kattmat Vuxen Lax", 400, "g", 20, store="coop", category="Torrfoder"),
        product("Gravlaxsås", 200, "g", 15, store="coop", category="Färdig sås"),
    )
    assert bought(plan(p, {"query": "lax", "quantity": 400, "unit": "g"})) == ["Laxportioner skinnfri"]


def test_own_items_are_bought_with_recipe_facts_loaded():
    """With meals in the plan Smako loads product facts; a loose banana must still be buyable."""
    p = prepared(
        loose("Banan Klass 1", 180, 21.9, category="Frukt & Grönt > Frukt > Bananer", semantic_confidence="low"),
        product("Bryggkaffe Mellanrost", 500, "g", 44.5, store="coop", category="Bryggkaffe", semantic_confidence="low"),
    )
    req = request(extras=[ExtraNeed(confirmed=True, query="banan", quantity=500, unit="g"),
                          ExtraNeed(confirmed=True, query="kaffe", quantity=500, unit="g")])
    req.purchase_planning_mode = "estimated"
    from app.services.personal_policy import ProductFacts

    facts = {("other", "row"): ProductFacts(source="test", source_product_id="row", source_snapshot_id="other")}
    assert bought(run(p, req, facts=facts)) == ["Banan Klass 1", "Bryggkaffe Mellanrost"]


def test_own_item_and_recipe_take_cheaper_loose_weight():
    """Owner decisions 2026-11-11/12: the cheapest wins for own items and recipe ingredients alike."""
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe import Recipe, RecipeIngredient

    p = prepared(
        loose("Äpple Röda Klass 1", 170, 14.9, category="Frukt & Grönt > Frukt > Äpplen"),
        product("Äpple Royal Gala i påse", 1000, "g", 24.9, category="Frukt & Grönt > Frukt > Äpplen"),
    )
    own = plan(p, {"query": "äpple", "quantity": 500, "unit": "g"})
    assert bought(own) == ["Äpple Röda Klass 1"]
    assert own.optimized_basket.verification_status.value == "VERIFIED_WITH_ESTIMATES"
    pie = Recipe(name="Äppelsnitt", servings=1, ingredients=[RecipeIngredient(name="äpple", quantity=500, unit="g")],
                 instructions=["Skiva äpplena."])
    req = request(slots=[MealSlot(id="dinner", day=1, meal_type="dinner", recipe=pie)],
                  meals=[MealSettings(meal_type="dinner", count=1, servings=1)])
    req.purchase_planning_mode = "estimated"
    meal = run(p, req)
    assert bought(meal) == ["Äpple Röda Klass 1"]
    assert meal.optimized_basket.verification_status.value == "VERIFIED_WITH_ESTIMATES"


def test_recipe_keeps_exact_package_when_it_is_cheaper():
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe import Recipe, RecipeIngredient

    p = prepared(
        loose("Äpple Röda Klass 1", 170, 59.9, category="Frukt & Grönt > Frukt > Äpplen"),
        product("Äpple Royal Gala i påse", 1000, "g", 24.9, category="Frukt & Grönt > Frukt > Äpplen"),
    )
    pie = Recipe(name="Äppelsnitt", servings=1, ingredients=[RecipeIngredient(name="äpple", quantity=500, unit="g")],
                 instructions=["Skiva äpplena."])
    req = request(slots=[MealSlot(id="dinner", day=1, meal_type="dinner", recipe=pie)],
                  meals=[MealSettings(meal_type="dinner", count=1, servings=1)])
    req.purchase_planning_mode = "estimated"
    meal = run(p, req)
    assert bought(meal) == ["Äpple Royal Gala i påse"]
    assert meal.optimized_basket.verification_status.value == "VERIFIED"


def test_same_product_in_other_chains_is_found_by_brand_words_and_package():
    from app.services.generic_items import same_product_index

    p = prepared(
        product("Bryggkaffe Mörkrost Skånerost", 500, "g", 82.5, store="coop", brand="ZOÉGAS", category="Bryggkaffe"),
        product("Skånerost Bryggkaffe Mörkrost", 500, "g", 81.9, store="willys", brand="Zoégas", category="Dryck > Kaffe"),
        product("Zoégas Skånerost Bryggkaffe Mörkrost", 500, "g", 88, store="hemkop", brand="Zoégas", category="Skafferi"),
        product("Skånerost Hela Bönor", 800, "g", 120, store="willys", brand="Zoégas", category="Dryck > Kaffe"),
        product("Skånerost Bryggkaffe Mörkrost", 450, "g", 70, store="ica", brand="Zoégas", category="Kaffe"),
        product("Bryggkaffe Mörkrost", 500, "g", 50, store="ica", brand="Gevalia", category="Kaffe"),
    )
    by_store = {row.store_id: key for key, rows in p.product_search_index.groups.items() for row in [p.universe.products[rows[0]]]
                if "Bryggkaffe" in row.name and row.brand.casefold().startswith("zo")}
    others = same_product_index(p).others([by_store["coop"]])
    assert set(others) == {by_store["willys"], by_store["hemkop"]}  # not 450 g, not beans, not Gevalia


def test_same_product_api_offers_other_chains(monkeypatch):
    from app.main import app
    from app.services import price_universe_runtime
    from fastapi.testclient import TestClient

    p = prepared(
        product("Bryggkaffe Mörkrost Skånerost", 500, "g", 82.5, store="coop", brand="ZOÉGAS", category="Bryggkaffe"),
        product("Skånerost Bryggkaffe Mörkrost", 500, "g", 81.9, store="willys", brand="Zoégas", category="Dryck > Kaffe > Bryggkaffe"),
    )
    monkeypatch.setattr(price_universe_runtime.GLOBAL_PREPARED_PRICE_UNIVERSES, "get_for_request", lambda *_a, **_k: p)
    coop = next(k for k, rows in p.product_search_index.groups.items() if p.universe.products[rows[0]].store_id == "coop")
    client = TestClient(app, headers={"Origin": "http://testserver"})
    response = client.post("/api/personal/same-product", json={"query": "kaffe", "postal_code": "22350", "product_keys": [coop],
                                                              "generic": {"query": "kaffe", "properties": []}})
    assert response.status_code == 200, response.text
    rows = response.json()["products"]
    assert [row["chains"] for row in rows] == [["Willys"]] and "Skånerost" in rows[0]["display_name"]


def test_same_product_skips_a_different_barcode():
    from app.services.generic_items import same_product_index

    p = prepared(
        product("Vispgrädde 40%", 500, "ml", 30, store="coop", brand="Skånemejerier", gtin="7310867003285", category="Grädde"),
        product("Vispgrädde 40%", 500, "ml", 31, store="ica", brand="Skånemejerier", gtin="7310867003339", category="Grädde"),
        product("Vispgrädde 40%", 500, "ml", 29, store="hemkop", brand="Skånemejerier", category="Mejeri"),
    )
    keys = {p.universe.products[rows[0]].store_id: key for key, rows in p.product_search_index.groups.items()}
    assert same_product_index(p).others([keys["coop"]]) == [keys["hemkop"]]


# QA 2026-12-27: "gurka 1 st" and "tandkräm 1 st" found nothing, though every shop sells them.
def test_pieces_are_counted_as_the_shops_sell_them():
    fruit = {"category": "Frukt & Grönt"}
    p = prepared(product("Gurka", 300, "g", 12, **fruit), product("Gurka Eko", 300, "g", 20, store="coop", **fruit),
                 loose("Banan Klass 1", 180, 21.9, **fruit), product("Morot Påse", 1000, "g", 15, **fruit),
                 product("Tandkräm Mint", 75, "ml", 10, category="Hygien"), product("Ägg 12p", 12, "st", 30, category="Ägg"),
                 product("Citron", 120, "g", 6, **fruit), product("Loka Citron", 330, "ml", 9, brand="Loka", category="Dryck"),
                 product("Loka Citron", 330, "ml", 9, brand="Loka", store="coop", category="Dryck"),
                 loose("Rotfrukt", 400, 30, **fruit))

    def counted(query, count, **kwargs):
        found = counted_amount(p, query, count, **kwargs)
        return found and (found["quantity"], found["unit"], found["approximate"])

    assert counted("gurka", 2) == (600, "g", True)  # The common package of about one cucumber.
    assert counted("bananer", 3) == (360, "g", True)  # Sold loose: the reviewed weight of a banana.
    assert counted("morot", 2) == (160, "g", True)  # Not two bags.
    assert counted("morot", 1, packages=True) == (1000, "g", False)
    assert counted("tandkräm", 1) == (75, "ml", False)
    assert counted("ägg", 10) == (10, "st", False) and counted("ägg", 1, packages=True) == (12, "st", False)
    assert counted("citron", 2) == (240, "g", True) and usual_amount(p, "citron") == {"quantity": 120, "unit": "g"}
    assert counted("rotfrukt", 2) is None and counted("lampolja", 1) is None  # Never guessed.


def test_the_search_answers_a_count_with_what_to_buy(monkeypatch, tmp_path):
    from app.api import personal
    from fastapi.testclient import TestClient

    from backend.tests.test_privacy_erasure import _application

    application, _factory, settings = _application(tmp_path)
    monkeypatch.setattr(personal, "get_settings", lambda: settings)
    application.include_router(personal.router)
    p = prepared(product("Gurka", 300, "g", 12, category="Frukt & Grönt"))
    monkeypatch.setattr(personal.GLOBAL_PREPARED_PRICE_UNIVERSES, "get_for_request", lambda *_: p)
    with TestClient(application) as client:
        for text in ("gurka 2 st", "2 gurkor"):
            found = client.get("/api/personal/shopping-suggestions", params={"q": text}).json()
            assert found["counted"] == {"query": text.replace("2", "").replace("st", "").strip(), "count": 2, "packages": False,
                                        "quantity": 600, "unit": "g", "approximate": True}
            assert [row["name"] for row in found["products"]] == ["Gurka"]
        assert client.get("/api/personal/shopping-suggestions", params={"q": "gurka"}).json()["counted"] is None


# QA 2026-12-27: nine of 53 common goods were said not to be sold, and some became other goods.
@pytest.mark.parametrize(("query", "right", "wrong"), [
    ("laxfilé", [("Laxfilé Fryst", "Fisk & skaldjur > Fryst fisk")], [("Laxfilé Varmrökt", "Fisk & skaldjur > Rökt & gravat"),
                                                                ("Citronsås för Ugnsbakad Laxfilé", "SÅS, SÅS FISK ATT VÄRMA")]),
    ("sej", [("Sejfilé Djupfryst", "Fryst"), ("Sej Portionsbitar", "Fisk > Färsk fisk")], [("Sej i Dillsås", "Färdigmat > Fiskrätter")]),
    ("fiskpinnar", [("Fiskpinnar Frasiga", "Fryst > Fisk")], []),
    ("köttfärs", [("Nötfärs 12%", "Kött > Färs"), ("Blandfärs 50/50", "Kött > Färs")], [("Vegofärs", "Vegetariskt > Färs")]),
    ("ärtor", [("Ärter Ekologiska", "Grönsaker & kryddor > Grönsaker")], [("Ärtor med Fläsk", "Färdigmat > Soppor"), ("Gula Ärter", "Ärtor, linser & bönor")]),
    ("chips", [("Chips Salt & Vinäger", "Chips")], []),
    ("fryst broccoli", [("Broccoli Buketter Frysta", "Fryst")], [("Broccoli Klass 1", "Grönsaker")]),
    ("spagetti", [("Spaghetti", "Pasta > Spaghetti")], []),
    ("bröd", [("Lantbröd", "Bröd & kakor > Matbröd")], [("Knäckebröd", "Bröd & kakor > Knäckebröd")]),
    ("vindruvor", [("Druvor Gröna", "Frukt & grönt > Druvor")], []),
    ("apelsin", [("Apelsin Klass 1", "Frukt & grönt > Frukt > Citrusfrukt")],
     [("Apelsin Marmelad Bitter", "Skafferi"), ("Apelsin Mango Passion Granola", "Skafferi")]),
    # Owner request 2026-12-27: another form is bought only when the row names it.
    ("makrill", [("Makrillfilé Fryst", "Fryst > Fisk")], [("Makrillfilé i Tomatsås", "Konserver > Tonfisk & makrill")]),
    ("makrill i tomatsås", [("Makrillfilé i Tomatsås", "Konserver > Tonfisk & makrill")], [("Makrillfilé Fryst", "Fryst > Fisk")]),
    ("vita bönor", [("Vita Bönor", "Konserver > Bönor")], [("Vita Bönor i Tomatsås", "Konserver > Bönor")]),
    ("vita bönor tomatsås", [("Vita Bönor i Tomatsås", "Konserver > Bönor")], [("Vita Bönor", "Konserver > Bönor")]),
    ("sill", [("Sill i Senapssås", "Fisk > Sill")], []),
    ("tonfisk i vatten", [("Tonfisk Vatten", "Konserver > Tonfisk & makrill")], [("Tonfisk i Olja", "Konserver > Tonfisk & makrill")]),
    ("ananas i juice", [("Ananas Bitar i Egen Juice", "Konserver > Efterrätter")], [("Ananas i Sockerlag", "Konserver > Efterrätter"),
                                                                                          ("Ananas Jordgubb Juice", "Dryck > Juice")]),
    ("oliver med kärna", [("Gröna Oliver med Kärnor", "Skafferi")], [("Svarta Oliver Utan Kärnor", "Skafferi")]),
    ("oliver utan kärna", [("Svarta Oliver Utan Kärnor", "Skafferi")], [("Gröna Oliver med Kärnor", "Skafferi")]),
    ("juice", [("Apelsinjuice", "Dryck > Juice"), ("Juice Tropisk", "Dryck > Juice")],
     [("Tomato Juice Tomatjuice", "Dryck > Juice"), ("Rödbeta Juice", "Dryck > Juice")]),
    ("tomatjuice", [("Tomato Juice Tomatjuice", "Dryck > Juice")], [("Apelsinjuice", "Dryck > Juice")]),
    ("kycklingbuljong", [("Kyckling Buljong Tärningar", "Kryddor > Buljong"), ("Buljong Kyckling", "Skafferi")],
     [("Grönsaks Buljong", "Kryddor > Buljong")]),
    ("grönsaksbuljongtärningar", [("Buljong Grönsak", "Kryddor > Buljong")], [("Buljong Kyckling", "Kryddor > Buljong")]),
    # Owner decision 2026-12-27: these three may be another kind, no others.
    ("oxbuljong", [("Buljong Mörk Oxe", "Kryddor > Buljong"), ("Oxbuljong", "Skafferi")], [("Kött Buljong Tärningar", "Kryddor > Buljong")]),
    ("köttbuljong", [("Kött Buljong Tärningar", "Kryddor > Buljong"), ("Buljong Mörk Oxe", "Kryddor > Buljong"), ("Oxbuljong", "Skafferi")],
     [("Grönsaks Buljong Tärningar", "Kryddor > Buljong"), ("Buljong Kyckling", "Kryddor > Buljong")]),
    ("hönsbuljong", [("Buljong Kyckling", "Kryddor > Buljong"), ("Hönsbuljong", "Skafferi"), ("Kycklingbuljong", "Skafferi")],
     [("Grönsaks Buljong Tärningar", "Kryddor > Buljong")]),
    ("kycklingbuljong", [("Buljong Kyckling", "Kryddor > Buljong")], [("Hönsbuljong", "Skafferi")]),
    ("buljong", [("Umami Buljongtärning", "Kryddor > Buljong"), ("Hönsbuljong", "Skafferi")], [("Buljong Grädde 13%", "Mejeri")])])
def test_the_words_the_stores_use_are_the_goods(query, right, wrong):
    p = prepared(*(product(name, 500, "g", 20 + n, category=category) for n, (name, category) in enumerate([*right, *wrong])))
    index = generic_item_index(p)
    found = {p.universe.products[i].name for i in generic_search_positions(p, query) if index.accepts(query, i)}
    assert found == {name for name, _category in right}


def test_a_list_without_recipes_buys_no_ready_meal_or_sausage_for_the_food():
    p = prepared(product("Kalkon Wienerkorv", 300, "g", 10, category="Kalkon"), product("Kalkon Filé", 300, "g", 40, category="Kalkon"),
                 product("Spaghetti Bolognese Fryst/1 Port", 400, "g", 9, category="Pasta"), product("Spaghetti", 500, "g", 15, category="Pasta"),
                 product("Naturell Kvarg 0,2%", 500, "g", 25, category="Kvarg"), product("Kvarg Hallon 0,2%", 500, "g", 12, category="Kvarg"))
    result = plan(p, *({"query": q, "quantity": 300, "unit": "g"} for q in ("kalkon", "spagetti", "kvarg")))
    assert bought(result) == ["Kalkon Filé", "Naturell Kvarg 0,2%", "Spaghetti"]


def test_a_row_saved_in_pieces_is_counted_in_what_the_shops_sell():
    """Owner request 2026-12-27: "buljong 1 st" was not sold, because the packages say how much stock they make."""
    p = prepared(product("Kyckling Buljong Tärningar", 3000, "ml", 15, category="Kryddor > Buljong"),
                 product("Ägg 12p", 12, "st", 30, category="Ägg"))
    result = plan(p, {"query": "buljong", "quantity": 1, "unit": "st"}, {"query": "ägg", "quantity": 6, "unit": "st"})
    assert bought(result) == ["Kyckling Buljong Tärningar", "Ägg 12p"] and not result.personal.checks.get("missing_extras")
    assert counted_amount(p, "buljongtärningar", 3) == {"quantity": 1500, "unit": "ml", "approximate": True}
    assert counted_amount(p, "buljong", 1) == {"quantity": 3000, "unit": "ml", "approximate": False}


def test_one_piece_is_one_package_when_the_usual_sizes_differ():
    """QA 2026-12-27: "hönsbuljong 1 st" was counted as 4 litres and bought as two packages of 3."""
    stock = "Kryddor > Buljong"
    p = prepared(product("Buljong Kyckling", 4000, "ml", 30, category=stock, brand="A"), product("Buljong Kyckling", 4000, "ml", 31, category=stock, brand="B"),
                 product("Kyckling Buljong Tärningar", 3000, "ml", 10, category=stock), product("Kyckling Buljong Prov", 500, "ml", 9, category=stock))
    for packages in (False, True):
        assert counted_amount(p, "hönsbuljong", 1, packages=packages)["quantity"] == 3000  # Not the sample of 5 dl.
    result = plan(p, {"query": "hönsbuljong", "quantity": 1, "unit": "st"})
    assert [(i.product_name, i.packages_needed) for s in result.optimized_basket.stores for i in s.items] == [("Kyckling Buljong Tärningar", 1)]


def test_goods_sold_only_in_a_sauce_are_named_and_not_bought():
    p = prepared(product("Makrillfilé i Tomatsås", 125, "g", 12, category="Konserver > Tonfisk & makrill"),
                 product("Ris", 1000, "g", 20, category="Ris"))
    result = plan(p, {"query": "makrill", "quantity": 125, "unit": "g"}, {"query": "ris", "quantity": 1000, "unit": "g"})
    missing = result.personal.checks["missing_extras"]
    assert bought(result) == ["Ris"] and [(row["name"], row["sold_as"]) for row in missing] == [("makrill", "makrill i tomatsås")]
    with pytest.raises(PolicyConflict, match="Dina butiker har inte makrill, bara makrill i tomatsås"):
        plan(p, {"query": "makrill", "quantity": 125, "unit": "g"})
    assert bought(plan(p, {"query": "makrill i tomatsås", "quantity": 125, "unit": "g"})) == ["Makrillfilé i Tomatsås"]
