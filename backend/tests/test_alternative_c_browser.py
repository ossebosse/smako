"""Alternativ C (owner request 2026-12-19): the map and the meal plan together, on
its own page so Alternativ A stays as it is. Runs against the same stand-in API as
the other trial interfaces. Set SMAKO_UI_SHOTS to a directory to keep screenshots."""
import copy
import json
import os
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs

import pytest
from playwright.sync_api import expect, sync_playwright
from tests.test_trial_interfaces_browser import STATIC, Fake, Server

SALMON = {"name": "Ugnsbakad lax", "servings": 2, "instructions": ["Baka laxen."], "ingredients": [{"name": "lax", "quantity": 300, "unit": "g"}]}


class WeekFake(Fake):
    """The plan's minced beef is on offer; recipes from the map are added, swapped and undone."""

    def __init__(self):
        super().__init__()
        self.offers = True
        self.revisions = {}  # revision -> the plan as it was then
        self.changes = []
        self.suggestions_ready = True
        self.contexts = [{"context_id": "s1", "display_name": "Testbutiken Lund", "address": "Storgatan 1", "distance_km": 1.2},
                         {"context_id": "s2", "display_name": "Butiken vid torget", "address": "Torget 2", "distance_km": 1.6}]

    def plan(self, request, revision=1):
        plan = super().plan(request, revision)
        plan["plan"]["personal"]["needs"] = [{"key": "nötfärs", "sources": ["dinner-1"]}, {"key": "gul lök", "sources": ["dinner-1"]}]
        basket = plan["plan"]["optimized_basket"]
        second = {"store_id": "s2", "product_id": "p-lax", "ingredient": "lax", "product_name": "Laxfilé", "packages_needed": 1, "package_quantity": 400,
                  "package_unit": "g", "total_price": 79.9, "unit": "g", "purchased_unit": "g", "required_quantity": 300, "purchased_usable_quantity": 400, "quantity_confidence": "exact"}
        basket["stores"].append({"store_id": "s2", "store_name": "Butiken vid torget", "subtotal": 79.9, "items": [second]})
        basket["store_count"], basket["total"] = 2, round(basket["total"] + 79.9, 2)
        return plan

    def answer(self, method, path, query, body):
        if path == "store-map":
            status, data = super().answer(method, path, query, body)
            data["stores"][1].update(store_id="s2", name="Butiken vid torget", latitude=55.71, longitude=13.20, distance_km=1.6)
            return status, data
        if path == "personal/suggestions":
            self.calls.append((method, path, body))
            if not self.suggestions_ready:
                self.suggestions_ready = True
                return 200, {"ready": False, "suggestions": []}
            if body.get("fill"):
                pool = [("Kycklinggryta", 48.0, "dinner"), ("Laxsoppa", 62.4, "dinner"), ("Linsgryta", 17.2, "dinner"), ("Falukorv i ugn", 45.0, "dinner")]
                taken = {i.split(":")[0] for i in body["recipe_ids"]} | set(body.get("skip", []))
                return 200, {"ready": True, "likes": [{"term": t, "status": "not_available"} for t in body.get("likes", [])], "suggestions": [
                    {"recipe_id": f"{n}:1:a", "base_id": n, "name": n, "servings": 2, "meal_type": "dinner", "fish": n == "Laxsoppa", "vegetarian": n == "Linsgryta",
                     "total_minutes": 30, "adds": {"total": cost, "portion": cost / 2}, "from_pantry": [], "likes": []}
                    for n, cost, _ in pool if n not in taken][:body["count"]]}
            rows = [("Laxsoppa", 62.4, True, False, []), ("Linsgryta", 17.2, False, True, [{"name": "krossade tomater", "enough": True}]),
                    ("Falukorv i ugn", 45.0, False, False, [])]
            return 200, {"ready": True, "suggestions": [
                {"recipe_id": f"{n}:1:a", "base_id": n, "name": n, "servings": 2, "meal_type": "dinner", "fish": fish, "vegetarian": green,
                 "total_minutes": 30, "adds": {"total": cost, "portion": cost / 2}, "from_pantry": home}
                for n, cost, fish, green, home in rows if n not in body["skip"]]}
        if path == "personal/plans/plan-1/change" and body["action"] in {"add_recipe", "add_recipes", "edit", "restore_revision", "recalculate"}:
            self.calls.append((method, path, body))
            self.changes.append(body)
            current = self.revisions.get(body["revision"]) or self.plan(next(c[2] for c in self.calls if c[1] == "plans"))
            nxt = copy.deepcopy(current)
            nxt["revision"] = body["revision"] + 1
            slots, basket = nxt["plan"]["personal"]["slots"], nxt["plan"]["optimized_basket"]
            if body["action"] == "add_recipe":
                slots.append({"id": "dinner-new", "day": len(slots) + 1, "meal_type": "dinner", "recipe": body["recipe"]})
                basket["total"] = round(basket["total"] + 40, 2)
            elif body["action"] == "add_recipes":
                for n, new in enumerate(body["added"]):
                    slots.append({"id": f"dinner-new-{n}", "day": len(slots) + 1, "meal_type": new["meal_type"], "recipe": new["recipe"]})
                basket["total"] = round(basket["total"] + 40 * len(body["added"]), 2)
            elif body["action"] == "edit":
                next(s for s in slots if s["id"] == body["slot_id"])["recipe"] = body["recipe"]
                basket["total"] = round(basket["total"] - 5, 2)
            elif body["action"] == "restore_revision":
                old = copy.deepcopy(self.revisions[body["restore_revision"]]["plan"])
                nxt["plan"] = old
            elif body["max_stores"] == 1:
                basket["stores"] = basket["stores"][:1]
                basket["store_count"], basket["total"] = 1, round(basket["total"] + 12, 2)
            else:
                nxt = copy.deepcopy(self.revisions[1]) | {"revision": body["revision"] + 1}
            self.revisions[nxt["revision"]] = nxt
            return 200, {"saved": nxt, "state": self.public()}
        status, data = super().answer(method, path, query, body)
        if path in {"plans", "plan-jobs/j1"} and status in {200, 201}:
            self.revisions[data["revision"]] = data
        return status, data


@pytest.fixture
def c():
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            self.path = re.sub(r"^/ui/([abc]).*", r"/next/\1.html", self.path).replace("/static/", "/")
            return super().do_GET()

    server = Server(("127.0.0.1", 0), partial(Handler, directory=str(STATIC)))
    Thread(target=server.serve_forever, daemon=True).start()
    fake, errors = WeekFake(), []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.on("pageerror", lambda error: errors.append(str(error)))

        def api(route):
            url = route.request.url.split("/api/")[-1]
            path, _, raw = url.partition("?")
            query = {k: v[0] for k, v in parse_qs(raw).items()}
            status, data = fake.answer(route.request.method, path, query, route.request.post_data_json if route.request.post_data else None)
            route.fulfill(status=status, content_type="application/json", body=json.dumps(data))

        page.route("**/api/**", api)
        page.goto(f"http://127.0.0.1:{server.server_port}/ui/c")
        shots = os.environ.get("SMAKO_UI_SHOTS")

        def shot(name):
            if shots:
                page.screenshot(path=str(Path(shots) / f"c-{name}.png"), full_page=True)

        yield page, fake, shot
        browser.close()
    server.shutdown()
    assert not errors


def make_plan(page):
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    page.get_by_role("button", name=re.compile(r"Fyll veckan med \d förslag")).click()
    page.locator(".sticky").get_by_role("button", name="Räkna ut inköpen").click()
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()


def open_salmon(page):
    page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund")).click()
    page.get_by_role("dialog", name="Testbutiken Lund").get_by_role("button", name=re.compile("Laxfilé")).click()
    return page.get_by_role("dialog", name="Laxfilé")


def test_the_plan_marks_its_campaign_items_and_shows_its_shops(c):
    page, _fake, shot = c
    make_plan(page)
    card = page.locator("article.recipe").first
    expect(card.locator(".offer-badge")).to_contain_text("Nötfärs 12% på Testbutiken Lund")
    expect(page.locator(".week-map")).to_contain_text("Testbutiken Lund")
    expect(page.locator(".week-map")).to_contain_text("Butiken vid torget")
    expect(page.locator(".week-map .num")).to_have_text(["1", "2"])
    shot("plan")
    card.get_by_role("button", name="Visa Testbutiken Lund på kartan").click()
    # The map opens with that shop, and "Din vecka" above it.
    expect(page.get_by_role("dialog", name="Testbutiken Lund")).to_be_visible(timeout=15000)
    page.get_by_role("dialog", name="Testbutiken Lund").get_by_role("button", name="Stäng").click()
    week = page.locator(".week-panel")
    expect(week).to_contain_text("Din vecka")
    expect(week).to_contain_text("Dag 1: Pannbiff med lök och potatis")
    expect(week).to_contain_text("i 2 butiker")
    shot("map-week")


def test_a_campaign_recipe_goes_into_the_week_and_can_be_undone(c):
    page, fake, shot = c
    make_plan(page)
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    item = open_salmon(page)
    item.get_by_role("button", name="Lägg till Ugnsbakad lax").first.click()
    assert not fake.changes  # It waits until the person is done choosing.
    page.get_by_role("button", name="Visa matplan").click()
    page.get_by_role("button", name="Lägg till och räkna om inköpen").click()
    # The stand-in library answers with lasagne for every recipe ID.
    expect(page.get_by_role("status").filter(has_text="Ugnsbakad lax ligger i veckan.")).to_contain_text("(+40,00 kr)")
    assert fake.changes[-1]["action"] == "add_recipes"
    added = fake.changes[-1]["added"][0]
    assert added["store_pick"]["store_id"] == "s1" and added["store_pick"]["product_key"] == "e" * 32
    expect(page.locator("article.recipe", has_text="Lasagne al forno")).to_have_count(1)
    shot("added")
    page.get_by_role("button", name="Ångra").click()
    expect(page.get_by_text("Ändringen är ångrad.")).to_be_visible()
    assert (fake.changes[-1]["action"], fake.changes[-1]["restore_revision"]) == ("restore_revision", 1)
    expect(page.locator("article.recipe", has_text="Lasagne al forno")).to_have_count(0)


def test_a_campaign_recipe_can_take_a_meals_place(c):
    page, fake, _shot = c
    make_plan(page)
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    item = open_salmon(page)
    item.get_by_role("button", name="Byt ett recept i veckan mot Ugnsbakad lax").first.click()
    item.get_by_role("button", name="Dag 1: Pannbiff med lök och potatis").first.click()
    expect(page.get_by_role("status").filter(has_text="ersätter Pannbiff med lök och potatis")).to_be_visible()
    swapped = fake.changes[-1]
    assert (swapped["action"], swapped["slot_id"], swapped["store_pick"]["store_id"]) == ("edit", "dinner-1", "s1")


def test_handla_numbers_the_shops_and_asks_about_one_shop(c):
    page, fake, shot = c
    make_plan(page)
    page.locator("nav.tabs").get_by_role("link", name="Handla").click()
    expect(page.locator(".week-map")).to_contain_text("Butikerna i ordning")
    shot("handla")
    page.get_by_role("button", name="Räkna med en butik").click()
    expect(page.get_by_role("status").filter(has_text="Allt köps på Testbutiken Lund.")).to_contain_text("+12,00 kr")
    assert fake.changes[-1]["action"] == "recalculate" and fake.changes[-1]["max_stores"] == 1
    expect(page.get_by_role("heading", name="Allt i en butik?")).to_have_count(0)
    page.get_by_role("button", name="Ångra").click()
    expect(page.get_by_role("heading", name="Allt i en butik?")).to_be_visible()
    assert fake.changes[-1]["max_stores"] == 2


def test_the_place_is_chosen_on_a_map_and_alternative_a_is_unchanged(c):
    page, _fake, shot = c
    page.locator("header.top").get_by_role("button", name="Var handlar du?").click()
    place = page.get_by_role("dialog", name="Var handlar du?")
    place.get_by_label("Ditt postnummer").fill("22350")
    place.get_by_role("button", name="Hitta butiker").click()
    expect(place.get_by_text("Butiker att jämföra")).to_be_visible()
    expect(place.locator("legend", has_text="Butiker att handla i")).to_be_visible()
    if page.locator(".mini-map.picker .maplibregl-canvas").count():
        pin = place.get_by_role("button", name="Testbutiken Lund")
        expect(pin).to_have_attribute("aria-pressed", "true")
        shot("place")
    page.goto(re.sub(r"/ui/c.*", "/ui/a", page.url))
    expect(page.locator("header.top").get_by_role("link", name="Kampanjkarta")).to_be_visible()


def asked(fake):
    return [body for _, path, body in fake.calls if path == "personal/suggestions"]


def test_suggestions_beside_the_plan_can_be_added_and_undone(c):
    """Owner decision 2026-12-22: the person chooses, Smako suggests what fits and what it costs to add."""
    page, fake, shot = c
    make_plan(page)
    panel = page.locator(".suggestions")
    expect(panel.get_by_role("heading", name="Förslag som passar dina recept")).to_be_visible()
    expect(panel.locator(".suggest")).to_have_count(3)
    expect(panel.locator(".suggest", has_text="Linsgryta")).to_contain_text("Ca 17 kr till · Vegetariskt · 30 min")
    expect(panel.locator(".suggest", has_text="Linsgryta")).to_contain_text("Använder krossade tomater från skafferiet")
    assert asked(fake)[-1]["plan_id"] == "plan-1" and asked(fake)[-1]["recipe_ids"] == []
    shot("suggestions-plan")
    panel.get_by_role("button", name="Lägg till Linsgryta").click()
    expect(page.get_by_role("heading", name="1 valt recept", exact=True)).to_be_visible()
    page.locator(".suggestions").get_by_role("button", name="Lägg till Laxsoppa").click()
    expect(page.get_by_role("heading", name="2 valda recept", exact=True)).to_be_visible()
    assert not fake.changes
    shot("waiting")
    page.get_by_role("button", name="Lägg till och räkna om inköpen").click()
    expect(page.get_by_text(re.compile("2 recept ligger i veckan"))).to_be_visible()
    assert [(c["action"], len(c["added"])) for c in fake.changes] == [("add_recipes", 2)]  # Worked out once.
    page.get_by_role("button", name="Ångra").click()
    expect(page.get_by_text(re.compile("Ändringen är ångrad"))).to_be_visible()


def test_without_a_plan_a_few_dishes_are_shown_to_choose_between(c):
    page, fake, shot = c
    fake.suggestions_ready = False  # The prices are still being worked out the first time.
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    panel = page.locator(".suggestions")
    expect(panel.get_by_role("heading", name="Förslag att välja bland")).to_be_visible()
    expect(panel.get_by_text("Smako räknar fram priserna.")).to_be_visible()
    expect(panel.locator(".suggest")).to_have_count(3, timeout=12000)
    shot("suggestions-start")
    panel.get_by_role("button", name="Visa andra förslag").click()
    expect(panel.get_by_text("Det finns inga fler förslag.")).to_be_visible()
    assert asked(fake)[-1]["skip"] == ["Laxsoppa", "Linsgryta", "Falukorv i ugn"]
    page.reload()
    page.locator(".suggestions").get_by_role("button", name="Lägg till Laxsoppa").click()
    expect(page.get_by_role("heading", name="1 valt recept", exact=True)).to_be_visible()
    expect(page.locator(".suggestions").get_by_role("heading", name="Förslag som passar dina recept")).to_be_visible()
    expect(page.locator(".suggestions .suggest")).to_have_count(3)
    assert asked(fake)[-1]["recipe_ids"] == ["Laxsoppa:1:a"]


def test_a_plan_can_be_started_over_and_gives_back_the_pantry(c):
    """Owner report 2026-12-23: there was no way to remove the plan and begin again."""
    page, fake, _shot = c
    make_plan(page)
    page.evaluate("SmakoNext.S.state.reservations = {'plan-1': [{item_id: 'x', quantity: 1}]}")
    page.once("dialog", lambda d: d.dismiss())
    page.get_by_role("button", name="Börja om").click()
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
    page.once("dialog", lambda d: d.accept())
    with page.expect_response("**/change"):  # The page is empty at once; the pantry is given back after that.
        page.get_by_role("button", name="Börja om").click()
    expect(page.get_by_role("heading", name="Planera veckans mat")).to_be_visible()
    assert any(path.endswith("/change") and body["action"] == "release" for _, path, body in fake.calls if body)
    page.reload()
    expect(page.get_by_role("heading", name="Planera veckans mat")).to_be_visible()


class Lost:
    """The server no longer lets this browser change the plan, until ``owner`` is the one who made it."""

    def __init__(self, fake, owner):
        from app.api.personal import LOST_PLAN

        known = fake.answer

        def answer(method, path, query, body):
            uses_plan = path.endswith("/change") or (path == "personal/suggestions" and body.get("plan_id"))
            if uses_plan and fake.owner != owner:
                return 404, {"detail": LOST_PLAN}
            status, data = known(method, path, query, body)
            if path == "personal/state" and "plan_id" in query:
                data = {**data, "plan_known": fake.owner == owner}
            return status, data

        fake.answer = answer


def test_a_plan_made_signed_in_says_so_when_the_sign_in_has_run_out_and_comes_back(c):
    page, fake, shot = c
    fake.owner = "account"
    page.reload()
    make_plan(page)
    fake.owner = "guest"
    Lost(fake, "account")
    page.reload()
    alert = page.get_by_role("alert")
    expect(alert).to_contain_text("Du har blivit utloggad. Logga in för att ändra din matplan.")
    expect(alert.get_by_role("button", name="Börja om")).to_be_visible()
    shot("signed-out-plan")
    alert.get_by_role("button", name="Logga in").click()
    page.get_by_label("E-postadress").fill("test@example.com")
    page.get_by_label(re.compile("Lösenord")).fill("ett-langt-losenord")
    page.locator("main").get_by_role("button", name="Logga in", exact=True).click()
    expect(page.get_by_role("heading", name="Du är inloggad")).to_be_visible()
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
    expect(page.get_by_role("alert")).to_be_hidden()


@pytest.mark.parametrize("when", ["open", "change"])
def test_a_guests_lost_plan_is_put_away(c, when):
    page, fake, shot = c
    make_plan(page)
    address = page.url
    if when == "open":  # Left first, so that the open page does not find out and tell before it is loaded again.
        page.goto("about:blank")
    else:  # The suggestions beside the plan ask with the plan too; let them come in first.
        expect(page.locator(".suggest")).to_have_count(3)
    Lost(fake, "nobody")
    if when == "open":
        page.goto(address)
    else:
        page.get_by_role("button", name="Ta bort").first.click()
    expect(page.get_by_text("Din förra matplan går inte att öppna längre. Välj recept för att göra en ny.")).to_be_visible()
    expect(page.get_by_role("heading", name="Planera veckans mat")).to_be_visible()
    expect(page.get_by_role("alert")).to_be_hidden()
    shot(f"lost-guest-plan-{when}")


def test_a_lost_plan_from_before_the_owner_was_saved_offers_both_ways_on(c):
    page, fake, shot = c
    make_plan(page)
    page.evaluate("delete SmakoNext.saved.planBy; SmakoNext.persist()")
    Lost(fake, "nobody")
    page.reload()
    alert = page.get_by_role("alert")
    expect(alert).to_contain_text("Den här matplanen går inte att ändra just nu.")
    expect(alert.get_by_role("button", name="Logga in")).to_be_visible()
    shot("lost-plan")
    page.once("dialog", lambda d: d.accept())
    alert.get_by_role("button", name="Börja om").click()
    expect(page.get_by_role("heading", name="Planera veckans mat")).to_be_visible()
    expect(page.get_by_role("alert")).to_be_hidden()
    expect(page.get_by_role("heading", name="Förslag att välja bland")).to_be_visible()


def start_week(page):
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()


def test_the_week_is_filled_with_suggestions_swapped_and_worked_out_once(c):
    """Owner decision 2026-12-23: suggestions fill the empty meals, the purchases are worked out once at the end."""
    page, fake, shot = c
    start_week(page)
    page.locator(".suggestions").get_by_role("button", name="Lägg till Laxsoppa").click()
    page.get_by_role("button", name="Fyll på med 2 förslag").click()
    picks = page.locator(".picks .pick strong")
    expect(picks).to_have_text(["Laxsoppa", "Kycklinggryta", "Linsgryta"])
    filled = next(b for b in reversed(asked(fake)) if b.get("fill"))
    assert (filled["count"], filled["recipe_ids"], filled["meal_type"]) == (2, ["Laxsoppa:1:a"], "dinner")
    page.get_by_role("button", name="Byt Kycklinggryta mot ett annat förslag").click()
    expect(picks).to_have_text(["Laxsoppa", "Falukorv i ugn", "Linsgryta"])
    swapped = next(b for b in reversed(asked(fake)) if b.get("fill"))
    assert (swapped["count"], swapped["skip"], swapped["recipe_ids"]) == (1, ["Kycklinggryta"], ["Laxsoppa:1:a", "Linsgryta:1:a"])
    page.get_by_role("button", name="Byt Falukorv i ugn mot ett annat förslag").click()
    expect(page.get_by_text("Det finns inget annat förslag i stället för Falukorv i ugn.")).to_be_visible()
    shot("filled")
    assert not any(path == "plans" for _, path, _ in fake.calls)
    page.locator(".sticky").get_by_role("button", name="Räkna ut inköpen").click()
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
    made = [body for _, path, body in fake.calls if path == "plans"]
    assert len(made) == 1 and all(s["recipe"] for s in made[0]["personal"]["slots"]) and len(made[0]["personal"]["slots"]) == 3
    assert not fake.changes


def test_suggestions_follow_every_choice(c):
    """Owner request 2026-12-23: Gillar extra, nutrition limits and organic count too."""
    page, fake, shot = c
    start_week(page)
    page.evaluate("""() => { const s = SmakoNext.saved.settings; s.likes = ['hummer']; s.organic = 25; s.usePantry = false; s.popularity = 'all'; s.variety = 'normal';
        s.meals.dinner.limits = { min_protein_g: 30 }; s.meals.dinner.distribution = { fish: 1 }; SmakoNext.persist(); SmakoNext.emit(); }""")
    expect(page.locator(".suggestions")).to_contain_text("Rätterna håller dina gränser för näringsvärden. Priset räknar med minst 25 % ekologiskt.")
    page.get_by_role("button", name="Fyll veckan med 3 förslag").click()
    expect(page.get_by_text("Ingen middag med hummer passar dina val.")).to_be_visible()
    body = next(b for b in reversed(asked(fake)) if b.get("fill"))
    assert (body["likes"], body["organic_percent"], body["use_pantry"], body["popularity_floor"]) == (["hummer"], 25, False, 1)
    assert (body["limits"], body["distribution"], body["varied"]) == ({"min_protein_g": 30}, {"fish": 1}, True)
    shot("filled-choices")


def test_a_meal_in_the_plan_is_swapped_for_a_suggestion(c):
    page, fake, shot = c
    make_plan(page)
    page.locator("article.recipe").first.get_by_role("button", name="Byt recept").click()
    dialog = page.get_by_role("dialog", name="Välj ett annat recept")
    expect(dialog.locator(".suggest")).to_have_count(3)
    assert asked(fake)[-1]["swap_slot"] == "dinner-1" and asked(fake)[-1]["plan_id"] == "plan-1"
    shot("swap")
    dialog.get_by_role("button", name="Välj Linsgryta").click()
    expect(page.get_by_role("status").filter(has_text="Linsgryta ersätter Pannbiff med lök och potatis")).to_be_visible()
    assert [(c["action"], c["slot_id"]) for c in fake.changes] == [("edit", "dinner-1")]
