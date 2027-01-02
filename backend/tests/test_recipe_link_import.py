"""A person's recipe from a link: ingredients and portions only, never the method.

See docs/recipes/LINK-IMPORT.md. The pages below are written for the test in
the shape recipe sites publish (schema.org Recipe in JSON-LD); no published
recipe text is copied.
"""

from __future__ import annotations

import json

import pytest
from app.models.recipe import Recipe, RecipeSource
from app.services import recipe_link_import as link
from pydantic import ValidationError

KNOWN = {"nötfärs": "g", "gul lök": "g", "krossade tomater": "g", "olivolja": "ml", "mjölk": "ml",
         "smör": "g", "vitlök": "g", "potatis": "g", "ägg": "g", "riven ost": "g", "rapsolja": "ml",
         "salt": "g", "svartpeppar": "g"}


def library_use(name):
    for candidate in link._candidates(name):
        if candidate in KNOWN:
            return candidate, KNOWN[candidate]
    return None, None


def parse(text):
    return link.parse_line(text, library_use=library_use)


def page(recipe: dict, *, graph=True) -> str:
    data = {"@context": "https://schema.org", "@graph": [{"@type": "WebPage"}, recipe]} if graph else recipe
    return ("<html><head><script type=\"application/ld+json\">{\"@type\": \"Organization\"}</script>"
            f"<script type='application/ld+json'>{json.dumps(data, ensure_ascii=False)}</script>"
            "</head><body><ol><li>Hacka löken.</li></ol></body></html>")


RECIPE = {
    "@type": ["Recipe"],
    "name": "Köttfärssås &amp; pasta",
    "recipeYield": "4 portioner",
    "recipeIngredient": [
        "400 g nötfärs", "2 gula lökar", "1 burk krossade tomater à 400 g", "2-3 msk olivolja",
        "2 klyftor vitlök", "Salt och peppar", "Sås:", "1 1/2 dl <b>mjölk</b>", "1 st drakfrukt",
    ],
    "recipeInstructions": [{"@type": "HowToStep", "text": "Bryn färsen i en het panna."}],
    "totalTime": "PT45M",
}


@pytest.mark.parametrize(("text", "name", "quantity", "unit", "status"), [
    ("400 g nötfärs", "nötfärs", 400, "g", "matched"),
    ("400g nötfärs", "nötfärs", 400, "g", "matched"),
    ("1 kg potatis", "potatis", 1000, "g", "matched"),
    ("1 hg riven ost", "riven ost", 100, "g", "matched"),
    ("1 1/2 dl mjölk", "mjölk", 150, "ml", "matched"),
    ("½ dl mjölk", "mjölk", 50, "ml", "matched"),
    ("2,5 dl mjölk", "mjölk", 250, "ml", "matched"),
    ("2 msk. rapsolja till stekning", "rapsolja", 30, "ml", "matched"),
    ("250 g smör, rumsvarmt", "smör", 250, "g", "matched"),
    ("1 burk krossade tomater à 400 g", "krossade tomater", 400, "g", "matched"),
    ("2 burkar krossade tomater (à 400 g)", "krossade tomater", 800, "g", "matched"),
    # A weight after sheets or slices is all of them together (Arla's tarte, QA 2026-12-18).
    ("10 ark filodeg, ca 270 g", "filodeg", 270, "g", "matched"),
    ("4 skivor bacon à 20 g", "bacon", 80, "g", "matched"),
    # Owner decision 2026-12-05: reviewed piece and volume weights.
    ("2 gula lökar", "gul lök", 320, "g", "converted"),
    ("3 ägg", "ägg", 153, "g", "converted"),
    ("1 tsk salt", "salt", None, None, "pantry"),  # owner decision 2026-12-06
    ("1 tsk svartpeppar", "svartpeppar", 3, "g", "converted"),
    ("2 dl riven ost", "riven ost", 80, "g", "converted"),
    # No reviewed weight: the person types the amount.
    ("4 potatisar", "potatis", 400, "g", "converted"),
    ("1 st drakfrukt", "drakfrukt", 1, "st", "unknown"),
])
def test_amounts_that_are_plain_from_the_text(text, name, quantity, unit, status):
    line = parse(text)
    assert (line.name, line.quantity, line.unit, line.status) == (name, quantity, unit, status)
    assert line.text == text


def test_a_range_counts_the_larger_amount_and_says_so():
    line = parse("2-3 msk olivolja")
    assert (line.quantity, line.unit, line.status) == (45, "ml", "matched")
    assert "räknat med 3" in line.note


@pytest.mark.parametrize(("text", "quantity"), [("ca 1⅖ kg nötfärs", 1400), ("600 - ca 700 g nötfärs", 700),
                                               ("⅗ dl mjölk", 60)])
def test_more_fractions_and_ca_inside_a_range(text, quantity):
    line = parse(text)
    assert line.name in ("nötfärs", "mjölk") and line.quantity == pytest.approx(quantity)


def test_either_or_uses_the_first_food_smako_knows_and_says_so():
    line = parse("250 g fläskytterfilé eller nötfärs")
    assert (line.name, line.quantity, line.status) == ("nötfärs", 250, "matched")
    assert "Receptet anger fläskytterfilé eller nötfärs; Smako räknar med nötfärs." in line.note
    assert parse("250 g halloumi eller grillost").status == "unknown"


def test_herbs_grains_and_grated_cheese_use_reviewed_volume_weights(monkeypatch):
    for known in ("parmesan", "persilja", "ris", "ingefära"):
        monkeypatch.setitem(KNOWN, known, "g")
    for text, name, grams in (("1 1/2 dl riven parmesan", "parmesan", 60), ("1 dl bladpersilja", "persilja", 12),
                              ("2 dl ris", "ris", 160), ("2 msk riven ingefära", "ingefära", 18)):
        line = parse(text)
        assert (line.name, line.quantity, line.unit, line.status) == (name, grams, "g", "converted"), text


@pytest.mark.parametrize("text", ["1 kruka basilika", "1 paket pasta", "4 portioner ris"])
def test_pack_and_piece_words_without_weight_are_never_guessed(text):
    line = parse(text)
    assert line.status == "needs_amount"
    assert line.quantity is None and line.unit is None


def test_lines_without_an_amount_and_headings():
    # Staples without an amount are "efter smak": the person has them at home.
    assert parse("Salt och peppar").status == "pantry"
    oil = parse("olja till stekning")
    assert (oil.status, oil.name) == ("pantry", "rapsolja")
    assert oil.note.startswith("till stekning; Smako använder namnet rapsolja.")
    assert link.PANTRY_NOTE in oil.note
    # A food that is not a staple still needs an amount from the person.
    assert parse("parmesan").status == "no_amount"
    assert parse("Sås:").status == "heading"
    assert parse("TILL SERVERING").status == "heading"


def test_draft_reads_name_portions_lines_and_links_to_the_method():
    draft = link.draft_from_page(page(RECIPE), "https://www.ica.se/recept/kottfarssas-123/",
                                 today="2026-12-04", library_use=library_use)
    assert draft["name"] == "Köttfärssås & pasta"
    assert draft["servings"] == 4
    assert draft["source"] == {"url": "https://www.ica.se/recept/kottfarssas-123/", "site": "ICA",
                               "retrieved_at": "2026-12-04", "total_minutes": 45}
    assert draft["instructions"] == ["Tillagningen finns i originalreceptet på ICA."]
    # The cooking method on the page is never copied into the draft.
    assert "färsen" not in json.dumps(draft, ensure_ascii=False)
    assert "Hacka" not in json.dumps(draft, ensure_ascii=False)
    assert draft["lines"] == 8 and draft["prefilled"] == 7
    assert draft["counts"] == {"matched": 4, "converted": 2, "pantry": 1, "heading": 1, "unknown": 1}
    milk = next(line for line in draft["ingredients"] if line["name"] == "mjölk")
    assert milk["text"] == "1 1/2 dl mjölk" and milk["quantity"] == 150


def test_a_saved_recipe_from_the_draft_keeps_its_source():
    draft = link.draft_from_page(page(RECIPE, graph=False), "ica.se/recept/kottfarssas-123/",
                                 today="2026-12-04", library_use=library_use)
    recipe = Recipe.model_validate({
        "name": draft["name"], "servings": draft["servings"], "instructions": draft["instructions"],
        "source": draft["source"],
        "ingredients": [{"name": line["name"], "quantity": line["quantity"], "unit": line["unit"]}
                        for line in draft["ingredients"] if line["quantity"] is not None],
    })
    assert recipe.source.site == "ICA"
    assert Recipe.model_validate(recipe.model_dump(mode="json")) == recipe
    # Recipes without a source serialize exactly as before.
    assert "source" not in recipe.model_copy(update={"source": None}).model_dump()


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "https://evil.example/recept", "https://ica.se.evil.example/",
    "https://www.ica.se.evil.example/", "http://localhost/", "https://127.0.0.1/", "ftp://www.ica.se/recept",
    "https://user:pw@www.ica.se/recept", "https://www.ica.se:8443/recept", "",
])
def test_only_links_to_known_recipe_sites(url):
    with pytest.raises(link.LinkImportError):
        link.checked_url(url)


def test_links_are_normalized_to_https():
    assert link.checked_url("http://www.arla.se/recept/pannkakor/#steg") == (
        "https://www.arla.se/recept/pannkakor/", "Arla")
    assert link.checked_url("koket.se/x?y=1") == ("https://koket.se/x?y=1", "Köket")


@pytest.mark.parametrize("source", [
    {"url": "https://evil.example/recept", "site": "ICA", "retrieved_at": "2026-12-04"},
    {"url": "https://www.ica.se/recept", "site": "Arla", "retrieved_at": "2026-12-04"},
    {"url": "http://www.ica.se/recept", "site": "ICA", "retrieved_at": "2026-12-04"},
    {"url": "https://www.ica.se/\"><script>", "site": "ICA", "retrieved_at": "2026-12-04"},
])
def test_a_saved_source_must_be_a_known_recipe_site(source):
    with pytest.raises(ValidationError):
        RecipeSource.model_validate(source)


def test_a_page_without_recipe_data_says_what_to_do():
    with pytest.raises(link.LinkImportError, match="Skriv in receptet"):
        link.draft_from_page("<html><body>Inget här</body></html>", "https://www.ica.se/recept/x")


@pytest.mark.parametrize(("value", "servings"), [("4 portioner", 4), (6, 6), (["4", "4 portioner"], 4),
                                                 ("20 bitar", None), (None, None), (True, None)])
def test_portions(value, servings):
    assert link.servings_from(value) == servings


def test_redirects_must_stay_on_known_recipe_sites(monkeypatch):
    import httpx

    monkeypatch.setattr(link, "_public_host", lambda host: None)

    def handler(request):
        if request.url.host == "www.ica.se":
            return httpx.Response(302, headers={"location": "https://evil.example/x"})
        raise AssertionError("followed a redirect off the recipe sites")

    transport = httpx.MockTransport(handler)
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=transport, **kw))
    with pytest.raises(link.LinkImportError):
        link.fetch_page("https://www.ica.se/recept/x")


def test_fetch_reads_an_allowed_page(monkeypatch):
    import httpx

    monkeypatch.setattr(link, "_public_host", lambda host: None)
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/r":
            return httpx.Response(301, headers={"location": "/recept/ny"})
        return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=page(RECIPE))

    transport = httpx.MockTransport(handler)
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=transport, **kw))
    url, body = link.fetch_page("https://www.ica.se/r")
    assert url == "https://www.ica.se/recept/ny" and "recipeIngredient" in body
    assert seen == ["https://www.ica.se/r", "https://www.ica.se/recept/ny"]


def test_private_addresses_are_refused(monkeypatch):
    monkeypatch.setattr(link.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("10.0.0.5", 443))])
    with pytest.raises(link.LinkImportError):
        link._public_host("www.ica.se")


def test_api_returns_a_draft_and_limits_reads(monkeypatch, tmp_path):
    from app.api import account, personal, plan
    from fastapi.testclient import TestClient

    from backend.tests.test_privacy_erasure import _application

    application, _factory, settings = _application(tmp_path)
    for module in (account, personal, plan):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    application.include_router(personal.router)
    personal.install_handlers(application)
    monkeypatch.setattr(link, "fetch_page", lambda url: (link.checked_url(url)[0], page(RECIPE)))
    monkeypatch.setattr(link, "_library_use", library_use)
    monkeypatch.setattr(personal, "_link_reads", {})
    with TestClient(application) as client:
        response = client.post("/api/personal/recipe-from-link", json={"url": "https://www.ica.se/recept/x"})
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "private, no-store"
        assert response.json()["source"]["site"] == "ICA"
        refused = client.post("/api/personal/recipe-from-link", json={"url": "https://evil.example/x"})
        assert refused.status_code == 422 and "ICA" in refused.json()["detail"]
        assert client.post("/api/personal/recipe-from-link", json={"url": "https://www.ica.se/x"},
                           headers={"Origin": "https://attacker.example"}).status_code == 403
        for _ in range(personal._LINK_LIMIT - 1):
            assert client.post("/api/personal/recipe-from-link",
                               json={"url": "https://www.ica.se/recept/x"}).status_code == 200
        limited = client.post("/api/personal/recipe-from-link", json={"url": "https://www.ica.se/recept/x"})
        assert limited.status_code == 429


def test_a_linked_recipe_is_planned_and_keeps_its_link():
    from app.models.personal import MealSettings, MealSlot

    from backend.tests.test_personal_planning_v2 import prepared, product, recipe, request, run

    linked = recipe().model_copy(update={
        "instructions": ["Tillagningen finns i originalreceptet på Arla."],
        "source": RecipeSource(url="https://www.arla.se/recept/x/", site="Arla", retrieved_at="2026-12-04"),
    })
    req = request(slots=[MealSlot(id="d", day=1, meal_type="dinner", recipe=linked)],
                  meals=[MealSettings(meal_type="dinner", count=1, servings=1)])
    result = run(prepared(product("mjölk", 1000, "ml", 20), product("bröd", 500, "g", 25)), req)
    assert result.optimized_basket.total == 45
    planned = next(slot for slot in result.personal.slots if slot.id == "d").recipe
    assert planned.source == linked.source
    assert result.recipes[0].source == linked.source


def test_found_on_real_pages(monkeypatch):
    # Shapes seen on recipe sites during the pilot (2026-12-04).
    for name in ("vetemjöl", "kryddpeppar", "fläskkotletter"):
        monkeypatch.setitem(KNOWN, name, "g")
    encoded = page(RECIPE).replace("type='application/ld+json'", 'type="application/ld&#x2B;json"')
    assert link.recipe_data(encoded)["name"] == RECIPE["name"]
    pepper = parse("st svartpeppar")
    assert (pepper.status, pepper.name) == ("pantry", "svartpeppar")
    assert parse("4 port ris").status == "needs_amount"
    flour = parse("ca 15 dl vetemjöl, 900 g")
    assert (flour.quantity, flour.unit, flour.status) == (900, "g", "matched")
    assert "receptets vikt" in flour.note
    # Without a stated weight the reviewed weight of 1 dl is used.
    flour = parse("15 dl vetemjöl")
    assert (flour.quantity, flour.unit, flour.status) == (825, "g", "converted")
    assert "Matvaretabellen" in flour.note
    assert parse("malen kryddpeppar").name == "kryddpeppar"
    assert parse("800 g fläskkotlett, benfri").name == "fläskkotletter"


@pytest.mark.parametrize("text", ["2 dl vatten", "1 msk kokhett vatten", "varmt vatten", "3 dl kallt kranvatten"])
def test_tap_water_is_not_bought(text):
    line = parse(text)
    assert (line.status, line.quantity) == ("not_bought", None)


def test_bottled_water_and_brand_words(monkeypatch):
    monkeypatch.setitem(KNOWN, "gräddfil", "ml")
    assert parse("5 dl kolsyrat vatten").status == "unknown"
    cream = parse("3 dl Arla Ko® Gräddfil")
    assert (cream.name, cream.quantity, cream.unit, cream.status) == ("gräddfil", 300, "ml", "matched")
    assert parse("150 g Svenskt Smör från Arla®").name == "smör"
    assert parse("1 tsk nymalen svartpeppar").name == "svartpeppar"


def test_own_dinner_is_accepted_whatever_the_meal_choices():
    # Owner decision 2026-12-05: /personal plans in library mode with
    # recipe_choices. A person's own dinner (typed or from a link) is accepted
    # as chosen even when it has more ingredients or takes longer than the
    # choices allow; those choices apply to Smako's library only.
    from app.config import Settings
    from app.models.personal import MealSettings, MealSlot
    from app.services.personal_planner import PersonalPlanner

    from backend.tests.test_personal_planning_v2 import (
        NOW,
        prepared,
        product,
        recipe,
        request,
        state,
    )

    meal = MealSettings.model_validate({"meal_type": "dinner", "count": 1, "servings": 1,
                                        "recipe_choices": {"min_ingredients": 5, "max_ingredients": 6,
                                                           "max_active_minutes": 5}})
    own = recipe()
    req = request(slots=[MealSlot(id="d", day=1, meal_type="dinner", recipe=own)], meals=[meal])
    planner = PersonalPlanner(req, Settings(price_provider="mock", complete_recipes_enabled=True),
                              prepared(product("mjölk", 1000, "ml", 20), product("bröd", 500, "g", 25)),
                              state(), now=NOW)
    result = planner.create()
    planned = next(slot for slot in result.personal.slots if slot.id == "d").recipe
    assert planned.name == own.name and planned.design is None
    assert result.optimized_basket.total == 45


def test_a_week_of_three_own_dinners_is_not_stopped_by_variation():
    # Beta 2026-12-10: every week of three linked recipes failed with "Vi
    # hittade ingen meny". Own recipes have no reviewed family, all three were
    # inferred as "övrigt" and broke the cap of two dinners per family. Own
    # recipes are accepted as chosen; variation compares the library's dinners.
    from app.config import Settings
    from app.models.diversity import DiversityMode
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe_preferences import RecipePreferences
    from app.services.personal_planner import PersonalPlanner

    from backend.tests.test_personal_planning_v2 import (
        NOW,
        prepared,
        product,
        recipe,
        request,
        state,
    )

    meal = MealSettings.model_validate({"meal_type": "dinner", "count": 3, "servings": 1})
    from app.models.recipe import RecipeIngredient

    own = [recipe(name=name, ingredients=[RecipeIngredient(name="mjölk", quantity=ml, unit="ml"),
                                          RecipeIngredient(name="bröd", quantity=80, unit="g")])
           for name, ml in (("Korvstroganoff", 100), ("Tacopaj", 200), ("Pannkakor", 300))]
    req = request(slots=[MealSlot(id=f"d{i}", day=i, meal_type="dinner", recipe=r) for i, r in enumerate(own, 1)],
                  meals=[meal])
    req = req.model_copy(update={"diversity_mode": DiversityMode.BALANCED,
                                 "recipe_preferences": RecipePreferences(mode="complete"),
                                 "recipe_diversity_overrides":
                                 {"max_same_recipe_family": 2}})
    planner = PersonalPlanner(req, Settings(price_provider="mock", complete_recipes_enabled=True),
                              prepared(product("mjölk", 1000, "ml", 20), product("bröd", 500, "g", 25)),
                              state(), now=NOW)
    result = planner.create()
    assert [slot.recipe.name for slot in result.personal.slots] == ["Korvstroganoff", "Tacopaj", "Pannkakor"]


@pytest.mark.parametrize("twice", [False, True])
def test_a_week_the_person_has_picked_is_not_stopped_by_variation(monkeypatch, twice):
    # Owner decisions 2026-12-22/23: the person picks the dishes. Beta trial 2026-12-23: every
    # week of three or more library dinners picked by hand was refused by the rules for variation.
    from app.config import Settings
    from app.models.diversity import DiversityMode
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe import RecipeIngredient
    from app.services.menu_optimizer import MenuOptimizer
    from app.services.personal_planner import PersonalPlanner
    from app.services.personal_policy import PolicyConflict

    from backend.tests.test_personal_planning_v2 import (
        NOW,
        prepared,
        product,
        recipe,
        request,
        state,
    )

    dinners = [recipe(name=name, ingredients=[RecipeIngredient(name="mjölk", quantity=ml, unit="ml")])
               for name, ml in (("Soppa", 100), ("Gröt", 200), ("Paj", 300), ("Gratäng", 400))]
    if twice:
        dinners[3] = dinners[0]
    monkeypatch.setattr(MenuOptimizer, "accepts_recipes", lambda *_a, **_k: False)
    monkeypatch.setattr(MenuOptimizer, "dish_form_capacity_conflict", lambda *_a: {"dimension": "dish_form"})
    meal = MealSettings.model_validate({"meal_type": "dinner", "count": 4, "servings": 1, "recipe_choices": {}})
    req = request(slots=[MealSlot(id=f"d{i}", day=i, meal_type="dinner", recipe=r) for i, r in enumerate(dinners, 1)],
                  meals=[meal]).model_copy(update={"diversity_mode": DiversityMode.BALANCED})
    planner = PersonalPlanner(req, Settings(price_provider="mock", complete_recipes_enabled=True),
                              prepared(product("mjölk", 1000, "ml", 20), product("bröd", 500, "g", 25)), state(), now=NOW)
    if twice:  # The same dish twice is still refused.
        with pytest.raises(PolicyConflict):
            planner.create()
        return
    result = planner.create()
    assert [slot.recipe.name for slot in result.personal.slots] == [r.name for r in dinners]


def test_garlic_cloves_use_the_clove_weight(monkeypatch):
    monkeypatch.setitem(KNOWN, "vitlöksklyfta", "g")
    for text in ("2 klyftor vitlök", "2 vitlöksklyftor", "2 st vitlöksklyftor"):
        line = parse(text)
        assert (line.quantity, line.unit, line.status) == (6, "g", "converted"), text
    head = parse("1 vitlök")
    assert (head.quantity, head.unit, head.status) == (45, "g", "converted")


@pytest.mark.parametrize(("text", "name", "unit"), [
    ("1 tsk torkad timjan", "timjan", "g"),
    ("2 msk japansk soja", "sojasås", "ml"),
    ("1 dl Lantmjölk", "mjölk", "ml"),
])
def test_reviewed_names(monkeypatch, text, name, unit):
    for known, known_unit in (("timjan", "g"), ("grädde", "ml"), ("sojasås", "ml")):
        monkeypatch.setitem(KNOWN, known, known_unit)
    line = parse(text)
    assert line.name == name and line.status in ("matched", "converted")
    assert line.unit == unit
    assert f"Smako använder namnet {name}." in line.note


def test_torkad_basil_is_not_fresh_basil(monkeypatch):
    # Smako's basilika is fresh: no alias, no stripping of "torkad". Dried
    # basil is its own name in the reviewed catalogue.
    monkeypatch.setitem(KNOWN, "basilika", "g")
    line = parse("1 tsk torkad basilika")
    assert (line.name, line.quantity, line.unit, line.status) == ("torkad basilika", 1, "g", "converted")


def test_reviewed_weights_and_names_fit_smakos_library():
    from app.services.ingredient_normalizer import canonicalize_ingredient_name
    from app.services.pantry_usage import usual_recipe_use

    catalogue = {name: unit for name, unit in link.reviewed_catalogue().values()}
    for name, food in link.amount_conversions().items():
        # A weight for one kind only is kept under that kind's own name (2026-12-16).
        assert canonicalize_ingredient_name(name) == name or name in {"röda linser", "kycklingfilé"}
        use = usual_recipe_use(name)
        assert (use["used_in_recipes"] and use["unit"] == "g") or catalogue.get(name) == "g", name
        assert food.get("g_per_ml", 1) > 0 and food.get("piece_g", 1) > 0 and (food.get("food_id") or food["description"])
    for alias, target in link.name_aliases().items():
        # A library name, or a name bound to reviewed products (pecorino, sesamolja).
        assert usual_recipe_use(target["name"])["used_in_recipes"] or target["name"] in catalogue, alias
        assert link._library_use(alias)[0] is None, alias  # Otherwise the alias is never read.
        assert target["basis"].endswith(".")


@pytest.mark.parametrize(("node", "minutes"), [
    ({"totalTime": "PT1H30M"}, 90), ({"totalTime": "PT45M"}, 45), ({"prepTime": "PT10M", "cookTime": "PT20M"}, 30),
    ({"totalTime": "P0D"}, None), ({"totalTime": "45 min"}, None), ({}, None), ({"totalTime": "P2D"}, None),
])
def test_cooking_time_from_the_page(node, minutes):
    assert link.total_minutes(node) == minutes


def _own_dinner_with(ingredient, *products):
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe import RecipeIngredient

    from backend.tests.test_personal_planning_v2 import prepared, product, recipe, request

    p = prepared(product("mjölk", 1000, "ml", 20), *products)
    own = recipe(ingredients=[RecipeIngredient(name="mjölk", quantity=200, unit="ml"), ingredient(p)])
    return p, request(slots=[MealSlot(id="d", day=1, meal_type="dinner", recipe=own)],
                      meals=[MealSettings(meal_type="dinner", count=1, servings=1)])


def test_a_product_the_person_picks_is_bought_for_their_own_recipe():
    # Owner decision 2026-12-05: a name Smako does not know is bought as the
    # product the person picked; the picked identity is the match evidence.
    from app.models.recipe import RecipeIngredient
    from app.services.personal_policy import PolicyConflict

    from backend.tests.test_personal_planning_v2 import key_for, product, run

    fond = product("Fond de Veau Mörk", 180, "ml", 39, identity="fond")

    p, req = _own_dinner_with(lambda p: RecipeIngredient(name="kalvfond", quantity=180, unit="ml"), fond)
    with pytest.raises(PolicyConflict):
        run(p, req)

    p, req = _own_dinner_with(lambda p: RecipeIngredient(
        name="kalvfond", quantity=180, unit="ml", product_keys=[key_for(p, "Fond de Veau Mörk")],
        product_label="Fond de Veau Mörk · 180 ml"), fond)
    result = run(p, req)
    assert result.optimized_basket.total == 59
    assert "Fond de Veau Mörk" in {row.product_name for g in result.optimized_basket.stores for row in g.items}
    planned = next(slot for slot in result.personal.slots if slot.id == "d").recipe
    assert planned.ingredients[1].product_label == "Fond de Veau Mörk · 180 ml"


def test_several_picked_products_are_either_or():
    from app.models.recipe import RecipeIngredient

    from backend.tests.test_personal_planning_v2 import key_for, product, run

    dear = product("Kalvfond Premium", 180, "ml", 60, identity="dear")
    cheap = product("Fond Kalv", 180, "ml", 30, identity="cheap")
    p, req = _own_dinner_with(lambda p: RecipeIngredient(
        name="kalvfond", quantity=180, unit="ml",
        product_keys=[key_for(p, "Kalvfond Premium"), key_for(p, "Fond Kalv")]), dear, cheap)
    assert run(p, req).optimized_basket.total == 50


@pytest.mark.parametrize("text", ["2 dl vitt vin", "1 flaska rött vin", "1 dl torrt vitt vin", "rödvin", "2 cl mörk rom"])
def test_wine_and_spirits_are_bought_at_systembolaget(text):
    line = parse(text)
    assert line.status == "not_bought" and line.note.endswith(link.SYSTEMBOLAGET_NOTE)


@pytest.mark.parametrize("text", ["2 dl vitt matlagningsvin", "1 dl alkoholfritt vitt vin", "1 msk vitvinsvinäger",
                                  "1 dl rom"])
def test_cooking_wine_vinegar_and_roe_are_grocery_goods(text):
    assert parse(text).status != "not_bought"


def test_portions_of_rice_use_the_published_uncooked_portion(monkeypatch):
    monkeypatch.setitem(KNOWN, "ris", "g")
    line = parse("4 port ris")
    assert (line.name, line.quantity, line.unit, line.status) == ("ris", 220, "g", "converted")
    assert "portionsvikt enligt Matvaretabellen" in line.note


@pytest.mark.parametrize(("text", "packs"), [("1 burk krossade tomater", 1), ("2 påsar riven ost", 2),
                                           ("2 skivor ost", None), ("1 bit ingefära", None)])
def test_package_words_keep_the_count_for_the_picked_product(text, packs):
    # A cube, a piece or a slice is not the package the person picks.
    line = parse(text)
    assert line.status == "needs_amount" and line.quantity is None and line.packs == packs


def test_reviewed_catalogue_names_from_linked_recipes():
    from app.services.ingredient_normalizer import canonicalize_ingredient_name
    from app.services.owner_product_approvals import LINKED_RECIPE_PATH, ingredients_with_approvals

    document = json.loads(LINKED_RECIPE_PATH.read_text(encoding="utf-8"))
    for approval in document["approvals"]:
        name = approval["ingredient"]
        assert canonicalize_ingredient_name(name) == name and name in ingredients_with_approvals()
        # A food the recipes count in pieces (bakpotatis) is approved in pieces.
        assert approval["unit"] in ("g", "ml", "st") and approval["rationale"] and approval["products"]
        for product in approval["products"]:
            assert product["name"] and (product.get("gtin") or product.get("chain")), product
    for text, name, quantity, unit in (("2 dl kalvfond", "kalvfond", 200, "ml"), ("1 citron", "citron", 80, "g"),
                                       ("2 lime", "lime", 130, "g"), ("1 tsk farinsocker", "farinsocker", 3.5, "g"),
                                       ("1 påse taco kryddmix", "taco kryddmix", None, None),
                                       ("250 g cocktailtomater", "cocktailtomater", 250, "g")):
        line = link.parse_line(text)
        assert (line.name, line.quantity, line.unit) == (name, quantity, unit), text


def test_mat_och_baksmor_is_butter():
    line = link.parse_line("50 g mat- och baksmör")
    assert line.name == "smör" and "smör blandat med rapsolja" in line.note


def test_a_reviewed_catalogue_product_is_bought_without_picking():
    from app.config import Settings
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe import RecipeIngredient
    from app.services.personal_planner import PersonalPlanner

    from backend.tests.test_personal_planning_v2 import (
        NOW,
        prepared,
        product,
        recipe,
        request,
        state,
    )

    own = recipe(ingredients=[RecipeIngredient(name="mjölk", quantity=200, unit="ml"),
                              RecipeIngredient(name="kalvfond", quantity=180, unit="ml")])
    req = request(slots=[MealSlot(id="d", day=1, meal_type="dinner", recipe=own)],
                  meals=[MealSettings(meal_type="dinner", count=1, servings=1)])
    p = prepared(product("mjölk", 1000, "ml", 20, store="willys"),
                 product("Kalvfond", 180, "ml", 39, identity="kalvfond", store="willys"))
    result = PersonalPlanner(req, Settings(price_provider="mock", complete_recipes_enabled=True), p, state(),
                             now=NOW).create()
    assert result.optimized_basket.total == 59


@pytest.mark.parametrize(("text", "name", "ml"), [("1 tärning grönsaksbuljong", "grönsaksbuljong", 500),
                                                  ("2 kycklingbuljongtärningar", "kycklingbuljong", 1000)])
def test_a_stock_cube_is_five_decilitres_of_broth(text, name, ml):
    line = parse(text)
    assert (line.name, line.quantity, line.unit) == (name, ml, "ml")
    assert "5 dl buljong per tärning" in line.note


# ---- Lever 1-8, 2026-12-05 (docs/recipes/LINK-IMPORT.md) ----------------------

def test_stock_kinds_keep_their_name_and_plain_stock_stays_buljong():
    from app.services.ingredient_normalizer import canonicalize_ingredient_name as canonical

    for name in ("kycklingbuljong", "hönsbuljong", "grönsaksbuljong", "köttbuljong", "fiskbuljong"):
        assert canonical(name) == name
    assert canonical("chicken stock") == "kycklingbuljong"
    assert canonical("buljong") == "buljong"
    assert canonical("1 tärning buljong") == "buljong"


def test_a_stock_cube_pack_is_bought_for_chicken_stock():
    from app.config import Settings
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe import RecipeIngredient
    from app.services.personal_planner import PersonalPlanner

    from backend.tests.test_personal_planning_v2 import (
        NOW,
        prepared,
        product,
        recipe,
        request,
        state,
    )

    own = recipe(ingredients=[RecipeIngredient(name="mjölk", quantity=200, unit="ml"),
                              RecipeIngredient(name="kycklingbuljong", quantity=500, unit="ml")])
    # /personal plans with recipe_choices, where reviewed products are found by identity.
    meal = MealSettings.model_validate({"meal_type": "dinner", "count": 1, "servings": 1,
                                        "recipe_choices": {"min_ingredients": 2, "max_ingredients": 6}})
    req = request(slots=[MealSlot(id="d", day=1, meal_type="dinner", recipe=own)], meals=[meal])
    p = prepared(product("mjölk", 1000, "ml", 20, store="willys"),
                 product("Buljong Kyckling", 3000, "ml", 25, identity="kycklingbuljong", store="willys"))
    result = PersonalPlanner(req, Settings(price_provider="mock", complete_recipes_enabled=True), p, state(),
                             now=NOW).create()
    assert result.optimized_basket.total == 45


@pytest.mark.parametrize(("text", "name", "grams"), [
    ("2 cm färsk ingefära", "ingefära", 6), ("2 stjälkar selleri", "selleri", 66), ("1 ark nori", "nori", 3),
    ("1 krm nymalensvartpeppar", "svartpeppar", 0.6),
])
def test_centimetres_stalks_sheets_and_glued_words(monkeypatch, text, name, grams):
    for known in ("ingefära", "selleri", "nori"):
        monkeypatch.setitem(KNOWN, known, "g")
    line = parse(text)
    assert (line.name, line.quantity, line.unit, line.status) == (name, grams, "g", "converted")


def test_frp_is_a_package_and_a_dash_starts_a_note(monkeypatch):
    assert parse("2 frp krossade tomater").packs == 2
    monkeypatch.setitem(KNOWN, "citron", "g")
    lemon = parse("1 citron - pressad")
    assert lemon.name == "citron" and lemon.note.startswith("pressad")


def test_a_suspended_compound_is_read_as_alternatives(monkeypatch):
    monkeypatch.setitem(KNOWN, "blandfärs", "g")
    line = parse("400 g bland-, vego- eller nötfärs")
    assert (line.name, line.quantity, line.status) == ("blandfärs", 400, "matched")
    assert [c["name"] for c in line.choices] == ["blandfärs", "nötfärs"]


@pytest.mark.parametrize(("text", "name"), [
    ("2 kvistar färsk timjan", "färsk timjan"), ("2 kvistar färsk rosmarin", "färsk rosmarin"),
    ("2 dl passerade tomater", "passerade tomater"), ("50 g soltorkade tomater", "soltorkade tomater"),
])
def test_a_written_form_is_never_given_another_form(text, name):
    # Smako's timjan and rosmarin are dried, and its tomat is fresh: fresh
    # herbs and processed tomatoes keep their own name (real library).
    assert link.parse_line(text).name == name


def test_optional_lines_and_lines_for_serving():
    cheese = parse("ev. 1 dl riven ost")
    assert cheese.optional and (cheese.name, cheese.quantity, cheese.unit) == ("riven ost", 40, "g")
    basil = parse("Gärna färsk basilika till servering")
    assert basil.optional and basil.status == "no_amount"
    assert parse("Ingredienser").status == "heading"
    assert parse("Till servering:").status == "heading"


def test_staples_named_together_are_at_home():
    line = parse("salt, peppar och olivolja")
    assert line.status == "pantry" and link.PANTRY_NOTE in line.note
    # A food that is not a staple keeps the line a purchase.
    assert parse("salt och parmesan").status != "pantry"


def test_a_heading_that_repeats_the_recipe_name_is_not_an_ingredient():
    draft = link.draft_from_page(page({**RECIPE, "name": "Pasta med köttfärssås",
                                       "recipeIngredient": ["Pasta med köttfärssås", "400 g nötfärs"]}),
                                 "https://www.ica.se/recept/x/", today="2026-12-05", library_use=library_use)
    assert [line["status"] for line in draft["ingredients"]] == ["heading", "matched"]


def test_a_package_word_is_filled_from_one_package_in_the_area():
    draft = link.draft_from_page(page({**RECIPE, "recipeIngredient": ["2 burkar krossade tomater",
                                                                      "1 kruka basilika", "1 burk drakfrukt"]}),
                                 "https://www.ica.se/recept/x/", today="2026-12-05",
                                 library_use=lambda name: {"krossade tomater": ("krossade tomater", "g"),
                                                           "basilika": ("basilika", "g")}.get(name, (None, None)))
    asked = []

    def one_package(name, *, smallest):
        asked.append((name, smallest))
        return {"krossade tomater": {"quantity": 400.0, "unit": "g"},
                "basilika": {"quantity": 20.0, "unit": "g"}}.get(name)

    lines = {line["name"]: line for line in link.fill_packs(draft, one_package)["ingredients"]}
    assert (lines["krossade tomater"]["quantity"], lines["krossade tomater"]["status"]) == (800, "converted")
    assert "2 förpackningar à 400 g (den vanliga storleken)" in lines["krossade tomater"]["note"]
    assert (lines["basilika"]["quantity"], lines["basilika"]["status"]) == (20, "converted")
    assert "den minsta storleken" in lines["basilika"]["note"]
    assert ("basilika", True) in asked and ("krossade tomater", False) in asked
    assert lines["drakfrukt"]["status"] != "converted"


@pytest.mark.parametrize(("text", "name", "unit"), [
    ("100 g bacon i skivor", "bacon", "g"), ("2 dl gräddfil", "gräddfil", "ml"),
    ("1 msk dijonsenap", "dijonsenap", "g"), ("2 msk sesamolja", "sesamolja", "ml"),
    ("1 msk extra jungfruolivolja classico", "olivolja", "ml"), ("1 tsk paprikakrydda", "paprikapulver", "g"),
    ("2 dl turkisk yoghurt", "matlagningsyoghurt", "g"), ("500 g torskfilé", "torskfilé", "g"),
])
def test_reviewed_names_from_the_large_sample(text, name, unit):
    line = link.parse_line(text)
    assert (line.name, line.unit) == (name, unit) and line.status in ("matched", "converted"), line


def test_link_input_takes_a_postal_code():
    from app.api.personal import LinkInput

    assert LinkInput(url="https://www.ica.se/recept/x", postal_code="211 22").postal_code == "211 22"
    with pytest.raises(ValidationError):
        LinkInput(url="https://www.ica.se/recept/x", postal_code="Lund")


@pytest.mark.parametrize(("text", "name", "status"), [
    ("1 nypa salt", "salt", "pantry"), ("1 nypa socker", "socker", "no_amount"),
])
def test_a_pinch_is_to_taste(text, name, status):
    line = parse(text)
    assert (line.name, line.quantity, line.status) == (name, None, status)


def test_a_colour_after_a_comma_names_the_wine_but_never_another_food():
    assert parse("2 dl matlagningsvin, rött").name == "rött matlagningsvin"
    assert parse("1 dl matlagningsvin, vitt").name == "vitt matlagningsvin"
    assert parse("2 dl matlagningsvin").name == "matlagningsvin"
    assert parse("1 rödlök, röd").name == "rödlök"


@pytest.mark.parametrize(("text", "name", "grams"), [
    ("2 msk hackad färsk timjan", "färsk timjan", 6), ("1 tsk färsk rosmarin", "färsk rosmarin", 1),
    ("5 dl passerade tomater", "passerade tomater", 500), ("2 äggulor", "äggula", 36),
])
def test_fresh_herbs_passata_and_yolks_are_weighed(monkeypatch, text, name, grams):
    monkeypatch.setitem(KNOWN, "äggula", "g")
    line = parse(text)
    assert (line.name, line.quantity, line.unit, line.status) == (name, grams, "g", "converted")


def test_an_own_recipe_separates_eggs_for_a_yolk():
    from app.models.recipe import Recipe, RecipeIngredient
    from app.services.egg_preparation import component

    own = Recipe(name="Carbonara", servings=2, instructions=["Se länken."],
                 ingredients=[RecipeIngredient(name="äggula", quantity=36, unit="g")])
    assert component(own, "äggula") == "äggula"
    assert component(own.model_copy(update={"ingredients": [RecipeIngredient(name="äggula", quantity=2, unit="st")]}),
                     "äggula") is None


def test_a_coop_link_says_why_it_cannot_be_read():
    with pytest.raises(link.LinkImportError, match="Coops receptsidor"):
        link.checked_url("https://www.coop.se/recept/adasi-iransk-linssoppa/")
    with pytest.raises(link.LinkImportError) as error:
        link.checked_url("https://example.com/recept/x/")
    assert "Coop" not in str(error.value)
    assert RecipeSource(url="https://www.coop.se/recept/x/", site="Coop", retrieved_at="2026-12-05").site == "Coop"


@pytest.mark.parametrize(("text", "name", "quantity", "unit", "status"), [
    # Batch of 2026-12-06: glued preparation words, run-together capitals and cheese age.
    ("2 finhackadeschalottenlökar", "schalottenlök", 26, "g", "converted"),
    ("1 tsk färsktimjan", "färsk timjan", 1, "g", "converted"),
    ("30 g Parmigiano Reggiano 22 mån", "parmesan", 30, "g", "matched"),
    ("1 msk finrivenParmigiano Reggiano, 22 mån", "parmesan", 6, "g", "converted"),
    ("2 dl Zeta Parmigiano Reggiano D.O.P. 14 månader", "parmesan", 80, "g", "converted"),
    ("4 st Sill, inlagd", "inlagd sill", 4, "st", "unit_differs"),
    ("1 handfull bladpersilja", "bladpersilja", None, None, "needs_amount"),
    ("3 dl salta jordnötter", "saltade jordnötter", 180, "g", "converted"),
    ("65 g Färsk bladspenat", "färsk spenat", 65, "g", "matched"),
    ("400 g Körsbärstomater Konserverade", "konserverade körsbärstomater", 400, "g", "matched"),
    ("2 msk ättika, (24 %)", "ättika", 30, "ml", "matched"),
    ("140 g tärnat bacon", "tärnat bacon", 140, "g", "matched"),
    # Spoon and piece weights of the seventh batch.
    ("2 msk rostade sesamfrön", "rostade sesamfrön", 18, "g", "converted"),
    ("1 dl hackade pistagenötter", "pistagenötter", 50, "g", "converted"),
    ("1 tsk vaniljsocker", "vaniljsocker", 5, "g", "converted"),
    ("2 gröna chilifrukter", "grön chili", 14, "g", "converted"),
])
def test_names_of_the_2026_12_06_batch(monkeypatch, text, name, quantity, unit, status):
    monkeypatch.setitem(KNOWN, "parmesan", "g")
    monkeypatch.setitem(KNOWN, "grön chili", "g")
    line = parse(text)
    assert (line.name, line.quantity, line.unit, line.status) == (name, quantity, unit, status)


def test_a_cheese_age_and_a_form_after_a_comma_are_never_another_food():
    assert parse("2 tsk sill, rökt").name == "sill"  # no "rökt sill" is reviewed: the note stays
    assert "22 mån" in parse("30 g Parmigiano Reggiano 22 mån").note
    assert parse("1 gullök").name == "gul lök"


@pytest.mark.parametrize("text", ["1 tsk salt", "2 krm havssalt", "1 msk grovt salt", "10 g salt", "1 tsk flingsalt",
                                  "1/2 tsk salt och peppar", "1 tsk salt efter smak", "salt efter smak"])
def test_salt_is_at_home_whatever_the_amount(text):
    # Owner decision 2026-12-06: salt is never bought for a linked recipe.
    line = parse(text)
    assert (line.status, line.quantity, line.unit) == ("pantry", None, None)
    assert "hemma" in line.note and line.note.count("efter smak") <= 1


def test_flavoured_salt_and_other_lines_with_salt_are_bought():
    assert parse("1 tsk örtsalt").status != "pantry"
    assert parse("2 dl grädde efter smak").quantity == 200


@pytest.mark.parametrize(("text", "name", "grams"), [
    # Owner decision 2026-12-06: zest is the whole fruit, grated; one fruit's zest is counted low.
    ("zest av 1 citron", "citron", 80), ("rivet skal och saft av ½ citron", "citron", 40),
    ("juice och zest av 1 ½ citron", "citron", 120), ("1 tsk citronzest", "citron", 80),
    ("1 msk finrivet citronskal", "citron", 160), ("1 msk finrivetcitronskal", "citron", 160),
    ("2 tsk limezest", "lime", 130),
])
def test_zest_buys_the_whole_fruit(text, name, grams):
    line = parse(text)
    assert (line.name, line.quantity, line.unit, line.status) == (name, grams, "g", "converted")
    assert "i receptet" in line.note


def test_owner_decisions_of_2026_12_06_on_mince_and_tomatoes(monkeypatch):
    monkeypatch.setitem(KNOWN, "blandfärs", "g")
    assert parse("500 g köttfärs").name == "nötfärs"
    assert parse("500 g köttfärs nöt- eller blandfärs").choices[0]["name"] == "nötfärs"
    assert parse("500 g blandfärs").name == "blandfärs"
    assert parse("250 g körsbärstomater").name == "körsbärstomater"
    assert parse("2 burkar körsbärstomater (à 400 g)").name == "konserverade körsbärstomater"
    assert parse("1 msk oxfond").name == "oxfond"


def test_a_choice_in_the_recipe_is_asked_not_made(monkeypatch):
    # Owner decision 2026-12-06: "nöt- eller blandfärs" lets the person choose; the dialog asks.
    monkeypatch.setitem(KNOWN, "blandfärs", "g")
    line = parse("500 g köttfärs nöt- eller blandfärs")
    assert line.choices == [{"name": "nötfärs", "unit": "g"}, {"name": "blandfärs", "unit": "g"}]
    assert "välja" in line.note
    # One known alternative is no choice: Smako uses it and says so.
    line = parse("200 g nötfärs eller drakfärs")
    assert (line.name, line.choices) == ("nötfärs", None)
    assert parse("500 g nötfärs").choices is None


def test_wording_of_the_2026_12_06_blockers(monkeypatch):
    for known in ("persilja", "färsk timjan", "jordnötter", "lingon", "gräddfil", "grön chili"):
        monkeypatch.setitem(KNOWN, known, "g")
    # A sprig is a pack word; written as one word it is still the herb, fresh where Smako has that.
    line = parse("1 - 2 timjankvistar")
    assert (line.name, line.status, line.quantity) == ("färsk timjan", "needs_amount", None)
    assert parse("2 persiljekvistar").name == "persilja"
    assert parse("1 kvist timjan").name == "färsk timjan"
    assert parse("1/2 krukar persilja").status == "needs_amount"
    # "ev" before the upper amount; preparation words that only say how it is cut or thawed.
    line = parse("1/2 - ev 1 dl grovhackad persilja")
    assert line.name == "persilja" and "räknat med 1" in line.note
    assert parse("3 msk finstrimlad persilja").name == "persilja"
    assert parse("1 dl grovt hackade jordnötter").name == "jordnötter"
    assert parse("225 g tinade frysta lingon").name == "lingon"
    # "Eko" is the person's own organic choice, never another food.
    line = parse("3 dl Arla Ko® Eko Gräddfil")
    assert line.name == "gräddfil" and "ekologisk" in line.note
    assert parse("1 grön chilifrukt").name == "grön chili"
    assert parse("2 msk Zeta Extrajungfru Olivolja Classico").name == "olivolja"
    assert parse("250 g shiitakesvamp(ar), eller portabello").name == "shiitake"
    assert "motsvarande" not in parse("3 dl rödvin eller motsvarande mängd matlagningsvin").name
    # Things that are not food are never bought.
    for text in ("4 trägrillspett", "ca 1 1/2 dl rökflis", "steksnöre"):
        line = parse(text)
        assert (line.status, line.note) == ("not_bought", link.NOT_FOOD_NOTE), text


def test_names_of_the_sixth_reviewed_batch():
    for text, name in (("250 g pärllökar", "pärllök"), ("1½ kg fransyska", "fransyska"),
                       ("3 msk forellrom", "forellrom"), ("1 kg tjockskurna revbensspjäll", "revbensspjäll"),
                       ("1 dl skivad inlagd jalapeño", "inlagd jalapeño"), ("1 kg grytbitar av nöt", "grytbitar av nöt"),
                       ("50 g rostade mandelspån", "rostade mandelspån"), ("50 g mandelspån", "mandelspån"),
                       ("1 förp strimlade soltorkade tomater i olja (à 200 g)", "soltorkade tomater"),
                       ("ca 1 förp marinerade kronärtskockor (à ca 190 g)", "marinerade kronärtskockor"),
                       ("ca 440 g dumlekola (två påsar)", "dumlekola"), ("1 förp kyld pajdeg (à 250 g)", "pajdeg")):
        assert parse(text).name == name, text
    line = parse("200 g rökt sidfläsk eller pancetta")
    assert [choice["name"] for choice in line.choices] == ["rökt sidfläsk", "pancetta"]


def test_words_a_page_ran_together_are_split_only_around_a_known_food(monkeypatch):
    for known in ("vitlöksklyfta", "persilja", "schalottenlök", "tomat", "champinjoner", "färskost", "basilika"):
        monkeypatch.setitem(KNOWN, known, "g")
    line = parse("1 vitlöksklyftafinhackad")
    assert (line.name, line.note.split("; ")[0]) == ("vitlöksklyfta", "finhackad")
    assert parse("1 liten finhackadschalottenlök").name == "schalottenlök"
    assert parse("½ dl färsk strimladbasilika").name == "basilika"
    assert parse("1 finhackad scharlottenlök").name == "schalottenlök"
    assert parse("1 knippebladpersilja").status == "needs_amount"
    assert parse("1 stortomat").name == "tomat"
    # Seen 2026-12-16: words on both sides of the food, and the "i" of "i bitar".
    monkeypatch.setitem(KNOWN, "rödlök", "g")
    monkeypatch.setitem(KNOWN, "rädisor", "g")
    monkeypatch.setitem(KNOWN, "kokt potatis", "g")
    both = parse("1 litenrödlökfinhackad")
    assert (both.name, both.note.split("; ")[0]) == ("rödlök", "finhackad")
    assert parse("6 rädisortunt skivade").name == "rädisor"
    monkeypatch.setitem(KNOWN, "potatis", "g")
    boiled = parse("1 kg koktpotatisdelade")
    assert (boiled.name, boiled.quantity, boiled.unit) == ("kokt potatis", 1000, "g")
    assert "i bitar" in parse("5 potatisari bitar").note
    assert parse("300 g champinjonereller annan svamp").name == "champinjoner"
    # A real compound stays one word, and an unknown remainder is never split.
    assert parse("200 g färskost").name == "färskost"
    assert parse("500 g urkärnadeaprikoser").name == "urkärnadeaprikoser"


def test_what_follows_shows_where_a_run_together_word_ends(monkeypatch):
    for known in ("senap", "röd chili"):
        monkeypatch.setitem(KNOWN, known, "g")
    monkeypatch.setitem(KNOWN, "olivolja", "ml")
    oil = parse("1/2 dl olivolja classicotill stekning")
    assert (oil.name, oil.quantity, oil.note) == ("olivolja", 50, "till stekning")
    assert parse("3 msk senapt ex sötstark").name == "senap"
    assert parse("1/2 tunt skivad röd chili").name == "röd chili"


def test_a_tub_of_creme_fraiche_sold_in_ml_is_counted_in_grams():
    # Owner decision 2026-12-13: 1 ml of plain crème fraiche counts as 1 g.
    draft = {"ingredients": [vars(link.parse_line("1 burk crème fraîche"))]}
    link.fill_packs(draft, lambda name, smallest: {"quantity": 200, "unit": "ml"})
    assert [(x["quantity"], x["unit"], x["status"]) for x in draft["ingredients"]] == [(200, "g", "converted")]


def test_the_weight_of_each_piece_in_the_recipes_own_words_is_the_amount(monkeypatch):
    for known in ("halloumi", "kycklingfilé", "gurka"):
        monkeypatch.setitem(KNOWN, known, "g")
    assert (parse("1 Zeta Halloumi, à 250 g").quantity, parse("1 Zeta Halloumi, à 250 g").unit) == (250, "g")
    fillets = parse("4 kycklingfiléer (à ca 150 g)")
    assert (fillets.quantity, fillets.unit, fillets.status) == (600, "g", "matched")
    assert parse("15 centimeter gurka").name == "gurka"


def test_two_foods_of_an_own_recipe_are_bought_apart_when_that_is_cheaper():
    # Owner decision 2026-12-16: "ost" and "parmesan" share only the parmesan, and buying
    # it for both was 63 kr dearer than one of each. The same holds for plain and Greek yoghurt.
    from app.models.personal import MealSettings, MealSlot

    from backend.tests.test_personal_planning_v2 import prepared, product, recipe, request, run

    own = recipe().model_copy(update={
        "ingredients": [type(recipe().ingredients[0])(name=n, quantity=q, unit="g") for n, q in (("yoghurt", 80), ("grekisk yoghurt", 50))],
        "source": RecipeSource(url="https://www.arla.se/recept/x/", site="Arla", retrieved_at="2026-12-16")})
    wanted = request(slots=[MealSlot(id="d", day=1, meal_type="dinner", recipe=own)],
                     meals=[MealSettings(meal_type="dinner", count=1, servings=1)])
    plain, greek = "Yoghurt Naturell 3%", "Grekisk Yoghurt Naturell 10%"
    # 100 g of the Greek one is too little for both; a package of 200 g covers both and is bought once.
    for size, total, names in ((100, 40, [greek, plain]), (200, 30, [greek])):
        basket = run(prepared(product(plain, 200, "g", 10), product(greek, size, "g", 30)), wanted).optimized_basket
        assert (basket.total, sorted(i.product_name for s in basket.stores for i in s.items)) == (total, names)


def test_the_row_names_the_food_that_is_bought():
    # Owner 2026-12-06: "strimlad basilika" and "finhackad schalottenlök" are basilika and
    # schalottenlök in the shop. Words that only say how a food is cut or sized leave the name;
    # forms that are other products stay. Uses Smako's own library names.
    assert link.parse_line("1 stor skivad tomat").name == "tomat"
    assert link.parse_line("3 pressade vitlöksklyftor").name == "vitlöksklyfta"
    assert link.parse_line("1 finhackad schalottenlök").name == "schalottenlök"
    assert link.parse_line("1 dl riven ost").name == "riven ost"
    assert link.parse_line("1 burk krossade tomater").name == "krossade tomater"
    # Owner 2026-12-06: a size in a product's name and meat sold cut keep their names.
    assert link.parse_line("400 g stora vita bönor").name == "stora vita bönor"
    assert link.parse_line("300 g strimlad kyckling").name == "strimlad kyckling"


def test_a_kind_of_food_is_asked_not_guessed(monkeypatch):
    # Owner decision 2026-12-06: "färska örter", "blandad svamp" and "vitt bröd" ask which; the
    # recipe's own examples first, otherwise foods the shops sell.
    for known in ("färsk koriander", "mynta", "persilja", "dill", "basilika", "gräslök", "koriander",
                  "champinjoner", "kantareller", "grädde", "crème fraiche"):
        monkeypatch.setitem(KNOWN, known, "g")
    line = parse("100 g färska örter, t.ex ett knippe koriander, mynta el bladpersilja")
    assert [c["name"] for c in line.choices] == ["färsk koriander", "mynta", "persilja"]
    assert (line.quantity, line.unit) == (100, "g")
    assert [c["name"] for c in parse("2 dl hackade örtergärna persilja och gräslök").choices] == ["persilja", "gräslök"]
    names = [c["name"] for c in parse("250 g blandad färsk svamp").choices]
    assert names[:2] == ["champinjoner", "kantareller"] and "shiitake" in names
    breads = [c["name"] for c in parse("2 skivor vitt bröd, i mindre bitar").choices]
    assert breads == ["rostbröd", "ljust surdegsbröd", "lantbröd", "surdegsbaguette"]
    # Tabasco's green and chipotle sauces are not sold: original or habanero.
    line = parse("1 msk TABASCO® Chipotle Pepparsås")
    assert [c["name"] for c in line.choices] == ["tabasco", "tabasco habanero"] and "Chipotle" in line.note
    # An alternative after a comma is a choice too.
    assert [c["name"] for c in parse("2 dl grädde, eller crème fraiche").choices] == ["grädde", "crème fraiche"]
    assert parse("200 g champinjoner").choices is None


def test_names_of_the_seventh_reviewed_batch():
    for text, name in (("1 dl äppelcidervinäger", "äppelcidervinäger"), ("1 msk Rostade sesamfrön", "rostade sesamfrön"),
                       ("1 dl pistagenötter, skalade", "pistagenötter"), ("85 g Zeta Pecorino grovriven", "pecorino"),
                       ("1 msk vit balsamvinäger", "vit balsamvinäger"), ("1 burk inläggningssill", "inläggningssill"),
                       ("0,5 vitt surdegsbröd", "ljust surdegsbröd")):
        assert parse(text).name == name, text
    # Owner decision 2026-12-10: Pecorino Romano is pecorino.
    assert parse("60 g finriven Pecorino Romano").name == "pecorino"


@pytest.mark.parametrize(("text", "name", "status"), [
    # 2026-12-06, eighth round: spelling, brands, cheeses written with "-ost" and invisible characters.
    ("1 ½ dl Zeta Extra jungfruolivolja Classico\u2060", "olivolja", "matched"),
    ("70 g Soltorkade tomater Classico", "soltorkade tomater", "matched"),
    ("1 msk Kikkoman Ekologisk Sojasås", "sojasås", "matched"),
    ("2 msk Ljus soja", "sojasås", "matched"),
    ("150 g gruyèreost", "gruyère", "matched"),
    ("200 g Mozzarellaost", "mozzarella", "matched"),
    ("200 g philadelphiaost", "färskost", "matched"),
    ("1 dl Parmigianno Reggiano, 22 mån, riven", "parmesan", "converted"),
    ("3 dl basmatisris", "basmatiris", "converted"),
    ("1 dl Zeta matlangningsvin, vitt", "vitt matlagningsvin", "matched"),
    # 2027-01-02: Felix and Abba write their own brand first.
    ("2 msk Felix tomatpuré", "tomatpuré", "converted"),
    ("1 burk Abba Ansjovis", "ansjovis", "needs_amount"),
    ("150 g Haricot Verts", "haricots verts", "matched"),
    ("200 g Mörk Blockchoklad", "mörk choklad", "matched"),
    ("500 g Kulpotatis", "potatis kul", "matched"),
    ("1 kg mjöligpotatis", "mjölig potatis", "matched"),
    ("200 g blandad grönsallad", "sallad", "matched"),
    # Abbreviations the person fills in: "brk" is a can, "smk" and "2 delar" are amounts Smako cannot read.
    ("1 smk Rödvinsvinäger", "rödvinsvinäger", "needs_amount"),
    ("2 delar Kikkoman Ponzusås", "ponzusås", "needs_amount"),
    # Weights of the eighth round.
    ("2 dl grekisk yoghurt", "grekisk yoghurt", "converted"),
    ("1 tsk rökt paprikapulver", "rökt paprikapulver", "converted"),
])
def test_names_of_the_eighth_round(text, name, status):
    line = link.parse_line(text)
    assert (line.name, line.status) == (name, status)


def test_water_ice_and_wine_alternatives_of_the_eighth_round():
    for text in ("2-3 dl pastavatten", "1,5-2 liter kalltvatten", "1 dl is, krossad"):
        assert link.parse_line(text).status == "not_bought", text
    assert "kranvatten" in link.parse_line("1 dl is, krossad").note
    # Beer is sold in the shops (folköl), so it is not sent to Systembolaget.
    assert link.parse_line("5 dl mörk öl").status != "not_bought"
    # "rödvin eller matlagningsvin": the cooking wine of the wine's colour.
    line = link.parse_line("3 3/4 dl rödvin eller motsvarande mängd matlagningsvin")
    assert (line.name, line.quantity, line.unit) == ("rött matlagningsvin", 375, "ml")
    assert link.parse_line("1 brk kronärtskockscreme").packs == 1


def test_kinds_of_beef_roe_vinegar_and_root_vegetables_are_asked():
    line = link.parse_line("500 g strimlat nötkött t ex högrev, rostbiff eller innanlår")
    assert (line.name, line.quantity) == ("högrev", 500) and "nötkött" in line.note
    line = link.parse_line("ca 80 g rom (t ex regnbågsrom eller stenbitsrom)")
    assert [c["name"] for c in line.choices] == ["forellrom", "stenbitsrom"]
    assert [c["name"] for c in link.parse_line("½ msk vinäger").choices] == [
        "vitvinsvinäger", "rödvinsvinäger", "äppelcidervinäger"]
    line = link.parse_line("ca 800 g blandade rotfrukter (t ex rotselleri, rödbetor, palsternacka, morot och potatis)")
    assert [c["name"] for c in line.choices] == ["rotselleri", "rödbeta", "palsternacka", "morot", "potatis"]
    assert link.parse_line("4 cl ljus rom").status == "not_bought"


def _linked(recipe):
    from app.models.recipe import RecipeSource

    return recipe.model_copy(update={"source": RecipeSource(
        url="https://www.ica.se/recept/kalvfond-1/", site="ICA", retrieved_at="2026-12-06")})


def test_a_linked_recipe_is_planned_with_an_ingredient_nobody_sells():
    # Owner decision 2026-12-06: a recipe added from a link always reaches the plan. An
    # ingredient Smako finds no product for is on the shopping list with an unknown price.
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe import RecipeIngredient

    from backend.tests.test_personal_planning_v2 import prepared, product, recipe, request, run

    p = prepared(product("mjölk", 1000, "ml", 20))
    own = _linked(recipe(ingredients=[RecipeIngredient(name="mjölk", quantity=200, unit="ml"),
                                      RecipeIngredient(name="kalvfond", quantity=180, unit="ml")]))
    req = request(slots=[MealSlot(id="d", day=1, meal_type="dinner", recipe=own)],
                  meals=[MealSettings(meal_type="dinner", count=1, servings=1)])
    result = run(p, req)
    assert result.optimized_basket.total == 20
    unpriced = result.personal.checks["unpriced_ingredients"]
    assert [(u["name"], u["quantity"], u["unit"], u["recipe"]) for u in unpriced] == [
        ("kalvfond", 180, "ml", own.name)]


def test_lines_without_an_amount_are_kept_with_the_linked_recipe():
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe import Recipe, UnpricedIngredient

    from backend.tests.test_personal_planning_v2 import prepared, product, recipe, request, run

    own = _linked(recipe()).model_copy(update={"unpriced": (UnpricedIngredient(name="saffran", text="1 kuvert saffran"),)})
    assert Recipe.model_validate(own.model_dump()).unpriced[0].text == "1 kuvert saffran"
    with pytest.raises(ValueError):
        Recipe.model_validate({**recipe().model_dump(), "unpriced": [{"name": "saffran"}]})
    p = prepared(product("mjölk", 1000, "ml", 20), product("bröd", 500, "g", 25))
    req = request(slots=[MealSlot(id="d", day=1, meal_type="dinner", recipe=own)],
                  meals=[MealSettings(meal_type="dinner", count=1, servings=1)])
    result = run(p, req)
    assert result.optimized_basket.total == 45
    assert result.personal.checks["unpriced_ingredients"] == [
        {"slot_id": "d", "recipe": own.name, "name": "saffran", "text": "1 kuvert saffran", "quantity": None, "unit": None}]


def test_a_part_of_the_dish_heads_its_own_lines():
    # Köket's shape (2026-12-07): "Köttfärssås" and "Ostbechamel" are made from the lines after them.
    draft = link.draft_from_page(page({**RECIPE, "name": "Klassisk lasagne", "recipeIngredient": [
        "250 g lasagneplattor", "salt", "Köttfärssås", "1 gul lök, finhackad", "500 g nötfärs",
        "Ostbechamel", "50 g smör", "8 dl mjölk", "Parmesan"]}),
        "https://www.koket.se/x", today="2026-12-07", library_use=library_use)
    status = {line["text"]: line["status"] for line in draft["ingredients"]}
    assert status["Köttfärssås"] == status["Ostbechamel"] == "heading"
    # A last line without an amount is still a food to buy.
    assert status["Parmesan"] == "no_amount"
    # A page that writes every line with a capital letter has no such headings.
    capital = link.draft_from_page(page({**RECIPE, "recipeIngredient": ["Salt", "Parmesan", "50 g smör", "Mjölk",
                                                                        "8 dl mjölk"]}),
                                   "https://www.ica.se/x", today="2026-12-07", library_use=library_use)
    assert "heading" not in {line["status"] for line in capital["ingredients"]}


@pytest.mark.parametrize("text", ["vitpeppar, nymalen", "vitpeppar", "peppar"])
def test_pepper_without_an_amount_is_at_home(monkeypatch, text):
    monkeypatch.setitem(KNOWN, "vitpeppar", "g")
    monkeypatch.setitem(KNOWN, "peppar", "g")
    line = parse(text)
    assert (line.status, line.quantity) == ("pantry", None)


@pytest.mark.parametrize("text", ["muskot, finriven", "1 lagerblad", "3 lagerblad"])
def test_a_spice_without_an_amount_is_one_small_package(monkeypatch, text):
    monkeypatch.setitem(KNOWN, "muskot", "g")
    monkeypatch.setitem(KNOWN, "lagerblad", "g")
    line = parse(text)
    assert (line.status, line.quantity, line.packs, line.recipe_unit) == ("needs_amount", None, 1.0, "g")
    draft = link.draft_from_page(page({**RECIPE, "recipeIngredient": [text]}), "https://www.koket.se/x",
                                 today="2026-12-07", library_use=library_use)
    asked = []

    def one_package(name, *, smallest):
        asked.append((name, smallest))
        return {"quantity": 10.0, "unit": "g"}

    (filled,) = link.fill_packs(draft, one_package)["ingredients"]
    assert (filled["quantity"], filled["status"]) == (10, "converted")
    assert "den minsta storleken" in filled["note"] and asked[0][1] is True
    # A spice with an amount keeps it.
    assert parse("1 tsk muskot").packs is None


@pytest.mark.parametrize(("text", "grams", "said"), [
    ("2 selleristjälkar, finhackad", 66, "2 stjälkar"), ("1 selleristjälk", 33, "1 stjälk"),
    ("2 st selleristjälkar", 66, "2 stjälkar"),
])
def test_a_stalk_word_glued_to_the_food_is_counted_in_stalks(monkeypatch, text, grams, said):
    monkeypatch.setitem(KNOWN, "selleri", "g")
    line = parse(text)
    assert (line.name, line.quantity, line.unit, line.status) == ("selleri", grams, "g", "converted")
    assert said in line.note
    # A food Smako does not know is never split off by a guess.
    assert parse("2 rabarberstjälkar").status == "unknown"


@pytest.mark.parametrize(("text", "unit"), [("balsamvinäger", "ml"), ("japansk soja", "ml"), ("senap", "g")])
def test_a_long_keeping_condiment_without_an_amount_is_one_small_package(monkeypatch, text, unit):
    # Owner decision 2026-12-08: as a dried spice, never a guessed amount.
    for known, recipe_unit in (("balsamvinäger", "ml"), ("sojasås", "ml"), ("senap", "g")):
        monkeypatch.setitem(KNOWN, known, recipe_unit)
    line = parse(text)
    assert (line.status, line.quantity, line.packs, line.recipe_unit) == ("needs_amount", None, 1.0, unit)
    assert link.CONDIMENT_NOTE in line.note
    draft = link.draft_from_page(page({**RECIPE, "recipeIngredient": [text]}), "https://www.koket.se/x",
                                 today="2026-12-08", library_use=library_use)
    asked = []

    def one_package(name, *, smallest):
        asked.append(smallest)
        return {"quantity": 250.0, "unit": unit}

    (filled,) = link.fill_packs(draft, one_package)["ingredients"]
    assert (filled["quantity"], filled["status"], asked) == (250, "converted", [True])
    assert "den minsta storleken" in filled["note"]


def test_a_condiment_with_an_amount_keeps_it_and_other_foods_still_ask(monkeypatch):
    monkeypatch.setitem(KNOWN, "balsamvinäger", "ml")
    monkeypatch.setitem(KNOWN, "ketchup", "g")
    assert (parse("1 msk balsamvinäger").quantity, parse("1 msk balsamvinäger").packs) == (15, None)
    assert parse("ketchup").status == "no_amount"


def test_the_condiments_are_smako_names():
    from app.services.ingredient_normalizer import canonicalize_ingredient_name
    from app.services.staples import DRIED_SPICES, LONG_KEEPING_CONDIMENTS

    assert all(canonicalize_ingredient_name(name) == name for name in LONG_KEEPING_CONDIMENTS)
    assert not LONG_KEEPING_CONDIMENTS & DRIED_SPICES


def test_an_own_recipe_row_borrows_the_library_identity_for_its_name():
    # Owner decision 2026-12-08: "muskot" in a person's recipe finds the products
    # reviewed for Smako's recipes with muskot (intake links, "Muskotnöt Malen").
    from app.config import Settings
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe import RecipeIngredient
    from app.services.pantry_usage import library_identity
    from app.services.personal_planner import PersonalPlanner

    from backend.tests.test_personal_planning_v2 import (
        NOW,
        prepared,
        product,
        recipe,
        request,
        state,
    )

    form, requirements = library_identity("muskot")
    assert form == "dry" and requirements and all(r.startswith("pack:intake_all_") for r in requirements)
    assert library_identity("drakfruktssås") is None
    own = recipe(ingredients=[RecipeIngredient(name="muskot", quantity=1, unit="g"),
                              RecipeIngredient(name="parmesan", quantity=40, unit="g",
                                               product_keys=("a" * 32,)),
                              RecipeIngredient(name="mjölk", quantity=200, unit="ml")])
    # A linked recipe: what no shop in the fixture sells is left unpriced, not refused.
    own = own.model_copy(update={"source": RecipeSource(url="https://www.koket.se/x", site="Köket",
                                                        retrieved_at="2026-12-08")})
    meal = MealSettings.model_validate({"meal_type": "dinner", "count": 1, "servings": 1,
                                        "recipe_choices": {"min_ingredients": 2, "max_ingredients": 6}})
    slots = [MealSlot(id="d", day=1, meal_type="dinner", recipe=own)]
    planner = PersonalPlanner(request(slots=slots, meals=[meal]),
                              Settings(price_provider="mock", complete_recipes_enabled=True),
                              prepared(product("mjölk", 1000, "ml", 20)), state(), now=NOW)
    from app.services.personal_planner import _library_identity

    # The saved row is unchanged, so nutrition and quantity rules stay as they were.
    cleaned = {i.name: i for i in planner.clean_recipe(own, planner.meals["dinner"]).ingredients}
    assert (cleaned["muskot"].form, cleaned["muskot"].product_requirements) == (None, None)
    # Products are found and identified with the library's identity.
    assert _library_identity(own, "muskot") == (form, requirements)
    # A row with a picked product keeps exactly that, and a library recipe has its own.
    assert _library_identity(own, "parmesan") is None
    assert _library_identity(own.model_copy(update={"design": object()}), "muskot") is None


def test_the_resolution_cache_keeps_recipes_with_different_identities_apart():
    from app.config import Settings
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe import RecipeIngredient
    from app.services.personal_planner import PersonalPlanner

    from backend.tests.test_personal_planning_v2 import (
        NOW,
        prepared,
        product,
        recipe,
        request,
        state,
    )

    meal = MealSettings.model_validate({"meal_type": "dinner", "count": 1, "servings": 1,
                                        "recipe_choices": {"min_ingredients": 1, "max_ingredients": 6}})
    plain = recipe(ingredients=[RecipeIngredient(name="mjölk", quantity=200, unit="ml")])
    planner = PersonalPlanner(request(slots=[MealSlot(id="d", day=1, meal_type="dinner", recipe=plain)], meals=[meal]),
                              Settings(price_provider="mock", complete_recipes_enabled=True),
                              prepared(product("mjölk", 1000, "ml", 20)), state(), now=NOW)
    plain = recipe(ingredients=[RecipeIngredient(name="muskot", quantity=1, unit="g")])
    lent = recipe(ingredients=[RecipeIngredient(name="muskot", quantity=1, unit="g", form="dry",
                                                product_requirements=("pack:intake_all_33f4eb9d910f",))])
    for own in (plain, lent):
        try:
            planner.resolve("muskot", 1, "g", profile=planner._merged_profile(planner.meals["dinner"]), recipe=own)
        except ValueError:
            pass
    assert len({key for key in [*planner.lookup_cache, *planner.lookup_failures] if key[0] == "muskot"}) == 2


def _own_butter_planner(*products, row="smör", quantity=50):
    from app.config import Settings
    from app.models.personal import MealSettings, MealSlot
    from app.models.recipe import RecipeIngredient
    from app.services.personal_planner import PersonalPlanner

    from backend.tests.test_personal_planning_v2 import NOW, prepared, recipe, request, state

    own = recipe(ingredients=[RecipeIngredient(name=row, quantity=quantity, unit="g"),
                              RecipeIngredient(name="mjölk", quantity=200, unit="ml")])
    own = own.model_copy(update={"source": RecipeSource(url="https://www.koket.se/x", site="Köket",
                                                        retrieved_at="2026-12-09")})
    meal = MealSettings.model_validate({"meal_type": "dinner", "count": 1, "servings": 1,
                                        "recipe_choices": {"min_ingredients": 2, "max_ingredients": 6}})
    planner = PersonalPlanner(request(slots=[MealSlot(id="d", day=1, meal_type="dinner", recipe=own)], meals=[meal]),
                              Settings(price_provider="mock", complete_recipes_enabled=True),
                              prepared(*products), state(), now=NOW)
    return planner, own


def test_an_own_recipe_drops_flavoured_snacks_when_the_food_itself_is_sold():
    # Owner request 2026-12-09: "smör" in a linked lasagne was bought as
    # "Majskakor Smör & havssalt". A snack is dropped when plain butter is sold.
    from app.services.pantry_usage import library_form

    from backend.tests.test_personal_planning_v2 import product

    assert library_form("smör") == "as_sold"
    planner, own = _own_butter_planner(product("Smör Normalsaltat", 500, "g", 60),
                                       product("Majskakor Smör & havssalt", 120, "g", 17))
    found = planner.resolve("smör", 50, "g", profile=planner._merged_profile(planner.meals["dinner"]),
                            organic_animals=False, recipe=own)
    assert {candidate.product_id for _i, candidate in found} == {"Smör Normalsaltat"}


def test_a_shopping_list_row_drops_flavoured_snacks_when_the_food_itself_is_sold():
    # Beta 2026-12-11: a lasagne's ingredients put in the shopping list bought
    # "smör" at Hemköp as "Smör Havssalt Majskakor".
    from backend.tests.test_personal_planning_v2 import product

    planner, _own = _own_butter_planner(product("Smör Normalsaltat 80%", 500, "g", 60),
                                        product("Smör Havssalt Majskakor", 120, "g", 17))
    found = planner.resolve("smör", 50, "g", profile=planner._merged_profile(planner.meals["dinner"]),
                            organic_animals=False)
    assert {candidate.product_id for _i, candidate in found} == {"Smör Normalsaltat 80%"}


def test_snack_words_include_plural_forms():
    # Beta 2026-12-10, plan in Lund: "smör" in the linked lasagne was bought as
    # "Baguetter Örtsmör 2-pack" (frozen garlic bread). The test catalogue does
    # not match that name to smör, so the word list itself is checked here.
    from app.services.personal_planner import _SNACK

    for snack in ("Baguetter Örtsmör 2-pack", "Baguette Ost&Skinka", "Majskakor Smör & havssalt",
                  "Smörgåsar Ost", "Sandwiches Kyckling", "Havssalt Snack"):
        assert _SNACK.search(snack.casefold()), snack
    for food in ("Smör Normalsaltat", "Lasagneplattor Färsk Pasta", "Vällagrad Ost 28%", "Rosmarin Påse",
                 "Kakao", "Grädde 40%"):
        assert not _SNACK.search(food.casefold()), food


def test_an_own_recipes_aged_cheese_is_the_librarys_hard_cheese():
    # Owner decision 2026-12-10: "vällagrad ost" in the linked lasagne was
    # planned as "ost" and bought as Mozzarella. An aged cheese (vällagrad,
    # lagrad, hårdost) keeps only what the library's own list for "ost" accepts.
    from types import SimpleNamespace

    from backend.tests.test_personal_planning_v2 import product

    stopped = []
    for row, kept in (("vällagrad ost", ["Prästost Lagrad 31%"]),
                      ("hårdost", ["Prästost Lagrad 31%"]),
                      ("ost", ["Mozzarella", "Prästost Lagrad 31%"])):
        cheeses = [product(name, size, "g", price).model_copy(update={"category": "Mejeri & Ost > Ost"})
                   for name, size, price in (("Mozzarella", 125, 10), ("Prästost Lagrad 31%", 500, 50))]
        planner, own = _own_butter_planner(*cheeses, row=row, quantity=80)
        candidates = [(i, SimpleNamespace(product_role=None)) for i in range(len(planner.prepared.universe.products))]
        found = planner._library_whole_identity(own, "ost", None, candidates,
                                                lambda i, *a, row=row: stopped.append((row, i, a[-1])))
        assert sorted(planner.prepared.universe.products[i].name for i, _c in found) == kept, row
    assert {reason for _row, _i, reason in stopped} == {"own recipe: an aged cheese is the library's hard cheese"}


def test_an_own_recipe_does_not_buy_a_blend_substitute_or_ready_meal():
    # Owner request 2026-12-10 (Marry me chicken in Lund): smör was bought as
    # "Havssalt med Smör 70%", vispgrädde as "Imat Matlagningsgrädde 13%" and
    # kycklingfilé as "Kyckling Jacob Fryst/1 Port".
    from types import SimpleNamespace

    from backend.tests.test_personal_planning_v2 import product

    stopped = []
    for row, canonical, names, kept in (
            ("smör", "smör", ["Havssalt med Smör 70%", "Normalsaltat Smör & Rapsolja 70% Ekologisk",
                              "Smör Normalsaltat 82%"], ["Smör Normalsaltat 82%"]),
            ("grädde", "grädde", ["Imat Matlagningsgrädde 13%", "Cooking Soya Matlagningsgrädde 14%",
                                      "Vispgrädde 36%"], ["Vispgrädde 36%"]),
            ("havregrädde", "havregrädde", ["Imat Matlagningsgrädde 13%|Mejeri > Havre- & sojaprodukter",
                                            "Vispgrädde 36%|Mejeri > Grädde"],
             ["Imat Matlagningsgrädde 13%", "Vispgrädde 36%"]),
            ("kyckling", "kyckling", ["Kyckling Jacob Fryst/1 Port", "Kyckling Bröstfilé"], ["Kyckling Bröstfilé"]),
            # Crisps and cold cuts are known by the store's shelf.
            ("smör", "smör", ["Brynt Smör Ramslök|Snacks > Chips", "Smör Osaltat 82%"], ["Smör Osaltat 82%"]),
            ("kyckling", "kyckling", ["Mortadella Nöt Kyckling Skivad|Chark > Pålägg",
                                      "Sötpotatis Kyckling Linser Från 1 År|Barn > Barnmat", "Kyckling Bröstfilé"],
             ["Kyckling Bröstfilé"]),
            ("pasta", "pasta", ["Penne Rosse Piccanti Fryst/1 Port", "Penne"], ["Penne"]),
            ("bacon", "bacon", ["Ost&bacon Grillkorv", "Bacon Skivat"], ["Bacon Skivat"]),
            ("olivolja", "olivolja", ["Olivolja Vit Tryffel", "Olivolja Extra Virgin"], ["Olivolja Extra Virgin"])):
        made = [product(n.split("|")[0], 500, "g", 50) for n in names]
        made = [p.model_copy(update={"canonical_name": canonical, **({"category": n.split("|")[1]} if "|" in n else {})})
                for p, n in zip(made, names, strict=True)]
        planner, own = _own_butter_planner(*made, row=row, quantity=100)
        candidates = [(i, SimpleNamespace(product_role=None)) for i in range(len(planner.prepared.universe.products))]
        found = planner._library_whole_identity(own, canonical, None, candidates,
                                                lambda i, *a, row=row: stopped.append((row, i, a[-1])))
        assert sorted(planner.prepared.universe.products[i].name for i, _c in found) == sorted(kept), row
    assert {reason for _row, _i, reason in stopped} == {
        "own recipe: a butter blend is not butter", "own recipe: a plant-based product is not this dairy food",
        "own recipe: a ready meal or pet food is not this food", "own recipe: a snack or biscuit is not this food",
        "own recipe: raw meat or fish is the library's raw food", "own recipe: a sausage is not this food",
        "own recipe: a flavoured oil is not this oil"}


def test_what_somebody_else_wrote_never_decides_the_product(monkeypatch):
    # 2027-01-02: products were remembered by the name "grädde" alone, so a recipe
    # with vispgrädde got cooking cream when one with matlagningsgrädde came first.
    from backend.tests.test_personal_planning_v2 import product

    cream = product("Vispgrädde 36%", 500, "ml", 20).model_copy(update={"canonical_name": "grädde", "category": "Mejeri > Grädde"})
    planners = {row: _own_butter_planner(cream, row=row, quantity=300) for row in ("matlagningsgrädde", "vispgrädde")}
    planner, judged = planners["vispgrädde"][0], []  # One planner for both: what it remembers is shared like this.
    monkeypatch.setattr(planner, "_library_whole_identity",
                        lambda recipe, _c, _l, candidates, _n: judged.append(recipe.ingredients[0].name) or candidates)
    for _again in range(2):
        for _planner, own in planners.values():
            planner.resolve("grädde", 300, "ml", recipe=own, profile=planner._merged_profile(planner.meals["dinner"]))
    assert judged == ["matlagningsgrädde", "vispgrädde"]


def test_an_own_recipes_chicken_fillet_is_the_librarys_chicken_breast():
    from types import SimpleNamespace

    from app.services.personal_planner import _library_identity

    def own(name):
        return SimpleNamespace(design=None, ingredients=[SimpleNamespace(
            name=name, form=None, product_requirements=(), product_keys=())])

    assert _library_identity(own("kycklingfilé"), "kyckling") == ("raw_edible", ("pack:chicken_breast",))
    assert _library_identity(own("kycklingbröst"), "kyckling") == ("raw_edible", ("pack:chicken_breast",))
    assert _library_identity(own("kycklinglårfilé"), "kyckling") == ("raw_edible", ("pack:chicken_thigh",))
    assert _library_identity(own("kyckling"), "kyckling") is None


def test_an_own_recipe_keeps_the_food_in_another_form_when_nothing_else_is_sold():
    # A product that is the food but not the library's form is kept when no
    # other is sold: the person sees what the name finds rather than an
    # unpriced row. Smako's rosmarin is dried; a fresh pot is the only one here.
    from backend.tests.test_personal_planning_v2 import product

    planner, own = _own_butter_planner(product("Rosmarin Klass 1", 15, "g", 14), row="rosmarin", quantity=1)
    found = planner.resolve("rosmarin", 1, "g", profile=planner._merged_profile(planner.meals["dinner"]),
                            organic_animals=False, recipe=own)
    assert [candidate.product_id for _i, candidate in found] == ["Rosmarin Klass 1"]


def test_an_own_recipe_never_buys_a_product_that_is_not_the_food():
    # Survey of own-recipe rows in Malmö, 2026-12-13: "ingefära" was offered
    # "Tofu Marinerad Sojasås & ingefära", "riven ost" coffee ("Bryggkaffe
    # Mellanrost"), "mjölk" a hand soap and "bacon" only sausages with bacon.
    # Such a product is dropped even when nothing else is sold; the row is
    # then left for the person to fill in.
    import pytest
    from app.services.personal_policy import PolicyConflict

    from backend.tests.test_personal_planning_v2 import product

    for row, names in (("smör", ["Majskakor Smör & havssalt"]),
                       ("ingefära", ["Tofu Marinerad Sojasås & ingefära|Kylt > Tofu"]),
                       ("ost", ["Bryggkaffe Mellanrost|Skafferi > Kaffe > Bryggkaffe"]),
                       ("mjölk", ["Handtvål Mjölk & honung|Hem > Tvål"]),
                       ("bacon", ["Grillkorv Bacon och Ost|Kött > Korv"])):
        made = [product(n.split("|")[0], 500, "g", 30).model_copy(
                    update={"category": n.split("|")[1]} if "|" in n else {}) for n in names]
        planner, own = _own_butter_planner(*made, row=row, quantity=50)
        with pytest.raises(PolicyConflict):
            planner.resolve(row, 50, "g", profile=planner._merged_profile(planner.meals["dinner"]),
                            organic_animals=False, recipe=own)
    # The food itself still passes, by its name or by the store's category.
    from types import SimpleNamespace

    for row, name in (("ingefära", "Ingefära Klass 1|Frukt & Grönt > Grönsaker"),
                      ("ost", "Gouda 28%|Mejeri & Ost > Ost > Hårdost")):
        made = product(name.split("|")[0], 500, "g", 30).model_copy(update={"category": name.split("|")[1]})
        planner, own = _own_butter_planner(made, row=row, quantity=50)
        found = planner._library_whole_identity(own, row, None, [(0, SimpleNamespace(product_role=None))],
                                                lambda *a: None)
        assert [i for i, _c in found] == [0], row


def test_an_own_recipe_buys_dried_rosemary_as_the_library_does():
    # Smako's rosmarin is dried (the link sheet says so); a fresh pot is bought
    # only when no shop sells the dried herb.
    from app.services.pantry_usage import library_form

    from backend.tests.test_personal_planning_v2 import product

    assert library_form("rosmarin") == "dry"
    planner, own = _own_butter_planner(product("Rosmarin Klass 1", 15, "g", 14), product("Rosmarin Burk", 20, "g", 18),
                                       row="rosmarin", quantity=1)
    found = planner.resolve("rosmarin", 1, "g", profile=planner._merged_profile(planner.meals["dinner"]),
                            organic_animals=False, recipe=own)
    assert {candidate.product_id for _i, candidate in found} == {"Rosmarin Burk"}


def test_owner_reviewed_names_of_2026_12_10():
    # Owner decision 2026-12-10: the same food under another name.
    for text, name in (("100 g rött äpple", "äpple"), ("300 g knippmorötter", "morot"),
                       ("ca 800 g hela konserverade tomater", "hela tomat"), ("3 msk rostad sesamolja", "sesamolja"),
                       ("60 g finriven Pecorino Romano", "pecorino"), ("1 msk Zeta Kapris Små", "kapris"),
                       ("800 g Delikatesspotatis", "potatis"), ("1 knippe färsk kruspersilja", "persilja")):
        line = link.parse_line(text)
        assert line.name == name, text
        assert line.status in ("matched", "converted", "needs_amount"), text
        assert "Ägarbeslut 2026-12-10" in line.note, text
    # Grainy Dijon is another mustard: no alias.
    assert "grovkornig dijonsenap" not in link.name_aliases()


def test_a_red_onion_is_counted_as_a_yellow_onion():
    # Owner decision 2026-12-10: no published piece weight for a red onion.
    line = link.parse_line("1/2 rödlök")
    assert (line.name, line.quantity, line.unit, line.status) == ("rödlök", 80, "g", "converted")
    assert "räknat som en gul lök (160 g)" in line.note
    assert link.parse_line("2 msk rödlök").status == "unit_differs"  # no volume weight is borrowed


def test_one_piece_of_a_fresh_herb_is_one_smallest_package():
    # Owner decision 2026-12-10: "1 st koriander" is a bunch or pot, like "1 kruka".
    from dataclasses import asdict

    seen = []
    line = asdict(link.parse_line("0.5 st Koriander"))
    assert (line["status"], line["packs"]) == ("needs_amount", 0.5)
    link.fill_packs({"ingredients": [line]}, lambda name, smallest: seen.append(smallest) or {"quantity": 30, "unit": "g"})
    assert seen == [True] and (line["quantity"], line["unit"], line["status"]) == (15, "g", "converted")
    # A bare count is sprigs or leaves, not packages.
    assert link.parse_line("10 smådillvippor").status == "unit_differs"


@pytest.mark.parametrize(("query", "name", "expected"), [
    ("ingefära", "Ingefära Ekologisk", True),
    ("kapris", "Kapris Små", True),
    ("vitlök", "Vitlök Finhackad", True),
    ("riven ost", "Riven Ost Mozzarella", True),
    ("vitlök", "Tomatpuré Vitlök", False),
    ("vitlök", "Vitlök & Örter Färskost", False),
    ("skinka", "Lyckans Ost Skinka Mjukost", False),
    ("mjölk", "Handtvål Mjölk & honung", False),
])
def test_a_product_named_first_for_the_food_is_the_food(query, name, expected):
    from types import SimpleNamespace

    from app.services.generic_items import _goods_words
    from app.services.personal_planner import _named_first

    assert _named_first(_goods_words(query), SimpleNamespace(name=name, brand=None)) is expected


@pytest.mark.parametrize(("text", "name", "grams"), [
    # Owner decision 2026-12-16: weights from USDA, a package or the owner.
    ("1 dl ströbröd", "ströbröd", 46), ("2 avokado", "avokado", 402), ("2 tsk curry", "curry", 4.1),
    ("2 kycklingfiléer", "kycklingfilé", 300), ("2 bakpotatisar", "bakpotatis", 750), ("1 tsk chilipeppar", "chilipulver", 3),
    ("4 pitabröd", "pitabröd", 300), ("1 dl torkade röda linser", "röda linser", 85), ("1 dl panko", "panko", 25), ("4 port potatis", "potatis", 680),
])
def test_approved_weights_and_foods_20261216(text, name, grams):
    line = link.parse_line(text)
    assert (line.name, line.quantity, line.unit, line.status) == (name, grams, "g", "converted")


def test_a_weight_belongs_to_its_own_kind():
    assert link.parse_line("1 kyckling").status == "unit_differs"  # Not the weight of a fillet.
    assert link.parse_line("2 dl kokta linser").status == "unit_differs"  # Not the weight of dry lentils.
    assert link.parse_line("1 chilipeppar").status == "unknown"  # The fruit, not the spice.


def test_pasta_shapes_shrimps_and_a_baguette():
    assert link.parse_line("400 g tagliatelle").name == "pasta"
    assert link.parse_line("500 g räkor med skal").name == "räkor med skal"  # Sold as such; never peeled ones.
    assert link.parse_line("500 g handskalade räkor").name == "räkor"
    line = link.parse_line("1 baguette")
    assert (line.name, line.status, line.packs) == ("baguette", "needs_amount", 1)


def test_an_own_recipe_that_says_vispgradde_buys_whipping_cream():
    # Owner decision 2026-12-19: Arla's recipe wrote vispgrädde and the list
    # bought "Matlagningsgrädde 10%". A row that says vispgrädde keeps its name,
    # is grädde for every other purpose, and buys whipping cream only, even when
    # no whipping cream is sold. Plain grädde may still be cooking cream.
    from types import SimpleNamespace

    from app.services.ingredient_normalizer import canonicalize_ingredient_name

    from backend.tests.test_personal_planning_v2 import product

    line = link.parse_line("3 dl vispgrädde")
    assert (line.name, line.quantity, line.unit) == ("vispgrädde", 300, "ml")
    assert canonicalize_ingredient_name("vispgrädde") == "grädde"

    def found(row, *names):
        stopped = []
        made = [product(n, 500, "ml", 30).model_copy(update={"canonical_name": "grädde", "category": "Mejeri > Grädde"})
                for n in names]
        planner, own = _own_butter_planner(*made, row=row, quantity=100)
        candidates = [(i, SimpleNamespace(product_role=None)) for i in range(len(made))]
        kept = planner._library_whole_identity(own, "grädde", None, candidates,
                                               lambda i, *a: stopped.append(a[-1]))
        return sorted(planner.prepared.universe.products[i].name for i, _c in kept), set(stopped)

    assert found("vispgrädde", "Matlagningsgrädde 10%", "Vispgrädde 36%", "Grädde Laktosfri 36%") == (
        ["Grädde Laktosfri 36%", "Vispgrädde 36%"], {"own recipe: the recipe asks for whipping cream"})
    assert found("vispgrädde", "Matlagningsgrädde 10%", "Mellangrädde 27%")[0] == []
    assert found("grädde", "Matlagningsgrädde 10%", "Vispgrädde 36%")[0] == ["Matlagningsgrädde 10%", "Vispgrädde 36%"]


def test_an_item_sold_in_several_shops_is_judged_once(monkeypatch):
    from app.services import generic_items, product_matcher

    from backend.tests.test_personal_planning_v2 import product

    made = [product("Smör Normalsaltat 82%", 500, "g", 50 + n, identity=f"smör-{store}", store=store).model_copy(
        update={"canonical_name": "smör", "category": "Mejeri > Smör"}) for n, store in enumerate(("coop", "ica"))]
    planner, own = _own_butter_planner(*made)
    judged, evaluate, reason = [], product_matcher.evaluate_product_semantics, generic_items.GenericItemIndex.reason
    monkeypatch.setattr(product_matcher, "evaluate_product_semantics",
                        lambda name, item: judged.append("food") or evaluate(name, item))
    monkeypatch.setattr(generic_items.GenericItemIndex, "reason",
                        lambda index, query, i: judged.append("name") or reason(index, query, i))
    found = planner.resolve("smör", 50, "g", recipe=own, profile=planner._merged_profile(planner.meals["dinner"]))
    assert {c.store_id for _i, c in found} == {"coop", "ica"}
    assert len(judged) == len(set(judged)) > 0
