"""What a recipe on another site holds and costs, shown like one of Smako's own.

Owner decisions 2026-12-16 and 2027-01-01. The lines are the ones "Recept från en
länk" reads, the products are the planner's own for a person's own recipe, and the
sums are recipe_costs.py. Unlike Smako's own recipes these are often read only in
part, so what has no price is named and the sum is said to be the least the dish costs.
"""

from __future__ import annotations

from app.services.recipe_costs import Checkout, Prices, amounts, checkouts, shops_to_buy_in, to_buy

_NOT_BOUGHT = {"heading", "not_bought", "pantry"}


def _left_out(line):
    return line["status"] in _NOT_BOUGHT or (line["status"] == "no_amount" and bool(line.get("optional")))


def _asks(line):
    """"nöt- eller blandfärs": the person chooses when the recipe is added."""
    return len(line.get("choices") or ()) > 1


def _counted(line):
    """Whether Smako has an amount it can buy."""
    return bool(not _asks(line) and line["quantity"] and line["unit"]
                and not (line["status"] == "unit_differs" and line.get("recipe_unit")))


def _name(line):
    return (line["name"] or line["text"])[:120]


def _scaled(line, scale):
    return max(0.01, round(line["quantity"] * scale, 2))


def as_recipe(draft, servings):
    """(recipe for ``servings`` portions, names of the lines without an amount) as the link dialog makes it.

    The recipe keeps its own size when the page does not say how many it serves.
    """
    from app.models.recipe import Recipe

    scale = servings / draft["servings"] if draft["servings"] else 1
    lines = [line for line in draft["ingredients"] if not _left_out(line)]
    rows = [{"name": _name(line), "quantity": _scaled(line, scale), "unit": line["unit"]} for line in lines if _counted(line)]
    without = [line for line in lines if not _counted(line)]
    missing = [_name(line) for line in without]
    if not rows:
        return None, missing
    unpriced = [{"name": _name(line), "text": line["text"][:300]} for line in without][:40]
    return Recipe.model_validate({"name": draft["name"], "servings": servings if draft["servings"] else 1, "ingredients": rows,
                                  "instructions": draft["instructions"], "source": draft["source"],
                                  **({"unpriced": unpriced} if unpriced else {})}), missing


def shown(draft, servings):
    """The recipe for the card: rows as in Smako's own recipes, and the recipe to add when nothing has to be asked.

    A row without an amount Smako can count keeps the page's own words. ``text`` is the
    page's words for a row that was converted to another unit, for ``from_servings`` portions.
    """
    scale = servings / draft["servings"] if draft["servings"] else 1
    rows = []
    for line in draft["ingredients"]:
        if line["status"] == "heading":
            rows.append({"part": line["text"]})
        elif _left_out(line) or not _counted(line):
            rows.append({"text": line["text"]})
        else:
            rows.append({"name": _name(line), "quantity": _scaled(line, scale), "unit": line["unit"],
                         **({"text": line["text"]} if line["status"] == "converted" else {})})
    recipe, _ = as_recipe(draft, servings)
    ask = "servings" if not draft["servings"] else "choice" if any(
        _asks(line) for line in draft["ingredients"] if not _left_out(line)) else "ingredients" if recipe is None else None
    return {"rows": rows, "count": sum("part" not in row for row in rows), "servings": servings if draft["servings"] else None,
            "from_servings": draft["servings"], "ask": ask,
            "recipe": None if ask else recipe.model_dump(mode="json", exclude_none=True)}


def says_too_little(name, missing, count):
    """Whether the sum would mislead: more than a third has no price, or what the dish is named after."""
    if len(missing) * 3 > count:
        return True
    title = name.casefold()
    return any(word[i:i + 5] in title for m in missing for word in m.casefold().split() for i in range(len(word) - 4))


class Pricer:
    """Prices for one person; the planner and its products are shared by every recipe looked at.

    Products are looked up only in the tapped shop and the person's own: Stockholm has 198 shops,
    and the prices of all the others were thrown away afterwards (owner question 2027-01-02).
    """

    def __init__(self, prepared, settings, choices, tapped=None, shopping=None):
        from app.services.background_work import plain_request
        from app.services.personal_planner import PersonalPlanner

        request = plain_request(prepared).model_copy(update={"membership_price_policy": "all_advertised"})
        if tapped and shopping and shopping.store_ids:
            own = {tapped}.union(*shops_to_buy_in(prepared, tapped, shopping)).intersection(request.allowed_store_ids)
            request = request.model_copy(update={"allowed_store_ids": sorted(own) or request.allowed_store_ids})
        self.prepared, self.profile = prepared, choices.profile()
        self.planner = PersonalPlanner(request, settings, prepared, {
            "id": "store-map", "revision": 0, "profile": None, "items": [], "reservations": {}, "events": {}},
            library_generation=1)  # Only products are looked up, so the rest of the recipe library is not built.
        self.checkout = Checkout(self.planner, checkouts(self.planner))

    def needs(self, recipe):
        from app.services.campaign_recipes import Need
        from app.services.personal_policy import PolicyConflict

        needs = []
        for (name, unit), amount in amounts(recipe).items():
            prices = []
            try:
                found = self.planner.resolve(name, amount, unit, profile=self.profile, recipe=recipe)
            except PolicyConflict:
                found = ()
            for position, candidate in found:
                if terms := self.checkout.terms(name, unit, candidate, amount):
                    prices.append((position, *terms))
            needs.append(Need(name, unit, (), (), tuple(prices)))
        return tuple(needs)

    def price(self, draft, product, offer, servings, shopping, *, at_home=()):
        """{"portion", "total", "servings", "packages", "missing", "uses_item"}.

        ``total`` is None when there is no sum worth showing; ``missing`` then says why.
        """
        from app.services.campaign_recipes import Links

        recipe, missing = as_recipe(draft, servings)
        if recipe is None:
            return {"portion": None, "total": None, "servings": None, "packages": None, "missing": missing, "uses_item": None}
        needs = self.needs(recipe)
        links = Links(self.prepared.universe.universe_id, needs, {})
        identity = (product.store_id, product.product_id)
        products = self.prepared.universe.products
        item = next((n for n in needs for p, *_ in n.prices if (products[p].store_id, products[p].product_id) == identity), None)
        home = () if self.profile.allergies else at_home
        prices = Prices(self.prepared, links, product, offer, shopping, home=home)
        rows = to_buy(recipe, list(enumerate(needs)), prices.home) or []
        found, unknown = prices.known(rows, item.ingredient if item else None, recipe.servings)
        missing = list(dict.fromkeys([*missing, *(needs[n].ingredient for n in unknown)]))
        if found is None or says_too_little(recipe.name, missing, len(missing) + len(rows) - len(unknown)):
            found = {"portion": None, "total": None, "servings": None, "packages": None}
        elif not draft["servings"]:
            found.update(portion=None, servings=None)
        return {**found, "missing": missing, "uses_item": item is not None}


def price(prepared, settings, draft, product, offer, choices, servings, shopping, *, at_home=()):
    """One recipe's price, see ``Pricer.price``."""
    return Pricer(prepared, settings, choices, product.store_id, shopping).price(draft, product, offer, servings, shopping, at_home=at_home)
