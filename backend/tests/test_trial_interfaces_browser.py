"""Alternativ B and C in a real browser against a small stand-in for the API.

Covers what the interfaces themselves do: the pantry (with the form recipes
need), the meat choice, registering a purchase, the account, and an item that
is not food. Planning and prices are covered by the server tests.
Set SMAKO_UI_SHOTS to a directory to keep screenshots.
"""
import json
import os
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs

import pytest
from playwright.sync_api import expect, sync_playwright

STATIC = Path(__file__).resolve().parents[1] / "app/static"


class Server(ThreadingHTTPServer):
    """A page asks for its files at the same time; the default of 5 waiting requests can refuse a script."""

    request_queue_size = 128


LIST_ONLY = "Alternativ B only makes shopping lists"
GUEST = {"status": "SIGN_IN_AVAILABLE", "membership": "guest", "message": "Du är gäst.", "guest_limits": {"recipes": 3, "servings": 2},
         "registration_available": True, "oidc_available": False}
MEMBER = {**GUEST, "status": "SIGNED_IN", "membership": "member", "message": "Du är medlem."}



LENTILS = {"name": "Linsgryta med ris", "servings": 2, "instructions": ["Koka linserna."], "ingredients": [{"name": "linser", "quantity": 200, "unit": "g"}]}
# The cheapest week without each like, as the plan reports it (checks.likes[].without).
WITHOUT = {
    "potatis": {"saving": 22.0, "total": 41.4, "recipes": [
        {"slot_id": "dinner-1", "recipe_id": "lins:1:a", "name": "Linsgryta med ris", "instead_of": "Pannbiff med lök och potatis", "recipe": LENTILS}]},
    "lök": {"saving": 18.0, "total": 63.4, "recipes": [
        {"slot_id": "dinner-1", "recipe_id": "lins:1:a", "name": "Linsgryta med ris", "instead_of": "Pannbiff med lök och potatis", "recipe": LENTILS},
        {"slot_id": "dinner-2", "recipe_id": "bon:1:a", "name": "Bönsoppa", "instead_of": "Lökpaj", "recipe": {**LENTILS, "name": "Bönsoppa"}}]},
}

# A draft as /api/personal/recipe-from-link returns it (recipe_link_import.draft_from_page).
LINK_DRAFT = {"name": "Köttbullar med potatismos", "servings": 4, "lines": 5,
              "source": {"url": "https://www.koket.se/kottbullar", "site": "Köket", "retrieved_at": "2026-12-07"},
              "instructions": ["Tillagningen finns i originalreceptet på Köket."],
              "ingredients": [
                  {"text": "Köttbullar", "name": "", "quantity": None, "unit": None, "status": "heading"},
                  {"text": "500 g blandfärs", "name": "blandfärs", "quantity": 500, "unit": "g", "status": "exact"},
                  {"text": "1 krm salt", "name": "salt", "quantity": None, "unit": None, "status": "pantry"},
                  {"text": "1 burk lingonsylt", "name": "lingonsylt", "quantity": None, "unit": None, "status": "needs_amount", "recipe_unit": "g"},
                  {"text": "2 dl mjölk eller havredryck", "name": "mjölk", "quantity": 200, "unit": "ml", "status": "converted",
                   "choices": [{"name": "mjölk", "unit": "ml"}, {"name": "havredryck", "unit": "ml"}]},
                  {"text": "1 flaska rödvin", "name": "rödvin", "quantity": None, "unit": None, "status": "not_bought", "note": "Köps på Systembolaget."}]}


# One that is read ahead of time (external_recipe_facts.py), with nothing to ask the person.
READ_AHEAD = {"name": "Laxpasta", "servings": 4, "lines": 4, "instructions": ["Tillagningen finns i originalreceptet på Arla."],
              "source": {"url": "https://www.arla.se/recept/laxpasta/", "site": "Arla", "retrieved_at": "2027-01-01", "total_minutes": 30},
              "ingredients": [
                  {"text": "Såsen", "name": "", "quantity": None, "unit": None, "status": "heading"},
                  {"text": "600 g laxfilé", "name": "lax", "quantity": 600, "unit": "g", "status": "matched"},
                  {"text": "3 dl pasta", "name": "pasta", "quantity": 120, "unit": "g", "status": "converted"},
                  {"text": "1 krm salt", "name": "salt", "quantity": None, "unit": None, "status": "pantry"},
                  {"text": "1 burk sylt", "name": "sylt", "quantity": None, "unit": None, "status": "needs_amount", "recipe_unit": "g"}]}


class Fake:
    """One browser's server side: a guest owner and an account owner, as the real API keeps them."""

    @staticmethod
    def read(draft, servings, price):
        from app.services.external_recipes import read_card

        return read_card({**draft, "checks": {"contains": [], "unclear": [], "check": []}}, price, servings)

    def __init__(self):
        self.owner = "guest"
        self.states = {name: {"revision": 0, "items": [], "shopping_items": [], "ledger": []} for name in ("guest", "account")}
        self.calls = []
        self.queries = []
        self.job = None  # Steps a plan job reports before its result, when a test sets them.
        self.headers, self.hanging = {}, []

    @property
    def state(self):
        return self.states[self.owner]

    def public(self):
        s = self.state
        return {"revision": s["revision"], "profile": None, "items": [{**i, "available": i["quantity"], "reserved": 0} for i in s["items"]],
                "reservations": {}, "events": {}, "ledger": s["ledger"], "shopping_items": s["shopping_items"], "shopping_common": [],
                "shopping_initialized": True, "food_choices": s.get("food_choices"), "account": MEMBER if self.owner == "account" else GUEST, "pantry_checks": []}

    def plan(self, request, revision=1):
        home = next((i for i in self.state["items"] if i["name"] == "potatis"), None)
        rows = [{"store_id": "s1", "product_id": "p-fars", "ingredient": "nötfärs", "product_name": "Nötfärs 12%", "packages_needed": 1, "package_quantity": 500, "package_unit": "g",
                 "total_price": 59.9, "unit": "g", "purchased_unit": "g", "required_quantity": 400, "purchased_usable_quantity": 500, "quantity_confidence": "exact", "food_family": "meat"},
                {"store_id": "s1", "product_id": "p-lok", "ingredient": "gul lök", "product_name": "Gul lök lösvikt", "packages_needed": 1, "package_quantity": 1000, "package_unit": "g",
                 "total_price": 3.5, "unit": "g", "purchased_unit": "g", "required_quantity": 150, "purchased_usable_quantity": 180, "purchased_quantity": 180,
                 "quantity_confidence": "estimated", "sale_model": "sold_by_weight", "food_family": "allium"}]
        if getattr(self, "offers", False):
            rows[0].update(price_mechanism="sale_price", eligibility="member", membership_required=True,
                           offer_description=getattr(self, "offer_text", "2 för 100 kr"),
                           regular_total_price=69.9, applied_offer={"valid_to": "2026-11-22"})
            rows[1].update(price_mechanism="regular")
            if getattr(self, "everyday", False):  # Hemköp's "Alltid bra pris!": no end, no saving.
                rows[1].update(price_mechanism="sale_price", offer_description="Alltid bra pris!", applied_offer={"valid_to": None})
        if getattr(self, "borrowed", False):
            rows[1].update(source_provenance={"source_provider": "own", "approximate_from": "Hemköp Sundbyberg"})
        likes = (request or {}).get("personal", {}).get("profile", {}).get("likes", [])
        total = 81.4 if "lök" in likes else 63.4  # The week with two onion dinners costs 18 kr more.
        recipe = {"name": "Pannbiff med lök och potatis", "servings": 2, "instructions": ["Stek biffarna.", "Koka potatisen."],
                  "ingredients": [{"name": "nötfärs", "quantity": 400, "unit": "g"}, {"name": "gul lök", "quantity": 150, "unit": "g"}, {"name": "potatis", "quantity": 600, "unit": "g"}]}
        return {"plan_id": "plan-1", "revision": revision, "request": request,
                "plan": {"personal": {"slots": [{"id": "dinner-1", "day": 1, "meal_type": "dinner", "recipe": recipe}]
                                      + ([{"id": "dinner-2", "day": 2, "meal_type": "dinner", "recipe": {**recipe, "name": "Lökpaj"}}] if "lök" in likes else []),
                                      "checks": {"missing_extras": getattr(self, "missing", []),
                                                 "nutrition": [{"slot_id": "dinner-1", "status": "ESTIMATED", "values": {"kcal": 640.4, "protein_g": 38.2, "carbs_g": 52, "fat_g": 29.6}}],
                                                 "used_ingredient_cost": 42.1, "new_purchase_used_cost": 42.1, "used_cost_basis": {"quantity_status": "ESTIMATED"},
                                                 "likes": [{"term": t, "slot_ids": {"potatis": ["dinner-1"], "lök": ["dinner-1", "dinner-2"]}.get(t, []),
                                                            "status": "included" if t in ("potatis", "lök") else "not_available",
                                                            **({"without": WITHOUT[t]} if t in WITHOUT else {})} for t in likes]},
                                      "needs": [{"key": "nötfärs"}, {"key": "gul lök"}],
                                      "allocations": [{"name": "potatis", "quantity": 600, "unit": "g"}] if home else [],
                                      "at_home": [{"name": n, "quantity": 5, "unit": "g", "sources": ["dinner-1"]}
                                                  for n in (request or {}).get("personal", {}).get("staples_at_home", [])]},
                         "optimized_basket": {"total": total, "store_count": 1, "verification_status": getattr(self, "verification", "VERIFIED_WITH_ESTIMATES"),
                                              "stores": [{"store_id": "s1", "store_name": "Testbutiken Lund", "subtotal": total, "items": rows}]}}}

    def answer(self, method, path, query, body):
        self.calls.append((method, path, body))
        self.queries.append((path, query))
        s = self.state
        if path == "personal/state":
            return 200, self.public()
        if path == "shopping-location":
            return 200, {"status": "eligible", "postal_code": query.get("postal_code", "22350"), "area_postal_code": "22350", "municipality_name": "Lund", "area_name": "Lund",
                         "contexts": getattr(self, "contexts", None)
                         or [{"context_id": "s1", "display_name": "Testbutiken Lund", "address": "Storgatan 1", "distance_km": 1.2}]}
        if path == "personal/interpret-extra":
            match = re.fullmatch(r"(.+?)\s+(\d+)\s*(kg|g|st|l)", body["text"].strip())
            if not match:
                return 200, {"query": body["text"].strip(), "properties": [], "food": "tandborste" not in body["text"], "confirmed": False}
            factor, unit = {"kg": (1000, "g"), "g": (1, "g"), "st": (1, "st"), "l": (1000, "ml")}[match[3]]
            return 200, {"query": match[1], "quantity": int(match[2]) * factor, "unit": unit, "properties": [], "food": "tandborste" not in match[1], "confirmed": False}
        if path == "personal/shopping-suggestions":
            rice = [{"product_key": "c" * 32, "name": "Basmatiris", "display_name": "Testmärket Basmatiris", "package": "1 kg", "package_quantity": 1000, "package_unit": "g",
                     "selectable": True, "purchase_units": False, "campaign_choice": False, "matches": []}]
            chickpeas = [{**rice[0], "product_key": "d" * 32, "name": "Kikärtor", "display_name": "Testmärket Kikärtor", "package": "380 g", "package_quantity": 380}]
            found = rice if query.get("q", "").startswith("ris") else chickpeas if query.get("q", "").startswith("kik") else []
            return 200, {"generics": [], "products": found, "usual": None, "status": "available"}
        if path == "personal/pantry-product":
            known = {"c" * 32: (1000, 1000, "Basmatiris"), "d" * 32: (230, 380, "Kikärtor")}[query["product_key"]]
            return 200, {"name": known[2], "usable_quantity": known[0], "usable_unit": "g", "package_quantity": known[1], "package_unit": "g",
                         "less_than_package": known[0] < known[1], "estimated": False, "food": True}
        if path == "personal/pantry-use":
            known = {"potatis": {"form": "raw_edible", "unit": "g", "used_in_recipes": True, "food": True, "usable": [570, 570]},
                     "ris": {"form": "dry", "unit": "g", "used_in_recipes": True, "food": True, "usable": [5, 619, 0],
                             "kinds": [{"name": "långkornigt ris", "usable": [619, 619]}, {"name": "jasminris", "usable": [619, 619]}]},
                     "ägg": {"form": "raw_edible", "unit": "g", "used_in_recipes": True, "food": True, "usable": [691, 708, 2],
                             "kinds": [], "egg_grams": {"S": 42.0, "M": 51.0, "L": 60.0}},
                     "kikärtor": {"form": "cooked_drained", "unit": "g", "used_in_recipes": True, "food": True, "usable": [3, 300, 290]}}
            return 200, known.get(query.get("name"), {"form": None, "unit": None, "used_in_recipes": False, "food": True, "usable": [0, 0]})
        if path in {"personal/pantry", "personal/shopping-list"}:
            if body["revision"] != s["revision"]:
                return 409, {"detail": "Ändrat på annat håll."}
            s["items" if path.endswith("pantry") else "shopping_items"] = body["items"]
            s["revision"] += 1
            return 200, self.public()
        if path == "plans":
            if getattr(self, "plan_error", None):
                return 422, {"detail": self.plan_error}

            if getattr(self, "hang", False):
                self.job_request = body
                return None  # The start is never answered.
            if self.job is not None:
                self.job_request = body
                return 202, {"status": "pending", "status_url": "/api/plan-jobs/j1", "stage": "queued", "progress": None, "engine": None}
            if getattr(self, "strict_pantry", False):
                s["revision"] += 1  # As the server: saving a plan moves the pantry's revision on.
            return 200, self.plan(body)
        if path.startswith("plan-job-requests/"):
            if getattr(self, "accepted", False):
                return 202, {"status": "pending", "status_url": "/api/plan-jobs/j1", "stage": "week_search", "progress": None, "engine": None}
            return 404, {"detail": "Vi hittar inte beräkningen."}
        if path == "plan-jobs/j1":
            if method == "DELETE":
                self.job_cancelled = True
                return 202, {"status": "cancelling", "status_url": "/api/plan-jobs/j1"}
            if getattr(self, "job_cancelled", False):
                return 404, {"detail": "Beräkningen tog för lång tid och har avbrutits. Skapa menyn igen."}
            if self.job:
                return 202, {"status": "pending", "status_url": "/api/plan-jobs/j1", **self.job[0]}
            return 201, self.plan(self.job_request)
        if path == "recipe-search":
            return 200, {"results": [{"recipe_id": "smako-italian-lasagne:1.0.0:standard", "base_id": "smako-italian-lasagne", "name": "Lasagne al forno",
                                      "servings": int(query.get("servings", 2)), "meal_type": "dinner", "cuisines": ["italian"], "vegetarian": False, "fish": False,
                                      "popularity": 5, "active_minutes": 40, "total_minutes": 90,
                                      "ingredients": [{"name": "blandfärs", "quantity": 400, "unit": "g"}, {"name": "salt", "quantity": 5, "unit": "g"}]}]}
        if path == "personal/suggestions":
            taken = {i.split(":")[0] for i in body["recipe_ids"]}
            return 200, {"ready": True, "likes": [], "suggestions": [
                {"recipe_id": f"ratt-{n}:1:a", "base_id": f"ratt-{n}", "name": f"Rätt {n}", "servings": 2, "meal_type": body["meal_type"], "fish": False, "vegetarian": False,
                 "total_minutes": 30, "adds": {"total": 40, "portion": 20}, "from_pantry": [], "likes": []}
                for n in range(1, 12) if f"ratt-{n}" not in taken][:body.get("count", 3)]}
        if path == "store-map/linked-recipe":
            source = {**LINK_DRAFT["source"], "total_minutes": 45}
            return 200, self.read({**LINK_DRAFT, "source": source}, body["servings"],
                                  {"portion": 23.6, "total": 140.4, "servings": 2, "packages": None, "missing": ["lingonsylt", "mjölk"], "uses_item": False})
        if path == "store-map/external-recipes":
            names = [{"site": "Köket", "name": "Lax med senap", "url": "https://www.koket.se/lax", "check": body["choices"]["allergies"]}]
            if not getattr(self, "read_ahead", False):
                return 200, {"recipes": names, "total": 0, "hidden": 0}
            ready = [{"site": "Arla", "name": name, "url": url, "check": [], "read": self.read(
                {**READ_AHEAD, "name": name, "source": {**READ_AHEAD["source"], "url": url}}, body["servings"],
                {"portion": portion, "total": 61.0, "servings": 2, "packages": None, "missing": ["sylt"], "uses_item": True})}
                for name, url, portion in (("Laxpasta", "https://www.arla.se/recept/laxpasta/", 29.4), ("Laxgryta", "https://www.arla.se/recept/laxgryta/", 24.1))]
            return 200, {"recipes": [*(ready[::-1] if body["sort"] == "price" else ready), *names], "total": 2, "hidden": 1}
        if path == "personal/recipe-from-link":
            if "koket.se" not in body["url"]:
                return 422, {"detail": "Länken går inte till en receptsida som Smako kan läsa."}
            return 200, LINK_DRAFT
        if path.startswith("recipe-library/"):
            recipe = {"name": "Lasagne al forno", "servings": int(query.get("servings", 2)), "instructions": ["Gör så."],
                      "ingredients": [{"name": "blandfärs", "quantity": 400, "unit": "g"}, {"name": "salt", "quantity": 5, "unit": "g"}]}
            return 200, {"recipe": recipe, "shopping_rows": [{"query": "blandfärs", "quantity": 400, "unit": "g"}]}
        if path == "personal/plans/plan-1/change":
            if getattr(self, "strict_pantry", False) and body["pantry_revision"] != s["revision"]:
                return 409, {"detail": "Skafferiet ändrades. Läs om innan ändring."}
            if body["action"] == "purchase":
                if "s1|p-lok|gul lök" not in body.get("measured_purchase_quantities", {}):
                    return 409, {"detail": "Ange verklig användbar inköpsmängd som täcker behovet; annars räkna om planen."}
                s["items"] += [{"id": "bought-1", "name": "nötfärs", "quantity": 500, "unit": "g", "product_key": "a" * 32, "unusable": False, "food": True},
                               {"id": "bought-2", "name": "gul lök", "quantity": body["measured_purchase_quantities"]["s1|p-lok|gul lök"], "unit": "g", "product_key": "b" * 32, "unusable": False, "food": True}]
            if body["action"] == "consume":
                s["items"] = [i for i in s["items"] if not i["id"].startswith("bought")]
            s["ledger"].append({"plan_id": "plan-1", "revision": body["revision"], "action": body["action"], "operation_id": f"{body['action']}:{body['revision']}", "rows": []})
            s["revision"] += 1
            request = next(c[2] for c in self.calls if c[1] == "plans")
            return 200, {"saved": self.plan(request, body["revision"]), "state": self.public()}
        if path == "personal/food-choices":
            if body["revision"] != s["revision"]:
                return 409, {"detail": "Ändrat på annat håll."}
            s["food_choices"] = body["choices"]
            s["revision"] += 1
            return 200, self.public()
        if path == "store-map":
            shop = {"store_id": "s1", "name": "Testbutiken Lund", "logo": "willys", "latitude": 55.70, "longitude": 13.19, "address": "Storgatan 1",
                    "campaigns": 2, "with_recipes": 1, "valid_to": "2026-12-20", "offers_only": False, "distance_km": 1.2}
            return 200, {"area_postal_code": "22350", "area_name": "Lund", "latitude": 55.70, "longitude": 13.19, "recipes_ready": True,
                         "stores": [shop, {**shop, "store_id": "s2", "name": "Butiken utan plats", "latitude": None, "longitude": None, "distance_km": None, "with_recipes": 0, "offers_only": not getattr(self, "borrowed", False),
                                          **({"approximate_from": "Hemköp Sundbyberg"} if getattr(self, "borrowed", False) else {})}]}
        if path == "store-map/all":
            shop = {"store_id": "s1", "name": "Testbutiken Lund", "logo": "willys", "latitude": 55.70, "longitude": 13.19, "address": "Storgatan 1",
                    "campaigns": 2, "with_recipes": 1, "valid_to": "2026-12-20", "offers_only": False, "distance_km": None, "postal_code": "22350"}
            return 200, {"recipes_ready": True, "areas": [{"area_postal_code": "22350", "area_name": "Lund", "latitude": 55.70, "longitude": 13.19, "stores": 1}],
                         "stores": [shop]}
        if path == "store-map/store":
            offer = {"store_id": "s1", "product_id": "lax", "product_key": "e" * 32, "name": "Laxfilé", "brand": "Testmärket", "amount": "400 g", "price": 79.9, "packages": 1,
                     "unit": "st", "regular_price": 109.0, "member": False, "valid_to": "2026-12-20", "picture": False, "recipes": 1, "hidden": 2, "checked": True}
            return 200, {"store_id": "s1", "name": "Testbutiken Lund", "logo": "willys", "recipes_ready": True, "offers": [offer],
                         "others": [{**offer, "product_id": "kaffe", "name": "Kaffe", "price": 99.0, "packages": 2, "recipes": 0, "hidden": 0}], "others_total": 1}
        if path == "store-map/recipes":
            check = body["choices"]["allergies"]
            cheap = {"recipe_id": "soppa:1.0.0:a", "base_id": "soppa", "name": "Laxsoppa", "servings": 2, "meal_type": "dinner", "active_minutes": 20, "popularity": 4,
                     "ingredient": "lax", "ingredients": [{"name": "lax", "quantity": 200, "unit": "g"}],
                     "price": {"portion": 21.2, "total": 88.4, "servings": 2, "packages": 2}}
            found = [{"recipe_id": "lax:1.0.0:a", "base_id": "lax", "name": "Ugnsbakad lax", "servings": 2, "meal_type": "dinner", "active_minutes": 20, "popularity": 5,
                                      "ingredient": "lax", "ingredients": [{"name": "lax", "quantity": 300, "unit": "g"}],
                                      "price": {"portion": 37.6, "total": 95.2, "servings": 2, "packages": None}}, cheap]
            return 200, {"recipes": found[::-1] if body["sort"] == "price" else found,
                         "total": 2, "hidden": 2, "ingredients": ["lax"], "checked": True, "ready": True,
                         "external": [{"site": "Köket", "name": "Lax med senap", "url": "https://www.koket.se/lax", "check": check}]}
        if path == "account/register":
            if len(body["password"]) < 12:
                return 422, {"detail": "Lösenordet ska vara mellan 12 och 128 tecken."}
            self.owner = "account"
            return 201, {"status": "SIGNED_IN", "recovery_code": "KOD-1234-5678"}
        if path == "account/login":
            self.owner = "account"
            return 200, {"status": "SIGNED_IN"}
        if path == "account/logout":
            self.owner = "guest"
            return 200, {"status": "SIGNED_OUT"}
        if path == "account/guest-migration-preview":
            guest, mine = self.states["guest"], self.states["account"]
            return 200, {"guest_revision": guest["revision"], "account_revision": mine["revision"], "guest_items": len(guest["items"]),
                         "guest_profile": False, "can_move": bool(guest["revision"] and not mine["revision"])}
        if path == "account/migrate-guest":
            self.states["account"] = {**self.states["guest"], "revision": self.states["guest"]["revision"] + 1}
            self.states["guest"] = {"revision": 0, "items": [], "shopping_items": [], "ledger": []}
            return 200, {"status": "MOVED"}
        return 404, {"detail": f"Saknas i teststödet: {path}"}


@pytest.fixture(params=["b", "c"])
def ui(request):
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            self.path = re.sub(r"^/ui/([b-d]).*", r"/next/\1.html", self.path).replace("/static/", "/")
            return super().do_GET()

    server = Server(("127.0.0.1", 0), partial(Handler, directory=str(STATIC)))
    Thread(target=server.serve_forever, daemon=True).start()
    fake, errors = Fake(), []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.on("pageerror", lambda error: errors.append(str(error)))

        def api(route):
            url = route.request.url.split("/api/")[-1]
            path, _, raw = url.partition("?")
            query = {k: v[0] for k, v in parse_qs(raw).items()}
            fake.headers[path] = route.request.headers
            answer = fake.answer(route.request.method, path, query, route.request.post_data_json if route.request.post_data else None)
            if answer is None:
                fake.hanging.append(route)  # Left unanswered, as a stuck server would.
                return
            status, data = answer
            route.fulfill(status=status, content_type="application/json", body=json.dumps(data))

        page.route("**/api/**", api)
        page.goto(f"http://127.0.0.1:{server.server_port}/ui/{request.param}")
        shots = os.environ.get("SMAKO_UI_SHOTS")

        def shot(name):
            if shots:
                page.screenshot(path=str(Path(shots) / f"{request.param}-{name}.png"), full_page=True)

        yield request.param, page, fake, shot
        browser.close()
    server.shutdown()
    assert not errors


def open_screen(name, page, screen):
    """The pantry and the account are a tab or a top link in A and buttons on the first screen in B."""
    if name == "c":
        page.goto(re.sub(r"#.*|$", f"#{screen}", page.url, count=1))
    else:
        page.locator("a.brand").click()
        page.get_by_role("button", name=re.compile("Skafferi" if screen == "skafferi" else "konto", re.IGNORECASE)).click()


def work_out_week(page):
    """The week is filled with suggestions, then the purchases are worked out once."""
    page.get_by_role("button", name=re.compile(r"^Fyll (veckan|på) med \d+ förslag")).click()
    page.locator(".sticky").get_by_role("button", name="Räkna ut inköpen").click()


def filled(fake):
    """What the page asked for when the week was filled."""
    return [body for _, path, body in fake.calls if path == "personal/suggestions" and body.get("fill")]


def add_potatoes(name, page):
    open_screen(name, page, "skafferi")
    expect(page.get_by_role("heading", name="Skafferi", level=1)).to_be_visible()
    page.get_by_label("Lägg till i skafferiet").fill("potatis 1 kg")
    # Saved at once as uncooked; nothing to answer first.
    page.get_by_role("button", name=re.compile("Potatis · 1 kg")).click()
    expect(page.locator(".pantry .item-name")).to_have_text("Potatis")
    expect(page.locator(".pantry .item-kind")).to_have_text("")


def list_in_b(page):
    page.locator("a.brand").click()
    page.get_by_role("button", name=re.compile("Bara handla")).click()
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    page.get_by_role("button", name="Nästa").click()


def plan_meat_dinners(name, page):
    if name == "c":
        page.goto(re.sub(r"#.*", "#mat", page.url))
        page.get_by_label("Ditt postnummer").fill("22350")
        page.get_by_role("button", name="Hitta butiker").click()
        page.get_by_role("radio", name=re.compile("^Kött")).click()
        work_out_week(page)
        expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
        page.goto(re.sub(r"#.*", "#handla", page.url))
    else:  # B works out a shopping list; the stand-in answers with the same plan.
        list_in_b(page)
        page.get_by_label("Lägg till vara").fill("tandborste 1 st")
        page.get_by_role("button", name=re.compile("Tandborste · 1 st")).click()
        page.get_by_role("button", name="Hitta billigaste butikerna").click()
        page.get_by_role("button", name="Visa handlingslistan").click()
    expect(page.get_by_role("heading", name="Handla", level=1)).to_be_visible()


def test_pantry_meat_choice_and_registered_purchase(ui):
    name, page, fake, shot = ui
    add_potatoes(name, page)
    shot("skafferi")
    saved = next(body for method, path, body in fake.calls if path == "personal/pantry")
    assert [(i["name"], i["quantity"], i["unit"], i.get("form"), i["product_key"]) for i in saved["items"]] == [("potatis", 1000, "g", None, None)]

    plan_meat_dinners(name, page)
    sent = next(body for method, path, body in fake.calls if path == "plans")
    assert [m["diet"] for m in sent["personal"]["meals"]] == (["meat"] if name == "c" else [])
    assert sent["personal"]["use_pantry"] is True and sent["personal"]["pantry_revision"] == fake.states["guest"]["revision"]
    expect(page.get_by_text("Från skafferiet, behöver inte köpas: potatis 600 g.")).to_be_visible()
    shot("handla")

    page.get_by_role("button", name="Jag har handlat").click()
    weighed = page.get_by_role("spinbutton", name=re.compile("Gul lök lösvikt"))
    expect(weighed).to_have_value("180")
    weighed.fill("210")
    shot("matt")
    page.get_by_role("button", name="Spara i skafferiet").click()
    expect(page.get_by_text("Inköpet ligger i skafferiet.")).to_be_visible()
    bought = next(body for method, path, body in fake.calls if path.endswith("/change"))
    assert bought["action"] == "purchase" and bought["measured_purchase_quantities"] == {"s1|p-lok|gul lök": 210}
    page.get_by_role("button", name="Öppna skafferiet").click()
    expect(page.locator(".pantry .item-name")).to_have_text(["Potatis", "Nötfärs", "Gul lök"])
    expect(page.locator(".pantry .item-kind").nth(1)).to_have_text("Bestämd vara")


def test_each_meal_has_its_own_distribution_weight_and_nutrition_like_personal(ui):
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    # Breakfasts appear only when added. A guest has three recipes, so one dinner makes room.
    expect(page.get_by_role("group", name="Frukost")).to_have_count(0)
    expect(page.get_by_role("button", name="Lägg till frukost")).to_be_disabled()
    page.get_by_role("button", name="Färre middagar").click()
    page.get_by_role("button", name="Lägg till frukost").click()
    breakfast = page.get_by_role("group", name="Frukost")
    expect(breakfast).to_be_visible()
    expect(page.get_by_role("button", name="Lägg till frukost")).to_have_count(0)

    page.get_by_role("button", name="Näringsvärden för middag: Standard").click()
    page.get_by_label("Minst protein, g per portion").fill("30")
    page.get_by_label("Högst energi, kcal per portion").fill("700")
    page.get_by_label("Minst kolhydrater, g per portion").fill("80")
    carbs = page.get_by_label("Högst kolhydrater, g per portion")
    carbs.fill("50")
    carbs.press("Tab")
    expect(page.get_by_text("Kolhydrater: Minst kan inte vara mer än Högst.").first).to_be_visible()
    shot("naring")
    carbs.fill("")
    carbs.press("Tab")
    # The fields keep what was typed; nothing was redrawn in between.
    expect(page.get_by_label("Minst protein, g per portion")).to_have_value("30")
    page.get_by_role("button", name="Klar").click()
    expect(page.get_by_role("button", name="Näringsvärden för middag: 3 egna val")).to_be_visible()

    # Portion weight is hidden until recipes state their ready weight (step 7, C1).
    expect(page.get_by_role("button", name=re.compile("^Portionsvikt"))).to_have_count(0)
    page.get_by_role("button", name="Fördelning för middag: Standard").click()
    page.get_by_label("Antal fisk och skaldjur").fill("1")
    page.get_by_label("Antal fisk och skaldjur").press("Tab")
    expect(page.get_by_text("1 av 2 måltider fördelade · 1 kvar")).to_be_visible()
    page.get_by_role("button", name="Klar").click()
    shot("maltider")

    work_out_week(page)
    expect(page.get_by_text("Per portion, uppskattat: 640 kcal · 38 g protein · 52 g kolhydrater · 30 g fett")).to_be_visible()
    sent = next(body for method, path, body in fake.calls if path == "plans")
    meals = sent["personal"]["meals"]
    assert [(m["meal_type"], m["count"], m["servings"]) for m in meals] == [("dinner", 2, 2), ("breakfast", 1, 1)]
    assert meals[0]["limits"] == {"min_protein_g": 30, "min_carbs_g": 80, "max_kcal": 700}
    # The kinds of dish steer the suggestions; the plan holds the dishes that were chosen.
    assert [(b["meal_type"], b["count"], b["distribution"]) for b in filled(fake)] == [("dinner", 2, {"fish": 1}), ("breakfast", 1, {})]
    assert meals[1]["limits"] == {}
    shot("naring-recept")


def test_searches_use_the_area_of_a_typed_postcode(ui):
    """A Lund postcode other than the area's own still finds Lund's products."""
    name, page, fake, _shot = ui
    page.goto(re.sub(r"#.*|$", "#lista" if name == "c" else "", page.url, count=1))
    if name == "b":
        page.get_by_role("button", name=re.compile("Bara handla")).click()
    page.get_by_label("Ditt postnummer").fill("22362")
    page.get_by_role("button", name="Hitta butiker").click()
    expect(page.get_by_text("Lund", exact=False).first).to_be_visible()
    if name == "b":
        page.get_by_role("button", name="Nästa").click()
    with page.expect_response(lambda r: "shopping-suggestions" in r.url) as searched:
        page.locator(".items input:visible").first.fill("kikärtor")
    assert "postal_code=22350" in searched.value.url
    asked = [q for path, q in fake.queries if path == "personal/shopping-suggestions"]
    assert asked and {q["postal_code"] for q in asked} == {"22350"}
def test_progress_runs_0_to_100_with_time_since_the_press_and_the_recipe_share_is_shown(ui):
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    fake.job = [{"stage": "queued", "progress": None, "engine": None}]
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    work_out_week(page)
    busy = page.locator(".busy")
    expect(busy.get_by_text(re.compile(r"^0:0\d sedan du tryckte$"))).to_be_visible()
    bar = busy.get_by_role("progressbar")
    expect(bar).to_have_attribute("aria-valuenow", re.compile(r"^[0-3]$"))
    # In the queue the planner's own clock has not started. Half the recipes are checked: the
    # bar glides to the middle of that stage's share (20-40 %) and never past its end.
    fake.job[0] = {"stage": "candidate_qualification", "progress": {"completed": 5, "total": 10, "unit": "recipes"}, "engine": {"elapsed_seconds": 4, "limit_seconds": 58}}
    expect(busy.get_by_text(re.compile(r"^3[01] %$"))).to_be_visible(timeout=12000)
    seen = []
    for _ in range(6):
        seen.append(int(bar.get_attribute("aria-valuenow")))
        page.wait_for_timeout(500)
    assert seen == sorted(seen) and 30 <= seen[0] and seen[-1] < 32, seen
    # The week search moves on with the time it takes, even without counted work.
    fake.job[0] = {"stage": "week_search", "progress": None, "engine": {"elapsed_seconds": 8, "limit_seconds": 58}}
    expect(bar).to_have_attribute("aria-valuenow", re.compile(r"^4[1-9]$"), timeout=8000)
    expect(busy.get_by_text("Smako räknar", exact=False)).to_have_count(0)
    expect(busy.locator(".busy-art svg")).to_be_visible()
    shot("progress")
    fake.job.clear()
    expect(busy).to_be_hidden(timeout=8000)
    expect(page.get_by_text("Ca 42,10 kr av 63,40 kr går till recepten")).to_be_visible()
    expect(page.get_by_role("img", name="66 procent av inköpet går till recepten")).to_be_visible()
    page.get_by_role("button", name="Till handlingslistan").click()
    expect(page.get_by_text("Ca 42,10 kr av 63,40 kr går till recepten")).to_be_visible()
    shot("andel")


def test_rice_by_name_is_not_enough_so_a_chosen_product_is_offered(ui):
    name, page, fake, shot = ui
    open_screen(name, page, "skafferi")
    page.get_by_label("Lägg till i skafferiet").fill("ris 1 kg")
    page.get_by_role("button", name=re.compile("Ris · 1 kg")).click()
    expect(page.get_by_text("Bara några recept kan använda ris när varan är skriven så här.")).to_be_visible()
    shot("ris")
    page.get_by_role("button", name=re.compile("Testmärket Basmatiris")).click()
    expect(page.locator(".pantry .item-kind")).to_have_text("Bestämd vara")
    saved = next(body for method, path, body in fake.calls if path == "personal/pantry")
    assert [(i["product_key"], i["quantity"], i["unit"]) for i in saved["items"]] == [("c" * 32, 1000, "g")]


def test_chickpeas_are_kept_as_the_drained_weight_of_the_chosen_can(ui):
    name, page, fake, shot = ui
    open_screen(name, page, "skafferi")
    page.get_by_label("Lägg till i skafferiet").fill("kikärtor 400 g")
    page.get_by_role("button", name=re.compile("Kikärtor · 400 g")).click()
    expect(page.get_by_text("Recepten använder kikärtor avrunnen, till exempel från burk.")).to_be_visible()
    page.get_by_role("button", name=re.compile("Testmärket Kikärtor")).click()
    expect(page.get_by_text("Testmärket Kikärtor · 230 g utan spad ligger i skafferiet.")).to_be_visible()
    shot("kikartor")
    saved = next(body for method, path, body in fake.calls if path == "personal/pantry")
    assert [(i["product_key"], i["quantity"], i["unit"]) for i in saved["items"]] == [("d" * 32, 230, "g")]


def test_account_is_created_and_left_inside_the_interface(ui):
    name, page, fake, shot = ui
    add_potatoes(name, page)
    open_screen(name, page, "konto")
    expect(page.get_by_role("heading", name="Logga in")).to_be_visible()
    shot("konto")
    page.get_by_role("button", name="Skapa ett konto").click()
    page.get_by_label("E-postadress").fill("test@example.com")
    page.get_by_label(re.compile("Lösenord")).fill("ett-langt-losenord")
    page.get_by_role("button", name="Skapa konto", exact=True).click()
    expect(page.get_by_label("Din återställningskod")).to_have_value("KOD-1234-5678")
    page.get_by_role("button", name="Jag har sparat koden").click()
    # The guest's pantry is offered to the new account, never moved without asking.
    expect(page.get_by_role("heading", name="Ta med det du gjorde som gäst?")).to_be_visible()
    assert not any(path == "account/migrate-guest" for _, path, _ in fake.calls)
    page.get_by_role("button", name="Ja, flytta till kontot").click()
    expect(page.get_by_role("heading", name="Du är inloggad")).to_be_visible()
    expect(page.get_by_role("button", name="Öppna skafferiet (1 vara)")).to_be_visible()
    if name == "c":
        expect(page.locator("#account")).to_have_text("Konto")
    shot("inloggad")
    page.get_by_role("button", name="Logga ut").click()
    expect(page.get_by_role("heading", name="Logga in")).to_be_visible()
    assert fake.owner == "guest"
    assert "finns i vanliga Smako" not in page.content()



def test_a_signed_in_member_can_choose_more_dinners_and_portions_than_a_guest(ui):
    """The account status carries guest_limits for members too; they must not cap a member."""
    name, page, fake, _shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    fake.owner = "account"
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.reload()
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    for _ in range(3):
        page.get_by_role("button", name="Fler middagar").click()
    for _ in range(2):
        page.get_by_role("button", name="Fler portioner").click()
    dinner = page.get_by_role("group", name="Middag")
    expect(dinner.get_by_role("group", name="Antal middagar")).to_contain_text("6")
    expect(dinner.get_by_role("group", name="Portioner per rätt")).to_contain_text("4")
    expect(page.get_by_text("Som gäst får du")).to_have_count(0)
    work_out_week(page)
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
    dinner_request = next(body for method, path, body in fake.calls if path == "plans")["personal"]["meals"][0]
    assert (dinner_request["count"], dinner_request["servings"]) == (6, 4)


def test_the_shopping_list_marks_goods_on_offer(ui):
    """Owner request 2026-11-20: show which goods are on offer."""
    name, page, fake, shot = ui
    fake.offers = True
    add_potatoes(name, page)
    plan_meat_dinners(name, page)
    expect(page.get_by_text("1 vara på kampanj, du sparar minst 10,00 kr.")).to_be_visible()
    expect(page.locator(".line-offer")).to_have_text("Medlemspris, 2 för 100 kr, t.o.m. 22/11, ord. 69,90 kr")
    expect(page.locator(".line.is-offer .line-name")).to_have_text("Nötfärs 12%")
    shot("kampanj")


def test_prices_borrowed_from_another_shop_are_shown_as_approximate(ui):
    """Owner decision 2026-12-30: Hemköp Solna Centrum has Hemköp Sundbyberg's ordinary prices."""
    name, page, fake, shot = ui
    fake.borrowed, fake.verification = True, "VERIFIED"
    add_potatoes(name, page)
    plan_meat_dinners(name, page)
    expect(page.locator(".line", has_text="Gul lök lösvikt").locator(".line-price")).to_have_text("ca 3,50 kr")
    expect(page.locator(".line", has_text="Nötfärs 12%").locator(".line-price")).to_have_text("59,90 kr")
    expect(page.locator(".store-sum")).to_have_text("ca 63,40 kr")
    expect(page.get_by_text("Vi har inte hyllpriserna i Testbutiken Lund. Priser med ”ca” kommer från Hemköp Sundbyberg och kan skilja sig lite.")).to_be_visible()
    expect(page.get_by_text("Varor som säljs per vikt har ett uppskattat pris")).to_have_count(0)
    assert page.evaluate("SmakoNext.totalText()").startswith("ca ")
    shot("borrowed-prices")


@pytest.mark.parametrize(("text", "shown"), [
    ("Färsk nötfärs; Kyld. Svensk. Latin: Bos taurus; Max 2 st/hushåll.", "Medlemspris, Max 2 st/hushåll, t.o.m. 22/11, ord. 69,90 kr"),
    ("MixMatchPricePromotion", "Medlemspris, t.o.m. 22/11, ord. 69,90 kr"),
    ("MATRIKET Nötfärs 1 kg 99.0 kr (2026-12-14–2026-12-20)", "Medlemspris, t.o.m. 22/11, ord. 69,90 kr"),
])
def test_the_shops_own_offer_codes_and_product_texts_are_not_shown(ui, text, shown):
    """QA 2026-12-18: codes, product texts and dates from the shops reached the list."""
    name, page, fake, _shot = ui
    fake.offers, fake.offer_text, fake.everyday = True, text, True
    add_potatoes(name, page)
    plan_meat_dinners(name, page)
    expect(page.locator(".line-offer")).to_have_text(shown)
    # The everyday price without an end is not marked as a campaign.
    expect(page.get_by_text("1 vara på kampanj, du sparar minst 10,00 kr.")).to_be_visible()

def test_toothbrush_is_saved_as_not_food_the_way_the_server_sees_it(ui):
    name, page, fake, _shot = ui
    if name == "c":
        page.goto(re.sub(r"#.*|$", "#lista", page.url, count=1))
    else:
        page.get_by_role("button", name=re.compile("Bara handla")).click()
        page.get_by_label("Ditt postnummer").fill("22350")
        page.get_by_role("button", name="Hitta butiker").click()
        page.get_by_role("button", name="Nästa").click()
    page.get_by_label("Lägg till vara").fill("tandborste 1 st")
    page.get_by_role("button", name=re.compile("Tandborste · 1 st")).click()
    expect(page.locator(".item-name").first).to_have_text("Tandborste")
    saved = next(body for method, path, body in fake.calls if path == "personal/shopping-list")
    assert [(i["query"], i["food"]) for i in saved["items"]] == [("tandborste", False)]


def test_staples_at_home_are_asked_and_not_bought(ui):
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    home = page.get_by_role("group", name="Har du hemma?")
    # Salt, pepper and rapeseed oil are ticked from the start; olive oil is not.
    expect(home.get_by_role("button", name="Salt", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(home.get_by_role("button", name="Olivolja")).to_have_attribute("aria-pressed", "false")
    home.get_by_role("button", name="Svartpeppar").click()
    # Owner 2026-11-22: "torkade kryddor" is not one thing (there are hundreds); no such choice.
    expect(home.get_by_role("button", name="Torkade kryddor")).to_have_count(0)
    expect(home.get_by_role("button", name="Svartpeppar")).to_have_attribute("aria-pressed", "false")
    shot("hemma")
    work_out_week(page)
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
    sent = next(body for method, path, body in fake.calls if path == "plans")
    assert sent["personal"]["staples_at_home"] == ["salt", "rapsolja"]
    page.goto(re.sub(r"#.*", "#handla", page.url))
    expect(page.get_by_text(re.compile("Har du hemma, behöver inte köpas: salt, rapsolja\\."))).to_be_visible()


def start_plan(name, page):
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    work_out_week(page)


def test_a_liked_dinner_shows_its_cost_and_a_cheaper_recipe(ui):
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    page.evaluate("""() => { const s = JSON.parse(localStorage.getItem("smako.next.v1") || "{}");
        s.settings = { ...(s.settings || {}), likes: ["potatis", "oxfilé"] }; localStorage.setItem("smako.next.v1", JSON.stringify(s)); }""")
    page.reload()
    start_plan(name, page)
    expect(page.get_by_text("Du gillar potatis · 22,00 kr dyrare än billigaste alternativet")).to_be_visible()
    expect(page.get_by_text("Vi hittade ingen middag med oxfilé som passar dina val.")).to_be_visible()
    sent = next(body for method, path, body in fake.calls if path == "plans")
    assert sent["personal"]["staples_at_home"] == ["salt", "svartpeppar", "rapsolja"]
    # The plan already carries the price: no second search.
    assert [path for method, path, body in fake.calls if path == "plans" or path.endswith("/change")] == ["plans"]
    page.get_by_role("button", name="Visa billigare recept").click()
    dialog = page.get_by_role("dialog", name="Billigare recept")
    expect(dialog.get_by_role("heading", name="Linsgryta med ris")).to_be_visible()
    expect(dialog.get_by_text("Hela inköpet blir 22,00 kr billigare.")).to_be_visible()
    shot("billigare")
    dialog.get_by_role("button", name="Byt till det här").click()
    expect(page.get_by_role("dialog", name="Billigare recept")).to_have_count(0)
    switched = [body for method, path, body in fake.calls if path.endswith("/change") and body.get("recipe_ids")]
    assert switched and switched[-1]["recipe_ids"] == {"dinner-1": "lins:1:a"} and switched[-1]["action"] == "replace"

def test_a_like_in_several_dinners_is_priced_against_the_week_without_it(ui):
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    page.evaluate("""() => { const s = JSON.parse(localStorage.getItem("smako.next.v1") || "{}");
        s.settings = { ...(s.settings || {}), likes: ["lök"] }; localStorage.setItem("smako.next.v1", JSON.stringify(s)); }""")
    page.reload()
    start_plan(name, page)
    expect(page.get_by_text("Du gillar lök · utan lök hade veckan kostat 18,00 kr mindre")).to_be_visible()
    # The cards name the like; the week line carries the price, since other dinners change too.
    expect(page.get_by_text("Du gillar lök", exact=True)).to_have_count(2)
    page.get_by_role("button", name="Visa veckan utan lök").click()
    dialog = page.get_by_role("dialog", name="Veckan utan lök")
    expect(dialog.get_by_role("heading", name="Bönsoppa")).to_be_visible()
    expect(dialog.get_by_text("i stället för lökpaj · 2 portioner")).to_be_visible()
    shot("vecka-utan")
    dialog.get_by_role("button", name="Byt till den här veckan").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    switched = [body for method, path, body in fake.calls if path.endswith("/change") and body.get("recipe_ids")]
    assert switched[-1]["recipe_ids"] == {"dinner-1": "lins:1:a", "dinner-2": "bon:1:a"}


def test_rice_can_be_named_by_kind_and_eggs_counted_by_size(ui):
    name, page, fake, shot = ui
    open_screen(name, page, "skafferi")
    page.get_by_label("Lägg till i skafferiet").fill("ris 1 kg")
    page.get_by_role("button", name=re.compile("Ris · 1 kg")).click()
    expect(page.get_by_text("Vilken sorts ris har du? Då kan recepten använda den.")).to_be_visible()
    page.get_by_role("button", name="Jasminris").click()
    expect(page.get_by_text("Jasminris · 1 kg ligger i skafferiet.")).to_be_visible()
    page.get_by_label("Lägg till i skafferiet").fill("ägg 6 st")
    page.get_by_role("button", name=re.compile("Ägg · 6 st")).click()
    expect(page.get_by_text(re.compile("Hur stora är äggen?"))).to_be_visible()
    shot("agg")
    page.get_by_role("button", name="Medium (M)").click()
    expect(page.get_by_text("Ägg · 6 st M, ungefär 306 g ligger i skafferiet.")).to_be_visible()
    saved = [body for method, path, body in fake.calls if path == "personal/pantry"][-1]
    assert [(i["name"], i["quantity"], i["unit"]) for i in saved["items"]] == [("jasminris", 1000, "g"), ("ägg", 306, "g")]


def test_store_list_stays_put_can_be_searched_and_hides_the_covered_online_shop(ui):
    name, page, fake, shot = ui
    fake.contexts = ([{"context_id": f"s{i}", "display_name": f"{'Willys' if i % 2 else 'Hemköp'} {i}", "address": f"Gatan {i}", "distance_km": i / 10}
                      for i in range(1, 15)]
                     + [{"context_id": "stora", "display_name": "Stora Coop Lund", "address": "Traktorvägen 2", "distance_km": 2.4,
                         "base_price_context_id": "online"},
                        {"context_id": "online", "display_name": "Coop Online Syd", "distance_km": None}])
    if name == "c":
        page.get_by_role("button", name=re.compile("^Var du handlar")).click()
    else:
        page.get_by_role("button", name=re.compile("Bara handla")).click()
    scope = page.get_by_role("dialog") if name == "c" else page
    scope.get_by_label("Ditt postnummer").fill("22350")
    scope.get_by_role("button", name="Hitta butiker").click()
    if name == "b":
        page.get_by_text("Välj butiker själv").click()
    boxes = page.locator(".store-list input")
    expect(boxes).to_have_count(16)
    # The whole municipality: Stora Coop stands in for the online shop that prices it.
    page.get_by_role("radio", name="Hela kommunen").click()
    expect(page.locator('.store-list input[data-store="online"]')).not_to_be_checked()
    expect(page.locator('.store-list input[data-store="stora"]')).to_be_checked()
    target = page.locator('.store-list input[data-store="s13"]')
    target.scroll_into_view_if_needed()
    before = target.bounding_box()["y"]
    target.evaluate("node => node.click()")  # No automatic scrolling by the test driver.
    page.wait_for_timeout(200)
    after = page.locator('.store-list input[data-store="s13"]')
    expect(after).not_to_be_checked()
    assert abs(after.bounding_box()["y"] - before) < 3  # The list did not jump back to the top.
    page.get_by_label("Sök butik").fill("hemkop 12")
    expect(page.locator(".store-list label:visible")).to_have_count(1)
    expect(page.locator(".store-list label:visible")).to_contain_text("Hemköp 12")
    shot("butikssok")
    page.get_by_label("Sök butik").fill("finns inte")
    expect(page.get_by_text("Ingen butik heter så. Prova ett annat ord.")).to_be_visible()


def test_meat_distribution_shows_only_meat_kinds_and_drops_old_counts(ui):
    """Owner report 2026-11-19: Kött with 1 vegetarian and 1 fish left from Allt blocked the plan."""
    name, page, fake, shot = ui
    if name != "c":
        return
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    page.get_by_role("button", name="Fördelning för middag: Standard").click()
    for label in ("Antal vegetariskt", "Antal fisk och skaldjur"):
        page.get_by_label(label).fill("1")
        page.get_by_label(label).press("Tab")
    page.get_by_role("button", name="Klar").click()
    page.get_by_role("radio", name=re.compile("^Kött")).click()
    page.get_by_role("button", name=re.compile("^Fördelning för middag")).click()
    expect(page.get_by_label("Antal vegetariskt")).to_have_count(0)
    expect(page.get_by_label("Antal fisk och skaldjur")).to_have_count(0)
    page.get_by_label("Antal kyckling").fill("1")
    page.get_by_label("Antal kyckling").press("Tab")
    expect(page.get_by_text("1 av 3 måltider fördelade · 2 kvar")).to_be_visible()
    page.get_by_role("button", name="Klar").click()
    shot("kott-fordelning")
    work_out_week(page)
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
    sent = next(body for method, path, body in fake.calls if path == "plans")
    assert sent["personal"]["meals"][0]["diet"] == "meat" and filled(fake)[0]["distribution"] == {"chicken": 1}


def test_number_of_ingredients_is_chosen_under_more_choices_and_keeps_the_time_limit(ui):
    """Owner decision 2026-11-20: "Fler val" chooses how many ingredients; "Tid i köket" can ask for more."""
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    expect(page.get_by_role("radio", name=re.compile("^Gärna mer"))).to_be_visible()
    page.get_by_role("radio", name=re.compile("^Snabbt")).click()
    page.get_by_role("button", name="Antal ingredienser: Spelar ingen roll").click()
    page.get_by_role("radio", name=re.compile("^Många")).click()
    expect(page.get_by_text("Gäller i stället för antalet som Tid i köket väljer.")).to_be_visible()
    shot("ingredienser")
    page.get_by_role("button", name="Klar").click()
    expect(page.get_by_role("button", name="Antal ingredienser: Många")).to_be_visible()
    work_out_week(page)
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
    dinner = next(body for method, path, body in fake.calls if path == "plans")["personal"]["meals"][0]["recipe_choices"]
    assert (dinner["max_active_minutes"], dinner["min_ingredients"], dinner["max_ingredients"]) == (30, 13, None)


def test_more_in_the_kitchen_asks_for_more_ingredients_without_a_time_limit(ui):
    name, page, fake, _shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    page.get_by_role("radio", name=re.compile("^Gärna mer")).click()
    work_out_week(page)
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
    dinner = next(body for method, path, body in fake.calls if path == "plans")["personal"]["meals"][0]["recipe_choices"]
    assert (dinner["max_active_minutes"], dinner["min_ingredients"], dinner["max_ingredients"]) == (None, 13, None)


def test_a_failed_plan_error_stays_on_its_own_tab(ui):
    """QA 2026-12-02: the error from a failed plan followed the user to every other tab."""
    name, page, fake, _shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    fake.plan_error = "Vi hittar inte varor till recepten i de valda butikerna. Välj fler butiker."
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    page.get_by_label("Ditt postnummer").fill("22350")
    page.get_by_role("button", name="Hitta butiker").click()
    expect(page.get_by_role("radio", name=re.compile("^Gärna mer"))).to_be_visible()
    work_out_week(page)
    expect(page.get_by_role("alert")).to_contain_text("Välj fler butiker.")
    page.locator('.tabs a[data-tab="lista"]').click()
    expect(page.get_by_text("Välj fler butiker.")).to_have_count(0)
    page.locator('.tabs a[data-tab="mat"]').click()
    expect(page.get_by_text("Välj fler butiker.")).to_have_count(0)


def test_the_start_page_is_d_unless_admin_chose_another_and_old_bookmarks_find_their_screen():
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path == "/personal":
                self.send_response(302)
                self.send_header("Location", "/")
                return self.end_headers()
            self.path = "/next/d.html" if self.path == "/" else re.sub(r"^/ui/([b-d]).*", r"/next/\1.html", self.path).replace("/static/", "/")
            return super().do_GET()

    server = Server(("127.0.0.1", 0), partial(Handler, directory=str(STATIC)))
    Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.route("**/api/**", lambda route: route.fulfill(status=503, content_type="application/json", body="{}"))
        for stored in (None, "a", "standard"):  # The last two are interfaces that are gone.
            if stored:
                page.evaluate("value => localStorage.setItem('smako.ui', value)", stored)
            page.goto(f"{base}/")
            expect(page.get_by_role("heading", name="Vad vill du göra?")).to_be_visible()
            assert page.url == f"{base}/"
        for earlier, screen in (("account", "konto"), ("pantry", "skafferi"), ("plan=0123456789abcdef", "mat")):
            page.goto("about:blank")
            page.goto(f"{base}/personal#{earlier}")
            page.wait_for_url(f"{base}/#{screen}")
        page.evaluate('localStorage.setItem("smako.ui", "c")')
        page.goto("about:blank")
        page.goto(f"{base}/personal#account")
        page.wait_for_url(f"{base}/ui/c#konto")
        browser.close()
    server.shutdown()


def test_a_found_recipe_goes_to_the_shopping_list_or_the_plan(ui):
    """Owner request 2026-11-27: search recipes, add to the shopping list or the meal plan."""
    name, page, fake, shot = ui
    if name == "c":
        page.goto(re.sub(r"#.*|$", "#lista", page.url, count=1))
    else:
        page.get_by_role("button", name=re.compile("Bara handla")).click()
        page.get_by_label("Ditt postnummer").fill("22350")
        page.get_by_role("button", name="Hitta butiker").click()
        page.get_by_role("button", name="Nästa").click()
    page.get_by_label("Sök recept").fill("lasagne")
    page.get_by_role("button", name="Sök", exact=True).click()
    expect(page.get_by_role("heading", name="Lasagne al forno")).to_be_visible()
    expect(page.get_by_text("Skapa en matplan först")).to_be_visible()
    page.get_by_role("button", name="Lägg i inköpslistan").click()
    expect(page.get_by_text(re.compile("1 vara från Lasagne al forno ligger nu i inköpslistan"))).to_be_visible()
    saved = [body for method, path, body in fake.calls if path == "personal/shopping-list"][-1]
    assert [(i["query"], i["quantity"], i["unit"]) for i in saved["items"]] == [("blandfärs", 400, "g")]
    shot("recipe-search-list")
    if name == "b":
        return  # B shows the same search on the recipe step; the plan path is covered in A.
    plan_meat_dinners(name, page)
    page.goto(re.sub(r"#.*", "#mat", page.url))
    page.get_by_label("Sök recept").fill("lasagne")
    page.get_by_role("button", name="Sök", exact=True).click()
    page.get_by_label("Var i planen").select_option(label="I stället för dag 1: Pannbiff med lök och potatis")
    page.get_by_role("button", name="Lägg i matplanen").click()
    for _ in range(50):
        if any(path.endswith("/change") for _, path, _ in fake.calls):
            break
        page.wait_for_timeout(100)
    edit = [body for method, path, body in fake.calls if path.endswith("/change")][-1]
    assert edit["action"] == "edit" and edit["slot_id"] == "dinner-1" and edit["recipe"]["name"] == "Lasagne al forno"


def wait_for_hanging_start(page, fake):
    """Fast-forward only once the start is on its way, so its timer is set."""
    for _ in range(100):
        if fake.hanging:
            return
        page.wait_for_timeout(50)
    raise AssertionError("the plan was never started")


def test_a_calculation_can_be_stopped_and_the_server_is_told(ui):
    """Owner request 2026-12-20: "Man ska kunna avbryta"."""
    name, page, fake, _shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    fake.job = [{"stage": "week_search", "progress": None, "engine": {"elapsed_seconds": 3, "limit_seconds": 58}}]
    start_plan(name, page)
    busy = page.locator(".busy")
    expect(busy.get_by_text("Sätter ihop måltiderna", exact=False)).to_be_visible()
    with page.expect_request(lambda r: r.method == "DELETE" and r.url.endswith("/api/plan-jobs/j1")):
        busy.get_by_role("button", name="Avbryt").click()
    expect(busy).to_be_hidden(timeout=8000)
    expect(page.get_by_text("Du avbröt beräkningen.")).to_be_visible()
    expect(page.get_by_text("tog för lång tid", exact=False)).to_have_count(0)


def test_a_start_the_server_never_answers_gives_up_and_says_so(ui):
    """QA 2026-12-02: the page stayed at 0 % "Skickar till Smako" for minutes."""
    name, page, fake, _shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    fake.hang = True
    page.clock.install()
    start_plan(name, page)
    busy = page.locator(".busy")
    expect(busy.get_by_text("Skickar till Smako.")).to_be_visible()
    wait_for_hanging_start(page, fake)
    page.clock.fast_forward("00:21")
    expect(page.get_by_text("Smako svarar inte just nu. Försök igen om en stund.")).to_be_visible()
    expect(busy).to_be_hidden()
    request_id = fake.headers["plans"].get("x-request-id", "")
    assert re.fullmatch(r"[A-Za-z0-9._-]{8,64}", request_id)
    assert f"plan-job-requests/{request_id}" in fake.headers  # It looked for an accepted start first.
    for route in fake.hanging:
        route.abort()


def test_a_start_whose_answer_was_lost_is_found_by_its_request_id(ui):
    name, page, fake, _shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    fake.hang, fake.accepted = True, True
    page.clock.install()
    start_plan(name, page)
    wait_for_hanging_start(page, fake)
    page.clock.fast_forward("00:21")
    expect(page.locator(".busy")).to_be_hidden(timeout=8000)
    expect(page.get_by_text("Smako svarar inte", exact=False)).to_have_count(0)
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
    for route in fake.hanging:
        route.abort()


def test_an_item_no_store_sells_is_said_so_and_named_after_the_count(ui):
    """QA 2026-12-02: "xyzqq 500 g" was added, then left out of the result without a word."""
    name, page, fake, _shot = ui
    add_potatoes(name, page)  # The meal plan below, as in the other tests.
    if name == "c":
        page.goto(re.sub(r"#.*|$", "#lista", page.url, count=1))
    else:
        page.locator("a.brand").click()
        page.get_by_role("button", name=re.compile("Bara handla")).click()
        page.get_by_label("Ditt postnummer").fill("22350")
        page.get_by_role("button", name="Hitta butiker").click()
        page.get_by_role("button", name="Nästa").click()
    page.get_by_label("Lägg till vara").fill("xyzqq")
    expect(page.get_by_text("Vi hittar ingen vara som heter ”xyzqq” i butikerna. Prova ett annat ord.")).to_be_visible()
    expect(page.get_by_text("Skriv också hur mycket", exact=False)).to_have_count(0)
    page.get_by_label("Lägg till vara").fill("xyzqq 500 g")
    expect(page.get_by_role("button", name=re.compile("Xyzqq · 500 g.*Lägg till ändå"))).to_be_visible()
    fake.missing = [{"id": "x1", "name": "xyzqq", "quantity": 500, "unit": "g", "reason": "Vi hittar ingen vara att köpa för xyzqq."},
                    {"id": "x2", "name": "makrill", "quantity": 125, "unit": "g", "reason": "", "sold_as": "makrill i tomatsås"}]
    plan_meat_dinners(name, page)
    expect(page.get_by_text("Hittade ingen vara för xyzqq, makrill. Resten av listan är räknad. Prova ett annat ord för dem. "
                            "Dina butiker har bara makrill i tomatsås, skriv det om du vill ha det.")).to_be_visible()



def test_a_recipe_from_a_link_is_put_in_the_plan_with_unknown_prices(ui):
    """Owner decision 2026-12-06: a recipe from a link is always added; rows without an amount get an unknown price."""
    name, page, fake, shot = ui
    if name == "b":
        return  # The dialog is shared (core.js); A is the default interface.
    page.goto(re.sub(r"#.*|$", "#mat", page.url, count=1))
    plan_meat_dinners(name, page)
    page.goto(re.sub(r"#.*", "#mat", page.url))
    page.get_by_role("button", name="Recept från en länk").first.click()
    dialog = page.get_by_role("dialog", name="Recept från en länk")
    dialog.get_by_label("Länk till receptet").fill("https://example.com/x")
    dialog.get_by_role("button", name="Hämta ingredienserna").click()
    expect(dialog.get_by_text("Länken går inte till en receptsida som Smako kan läsa.")).to_be_visible()
    dialog.get_by_label("Länk till receptet").fill("https://www.koket.se/kottbullar")
    dialog.get_by_role("button", name="Hämta ingredienserna").click()
    expect(dialog.get_by_label("Receptnamn")).to_have_value("Köttbullar med potatismos")
    expect(dialog.get_by_text("2 av 5 ingredienser fick en mängd.", exact=False)).to_be_visible()
    expect(dialog.get_by_text("Köps på Systembolaget och finns inte med i inköpslistan: rödvin.")).to_be_visible()
    expect(dialog.get_by_text("Efter smak, räknas som något du har hemma: salt.")).to_be_visible()
    expect(dialog.get_by_label("Var i planen")).to_have_value("dinner-1")
    shot("link-recipe")
    dialog.get_by_role("button", name="Lägg i matplanen").click()
    expect(dialog.get_by_text("Välj en vara på varje sådan rad.", exact=False)).to_be_visible()
    dialog.get_by_role("button", name="havredryck").click()
    dialog.get_by_role("button", name="Lägg i matplanen").click()
    for _ in range(50):
        if any(path.endswith("/change") for _, path, _ in fake.calls):
            break
        page.wait_for_timeout(100)
    edit = [body for method, path, body in fake.calls if path.endswith("/change")][-1]
    assert edit["action"] == "edit" and edit["slot_id"] == "dinner-1"
    recipe = edit["recipe"]
    # A guest plans at most two portions: the recipe for four is counted down (2026-12-10).
    assert recipe["name"] == "Köttbullar med potatismos" and recipe["servings"] == 2
    assert recipe["source"] == LINK_DRAFT["source"] and recipe["instructions"] == LINK_DRAFT["instructions"]
    assert [(i["name"], i["quantity"], i["unit"]) for i in recipe["ingredients"]] == [("blandfärs", 250, "g"), ("havredryck", 100, "ml")]
    assert recipe["unpriced"] == [{"name": "lingonsylt", "text": "1 burk lingonsylt"}]
    # As a new dinner from the recipe search.
    page.get_by_role("button", name="Lägg till recept från en länk").click()
    dialog = page.get_by_role("dialog", name="Recept från en länk")
    dialog.get_by_label("Länk till receptet").fill("https://www.koket.se/kottbullar")
    dialog.get_by_role("button", name="Hämta ingredienserna").click()
    dialog.get_by_role("button", name="mjölk", exact=True).click()
    dialog.get_by_label("Var i planen").select_option("new")
    dialog.get_by_role("button", name="Lägg i matplanen").click()
    for _ in range(50):
        if sum(path.endswith("/change") for _, path, _ in fake.calls) > 1:
            break
        page.wait_for_timeout(100)
    added = [body for method, path, body in fake.calls if path.endswith("/change")][-1]
    assert added["action"] == "add_recipe" and added["recipe"]["ingredients"][1]["name"] == "mjölk"


def open_map(page):
    page.evaluate("localStorage.setItem('smako.next.v1', JSON.stringify({postcode: '22350'}))")
    page.goto(re.sub(r"#.*|$", "#karta", page.url, count=1))
    page.reload()
    expect(page.get_by_role("heading", name="Kampanjer nära dig")).to_be_visible(timeout=15000)


def test_a_campaign_on_the_map_becomes_a_meal_bought_in_that_shop(ui):
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    open_map(page)
    expect(page.get_by_text("2 butiker i Lund.")).to_be_visible()
    expect(page.get_by_text("Vi vet inte var Butiken utan plats ligger")).to_be_visible()
    expect(page.get_by_text("Siffran visar hur många kampanjer butiken har.")).to_be_visible()
    shot("map")
    page.locator(".map-list").get_by_role("button", name=re.compile("Butiken utan plats.*bara kampanjpriser")).click()
    few = page.get_by_role("dialog", name="Butiken utan plats")
    expect(few.get_by_text("Smako har bara kampanjpriserna i den här butiken.")).to_be_visible()
    shot("map-offers-only")
    few.get_by_role("button", name="Stäng").click()
    page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund")).click()
    sheet = page.get_by_role("dialog", name="Testbutiken Lund")
    expect(sheet.get_by_text("Smako har bara kampanjpriserna")).to_have_count(0)
    offer = sheet.get_by_role("button", name=re.compile("Laxfilé"))
    expect(offer).to_contain_text("79,90 kr")
    expect(offer).to_contain_text("ord. 109,00 kr")
    expect(offer).to_contain_text("1 recept för dig")
    expect(sheet.get_by_role("heading", name="Fler kampanjer (1)")).to_be_visible()  # Open from the start.
    expect(page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund"))).to_contain_text("2 kampanjer · 1 med recept")
    expect(sheet.get_by_role("button", name=re.compile("Kaffe"))).to_contain_text("2 för 99,00 kr")
    shot("map-shop")
    offer.click()
    item = page.get_by_role("dialog", name="Laxfilé")
    expect(item.get_by_text("2 recept visas inte eftersom de inte passar dina matval.")).to_be_visible()
    first = item.locator(".map-recipe").first
    expect(first).to_contain_text("Ca 38 kr per portion")
    expect(first).to_contain_text("Att handla för 2 portioner: ca 95 kr")
    asked = [body for _, path, body in fake.calls if path == "store-map/recipes"][-1]
    assert asked["sort"] == "fit" and "salt" in asked["at_home"]
    cheapest = item.get_by_role("menuitemradio", name="Billigast per portion")
    expect(cheapest).to_have_count(0)
    item.get_by_role("button", name="Sortera").click()
    shot("map-sort")
    cheapest.click()
    expect(first).to_contain_text("Laxsoppa")
    expect(item.get_by_role("button", name="Sortera: billigast")).to_have_attribute("aria-expanded", "false")
    expect(cheapest).to_have_count(0)
    expect(first).to_contain_text("ca 88 kr, med 2 förpackningar av kampanjvaran")
    shot("map-prices")
    item.get_by_role("button", name="Lägg till Ugnsbakad lax").click()
    expect(item.get_by_role("button", name="Ta bort Ugnsbakad lax")).to_have_text("Tillagt")
    shot("map-offer")
    item.get_by_role("button", name="Visa matplan").click()
    expect(page.get_by_text("Laxfilé köps på Testbutiken Lund")).to_be_visible()
    shot("map-picks")
    page.locator(".picks").get_by_role("button", name="Räkna ut inköpen").click()
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
    sent = next(body for _, path, body in fake.calls if path == "plans")["personal"]
    [slot], [pick] = sent["slots"], sent["store_picks"]
    assert slot["recipe"]["name"] == "Lasagne al forno" and pick["slot_id"] == slot["id"]
    assert (pick["store_id"], pick["product_key"], pick["ingredient"]) == ("s1", "e" * 32, "lax")
    expect(page.get_by_text("valt recept från kartan")).to_have_count(0)


def pick_salmon(page, first=True):
    if first:
        open_map(page)
    else:  # Keeps the plan saved in the browser.
        page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund")).click()
    page.get_by_role("dialog", name="Testbutiken Lund").get_by_role("button", name=re.compile("Laxfilé")).click()
    item = page.get_by_role("dialog", name="Laxfilé")
    item.get_by_role("button", name="Lägg till Ugnsbakad lax").click()
    item.get_by_role("button", name="Visa matplan").click()


def test_the_map_says_whose_prices_a_shop_borrows(ui):
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    fake.borrowed = True
    open_map(page)
    page.locator(".map-list").get_by_role("button", name=re.compile("Butiken utan plats")).click()
    shop = page.get_by_role("dialog", name="Butiken utan plats")
    expect(shop.get_by_text("Kampanjerna är butikens egna. Övriga priser är ungefärliga och kommer från Hemköp Sundbyberg.")).to_be_visible()
    expect(shop.get_by_text("Smako har bara kampanjpriserna")).to_have_count(0)
    shot("map-borrowed-prices")


def test_a_new_visitor_sees_the_south_and_finds_shops_by_zooming_or_by_position(ui):
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    expect(page.get_by_text(re.compile("Smako har kampanjer från 1 butik i Lund. Zooma in"))).to_be_visible(timeout=15000)
    asked = next(body for _, path, body in fake.calls if path == "store-map/all")
    assert "postal_code" not in asked
    expect(page.locator(".map-stage")).to_be_visible()
    expect(page.get_by_role("button", name="Ange postnummer")).to_be_visible()
    expect(page.locator(".map-screen[data-map]")).to_be_attached()
    if page.locator(".map-screen[data-map=drawn]").count():
        # The whole south is in view: the town first, its shops after zooming in.
        expect(page.locator(".map-list").get_by_role("heading", name="Orterna")).to_be_visible()
        shot("map-south")
        page.context.grant_permissions(["geolocation"])
        page.context.set_geolocation({"latitude": 55.705, "longitude": 13.195})
        page.get_by_role("button", name="Visa var jag är").click()
        expect(page.get_by_role("img", name="Du är här")).to_be_attached()
        expect(page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund.*m ·"))).to_be_visible()
        shot("map-located")
    page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund")).click()
    expect(page.get_by_role("dialog", name="Testbutiken Lund").get_by_role("button", name=re.compile("Laxfilé"))).to_be_visible()
    store = next(body for _, path, body in fake.calls if path == "store-map/store")
    assert store["postal_code"] == "22350"


def test_towns_that_would_cover_each_other_share_a_marker_and_the_north_can_be_reached(ui):
    name, page, _fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    towns = [("22350", "Lund", 55.70, 13.19, 1), ("21120", "Malmö", 55.60, 13.00, 3), ("25220", "Helsingborg", 56.05, 12.70, 2), ("41106", "Göteborg", 57.70, 11.97, 1),
             ("35230", "Växjö", 56.88, 14.81, 1), ("60224", "Norrköping", 58.59, 16.18, 1), ("97231", "Luleå", 65.58, 22.15, 2)]
    stores = [{"store_id": f"{code}-{n}", "name": f"Butiken {town} {n}", "logo": "willys", "latitude": lat + n / 200, "longitude": lon, "address": "Storgatan 1", "campaigns": 2,
               "with_recipes": 0, "valid_to": None, "offers_only": False, "distance_km": None, "postal_code": code} for code, town, lat, lon, count in towns for n in range(count)]
    areas = [{"area_postal_code": code, "area_name": town, "latitude": lat, "longitude": lon, "stores": count} for code, town, lat, lon, count in towns]
    page.route("**/api/store-map/all", lambda route: route.fulfill(json={"recipes_ready": True, "areas": areas, "stores": stores}))
    page.locator("nav.tabs").get_by_role("link", name="Karta").click()
    expect(page.get_by_text("Smako har kampanjer från 11 butiker i 7 kommuner.")).to_be_visible(timeout=15000)  # Not seven names.
    expect(page.locator(".map-screen[data-map]")).to_be_attached()
    if not page.locator(".map-screen[data-map=drawn]").count():
        pytest.skip("no map in this browser")
    south = page.get_by_role("button", name="Malmö, Helsingborg och Lund, 6 butiker. Zooma in")
    expect(south).to_have_text("Malmö m.fl. · 6 butiker")
    boxes = [marker.bounding_box() for marker in page.locator(".pin.town").all()]
    assert not any(a["x"] < b["x"] + b["width"] and b["x"] < a["x"] + a["width"] and a["y"] < b["y"] + b["height"] and b["y"] < a["y"] + a["height"]
                   for i, a in enumerate(boxes) for b in boxes[i + 1:])
    shop = page.locator(".pin:not(.town)")
    expect(shop).to_have_count(0)
    shot("map-towns")
    south.dispatch_event("click")  # The towns come apart.
    expect(page.locator(".pin.town", has_text="Helsingborg · 2 butiker")).to_be_attached()
    page.locator(".map-list").get_by_role("button", name=re.compile("Luleå")).click()
    expect(page.locator(".map-list").get_by_role("button", name=re.compile("Butiken Luleå"))).to_have_count(2)
    expect(shop).to_have_count(2)  # Only the shops in view are on the map.
    expect(page.locator(".pin.town")).to_have_count(0)
    shot("map-north")


def test_campaign_picks_can_start_a_new_plan_when_one_exists(ui):
    name, page, fake, _shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    pick_salmon(page)
    page.locator(".picks").get_by_role("button", name="Räkna ut inköpen").click()
    expect(page.get_by_role("heading", name="Din matplan", exact=True)).to_be_visible()
    pick_salmon(page, first=False)
    expect(page.get_by_role("button", name="Lägg till och räkna om inköpen")).to_be_visible()
    expect(page.get_by_text("En ny matplan ersätter den du har nu.")).to_be_visible()
    page.get_by_role("button", name="Skapa en ny matplan med receptet").click()
    expect(page.get_by_text("valt recept från kartan")).to_have_count(0)
    assert len([1 for _, path, _ in fake.calls if path == "plans"]) == 2


def test_mina_matval_follow_to_the_map_and_mark_recipes_from_other_sites(ui):
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    page.evaluate("localStorage.setItem('smako.next.v1', JSON.stringify({postcode: '22350'}))")
    page.goto(re.sub(r"#.*|$", "#matval", page.url, count=1))
    page.reload()
    page.get_by_role("button", name="+ mjölk").click()
    expect(page.get_by_text("Sparat.")).to_be_visible()
    # On a slow connection nothing can be chosen before the saved choices are read.
    page.route("**/api/personal/state", lambda route: (page.wait_for_timeout(600), route.fallback()))
    page.reload()
    page.get_by_role("button", name="Ta bort mjölk").click()
    page.get_by_role("button", name="+ mjölk").click()
    expect(page.get_by_text("Sparat.")).to_be_visible()
    page.unroute("**/api/personal/state")
    # The screen is drawn again while a choice is being saved: the choice is still shown.
    page.route("**/api/shopping-location**", lambda route: (page.wait_for_timeout(700), route.fallback()))
    page.route("**/api/personal/food-choices", lambda route: (page.wait_for_timeout(1500), route.fallback()))
    page.reload()
    page.get_by_role("button", name="+ soja").click()
    expect(page.get_by_role("button", name="Ta bort soja")).to_be_visible()
    page.wait_for_timeout(2500)
    expect(page.get_by_role("button", name="Ta bort soja")).to_be_visible()
    page.get_by_role("button", name="Ta bort soja").click()
    expect(page.get_by_text("Sparat.")).to_be_visible()
    page.unroute("**/api/shopping-location**")
    page.unroute("**/api/personal/food-choices")
    page.get_by_role("radio", name=re.compile("Fisk och vegetariskt")).click()
    expect(page.get_by_role("radio", name=re.compile("Fisk och vegetariskt"))).to_have_attribute("aria-checked", "true")
    shot("food")
    page.goto(re.sub(r"#.*", "#mat", page.url))
    expect(page.get_by_text("skiljer sig från Mina matval")).to_have_count(0)
    page.get_by_role("radio", name=re.compile("^Veganskt")).click()
    expect(page.get_by_text("Dina val här skiljer sig från Mina matval.")).to_be_visible()
    page.get_by_role("button", name="Använd mina matval").click()
    expect(page.get_by_text("skiljer sig från Mina matval")).to_have_count(0)
    page.goto(re.sub(r"#.*", "#karta", page.url))
    page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund")).click()
    page.get_by_role("button", name=re.compile("Laxfilé")).click()
    item = page.get_by_role("dialog", name="Laxfilé")
    expect(item.get_by_text("Kontrollera själv: mjölk.")).to_be_visible()
    choices = [body for _, path, body in fake.calls if path == "store-map/recipes"][-1]["choices"]
    assert choices["diet"] == "pescetarian" and choices["allergies"] == ["mjölk"]


@pytest.mark.parametrize("read_first", [True, False])
def test_a_recipe_from_another_site_is_read_before_it_is_chosen_on_the_map(ui, read_first):
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    open_map(page)
    page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund")).click()
    page.get_by_role("button", name=re.compile("Laxfilé")).click()
    card = page.locator(".map-recipe", has_text="Lax med senap")
    if read_first:  # Then the page is not read again when the recipe is added.
        assert not [1 for _, path, _ in fake.calls if path == "store-map/linked-recipe"]
        page.get_by_role("button", name="Visa ingredienser och pris för Lax med senap").click()
        expect(card).to_contain_text("5 ingredienser · 45 min · Från Köket")
        expect(card).to_contain_text("Minst ca 24 kr per portion")
        expect(card).to_contain_text("Att handla för 2 portioner: minst ca 140 kr")
        expect(card).to_contain_text("2 ingredienser saknar pris: lingonsylt, mjölk.")
        expect(card).to_contain_text("Smako hittar inte kampanjvaran bland ingredienserna")
        expect(card.get_by_text("250 g blandfärs")).to_be_visible()  # Two portions of a recipe for four.
        expect(card.get_by_role("link", name="Laga efter receptet hos Köket")).to_have_attribute("href", "https://www.koket.se/lax")
        card.scroll_into_view_if_needed()
        shot("map-linked")
    page.get_by_role("button", name="Lägg till Lax med senap").click()
    expect(page.get_by_role("heading", name=re.compile("^Ingredienser \\("))).to_be_visible()
    asked = [body for _, path, body in fake.calls if path == "store-map/linked-recipe"]
    assert [(body["url"], body["servings"]) for body in asked] == [("https://www.koket.se/lax", 2)]  # Read once, whichever button came first.
    page.get_by_role("button", name="mjölk", exact=True).click()
    page.get_by_role("button", name="Välj receptet").click()
    expect(page.get_by_text("1 recept valt")).to_be_visible()
    page.get_by_role("button", name="Visa matplan").click()
    expect(page.get_by_text("Köttbullar med potatismos")).to_be_visible()


def test_recipes_from_other_sites_look_like_smakos_own_when_they_are_read_ahead_of_time(ui):
    """Owner decision 2027-01-01."""
    name, page, fake, shot = ui
    if name == "b":
        pytest.skip(LIST_ONLY)
    fake.read_ahead = True
    open_map(page)
    page.locator(".map-list").get_by_role("button", name=re.compile("Testbutiken Lund")).click()
    page.get_by_role("button", name=re.compile("Laxfilé")).click()
    card = page.locator(".map-recipe", has=page.get_by_role("heading", name="Laxpasta"))
    expect(card).to_contain_text("4 ingredienser · 30 min · Från Arla")
    expect(card).to_contain_text("Minst ca 29 kr per portion")
    expect(page.get_by_role("dialog", name="Laxfilé")).to_contain_text("3 recept visas inte eftersom de inte passar dina matval.")
    card.get_by_text("Visa ingredienserna").click()
    expect(card.locator(".ingredients li")).to_have_text(
        ["Såsen", "300 g lax", re.compile("^60 g pasta.*I receptet: 3 dl pasta \\(4 portioner\\)"), re.compile("^1 krm salt.*Gäller 4 portioner"), re.compile("^1 burk sylt.*Gäller 4 portioner")])
    card.scroll_into_view_if_needed()
    shot("map-read-ahead")
    # The sort button puts them in order of price too.
    names = page.locator(".offer-recipes .offer-recipes h4")
    expect(names).to_have_text(["Laxpasta", "Laxgryta", "Lax med senap"])
    page.get_by_role("button", name=re.compile("^Sortera")).click()
    page.get_by_role("menuitemradio", name="Billigast per portion").click()
    expect(names).to_have_text(["Laxgryta", "Laxpasta", "Lax med senap"])
    # One press, no form, and no page is read.
    page.get_by_role("button", name="Lägg till Laxpasta").click()
    expect(page.get_by_role("button", name="Ta bort Laxpasta")).to_be_visible()
    expect(page.get_by_role("heading", name=re.compile("^Ingredienser \\("))).to_have_count(0)
    assert not [1 for _, path, _ in fake.calls if path in {"store-map/linked-recipe", "personal/recipe-from-link"}]
    # It can still be changed, and stays one recipe.
    card.get_by_text("Visa ingredienserna").click()
    page.get_by_role("button", name="Ändra ingredienserna i Laxpasta").click()
    form = page.get_by_role("dialog", name="Recept från en länk")
    form.get_by_label("Receptnamn").fill("Vår laxpasta")
    form.get_by_role("button", name="Välj receptet").click()
    expect(page.get_by_text("1 recept valt")).to_be_visible()
    page.get_by_role("button", name="Visa matplan").click()
    expect(page.get_by_text("Vår laxpasta").first).to_be_visible()
