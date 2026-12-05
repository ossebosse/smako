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
         "smör": "g", "vitlök": "g", "potatis": "g", "ägg": "g", "riven ost": "g", "rapsolja": "ml"}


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
    ("2 gula lökar", "gul lök", 2, "st", "unit_differs"),
    ("3 ägg", "ägg", 3, "st", "unit_differs"),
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


@pytest.mark.parametrize("text", ["2 klyftor vitlök", "1 kruka basilika", "1 paket pasta", "4 portioner ris"])
def test_pack_and_piece_words_without_weight_are_never_guessed(text):
    line = parse(text)
    assert line.status == "needs_amount"
    assert line.quantity is None and line.unit is None


def test_lines_without_an_amount_and_headings():
    assert parse("Salt och peppar").status == "no_amount"
    oil = parse("olja till stekning")
    assert (oil.status, oil.name, oil.note) == ("no_amount", "olja", "till stekning")
    assert parse("Sås:").status == "heading"
    assert parse("TILL SERVERING").status == "heading"


def test_draft_reads_name_portions_lines_and_links_to_the_method():
    draft = link.draft_from_page(page(RECIPE), "https://www.ica.se/recept/kottfarssas-123/",
                                 today="2026-12-04", library_use=library_use)
    assert draft["name"] == "Köttfärssås & pasta"
    assert draft["servings"] == 4
    assert draft["source"] == {"url": "https://www.ica.se/recept/kottfarssas-123/", "site": "ICA",
                               "retrieved_at": "2026-12-04"}
    assert draft["instructions"] == ["Tillagningen finns i originalreceptet på ICA."]
    # The cooking method on the page is never copied into the draft.
    assert "färsen" not in json.dumps(draft, ensure_ascii=False)
    assert "Hacka" not in json.dumps(draft, ensure_ascii=False)
    assert draft["lines"] == 8 and draft["prefilled"] == 6
    assert draft["counts"] == {"matched": 4, "unit_differs": 1, "needs_amount": 1, "no_amount": 1,
                               "heading": 1, "unknown": 1}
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
    assert (pepper.status, pepper.name) == ("no_amount", "svartpeppar")
    assert parse("4 port ris").status == "needs_amount"
    flour = parse("ca 15 dl vetemjöl, 900 g")
    assert (flour.quantity, flour.unit, flour.status) == (900, "g", "matched")
    assert "receptets vikt" in flour.note
    # Without a stated weight a volume stays a volume: no density conversion.
    assert (parse("15 dl vetemjöl").unit, parse("15 dl vetemjöl").status) == ("ml", "unit_differs")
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
    assert parse("1 tsk nymalen svartpeppar").name == "nymalen svartpeppar"


def test_own_dinner_with_meal_choices_is_refused_clearly_not_crashed():
    # /personal plans in library mode send recipe_choices. A person's own dinner
    # has no authored design, so those choices cannot be checked: refused with
    # a message (owner decision pending), never an AttributeError.
    from app.config import Settings
    from app.models.personal import MealSettings, MealSlot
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

    meal = MealSettings.model_validate({"meal_type": "dinner", "count": 1, "servings": 1,
                                        "recipe_choices": {"min_ingredients": 1, "max_ingredients": 40}})
    req = request(slots=[MealSlot(id="d", day=1, meal_type="dinner", recipe=recipe())], meals=[meal])
    planner = PersonalPlanner(req, Settings(price_provider="mock", complete_recipes_enabled=True),
                              prepared(product("mjölk", 1000, "ml", 20), product("bröd", 500, "g", 25)),
                              state(), now=NOW)
    with pytest.raises(PolicyConflict) as refused:
        planner.create()
    assert refused.value.code == "RECIPE_CHOICES_CONFLICT"
