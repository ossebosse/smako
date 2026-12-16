"""What a recipe on another site costs, once a person has asked Smako to read it.

Owner decision 2026-12-16. The lines are the ones "Recept från en länk" reads, the
products are the planner's own for a person's own recipe, and the sums are
recipe_costs.py. Unlike Smako's own recipes these are often read only in part, so
what has no price is named and the sum is said to be the least the dish costs.
Nothing is kept: the page was read for this person, now.
"""

from __future__ import annotations

from app.services.recipe_costs import Checkout, Prices, amounts, to_buy


def as_recipe(draft, servings):
    """(recipe for ``servings`` portions, names of the lines without an amount) as the link dialog makes it.

    The recipe keeps its own size when the page does not say how many it serves.
    """
    from app.models.recipe import Recipe

    scale = servings / draft["servings"] if draft["servings"] else 1
    rows, missing = [], []
    for line in draft["ingredients"]:
        if line["status"] in {"heading", "not_bought", "pantry"} or (line["status"] == "no_amount" and line.get("optional")):
            continue
        name = (line["name"] or line["text"])[:120]
        # "nöt- eller blandfärs": the person chooses when the recipe is added.
        if (len(line.get("choices") or ()) > 1 or not line["quantity"] or not line["unit"]
                or (line["status"] == "unit_differs" and line.get("recipe_unit"))):
            missing.append(name)
            continue
        rows.append({"name": name, "quantity": max(0.01, round(line["quantity"] * scale, 2)), "unit": line["unit"]})
    if not rows:
        return None, missing
    return Recipe.model_validate({"name": draft["name"], "servings": servings if draft["servings"] else 1, "ingredients": rows,
                                  "instructions": draft["instructions"], "source": draft["source"]}), missing


def says_too_little(name, missing, count):
    """Whether the sum would mislead: more than a third has no price, or what the dish is named after."""
    if len(missing) * 3 > count:
        return True
    title = name.casefold()
    return any(word[i:i + 5] in title for m in missing for word in m.casefold().split() for i in range(len(word) - 4))


def price(prepared, settings, draft, product, offer, choices, servings, shopping, *, at_home=()):
    """{"portion", "total", "servings", "packages", "missing", "uses_item"}.

    ``total`` is None when there is no sum worth showing; ``missing`` then says why.
    """
    from app.services.campaign_recipes import Links, Need
    from app.services.nutrition_prewarm import plain_request
    from app.services.personal_planner import PersonalPlanner
    from app.services.personal_policy import PolicyConflict

    recipe, missing = as_recipe(draft, servings)
    if recipe is None:
        return {"portion": None, "total": None, "servings": None, "packages": None, "missing": missing, "uses_item": None}
    request = plain_request(prepared).model_copy(update={"membership_price_policy": "all_advertised"})
    planner = PersonalPlanner(request, settings, prepared, {
        "id": "store-map", "revision": 0, "profile": None, "items": [], "reservations": {}, "events": {}},
        library_generation=1)  # Only products are looked up, so the rest of the recipe library is not built.
    checkout, needs = Checkout(planner), []
    for (name, unit), amount in amounts(recipe).items():
        prices = []
        try:
            found = planner.resolve(name, amount, unit, profile=choices.profile(), recipe=recipe)
        except PolicyConflict:
            found = ()
        for position, candidate in found:
            if terms := checkout.terms(name, unit, candidate, amount):
                prices.append((position, *terms))
        needs.append(Need(name, unit, (), (), tuple(prices)))
    links = Links(prepared.universe.universe_id, tuple(needs), {})
    identity = (product.store_id, product.product_id)
    products = prepared.universe.products
    item = next((n for n in needs for p, *_ in n.prices if (products[p].store_id, products[p].product_id) == identity), None)
    home = () if choices.profile().allergies else at_home
    prices = Prices(prepared, links, product, offer, shopping, home=home)
    rows = to_buy(recipe, list(enumerate(needs)), prices.home) or []
    found, unknown = prices.known(rows, item.ingredient if item else None, recipe.servings)
    missing = list(dict.fromkeys([*missing, *(needs[n].ingredient for n in unknown)]))
    if found is None or says_too_little(recipe.name, missing, len(missing) + len(rows) - len(unknown)):
        found = {"portion": None, "total": None, "servings": None, "packages": None}
    elif not draft["servings"]:
        found.update(portion=None, servings=None)
    return {**found, "missing": missing, "uses_item": item is not None}
