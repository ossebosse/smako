"""Shops on a map, their campaigns now, and recipes for each campaign item.

Reads the active price universe only; prices, shops and offers are the same
ones the planner uses. A person's choices arrive with each request and are
never stored here.
"""

from __future__ import annotations

import json
from collections import Counter, OrderedDict
from datetime import datetime
from functools import cache, lru_cache
from itertools import combinations
from pathlib import Path
from threading import Lock
from typing import Literal
from zoneinfo import ZoneInfo

from app.models.personal import MealRecipeChoices, PrivateModel, TasteProfile
from app.models.recipe_preferences import Cuisine
from app.services import campaign_images, campaign_recipes, recipe_costs
from app.services.store_picks import products_catalogue, shop_contexts
from pydantic import Field

from grocery_data.app.domain.campaign_validity import is_remembered_price

MAX_RECIPES = 12
# Every food campaign is sent; the page draws them a few at a time (owner report 2026-12-22:
# only the first 80 of Hemköp's 570 were shown, most of them crisps and sweets).
MAX_OTHER_OFFERS = 1500
_NOT_FOOD = ("djur", "barn", "hem ", "hem,", "hem&", "hushåll", "städ", "skönhet", "hälsa", "apotek", "kiosk", "blommor",
             "trädgård", "tobak", "kläder", "fritid", "elektronik", "papper")


class MapChoices(PrivateModel):
    """What the person eats, as chosen in Mina matval."""

    diet: Literal["mixed", "meat", "pescetarian", "vegetarian", "vegan"] = "mixed"
    exclusions: list[str] = Field(default_factory=list, max_length=30)
    allergies: list[str] = Field(default_factory=list, max_length=30)
    cuisines: list[Cuisine] = Field(default_factory=list, max_length=6)
    dinner: MealRecipeChoices | None = None
    # Alternativ D chooses for one meal at a time: the kitchens and ``dinner`` then apply to any kind of meal.
    every_meal: bool = False

    def profile(self):
        return TasteProfile(exclusions=self.exclusions, allergies=self.allergies)

    @property
    def avoided(self):
        profile = self.profile()
        return tuple(profile.exclusions + profile.allergies)


def today():
    return datetime.now(ZoneInfo("Europe/Stockholm")).date()


@lru_cache(maxsize=1)
def _positions():
    path = Path(__file__).parents[1] / "data/store_map/positions-20261215.json"
    return json.loads(path.read_text(encoding="utf-8"))["stores"]


def position_of(store):
    """(latitude, longitude, address) of the shop, or None when nobody has stated it."""
    if store.latitude is not None and store.longitude is not None:
        return store.latitude, store.longitude, store.address
    reviewed = _positions().get(f"{store.chain}:{store.physical_store_external_id}")
    return (reviewed["latitude"], reviewed["longitude"], reviewed["address"]) if reviewed else None


def logo_of(store):
    """Which logo file and colour the shop gets; the browser draws it."""
    name = store.name.casefold()
    if store.chain == "coop":
        return "xtra" if "x:-tra" in name or "xtra" in name else "coop"
    return store.chain if store.chain in {"ica", "willys", "hemkop", "citygross", "lidl"} else "other"


@lru_cache(maxsize=64)
def _suitable(choices_json, library_token):
    from types import SimpleNamespace

    from app.services.diet_policy import MEAT_DISHES, is_meat_dish, recipe_respects_diet
    from app.services.personal_policy import mentions_avoided
    from app.services.recipe_library import ingredient_count

    choices = MapChoices.model_validate_json(choices_json)
    avoided, dinner = list(choices.avoided), choices.dinner
    names, suitable = {}, set()
    preference = "mixed" if choices.diet == MEAT_DISHES else choices.diet

    def fits(item):
        # The planner's own rules, asked once per food instead of once per recipe row.
        key = (item.name, item.canonical_name)
        if key not in names:
            names[key] = not any(mentions_avoided(term, name) for term in avoided for name in key if name) and (
                recipe_respects_diet(SimpleNamespace(ingredients=[item]), preference=preference, avoid_ingredients=avoided))
        return names[key]

    for number, recipe in enumerate(campaign_recipes.library()):
        d = recipe.design
        # "Kött" asks for meat dishes at dinner only, as in the planner.
        if choices.diet == MEAT_DISHES and "dinner" in d.meal_types and not is_meat_dish(recipe):
            continue
        if (avoided or preference != "mixed") and not all(fits(i) for i in recipe.ingredients):
            continue
        if "dinner" in d.meal_types or choices.every_meal:
            if choices.cuisines and not set(choices.cuisines) & set(d.cuisines):
                continue
            if dinner is not None:
                count = ingredient_count(recipe)
                active = d.active_minutes or (d.content_source.active_minutes if d.content_source else None)
                total = d.total_minutes or d.estimated_minutes
                if (dinner.min_ingredients and count < dinner.min_ingredients
                        or dinner.max_ingredients and count > dinner.max_ingredients
                        or dinner.max_active_minutes and (active is None or active > dinner.max_active_minutes)
                        or dinner.max_total_minutes and total > dinner.max_total_minutes
                        or dinner.max_waiting_minutes is not None and d.waiting_minutes > dinner.max_waiting_minutes):
                    continue
        suitable.add(number)
    return frozenset(suitable)


def suitable_recipes(choices):
    return _suitable(choices.model_dump_json(), id(campaign_recipes.library()))


class Shopping(PrivateModel):
    """Where the person buys: the chosen shops and how many the plan may use (None: all of them)."""

    store_ids: list[str] = Field(default_factory=list, max_length=200)
    max_stores: int | None = Field(default=None, ge=1, le=4)


@lru_cache(maxsize=512)
def _unbuyable(links, shop, catalogue, stores, limit):
    """Dishes with an ingredient that cannot be bought when the tapped shop is one of the shops.

    The same shops must cover the whole dish, so every allowed set of shops is tried.
    """
    open_needs = []  # (bit set of shops that sell it, bit set of its dishes)
    bit = {s: 1 << n for n, s in enumerate(stores)}
    for need in links.needs:
        if not need.aside and shop not in need.stores:
            dishes = 0
            for number, _ in need.recipes:
                dishes |= 1 << number
            open_needs.append((sum(bit.get(s, 0) for s in need.stores), dishes))
    if limit is None or limit > len(stores):
        sets = [(1 << len(stores)) - 1]
    else:
        # A shop known only by its campaigns always gets company (store_picks.allow_pick_stores).
        others = max(limit, 1 if catalogue else 2) - 1
        sets = [sum(c) for c in combinations(bit.values(), min(others, len(stores)))]
    blocked = None
    for chosen in sets:
        missing = 0
        for sold_in, dishes in open_needs:
            if not sold_in & chosen:
                missing |= dishes
        blocked = missing if blocked is None else blocked & missing
        if not blocked:
            break
    return frozenset(n for n in range((blocked or 0).bit_length()) if blocked >> n & 1)


def unbuyable_recipes(prepared, links, shop, shopping):
    online = {s.store_id for s in prepared.stores if _is_online(s)}
    wanted = shopping.store_ids or [s.store_id for s in prepared.stores]
    stores = {c for s in wanted for c in shop_contexts(prepared, s)} - online - {shop}
    return _unbuyable(links, shop, products_catalogue(prepared, shop), tuple(sorted(stores)), shopping.max_stores)


def product_facts(prepared):
    """product -> its declared facts, or None when they are not about this very observation of it."""
    from app.services.personal_source_facts import cached_retained_facts

    facts = cached_retained_facts(prepared)

    def fact_of(product):
        fact, source = facts.get((product.store_id, product.product_id)), product.source_provenance
        if fact and not (fact.source and fact.source_product_id == product.product_id
                         and source and fact.source_snapshot_id == source.source_snapshot_id):
            return None
        return fact

    return fact_of


def _checker(prepared, choices):
    """Whether the planner would accept the item itself for this person."""
    profile = choices.profile()
    if not profile.exclusions and not profile.allergies:
        return lambda product: True
    from app.services.personal_policy import PolicyConflict, check_product

    fact_of = product_facts(prepared)

    def accepted(product):
        try:
            check_product(product, profile, fact_of(product))
        except PolicyConflict:
            return False
        return True

    return accepted


def _best_offer(product, date):
    active = [o for o in product.offers if o.is_active(date) and o.price and campaign_recipes.is_campaign(product, o)]
    return min(active, key=lambda o: o.price / o.required_packages) if active else None


def _food(product):
    from app.services.personal_policy import is_nonfood

    category = f"{product.category.casefold()} "
    return not is_nonfood(product.name) and not category.startswith(_NOT_FOOD)


# What people cook with comes before what they snack on.
_COOKING = ("kött", "fågel", "fisk", "skaldjur", "frukt", "grönt", "grönsak", "mejeri", "ost", "ägg", "färskvaror",
            "delikatess", "manuell", "chark")
_SNACKS = ("godis", "snacks", "choklad", "glass", "dryck", "läsk", "kaffebröd", "kondis", "fika", "kakor", "kiosk", "chips")


def _shelf(product):
    """0 for fresh food, 1 for other food, 2 for snacks and drinks; from the shop's own category."""
    category = (product.category or "").casefold()
    if any(word in category for word in _SNACKS):
        # "Bröd & Kakor > Bröd" is bread; the shelf below says which.
        return 1 if category.startswith("bröd") and "> bröd" in category else 2
    return 0 if any(word in category for word in _COOKING) else 1


def _measure(q, unit):
    large, small = ("kg", "g") if unit == "g" else ("l", "ml")
    return (f"{q / 1000:g} {large}" if q >= 1000 else f"{q:g} {small}").replace(".", ",")


def _amount(product):
    terms = product.purchase_terms
    if terms and terms.purchase_form == "variable_package":  # Each piece has its own weight.
        if terms.minimum_package_g and terms.maximum_package_g:
            low, high = _measure(terms.minimum_package_g, "g"), _measure(terms.maximum_package_g, "g")
            return f"{low.split()[0] if low.split()[1] == high.split()[1] else low}–{high}"
        if terms.approximate_package_g:
            return f"ca {_measure(terms.approximate_package_g, 'g')}"
    q, unit = product.package_quantity, product.package_unit
    if not q or unit not in {"g", "ml", "st"}:
        return None
    return f"{q:g} st".replace(".", ",") if unit == "st" else _measure(q, unit)


_WITH_DEPOSIT = {"verified_separately", "estimated_separately", "unknown"}


def _offer_row(product, offer, key, *, picture):
    from app.models.product import SaleModel

    weighed = getattr(offer, "price_basis_unit", "package") == "kg" or (
        product.sale_model in {SaleModel.SOLD_BY_WEIGHT, SaleModel.VARIABLE_WEIGHT_PACKAGE}
        and (product.sale_unit or "").casefold() == "kg")
    price = round(offer.price, 2)
    regular = product.price if product.price and product.price * offer.required_packages > price else None
    terms = offer.purchase_terms or product.purchase_terms
    return {
        "store_id": product.store_id, "product_id": product.product_id, "product_key": key,
        "name": product.name, "brand": product.brand, "amount": _amount(product), "price": price,
        "packages": offer.required_packages, "unit": "kg" if weighed else "st",
        "regular_price": round(regular, 2) if regular else None,
        "member": str(getattr(offer.eligibility, "value", offer.eligibility) or "") == "member",
        "max_quantity": offer.max_quantity, "max_weight_g": terms.maximum_purchase_g if terms else None,
        # "+ pant": the shop says so. A drink whose shop says nothing about a deposit gets no words of ours.
        "deposit": offer.deposit is not None or bool(terms and terms.deposit_status in _WITH_DEPOSIT),
        "valid_to": offer.valid_to.isoformat() if offer.valid_to else None,
        "picture": picture,
    }


ANYWHERE = Shopping()
_cache: OrderedDict = OrderedDict()
_cache_lock = Lock()


def _campaigns(prepared, links, date):
    """[(what the item can be bought for, its row)]: today's campaigns, the same whatever a person chooses."""
    keys, picture = prepared.product_keys, campaign_images.enabled()

    def work():
        rows = []
        for position in campaign_recipes.campaign_positions(prepared, date):
            product = prepared.universe.products[position]
            if (offer := _best_offer(product, date)) is not None:
                needs = links.products.get((product.store_id, product.product_id), ()) if links else ()
                row = _offer_row(product, offer, keys.get(position), picture=picture)
                rows.append((position, needs, {**row, "food": _food(product), "shelf": _shelf(product)}))
        return rows

    return campaign_recipes.once(prepared, ("campaign rows", date, links is not None, picture), work)


def _area(prepared, choices, shopping):
    """Every shop's campaigns with the number of suitable dishes, for one set of choices."""
    links, date = campaign_recipes.current(prepared), today()
    key = (id(prepared), prepared.universe.universe_id, date, links is not None, choices.model_dump_json(),
           shopping.model_dump_json())
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    result = _counted(prepared, links, date, choices, shopping)
    with _cache_lock:
        _cache[key] = result
        while len(_cache) > 12:
            _cache.popitem(last=False)
    return result


def _counted(prepared, links, date, choices, shopping):
    """{shop: its campaigns, each with the number of suitable dishes}"""
    # Before the links are ready the shops and campaigns are shown without touching the library.
    recipes = campaign_recipes.library() if links else ()
    suitable = suitable_recipes(choices) if links else frozenset()
    accepted = _checker(prepared, choices) if links and choices.avoided else None

    @cache
    def dishes(shop, position):
        """{base_id: best role} for dishes that suit and can be bought, and the dishes that do not suit."""
        fits, others, missing = {}, set(), unbuyable_recipes(prepared, links, shop, shopping)
        for number, rank in links.needs[position].recipes:
            base = recipes[number].design.base_id
            if number not in suitable:
                others.add(base)
            elif number not in missing:
                fits[base] = min(rank, fits.get(base, rank))
        return fits, others

    result = {}
    for position, needs, row in _campaigns(prepared, links, date):
        fits, others = {}, set()
        for number in needs:
            suits, against = dishes(row["store_id"], number)
            for base, rank in suits.items():
                fits[base] = min(rank, fits.get(base, rank))
            others |= against
        # A herb or spice belongs to hundreds of dishes; a main ingredient decides the dish.
        main = {b for b, rank in fits.items() if rank < 3} or set(fits)
        ok = not needs or accepted is None or accepted(prepared.universe.products[position])
        result.setdefault(row["store_id"], []).append({
            **row, "recipes": len(main) if ok else 0,
            "hidden": len(others - fits.keys()) if ok else len(others | fits.keys()),
            "rank": min(fits.values(), default=9) if ok else 9, "checked": ok})
    return result


def _saving(row):
    if not row["regular_price"]:
        return 0
    return 1 - row["price"] / (row["regular_price"] * row["packages"])


def offers_in(prepared, store_id, choices, shopping=ANYWHERE):
    """One shop's campaigns: the ones with recipes first, each item once."""
    return _of_shop(prepared, store_id, _area(prepared, choices, shopping))


def _of_shop(prepared, store_id, area):
    best = {}
    for context in shop_contexts(prepared, store_id):
        for row in area.get(context, ()):
            identity = (" ".join(row["name"].casefold().split()), (row["brand"] or "").casefold(), row["amount"])
            other = best.get(identity)
            if other is None or (row["recipes"], -row["price"] / row["packages"]) > (other["recipes"], -other["price"] / other["packages"]):
                best[identity] = row
    rows = sorted(best.values(), key=lambda r: (r["rank"], -_saving(r), r["name"]))
    others = [r for r in rows if not r["recipes"] and r["food"]]
    return [r for r in rows if r["recipes"]], sorted(others, key=lambda r: (r["shelf"], -_saving(r), r["name"]))


@lru_cache(maxsize=8)
def _history(city, database, _minute):
    from app.services.store_collection_history import offer_collection_history

    return offer_collection_history(city, database)


def _campaigns_unread(prepared, store, now=None):
    """Whether the shop's campaigns could not be read last time, so that some may be missing.

    Either its own campaign source failed, or its whole range (where Hemköp's and
    Willys campaigns are) is from before this week's Monday night collection.
    """
    import os
    from datetime import UTC, timedelta

    from grocery_data.app.services.campaign_refresh_policy import collection_slots

    now = now or datetime.now(UTC)
    url = os.getenv("GROCERY_DATABASE_URL", "")
    if url.startswith("sqlite:///"):
        history = _history(prepared.universe.key.city, url.removeprefix("sqlite:///"), int(now.timestamp() // 60))
        row = history.get((store.chain, store.physical_store_external_id))
        if row and row["problem"] == "unread":
            return True
    source = store.source_provenance
    if store.chain not in {"hemkop", "willys"} or store.coverage == "offers_only" or not source or not source.source_observed_at:
        return False
    if source.approximate_from:
        return False  # The age of another shop's range says nothing about this shop's campaigns.
    monday, _ = collection_slots(now, frozenset({0}))
    return source.source_observed_at < monday and now > monday + timedelta(hours=12)


def _is_online(store):
    return str(store.price_context_type or "").casefold() == "online_fulfillment"


def _mark(with_recipes, others):
    """(campaigns, how many have recipes, when most of them end): what a shop's marker says."""
    ends = Counter(r["valid_to"] for r in [*with_recipes, *others] if r["valid_to"]).most_common(1)
    return len(with_recipes) + len(others), len(with_recipes), ends[0][0] if ends else None


def marks(prepared, links, date):
    """{shop: its marker} for somebody who has not chosen anything yet.

    Worked out when the list is written (price_list_on_disk). The map of every shop looked through
    all campaigns of every municipality at each visit: 30 seconds and 2.5 GB with 34 (2026-12-29).
    """
    area = _counted(prepared, links, date, MapChoices(), ANYWHERE)
    return {s.store_id: _mark(*_of_shop(prepared, s.store_id, area)) for s in prepared.stores if not _is_online(s)}


def overview(prepared, contexts, choices, shopping=ANYWHERE):
    """An area's shops on the map of every shop.

    How many campaigns have recipes is left out for a person with choices of their own;
    that is worked out when they open a shop.
    """
    links, date = campaign_recipes.current(prepared), today()
    ahead = getattr(prepared, "ahead", None)
    # A list that has not been replaced for days has no numbers for today.
    found = (ahead.marks.get(date.isoformat()) if ahead is not None else None) or campaign_recipes.once(
        prepared, ("marks", date, links is not None), lambda: marks(prepared, links, date))
    if choices.dinner == MealRecipeChoices():  # Asked, without a limit.
        choices = choices.model_copy(update={"dinner": None})
    usual = choices == MapChoices() and shopping == ANYWHERE

    def mark(store_id):
        campaigns, with_recipes, ends = found[store_id]
        return campaigns, with_recipes if usual else None, ends

    return _markers(prepared, contexts, mark)


def shops(prepared, contexts, choices, shopping=ANYWHERE):
    """Markers for the shops of an area; ``contexts`` comes from the ordinary shop lookup."""
    return _markers(prepared, contexts, lambda store_id: _mark(*offers_in(prepared, store_id, choices, shopping)))


def _markers(prepared, contexts, mark):
    by_id, rows = {s.store_id: s for s in prepared.stores}, []
    ordinary = prepared.ahead.remembered if getattr(prepared, "ahead", None) is not None else campaign_recipes.once(
        prepared, "remembered prices", lambda: Counter(
            p.store_id for p in prepared.universe.products if is_remembered_price(p)))
    for context in contexts:
        store = by_id.get(context["context_id"])
        if store is None or _is_online(store):
            continue
        campaigns, with_recipes, ends = mark(store.store_id)
        place = position_of(store)
        rows.append({
            "store_id": store.store_id, "name": store.name, "logo": logo_of(store),
            "latitude": place[0] if place else None, "longitude": place[1] if place else None,
            "address": place[2] if place else store.address, "campaigns": campaigns,
            "with_recipes": with_recipes, "valid_to": ends,
            "campaigns_unread": _campaigns_unread(prepared, store),
            "offers_only": store.coverage == "offers_only", "ordinary_prices": ordinary[store.store_id],
            **({"approximate_from": store.source_provenance.approximate_from}
               if store.source_provenance and store.source_provenance.approximate_from else {}),
        })
    return rows


def campaign_product(prepared, store_id, product_id):
    """The item while its campaign lasts, otherwise None."""
    position, date = prepared.position_of.get((store_id, product_id)), today()
    current = campaign_recipes.once(prepared, ("campaign places", date), lambda: frozenset(
        campaign_recipes.campaign_positions(prepared, date)))
    return prepared.universe.products[position] if position in current else None


def foods_of(prepared, product, choices):
    """The ingredients of Smako's recipes that the item can be bought for; none when it goes against the choices."""
    links = campaign_recipes.current(prepared)
    needs = links.products.get((product.store_id, product.product_id), ()) if links is not None else ()
    return list(dict.fromkeys(links.needs[n].ingredient for n in needs)) if needs and _checker(prepared, choices)(product) else []


def recipes_for(prepared, store_id, product_id, choices, servings, shopping=ANYWHERE, *, at_home=(), sort="fit"):
    """Smako's dishes for one campaign item: where it matters most first, or the cheapest per portion.

    A dish with several sizes (recipe_sizes.py) has them all in ``sizes``, each with its price; the row
    itself is the one that costs least to buy. ``not_sold`` are the sizes the shops cannot supply.
    """
    from app.services import recipe_sizes
    from app.services.recipe_popularity import popularity
    from app.services.recipe_search import _summary

    links = campaign_recipes.current(prepared)
    if links is None:
        return {"recipes": [], "total": 0, "hidden": 0, "missing": 0, "ingredients": [], "checked": True, "ready": False}
    product = campaign_product(prepared, store_id, product_id)
    if product is None:
        return None
    needs = links.products.get((store_id, product_id), ())
    library, suitable = campaign_recipes.library(), suitable_recipes(choices)
    if needs and not _checker(prepared, choices)(product):
        return {"recipes": [], "hidden": 0, "missing": 0, "ingredients": [], "checked": False, "ready": True}
    blocked = unbuyable_recipes(prepared, links, store_id, shopping)
    # With allergies the planner buys the staples too, as it has to read their declarations.
    costs = recipe_costs.Prices(prepared, links, product, _best_offer(product, today()), shopping,
                                home=() if choices.profile().allergies else at_home,
                                accepted=_checker(prepared, choices) if choices.avoided else None)
    variants, hidden, missing, names = {}, set(), set(), []
    for number in needs:
        need = links.needs[number]
        names.append(need.ingredient)
        for index, rank in need.recipes:
            recipe = library[index]
            if index not in suitable:
                hidden.add(recipe.design.base_id)
                continue
            if index in blocked:
                missing.add(recipe.design.base_id)
                continue
            amount = sum(i.quantity for i in recipe.ingredients if i.canonical_name == need.ingredient)
            variants.setdefault(recipe.design.base_id, []).append((rank, recipe, need.ingredient, amount, index))
    best = min((v[0] for rows in variants.values() for v in rows), default=3)
    chosen = []
    for base, rows in variants.items():
        rows.sort(key=lambda v: (v[0], len(v[1].ingredients), v[1].design.variant_id))
        rank, recipe, ingredient, amount, index = rows[0]
        if rank == 3 and best < 3:
            continue
        usable = {}  # An item that fits two ingredients of a recipe counts for the more important one.
        for _, _, ingredient_, _, index_ in rows:
            usable.setdefault(index_, ingredient_)
        every = recipe_sizes.siblings(recipe, library)
        sizes = [(i, usable[i]) for i in every.values() if i in usable] or [(index, ingredient)]
        chosen.append((rank, -(popularity(base) or 3), -amount, recipe.name, sizes, [s for s, i in every.items() if i in blocked]))
    chosen.sort(key=lambda row: row[:4])
    found = []
    for *_, sizes, not_sold in chosen if sort == "price" else chosen[:MAX_RECIPES]:
        rows = []
        for index, ingredient in sizes:
            wanted = recipe_costs.in_portions(library[index], servings)
            rows.append((wanted, ingredient, costs.of(index, wanted, ingredient)))
        # The first of the cheapest: the smallest one when none has a price.
        found.append((min(rows, key=lambda row: row[2]["total"] if row[2] else float("inf")), rows, not_sold))
    if sort == "price":  # A dish without a price comes last, in the ordinary order.
        found.sort(key=lambda row: row[0][2]["portion"] if row[0][2] else float("inf"))

    def shown(wanted, ingredient, price):
        return {**_summary(wanted), "ingredient": ingredient, "price": price}

    found = [{**shown(*first), **({"sizes": [shown(*row) for row in rows]} if len(rows) > 1 else {}),
              **({"not_sold": not_sold} if not_sold else {})} for first, rows, not_sold in found[:MAX_RECIPES]]
    return {"recipes": found, "total": len(chosen), "hidden": len(hidden - variants.keys() - missing),
            "missing": len(missing - variants.keys()),
            "ingredients": list(dict.fromkeys(names)), "checked": True, "ready": True}
