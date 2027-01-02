"""The store map: campaigns per shop, recipes per item, and buying in the tapped shop."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
import pytest
from app.models.ingredient import NormalizedIngredient
from app.models.personal import FoodChoices, MealSettings, MealSlot, StorePick
from app.models.product import OfferMetadata
from app.models.recipe import RecipeIngredient
from app.services import (
    campaign_image_index,
    campaign_images,
    campaign_recipes,
    external_recipes,
    store_map,
)
from app.services.personal_store import PersonalConflict, PersonalStore
from app.services.plan_store import PlanStore
from app.services.product_matcher import ProductMatcher

from backend.tests.test_personal_planning_v2 import key_for, prepared, product, recipe, request, run
from grocery_data.app.domain.purchase_terms import PurchaseTerms

DATA = Path(store_map.__file__).parents[1] / "data/store_map"


def deal(price, packages=1, days=3, **extra):
    return OfferMetadata(kind="multipack" if packages > 1 else "campaign",
                         description="Kampanj", price=price, required_packages=packages,
                         valid_from=store_map.today() - timedelta(days=5),
                         valid_to=store_map.today() + timedelta(days=days), **extra)


def milk_dinner(*, store_picks=()):
    dish = recipe(ingredients=[RecipeIngredient(name="mjölk", quantity=200, unit="ml")])
    return request(slots=[MealSlot(id="d1", day=1, meal_type="dinner", recipe=dish)],
                   meals=[MealSettings(count=1, servings=1)], store_picks=list(store_picks))


def test_the_tapped_item_is_bought_in_its_shop_even_when_another_is_cheaper():
    p = prepared(product("mjölk 1,5 %", 1000, "ml", 9, store="coop"), product("mjölk 3 %", 1000, "ml", 15, store="ica"))
    assert run(p, milk_dinner()).optimized_basket.stores[0].store_id == "coop"
    pick = StorePick(slot_id="d1", store_id="ica", store_name="ICA Testet", product_key=key_for(p, "mjölk 3 %"),
                     name="mjölk 3 %", ingredient="mjölk")
    plan = run(p, milk_dinner(store_picks=[pick]))
    item = plan.optimized_basket.stores[0].items[0]
    assert (item.store_id, item.product_name, plan.optimized_basket.total) == ("ica", "mjölk 3 %", 15)
    assert [r["status"] for r in plan.personal.checks["store_picks"]] == ["bought"]


def test_a_tapped_item_that_is_gone_is_said_and_the_meal_is_still_planned():
    p = prepared(product("mjölk 1,5 %", 1000, "ml", 9, store="coop"))
    pick = StorePick(slot_id="d1", store_id="ica", store_name="ICA Testet", product_key="a" * 32, name="mjölk 3 %", ingredient="mjölk")
    plan = run(p, milk_dinner(store_picks=[pick]))
    assert plan.optimized_basket.total == 9
    assert [r["status"] for r in plan.personal.checks["store_picks"]] == ["not_available"]


@pytest.fixture
def area(monkeypatch):
    """Two shops; a campaign on milk in one of them and two dishes that use milk."""
    p = prepared(product("Mjölk 3 %", 1000, "ml", 15, identity="m", store="ica", offers=[deal(20, 2)]),
                 product("Julgodis", 500, "g", 50, identity="g", store="ica", offers=[deal(30)]),
                 product("Mjölk 3 %", 1000, "ml", 14, identity="m2", store="coop"))

    def dish(base, *names):
        from types import SimpleNamespace

        items = [RecipeIngredient(name=n, quantity=100, unit="g") for n in names]
        design = SimpleNamespace(base_id=base, variant_id="a", version="1", meal_types=["dinner"], cuisines=["swedish"], active_minutes=20,
                                 content_source=None, total_minutes=30, estimated_minutes=30, waiting_minutes=0, scaled_from=None,
                                 vegetarian=False, fish=False)
        return SimpleNamespace(name=base, ingredients=items, design=design, servings=2)

    dishes = (dish("Pannkakor", "mjölk", "ägg"), dish("Fisksoppa", "mjölk", "lax"))
    monkeypatch.setattr(campaign_recipes, "library", lambda: dishes)
    store_map._suitable.cache_clear()
    store_map._cache.clear()
    links = campaign_recipes.Links(p.universe.universe_id, (campaign_recipes.Need("mjölk", "ml", ((0, 0), (1, 0)), ("ica", "coop")),), {("ica", "m"): (0,)})
    monkeypatch.setitem(campaign_recipes._links, id(p), links)
    yield p
    store_map._suitable.cache_clear()
    store_map._cache.clear()


def test_campaigns_with_recipes_come_first_with_price_and_ordinary_price(area):
    first, others = store_map.offers_in(area, "ica", store_map.MapChoices())
    assert [(r["name"], r["price"], r["packages"], r["regular_price"], r["recipes"], r["hidden"]) for r in first] == [
        ("Mjölk 3 %", 20, 2, 15, 2, 0)]
    assert [r["name"] for r in others] == ["Julgodis"]
    assert store_map.offers_in(area, "coop", store_map.MapChoices()) == ([], [])


def test_dishes_against_the_persons_choices_are_hidden_and_counted(area):
    first, _ = store_map.offers_in(area, "ica", store_map.MapChoices(diet="vegetarian"))
    assert (first[0]["recipes"], first[0]["hidden"]) == (1, 1)
    first, _ = store_map.offers_in(area, "ica", store_map.MapChoices(exclusions=["ägg"]))
    assert (first[0]["recipes"], first[0]["hidden"]) == (1, 1)
    first, others = store_map.offers_in(area, "ica", store_map.MapChoices(allergies=["mjölk"]))
    assert not first and {r["name"]: r["recipes"] for r in others} == {"Mjölk 3 %": 0, "Julgodis": 0}
    quick = store_map.MapChoices(dinner={"max_active_minutes": 10})
    assert store_map.offers_in(area, "ica", quick)[0] == []


def test_shops_are_shown_before_the_recipes_are_ready(area):
    campaign_recipes._links.pop(id(area))
    row = store_map.shops(area, [{"context_id": "ica"}], store_map.MapChoices())[0]
    assert (row["campaigns"], row["with_recipes"]) == (2, 0)
    assert store_map.recipes_for(area, "ica", "m", store_map.MapChoices(), 2)["ready"] is False


@pytest.mark.parametrize(("terms", "said"), [
    ({"purchase_form": "fixed_package", "deposit_status": "unknown"}, {"deposit": True, "amount": "500 g"}),
    # The shop says nothing about a deposit, and neither does the map.
    ({"purchase_form": "fixed_package", "deposit_status": "not_stated"}, {"deposit": False}),
    ({"purchase_form": "loose_weight", "maximum_purchase_g": 3000}, {"max_weight_g": 3000, "deposit": False}),
    ({"purchase_form": "variable_package", "approximate_package_g": 1800, "quantity_basis": "source_approximation"}, {"amount": "ca 1,8 kg"}),
    ({"purchase_form": "variable_package", "minimum_package_g": 667, "maximum_package_g": 1100}, {"amount": "667 g–1,1 kg"}),
    ({"purchase_form": "variable_package", "minimum_package_g": 667, "maximum_package_g": 700}, {"amount": "667–700 g"}),
])
def test_what_the_shop_says_about_a_campaign_is_shown(terms, said):
    terms = PurchaseTerms(source_reference="leaflet", **terms)
    item = product("Ost", 500, "g", 50, identity="o", store="ica", offers=[deal(30)]).model_copy(update={"purchase_terms": terms})
    row = store_map._offer_row(item, item.offers[0].model_copy(update={"purchase_terms": terms}), None, picture=False)
    assert {k: row[k] for k in said} == said


@pytest.mark.parametrize("status", ["unknown", "not_stated"])
def test_a_drink_whose_deposit_is_not_known_is_never_chosen_for_a_recipe(status):
    juice = product("Mjölk 3 %", 1000, "ml", 15, identity="m", store="ica", offers=[deal(10)])
    need = NormalizedIngredient(canonical_name="mjölk", required_quantity=200, unit="ml")
    assert ProductMatcher().match(need, [juice])
    terms = PurchaseTerms(source_reference="leaflet", purchase_form="fixed_package", deposit_status=status)
    assert not ProductMatcher().match(need, [juice.model_copy(update={"purchase_terms": terms})])


def test_an_ended_campaign_is_not_shown():
    p = prepared(product("Mjölk", 1000, "ml", 15, store="ica", offers=[deal(10, days=-1)]))
    assert campaign_recipes.campaign_positions(p) == []


def test_an_everyday_price_without_an_end_is_not_a_campaign():
    """QA 2026-12-18: Hemköp's "Alltid bra pris!" has no end and costs the shelf price."""
    always = OfferMetadata(kind="campaign", description="Alltid bra pris!", price=24.55, required_packages=1)
    p = prepared(product("Rödbeta Skivad", 500, "g", 24.55, store="hemkop", offers=[always]),
                 product("Mjölk", 1000, "ml", 15, identity="m", store="hemkop", offers=[deal(10)]),
                 product("Havregryn", 1000, "g", 20, identity="h", store="hemkop",
                         offers=[OfferMetadata(kind="campaign", description="Kampanj", price=15, required_packages=1)]))
    names = {p.universe.products[i].name for i in campaign_recipes.campaign_positions(p, store_map.today())}
    assert names == {"Mjölk", "Havregryn"}
    assert {p.universe.products[i].name for i in campaign_recipes.campaign_positions(p)} == names
    beet = next(item for item in p.universe.products if item.name == "Rödbeta Skivad")
    assert store_map._best_offer(beet, store_map.today()) is None


def test_reviewed_positions_are_in_skane():
    stores = json.loads((DATA / "positions-20261215.json").read_text(encoding="utf-8"))["stores"]
    assert len(stores) == 5
    assert all(55.3 < s["latitude"] < 55.9 and 12.8 < s["longitude"] < 13.6 for s in stores.values())


# ---- Recipes on other sites -------------------------------------------------


def test_the_link_list_holds_only_names_and_addresses_of_the_agreed_sites():
    data = external_recipes._data()
    hosts = {"www.arla.se", "www.tasteline.com", "www.recepten.se", "www.zeta.nu", "www.felix.se", "www.abba.se"}
    assert len(data["recipes"]) > 3000
    for site, name, url in data["recipes"]:
        parts = urlsplit(url)
        assert parts.scheme == "https" and parts.hostname in hosts and parts.path.startswith("/recept/") and site and len(name) < 120
    assert all(0 <= n < len(data["recipes"]) for rows in data["ingredients"].values() for n in rows)


def test_other_sites_are_shown_with_allergies_but_marked(area):
    day = date(2026, 12, 15)
    plain = external_recipes.links_for(["lax"], store_map.MapChoices(), on_date=day)
    assert len(plain) == 8 and all(r["check"] == [] for r in plain)
    marked = external_recipes.links_for(["lax"], store_map.MapChoices(allergies=["senap"]), on_date=day)
    assert marked and all(r["check"] == ["senap"] and "senap" not in r["name"].casefold() for r in marked)


def test_names_that_show_meat_or_fish_are_hidden_for_vegetarians():
    against = external_recipes._against_diet
    assert against("Laxpaj", "vegetarian") and against("Kycklinggryta med ris", "pescetarian")
    assert against("Pasta med skinka", "vegetarian") and against("Ostpaj", "vegan")
    assert not against("Vegetarisk lasagne", "vegetarian") and not against("Laxpaj", "pescetarian")
    assert not against("Rostade rotfrukter med potatis", "vegan")


def test_a_read_recipe_is_compared_with_the_persons_choices():
    def line(text, name, status="exact"):
        return {"text": text, "name": name, "status": status, "quantity": 1, "unit": "g"}

    draft = {"ingredients": [line("Såsen", "", "heading"), line("2 dl mjölk", "mjölk"), line("400 g laxfilé", "lax"),
                             line("1 påse testmix", "testmix", "unknown"), line("2 morötter", "morot")]}
    found = external_recipes.check_draft(draft, store_map.MapChoices(allergies=["mjölk"]))
    assert [c["line"] for c in found["contains"]] == ["2 dl mjölk"] and "testmix" in found["unclear"] and "morot" not in found["unclear"]
    found = external_recipes.check_draft(draft, store_map.MapChoices(diet="vegetarian"))
    assert [c["line"] for c in found["contains"]] == ["400 g laxfilé"]


# ---- The price of a recipe on another site ----------------------------------


def _line(text, name, quantity=None, unit=None, status="matched", **extra):
    return {"text": text, "name": name, "quantity": quantity, "unit": unit, "status": status, "note": "", **extra}


LINKED = {"name": "Pannkakor", "servings": 4, "instructions": ["Tillagningen finns i originalreceptet på Arla."],
          "source": {"url": "https://www.arla.se/recept/pannkakor/", "site": "Arla", "retrieved_at": "2026-12-16", "total_minutes": 30},
          "ingredients": [_line("Smeten", "", status="heading"), _line("6 dl mjölk", "mjölk", 600, "ml"),
                          _line("1 krm salt", "salt", status="pantry"), _line("ev. dill", "dill", status="no_amount", optional=True)],
          "lines": 3, "prefilled": 1, "counts": {}, "ingredients_sha256": "a" * 64}


def test_a_linked_recipe_is_counted_for_the_persons_portions_and_names_what_is_missing():
    from app.services.linked_recipe_costs import as_recipe, says_too_little

    draft = {**LINKED, "ingredients": [*LINKED["ingredients"], _line("1 burk sylt", "sylt", status="needs_amount"),
                                       _line("2 dl mjölk eller havredryck", "mjölk", 200, "ml", "converted", choices=[{"name": "mjölk"}, {"name": "havredryck"}])]}
    recipe, missing = as_recipe(draft, 2)
    assert (recipe.servings, [(i.name, i.quantity) for i in recipe.ingredients]) == (2, [("mjölk", 300)])
    assert missing == ["sylt", "mjölk"]
    assert as_recipe({**LINKED, "servings": None}, 2)[0].ingredients[0].quantity == 600
    assert says_too_little("Bakad potatis", ["bakpotatis"], 9)  # What the dish is made of.
    assert says_too_little("Gryta", ["sylt", "dill"], 5) and not says_too_little("Gryta", ["sylt", "dill"], 6)


def test_a_recipe_from_another_site_is_read_and_priced_when_the_person_asks(api, tmp_path, monkeypatch):
    import copy

    from app.api import store_map as map_api
    from app.services import personal_planner, recipe_link_import

    from backend.tests.test_personal_planning_v2 import NOW, Settings

    settings = Settings(price_provider="mock", complete_recipes_enabled=True, plan_store_path=tmp_path / "counted" / "plans.sqlite3")
    settings.plan_store_path.parent.mkdir()
    monkeypatch.setattr(map_api, "get_settings", lambda: settings)
    planner = personal_planner.PersonalPlanner
    monkeypatch.setattr(personal_planner, "PersonalPlanner", lambda *a, **kw: planner(*a, facts={}, now=NOW, **kw))
    item = next(p.product_id for p in api.universe.universe.products if p.store_id == "ica")
    read = []
    monkeypatch.setattr(recipe_link_import, "draft_from_link", lambda url: read.append(url) or copy.deepcopy(LINKED))
    monkeypatch.setattr(external_recipes, "listed", lambda url: "arla" in url)
    body = {"postal_code": "22225", "store_id": "ica", "product_id": item, "servings": 2, "url": LINKED["source"]["url"]}
    found = api.post("/api/store-map/linked-recipe", json=body)
    assert found.status_code == 200, found.text
    assert found.json()["draft"]["source"]["total_minutes"] == 30 and len(read) == 1
    price = found.json()["price"]
    assert (price["total"], price["portion"], price["missing"], price["uses_item"]) == (15.0, 2.25, [], True)  # 300 of 1 000 ml, at the
    # ordinary price: the planner does not accept this fixture's campaign without its evidence.
    against = api.post("/api/store-map/linked-recipe", json={**body, "choices": {"allergies": ["mjölk"]}}).json()
    assert against["price"] is None and against["draft"]["checks"]["contains"]
    assert api.post("/api/store-map/linked-recipe", json={**body, "url": "https://www.koket.se/annat"}).status_code == 404
    assert api.post("/api/store-map/linked-recipe", json={**body, "product_id": "borta"}).status_code == 404
    assert len(read) == 2  # Only the recipes of the list are read.
    counted = json.loads((tmp_path / "counted" / "missing-prices.json").read_text(encoding="utf-8"))
    assert (counted["recipes"], counted["names"]) == (1, {})


def test_missing_prices_are_counted_by_ingredient_and_never_by_person_or_recipe(tmp_path):
    import runpy
    from datetime import date
    from pathlib import Path
    from types import SimpleNamespace

    from app.services import missing_prices

    settings = SimpleNamespace(plan_store_path=tmp_path / "plans.sqlite3")
    draft = {**LINKED, "ingredients": [_line("2 dl ströbröd", "ströbröd", 200, "ml", "unit_differs"), _line("1 baguette", "baguette", 1, "st", "unknown"),
                                       _line("1 burk sylt", "Sylt", status="needs_amount"), _line("6 dl mjölk", "mjölk", 600, "ml")]}
    for names in (["ströbröd", "baguette", "Sylt", "mjölk"], ["ströbröd"]):
        missing_prices.count(settings, draft, names, today=date(2026, 12, 16))
    text = (tmp_path / "missing-prices.json").read_text(encoding="utf-8")
    assert "arla" not in text.casefold() and "pannkakor" not in text.casefold()
    read = runpy.run_path(str(Path(__file__).parents[2] / "scripts/missing_prices_status.py"))["read"]
    found = read(settings.plan_store_path)
    assert (found["recipes"], found["names"][0]) == (2, {"name": "ströbröd", "times": 2, "reason": "amount", "last": "2026-12-16"})
    assert {row["name"]: row["reason"] for row in found["names"][1:]} == {"baguette": "name", "sylt": "package", "mjölk": "shop"}
    (tmp_path / "missing-prices.json").write_text("{", encoding="utf-8")
    missing_prices.count(settings, draft, ["ströbröd"])  # A broken file never stops the answer.


# ---- Pictures ---------------------------------------------------------------


@pytest.mark.parametrize("address", ["http://assets.icanet.se/a.jpg", "https://example.com/a.jpg", "https://127.0.0.1/a.jpg",
                                     "https://assets.icanet.se.example.com/a.jpg", "/a.jpg", ""])
def test_pictures_come_only_from_the_retailers_own_hosts(address):
    assert not campaign_images.allowed(address)


@pytest.mark.asyncio
async def test_a_picture_is_fetched_once_and_must_be_a_picture(tmp_path, monkeypatch):
    monkeypatch.setenv("SMAKO_PREPARED_SNAPSHOT_ROOT", str(tmp_path))
    monkeypatch.setenv("SMAKO_CAMPAIGN_IMAGES", "true")
    asked = []

    def answer(req):
        asked.append(str(req.url))
        body = b"<html>no</html>" if "bad" in str(req.url) else b"\x89PNG\r\n\x1a\n" + b"0" * 50
        return httpx.Response(200, content=body, headers={"content-type": "image/png"})

    transport = httpx.MockTransport(answer)
    good, bad = campaign_image_index.ica_picture("7310865004703"), campaign_image_index.ica_picture("7310865004703").replace("7310865004703", "bad")
    first = await campaign_images.fetch(good, transport=transport)
    assert first is not None and first.read_bytes().startswith(b"\x89PNG")
    assert await campaign_images.fetch(good, transport=transport) == first and len(asked) == 1
    assert await campaign_images.fetch(bad, transport=transport) is None


def _ready(universe_id):
    import time

    for _ in range(500):
        if universe_id in campaign_images._indexes and universe_id not in campaign_images._building:
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def indexes(tmp_path, monkeypatch):
    """The index builder without its process: which lists it was asked for, and how many at a time."""
    import threading
    import time

    monkeypatch.setenv("SMAKO_PREPARED_SNAPSHOT_ROOT", str(tmp_path))
    monkeypatch.setenv("SMAKO_CAMPAIGN_IMAGES", "1")
    monkeypatch.setenv("GROCERY_DATABASE_URL", f"sqlite:///{tmp_path}/x.sqlite")
    monkeypatch.setattr(campaign_images, "_indexes", type(campaign_images._indexes)())
    built, now, most, lock = [], [0], [0], threading.Lock()

    def find(products, database, known):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(0.002)
        with lock:
            now[0] -= 1
            built.append(products[0])
        return {"m": f"https://assets.icanet.se/{products[0]}.jpg"}

    monkeypatch.setattr(campaign_images, "_find", find)
    return built, most


def test_every_municipality_keeps_its_pictures(indexes):
    """With room for six, 34 municipalities built their indexes again at every visit (2026-12-29)."""
    built, most = indexes
    names = [f"u{n}" for n in range(60)]
    for _ in range(3):
        for name in names:
            campaign_images.prepare(name, lambda name=name: [name])
        assert all(_ready(name) for name in names)
    assert sorted(built) == sorted(names) and most[0] == 1
    thing = product("Mjölk", 1000, "ml", 15, identity="m")
    assert campaign_images.address_for("u0", thing) == "https://assets.icanet.se/u0.jpg"
    # After a restart they are read from their files.
    campaign_images._indexes.clear()
    campaign_images.prepare("u7", lambda: pytest.fail("the index has a file"))
    assert _ready("u7") and len(built) == len(names)


def test_the_least_used_pictures_go_first_and_old_files_are_removed(indexes, tmp_path, monkeypatch):
    monkeypatch.setattr(campaign_images, "MAX_INDEXES", 2)
    monkeypatch.setattr(campaign_images, "MAX_STORED_INDEXES", 3)
    for name in ("a", "b"):
        campaign_images.prepare(name, lambda name=name: [name])
        assert _ready(name)
    campaign_images.address_for("a", product("Mjölk", 1000, "ml", 15, identity="m"))
    for name in ("c", "d"):
        campaign_images.prepare(name, lambda name=name: [name])
        assert _ready(name)
        campaign_images.address_for("a", product("Mjölk", 1000, "ml", 15, identity="m"))
    assert list(campaign_images._indexes) == ["d", "a"]
    assert len(list((tmp_path / "campaign-images").glob("index-*.json"))) == 3


def test_a_new_list_shows_the_pictures_of_the_one_before_it_meanwhile(indexes):
    thing, other = product("Mjölk", 1000, "ml", 15, identity="m"), product("Ost", 500, "g", 50, identity="o")
    campaign_images.prepare("old", lambda: ["old"])
    assert _ready("old")
    assert campaign_images.address_for("new", thing) == "https://assets.icanet.se/old.jpg"
    assert campaign_images.address_for("new", other) is None
    campaign_images._indexes["new"] = {}  # Ready, and without a picture of it.
    assert campaign_images.address_for("new", thing) is None


@pytest.fixture
def pages(tmp_path, monkeypatch):
    """Saved pages, a database with two catalogues, and which pages each run reads."""
    import os
    import sqlite3
    import time

    raw, now, read, load = tmp_path / "raw", time.time(), [], campaign_image_index._load

    def save(place, page, *, days=0.0):
        path = tmp_path / place
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(page), encoding="utf-8")
        os.utime(path, (now - days * 86400,) * 2)
        return path

    def run(snapshots=(), **items):
        read.clear()
        return campaign_image_index.build({
            "database": str(tmp_path / "x.sqlite"), "raw_root": str(raw), "grocery_root": str(tmp_path),
            "known": str(tmp_path / "known.json"), "snapshots": list(snapshots),
            "items": [{"id": name, "keys": [key]} for name, key in items.items()]})

    monkeypatch.setattr(campaign_image_index, "_load", lambda path: (
        None if str(path).endswith("known.json") else read.append(Path(path).name)) or load(path))
    with sqlite3.connect(tmp_path / "x.sqlite") as database:
        database.execute("CREATE TABLE products (id, chain, external_product_id)")
        database.execute("CREATE TABLE raw_snapshots (catalog_snapshot_id, chain, payload_location)")
        database.executemany("INSERT INTO raw_snapshots VALUES (?, ?, ?)", [(1, "willys", "w1.json"), (2, "hemkop", "h2.json")])
        database.execute("INSERT INTO products VALUES ('bread', 'willys', '77_ST')")
    database.close()
    return SimpleNamespace(save=save, run=run, read=read, root=tmp_path)


def axfood(**codes):
    return {"results": [{"code": code, "image": {"url": f"http://assets.axfood.se/{name}.jpg"}} for code, name in codes.items()]}


def test_every_saved_page_is_read_once(pages):
    """Each municipality's index read every municipality's pages again (2026-12-29)."""
    pages.save("raw/w1.json", axfood(**{"77_ST": "bread"}), days=3)
    pages.save("raw/h2.json", axfood(a="old"), days=8)
    pages.save("hemkop-municipal/0180/raw/one.json", axfood(a="first"), days=2)
    pages.save("lidl-municipal/1281/raw/two.json", {"items": [{"code": "9", "gridbox": {"data": {"image": "https://www.lidl.se/9.jpg"}}}]})
    pages.save("hemkop-municipal/0180/raw/old.json", axfood(gone="gone"), days=20)
    pages.save("hemkop-municipal/0180/reports/other.json", axfood(gone="gone"))
    assert pages.run([1], bread="x", ham="axfood:a", nuts="lidl:9", gone="axfood:gone") == {
        "bread": "https://assets.axfood.se/bread.jpg", "ham": "https://assets.axfood.se/first.jpg", "nuts": "https://www.lidl.se/9.jpg"}
    assert sorted(pages.read) == ["one.json", "two.json", "w1.json"]
    # Another municipality: only its own catalogue is new, and its older page does not win.
    assert pages.run([1, 2], ham="axfood:a", bread="x") == {
        "ham": "https://assets.axfood.se/first.jpg", "bread": "https://assets.axfood.se/bread.jpg"}
    assert pages.read == ["h2.json"]
    pages.save("hemkop-municipal/1280/raw/three.json", axfood(a="second"))
    assert pages.run([1, 2], ham="axfood:a") == {"ham": "https://assets.axfood.se/second.jpg"}
    assert pages.read == ["three.json"]
    assert pages.run([1, 2], ham="axfood:a") == {"ham": "https://assets.axfood.se/second.jpg"} and not pages.read


def test_a_page_that_could_not_be_read_is_tried_again(pages):
    broken = pages.save("citygross-municipal/1480/raw/page.json", {})
    broken.write_text('{"items": [', encoding="utf-8")
    assert pages.run([1], ham="citygross:731", bread="x") == {}  # The catalogue's page is not there yet either.
    pages.save("citygross-municipal/1480/raw/page.json", {"items": [{"gtin": "0731", "uniformResourceIdentifier": "https://images.arla.com/a.jpg"}]})
    pages.save("raw/w1.json", axfood(**{"77_ST": "bread"}))
    assert pages.run([1], ham="citygross:731", bread="x") == {
        "ham": "https://images.arla.com/a.jpg", "bread": "https://assets.axfood.se/bread.jpg"}
    # A damaged memory only means that everything is read again.
    (pages.root / "known.json").write_text("{", encoding="utf-8")
    assert len(pages.run([1], ham="citygross:731", bread="x")) == 2 and len(pages.read) == 2


def test_a_picture_is_looked_for_without_reading_every_municipalitys_campaigns(area, monkeypatch):
    from app.api import store_map as map_api

    monkeypatch.setattr(campaign_recipes, "campaign_positions", lambda *a: pytest.fail("reads every campaign"))
    assert map_api._campaign_product(area, "ica", "m").name == "Mjölk 3 %"
    assert map_api._campaign_product(area, "coop", "m2") is None  # No campaign.
    assert map_api._campaign_product(area, "willys", "m") is None


# ---- The map of every shop ---------------------------------------------------


def test_the_map_of_every_shop_says_what_each_areas_own_map_says(area):
    contexts, choices = [{"context_id": "ica"}, {"context_id": "coop"}, {"context_id": "x"}], store_map.MapChoices()
    own = store_map.shops(area, contexts, choices)
    assert [(s["store_id"], s["campaigns"], s["with_recipes"]) for s in own] == [("ica", 2, 1), ("coop", 0, 0)]
    assert store_map.overview(area, contexts, choices) == own
    # Asking for the time without a limit is not a choice.
    free = store_map.MapChoices(dinner=store_map.MealRecipeChoices())
    assert store_map.overview(area, contexts, free) == own


def test_the_map_of_every_shop_leaves_a_persons_own_recipes_to_the_shop(area):
    contexts = [{"context_id": "ica"}]
    for choices, shopping in ((store_map.MapChoices(diet="vegetarian"), store_map.ANYWHERE),
                              (store_map.MapChoices(allergies=["mjölk"]), store_map.ANYWHERE),
                              (store_map.MapChoices(), store_map.Shopping(store_ids=["ica"]))):
        (shop,) = store_map.overview(area, contexts, choices, shopping)
        assert (shop["campaigns"], shop["with_recipes"]) == (2, None)


# ---- Mina matval ------------------------------------------------------------


def test_food_choices_are_saved_with_the_owners_state(tmp_path):
    plans = PlanStore(tmp_path / "p.sqlite")
    store = PersonalStore(plans)
    choices = FoodChoices(diet="vegetarian", allergies=["Nötter ", "nötter"], exclusions=["koriander"], cooking="quick")
    state = store.update_food_choices("a" * 64, 0, choices)
    assert state["food_choices"]["diet"] == "vegetarian" and len(state["food_choices"]["allergies"]) == 1
    assert store.read("a" * 64)["food_choices"] == state["food_choices"]
    with pytest.raises(PersonalConflict):
        store.update_food_choices("a" * 64, 0, choices)


def test_likes_and_popularity_stay_when_a_page_without_them_saves(tmp_path):
    """Alternativ D keeps them on the account (owner request 2026-12-25); A, B and C do not send them."""
    store = PersonalStore(PlanStore(tmp_path / "p.sqlite"))
    store.update_food_choices("a" * 64, 0, FoodChoices(likes=["Lax"], popularity="some"))
    state = store.update_food_choices("a" * 64, 1, FoodChoices(diet="pescetarian"))
    assert state["food_choices"] == {"diet": "pescetarian", "cooking": "free", "exclusions": [], "allergies": [], "likes": ["lax"], "popularity": "some"}
    assert store.update_food_choices("a" * 64, 2, FoodChoices(likes=[]))["food_choices"]["likes"] == []


# ---- Dishes that can be bought ----------------------------------------------


def test_a_dish_is_suggested_only_when_the_allowed_shops_sell_all_of_it(area):
    Need = campaign_recipes.Need

    def links(*needs):
        found = campaign_recipes.Links(area.universe.universe_id, (Need("mjölk", "ml", ((0, 0), (1, 0)), ("ica",)), *needs), {("ica", "m"): (0,)})
        campaign_recipes._links[id(area)] = found
        store_map._cache.clear()

    def seen(**shopping):
        store_map._cache.clear()
        return store_map.recipes_for(area, "ica", "m", store_map.MapChoices(), 2, store_map.Shopping(**shopping))

    links(Need("lingon", "g", ((0, 1),), ()))  # Nobody sells it.
    found = seen()
    assert (found["total"], found["missing"], found["hidden"]) == (1, 1, 0)
    assert store_map.offers_in(area, "ica", store_map.MapChoices())[0][0]["recipes"] == 1
    links(Need("lax", "g", ((1, 0),), ("coop",)))  # Only in the other shop.
    assert seen(store_ids=["ica", "coop"], max_stores=2)["total"] == 2
    assert seen(store_ids=["ica", "coop"], max_stores=1)["missing"] == 1
    assert seen(store_ids=["ica"])["missing"] == 1


def test_the_same_shops_must_cover_the_whole_dish():
    Need, blocked = campaign_recipes.Need, store_map._unbuyable
    links = campaign_recipes.Links("u", (Need("a", "g", ((0, 0),), ("s1",)), Need("b", "g", ((0, 0),), ("s2",))), {})
    assert blocked(links, "t", True, ("s1", "s2"), 2) == {0}
    assert blocked(links, "t", True, ("s1", "s2"), 3) == blocked(links, "t", True, ("s1", "s2"), None) == frozenset()
    assert blocked(links, "s1", False, ("s2",), 1) == frozenset()  # Only campaigns there: another shop is added.


# ---- What a dish costs ------------------------------------------------------


def test_whole_packages_are_paid_and_only_the_used_part_counts_per_portion():
    from app.services.recipe_costs import buy

    assert buy((500.0, (20.0, 38.0), 1), 250) == (20.0, 10.0)
    assert buy((500.0, (20.0, 38.0), 1), 750) == (38.0, 28.5)
    assert buy((500.0, (20.0, 38.0), 1), 1500) == (58.0, 58.0)  # 2 + 1 packages
    assert buy((500.0, (None, 40.0), 1), 250) is None
    assert buy((500.0, (None, 40.0), 1), 250, at_least=2) == (40.0, 10.0)
    # Sold only as "2 för 175 kr", once per household: the pair is one purchase.
    assert buy((2000.0, (175.0, None), 2), 500, at_least=2) == (175.0, 43.75)
    assert buy((2000.0, (175.0, None), 2), 2500, at_least=2) is None
    assert buy((0.0, (30.0,), 1), 200) == (6.0, 6.0)  # Loose weight.


def test_another_shop_has_to_save_money_and_every_ingredient_needs_a_price():
    from app.services.recipe_costs import cheapest

    here, near, far = [(10, 5), None], [(10, 5), (30, 15)], [(10, 5), (25, 20)]
    assert cheapest([here, near, far], 1) == (35, 25)
    assert cheapest([[(10, 5), (30, 15)], far], 1, extra=10) == (40, 20)
    assert cheapest([here, [None, None]], 1) is None
    assert cheapest([here, near], 0) is None
    split = [[None] * 3, [(1, 1), None, None], [None, (1, 1), None], [None, None, (1, 1)]]
    assert cheapest(split, 2) is None and cheapest(split, 3) == cheapest(split, None) == (3, 3)


def test_every_ingredient_gets_its_price_from_the_planners_own_checkout(monkeypatch):
    from app.services.recipe_library import _registered_portions

    from backend.tests.test_personal_planning_v2 import Settings

    dish = next(r for r in _registered_portions(2) if r.design and not r.design.scaled_from
                and {"mjölk", "vetemjöl"} <= {i.canonical_name for i in r.ingredients} and len(r.ingredients) <= 6)
    shelf = [product(i.canonical_name, 1000 if i.unit != "st" else 10, i.unit, 20 + n, store="coop", identity=f"p{n}")
             for n, i in enumerate(dish.ingredients)]
    p = prepared(*shelf)
    monkeypatch.setattr(campaign_recipes, "library", lambda: (dish,))
    links = campaign_recipes.build(p, Settings(price_provider="mock", complete_recipes_enabled=True,
                                               library_search_policy="smako-current-library-v2"), pause=0)
    assert {n.ingredient for n in links.needs} == {i.canonical_name for i in dish.ingredients} - campaign_recipes.SKIPPED
    for need in links.needs:
        assert all(size > 0 and totals[0] > 0 for _, size, totals, _ in need.prices)


def test_the_tapped_item_counts_with_its_campaign_and_staples_at_home_do_not(area, monkeypatch):
    from app.services import recipe_costs
    from app.services.recipe_costs import Prices

    Need = campaign_recipes.Need
    position = {x.product_id: i for i, x in enumerate(area.universe.products)}
    links = campaign_recipes.Links(area.universe.universe_id, (
        Need("mjölk", "ml", ((0, 0),), ("ica", "coop"), ((position["m"], 1000.0, (15.0, 20.0), 1), (position["m2"], 1000.0, (14.0,), 1))),
        Need("rapsolja", "ml", ((0, 9),), ("coop",), ((position["m2"], 500.0, (25.0,), 1),), True)), {})
    monkeypatch.setattr(recipe_costs, "amounts", lambda recipe: {("mjölk", "ml"): 500, ("rapsolja", "ml"): 50})
    tapped, dish = area.universe.products[position["m"]], campaign_recipes.library()[0]
    offer = store_map._best_offer(tapped, store_map.today())

    def price(home, **shopping):
        return Prices(area, links, tapped, offer, store_map.Shopping(**shopping), home=home).of(0, dish, "mjölk")

    assert price(("rapsolja",)) == {"portion": 2.5, "total": 20.0, "servings": 2, "packages": 2}
    assert price(()) == {"portion": 3.75, "total": 45.0, "servings": 2, "packages": 2}
    assert price((), store_ids=["ica"], max_stores=1) is None  # Nobody there sells the oil.
    # The item cannot be bought in that amount: no price, rather than the price of other milk.
    mjolk, oil = links.needs
    links = campaign_recipes.Links(area.universe.universe_id, (
        Need(*(getattr(mjolk, f) for f in ("ingredient", "unit", "recipes", "stores")),
             ((position["m"], 1000.0, (None, None), 1), mjolk.prices[1])), oil), {})
    assert price(("rapsolja",)) is None


def test_a_suggested_dish_comes_with_its_price_and_can_be_sorted_by_it(area, monkeypatch):
    from app.services import recipe_costs

    prices = {0: {"portion": 30.0, "total": 80.0, "servings": 2, "packages": None}, 1: {"portion": 20.0, "total": 90.0, "servings": 2, "packages": None}}
    monkeypatch.setattr(recipe_costs.Prices, "of", lambda self, number, recipe, ingredient: prices[number])
    monkeypatch.setattr("app.services.recipe_search._summary", lambda recipe: {"name": recipe.name})

    def names(**kwargs):
        return [(r["name"], r["price"] and r["price"]["portion"]) for r in
                store_map.recipes_for(area, "ica", "m", store_map.MapChoices(), 2, **kwargs)["recipes"]]

    assert names(sort="price") == [("Fisksoppa", 20.0), ("Pannkakor", 30.0)]
    prices[1] = None
    assert names(sort="price") == [("Pannkakor", 30.0), ("Fisksoppa", None)]


# ---- Through the API --------------------------------------------------------


@pytest.fixture
def api(tmp_path, monkeypatch):
    """An application with the plan, personal and map routes over one small price universe."""
    from app.api import personal, plan
    from app.api import store_map as map_api
    from app.services.personal_planner import PersonalPlanner
    from fastapi.testclient import TestClient

    from backend.tests.test_personal_planning_v2 import NOW
    from backend.tests.test_privacy_erasure import _application

    application, _, settings = _application(tmp_path, price_provider="mock", library_search_policy="smako-current-library-v2")
    for module in (plan, personal, map_api):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
        application.include_router(module.router)
    personal.install_handlers(application)
    universe = prepared(product("mjölk", 1000, "ml", 9, store="coop"), product("mjölk 3 %", 1000, "ml", 15, store="ica", offers=[deal(12)]),
                        product("bröd", 500, "g", 20, store="coop"))
    planner = lambda r, s, prep, private, **kw: PersonalPlanner(r, s, prep, private, facts={}, now=NOW, **kw)
    initial = run(universe, milk_dinner())

    async def build(*args):
        return initial

    async def location(postal_code):
        if postal_code not in {"22350", "22225"}:
            return {"status": "unsupported", "contexts": []}
        return {"status": "eligible", "area_postal_code": "22350", "area_name": "Lund", "latitude": 55.7, "longitude": 13.2,
                "contexts": [{"context_id": "ica", "distance_km": 2.0}, {"context_id": "coop", "distance_km": 1.0}]}

    monkeypatch.setattr(plan, "_run_admitted_plan", build)
    monkeypatch.setattr(plan, "shopping_location", location)
    monkeypatch.setattr(personal, "PersonalPlanner", planner)
    monkeypatch.setattr(personal.GLOBAL_PREPARED_PRICE_UNIVERSES, "get_for_request",
                        lambda postal_code, *a, **kw: universe if postal_code == "22350" else None)
    monkeypatch.setattr(campaign_recipes, "prepare", lambda *a: None)
    store_map._cache.clear()
    with TestClient(application) as client:
        client.universe = universe
        yield client
    store_map._cache.clear()


def test_the_map_answers_with_shops_by_distance_and_says_when_recipes_are_not_ready(api):
    found = api.post("/api/store-map", json={"postal_code": "223 50"})
    assert found.status_code == 200, found.text
    data = found.json()
    assert [s["store_id"] for s in data["stores"]] == ["coop", "ica"] and data["recipes_ready"] is False
    assert found.headers["cache-control"] == "private, no-store"
    offers = api.post("/api/store-map/store", json={"postal_code": "22350", "store_id": "ica"}).json()
    assert [(o["name"], o["price"]) for o in offers["others"]] == [("mjölk 3 %", 12)]
    assert api.post("/api/store-map", json={"postal_code": "11122"}).status_code == 404
    assert api.post("/api/store-map/store", json={"postal_code": "22350", "store_id": "x"}).status_code == 404
    assert api.post("/api/store-map/recipes", json={"postal_code": "22350", "store_id": "ica", "product_id": "x"}).status_code in (200, 404)
    assert api.get("/api/store-map/image?store=ica&item=unknown").status_code == 404


def test_the_map_without_a_postcode_has_every_shop_with_its_areas_postcode(api, monkeypatch):
    from app.api import plan

    async def areas():
        return {"municipalities": [{"municipality_code": "1281", "name": "Lund", "postal_code": "22350", "available": True, "status": "fresh"},
                                   {"municipality_code": "1280", "name": "Malmö", "postal_code": "21120", "available": False, "status": "pending"}]}

    monkeypatch.setattr(plan, "available_municipalities", areas)
    found = api.post("/api/store-map/all", json={})
    assert found.status_code == 200, found.text
    assert found.headers["cache-control"] == "private, no-store"
    data = found.json()
    assert [(a["area_name"], a["stores"]) for a in data["areas"]] == [("Lund", 2)]
    assert {s["store_id"] for s in data["stores"]} == {"coop", "ica"}
    assert all(s["postal_code"] == "22350" and s["distance_km"] is None for s in data["stores"])


def test_visitors_without_choices_share_the_map_of_every_shop_for_a_minute(api, monkeypatch):
    from app.api import plan
    from app.api import store_map as map_api

    counted, now, ready, near = [], [1000.0], [False], map_api._shops_near

    async def areas():
        return {"municipalities": [{"municipality_code": "1281", "name": "Lund", "postal_code": "22350", "available": True, "status": "fresh"}]}

    async def shops_near(*args):
        counted.append(1)
        return await near(*args) | {"recipes_ready": ready[0]}

    monkeypatch.setattr(plan, "available_municipalities", areas)
    monkeypatch.setattr(map_api, "_shops_near", shops_near)
    monkeypatch.setattr(map_api, "time", SimpleNamespace(monotonic=lambda: now[0]))
    ask = lambda **body: api.post("/api/store-map/all", json=body).json()
    first = ask()
    assert ask() == first and len(counted) == 2  # The dishes are not ready: soon there is more to show.
    ready[0] = True
    assert ask()["recipes_ready"] and ask() == ask(choices={"diet": "mixed"}) and len(counted) == 3
    assert ask(choices={"diet": "vegetarian"})["areas"] == first["areas"] and len(counted) == 4
    ask(choices={"diet": "vegetarian"})
    assert len(counted) == 5  # What a person has chosen is not kept.
    now[0] += 61
    ask()
    assert len(counted) == 6
    monkeypatch.setattr(map_api.GLOBAL_PREPARED_PRICE_UNIVERSES, "active_universes", lambda: (api.universe,))
    ask()
    assert len(counted) == 7  # New prices show at once.


def test_every_postcode_of_the_area_opens_the_shops_and_the_items(api):
    # 222 25 is in Lund, whose prices are kept under 223 50.
    assert api.post("/api/store-map", json={"postal_code": "22225"}).status_code == 200
    offers = api.post("/api/store-map/store", json={"postal_code": "222 25", "store_id": "ica"})
    assert offers.status_code == 200, offers.text
    [item] = offers.json()["others"]
    found = api.post("/api/store-map/recipes", json={"postal_code": "22225", "store_id": "ica", "product_id": item["product_id"]})
    assert found.status_code == 200, found.text
    assert api.post("/api/store-map/store", json={"postal_code": "11122", "store_id": "ica"}).status_code == 404


def test_recipes_from_other_sites_are_answered_with_ingredients_and_price(api, monkeypatch, tmp_path):
    """Owner decision 2027-01-01: read ahead of time, so nothing is fetched here."""
    from app.api import store_map as map_api
    from app.services import external_recipe_facts, personal_planner

    from backend.tests.test_personal_planning_v2 import NOW, Settings

    settings = Settings(price_provider="mock", complete_recipes_enabled=True, plan_store_path=tmp_path / "plans.sqlite3")
    monkeypatch.setattr(map_api, "get_settings", lambda: settings)
    planner = personal_planner.PersonalPlanner
    monkeypatch.setattr(personal_planner, "PersonalPlanner", lambda *a, **kw: planner(*a, facts={}, now=NOW, **kw))

    url = "https://www.arla.se/recept/mjolkdryck/"
    (tmp_path / "facts.json").write_text(json.dumps({"schema": external_recipe_facts.SCHEMA, "recipes": {
        url: {"url": url, "site": "Arla", "name": "Mjölkdryck", "servings": 4, "total_minutes": 5, "lines": ["6 dl mjölk"], "read_on": "2027-01-01"}}}), encoding="utf-8")
    monkeypatch.setenv("SMAKO_EXTERNAL_RECIPES", str(tmp_path / "facts.json"))
    monkeypatch.setattr(external_recipes, "_data", lambda: {"ingredients": {"mjölk": [0]}, "recipes": [["Arla", "Mjölkdryck", url]]})
    monkeypatch.setattr(store_map, "foods_of", lambda *args: ["mjölk"])
    asked = {"postal_code": "22350", "store_id": "ica", "servings": 2, "sort": "price",
             "product_id": api.post("/api/store-map/store", json={"postal_code": "22350", "store_id": "ica"}).json()["others"][0]["product_id"]}
    found = api.post("/api/store-map/external-recipes", json=asked)
    assert found.status_code == 200 and found.headers["cache-control"] == "private, no-store", found.text
    [dish] = found.json()["recipes"]
    assert dish["read"]["rows"] == [{"name": "mjölk", "quantity": 300, "unit": "ml"}]
    assert dish["read"]["ask"] is None and dish["read"]["price"]["portion"] and dish["read"]["draft"]["source"]["total_minutes"] == 5
    assert api.post("/api/store-map/external-recipes", json={**asked, "product_id": "finns inte"}).status_code == 404


def test_a_recipe_from_the_map_is_added_to_the_plan_and_bought_in_the_tapped_shop(api):
    saved = api.post("/api/plans", json=milk_dinner().model_dump(mode="json")).json()
    pantry = api.get("/api/personal/state").json()
    dish = recipe(name="Mjölkdryck", ingredients=[RecipeIngredient(name="mjölk", quantity=300, unit="ml")])
    result = api.post(f"/api/personal/plans/{saved['plan_id']}/change", json={
        "action": "add_recipe", "revision": saved["revision"], "pantry_revision": pantry["revision"], "meal_type": "snack",
        "recipe": dish.model_dump(mode="json"),
        "store_pick": {"slot_id": "new", "store_id": "ica", "store_name": "ICA Testet", "product_key": key_for(api.universe, "mjölk 3 %"),
                       "name": "mjölk 3 %", "ingredient": "mjölk"}})
    assert result.status_code == 200, result.text
    plan = result.json()["saved"]["plan"]
    assert [s["meal_type"] for s in plan["personal"]["slots"]] == ["dinner", "snack"]
    assert [(r["status"], r["store_id"]) for r in plan["personal"]["checks"]["store_picks"]] == [("bought", "ica")]
    assert "ica" in {s["store_id"] for s in plan["optimized_basket"]["stores"]}


def test_a_recipe_from_the_map_can_take_a_meals_place_and_the_plan_can_use_one_shop(api):
    """Alternativ C (2026-12-19): "Byt mot ett recept i veckan" and "Allt i en butik?"."""
    saved = api.post("/api/plans", json=milk_dinner().model_dump(mode="json")).json()
    pantry = api.get("/api/personal/state").json()
    [slot] = saved["plan"]["personal"]["slots"]
    dish = recipe(name="Mjölkdryck", ingredients=[RecipeIngredient(name="mjölk", quantity=300, unit="ml")])
    result = api.post(f"/api/personal/plans/{saved['plan_id']}/change", json={
        "action": "edit", "slot_id": slot["id"], "revision": saved["revision"], "pantry_revision": pantry["revision"],
        "recipe": dish.model_dump(mode="json"),
        "store_pick": {"slot_id": "new", "store_id": "ica", "store_name": "ICA Testet", "product_key": key_for(api.universe, "mjölk 3 %"),
                       "name": "mjölk 3 %", "ingredient": "mjölk"}})
    assert result.status_code == 200, result.text
    edited = result.json()["saved"]
    assert [s["recipe"]["name"] for s in edited["plan"]["personal"]["slots"]] == ["Mjölkdryck"]
    assert [(r["slot_id"], r["status"], r["store_id"]) for r in edited["plan"]["personal"]["checks"]["store_picks"]] == [(slot["id"], "bought", "ica")]
    state = result.json()["state"]
    one = api.post(f"/api/personal/plans/{saved['plan_id']}/change", json={
        "action": "recalculate", "max_stores": 1, "revision": edited["revision"], "pantry_revision": state["revision"]})
    assert one.status_code == 200, one.text
    again = one.json()["saved"]
    assert again["request"]["max_stores"] == 1 and again["request"].get("store_cap", "count") == "count"
    assert again["plan"]["optimized_basket"]["store_count"] == 1
    assert [s["recipe"]["name"] for s in again["plan"]["personal"]["slots"]] == ["Mjölkdryck"]
    # "All chosen shops" needs chosen shops; this plan has none.
    every = api.post(f"/api/personal/plans/{saved['plan_id']}/change", json={
        "action": "recalculate", "max_stores": "all", "revision": again["revision"], "pantry_revision": one.json()["state"]["revision"]})
    assert every.status_code == 422 and "Välj vilka butiker" in every.text
    back = api.post(f"/api/personal/plans/{saved['plan_id']}/change", json={
        "action": "recalculate", "max_stores": 2, "revision": again["revision"], "pantry_revision": one.json()["state"]["revision"]})
    assert back.status_code == 200, back.text
    assert back.json()["saved"]["request"]["max_stores"] == 2


@pytest.mark.parametrize("body", [{"action": "replace", "max_stores": 1}, {"action": "recalculate", "max_stores": 5},
                                  {"action": "replace", "store_pick": {"slot_id": "new", "store_id": "ica", "store_name": "ICA", "product_key": "a" * 32, "name": "mjölk"}}])
def test_a_shop_count_or_campaign_item_comes_only_with_its_own_change(body):
    from app.models.personal import PersonalMutation
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        PersonalMutation.model_validate({"revision": 1, "pantry_revision": 0, **body})


def test_mina_matval_are_saved_through_the_api(api):
    state = api.get("/api/personal/state").json()
    assert state["food_choices"] is None
    body = {"revision": state["revision"], "choices": {"diet": "vegan", "allergies": ["sesam"], "exclusions": [], "cooking": "free"}}
    saved = api.put("/api/personal/food-choices", json=body, headers={"Origin": "http://testserver"})
    assert saved.status_code == 200, saved.text
    assert api.get("/api/personal/state").json()["food_choices"]["allergies"] == ["sesam"]
    assert api.put("/api/personal/food-choices", json=body, headers={"Origin": "http://testserver"}).status_code == 409


def test_every_campaign_is_sent_with_food_to_cook_with_before_snacks(monkeypatch):
    """Owner report 2026-12-22: 80 of Hemköp's 570 campaigns were shown, mostly crisps and sweets."""
    shelf = {"Prinskorv": "Kött, fågel & chark", "Brysselkål": "Frukt & grönt", "Glögg": "Dryck", "Knäckebröd": "Skafferi",
             "Kanelbulle": "Bröd & Kakor > Kondis & fika > Kaffebröd", "Limpa": "Bröd & Kakor > Bröd > Matbröd"}
    rows = [product(n, 100, "g", 20, store="hemkop", offers=[deal(15)]).model_copy(update={"category": c}) for n, c in shelf.items()]
    rows += [product(f"Chips {n}", 100, "g", 40, store="hemkop", offers=[deal(10)]).model_copy(
        update={"category": "Godis, snacks & glass"}) for n in range(120)]
    store_map._cache.clear()
    _, others = store_map.offers_in(prepared(*rows), "hemkop", store_map.MapChoices())
    names = [r["name"] for r in others]
    assert names[:4] == ["Brysselkål", "Prinskorv", "Knäckebröd", "Limpa"]
    assert len(names) == 126 <= store_map.MAX_OTHER_OFFERS and set(names[4:6]) <= {n for n in names if n.startswith("Chips")}


def test_a_shop_whose_campaigns_were_not_read_says_so(area, monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    monkeypatch.setenv("GROCERY_DATABASE_URL", "sqlite:///x")
    monkeypatch.setattr(store_map, "_history", lambda *_: {("coop", "1"): {"problem": "unread"}, ("coop", "2"): {"problem": "few"}})
    tuesday = datetime(2026, 12, 22, 12, tzinfo=UTC)

    def unread(chain="coop", identity="3", coverage="full_catalog", observed=datetime(2026, 12, 17, 2, tzinfo=UTC), borrowed=None):
        store = SimpleNamespace(chain=chain, physical_store_external_id=identity, coverage=coverage,
                                source_provenance=SimpleNamespace(source_observed_at=observed, approximate_from=borrowed))
        return store_map._campaigns_unread(area, store, tuesday)

    assert unread(identity="1") and not unread(identity="2") and not unread()
    # Karhögstorg 2026-12-22: the range, with its campaigns, was from Thursday.
    assert unread("hemkop") and not unread("hemkop", observed=datetime(2026, 12, 21, 3, tzinfo=UTC))
    assert not unread("hemkop", coverage="offers_only")
    # Solna Centrum: only the ordinary prices come from the other shop's range.
    assert not unread("hemkop", borrowed="Hemköp Sundbyberg")


def test_opening_a_shop_on_the_map_counts_its_items_ahead(api, monkeypatch):
    asked = []
    monkeypatch.setattr(external_recipes, "count_ahead", lambda _p, _s, store_id, rows, choices, _shopping: asked.append(
        (store_id, rows, choices.diet)))
    found = api.post("/api/store-map/store", json={"postal_code": "22350", "store_id": "ica", "choices": {"diet": "vegetarian"}}).json()
    assert asked == [("ica", found["offers"], "vegetarian")]
