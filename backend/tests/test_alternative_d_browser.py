"""Alternativ D (owner request 2026-12-25): one slot per meal, filled from the map, a link or
suggestions, on Alternativ C's ground. Set SMAKO_UI_SHOTS to a directory to keep screenshots."""
import copy
import json
import os
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, unquote

import pytest
from playwright.sync_api import expect, sync_playwright
from tests.test_alternative_c_browser import WeekFake
from tests.test_trial_interfaces_browser import STATIC, Server


class SlotFake(WeekFake):
    """The plan holds the slots the page sends, and a library recipe has the name in its ID."""

    offers_only = False

    def plan(self, request, revision=1):
        plan = super().plan(request, revision)
        sent = (request or {}).get("personal", {}).get("slots")
        if sent:
            plan["plan"]["personal"]["slots"] = copy.deepcopy(sent)
            plan["plan"]["personal"]["needs"] = [{"key": "nötfärs", "sources": [sent[0]["id"]]}]
        plan["plan_id"] = f"plan-{sum(c[1] == 'plans' for c in self.calls)}"
        return plan

    def answer(self, method, path, query, body):
        status, data = super().answer(method, path, query, body)
        if path.startswith("recipe-library/"):
            data["recipe"]["name"] = unquote(path.split("/", 1)[1]).split(":")[0].capitalize()
        if path == "store-map":
            for shop in data["stores"]:
                shop["offers_only"] = self.offers_only
        if path == "store-map/store":
            for offer in data["offers"] + data["others"]:
                offer["store_id"] = body["store_id"]
        return status, data


@pytest.fixture
def d():
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            self.path = re.sub(r"^/ui/([a-d]).*", r"/next/\1.html", self.path).replace("/static/", "/")
            return super().do_GET()

    server = Server(("127.0.0.1", 0), partial(Handler, directory=str(STATIC)))
    Thread(target=server.serve_forever, daemon=True).start()
    fake, errors = SlotFake(), []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.on("pageerror", lambda error: errors.append(str(error)))

        def api(route):
            path, _, raw = route.request.url.split("/api/")[-1].partition("?")
            query = {k: v[0] for k, v in parse_qs(raw).items()}
            status, data = fake.answer(route.request.method, path, query, route.request.post_data_json if route.request.post_data else None)
            route.fulfill(status=status, content_type="application/json", body=json.dumps(data))

        page.route("**/api/**", api)
        page.goto(f"http://127.0.0.1:{server.server_port}/ui/d")
        shots = os.environ.get("SMAKO_UI_SHOTS")

        def shot(name, full_page=True):
            if shots:
                page.screenshot(path=str(Path(shots) / f"d-{name}.png"), full_page=full_page)

        yield page, fake, shot
        browser.close()
    server.shutdown()
    assert not errors


def go(page, screen):
    page.goto(re.sub(r"#.*|$", f"#{screen}", page.url, count=1))


def start(page):
    go(page, "mat")
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    expect(page.locator(".slot-empty")).to_be_visible()


def suggest(page, name):
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    page.get_by_role("dialog", name="Välj recept").get_by_role("button", name=f"Välj {name}").click()
    expect(page.get_by_role("dialog")).to_have_count(0)


def from_map(page, shop="Testbutiken Lund", recipe="Ugnsbakad lax"):
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    page.locator(".map-list").get_by_role("button", name=re.compile(shop)).click()
    page.get_by_role("dialog", name=shop).get_by_role("button", name=re.compile("Laxfilé")).click()
    page.get_by_role("dialog", name="Laxfilé").get_by_role("button", name=f"Lägg till {recipe}").first.click()
    page.get_by_role("button", name="Visa matplan").click()


def work_out(page):
    page.locator(".sticky").get_by_role("button", name=re.compile("^Räkna (ut|om) inköpen")).click()
    expect(page.locator(".sticky").get_by_role("button", name="Till handlingslistan")).to_be_visible()


def sent(fake, path):
    return [body for _, p, body in fake.calls if p == path]


def test_an_empty_slot_has_two_buttons_and_a_new_one_follows(d):
    page, fake, shot = d
    start(page)
    slot = page.locator(".slot-empty")
    expect(slot).to_contain_text("Välj recept från kartan eller tryck här")
    expect(slot.get_by_role("button")).to_have_text(["Välj recept", "Vad är du sugen på?"])
    assert slot.evaluate("e => getComputedStyle(e).borderTopStyle") == "dashed"
    for gone in ("Börja med kampanjerna", "Kampanjvaror från kartan", "Vad äter ni?", "Allergier", "Ät inte", "Gillar extra", "Vilka rätter?"):
        expect(page.get_by_text(gone)).to_have_count(0)
    expect(page.locator("main .rows .row-title")).to_have_text(["Portioner", "Näringsvärden", "Butiker att handla i", "Ekologiskt", "Det som blir över", "Skafferiet"])
    shot("empty")
    slot.click(position={"x": 8, "y": 8})  # Anywhere in the slot.
    expect(page.get_by_role("dialog", name="Välj recept").locator(".suggest")).to_have_count(3)
    shot("pick", full_page=False)
    page.get_by_role("dialog").get_by_role("button", name="Välj Laxsoppa").click()
    expect(page.locator("article.slot h3")).to_have_text(["Laxsoppa"])
    expect(page.locator(".slot-empty")).to_have_count(1)
    suggest(page, "Linsgryta")
    assert sent(fake, "personal/suggestions")[-1]["recipe_ids"] == ["Laxsoppa:1:a"]
    expect(page.locator("article.slot h3")).to_have_text(["Laxsoppa", "Linsgryta"])
    shot("two")
    assert not sent(fake, "plans")  # Worked out once, when the person asks.
    work_out(page)
    plan = sent(fake, "plans")
    assert len(plan) == 1 and [s["recipe"]["name"] for s in plan[0]["personal"]["slots"]] == ["Laxsoppa", "Linsgryta"]
    assert plan[0]["max_stores"] == 2 and plan[0].get("store_cap") is None
    expect(page.locator("article.slot h3")).to_have_text(["Laxsoppa", "Linsgryta"])
    shot("worked-out")


def test_the_wishes_steer_the_suggestions_of_the_slot(d):
    page, fake, shot = d
    start(page)
    page.get_by_role("button", name="Vad är du sugen på?").click()
    wish = page.get_by_role("dialog", name="Vad är du sugen på?")
    expect(wish.locator("legend")).to_have_text(["Protein", "Matkök", "Ekologiskt", "Antal ingredienser", "Tid i köket", "Måltid"])
    # Every choice has a standard.
    expect(wish.locator('[aria-checked="true"], [aria-pressed="true"]')).to_have_text(["Spelar ingen roll", "Alla", "Inget krav", "Spelar ingen roll", "Spelar ingen roll", "Middag"])
    for name in ("Fisk och skaldjur", "Italienskt", "25 %", "Få", "Snabbt"):
        wish.get_by_role("group").get_by_text(name, exact=True).click()
    shot("wish", full_page=False)
    wish.get_by_role("button", name="Visa förslag").click()
    sheet = page.get_by_role("dialog", name="Välj recept")
    expect(sheet).to_contain_text("Middag · fisk och skaldjur · italienskt · snabbt · få ingredienser · 25 % ekologiskt")
    expect(sheet.locator(".suggest")).to_have_count(3)
    asked = sent(fake, "personal/suggestions")[-1]
    assert (asked["protein"], asked["organic_percent"], asked["mixed"]) == ("fish", 25, False)
    assert asked["choices"]["cuisines"] == ["italian"] and asked["choices"]["dinner"] == {"max_active_minutes": 30, "max_ingredients": 8}
    sheet.get_by_role("button", name="Ändra vad du är sugen på").click()
    wish.get_by_text("Vegetariskt", exact=True).click()
    wish.get_by_text("Frukost", exact=True).click()
    wish.get_by_role("button", name="Klar").last.click()
    expect(sheet).to_contain_text("Frukost · vegetariskt")
    expect(sheet.locator(".suggest")).to_have_count(3)
    asked = sent(fake, "personal/suggestions")[-1]
    assert (asked["choices"]["diet"], asked["meal_type"], "protein" in asked) == ("vegetarian", "breakfast", False)
    sheet.get_by_role("button", name="Välj Linsgryta").click()
    expect(page.locator("article.slot")).to_contain_text("Frukost")
    # The next slot starts from the standard, and the organic share of the whole list is its own choice.
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    expect(page.locator(".wish-row span")).to_have_text("Middag")
    page.get_by_role("dialog").get_by_role("button", name="Stäng").click()
    work_out(page)
    assert sent(fake, "plans")[0]["personal"]["organic_percent"] == 0


def test_a_pasted_link_fills_the_slot(d):
    page, _fake, shot = d
    start(page)
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    sheet = page.get_by_role("dialog", name="Välj recept")
    sheet.get_by_label("Klistra in en receptlänk").fill("inte en länk")
    sheet.get_by_role("button", name="Hämta").click()
    expect(sheet).to_contain_text("Klistra in hela länken")
    sheet.get_by_label("Klistra in en receptlänk").fill("https://www.koket.se/kottbullar")
    sheet.get_by_role("button", name="Hämta").click()
    link = page.get_by_role("dialog", name="Recept från en länk")
    link.locator(".link-choice").get_by_role("button", name="mjölk", exact=True).click()
    shot("link", full_page=False)
    link.get_by_role("button", name="Välj receptet").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.locator("article.slot h3")).to_have_text(["Köttbullar med potatismos"])
    expect(page.locator(".slot-empty")).to_have_count(1)
    work_out(page)
    expect(page.locator("article.slot")).to_contain_text("Så lagar du rätten: Köket")


def test_recipes_from_two_shops_on_the_map_are_bought_in_those_shops(d):
    page, fake, shot = d
    start(page)
    from_map(page)
    expect(page.locator("article.slot")).to_contain_text("Laxfilé köps på Testbutiken Lund")
    expect(page.locator(".shops-note")).to_contain_text("Hela inköpslistan räknas i Testbutiken Lund.")
    from_map(page, "Butiken vid torget", "Laxsoppa")
    expect(page.locator(".shops-note")).to_contain_text("Hela inköpslistan räknas i Testbutiken Lund och Butiken vid torget.")
    shot("two-shops")
    work_out(page)
    plan = sent(fake, "plans")[-1]
    assert (plan["allowed_store_ids"], plan["max_stores"], plan["store_cap"]) == (["s1", "s2"], 2, "all_selected")
    assert [p["store_id"] for p in plan["personal"]["store_picks"]] == ["s1", "s2"]
    page.locator("article.slot").last.get_by_role("button", name=re.compile("^Ta bort")).click()
    work_out(page)
    assert sent(fake, "plans")[-1]["allowed_store_ids"] == ["s1"]
    page.get_by_role("button", name="Räkna även med mina andra butiker").click()
    work_out(page)
    assert sent(fake, "plans")[-1]["allowed_store_ids"] == ["s1", "s2"] and "store_cap" not in sent(fake, "plans")[-1]


def test_shops_with_only_campaign_prices_ask_for_the_others_first(d):
    page, fake, _shot = d
    fake.offers_only = True
    start(page)
    from_map(page)
    expect(page.locator(".shops-note")).to_contain_text("Smako har bara kampanjpriser från Testbutiken Lund.")
    page.locator(".sticky").get_by_role("button", name="Räkna även med mina andra butiker").click()
    expect(page.locator(".sticky").get_by_role("button", name="Till handlingslistan")).to_be_visible()
    assert sent(fake, "plans")[0]["allowed_store_ids"] == ["s1", "s2"]


def test_a_failed_list_offers_the_other_shops(d):
    page, fake, _shot = d
    start(page)
    from_map(page)
    fake.plan_error = "Butikerna saknar ris."
    page.locator(".sticky").get_by_role("button", name="Räkna ut inköpen").click()
    expect(page.get_by_role("alert")).to_contain_text("Butikerna saknar ris.")
    expect(page.locator(".shops-note")).to_contain_text("Prova att räkna med dina andra butiker också.")
    expect(page.locator("article.slot")).to_have_count(1)


def test_starting_over_clears_the_week_everywhere_at_once(d):
    """Owner report 2026-12-25: "Din vecka" stayed on Hem and the map, and "Byt mot ett recept i veckan" too."""
    page, _fake, shot = d
    start(page)
    from_map(page)
    work_out(page)
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    expect(page.locator(".week-panel")).to_contain_text("Din vecka")
    shot("map", full_page=False)
    go(page, "mat")
    page.evaluate("SmakoNext.S.state.reservations = {[SmakoNext.S.plan.plan_id]: [{item_id: 'x', quantity: 1}]}")
    held = []
    page.route("**/change", lambda route: held.append(route))  # The server is slow to give back the pantry.
    page.once("dialog", lambda box: box.accept())
    page.get_by_role("button", name="Börja om").click()
    expect(page.locator("article.slot")).to_have_count(0)
    page.locator("nav.tabs").get_by_role("link", name="Hem").click()
    expect(page.get_by_role("heading", name="Vad vill du göra?")).to_be_visible()
    expect(page.get_by_text("Din vecka")).to_have_count(0)
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund")).click()
    expect(page.get_by_text("Din vecka")).to_have_count(0)
    page.get_by_role("dialog", name="Testbutiken Lund").get_by_role("button", name=re.compile("Laxfilé")).click()
    expect(page.get_by_role("button", name="Lägg till Ugnsbakad lax")).to_be_visible()
    expect(page.get_by_text("Byt mot ett recept i veckan")).to_have_count(0)
    assert held


def test_a_recipe_on_the_map_can_take_a_filled_slot(d):
    page, _fake, _shot = d
    start(page)
    suggest(page, "Linsgryta")
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund")).click()
    page.get_by_role("dialog", name="Testbutiken Lund").get_by_role("button", name=re.compile("Laxfilé")).click()
    item = page.get_by_role("dialog", name="Laxfilé")
    item.get_by_role("button", name="Byt ett recept i veckan mot Ugnsbakad lax").click()
    item.get_by_role("button", name="Dag 1: Linsgryta").first.click()
    expect(page.get_by_text("Ugnsbakad lax ersätter Linsgryta.")).to_be_visible()
    go(page, "mat")
    expect(page.locator("article.slot h3")).to_have_text(["Ugnsbakad lax"])


def test_mina_matval_are_on_the_account_and_need_membership(d):
    page, fake, shot = d
    page.evaluate("Object.assign(SmakoNext.saved.settings, { allergies: ['nötter'], likes: ['lax'] }); SmakoNext.persist()")
    page.reload()
    start(page)
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    page.get_by_role("button", name="Mina matval").click()
    food = page.locator(".food-section")
    expect(food).to_contain_text("Med ett konto kan du ange")
    expect(food).to_contain_text("Allergier: nötter")  # Still kept to, and said so.
    expect(food.get_by_label("Allergier")).to_have_count(0)
    shot("food-guest")
    go(page, "mat")
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    expect(page.locator(".suggest")).to_have_count(3)
    assert sent(fake, "personal/suggestions")[-1]["choices"]["allergies"] == ["nötter"]
    fake.owner = "account"
    page.reload()
    go(page, "matval")
    expect(food.locator("legend")).to_have_text(["Vad äter ni?", "Allergier", "Ät inte", "Gillar extra", "Vilka rätter?"])
    food.get_by_role("radio", name=re.compile("^Fisk och vegetariskt")).click()
    expect(food.get_by_text("Sparat.")).to_be_visible()
    food.get_by_role("radio", name="Lite äventyrligt").click()
    expect(food.get_by_role("radio", name="Lite äventyrligt")).to_have_attribute("aria-checked", "true")
    expect(food.get_by_text("Sparat.")).to_be_visible()
    saved = sent(fake, "personal/food-choices")[-1]["choices"]
    assert (saved["diet"], saved["allergies"], saved["likes"], saved["popularity"]) == ("pescetarian", ["nötter"], ["lax"], "some")
    shot("food-member")
    go(page, "mat")
    page.get_by_role("button", name="Vad är du sugen på?").click()
    expect(page.get_by_role("radio", name="Kyckling")).to_have_count(0)  # The account's diet rules it out.
    page.get_by_role("dialog").get_by_role("button", name="Visa förslag").click()
    expect(page.locator(".suggest")).to_have_count(3)
    asked = sent(fake, "personal/suggestions")[-1]
    assert (asked["choices"]["diet"], asked["popularity_floor"], asked["likes"]) == ("pescetarian", 2, ["lax"])


def test_the_choices_under_the_slots_ask_for_a_new_price(d):
    page, fake, shot = d
    start(page)
    suggest(page, "Linsgryta")
    work_out(page)
    page.get_by_role("button", name=re.compile("^Ekologiskt")).click()
    page.get_by_role("dialog", name="Ekologiskt").get_by_role("radio", name="25 %").click()
    page.get_by_role("dialog", name="Ekologiskt").get_by_role("button", name="Klar").click()
    expect(page.get_by_text("Veckan har ändrats. Räkna om inköpen för att se det nya priset.")).to_be_visible()
    page.get_by_role("button", name=re.compile("^Näringsvärden")).click()
    page.get_by_label("Minst protein, g per portion").fill("20")
    page.get_by_role("dialog", name="Näringsvärden").get_by_role("button", name="Klar").click()
    page.get_by_role("button", name=re.compile("^Portioner")).click()
    page.get_by_role("button", name="Färre portioner till middag").click()
    shot("portions", full_page=False)
    page.get_by_role("dialog", name="Portioner").get_by_role("button", name="Klar").click()
    work_out(page)
    plan = sent(fake, "plans")[-1]
    meal = plan["personal"]["meals"][0]
    assert (plan["personal"]["organic_percent"], meal["limits"], meal["servings"]) == (25, {"min_protein_g": 20}, 1)
    page.reload()
    expect(page.locator(".sticky").get_by_role("button", name="Till handlingslistan")).to_be_visible()


def test_a_guest_fills_three_slots_and_a_plan_from_c_fills_them_too(d):
    page, _fake, _shot = d
    start(page)
    for name in ("Laxsoppa", "Linsgryta", "Falukorv i ugn"):
        suggest(page, name)
    expect(page.locator(".slot-empty")).to_have_count(0)
    expect(page.get_by_text("Som gäst får du 3 recept.")).to_be_visible()
    work_out(page)
    page.evaluate("delete SmakoNext.saved.week; delete SmakoNext.saved.weekPlan; delete SmakoNext.saved.weekDone; SmakoNext.persist()")
    page.reload()
    expect(page.locator("article.slot h3")).to_have_text(["Laxsoppa", "Linsgryta", "Falukorv i ugn"])
    expect(page.locator(".sticky").get_by_role("button", name="Till handlingslistan")).to_be_visible()


def test_the_sort_choices_are_a_list(d):
    """Owner report 2026-12-25."""
    page, fake, shot = d
    start(page)
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund")).click()
    page.get_by_role("dialog", name="Testbutiken Lund").get_by_role("button", name=re.compile("Laxfilé")).click()
    item = page.get_by_role("dialog", name="Laxfilé")
    item.get_by_role("button", name="Sortera").click()
    choices = item.get_by_role("menuitemradio")
    expect(choices).to_have_text(["Passar varan bäst", "Billigast per portion"])
    top, below = (choices.nth(n).bounding_box() for n in (0, 1))
    assert below["x"] == top["x"] and below["y"] >= top["y"] + top["height"] - 1
    shot("sort", full_page=False)
    page.keyboard.press("Escape")
    expect(choices.first).to_be_hidden()
    expect(item).to_be_visible()
    item.get_by_role("button", name="Sortera").click()
    choices.last.click()
    expect(item.get_by_role("button", name="Sortera: billigast")).to_be_visible()
    assert sent(fake, "store-map/recipes")[-1]["sort"] == "price"
