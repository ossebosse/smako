"""What the recipes from other sites need, worked out when a price list is written.

Owner request 2027-01-02: in a large city the recipes for an item took 10–45 seconds, because
every shop's products were gone through for every ingredient. The saved recipes are known
beforehand, so what can be bought for their ingredients is written into the list's own file
(lists_on_disk.py) with its price, and a person's request only reads it. Every shop is kept.

- Only what at least ``USED_BY`` recipes ask for; the rest is looked up when somebody asks.
- Only for a person without allergies and "Ät inte"; their products are judged one by one.
- A product with a campaign, or with a price from members' receipts, is priced on the day.
- What is not in the file is looked up as before. The answer is the same either way.
"""

from __future__ import annotations

import hashlib
from array import array

from app.services import same_item

USED_BY = 2


def _key(lookup) -> str:
    return hashlib.sha256(repr(lookup).encode()).hexdigest()[:32]


def _wanted(prepared, planner, profile):
    """{key: (name, unit, recipe, largest amount)} of what several saved recipes ask for."""
    from app.services import external_recipe_facts
    from app.services.external_recipes import _for_area
    from app.services.linked_recipe_costs import as_recipe
    from app.services.recipe_costs import LARGEST_SERVINGS, amounts

    found: dict = {}
    for url in external_recipe_facts.saved():
        recipe, _ = as_recipe(_for_area(prepared, external_recipe_facts.draft(url)), LARGEST_SERVINGS)
        for (name, unit), amount in (amounts(recipe) if recipe else {}).items():
            row = found.setdefault(_key(planner.lookup_key(name, unit, profile=profile, recipe=recipe)),
                                   [name, unit, recipe, 0, 0])
            row[3], row[4] = max(row[3], amount), row[4] + 1
    return {key: row[:4] for key, row in found.items() if row[4] >= USED_BY}


def _of_the_day(product, learned) -> bool:
    """Whether what the product costs depends on the day, or on what receipts have taught."""
    return not same_item.every_day(product) or receipt_code(product) in learned


def receipt_code(product):
    from app.services.receipt_prices import gtin_key

    return gtin_key(product.gtin)


def build(prepared, settings) -> dict:
    """{"needs": {key: …}, "codes": {barcode: positions}, "shops": the shops that were open to choose}."""
    from app.services import receipt_prices
    from app.services.linked_recipe_costs import Pricer
    from app.services.store_map import MapChoices

    pricer = Pricer(prepared, settings, MapChoices())
    planner, products, learned = pricer.planner, prepared.universe.products, receipt_prices.codes()
    needs, codes = {}, {}
    for key, (name, unit, recipe, largest) in _wanted(prepared, planner, pricer.profile).items():
        rows = planner.every_days_products(name, largest, unit, profile=pricer.profile, recipe=recipe)
        if rows is None:
            continue
        kept, of_the_day, settled = rows
        places, which, terms = array("I"), array("H"), {}
        for position, candidate in kept:
            product = products[position]
            if _of_the_day(product, learned) or candidate.store_id != product.store_id:
                of_the_day.add(position)
            elif found := pricer.checkout.terms(name, unit, candidate, largest):
                places.append(position)
                which.append(terms.setdefault(found, len(terms)))
                if code := receipt_code(product):
                    codes.setdefault(code, set()).add(position)
        needs[key] = (places, which, tuple(terms), tuple(sorted(of_the_day)), largest, settled)
    return {"needs": needs, "codes": {code: tuple(sorted(rows)) for code, rows in codes.items()},
            "shops": frozenset(planner.store_ids)}


class Ready:
    """The needs in a list's file, for one person's planner."""

    def __init__(self, pricer):
        from app.services import receipt_prices

        self.pricer, self.planner = pricer, pricer.planner
        ahead = self.planner.prepared.ahead
        self.needs, self.shop_of = ahead.linked, self.planner.prepared.universe.products.shops
        self.allowed = frozenset(self.planner.store_ids)
        self.written, self.every_shop = ahead.linked_shops, ahead.linked_shops <= self.allowed
        self.learned = frozenset(p for code in receipt_prices.codes() for p in ahead.linked_codes.get(code, ()))
        # Known from receipts in a chosen shop, but only from the row of a shop that was not written.
        self.elsewhere = tuple(sorted(p for p in self.planner.on_receipts() if self.shop_of[p] not in self.written))

    def _found(self, name, unit, amount, recipe, positions):
        from app.services.personal_policy import PolicyConflict

        try:
            return self.planner.resolve(name, amount, unit, profile=self.pricer.profile, recipe=recipe, only=positions)
        except PolicyConflict:
            return ()

    def prices(self, name, unit, amount, recipe):
        """``campaign_recipes.Need.prices``, or None when it has to be looked up."""
        if not self.allowed <= self.written:
            return None
        known = self.needs.get(_key(self.planner.lookup_key(name, unit, profile=self.pricer.profile, recipe=recipe)))
        if known is None or self.elsewhere and self._found(name, unit, amount, recipe, self.elsewhere):
            return None
        places, which, terms, of_the_day, largest, settled = known
        if amount > largest or not (settled or self.every_shop):
            return None
        shop_of, allowed, learned = self.shop_of, self.allowed, self.learned
        rows = [(place, *terms[n]) for place, n in zip(places, which, strict=True)
                if shop_of[place] in allowed and place not in learned]
        if only := tuple(sorted({*of_the_day, *learned.intersection(places)} if learned else of_the_day)):
            rows += [(place, *priced) for place, candidate in self._found(name, unit, amount, recipe, only)
                     if (priced := self.pricer.checkout.terms(name, unit, candidate, amount))]
            rows.sort(key=lambda row: row[0])
        return tuple(rows)


def ready(pricer):
    """What was written with the list; None when it is not there, as for a list in memory."""
    ahead = getattr(pricer.planner.prepared, "ahead", None)
    return Ready(pricer) if ahead is not None and ahead.linked_shops else None
