"""Recipes on other sites for a campaign item.

The list in Git has their name and address, nothing more. Those that have been read
ahead of time (external_recipe_facts.py, owner decision 2027-01-01) are shown with
ingredients, time and price, like Smako's own, and can be put in order of price.

Owner decision 2026-12-15: they are shown also to a person with allergies, marked
"Kontrollera själv", because Smako has not read their ingredients. A recipe whose
name shows something the person avoids is never shown. When the person opens one,
the ordinary link reader (recipe_link_import.py) reads the page and
``check_draft`` says what Smako found. One that is read already, and has something
the person avoids in its ingredients, is hidden and counted.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from app.services.diet_policy import avoided_foods, names_food, recipe_respects_diet
from app.services.ingredient_normalizer import canonicalize_ingredient_name
from app.services.personal_policy import is_composite, mentions_avoided

LOGGER = logging.getLogger(__name__)
SHOWN = 8
COMPARED = 24  # Recipes counted for one item: about 0.02 seconds each when the area is warm (measured 2027-01-02).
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


# A line on another site names foods Smako's library does not ("Mästarmatjes", "kalvfond", "brieost").
# Foods as in "Ät inte", the first part of a stock or a soup, and what some pages write
# together with the next word ("pancettatärnad").
_MEAT_GROUPS, _FISH_GROUPS = ("kött", "fågel", "kyckling"), ("fisk", "skaldjur")
_MEAT_LINE = re.compile(r"\b(?:kyckling|höns|kalkon|kalv|ox|kött|fläsk|lamm|vilt|skink|bacon|gulasch)\w*|schnitzel"
                        r"|pancetta|prosciutto|bresaola|salami|chorizo|salsiccia")
_FISH_LINE = re.compile(r"\b(?:fisk|hummer|skaldjurs|räk|krabb|kräft|mussel|ansjovis|sill|lax|tonfisk|forell)\w*|sardell")
_DAIRY_LINE = re.compile(
    r"\b\w*(?:(?<!fruk)(?<!råk)(?<!räk)ost|ostar|grädde|mjölk|smör|yoghurt|kvarg|glass|cheese|gräddfil)\b|\b(?:ägg|maräng)\w*"
    r"|\b(?:cr[eèé]me fra[iî]che|honung|majonnäs|aioli|bearnaise|caesar|vaniljsås|smetana|keso|kefir|ädel|svecia|pesto)\w*"
    r"|burrata|mozzarella|parme|parmig|ricotta|halloumi|feta|grana padano|pecorino|cheddar|stracciatella|gorgonzola|scamorza|mascarpone|paneer")
# "kokosmjölk", "jordnötssmör", "salladsskott" and "ostronskivling" are none of it, nor is
# anything on a line that says "vegetariska köttbullar".
_PLANT_LINE = re.compile(r"\b(?:veg(?:o|an|etarisk)|växtbasera|plantbasera)")
_PLANT_WORD = re.compile(r"\b(?:quorn|soja|tofu|tång|kokos|havre|mandel|ris|cashew|jordnöt|nöt|kakao|ärt|ostronskiv|solros|pasta|oxalis)\w*"
                         r"|\b\w*skott\b|twister\b")
_FISH_SITES = frozenset({"Abba"})  # A brand of fish; its pages often give only the product's name.


def _animal_food(name, diet):
    """Whether a line's own words name meat, fish or, for a vegan, other animal food."""
    text = name.casefold()
    if diet not in DIETS or _PLANT_LINE.search(text):
        return False
    text = _PLANT_WORD.sub(" ", text)
    meat = _FISH_LINE.sub(" ", text)  # "laxpastej" is no pastej of meat.
    if _MEAT_LINE.search(meat) or any(_names_avoided(group, meat) for group in _MEAT_GROUPS):
        return True
    if diet == "pescetarian":
        return False
    return (bool(_FISH_LINE.search(text)) or any(_names_avoided(group, text) for group in _FISH_GROUPS)
            or (diet == "vegan" and bool(_DAIRY_LINE.search(text))))


@lru_cache(maxsize=256)
def _opening(term):
    """The foods an avoided word implies, where they open a word ("fisk": laxpudding, "kött": baconpasta)."""
    words = set(avoided_foods(term))
    words |= {word[:-1] for word in words if word.endswith(("a", "e")) and len(word) > 4}
    # "romansallad" has no rom and "syltad rödlök" no sylta.
    words = {word for word in words if (len(word) > 3 or word in {"lax", "sej"}) and not word.startswith("sylt")}
    if term.startswith("räk") or any(word.startswith("räk") for word in words):
        words.add("räk")
    if not words:
        return None
    return re.compile(r"\b(?!mandelpotatis|ostronskiv|räkost|bifftomat|grissini|korvbröd)(?:"
                      + "|".join(map(re.escape, sorted(words, key=len, reverse=True))) + r")(?!\w*fri(?:a|tt)?\b)\w*")


def _names_avoided(term, text):
    text = text.casefold().replace("twister", " ")  # "grönkålstwister" has no ister.
    opening = _opening(" ".join(term.casefold().split()))
    return mentions_avoided(term, text) or bool(opening and opening.search(text))


def _sells_what_is_avoided(site, name, choices):
    return (site in _FISH_SITES and not _PLANT_LINE.search(name.casefold())
            and (choices.diet in {"vegetarian", "vegan"} or "fisk" in {term.casefold() for term in choices.avoided}))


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


def _candidates(ingredients, choices, on_date):
    """[(site, name, url)] whose name fits the item and the person; other ones first every week."""
    data, found, seen = _data(), [], set()
    day = on_date.toordinal() // 7
    for ingredient in ingredients:
        numbers = [n for n in data["ingredients"].get(ingredient, ()) if n not in seen]
        rows = [n for n in numbers if not _against_diet(data["recipes"][n][1], choices.diet)
                and not _animal_food(data["recipes"][n][1], choices.diet)
                and not _sells_what_is_avoided(*data["recipes"][n][:2], choices)
                and not any(_names_avoided(term, data["recipes"][n][1]) for term in choices.avoided)]
        # In the same order for everybody.
        start = day * SHOWN % len(rows) if len(rows) > SHOWN else 0
        found += rows[start:] + rows[:start]
        seen.update(numbers)
    return [data["recipes"][n] for n in found]


def links_for(ingredients, choices, *, on_date, limit=SHOWN):
    check = unchecked_terms(choices)
    return [{"site": site, "name": name, "url": url, "check": check}
            for site, name, url in _candidates(ingredients, choices, on_date)[:limit]]


def read_card(draft, price, servings):
    """What the card of a recipe that has been read shows; see linked_recipe_costs.shown."""
    from app.services.linked_recipe_costs import shown

    return {"draft": draft, "price": price, **shown(draft, servings)}


def with_prices(prepared, settings, product, offer, ingredients, choices, servings, shopping, *, at_home=(), sort="fit",
                on_date, limit=SHOWN, between=None):
    """{"recipes": [...], "total", "hidden"}: the recipes read ahead of time with ingredients and price, then names.

    A dish where the campaign item is bought comes first, then one where every ingredient
    has a price: a sum that lacks something is never put before one that is whole. At most
    COMPARED recipes are counted, other ones every week. ``between`` is called before each.
    """
    from app.services import external_recipe_facts
    from app.services.linked_recipe_costs import Pricer

    check, names, read, hidden, pricer = unchecked_terms(choices), [], [], 0, None
    for site, name, url in _candidates(ingredients, choices, on_date):
        row = {"site": site, "name": name, "url": url, "check": check}
        if len(read) == COMPARED:
            break
        if between:
            between()
        draft = external_recipe_facts.draft(url)
        if draft is None:
            names.append(row)
            continue
        draft = _for_area(prepared, draft)
        draft["checks"] = check_draft(draft, choices)
        if draft["checks"]["contains"]:
            hidden += 1
            continue
        pricer = pricer or Pricer(prepared, settings, choices)
        price = pricer.price(draft, product, offer, servings, shopping, at_home=at_home)
        read.append({**row, "name": draft["name"], "read": read_card(draft, price, servings)})

    def order(row):
        price = row["read"]["price"]
        worth = (not price["uses_item"], price["total"] is None, bool(price["missing"]))
        return (*worth, price["portion"] or float("inf")) if sort == "price" else worth

    read.sort(key=order)
    return {"recipes": [*read, *names][:limit], "total": len(read), "hidden": hidden}


def _for_area(prepared, draft):
    """A copy whose "1 burk" is counted from the packages sold in the area."""
    from copy import deepcopy

    from app.services.campaign_recipes import once
    from app.services.generic_items import one_package
    from app.services.recipe_link_import import fill_packs

    def size(name, smallest):
        known = once(prepared, ("one package", smallest), dict)
        if name not in known:
            known[name] = one_package(prepared, name, smallest=smallest)
        return known[name]

    return fill_packs(deepcopy(draft), size)


def check_draft(draft, choices):
    """What a read recipe contains that the person avoids, and what Smako could not judge."""
    from types import SimpleNamespace

    contains, unclear = [], []
    profile = choices.profile()
    for line in draft["ingredients"]:
        if line["status"] in {"heading", "not_bought"}:
            continue
        name, text = line["name"] or line["text"], line["text"]
        if not any(c.isalpha() for c in name):
            name = text  # "1, 1/2 l kycklingbuljong" was read as the food "1".
        hits = [term for term in choices.avoided if _names_avoided(term, name) or _names_avoided(term, text)]
        item = SimpleNamespace(name=name, canonical_name=canonicalize_ingredient_name(name))
        single = SimpleNamespace(ingredients=[item], design=None, name=name)
        if not hits and (_animal_food(name, choices.diet) or not recipe_respects_diet(
                single, preference=choices.diet if choices.diet != "meat" else "mixed", avoid_ingredients=list(choices.avoided))):
            hits = [DIETS.get(choices.diet) or ", ".join(choices.avoided)]
        if hits:
            contains.append({"term": ", ".join(dict.fromkeys(hits)), "line": text})
        elif profile.allergies and (line["status"] == "unknown"
                                    or is_composite(SimpleNamespace(name=name, canonical_name=item.canonical_name, category=""))):
            unclear.append(name)
    return {"contains": contains, "unclear": list(dict.fromkeys(unclear)), "check": unchecked_terms(choices)}


def for_item(prepared, settings, store_id, product_id, choices, servings, shopping, *, at_home=(), sort="fit", between=None):
    """with_prices() for one campaign item, or None when its campaign is over."""
    from app.services import store_map

    product = store_map.campaign_product(prepared, store_id, product_id)
    if product is None:
        return None
    return with_prices(prepared, settings, product, store_map._best_offer(product, store_map.today()),
                       store_map.foods_of(prepared, product, choices), choices, servings, shopping,
                       at_home=at_home, sort=sort, on_date=store_map.today(), between=between)


# ---- Counted ahead --------------------------------------------------------
# The first question in an area after a new price list looks up every ingredient's products
# and took 10 seconds (2027-01-02). Somebody who opens a shop soon taps one of its items.
AHEAD = 6  # Items of an opened shop, from the top of its list.
AHEAD_AGAIN_SECONDS = 600
_AHEAD_PAUSE = 0.02
_state, _one_shop = threading.Lock(), threading.Lock()
_turn = _waiting = 0
_counted: OrderedDict[tuple, float] = OrderedDict()


class _AnotherShop(Exception):
    """Somebody has opened another shop since."""


@contextmanager
def somebody_waits():
    """While a person waits for an answer, nothing is counted ahead."""
    global _waiting
    with _state:
        _waiting += 1
    try:
        yield
    finally:
        with _state:
            _waiting -= 1


def count_ahead(prepared, settings, store_id, rows, choices, shopping):
    """Count the first items of a shop somebody has opened, in the background. Returns the thread, or None.

    One shop at a time, and the latest opened goes first. What a person avoids gives look-ups
    of their own, about 0.15 MB each, so only what everybody else shares is counted.
    """
    global _turn
    if choices.avoided or not rows or os.getenv("SMAKO_STORE_MAP_PREWARM", "1") == "0":
        return None
    key, now = (prepared.universe.universe_id, store_id, choices.diet), time.monotonic()
    with _state:
        if now - _counted.get(key, -AHEAD_AGAIN_SECONDS) < AHEAD_AGAIN_SECONDS:
            return None
        _turn += 1
        mine = _turn

    def between():
        time.sleep(_AHEAD_PAUSE)
        while _waiting and mine == _turn:
            time.sleep(_AHEAD_PAUSE)
        if mine != _turn:
            raise _AnotherShop

    def work():
        try:
            with _one_shop:
                for row in rows[:AHEAD]:
                    between()
                    for_item(prepared, settings, row["store_id"], row["product_id"], choices, 2, shopping, between=between)
            with _state:
                _counted[key] = time.monotonic()
                while len(_counted) > 200:
                    _counted.popitem(last=False)
        except _AnotherShop:
            pass
        except Exception as exc:  # noqa: BLE001 - the person who taps the item waits for it instead.
            LOGGER.warning("external_recipes_ahead_failed type=%s", type(exc).__name__)

    thread = threading.Thread(target=work, name="smako-external-recipes-ahead", daemon=True)
    thread.start()
    return thread
