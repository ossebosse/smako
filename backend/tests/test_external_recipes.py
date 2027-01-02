"""Recipes on other sites that are read ahead of time (docs/STORE-MAP.md)."""

from __future__ import annotations

import json
import runpy
import threading
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.models.recipe import Recipe
from app.services import external_recipe_facts, external_recipes, store_map

READER = runpy.run_path(str(Path(__file__).parents[2] / "scripts/read_external_recipes.py"))
BUILDER = runpy.run_path(str(Path(__file__).parents[2] / "scripts/build_external_recipe_links.py"))
ARLA = """Sitemap:  https://www.arla.se/sitemap.index.xml
User-agent: *
Disallow: /recept/samling/*/*/
Disallow: /sok/?
Disallow: /recept/?
"""


def test_robots_rules_are_read_as_the_standard_says():
    rules = READER["Robots"](ARLA)
    assert rules.allows("https://www.arla.se/recept/kycklingpaj/")  # Python's own parser says no.
    assert not rules.allows("https://www.arla.se/recept/?page=2")
    assert not rules.allows("https://www.arla.se/recept/samling/soppa/nyar/") and rules.allows("https://www.arla.se/recept/samling/soppa/")
    assert READER["Robots"]("").allows("https://www.zeta.nu/recept/pasta/")
    own = READER["Robots"]("User-agent: *\nAllow: /\n\nUser-agent: other\nUser-agent: Smako\nDisallow: /\nAllow: /recept/$\n")
    assert not own.allows("https://x.se/recept/a") and own.allows("https://x.se/recept/")


def page(name, *lines):
    node = {"@type": "Recipe", "name": name, "recipeYield": "4 portioner", "totalTime": "PT30M", "recipeIngredient": list(lines),
            "image": "https://www.arla.se/bild.jpg", "recipeInstructions": [{"@type": "HowToStep", "text": "Hemlig metod."}]}
    return f'<script type="application/ld+json">{json.dumps(node)}</script>'


def test_only_facts_are_kept_and_a_page_that_is_gone_is_dropped(tmp_path):
    from app.services.recipe_link_import import LinkImportError

    def fetch(url):
        if "borta" in url:
            raise LinkImportError("Receptsidan finns inte längre. Kontrollera länken.")
        return url, page("Pannkakor", "6 dl mjölk", "3 ägg")

    file = READER["File"](tmp_path / "facts.json")
    addresses = [f"https://www.arla.se/recept/{name}/" for name in ("pannkakor", "borta", "samling/a/b")]
    file.recipes[addresses[1]] = {"read_on": "2026-01-01"}
    site, count = READER["read_site"]("Arla", addresses, file, pause=0, fetch=fetch, rules=READER["Robots"](ARLA), today=date(2027, 1, 1))
    file.save()
    assert (site, count) == ("Arla", {"read": 1, "not read": 1, "robots": 1})
    saved = external_recipe_facts.read(tmp_path / "facts.json")
    assert saved == {addresses[0]: {"url": addresses[0], "site": "Arla", "name": "Pannkakor", "servings": 4, "total_minutes": 30,
                                    "lines": ["6 dl mjölk", "3 ägg"], "read_on": "2027-01-01"}}


def test_a_site_that_keeps_failing_is_left_alone(tmp_path):
    from app.services.recipe_link_import import LinkImportError

    asked = []

    def fetch(url):
        asked.append(url)
        raise LinkImportError("Vi kunde inte hämta receptsidan. Försök igen om en stund.")

    file = READER["File"](tmp_path / "facts.json")
    _, count = READER["read_site"]("Zeta", [f"https://www.zeta.nu/recept/{n}/" for n in range(20)], file, pause=0, fetch=fetch, rules=READER["Robots"](""))
    assert len(asked) == READER["GIVE_UP_AFTER"] and count["stopped"]


@pytest.fixture
def facts(tmp_path, monkeypatch):
    """Writes the file the server reads."""
    path = tmp_path / "external-recipes.json"
    monkeypatch.setenv("SMAKO_EXTERNAL_RECIPES", str(path))

    def write(*rows):
        recipes = {url: {"url": url, "site": site, "name": name, "servings": 4, "total_minutes": 30, "lines": lines, "read_on": "2027-01-01"}
                   for site, name, url, lines in rows}
        path.write_text(json.dumps({"schema": external_recipe_facts.SCHEMA, "recipes": recipes}), encoding="utf-8")
        return path

    return write


def test_saved_recipes_of_a_site_that_has_not_agreed_are_never_used(facts, caplog):
    assert external_recipe_facts.saved() == {}  # No file: a page is read when a person asks.
    path = facts(("Arla", "Pannkakor", "https://www.arla.se/recept/a/", ["6 dl mjölk"]),
                 ("Tasteline", "Pannkakor", "https://www.tasteline.com/recept/a/", ["6 dl mjölk"]))
    assert list(external_recipe_facts.saved()) == ["https://www.arla.se/recept/a/"]
    assert external_recipe_facts.draft("https://www.tasteline.com/recept/a/") is None
    assert external_recipe_facts.draft("https://www.arla.se/recept/a/")["source"]["retrieved_at"] == "2027-01-01"
    path.write_text("{", encoding="utf-8")
    assert external_recipe_facts.saved() == {} and "external_recipes_unreadable" in caplog.text


def test_a_new_site_is_added_without_taking_anything_out():
    data = {"read_on": "2026-12-15", "recipes": [["Arla", "Laxpaj", "https://www.arla.se/recept/laxpaj/"],
                                                ["Arla", "Laxsoppa", "https://www.arla.se/recept/laxsoppa/"],
                                                ["Zeta", "Laxpasta", "https://www.zeta.nu/recept/laxpasta/"]],
            "ingredients": {"lax": [0, 2, 1]}}
    felix = "https://www.felix.se/recept/"
    facts = {felix + "1/": {"site": "Felix", "name": "Grillad laxbowl med  salsa", "lines": ["600 g lax"]},
             felix + "2/": {"site": "Felix", "name": "LAX MED KETCHUP", "lines": ["600 g lax"]},
             felix + "3/": {"site": "Felix", "name": "LAXPAJ", "lines": ["600 g lax"]},  # The same name as one in the list.
             felix + "4/": {"site": "Felix", "name": "Pepparkaka", "lines": ["1 ägg"]},  # Nothing in its name to find it by.
             felix + "5/": {"site": "Felix", "name": "Lax utan rader", "lines": []},
             "https://www.valio.se/recept/6/": {"site": "Valio", "name": "Lax i ugn", "lines": ["600 g lax"]}}
    found = BUILDER["add_sites"](data, facts, ["Felix"])
    assert found["recipes"][:3] == data["recipes"] and {row[0] for row in found["recipes"][3:]} == {"Felix"}
    names = [found["recipes"][n][1] for n in found["ingredients"]["lax"]]
    # One from each site at a time.
    assert names == ["Laxpaj", "Lax med ketchup", "Laxpasta", "Laxsoppa", "Grillad laxbowl med salsa"]
    assert BUILDER["add_sites"](found, facts, ["Felix"]) == found
    assert data["ingredients"] == {"lax": [0, 2, 1]}


def test_felix_and_abba_are_shown_among_the_others(facts):
    data = external_recipes._data()
    sites = [data["recipes"][n][0] for n in data["ingredients"]["lax"]]
    assert "Felix" in sites[:6] and set(data["added"]) == {"Felix", "Abba"}
    url = next(row[2] for row in data["recipes"] if row[0] == "Abba")
    facts(("Abba", "JANSSONS FRESTELSE", url, ["5 dl vispgrädde"]))
    draft = external_recipe_facts.draft(url)
    assert (draft["source"]["site"], draft["name"]) == ("Abba", "Janssons frestelse")


@pytest.mark.parametrize(("name", "hidden_for"), [
    # 2027-01-02: lines on Arla's, Zeta's, Felix's and Abba's pages that a vegetarian was shown.
    ("tärnat bacon", "pescetarian vegetarian vegan"), ("parmaskinka", "pescetarian vegetarian vegan"),
    ("kalvfond", "pescetarian vegetarian vegan"), ("hönsbuljong", "pescetarian vegetarian vegan"),
    ("högrevsfärs", "pescetarian vegetarian vegan"), ("pancettatärnad", "pescetarian vegetarian vegan"),
    ("Mästarmatjes", "vegetarian vegan"), ("hela matjesfiléer", "vegetarian vegan"),
    ("Caviar Röd Stenbitsrom", "vegetarian vegan"), ("kräftstjärtar", "vegetarian vegan"), ("forellrom", "vegetarian vegan"),
    ("Abba laxpastej", "vegetarian vegan"), ("worcestersås", "vegetarian vegan"),
    ("storbit parmigiano reggiano", "vegan"), ("cheddar lagrad", "vegan"), ("vaniljglass", "vegan"), ("äggnudlar", "vegan"),
    ("vegetariska Delikatessköttbullar", ""), ("salladsskott", ""), ("pastasnäckor", ""), ("ostronskivling", ""), ("oxalis", ""),
    ("kokosmjölk", ""), ("jordnötssmör", ""), ("havregrädde", ""), ("rostade mandlar", ""), ("surdegsbröd", ""),
])
def test_a_line_that_names_animal_food_hides_the_recipe(name, hidden_for):
    draft = {"ingredients": [{"status": "unknown", "name": name, "text": "1 dl " + name}]}
    found = [diet for diet in ("pescetarian", "vegetarian", "vegan")
             if external_recipes.check_draft(draft, store_map.MapChoices(diet=diet))["contains"]]
    assert found == hidden_for.split()
    assert not external_recipes.check_draft(draft, store_map.MapChoices())["contains"]


@pytest.mark.parametrize(("term", "hidden", "shown"), [
    # Shown on beta 2027-01-02 to a person with the allergy: the food opened a longer word.
    ("fisk", "laxsida|torskrygg|koljafilé|sillbitar|Sardellcrème|Laxpudding|Tonfiskröra|Matjessillröra", "romansallad|potatis"),
    ("skaldjur", "kräftstjärtar|hummerfond|räkstjärtar|Räk & dillsås|Räksallad", "ostronskivling|räkost"),
    ("nötter", "mandelsplitter|hasselnötskräm|valnötsbröd|Mandelkaka", "mandelpotatis|Mandelpotatismos|nötfri granola"),
    ("fågel", "Kycklinggryta|kalkonfilé", "ägg"), ("kött", "Baconpasta|kalvfond|Chorizogryta", "bifftomater|syltad rödlök|grissinipinnar"),
    ("svamp", "Kantarellsoppa|tryffelolja", "tofu"),
])
def test_an_avoided_food_that_opens_a_word_hides_the_recipe(term, hidden, shown):
    def contains(name):
        draft = {"ingredients": [{"status": "unknown", "name": name, "text": "1 dl " + name}]}
        return external_recipes.check_draft(draft, store_map.MapChoices(allergies=[term]))["contains"]

    assert [name for name in hidden.split("|") if not contains(name)] == []
    assert [name for name in shown.split("|") if contains(name)] == []


def test_a_recipe_known_only_by_its_name_is_checked_as_strictly(monkeypatch):
    names = ["Laxpudding", "Matjessillröra", "Räksallad", "Chorizogryta", "Blåbärsfrukost", "Morot o äppleråkost", "Grönkålstwister"]
    data = {"recipes": [("Tasteline", name, f"https://www.tasteline.com/recept/{i}/") for i, name in enumerate(names)],
            "ingredients": {"potatis": list(range(len(names)))}}
    monkeypatch.setattr(external_recipes, "_data", lambda: data)

    def left(**choices):
        return [name for _, name, _ in external_recipes._candidates(["potatis"], store_map.MapChoices(**choices), date(2027, 1, 2))]

    assert sorted(left()) == sorted(names)
    assert left(diet="vegetarian") == left(diet="vegan") == names[4:]
    assert left(diet="pescetarian") == [*names[:3], *names[4:]]
    assert left(allergies=["fisk"]) == names[2:]
    assert left(allergies=["skaldjur"]) == [*names[:2], *names[3:]]
    assert left(exclusions=["kött"]) == [*names[:3], *names[4:]]


def test_a_brand_of_fish_is_not_shown_to_those_who_eat_no_fish():
    day = date(2027, 1, 2)
    shown = lambda **choices: {(r["site"], r["name"]) for r in external_recipes.links_for(
        ["potatis", "tofu", "ägg", "matjessill"], store_map.MapChoices(**choices), on_date=day, limit=400)}
    assert sum(site == "Abba" for site, _ in shown()) > 10
    for choices in ({"diet": "vegetarian"}, {"allergies": ["fisk"]}):
        assert all("veg" in name.casefold() for site, name in shown(**choices) if site == "Abba")


def line(text, name="", quantity=None, unit=None, status="matched", **extra):
    return {"text": text, "name": name, "quantity": quantity, "unit": unit, "status": status, "note": "", **extra}


def a_draft(*lines, servings=4):
    return {"name": "Pannkakor", "servings": servings, "instructions": ["Tillagningen finns i originalreceptet på Arla."],
            "source": {"url": "https://www.arla.se/recept/pannkakor/", "site": "Arla", "retrieved_at": "2027-01-01"}, "ingredients": list(lines)}


def test_the_card_has_rows_for_the_persons_portions_and_the_recipe_to_add():
    from app.services.linked_recipe_costs import shown

    card = shown(a_draft(line("Smeten", status="heading"), line("6 dl mjölk", "mjölk", 600, "ml"), line("3 dl mjöl", "vetemjöl", 180, "g", "converted"),
                         line("1 krm salt", "salt", status="pantry"), line("1 burk sylt", "sylt", status="needs_amount")), 2)
    assert card["rows"] == [{"part": "Smeten"}, {"name": "mjölk", "quantity": 300, "unit": "ml"},
                            {"name": "vetemjöl", "quantity": 90, "unit": "g", "text": "3 dl mjöl"}, {"text": "1 krm salt"}, {"text": "1 burk sylt"}]
    assert (card["count"], card["servings"], card["from_servings"], card["ask"]) == (4, 2, 4, None)
    assert card["recipe"]["servings"] == 2 and card["recipe"]["unpriced"] == [{"name": "sylt", "text": "1 burk sylt"}]
    Recipe.model_validate(card["recipe"])


@pytest.mark.parametrize(("lines", "servings", "ask"), [
    ([line("6 dl mjölk", "mjölk", 600, "ml")], None, "servings"),
    ([line("2 dl mjölk eller havredryck", "mjölk", 200, "ml", choices=[{"name": "mjölk"}, {"name": "havredryck"}])], 4, "choice"),
    ([line("1 burk sylt", "sylt", status="needs_amount")], 4, "ingredients"),
])
def test_the_form_opens_when_something_has_to_be_asked(lines, servings, ask):
    from app.services.linked_recipe_costs import shown

    card = shown(a_draft(*lines, servings=servings), 2)
    assert (card["ask"], card["recipe"]) == (ask, None)


@pytest.fixture
def milk(monkeypatch, tmp_path):
    """A shop with a campaign on milk, and four recipes whose names fit it."""
    from app.services import personal_planner

    from backend.tests.test_personal_planning_v2 import NOW, Settings, prepared, product
    from backend.tests.test_store_map import deal

    area = prepared(product("mjölk 3 %", 1000, "ml", 15, identity="m", store="ica", offers=[deal(20, 2)]),
                    product("vetemjöl", 1000, "g", 20, identity="v", store="ica"))
    planner = personal_planner.PersonalPlanner
    monkeypatch.setattr(personal_planner, "PersonalPlanner", lambda *a, **kw: planner(*a, facts={}, now=NOW, **kw))
    site = "https://www.arla.se/recept/"
    monkeypatch.setattr(external_recipes, "_data", lambda: {"ingredients": {"mjölk": [0, 1, 2, 3, 4]}, "recipes": [
        ["Arla", "Utan vara", site + "utan/"], ["Arla", "Dyr", site + "dyr/"], ["Tasteline", "Oläst", "https://www.tasteline.com/recept/o/"],
        ["Arla", "Billig", site + "billig/"], ["Arla", "Plättar", site + "agg/"]]})
    settings = Settings(price_provider="mock", complete_recipes_enabled=True, plan_store_path=tmp_path / "plans.sqlite3")

    def ask(choices=None, sort="fit"):
        item = next(p for p in area.universe.products if p.product_id.endswith("m") or "mjölk 3" in p.name)
        return external_recipes.with_prices(area, settings, item, item.offers[0], ["mjölk"], choices or store_map.MapChoices(), 2,
                                            store_map.Shopping(), sort=sort, on_date=date(2027, 1, 1))

    return ask, site


def test_recipes_that_are_read_come_first_in_order_and_with_a_price(facts, milk):
    ask, site = milk
    facts(("Arla", "Utan vara", site + "utan/", ["200 g vetemjöl"]), ("Arla", "Dyr", site + "dyr/", ["12 dl mjölk", "400 g vetemjöl"]),
          ("Arla", "Billig", site + "billig/", ["4 dl mjölk"]), ("Arla", "Plättar", site + "agg/", ["4 dl mjölk", "3 ägg"]))
    found = ask()
    assert [r["name"] for r in found["recipes"]] == ["Dyr", "Billig", "Plättar", "Utan vara", "Oläst"]
    assert (found["total"], found["hidden"]) == (4, 0) and "read" not in found["recipes"][-1]
    prices = {r["name"]: r["read"]["price"] for r in found["recipes"][:-1]}
    assert prices["Dyr"]["uses_item"] and not prices["Utan vara"]["uses_item"] and prices["Plättar"]["missing"]
    assert [r["name"] for r in ask(sort="price")["recipes"]][:2] == ["Billig", "Dyr"]


def test_the_same_question_again_uses_the_checkouts_it_has(facts, milk, monkeypatch):
    """Measured 2027-01-02: three quarters of every answer was the same checkouts and package sizes once more."""
    from app.services import generic_items, recipe_costs

    ask, site = milk
    facts(("Arla", "Billig", site + "billig/", ["4 dl mjölk", "1 paket vetemjöl"]), ("Arla", "Dyr", site + "dyr/", ["12 dl mjölk"]))
    recipe_costs._checkouts.clear()
    worked_out, total, one_package = [], recipe_costs.Checkout._total, generic_items.one_package
    monkeypatch.setattr(recipe_costs.Checkout, "_total", lambda self, *a: worked_out.append("checkout") or total(self, *a))
    monkeypatch.setattr(generic_items, "one_package", lambda *a, **kw: worked_out.append("package") or one_package(*a, **kw))
    first = ask()
    assert set(worked_out) == {"checkout", "package"}
    worked_out.clear()
    assert ask() == first and worked_out == []


def test_products_are_looked_up_only_in_the_shops_the_person_buys_in():
    """Owner question 2027-01-02: why would a recipe's price need all 198 shops in Stockholm?"""
    from app.config import Settings
    from app.services.linked_recipe_costs import Pricer

    from backend.tests.test_personal_planning_v2 import prepared, product

    area = prepared(*(product("mjölk 3 %", 1000, "ml", 10 + n, identity=f"mjölk-{s}", store=s)
                      for n, s in enumerate(("coop", "ica", "lidl", "willys"))))
    settings = Settings(price_provider="mock", complete_recipes_enabled=True)

    def shops(tapped, **shopping):
        return Pricer(area, settings, store_map.MapChoices(), tapped, store_map.Shopping(**shopping)).planner.store_ids

    assert shops("ica", store_ids=["coop"], max_stores=2) == {"ica", "coop"}
    assert shops("ica", store_ids=["ica"]) == {"ica"}
    assert shops("ica", store_ids=["a shop that is gone"]) == {"ica"}
    assert shops("ica") == {"coop", "ica", "lidl", "willys"}  # Nothing is chosen: the whole area, as before.


def test_a_checkout_is_not_kept_for_another_price_day_or_list():
    from types import SimpleNamespace

    from app.services import recipe_costs

    class List:
        pass

    def planner(prepared, day=date(2027, 1, 2), member="nobody"):
        return SimpleNamespace(prepared=prepared, pricing_date=day, user=SimpleNamespace(cache_identity=member),
                               request=SimpleNamespace(membership_price_policy="all_advertised", purchase_planning_mode="estimated"))

    one, other = List(), List()
    kept = recipe_costs.checkouts(planner(one))
    assert recipe_costs.checkouts(planner(one)) is kept
    for different in (planner(other), planner(one, date(2027, 1, 3)), planner(one, member="coop")):
        assert recipe_costs.checkouts(different) is not kept

    found = []
    checkout = recipe_costs.Checkout.__new__(recipe_costs.Checkout)
    checkout._known, checkout._total = kept, lambda _n, _u, _a, candidate: found.append(candidate.price) or candidate.price
    checkout._resolver = SimpleNamespace(resolve=lambda *_a, **_kw: SimpleNamespace(
        resolved=True, purchased_usable_quantity=1000, packages_needed=1, waste_quantity=0))

    def item(price):
        return SimpleNamespace(store_id="ica", product_id="m", usable_quantity=1000, usable_unit="ml", price=price, effective_price=price,
                               member_price=None, selected_price_contract_id=None, offers=())

    assert [checkout.terms("mjölk", "ml", item(p), 500)[1] for p in (15, 15, 18)] == [(15,), (15,), (18,)]
    assert found == [15, 18]  # A receipt gave the item another price during the day.


def test_a_recipe_with_something_the_person_avoids_is_hidden_and_counted(facts, milk):
    ask, site = milk
    facts(("Arla", "Billig", site + "billig/", ["4 dl mjölk"]), ("Arla", "Plättar", site + "agg/", ["4 dl mjölk", "3 ägg"]))
    found = ask(store_map.MapChoices(exclusions=["ägg"]))
    assert found["hidden"] == 1 and "Plättar" not in [r["name"] for r in found["recipes"]]
    assert all(r["check"] == ["ägg"] for r in found["recipes"])


def test_without_the_file_the_names_are_shown_as_before(facts, milk):
    found = milk[0]()
    assert (found["total"], len(found["recipes"])) == (0, 5) and not any("read" in r for r in found["recipes"])


def test_only_so_many_recipes_are_counted_for_one_item(facts, milk, monkeypatch):
    ask, site = milk
    monkeypatch.setattr(external_recipes, "COMPARED", 2)
    facts(*(("Arla", name, site + f"{name}/", ["4 dl mjölk"]) for name in ("utan", "dyr", "billig", "agg")))
    assert [r["name"] for r in ask()["recipes"]] == ["utan", "dyr"]


# ---- Counted ahead --------------------------------------------------------
@pytest.fixture
def ahead(monkeypatch):
    """What is counted ahead, in order; ``gate`` holds the work at an item until it is opened."""
    counted, gates = [], {}

    def for_item(_prepared, _settings, store_id, product_id, *_args, between, **_kwargs):
        counted.append(f"{store_id} {product_id}")
        if gate := gates.get(product_id):
            gate["reached"].set()
            assert gate["open"].wait(5)
        between()
        counted.append(f"{store_id} {product_id} done")

    monkeypatch.setattr(external_recipes, "for_item", for_item)
    monkeypatch.setattr(external_recipes, "_counted", type(external_recipes._counted)())
    universe = SimpleNamespace(universe=SimpleNamespace(universe_id="today"))

    def opened(store_id, products="abcdefgh", shops=(), **choices):
        return external_recipes.count_ahead(universe, None, store_id, [{"store_id": store_id, "product_id": p} for p in products],
                                            store_map.MapChoices(**choices), store_map.Shopping(store_ids=list(shops)))

    def gate(product_id):
        gates[product_id] = {"reached": threading.Event(), "open": threading.Event()}
        return gates[product_id]

    return SimpleNamespace(opened=opened, counted=counted, gate=gate)


def test_the_first_items_of_an_opened_shop_are_counted_ahead_once(ahead):
    ahead.opened("ica").join(5)
    assert [row for row in ahead.counted if row.endswith("done")] == [f"ica {p} done" for p in "abcdef"]
    assert ahead.opened("ica") is None  # Opened again within ten minutes.
    assert ahead.opened("ica", diet="vegan") is not None  # Other recipes.
    assert ahead.opened("ica", shops=["coop"]) is not None  # Other prices.


def test_nothing_is_counted_ahead_for_what_only_one_person_shares(ahead):
    assert ahead.opened("ica", allergies=["mjölk"]) is None
    assert ahead.opened("ica", exclusions=["koriander"]) is None
    assert ahead.opened("ica", products="") is None
    assert ahead.counted == []


def test_the_shop_opened_last_goes_first(ahead):
    gate = ahead.gate("a")
    first = ahead.opened("ica")
    assert gate["reached"].wait(5)
    second = ahead.opened("coop", products="b")
    gate["open"].set()
    first.join(5), second.join(5)
    assert ahead.counted == ["ica a", "coop b", "coop b done"]
    assert ahead.opened("ica") is not None  # It was not finished, so it may be counted again.


def test_a_person_who_waits_goes_before_what_is_counted_ahead(ahead):
    with external_recipes.somebody_waits():
        thread = ahead.opened("ica", products="a")
        thread.join(0.3)
        assert thread.is_alive() and ahead.counted == []
    thread.join(5)
    assert ahead.counted == ["ica a", "ica a done"]


def test_a_failure_while_counting_ahead_only_reaches_the_log(ahead, monkeypatch, caplog):
    def broken(*_args, **_kwargs):
        raise RuntimeError("hemligt")

    monkeypatch.setattr(external_recipes, "for_item", broken)
    ahead.opened("ica").join(5)
    assert "external_recipes_ahead_failed type=RuntimeError" in caplog.text and "hemligt" not in caplog.text
