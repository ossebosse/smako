"""Pilot measurement for recipes read from links (docs/recipes/LINK-IMPORT.md).

collect  Reads a few recipe pages per allowed site with the same reader users
         get, one page at a time with a pause, and writes the drafts to .local/
         (never committed: they hold the sites' ingredient lines).
resolve  Offline. Runs every drafted line through Smako's ordinary resolver on
         the frozen coverage reference (same planner set-up and clock as CI),
         then tries a final basket per recipe. No network, no production data.

    python scripts/link_recipe_pilot.py collect --output .local/link-recipes/drafts.json
    python scripts/link_recipe_pilot.py resolve --drafts .local/link-recipes/drafts.json \
        --universe .local/coverage-inputs/universe.json --facts .local/coverage-inputs/facts.json \
        --output .local/link-recipes/resolution.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT), str(ROOT / "scripts/recipe_layer")]

CLOCK = "2026-10-23T06:00:02.869273+00:00"  # ci/coverage-reference.json
# Listing pages per site and the shape of a recipe link on them. Coop's listing
# is drawn by script and has no links to read; its recipes can still be pasted.
LISTINGS = {
    "ICA": ([f"https://www.ica.se/recept/{path}/" for path in (
        "middag", "kyckling", "vegetarisk", "enkel", "under-30-minuter", "lax/i-ugn", "pasta", "fisk", "kottfars",
        "soppa", "gryta")] + ["https://www.ica.se/recept/"],
            r"(?:https://www\.ica\.se)?/recept/[a-z0-9-]+-\d+/"),
    "Arla": ([f"https://www.arla.se/recept/samling/{path}/" for path in (
        "middag", "grytor", "snabb-middag", "billig", "kyckling", "pasta", "vardag", "helg", "lax-i-ugn", "soppa",
        "vegetariskt", "fisk")] + ["https://www.arla.se/recept/"],
             r"/recept/(?!samling/)[a-z0-9-]{6,}/"),
    "Köket": (["https://www.koket.se/recept", "https://www.koket.se/", "https://www.koket.se/24-snabba-middagstips",
               "https://www.koket.se/mat/huvudratter", "https://www.koket.se/mat/kott", "https://www.koket.se/mat/fisk"],
              r"/[a-z0-9]+(?:-[a-z0-9]+){2,}(?=\")"),
    "Tasteline": (["https://www.tasteline.com/", "https://www.tasteline.com/recept/",
                   "https://www.tasteline.com/kategori/varmratter/", "https://www.tasteline.com/kategori/middag/",
                   "https://www.tasteline.com/kosthallning/max-500-kcal/"],
                  r"https://www\.tasteline\.com/recept/[a-z0-9-]{6,}/"),
    "Zeta": (["https://www.zeta.nu/recept/", "https://www.zeta.nu/recept/pasta/",
              "https://www.zeta.nu/recept/huvudratt/", "https://www.zeta.nu/recept/vardagsmiddag/"],
             r"/recept/[a-z0-9]+(?:-[a-z0-9]+)+/"),
    "Recepten.se": (["https://www.recepten.se/", "https://www.recepten.se/hitta-recept"],
                    r"/recept/[a-z0-9_]+\.html"),
    "Mathem": (["https://www.mathem.se/se/recipes/", "https://www.mathem.se/se/recipes/plans/nya-recept/"],
               r"/se/recipes/\d+-[a-z0-9-]+/"),
}
SKIP = re.compile(r"cookie|cheesecake|tiramisu|kola|lussekatt|pepparkak|kaka|bulle|tårta|kakor|glass|dessert|fudge|godis|saffran|smet|kladd|chokladboll|"
                  r"artiklar|samling|tema|tv-|program|halsa|livsstil", re.IGNORECASE)


def collect(args):
    from app.services import recipe_link_import as link

    drafts, tried = [], Counter()
    for site, (starts, pattern) in LISTINGS.items():
        found = []
        for start in starts:
            try:
                base, page = link.fetch_page(start)
            except link.LinkImportError as exc:
                print(site, start, "->", exc)
                continue
            host = "https://" + base.split("/")[2]
            for href in re.findall(pattern, page):
                url = href if href.startswith("http") else host + href
                if url not in found and not SKIP.search(url) and url.rstrip("/") not in (host + "/recept", host + "/se/recipes"):
                    found.append(url)
            time.sleep(args.pause)
        ok = 0
        for url in found:
            if ok >= args.per_site or tried[site] >= args.per_site * 3:
                break
            tried[site] += 1
            try:
                draft = link.draft_from_link(url)
            except link.LinkImportError as exc:
                print(site, url, "->", exc)
            else:
                drafts.append(draft)
                ok += 1
                print(site, url, "lines", draft["lines"], draft["counts"])
            time.sleep(args.pause)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(drafts, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(drafts), "drafts ->", args.output)


def _recipe(draft, rows):
    from app.models.recipe import Recipe, RecipeIngredient

    return Recipe(name=draft["name"][:150], servings=draft["servings"] or 4, instructions=draft["instructions"],
                  source=draft["source"],
                  ingredients=[RecipeIngredient(name=n, quantity=q, unit=u) for n, q, u in rows][:40])


def _resolves(planner, meal, recipe, name, quantity, unit):
    from app.services.ingredient_normalizer import canonicalize_ingredient_name, normalize_quantity

    quantity, unit = normalize_quantity(quantity, unit)
    # The recipe holds the line itself, as a saved recipe does (an egg yolk is
    # separated from whole eggs only for a recipe that asks for the yolk).
    from app.models.recipe import RecipeIngredient
    from app.services.personal_planner import _library_identity

    # As the planner cleans an own recipe: the row borrows the library's
    # reviewed identity for its name (owner decision 2026-12-08).
    row = RecipeIngredient(name=name, quantity=quantity, unit=unit)
    row = row.model_copy(update={"canonical_name": canonicalize_ingredient_name(name), **_library_identity(row)})
    recipe = recipe.model_copy(update={"ingredients": [row]})
    try:
        found = planner.resolve(canonicalize_ingredient_name(name), quantity, unit,
                                profile=planner._merged_profile(meal), organic_animals=False, recipe=recipe)
    except ValueError as exc:
        return False, (getattr(exc, "code", None) or "") + ": " + str(exc)[:140]
    return bool(found), f"{len(found)} varor"


NOMINAL = {"g": 100, "ml": 100, "st": 1}


def resolve(args):
    from dataclasses import asdict

    from app.models.personal import MealSlot
    from app.services.generic_items import one_package
    from app.services.official_product_facts import shell_egg_quantity_proofs
    from app.services.personal_policy import ProductFacts
    from app.services.personal_source_facts import FactsCollection
    from app.services.plan_jobs import PlanningDeadlineExceeded, planning_deadline
    from app.services.price_universe_runtime import PreparedPriceUniverseArtifact
    from app.services.recipe_link_import import fill_packs, parse_line
    from coverage_reference import planner_for, request_for

    drafts = json.loads(args.drafts.read_text(encoding="utf-8"))
    prepared = PreparedPriceUniverseArtifact.from_file(args.universe).restore()
    raw = json.loads(args.facts.read_bytes())
    facts = FactsCollection({tuple(k): ProductFacts(**v) for k, v in raw["facts"]})
    facts.version = raw["facts_version"]
    del raw
    shell_egg_quantity_proofs(prepared.universe.products, facts)
    stores = sorted({p.store_id for p in prepared.universe.products})
    scope = {"clock": CLOCK, "conditions": {"estimated": request_for("estimated", stores).model_dump(mode="json")}}
    planner = planner_for("estimated", prepared, facts, scope)
    meal = planner.meals["dinner"]

    lines_out, recipes_out = [], []
    for draft in drafts:
        prefilled, as_typed, outcome = [], [], Counter()
        recipe = _recipe(draft, [("vatten", 1, "ml")])
        for saved in draft["ingredients"]:
            # Re-read the saved line with the current parser: no new page fetch.
            line = asdict(parse_line(saved["text"])) if saved["text"] else saved
            # "1 burk": one package of the food in the reference area, as the dialog does.
            fill_packs({"ingredients": [line]}, lambda name, smallest: one_package(prepared, name, smallest=smallest))
            status = line["status"]
            if line.get("optional") and status in ("no_amount", "unknown", "needs_amount", "unit_differs"):
                status = "optional"
            if status in ("heading", "no_amount", "not_bought", "pantry", "optional"):
                outcome[status] += 1
                lines_out.append({"site": draft["source"]["site"], "text": line["text"], "status": status,
                                  "result": status})
                continue
            # What the dialog prefills: the line's own amount, except a unit Smako cannot use.
            prefill = status in ("matched", "converted", "unknown") and line["quantity"] is not None
            ok_prefill = detail = None
            if prefill:
                ok_prefill, detail = _resolves(planner, meal, recipe, line["name"], line["quantity"], line["unit"])
            # Would the name resolve once the person types an amount in Smako's unit?
            units = [line["recipe_unit"]] if line["recipe_unit"] else list(dict.fromkeys([line["unit"] or "g", "g", "ml", "st"]))
            ok_typed = False
            for unit in units:
                ok_typed, typed_detail = _resolves(planner, meal, recipe, line["name"], NOMINAL[unit], unit)
                if ok_typed:
                    break
            if prefill and ok_prefill:
                result = "resolved_as_prefilled"
                prefilled.append((line["name"], line["quantity"], line["unit"]))
            elif ok_typed:
                result = "resolves_when_amount_typed"
                as_typed.append((line["name"], NOMINAL[unit], unit))
            else:
                result = "not_resolved"
            outcome[result] += 1
            lines_out.append({"site": draft["source"]["site"], "text": line["text"], "status": status,
                              "name": line["name"], "result": result,
                              "detail": detail if prefill and not ok_prefill and not ok_typed else typed_detail})
        basket = "not_checked"
        food_lines = sum(v for k, v in outcome.items() if k not in ("heading", "no_amount", "pantry", "optional"))
        if prefilled and outcome["not_resolved"] == 0:
            rows = prefilled + as_typed
            try:
                with planning_deadline(args.basket_seconds):
                    result = planner.basket([MealSlot(id="dinner-1", day=1, meal_type="dinner",
                                                      recipe=_recipe(draft, rows))], final=True)
                basket = f"ok {result['basket'].total:.2f} kr" if result["audit"].passed else "audit_failed"
            except PlanningDeadlineExceeded:
                basket = "search_incomplete"
            except ValueError as exc:
                basket = "blocked: " + str(exc)[:120]
        recipes_out.append({"site": draft["source"]["site"], "name": draft["name"], "food_lines": food_lines,
                            **outcome, "basket": basket})
        print(draft["source"]["site"], "|", draft["name"][:50], "|", dict(outcome), "|", basket)

    summary = {"lines": Counter(row["result"] for row in lines_out),
               "by_site": {site: Counter(r["result"] for r in lines_out if r["site"] == site)
                           for site in sorted({r["site"] for r in lines_out})},
               "recipes": len(recipes_out),
               "recipes_all_food_lines_resolve": sum(1 for r in recipes_out if r.get("not_resolved", 0) == 0),
               "recipes_ready_without_typing": sum(1 for r in recipes_out if r.get("not_resolved", 0) == 0
                                                   and r.get("resolves_when_amount_typed", 0) == 0),
               "baskets": Counter(r["basket"].split(" ")[0].rstrip(":") for r in recipes_out),
               "not_resolved": Counter(r["name"] for r in lines_out if r["result"] == "not_resolved").most_common(),
               "reference": {"universe": str(args.universe), "clock": CLOCK, "mode": "estimated"}}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"summary": summary, "recipes": recipes_out, "lines": lines_out},
                                      ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--output", type=Path, required=True)
    c.add_argument("--per-site", type=int, default=10)
    c.add_argument("--pause", type=float, default=2.0)
    r = sub.add_parser("resolve")
    r.add_argument("--drafts", type=Path, required=True)
    r.add_argument("--universe", type=Path, required=True)
    r.add_argument("--facts", type=Path, required=True)
    r.add_argument("--output", type=Path, required=True)
    r.add_argument("--basket-seconds", type=float, default=30)
    args = parser.parse_args()
    {"collect": collect, "resolve": resolve}[args.command](args)


if __name__ == "__main__":
    main()
