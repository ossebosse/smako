r"""Price one library recipe per chain and municipality on a running Smako (read-only).

Owner request 2026-12-11: "priser för lasagnen per butikskedja, per kommun".
Creates guest plans only (no account, no purchase); every store of each chain
is tried alone and the cheapest complete basket is the chain's price. A chain
without one shows the store's own reason. Run it after a beta release:

    .venv\Scripts\python.exe -X utf8 scripts\chain_recipe_check.py
    .venv\Scripts\python.exe -X utf8 scripts\chain_recipe_check.py --recipe <id> --postal 22350 --json out.json

Guests are limited to 2 portions. Plans run one at a time so they never queue
behind each other on the beta.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import time

import httpx

TEMPLATE = json.loads(r"""{
 "recipe_preferences": {
  "mode": "complete",
  "cuisines": [],
  "min_ingredients": null,
  "max_ingredients": null,
  "max_minutes": null,
  "adaptation": "approved",
  "min_protein_g": null,
  "allow_fish": true,
  "max_same_main_protein_dinners": 2
 },
 "recipe_diversity_overrides": {
  "max_same_recipe_family": 2,
  "max_same_primary_ingredient_meals": 2,
  "max_same_carbohydrate_meals": 3,
  "max_same_cooking_method_meals": null,
  "max_same_dish_form_meals": null,
  "max_pairwise_culinary_similarity": null
 },
 "purchase_planning_mode": "estimated",
 "allowed_store_ids": [],
 "postal_code": "22350",
 "recipes": 3,
 "personal": {
  "profile": {
   "likes": [],
   "dislikes": [],
   "exclusions": [],
   "allergies": []
  },
  "meals": [
   {
    "meal_type": "dinner",
    "count": 3,
    "servings": 2,
    "diet": "mixed",
    "profile": {
     "likes": [],
     "dislikes": [],
     "exclusions": [],
     "allergies": []
    },
    "distribution": {},
    "limits": {
     "min_weight_g": null,
     "max_weight_g": null,
     "min_protein_g": null,
     "max_protein_g": null,
     "min_carbs_g": null,
     "max_carbs_g": null,
     "min_fat_g": null,
     "max_fat_g": null,
     "max_kcal": null
    },
    "organic_animals": false,
    "recipe_choices": {
     "dinner_level": null,
     "min_ingredients": null,
     "max_ingredients": null,
     "max_active_minutes": null,
     "max_total_minutes": null,
     "max_waiting_minutes": null
    },
    "max_same_base_meals": 2
   },
   {
    "meal_type": "breakfast",
    "count": 0,
    "servings": 1,
    "diet": "mixed",
    "profile": {
     "likes": [],
     "dislikes": [],
     "exclusions": [],
     "allergies": []
    },
    "distribution": {},
    "limits": {
     "min_weight_g": null,
     "max_weight_g": null,
     "min_protein_g": null,
     "max_protein_g": null,
     "min_carbs_g": null,
     "max_carbs_g": null,
     "min_fat_g": null,
     "max_fat_g": null,
     "max_kcal": null
    },
    "organic_animals": false
   },
   {
    "meal_type": "snack",
    "count": 0,
    "servings": 1,
    "diet": "mixed",
    "profile": {
     "likes": [],
     "dislikes": [],
     "exclusions": [],
     "allergies": []
    },
    "distribution": {},
    "limits": {
     "min_weight_g": null,
     "max_weight_g": null,
     "min_protein_g": null,
     "max_protein_g": null,
     "min_carbs_g": null,
     "max_carbs_g": null,
     "min_fat_g": null,
     "max_fat_g": null,
     "max_kcal": null
    },
    "organic_animals": false
   }
  ],
  "extras": [],
  "slots": [],
  "organic_percent": 0,
  "organic_animals": false,
  "allow_nutrition_estimates": true,
  "surplus_mode": "minimize",
  "product_locks": {},
  "staples_at_home": [
   "salt",
   "svartpeppar",
   "rapsolja"
  ],
  "variation_seed": 1,
  "popularity_floor": 3
 },
 "servings": 2,
 "max_stores": 2,
 "use_member_prices": false,
 "membership_price_policy": "all_advertised",
 "memberships": {},
 "membership_programs": [],
 "optimization_iterations": 1,
 "strategy": "optimized",
 "candidate_recipe_count": 80,
 "candidate_search_limit": null,
 "beam_width": 30,
 "varied_budget_percent": 25,
 "diversity_mode": "balanced",
 "diet_preference": "mixed",
 "availability_mode": "normal",
 "avoid_ingredients": [],
 "max_same_primary_ingredient_meals": 2,
 "max_same_recipe_family": 2,
 "max_same_carbohydrate_meals": 3,
 "max_pairwise_recipe_similarity": 0.7,
 "max_same_cooking_method_meals": null,
 "max_same_dish_form_meals": null,
 "max_pairwise_culinary_similarity": null,
 "min_kcal_per_serving": 450,
 "max_kcal_per_serving": 900,
 "min_protein_g_per_serving": 18,
 "min_vegetable_g_per_serving": 100,
 "debug": false
}""")
CHAINS = ("ica", "coop", "willys", "hemkop")


def client(base):
    session = httpx.Client(base_url=base, follow_redirects=True, timeout=120,
                           headers={"User-Agent": "smako-chain-recipe-check"})
    session.get("/api/personal/state").raise_for_status()
    return session


def request(postal, stores, recipe, servings, max_stores=1):
    body = copy.deepcopy(TEMPLATE)
    body.update(postal_code=postal, allowed_store_ids=stores, max_stores=max_stores, recipes=1, servings=servings)
    body["personal"]["meals"][0].update(count=1, servings=servings)
    body["personal"]["slots"] = [{"id": "dinner-1", "day": 1, "meal_type": "dinner", "recipe": recipe}]
    return body


def plan(session, body):
    started = time.monotonic()
    for _ in range(20):
        response = session.post("/api/plans", json=body, headers={"Prefer": "respond-async"})
        if response.status_code != 429:
            break
        # The beta limits plans per visitor; wait as it asks instead of reporting a false gap.
        time.sleep(int(response.headers.get("Retry-After") or 30) + 1)
    data = response.json() if response.content else {}
    while response.status_code == 202 and data.get("status_url"):
        response = session.get(data["status_url"] + "?wait=2", timeout=60)
        data = response.json() if response.content else {}
    seconds = round(time.monotonic() - started, 1)
    if response.status_code == 201:
        basket = data["plan"]["optimized_basket"]
        items = [{"ingredient": i["ingredient"], "product": i["product_name"], "price": i["total_price"],
                  "store": s["store_name"]} for s in basket["stores"] for i in s["items"]]
        return {"total": basket["total"], "seconds": seconds, "items": items}
    return {"total": None, "seconds": seconds, "reason": str(data.get("detail") or response.status_code)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="https://beta.smako.nu")
    parser.add_argument("--recipe", default="smako-italian-lasagne-bolognese:1.1.0:standard")
    parser.add_argument("--postal", action="append", help="postal codes (default Lund 22350 and Malmö 21120)")
    parser.add_argument("--servings", type=int, default=2)
    parser.add_argument("--json", help="write every store's result here")
    args = parser.parse_args(argv)
    session = client(args.base)
    recipe = session.get(f"/api/recipe-library/{args.recipe}", params={"servings": args.servings}).json()["recipe"]
    results = []
    for postal in args.postal or ["22350", "21120"]:
        location = session.get("/api/shopping-location", params={"postal_code": postal}).json()
        town = location.get("municipality_name") or postal
        for chain in CHAINS:
            stores = [c for c in location.get("contexts", []) if c["chain"] == chain and not c.get("offers_only")]
            rows = []
            for context in stores:
                outcome = plan(session, request(postal, [context["context_id"]], recipe, args.servings))
                rows.append({"store": context["display_name"], **outcome})
            priced = [r for r in rows if r["total"] is not None]
            best = min(priced, key=lambda r: r["total"]) if priced else None
            results.append({"municipality": town, "chain": chain, "stores_tried": len(rows), "best": best,
                            "reasons": sorted({r["reason"] for r in rows if r["total"] is None})})
            label = (f"{best['total']:.2f} kr ({best['store']})" if best else
                     ("ingen butik med fullt sortiment" if not rows else "; ".join(results[-1]["reasons"])[:160]))
            print(f"{town:8} {chain:7} {label}", flush=True)
    if args.json:
        with open(args.json, "w", encoding="utf8") as handle:
            json.dump(results, handle, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
