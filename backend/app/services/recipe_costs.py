"""What a suggested recipe costs: per portion, and what there is to pay for it.

Owner request 2026-12-16. Every price comes from the planner's own products for
the ingredient (PersonalPlanner.resolve) and its own checkout: whole packages,
loose weight, "2 för" and household limits. They are worked out once per price
universe together with campaign_recipes.py; looking at an item only adds up.

- The shops are the ones the plan may use, and the same shops cover the dish.
- The tapped item is bought in its shop, in as many packages as the campaign asks for.
- Per portion is the used share of exactly the packages that would be bought.
- An ingredient without a price gives no price at all, never one that is too low.
"""

from __future__ import annotations

import threading
import weakref
from collections import OrderedDict
from functools import lru_cache
from math import ceil
from operator import le

MOST_PACKAGES = 12
LARGEST_SERVINGS = 8  # As OfferRequest.servings in api/store_map.py.
MOST_EXTRA_SHOPS = 3  # Tried together when the plan may use every shop; each one has to save money.
LOOSE = 1000.0  # Loose weight is kept as the price of 1000 g or ml.


class Checkout:
    """Reads the planner's checkout for one product: (amount per purchase, totals for 1, 2, … purchases, packages).

    A purchase is one package, or the whole group (``packages``) when it is only sold as "2 för".
    """

    def __init__(self, planner, known=None):
        """``known``: what ``terms`` has found before for the same price list, day and person, see ``checkouts``."""
        from app.services.purchase_quantity_resolver import PurchaseQuantityResolver

        self._quotes = planner.optimizer._candidate_quotes
        self._resolver = PurchaseQuantityResolver()
        self._known = {} if known is None else known

    def _total(self, name, unit, amount, candidate):
        from app.models.ingredient import NormalizedIngredient

        need = NormalizedIngredient(canonical_name=name, required_quantity=amount, unit=unit, source_recipes=[])
        quotes = self._quotes(need, (candidate,))
        return round(float(quotes[0].total_price), 2) if quotes else None

    def terms(self, name, unit, candidate, largest):
        """None when the product cannot be bought by itself. ``largest`` is the largest amount a recipe needs."""
        # With the price: an item known from receipts can get another one during the day.
        key = (candidate.store_id, candidate.product_id, unit, candidate.usable_quantity, candidate.usable_unit,
               candidate.price, candidate.effective_price, candidate.member_price, candidate.selected_price_contract_id)
        known = self._known.get(key)
        if known is not None and len(known[1]) >= self._count(known[0], largest, candidate):
            return known
        found = self._resolver.resolve(candidate, required_quantity=1, required_unit=unit)
        if not found.resolved or not found.purchased_usable_quantity:
            return None
        size = float(found.purchased_usable_quantity)
        if size == 1 and found.packages_needed == 1 and unit != "st" and not found.waste_quantity:
            total = self._total(name, unit, LOOSE, candidate)
            terms = (0.0, (total,), 1) if total else None
        else:
            # Half a purchase under the limit, so that rounding never asks for one more.
            totals = tuple(self._total(name, unit, size * (n - 0.5), candidate)
                           for n in range(1, self._count(size, largest, candidate) + 1))
            terms = (size, totals, found.packages_needed or 1) if any(totals) else None
        if terms is not None:
            self._known[key] = terms
        return terms

    @staticmethod
    def _count(size, largest, candidate):
        if not size:
            return 1
        campaign = max((o.required_packages for o in candidate.offers), default=1)
        return min(MOST_PACKAGES, max(packages(largest, size), campaign))


KEPT_LISTS = 8  # Pairs of (price list, day) whose checkouts are kept.
KEPT_CHECKOUTS = 60_000  # Products for one list; the recipes of an item need a few thousand.
_checkouts: OrderedDict[tuple, tuple] = OrderedDict()
_checkouts_lock = threading.Lock()


def checkouts(planner):
    """What ``Checkout.terms`` has found for the planner's price list, kept for the next request.

    Half of the time for the recipes from other sites went to the same checkouts at every
    request (measured 2027-01-02). Only for planners made for everybody alike: what a person
    pays is part of the key, and everything else ``terms`` reads is in the list or in its own key.
    """
    prepared = planner.prepared
    key = (id(prepared), planner.pricing_date, planner.user.cache_identity, planner.request.membership_price_policy,
           planner.request.purchase_planning_mode)
    with _checkouts_lock:
        kept = _checkouts.get(key)
        if kept is None or kept[0]() is not prepared:
            # Never what keeps a replaced list in memory.
            kept = _checkouts[key] = (weakref.ref(prepared), {})
            while len(_checkouts) > KEPT_LISTS:
                _checkouts.popitem(last=False)
        _checkouts.move_to_end(key)
    if len(kept[1]) > KEPT_CHECKOUTS:
        kept[1].clear()
    return kept[1]


def packages(amount, size):
    return max(1, ceil(amount / size - 1e-9))


def buy(terms, amount, *, at_least=1):
    """(to pay, of which used) for ``amount``; None when that many cannot be bought."""
    size, totals, group = terms
    if not size:
        total = totals[0] * amount / LOOSE
        return total, total
    count = max(packages(amount, size), ceil(at_least / group))
    rounds, rest = divmod(count, len(totals))
    parts = ([totals[-1]] * rounds) + ([totals[rest - 1]] if rest else [])
    if any(p is None for p in parts):
        return None
    total = sum(parts)
    return total, total * min(1.0, amount / (size * count))


def amounts(recipe):
    """{(name, unit): amount} the recipe needs, as the planner adds them up."""
    from app.services.ingredient_normalizer import normalize_and_aggregate

    return {(i.canonical_name, i.unit): i.required_quantity for i in normalize_and_aggregate([recipe])}


def to_buy(recipe, needs, home):
    """[(need, amount to buy)]; yolk and white come from the same eggs, as in the plan."""
    from app.services.ingredient_preparations import input_quantity, method_for
    from app.services.staples import is_at_home

    wanted, rows, prepared = amounts(recipe), [], {}
    for number, need in needs:
        amount = wanted.get((need.ingredient, need.unit))
        if amount is None:
            return None
        if is_at_home(need.ingredient, home):
            continue
        method = method_for(recipe, need.ingredient)
        if method:
            prepared.setdefault(method, (number, {}))[1][need.ingredient] = amount
        else:
            rows.append((number, amount))
    return rows + [(number, input_quantity(method, parts)) for method, (number, parts) in prepared.items()]


_NOTHING = (float("inf"), 0.0)
_NOWHERE = 1e6  # The price of a row that no shop has, so that shops can still be compared.
_SLACK = 1e-6  # Rounding never hides a cheaper choice.


def _merged(a, b):
    return [min(x, y) for x, y in zip(a, b, strict=True)]


def _worth_trying(columns, only_equal):
    """The columns to try, cheapest first, without those that can never be the better choice."""
    different, kept = {}, []
    for column in columns:  # Whole chains have the same prices.
        different.setdefault(tuple(column) if only_equal else tuple(p[0] for p in column), column)
    for prices, column in sorted(different.items(), key=lambda row: sum(min(p[0], _NOWHERE) for p in row[1])):
        if only_equal or not any(all(map(le, have, prices)) for have, _ in kept):
            kept.append((prices, column))
    return [column for _, column in kept]


def best_shops(columns, most, extra=0.0, *, counted=None, price=None):
    """The purchases in the shops where it all costs least, one per row, or None.

    ``columns`` has one list per shop: (to pay, used) or None per row. The first shop is always
    used and at most ``most`` others; each of them has to save ``extra`` kronor. ``price`` tells
    what a column really costs (None: it cannot be bought) when that is more than the sum of its
    first ``counted`` rows.

    Two hundred shops make over a million groups of three, so most are never looked at. A shop
    saves at most as much beside others as it does alone. One that alone saves less than ``extra``
    is left out, and so is a group whose shops together cannot save enough to be the best.
    """
    here = [p or _NOTHING for p in columns[0]]
    kept = _worth_trying([_merged(here, [p or _NOTHING for p in column]) for column in columns[1:]], price is not None)
    prices = [[min(p[0], _NOWHERE) for p in column[:counted]] for column in (*kept, here)]
    best = [_NOWHERE, None]

    def look(cost, chosen):
        if cost >= best[0]:
            return
        if price is not None:
            column = here
            for i in chosen:
                column = _merged(column, kept[i])
            if (found := price(column)) is None or (cost := found + extra * len(chosen)) >= best[0]:
                return
        best[:] = cost, chosen

    def search(shops, column, cost, chosen):
        used = len(chosen) + 1
        tried = [(i, found := [x if x <= y else y  # noqa: FURB136 -- min() takes twice the time.
                               for x, y in zip(column, prices[i], strict=True)], sum(found)) for i in shops]
        if price is None:
            tried = [row for row in tried if cost - row[2] > extra - _SLACK]
        more = most - used
        # What the ``more`` shops after each one save at most.
        saved, top = [], []
        for _, _, total in reversed(tried):
            saved.append(sum(top))
            top = sorted([*top, max(0.0, cost - total - extra)], reverse=True)[:more]
        for (n, (i, found, total)), saving in zip(enumerate(tried, 1), reversed(saved), strict=True):
            look(total + extra * used, (*chosen, i))
            if more and total + extra * used - saving < best[0] + _SLACK:
                search([row[0] for row in tried[n:]], found, total, (*chosen, i))

    look(sum(prices[-1]), ())
    if kept and most > 0:
        search(range(len(kept)), prices[-1], sum(prices[-1]), ())
    if best[1] is None:
        return None
    for i in best[1]:
        here = _merged(here, kept[i])
    return here


def cheapest(columns, limit, extra=0.0):
    """The best (to pay, used) with at most ``limit`` more shops; None when they cannot cover it.

    ``columns`` has one list per shop, the first being the tapped one: (to pay, used) or None per
    ingredient. Another shop has to save ``extra`` kronor, as in the plan (owner decision 2026-11-15).
    """
    best = best_shops(columns, MOST_EXTRA_SHOPS if limit is None else limit, extra)
    if best is None and limit is None:  # Spread over more shops than that.
        best = [min((p for p in row if p), default=_NOTHING) for row in zip(*columns, strict=True)]
        if _NOTHING in best:
            return None
    return None if best is None else (sum(p[0] for p in best), sum(p[1] for p in best))


@lru_cache(maxsize=LARGEST_SERVINGS)
def _portions(servings, _library):
    from app.services.complete_recipes import identity
    from app.services.recipe_library import _registered_portions

    return {identity(r): r for r in _registered_portions(servings)}


def by_identity(servings):
    """{recipe ID: the library's recipe for ``servings`` portions}"""
    from app.services import campaign_recipes

    return _portions(servings, id(campaign_recipes.library()))


def in_portions(recipe, servings):
    """The same recipe for ``servings`` portions, or as it is when it has no such size."""
    from app.services import campaign_recipes
    from app.services.complete_recipes import identity

    if servings == recipe.servings:
        return recipe
    return _portions(servings, id(campaign_recipes.library())).get(identity(recipe), recipe)


def shop_at(products):
    """position -> the shop's id. A list on disk knows it without reading the product."""
    shops = getattr(products, "shops", None)
    return shops.__getitem__ if shops is not None else lambda position: products[position].store_id


def shops_to_buy_in(prepared, tapped, shopping):
    """The tapped shop and the person's own, each as the price contexts it has. Without a choice: every shop."""
    from app.services.store_picks import shop_contexts

    online = {s.store_id for s in prepared.stores if str(s.price_context_type or "").casefold() == "online_fulfillment"}
    wanted = shopping.store_ids or [s.store_id for s in prepared.stores]
    return {shop_contexts(prepared, s) - online for s in (tapped, *wanted)} - {frozenset()}


class Prices:
    """Prices for one person and one tapped item; used for every recipe of the item."""

    def __init__(self, prepared, links, product, offer, shopping, *, home=(), accepted=None):
        from app.services.personal_planner import extra_store_saving
        from app.services.store_picks import products_catalogue

        self.links, self.home = links, frozenset(home)
        self.products, self.accepted = prepared.universe.products, accepted
        self.shop_at = shop_at(self.products)
        self.identity = (product.store_id, product.product_id)
        self.at_least = offer.required_packages if offer is not None else 1
        shops = shops_to_buy_in(prepared, product.store_id, shopping)
        # price context -> its column; the tapped one is the first
        self.shop = {c: n for n, c in enumerate(dict.fromkeys((product.store_id, *sorted(c for s in shops for c in s))))}
        self.shops = len(self.shop)
        # The planner's own count: Hemköp's catalogue and campaigns are two contexts, unless every
        # shop fits; and a shop with campaigns only always gets company (store_picks.allow_pick_stores).
        most = max(shopping.max_stores or 0, 1 if products_catalogue(prepared, product.store_id) else 2)
        self.limit = None if shopping.max_stores is None or len(shops) <= most else most - 1
        self.extra = extra_store_saving()
        self._rows, self._more, self._suits = {}, {}, {}

    def _suitable(self, position):
        if self.accepted is None:
            return True
        if position not in self._suits:
            self._suits[position] = self.accepted(self.products[position])
        return self._suits[position]

    def _row(self, number, amount, tapped):
        """The cheapest purchase of one ingredient in each shop."""
        key = (number, round(amount, 3), tapped)
        if key in self._rows:
            return self._rows[key]
        row = [None] * self.shops
        options = self.links.needs[number].prices
        if tapped:
            # Without a price for the item itself there is none for the dish either: another
            # product would be somebody else's price.
            own = [t for p, *t in options
                   if self.shop_at(p) == self.identity[0] and self.products[p].product_id == self.identity[1]]
            bought = [(b, t[0], t[2]) for t in own if (b := buy(t, amount, at_least=self.at_least))]
            if bought:
                row[0], size, group = min(bought)
                # More than the recipe needs, because the campaign asks for it.
                self._more[key] = bool(size) and packages(amount, size / group) < self.at_least
            self._rows[key] = row
            return row
        for position, *terms in options:
            shop = self.shop.get(self.shop_at(position))
            if shop is None or (found := buy(terms, amount)) is None:
                continue
            if (row[shop] is None or found < row[shop]) and self._suitable(position):
                row[shop] = found
        self._rows[key] = row
        return row

    def of(self, number, recipe, ingredient):
        """The price in kronor of recipe ``number`` of the library, or None.

        ``packages`` is set when the campaign makes the person buy more than the recipe needs.
        """
        needs = self.links.by_recipe.get(number)
        rows = to_buy(recipe, needs, self.home) if needs else None
        if not rows:
            return None
        return self._sum(rows, ingredient, recipe.servings)

    def known(self, rows, ingredient, servings):
        """(price of the rows that have one or None, the needs that have none)."""
        priced = [(n, amount) for n, amount in rows if any(self._row(n, amount, self.links.needs[n].ingredient == ingredient))]
        kept = {n for n, _ in priced}
        return self._sum(priced, ingredient, servings) if priced else None, [n for n, _ in rows if n not in kept]

    def _sum(self, rows, ingredient, servings):
        table = [self._row(n, amount, self.links.needs[n].ingredient == ingredient) for n, amount in rows]
        columns = [list(column) for column in zip(*table, strict=True)]
        if ingredient is not None:
            found = cheapest(columns, self.limit, self.extra)
        else:  # The item is not in the dish, so any shop can be the first one.
            options = [cheapest([c, *columns[:n], *columns[n + 1:]], self.limit, self.extra) for n, c in enumerate(columns) if any(c)]
            found = min((o for o in options if o), default=None)
        if found is None:
            return None
        more = any(self._more.get((n, round(amount, 3), True)) for n, amount in rows
                   if self.links.needs[n].ingredient == ingredient)
        return {"portion": round(found[1] / servings, 2), "total": round(found[0], 2),
                "servings": servings, "packages": self.at_least if more else None}
