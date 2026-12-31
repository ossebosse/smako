"""What the campaign items on a shopping list cost, in shops where Smako only knows the campaigns.

Owner request 2026-12-31: a person whose shops have no ordinary prices in Smako can keep them.
The list then has everything the recipes need, and a price only where one of the shops has the
ingredient on campaign today. The products are the planner's own for each recipe
(campaign_recipes.py, or PersonalPlanner.resolve for a person's own recipe) and the sums are its
checkout (recipe_costs.py): whole packages, "2 för" and loose weight. An ingredient that is not
on campaign, or that cannot be bought in the needed amount, gets no price. "4 för 60" when the
list needs one is told but not counted, unless the person chose that item on the map.
"""

from __future__ import annotations

import re
from math import ceil

from app.services import campaign_recipes, store_map
from app.services.recipe_costs import Checkout, buy, packages
from app.services.store_picks import shop_contexts


def plain(name):
    """The name as the list shows it: "lök [2]" is the second line with onion."""
    return re.sub(r"\s*\[\d+\]$", "", str(name or "")).strip().casefold()


def _places(prepared):
    """The library's recipe IDs and where each recipe is, kept with the price list."""
    from app.services.complete_recipes import identity

    library = campaign_recipes.library()
    return campaign_recipes.once(prepared, ("recipe places", id(library)), lambda: {
        identity(recipe): number for number, recipe in enumerate(library)})


def _in_library(links, recipe, number, row):
    """[{product: terms}] for a row of the list; None when the recipe's need for it has no price."""
    from app.services.ingredient_preparations import method_for

    found = []
    for item in recipe.ingredients:
        if plain(item.name) != plain(row.name) or item.unit != row.unit:
            continue
        name = item.canonical_name or item.name
        need = next((n for _, n in links.by_recipe.get(number, ()) if n.ingredient == name and n.unit == row.unit), None)
        # Yolks and whites come from the same eggs, so a price for each would count the eggs twice.
        if need is None or method_for(recipe, name):
            return None
        found.append({position: terms for position, *terms in need.prices})
    return found


def _in_own(planner, checkout, recipe, row, profile):
    """The same for a person's own recipe, which the library does not know."""
    from app.services.ingredient_preparations import method_for
    from app.services.personal_policy import PolicyConflict
    from app.services.recipe_costs import amounts

    written = {item.canonical_name or item.name for item in recipe.ingredients if plain(item.name) == plain(row.name)}
    found = []
    for name, unit in amounts(recipe):
        if unit != row.unit or (plain(name) != plain(row.name) and name not in written):
            continue
        if method_for(recipe, name):
            return None
        try:
            resolved = planner.resolve(name, row.quantity, unit, profile=profile, recipe=recipe)
        except PolicyConflict:
            return None
        found.append({position: terms for position, candidate in resolved
                      if (terms := checkout.terms(name, unit, candidate, row.quantity))})
    return found


def _own_good(planner, checkout, prepared, extra, stores, profile):
    """(amount, {product: terms}) for one of the person's own goods, looked up as the planner does for its extras."""
    from app.services.generic_items import sold_amount
    from app.services.personal_policy import PolicyConflict, is_nonfood

    quantity, unit = extra.quantity, extra.unit
    if extra.kind == "generic" and unit == "st":
        quantity, unit = sold_amount(prepared, extra.query, quantity, stores)
    try:
        resolved = planner.resolve_choices(
            extra.query, quantity, unit, alternatives=extra.alternatives, product_key=extra.product_key, properties=extra.properties,
            profile=profile, food=not is_nonfood(extra.query), campaign_choice=extra.kind == "campaign", purchase_units=extra.purchase_units)
    except PolicyConflict:
        return quantity, {}
    return quantity, {position: terms for position, candidate in resolved
                      if (terms := checkout.terms(extra.query, unit, candidate, quantity))}


def _is_ordinary(product, offer, count, total):
    """Whether the checkout took the shelf price, as when the campaign does not apply to the purchase."""
    if not count or not product.price or offer.price_basis_unit == "kg" or offer.price >= product.price * offer.required_packages:
        return False
    return total >= product.price * count - 0.005


def _planner(prepared, settings):
    from app.services.background_work import plain_request
    from app.services.personal_planner import PersonalPlanner

    request = plain_request(prepared).model_copy(update={"membership_price_policy": "all_advertised"})
    return PersonalPlanner(request, settings, prepared, {
        "id": "store-map", "revision": 0, "profile": None, "items": [], "reservations": {}, "events": {}},
        library_generation=1)  # Only products are looked up, as in linked_recipe_costs.py.


def prices(prepared, settings, rows, *, recipe_ids=(), recipes=(), extras=(), picks=(), store_ids=(), choices=None):
    """{"ready", "rows": [...], "extras": [...]}: what is on campaign, with its item, shop, packages and price.

    ``rows`` is the list as the person sees it: one per food, for all recipes together. A product
    has to suit every recipe that shares the row. An item chosen on the map comes before others.
    ``extras`` are the person's own goods. Each answer says which "row" or "extra" it belongs to.
    """
    choices = choices or store_map.MapChoices()
    links, date, products = campaign_recipes.current(prepared), store_map.today(), prepared.universe.products
    if recipe_ids and links is None:
        return {"ready": False, "rows": [], "extras": []}
    shop_of = {context: store for store in store_ids for context in shop_contexts(prepared, store)}
    names = {s.store_id: s.name for s in prepared.stores}
    on_campaign = {p for p in campaign_recipes.campaign_positions(prepared, date) if products[p].store_id in shop_of}
    accepted, keys = store_map._checker(prepared, choices), prepared.product_keys
    chosen = {(context, pick.product_key) for pick in picks for context in shop_contexts(prepared, pick.store_id)}
    library, places = (campaign_recipes.library(), _places(prepared)) if recipe_ids else ((), {})
    numbers = [places[i] for i in dict.fromkeys(recipe_ids) if i in places]
    planner = _planner(prepared, settings) if (recipes or extras) and on_campaign else None
    checkout = Checkout(planner) if planner else None

    def cheapest(quantity, options):
        """The campaign to buy ``quantity`` of, among products that are in every one of ``options``."""
        fits = [p for p in set.intersection(on_campaign, *map(set, options)) if accepted(products[p])]
        picked = [p for p in fits if (products[p].store_id, keys.get(p)) in chosen]
        best = None
        for position in picked or fits:
            product, (size, totals, group) = products[position], options[0][position]
            if (offer := store_map._best_offer(product, date)) is None:
                continue
            # Without an ordinary price "4 för 60" is one purchase of four. Loose weight has no packages.
            needed = packages(quantity, size / group) if size else None
            count = max(packages(quantity, size), ceil(offer.required_packages / group)) * group if size else None
            bought = buy((size, totals, group), quantity, at_least=offer.required_packages)
            if not bought or _is_ordinary(product, offer, count, bought[0]):
                continue  # Never an ordinary price under the name of a campaign.
            more = not picked and count is not None and count > needed
            rank = more, bought, position
            if best is None or rank < best[0]:
                best = rank, product, offer, count, needed
        if best is None:
            return None
        (more, (total, _used), _), product, offer, count, needed = best
        return {
            "store_id": shop_of[product.store_id], "store_name": names.get(product.store_id) or product.store_id,
            "name": product.name, "amount": store_map._amount(product),
            "packages": count, "total": None if more else round(total, 2),
            # Only with more packages than the list needs: "4 för 60 kr, du behöver 1".
            "deal": {"packages": count, "price": round(total, 2), "needed": needed} if more else None,
            # What it weighs decides the price.
            "estimated": count is None or offer.price_basis_unit == "kg",
            "member": str(getattr(offer.eligibility, "value", offer.eligibility) or "") == "member",
            "valid_to": offer.valid_to.isoformat() if offer.valid_to else None,
        }

    found, own = [], []
    for place, row in enumerate(rows):
        options = [_in_library(links, library[n], n, row) for n in numbers]
        if recipes and planner:
            options += [_in_own(planner, checkout, recipe, row, choices.profile()) for recipe in recipes]
        if None in options or not (options := [terms for part in options for terms in part]):
            continue
        if bought := cheapest(row.quantity, options):
            found.append({"row": place, **bought})
    for extra in extras if planner else ():
        quantity, option = _own_good(planner, checkout, prepared, extra, shop_of, choices.profile())
        if bought := cheapest(quantity, [option]):
            own.append({"extra": extra.id, **bought})
    return {"ready": True, "rows": found, "extras": own}
