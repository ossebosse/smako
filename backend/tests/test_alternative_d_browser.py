"""Alternativ D (owner request 2026-12-25): one slot per meal, filled from the map, a link or
suggestions, on Alternativ C's ground. The shops are chosen on the map and nowhere else (owner
decision 2026-12-31). Set SMAKO_UI_SHOTS to a directory to keep screenshots."""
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


def shop(store_id, name, latitude, longitude, distance_km, logo="willys"):
    return {"store_id": store_id, "name": name, "logo": logo, "latitude": latitude, "longitude": longitude, "address": "Storgatan 1", "campaigns": 2,
            "with_recipes": 1, "valid_to": "2026-12-20", "distance_km": distance_km}


class SlotFake(WeekFake):
    """The plan holds the slots the page sends, a library recipe has the name in its ID, and there are two towns."""

    def __init__(self):
        super().__init__()
        self.few = {"h1"}  # Shops where Smako only has the campaigns.
        self.contexts = None
        self.places = {"22350": ("Lund", [shop("s1", "Testbutiken Lund", 55.70, 13.19, 1.2), shop("s2", "Butiken vid torget", 55.71, 13.20, 1.6)]),
                       "30232": ("Halmstad", [shop("h1", "Hemköp Halmstad C", 56.674, 12.857, 0.4, "hemkop"), shop("h3", "Willys Halmstad", 56.700, 12.900, 0.9),
                                              shop("h2", "ICA Kvantum Halmstad", 56.665, 12.865, 1.1, "ica")])}
        self.campaigns = {"nötfärs": 45.0, "lax": 79.9}  # What is on campaign, for the list without other prices.

    def place(self, postal_code):
        return next((code for code in self.places if (postal_code or "")[:3] == code[:3]), None)

    def plan(self, request, revision=1):
        plan = super().plan(request, revision)
        sent = (request or {}).get("personal", {}).get("slots")
        if sent:
            plan["plan"]["personal"]["slots"] = copy.deepcopy(sent)
            plan["plan"]["personal"]["needs"] = [{"key": "nötfärs", "sources": [sent[0]["id"]]}]
        plan["plan_id"] = f"plan-{sum(c[1] == 'plans' for c in self.calls)}"
        return plan

    def answer(self, method, path, query, body):
        if path == "shopping-location" and self.contexts is None:
            self.calls.append((method, path, query))
            code = self.place(query["postal_code"])
            if not code:
                return 200, {"status": "outside_coverage", "message": "Vi har inga butiker nära dig än."}
            name, shops = self.places[code]
            return 200, {"status": "eligible", "postal_code": query["postal_code"], "area_postal_code": code, "municipality_name": name, "area_name": name,
                         "contexts": [{"context_id": s["store_id"], "display_name": s["name"], "address": s["address"], "distance_km": s["distance_km"],
                                       "offers_only": s["store_id"] in self.few} for s in shops]}
        if path in {"store-map", "store-map/all"}:
            self.calls.append((method, path, body))
            marked = {code: [{**s, "offers_only": s["store_id"] in self.few} for s in shops] for code, (_, shops) in self.places.items()}
            if path == "store-map/all":
                areas = [{"area_postal_code": code, "area_name": name, "latitude": shops[0]["latitude"], "longitude": shops[0]["longitude"], "stores": len(shops)}
                         for code, (name, shops) in self.places.items()]
                return 200, {"recipes_ready": True, "areas": areas, "stores": [{**s, "distance_km": None, "postal_code": code} for code, shops in marked.items() for s in shops]}
            code = self.place(body["postal_code"])
            return 200, {"area_postal_code": code, "area_name": self.places[code][0], "latitude": marked[code][0]["latitude"], "longitude": marked[code][0]["longitude"],
                         "recipes_ready": True, "stores": marked[code]}
        if path == "store-map/campaign-prices":
            self.calls.append((method, path, body))
            names = {s["store_id"]: s["name"] for _, shops in self.places.values() for s in shops}
            store = body["store_ids"][0]
            priced = lambda name: {"store_id": store, "store_name": names[store], "name": f"{name.capitalize()} 500 g", "amount": "500 g", "packages": 2, "total": self.campaigns[name],
                                   "estimated": False, "member": False, "valid_to": "2027-01-03"}
            deal = {"store_id": store, "store_name": names[store], "name": "Gul lök", "amount": "1 kg", "packages": 3, "total": None, "deal": {"packages": 3, "price": 40, "needed": 1},
                    "estimated": False, "member": False, "valid_to": None}
            return 200, {"ready": True, "rows": [{"row": n, **(deal if r["name"] == "gul lök" else priced(r["name"]))} for n, r in enumerate(body["rows"]) if r["name"] in {*self.campaigns, "gul lök"}],
                         "extras": [{"extra": e["id"], **priced(e["query"])} for e in body["extras"] if e["query"] in self.campaigns]}
        status, data = super().answer(method, path, query, body)
        if path.startswith("recipe-library/"):
            data["recipe"]["name"] = unquote(path.split("/", 1)[1]).split(":")[0].capitalize()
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


def to_map(page, postcode=None):
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    if postcode:
        page.get_by_label("Postnummer", exact=True).fill(postcode)
        page.get_by_role("button", name="Visa", exact=True).click()
    expect(page.locator(".map-screen[data-map]")).to_be_attached(timeout=15000)


def choose(page, *shops):
    for name in shops:
        page.locator(".map-list").get_by_role("button", name=f"Handla på {name}").click()
        expect(page.locator(".map-list").get_by_role("button", name=f"Ta bort {name}")).to_be_visible()


def start(page, *shops, postcode="22350"):
    to_map(page, postcode)
    choose(page, *(shops or ["Testbutiken Lund"]))
    page.locator("nav.tabs").get_by_role("link", name="Matplan").click()
    expect(page.locator(".slot-empty")).to_be_visible()


def open_shop(page, name):
    page.locator(".map-list .row").filter(has_text=name).click()
    return page.get_by_role("dialog", name=name)


def suggest(page, name):
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    page.get_by_role("dialog", name="Välj recept").get_by_role("button", name=f"Välj {name}").click()
    expect(page.get_by_role("dialog")).to_have_count(0)


def from_map(page, shop="Testbutiken Lund", recipe="Ugnsbakad lax"):
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    open_shop(page, shop).get_by_role("button", name=re.compile("Laxfilé")).click()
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
    expect(page.locator("main .rows .row-title")).to_have_text(["Portioner", "Näringsvärden", "Ekologiskt", "Det som blir över", "Skafferiet"])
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
    assert (plan[0]["allowed_store_ids"], plan[0]["max_stores"], plan[0].get("store_cap")) == (["s1"], 1, None)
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
    expect(sheet).to_contain_text("Visa förslag för middagar · fisk och skaldjur · italienskt · snabbt · få ingredienser · 25 % ekologiskt")
    expect(sheet.locator(".suggest")).to_have_count(3)
    asked = sent(fake, "personal/suggestions")[-1]
    assert (asked["protein"], asked["organic_percent"], asked["mixed"]) == ("fish", 25, False)
    assert asked["choices"]["cuisines"] == ["italian"] and asked["choices"]["dinner"] == {"max_active_minutes": 30, "max_ingredients": 8}
    sheet.get_by_role("button", name="Ändra vad du är sugen på").click()
    wish.get_by_text("Vegetariskt", exact=True).click()
    wish.get_by_text("Frukost", exact=True).click()
    wish.get_by_role("button", name="Klar").last.click()
    expect(sheet).to_contain_text("Visa förslag för frukostar · vegetariskt")
    expect(sheet.locator(".suggest")).to_have_count(3)
    asked = sent(fake, "personal/suggestions")[-1]
    assert (asked["choices"]["diet"], asked["meal_type"], "protein" in asked) == ("vegetarian", "breakfast", False)
    sheet.get_by_role("button", name="Välj Linsgryta").click()
    expect(page.locator("article.slot")).to_contain_text("Frukost")
    # The next slot starts from the standard, and the organic share of the whole list is its own choice.
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    expect(page.locator(".wish-row span")).to_have_text("Visa förslag för middagar")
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
    slot = page.locator("article.slot")
    expect(slot).to_contain_text("Från Köket")
    slot.get_by_text("Visa receptet").click()
    expect(slot.get_by_role("link", name="Laga efter receptet hos Köket")).to_have_attribute("href", "https://www.koket.se/kottbullar")
    expect(slot).not_to_contain_text("Tillagningen finns i originalreceptet")


def test_shops_are_chosen_on_the_map_and_nowhere_else(d):
    """Owner decision 2026-12-31."""
    page, fake, shot = d
    asks = re.compile("var handlar du|^var du handlar", re.IGNORECASE)
    for screen in ("hem", "lista", "mat", "handla", "karta"):
        go(page, screen)
        expect(page.locator("main h1")).to_be_visible()
        expect(page.get_by_text(asks)).to_have_count(0)
        expect(page.get_by_role("button", name=asks)).to_have_count(0)
        if screen != "karta":
            expect(page.get_by_label(re.compile("postnummer", re.IGNORECASE))).to_have_count(0)
    go(page, "mat")
    mine = page.locator(".shops-note")
    expect(mine).to_contain_text("Välj en eller flera affärer på kartan")
    expect(page.locator(".sticky").get_by_role("button")).to_have_text(["Välj affärer på kartan"])
    shot("no-shops")
    mine.get_by_role("button", name="Välj affärer till Smako att jämföra").click()
    expect(page.locator(".snack")).to_contain_text("Ingen affär vald")
    to_map(page, "22350")
    sheet = open_shop(page, "Testbutiken Lund")
    expect(sheet.get_by_role("button", name=re.compile("Laxfilé"))).to_be_visible()
    shot("choose-shop", full_page=False)
    sheet.get_by_role("button", name="Handla här").click()
    expect(sheet.get_by_role("button", name="Ta bort affären")).to_be_focused()
    expect(sheet.locator(".snack")).to_contain_text("1 affär vald")
    sheet.get_by_role("button", name="Stäng").click()
    choose(page, "Butiken vid torget")
    if page.locator(".map-screen[data-map=drawn]").count():
        expect(page.locator(".pin.mine")).to_have_count(2)
        assert page.locator(".pin.mine").first.evaluate("e => getComputedStyle(e, '::before').width") == "20px"  # The tick.
        expect(page.get_by_role("button", name=re.compile("^Testbutiken Lund, 2 kampanjer.*, vald$"))).to_be_attached()
    shot("map-two-chosen")
    page.locator(".snack").get_by_role("button", name="Visa matplan").click()
    expect(mine.locator(".my-shops li")).to_have_text(["Testbutiken Lund", "Butiken vid torget"])
    expect(mine).to_contain_text("Smako jämför priserna i dem")
    # The number of shops is a choice first when there are several.
    page.get_by_role("button", name=re.compile("^Högst antal affärer")).click()
    page.get_by_role("dialog", name="Högst antal affärer").get_by_role("radio", name="1", exact=True).click()
    page.get_by_role("dialog").get_by_role("button", name="Klar").click()
    suggest(page, "Linsgryta")
    work_out(page)
    plan = sent(fake, "plans")[-1]
    assert (plan["postal_code"], plan["allowed_store_ids"], plan["max_stores"]) == ("22350", ["s1", "s2"], 1)
    # Fewer shops ask for a new price, and the choice is there after a reload.
    to_map(page)
    open_shop(page, "Butiken vid torget").get_by_role("button", name="Ta bort affären").click()
    page.reload()
    go(page, "mat")
    expect(mine).to_contain_text("Allt köps på Testbutiken Lund.")
    expect(page.get_by_text("Veckan har ändrats.")).to_be_visible()


def test_a_page_that_needs_a_shop_points_at_the_map_and_gets_the_person_back(d):
    page, _fake, _shot = d
    start(page)
    page.evaluate("SmakoNext.S.items = [{ id: 'own', kind: 'generic', query: 'kaffe', quantity: 500, unit: 'g', properties: [] }]; SmakoNext.emit()")
    to_map(page)
    page.locator(".map-list").get_by_role("button", name="Ta bort Testbutiken Lund").click()
    page.locator("nav.tabs").get_by_role("link", name="Inköp").click()
    page.locator(".sticky").get_by_role("button", name="Välj affärer på kartan").click()
    expect(page.locator(".map-screen[data-map]")).to_be_attached(timeout=15000)
    choose(page, "Butiken vid torget")
    page.locator(".snack").get_by_role("button", name="Klar").click()
    expect(page.get_by_role("heading", name="Inköpslista", level=1)).to_be_visible()
    expect(page.locator(".sticky").get_by_role("button", name="Hitta billigaste affärerna för 1 vara")).to_be_visible()


def test_a_recipe_from_a_shop_chooses_the_shop_without_a_question(d):
    page, fake, shot = d
    to_map(page, "22350")
    from_map(page)
    expect(page.locator("article.slot")).to_contain_text("Laxfilé köps på Testbutiken Lund")
    note = page.locator(".shops-note")
    expect(note).to_contain_text("Allt köps på Testbutiken Lund.")
    expect(note.get_by_role("button")).to_have_text(["Välj affärer till Smako att jämföra"])
    shot("one-shop")
    from_map(page, "Butiken vid torget", "Laxsoppa")
    expect(note.locator(".my-shops li")).to_have_text(["Testbutiken Lund", "Butiken vid torget"])
    expect(note).to_contain_text("Kampanjvarorna köps i affären där du valde receptet.")
    shot("two-shops")
    work_out(page)
    plan = sent(fake, "plans")[-1]
    assert (plan["allowed_store_ids"], plan["max_stores"]) == (["s1", "s2"], 2)
    assert [p["store_id"] for p in plan["personal"]["store_picks"]] == ["s1", "s2"]
    # Without its shop the recipe stays, but nothing says any longer that its campaign item is bought there.
    to_map(page)
    sheet = open_shop(page, "Butiken vid torget")
    sheet.get_by_role("button", name="Ta bort affären").click()
    expect(sheet).to_contain_text("Recepten du valde där finns kvar i veckan, men inte kampanjvarorna.")
    go(page, "mat")
    expect(page.locator("article.slot")).to_have_count(2)
    work_out(page)
    plan = sent(fake, "plans")[-1]
    assert plan["allowed_store_ids"] == ["s1"] and [p["store_id"] for p in plan["personal"]["store_picks"]] == ["s1"]


def test_a_shop_in_another_town_asks_before_the_others_go(d):
    page, fake, shot = d
    start(page)
    from_map(page)
    to_map(page, "30232")  # The postcode only moves the map.
    expect(page.get_by_text("3 butiker i Halmstad.")).to_be_visible()
    assert page.evaluate("[SmakoNext.S.location.area_postal_code, SmakoNext.S.storeIds]") == ["22350", ["s1"]]
    page.locator(".map-list").get_by_role("button", name="Handla på Willys Halmstad").click()
    ask = page.get_by_role("dialog", name="Vill du byta till Halmstad?")
    expect(ask).to_contain_text("Dina affärer i Lund tas bort. Recepten finns kvar i veckan, men inte kampanjvarorna därifrån.")
    shot("another-town", full_page=False)
    ask.get_by_role("button", name="Avbryt").click()
    expect(page.locator(".shop-line.mine")).to_have_count(0)
    # A recipe there asks as well, and is not added when the person stays.
    open_shop(page, "Willys Halmstad").get_by_role("button", name=re.compile("Laxfilé")).click()
    item = page.get_by_role("dialog", name="Laxfilé")
    item.get_by_role("button", name="Lägg till Laxsoppa").click()
    ask.get_by_role("button", name="Avbryt").click()
    expect(item.get_by_role("button", name="Lägg till Laxsoppa")).to_be_visible()
    item.get_by_role("button", name="Lägg till Laxsoppa").click()
    ask.get_by_role("button", name="Byt till Halmstad").click()
    expect(item.get_by_role("button", name="Ta bort Laxsoppa")).to_be_visible()
    item.get_by_role("button", name="Visa matplan").click()
    expect(page.locator("article.slot h3")).to_have_text(["Ugnsbakad lax", "Laxsoppa"])
    expect(page.locator(".shops-note")).to_contain_text("Allt köps på Willys Halmstad.")
    work_out(page)
    plan = sent(fake, "plans")[-1]
    assert (plan["postal_code"], plan["allowed_store_ids"]) == ("30232", ["h3"])
    assert [p["store_id"] for p in plan["personal"]["store_picks"]] == ["h3"]


def test_a_shop_can_be_chosen_without_a_postcode(d):
    page, fake, shot = d
    to_map(page)
    if page.locator(".map-screen[data-map=drawn]").count():
        page.locator(".map-list").get_by_role("button", name=re.compile("^Halmstad")).click()
    choose(page, "Willys Halmstad")
    expect(page.get_by_label("Postnummer", exact=True)).to_have_value("")  # Still the map of every shop.
    assert page.evaluate("SmakoNext.saved.postcode") is None
    shot("without-postcode", full_page=False)
    go(page, "mat")
    suggest(page, "Linsgryta")
    page.reload()
    expect(page.locator(".shops-note")).to_contain_text("Allt köps på Willys Halmstad.")
    work_out(page)
    assert (sent(fake, "plans")[-1]["postal_code"], sent(fake, "plans")[-1]["allowed_store_ids"]) == ("30232", ["h3"])


def test_only_campaign_prices_is_said_the_same_way_everywhere_and_the_nearest_shop_is_offered(d):
    """Owner decision 2026-12-31: the mark on the map, in the shop, in the list, in "Dina affärer" and on the recipe."""
    page, fake, shot = d
    to_map(page, "30232")
    expect(page.locator(".map-signs")).to_contain_text("Bara kampanjpriser")
    expect(page.locator(".map-list .shop-line").filter(has_text="Hemköp Halmstad C").locator(".only-tag")).to_contain_text("Bara kampanjpriser")
    expect(page.locator(".map-list .only-tag")).to_have_count(1)
    if page.locator(".map-screen[data-map=drawn]").count():
        expect(page.locator(".pin.few")).to_have_count(1)
        expect(page.get_by_role("button", name=re.compile("^Hemköp Halmstad C, .*bara kampanjpriser$"))).to_be_attached()
    shot("map-signs", full_page=False)
    sheet = open_shop(page, "Hemköp Halmstad C")
    expect(sheet.locator(".only-tag")).to_contain_text("Bara kampanjpriser")
    expect(sheet).to_contain_text("Smako har bara kampanjpriserna i den här butiken.")
    sheet.get_by_role("button", name="Handla här").click()
    # Nearest to the chosen shop, not to the person: Willys lies nearer the postcode.
    expect(sheet).to_contain_text(re.compile(r"Närmaste affär med vanliga priser är ICA Kvantum Halmstad, 1,1 km därifrån\."))
    shot("shop-few-chosen", full_page=False)
    sheet.get_by_role("button", name=re.compile("Laxfilé")).click()
    item = page.get_by_role("dialog", name="Laxfilé")
    expect(item).to_contain_text("Smako har bara kampanjpriser från den här affären. Övriga varor är räknade med priser från andra affärer i närheten.")
    assert sent(fake, "store-map/recipes")[-1]["shopping"] == {}
    item.get_by_role("button", name="Lägg till Ugnsbakad lax").click()
    item.get_by_role("button", name="Visa matplan").click()
    expect(page.locator("article.slot .only-tag")).to_contain_text("Bara kampanjpriser")
    note = page.locator(".shops-note")
    expect(note.locator(".my-shops .only-tag")).to_contain_text("Bara kampanjpriser")
    expect(note).to_contain_text("Smako har bara kampanjpriser från Hemköp Halmstad C. Närmaste affär med vanliga priser är ICA Kvantum Halmstad")
    expect(page.locator(".sticky").get_by_role("button")).to_have_text(["Lägg till ICA Kvantum Halmstad", "Fortsätt med bara kampanjpriser"])
    shot("few-asks")
    note.get_by_role("button", name="Visa ICA Kvantum Halmstad på kartan").click()
    expect(page.get_by_role("dialog", name="ICA Kvantum Halmstad").get_by_role("button", name="Handla här")).to_be_visible(timeout=15000)
    page.get_by_role("dialog").get_by_role("button", name="Stäng").click()
    page.locator(".snack").get_by_role("button", name="Visa matplan").click()
    page.locator(".sticky").get_by_role("button", name="Lägg till ICA Kvantum Halmstad").click()
    expect(note).to_contain_text("Smako har bara kampanjpriser från Hemköp Halmstad C. Resten köps på ICA Kvantum Halmstad.")
    shot("few-and-whole")
    work_out(page)
    plan = sent(fake, "plans")[-1]
    assert (plan["allowed_store_ids"], plan["max_stores"]) == (["h1", "h2"], 2)
    assert [p["store_id"] for p in plan["personal"]["store_picks"]] == ["h1"]


def test_a_town_without_ordinary_prices_says_so(d):
    page, fake, _shot = d
    fake.few = {"s1", "s2"}
    start(page, "Testbutiken Lund")
    suggest(page, "Linsgryta")
    expect(page.locator(".shops-note")).to_contain_text("Smako har ingen affär med vanliga priser i Lund än.")
    expect(page.locator(".sticky").get_by_role("button")).to_have_text(["Välj en affär till på kartan", "Fortsätt med bara kampanjpriser"])
    # A sum would be another shop's.
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    sheet = page.get_by_role("dialog", name="Välj recept")
    expect(sheet.locator(".suggest")).to_have_count(3)
    expect(sheet).to_contain_text("Förslagen visas utan pris")
    assert not re.search(r"\d\skr", sheet.inner_text())


def test_the_list_can_be_had_with_only_the_campaign_prices(d):
    """Owner decision 2026-12-31: everything is on the list, and only what is on campaign has a price."""
    page, fake, shot = d
    start(page, "Willys Halmstad", postcode="30232")
    suggest(page, "Linsgryta")
    fake.states["guest"]["items"].append({"id": "p", "name": "Dill", "quantity": 30, "unit": "g", "unusable": False, "food": True})
    coffee = {"id": "own", "kind": "generic", "query": "kaffe", "quantity": 500, "unit": "g", "properties": [], "confirmed": True}
    work_out(page)  # A shop with ordinary prices asks nothing.
    assert len(sent(fake, "plans")) == 1
    from_map(page, "Hemköp Halmstad C")
    to_map(page)
    page.locator(".map-list").get_by_role("button", name="Ta bort Willys Halmstad").click()
    go(page, "mat")
    fake.states["guest"]["shopping_items"] = [coffee]
    page.evaluate("""coffee => { const { S, saved } = SmakoNext; saved.settings.staples = ['salt']; saved.settings.usePantry = true; S.items = [coffee];
        const row = (name, quantity, unit) => ({ name, quantity, unit });
        saved.week[0].recipe = { name: 'Linsgryta', servings: 2, instructions: [], ingredients: [row('gul lök', 100, 'g'), row('ägg', 26, 'g'), row('salt', 2, 'g')] };
        saved.week[1].recipe = { name: 'Ugnsbakad lax', servings: 2, instructions: [], ingredients: [row('lax', 300, 'g'), row('gul lök', 50.5, 'g'), row('ägg', 30, 'g'), row('dill', 20, 'g')], unpriced: [{ name: 'dillkrona', text: 'en dillkrona' }] }; }""", coffee)
    page.locator(".sticky").get_by_role("button", name="Fortsätt med bara kampanjpriser").click()
    expect(page.locator("main .lead")).to_have_text("Bara kampanjvarorna har pris. Bocka av det du har plockat.")
    lines = page.locator(".plain .line")
    expect(lines).to_have_count(5)
    expect(page.locator(".campaign-sum")).to_have_text(re.compile(r"^1 av 5 varor är på kampanj och kostar 79,90\skr\. Resten har inget pris\.$"))
    expect(page.locator(".plain .line-price")).to_have_count(1)
    text = " | ".join(lines.all_inner_texts()).replace("\n", " ").replace("\xa0", " ")
    for wanted in ("Gul lök 151 g · till Linsgryta, Ugnsbakad lax Kampanj: Gul lök, 1 kg på Hemköp Halmstad C · 3 för 40,00 kr, du behöver 1", "Ägg 2 st", "Lax 300 g · till Ugnsbakad lax Kampanj: Lax 500 g, 500 g på Hemköp Halmstad C · 2 förpackningar · t.o.m. 3/1 79,90 kr", "En dillkrona", "Kaffe 500 g"):
        assert wanted in text, text
    asked = sent(fake, "store-map/campaign-prices")[-1]
    assert (asked["postal_code"], asked["store_ids"], [p["store_id"] for p in asked["picks"]]) == ("30232", ["h1"], ["h1"])
    assert asked["recipe_ids"] == ["Linsgryta:1:a", "lax:1.0.0:a"] and asked["extras"][0]["query"] == "kaffe"
    expect(page.get_by_text("Har du hemma, behöver inte köpas: salt.")).to_be_visible()
    expect(page.get_by_text("Det du har i skafferiet är avdraget: dill.")).to_be_visible()
    expect(page.locator(".shops-note")).to_contain_text("Du har valt att fortsätta med bara kampanjpriser.")
    lines.first.click()
    expect(page.locator(".picked")).to_have_text("1 av 5 varor plockade")
    shot("list-campaign-prices")
    assert len(sent(fake, "plans")) == 1  # Nothing was worked out for it.
    # The ticks, the list and the prices are there again after a reload, also in a shop without a connection.
    page.route("**/api/shopping-location*", lambda route: route.abort())
    page.route("**/api/store-map/**", lambda route: route.abort())
    page.reload()
    expect(page.locator(".plain .is-picked")).to_have_count(1)
    expect(page.locator(".plain .line-price")).to_have_count(1)
    page.evaluate("for (const r of SmakoNext.saved.listPrices.data.rows) r.valid_to = '2026-01-01'; SmakoNext.persist()")  # A campaign that is over has no price.
    page.reload()
    expect(page.locator(".campaign-sum")).to_contain_text("Ingen av varorna har kampanjpris")
    page.unroute("**/api/shopping-location*")
    page.unroute("**/api/store-map/**")
    page.reload()
    go(page, "mat")
    expect(page.get_by_text("Inköpslistan är klar. Bara kampanjvarorna har pris.")).to_be_visible()
    expect(page.locator(".sticky").get_by_role("button")).to_have_text(["Visa inköpslistan"])
    # The way back to prices for everything is always there.
    page.locator(".shops-note").get_by_role("button", name="Lägg till ICA Kvantum Halmstad").click()
    work_out(page)
    assert len(sent(fake, "plans")) == 2 and sent(fake, "plans")[-1]["allowed_store_ids"] == ["h1", "h2"]


def test_shops_chosen_before_stay_and_a_finished_week_is_not_asked_about(d):
    """What a person had when the choice of shops moved to the map."""
    page, fake, _shot = d
    page.evaluate("""() => { localStorage.setItem('smako.next.v1', JSON.stringify({ postcode: '22350', storeMode: 'specific', storeIds: ['s2'] })); }""")
    page.reload()
    go(page, "mat")
    expect(page.locator(".shops-note")).to_contain_text("Allt köps på Butiken vid torget.")
    suggest(page, "Linsgryta")
    work_out(page)
    # Worked out in the shops within 3 km, which nobody had chosen: the week stays, and new shops ask for a new price.
    page.evaluate("""() => { const { saved } = SmakoNext; delete saved.shops; delete saved.shopCode; saved.storeMode = 'radius'; saved.storeIds = ['s1', 's2']; saved.weekDone = '[["old"]]'; SmakoNext.persist(); }""")
    page.reload()
    expect(page.locator(".sticky").get_by_role("button")).to_have_text(["Till handlingslistan"])
    expect(page.locator(".shops-note")).to_contain_text("Välj en eller flera affärer på kartan")
    to_map(page)
    choose(page, "Testbutiken Lund")
    go(page, "mat")
    work_out(page)
    assert sent(fake, "plans")[-1]["allowed_store_ids"] == ["s1"]
    # A recipe chosen in a shop on the map before this: the shop is the person's.
    page.evaluate("""() => { const { saved } = SmakoNext; delete saved.shops; delete saved.shopCode; Object.assign(saved.week[0], { store_id: 's2', store: 'Butiken vid torget', item: 'Laxfilé' }); SmakoNext.persist(); }""")
    page.reload()
    expect(page.locator(".shops-note")).to_contain_text("Allt köps på Butiken vid torget.")


def test_a_failed_list_points_at_more_shops(d):
    page, fake, _shot = d
    start(page)
    from_map(page)
    fake.plan_error = "Butikerna saknar ris."
    page.locator(".sticky").get_by_role("button", name="Räkna ut inköpen").click()
    expect(page.get_by_role("alert")).to_contain_text("Butikerna saknar ris.")
    expect(page.locator(".shops-note")).to_contain_text("Saknas någon vara i dina affärer? Lägg till en affär på kartan")
    expect(page.locator("article.slot")).to_have_count(1)
    fake.plan_error = None
    page.locator(".shops-note").get_by_role("button", name="Välj affärer till Smako att jämföra").click()
    expect(page.locator(".map-screen[data-map]")).to_be_attached(timeout=15000)
    choose(page, "Butiken vid torget")
    page.locator(".snack").get_by_role("button", name="Visa matplan").click()
    work_out(page)
    assert sent(fake, "plans")[-1]["allowed_store_ids"] == ["s1", "s2"]


def test_the_page_behind_an_open_sheet_does_not_scroll(d):
    """Owner report 2026-12-25."""
    page, _fake, _shot = d
    start(page)
    page.evaluate("document.querySelector('main').style.minHeight = '3000px'")
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    expect(page.get_by_role("dialog").locator(".suggest")).to_have_count(3)
    before = page.evaluate("scrollY")
    for y in (20, 700):  # Beside the sheet, and on it past its end.
        page.mouse.move(195, y)
        for _ in range(4):
            page.mouse.wheel(0, 900)
    page.wait_for_timeout(300)
    assert page.evaluate("scrollY") == before
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    page.mouse.wheel(0, 900)
    page.wait_for_function("before => scrollY > before", arg=before)


def test_without_a_shop_the_suggestions_lead_to_the_map(d):
    page, _fake, shot = d
    go(page, "mat")
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    sheet = page.get_by_role("dialog", name="Välj recept")
    expect(sheet).to_contain_text("Välj en affär på kartan först, så visar Smako förslag.")
    shot("no-shop", full_page=False)
    sheet.get_by_role("button", name="Välj en affär på kartan").click()
    expect(page.get_by_role("heading", name="Kampanjer nära dig")).to_be_visible()
    expect(page.get_by_role("dialog")).to_have_count(0)


@pytest.mark.parametrize("shops, chosen, said", [
    # Kista: three shops close by, with just the week's offers. A recipe needs the fourth.
    ([(0.9, True), (1.8, True), (2.6, True), (4.63, False), (7.0, False)], 4, "4 butiker inom 4,7 km. Närmare än så finns ingen butik med alla varor i Smako."),
    # Ekerö: nothing inside the distance. Every shop in the city was chosen, and the page said 3 km.
    ([(5.7, True), (6.0, False), (9.0, False)], 2, "2 butiker inom 6 km. Närmare än så finns ingen butik med alla varor i Smako."),
    ([(0.4, True), (2.0, False), (4.0, False)], 2, "2 butiker inom 3 km."),
])
def test_the_shops_nearby_always_include_one_that_can_sell_a_whole_recipe(d, shops, chosen, said):
    """Alternativ C still chooses the shops within a distance."""
    page, fake, _shot = d
    page.goto(re.sub(r"/ui/d.*", "/ui/c", page.url))
    fake.contexts = [{"context_id": f"s{n}", "display_name": f"Butik {n}", "address": f"Gatan {n}", "distance_km": km, "offers_only": few}
                     for n, (km, few) in enumerate(shops)]
    page.locator("#place").click()
    place = page.get_by_role("dialog", name="Var handlar du?")
    place.get_by_label("Ditt postnummer").fill("22350")
    place.get_by_role("button", name="Hitta butiker").click()
    expect(place.locator(".place-box .hint")).to_have_text(re.compile(re.escape(said) + "$"))
    expect(place.locator(".store-list input:checked")).to_have_count(chosen)


def test_loading_suggestions_is_easy_to_see(d):
    page, fake, shot = d
    start(page)
    known, told = fake.answer, [{"ready": False, "progress": 42, "suggestions": []}]
    fake.answer = lambda method, path, query, body: (200, told[0]) if path == "personal/suggestions" and told else known(method, path, query, body)
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    loading = page.get_by_role("dialog").locator(".loading")
    expect(loading).to_contain_text("42 %")
    expect(loading.locator("em")).to_have_css("font-style", "italic")
    shot("loading", full_page=False)
    told.clear()  # Ready only now: a slow computer must not meet the next answer while it looks.
    expect(page.get_by_role("dialog").locator(".suggest")).to_have_count(3, timeout=10000)
    expect(loading).to_have_count(0)


@pytest.mark.parametrize("version", ["b", "c", "d"])
def test_text_typed_while_the_page_loads_is_kept(d, version):
    """Found on beta 2026-12-25: a postcode typed before the account had loaded was wiped."""
    page, _fake, _shot = d
    held = []
    page.route("**/api/personal/state*", lambda route: held.append(route))
    page.goto(re.sub(r"/ui/d.*", f"/ui/{version}", page.url))
    if version == "b":
        page.get_by_role("button", name=re.compile("^Bara handla")).click()
    else:
        go(page, "karta" if version == "d" else "mat")
    field = page.get_by_label(re.compile("postnummer$", re.IGNORECASE)).first
    field.click()
    field.press_sequentially("223")
    page.wait_for_timeout(100)
    page.unroute("**/api/personal/state*")
    assert held
    for route in held:
        route.fallback()
    page.wait_for_function("SmakoNext.S.state")
    page.wait_for_timeout(300)
    page.keyboard.type("50")
    expect(page.get_by_label(re.compile("postnummer$", re.IGNORECASE)).first).to_have_value("22350")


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
    open_shop(page, "Testbutiken Lund")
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
    open_shop(page, "Testbutiken Lund").get_by_role("button", name=re.compile("Laxfilé")).click()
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
    open_shop(page, "Testbutiken Lund").get_by_role("button", name=re.compile("Laxfilé")).click()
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


def test_goods_can_be_counted_in_pieces(d):
    """QA 2026-12-27: "gurka 2 st" was said not to exist, as the packages say grams."""
    page, fake, _shot = d
    answer = fake.answer

    def with_pieces(method, path, query, body):
        status, data = answer(method, path, query, body)
        if path == "personal/shopping-suggestions" and query["q"].startswith("gurka"):
            data = {**data, "counted": {"query": "gurka", "count": 2, "packages": False, "quantity": 600, "unit": "g", "approximate": True}}
        return status, data

    fake.answer = with_pieces
    start(page)
    go(page, "lista")
    page.get_by_label("Lägg till vara").fill("gurka 2 st")
    page.get_by_role("button", name=re.compile("Gurka · 2 st, ungefär 600 g")).click()
    expect(page.get_by_text("Gurka · 2 st, ungefär 600 g är tillagd.")).to_be_visible()
    bought = sent(fake, "personal/shopping-list")[-1]["items"][-1]
    assert (bought["query"], bought["quantity"], bought["unit"]) == ("gurka", 600, "g")


def test_without_a_connection_the_page_says_so_in_swedish(d):
    page, _fake, _shot = d
    start(page)
    go(page, "lista")
    page.route("**/api/**", lambda route: route.abort())
    page.get_by_label("Lägg till vara").fill("kaffe")
    expect(page.get_by_text("Det gick inte att nå Smako. Kontrollera att du har internet och försök igen.")).to_be_visible()
    assert "Failed to fetch" not in page.locator("body").inner_text()


def test_a_linked_recipe_without_portions_asks_for_them(d):
    """QA 2026-12-27: the field said 4, so a guest's amounts were halved without a word."""
    page, fake, _shot = d
    answer = fake.answer

    def without_portions(method, path, query, body):
        status, data = answer(method, path, query, body)
        return status, {**data, "servings": None} if path == "personal/recipe-from-link" else data

    fake.answer = without_portions
    start(page)
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    sheet = page.get_by_role("dialog", name="Välj recept")
    sheet.get_by_label("Klistra in en receptlänk").fill("https://www.koket.se/kottbullar")
    sheet.get_by_role("button", name="Hämta").click()
    link = page.get_by_role("dialog", name="Recept från en länk")
    link.locator(".link-choice").get_by_role("button", name="mjölk", exact=True).click()
    expect(link.get_by_label("Portioner")).to_have_value("")
    asks = link.get_by_text("Receptet säger inte hur många portioner det ger.")
    expect(asks).to_be_visible()
    link.get_by_role("button", name="Välj receptet").click()
    expect(link).to_contain_text("Fyll i hur många portioner receptet ger")
    link.get_by_label("Portioner").fill("2")
    expect(asks).to_be_hidden()
    link.get_by_role("button", name="Välj receptet").click()
    expect(page.locator("article.slot h3")).to_have_text(["Köttbullar med potatismos"])


def test_lemons_are_on_the_fruit_shelf(d):
    page, _fake, _shot = d
    shelf = """([name, unit, family]) => SmakoNext.aisle({ ingredient: "citron", product_name: name, package_unit: unit, food_family: family })"""
    for row, wanted in ((["Citron Klass 1", "g", "condiment"], "produce"), (["Lime", "g", None], "produce"), (["Citroner Eko", "st", None], "produce"),
                        (["Citronpeppar", "g", "spice"], "pantry"), (["Citron Pressad Juice", "ml", "condiment"], "pantry"), (["Loka Citron", "ml", "condiment"], "pantry")):
        assert page.evaluate(shelf, row) == wanted, row


def test_the_list_in_two_tabs_loses_nothing(d):
    """QA 2026-12-27: the tab that saved last wrote over what the other tab had added."""
    page, fake, _shot = d
    start(page)
    go(page, "lista")

    def add(text):
        page.get_by_label("Lägg till vara").fill(text)
        page.locator(".item-results:visible button.result").first.click()
        expect(page.get_by_text("är tillagd.")).to_be_visible()

    def elsewhere(change):
        state = fake.states["guest"]
        state["shopping_items"] = change(copy.deepcopy(state["shopping_items"]))
        state["revision"] += 1

    def saved():
        return [(row["query"], row["quantity"]) for row in fake.states["guest"]["shopping_items"]]

    add("kaffe 500 g")
    add("ris 1 kg")
    elsewhere(lambda rows: [*rows, {**rows[0], "id": "phone", "query": "smör"}])
    add("mjölk 1 l")
    assert saved() == [("kaffe", 500), ("ris", 1000), ("smör", 500), ("mjölk", 1000)]
    # Taken off the list on the phone, and changed there: it stays so.
    elsewhere(lambda rows: [{**row, "quantity": 750} if row["query"] == "ris" else row for row in rows if row["query"] != "kaffe"])
    add("te 100 g")
    assert saved() == [("ris", 750), ("smör", 500), ("mjölk", 1000), ("te", 100)]
    assert page.evaluate("SmakoNext.S.items.map(row => row.query)") == ["ris", "smör", "mjölk", "te"]


JACOB = [("simple", 169.65, 8, []), ("standard", 237.01, 11, ["rimmat fläsk", "äppelcidervinäger", "strösocker"]),
         ("extended", 251.3, 13, ["rimmat fläsk", "äppelcidervinäger", "strösocker", "vitkål", "morot"])]


def jacob(size, total, minutes, more, **extra):
    return {"recipe_id": f"jacob:1.0.0:{size}", "base_id": "jacob", "size": size, "name": "Flygande Jacob med ris", "servings": 2, "meal_type": "dinner",
            "active_minutes": minutes, "total_minutes": 60, "popularity": 5, "fish": False, "vegetarian": False, "ingredient": "lax",
            "ingredients": [{"name": n, "quantity": 100, "unit": "g"} for n in ["kyckling", "banan", *more]], **extra}


def test_the_sizes_of_a_dish_have_names_and_prices_and_the_person_chooses(d):
    """Owner decision 2026-12-31: Smako chose the middle size and said nothing."""
    page, fake, shot = d
    answer = fake.answer
    sizes = [jacob(*row, price={"portion": row[1] / 5, "total": row[1], "servings": 2, "packages": None}) for row in JACOB]

    def with_sizes(method, path, query, body):
        status, data = answer(method, path, query, body)
        if path == "store-map/recipes":
            data["recipes"] = [{**sizes[0], "sizes": sizes[:2], "not_sold": ["extended"]}, {**sizes[0], "base_id": "ensam", "recipe_id": "ensam:1:simple", "name": "Ensam gryta"}]
        if path == "personal/suggestions" and data["ready"]:
            rows = [jacob(*row, adds={"total": row[1], "portion": 30}, from_pantry=[]) for row in JACOB]
            data["suggestions"] = [{**rows[0], "sizes": rows}]
        return status, data

    fake.answer = with_sizes
    start(page)
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    open_shop(page, "Testbutiken Lund").get_by_role("button", name=re.compile("Laxfilé")).click()
    item = page.get_by_role("dialog", name="Laxfilé")
    card = item.locator(".map-recipe").filter(has=page.get_by_role("heading", name="Flygande Jacob med ris"))
    chips = card.get_by_role("radio")
    expect(chips).to_have_text(["Enkelca 170 kr", "Lagomca 237 kr"])
    expect(chips.first).to_be_checked()
    expect(card).to_contain_text("Att handla för 2 portioner: ca 170 kr")
    expect(card).to_contain_text("Går inte att köpa i affärerna just nu: Med allt.")
    expect(item.locator(".map-recipe").filter(has_text="Ensam gryta")).to_contain_text("Enkel · 2 ingredienser")
    shot("sizes-map", full_page=False)
    card.get_by_role("button", name="Lägg till Flygande Jacob med ris, Enkel").click()
    expect(card.get_by_role("button", name="Ta bort Flygande Jacob med ris, Enkel")).to_be_visible()
    # Another size of the same dish takes its place.
    chips.last.click()
    expect(chips.last).to_be_checked()
    expect(chips.last).to_be_focused()
    expect(card).to_contain_text("Även rimmat fläsk, äppelcidervinäger och strösocker.")
    expect(card).to_contain_text("Att handla för 2 portioner: ca 237 kr")
    expect(card.get_by_role("button", name="Byt mot ett recept i veckan")).to_have_count(0)
    card.get_by_role("button", name="Byt till Lagom av Flygande Jacob med ris").click()
    expect(card.get_by_role("button", name="Ta bort Flygande Jacob med ris, Lagom")).to_be_visible()
    item.get_by_role("button", name="Visa matplan").click()
    slot = page.locator("article.slot")
    expect(slot).to_have_count(1)
    expect(slot).to_contain_text("Lagom · Laxfilé köps på Testbutiken Lund")
    shot("sizes-week")
    # The same choice among the suggestions.
    page.locator(".slot-empty").get_by_role("button", name="Välj recept").click()
    sheet = page.get_by_role("dialog", name="Välj recept")
    chips = sheet.get_by_role("radio")
    expect(chips).to_have_text(["Enkelca 170 kr", "Lagomca 237 kr", "Med alltca 251 kr"])
    chips.last.click()
    expect(sheet.locator(".suggest")).to_contain_text("Ca 251 kr till")
    expect(sheet.locator(".suggest")).to_contain_text("Även rimmat fläsk, äppelcidervinäger, strösocker, vitkål och morot.")
    shot("sizes-suggestions", full_page=False)
    sheet.get_by_role("button", name="Välj Flygande Jacob med ris, Med allt").click()
    expect(slot).to_have_count(2)
    expect(slot.last).to_contain_text("Med allt")
    assert [p["key"] for p in page.evaluate("SmakoNext.saved.week")] == ["jacob:1.0.0:standard", "jacob:1.0.0:extended"]
