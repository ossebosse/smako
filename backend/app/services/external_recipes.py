"""Recipes on other sites for a campaign item: their name and address, nothing more.

Owner decision 2026-12-15: they are shown also to a person with allergies, marked
"Kontrollera själv", because Smako has not read their ingredients. A recipe whose
name shows something the person avoids is never shown. When the person opens one,
the ordinary link reader (recipe_link_import.py) reads the page and
``check_draft`` says what Smako found.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.services.diet_policy import names_food, recipe_respects_diet
from app.services.ingredient_normalizer import canonicalize_ingredient_name
from app.services.personal_policy import is_composite, mentions_avoided

SHOWN = 8
DIETS = {"pescetarian": "kött", "vegetarian": "kött och fisk", "vegan": "animaliskt"}
# Words in a dish's name that show meat, fish or other animal food.
_MEAT = ("kött", "köttfärs", "köttbullar", "färs", "färsbiffar", "biff", "biffar", "kyckling", "kalkon", "anka", "kotlett", "kotletter",
         "fläsk", "fläskfilé", "fläskkarré", "karré", "kassler", "skinka", "bacon", "korv", "korvar", "chorizo", "salsiccia", "lamm", "kalv",
         "rostbiff", "stek", "högrev", "entrecote", "oxfilé", "revben", "revbensspjäll", "lever", "leverpastej", "salami", "parmaskinka",
         "prosciutto", "pancetta", "vilt", "älg", "ren", "renskav", "kalops", "blodpudding", "kebab", "gulasch", "carbonara", "bolognese",
         "hamburgare", "wallenbergare", "pulled", "chicken", "beef", "pork", "nötkött", "oxkött", "bog", "lägg", "ryggbiff", "schnitzel")
_FISH = ("fisk", "lax", "torsk", "sej", "sill", "strömming", "tonfisk", "räkor", "räka", "räk", "skaldjur", "musslor", "scampi", "kräftor",
         "krabba", "hummer", "röding", "gös", "kolja", "makrill", "ansjovis", "sardiner", "bläckfisk", "rom", "löjrom", "abborre", "gädda",
         "rödspätta", "spätta", "kaviar", "caesarsallad", "sushi")
_OTHER = ("ost", "ägg", "grädde", "mjölk", "smör", "yoghurt", "fil", "kvarg", "keso", "halloumi", "feta", "fetaost", "mozzarella", "parmesan",
          "ricotta", "omelett", "honung", "cheese", "gratäng", "pannkakor", "våfflor", "glass", "crème", "burrata", "mascarpone")
_STARTS = ("kött", "kyckling", "fläsk", "lamm", "korv", "skink", "bacon", "kalkon", "biff", "kassler", "köttfärs")
_FISH_STARTS = ("fisk", "lax", "torsk", "räk", "sill", "tonfisk", "strömming", "skaldjur", "mussel")
_OTHER_STARTS = ("ost", "ägg", "grädd", "mjölk", "smör", "yoghurt", "kvarg", "keso", "halloumi", "feta")


@lru_cache(maxsize=1)
def _data():
    path = Path(__file__).parents[1] / "data/store_map/external-recipe-links.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _addresses():
    return frozenset(url for _, _, url in _data()["recipes"])


def listed(url):
    """Whether the map shows this recipe; only those are read from the map."""
    return url in _addresses()


def _shows(name, words, starts):
    tokens = name.casefold().replace("-", " ").split()
    return any(t.startswith(starts) for t in tokens) or any(names_food(w, name.casefold()) for w in words)


def _against_diet(name, diet):
    lowered = name.casefold()
    if diet in {"mixed", "meat"} or "vegansk" in lowered or (diet != "vegan" and "vegetarisk" in lowered):
        return False
    if _shows(name, _MEAT, _STARTS):
        return True
    if diet == "pescetarian":
        return False
    return _shows(name, _FISH, _FISH_STARTS) or (diet == "vegan" and _shows(name, _OTHER, _OTHER_STARTS))


def unchecked_terms(choices):
    """What the person must check on the recipe's own page."""
    diet = DIETS.get(choices.diet)
    profile = choices.profile()
    return [*profile.allergies, *profile.exclusions, *([diet] if diet else [])]


def links_for(ingredients, choices, *, on_date, limit=SHOWN):
    data, found, seen = _data(), [], set()
    day = on_date.toordinal() // 7
    for ingredient in ingredients:
        numbers = [n for n in data["ingredients"].get(ingredient, ()) if n not in seen]
        rows = [n for n in numbers if not _against_diet(data["recipes"][n][1], choices.diet)
                and not any(mentions_avoided(term, data["recipes"][n][1]) for term in choices.avoided)]
        # Other recipes every week, in the same order for everybody.
        start = day * limit % len(rows) if len(rows) > limit else 0
        found += rows[start:] + rows[:start]
        seen.update(numbers)
    check = unchecked_terms(choices)
    return [{"site": site, "name": name, "url": url, "check": check}
            for site, name, url in (data["recipes"][n] for n in found[:limit])]


def check_draft(draft, choices):
    """What a read recipe contains that the person avoids, and what Smako could not judge."""
    from types import SimpleNamespace

    contains, unclear = [], []
    profile = choices.profile()
    for line in draft["ingredients"]:
        if line["status"] in {"heading", "not_bought"}:
            continue
        name, text = line["name"] or line["text"], line["text"]
        hits = [term for term in choices.avoided if mentions_avoided(term, name) or mentions_avoided(term, text)]
        item = SimpleNamespace(name=name, canonical_name=canonicalize_ingredient_name(name))
        single = SimpleNamespace(ingredients=[item], design=None, name=name)
        if not hits and not recipe_respects_diet(single, preference=choices.diet if choices.diet != "meat" else "mixed",
                                                 avoid_ingredients=list(choices.avoided)):
            hits = [DIETS.get(choices.diet) or ", ".join(choices.avoided)]
        if hits:
            contains.append({"term": ", ".join(dict.fromkeys(hits)), "line": text})
        elif profile.allergies and (line["status"] == "unknown"
                                    or is_composite(SimpleNamespace(name=name, canonical_name=item.canonical_name, category=""))):
            unclear.append(name)
    return {"contains": contains, "unclear": list(dict.fromkeys(unclear)), "check": unchecked_terms(choices)}
