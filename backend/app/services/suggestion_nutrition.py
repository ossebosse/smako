"""Nutrition per portion of a suggested dish, to keep it within the person's limits.

The values are the planner's own evidence (PersonalPlanner.nutrition_evidence)
for the cheapest product that has any, per ingredient. The plan checks the
products it really buys, so these numbers only sort out what cannot fit. The
plan buys only products that declare what the limits ask for, so the prices are
theirs too, and a dish with an ingredient nobody declares is left out.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from threading import Lock, Thread

from app.services import recipe_costs
from app.services.planner_processes import register_fork_safe

MACROS = ("protein_g", "carbs_g", "fat_g", "kcal")
WAIT = 5.0  # Seconds a request waits for the first reading; after that the page asks again.
KEPT = 2  # Price universes and sets of nutrients kept in memory.


class Evidence:
    """What the shops' products declare, for one price universe and one set of nutrients; shared by all persons."""

    def __init__(self, prepared, settings, links, wanted):
        from app.services.background_work import plain_request
        from app.services.personal_planner import PersonalPlanner

        self.links, self.products, self.wanted = links, prepared.universe.products, wanted
        # Only asked for its evidence; nothing is planned.
        self.planner = PersonalPlanner(plain_request(prepared), settings, prepared, {
            "id": "suggestions", "revision": 0, "profile": None, "items": [], "reservations": {}, "events": {}})
        self._declared, self._lock = {}, Lock()
        register_fork_safe(self)
        self._reader, self._failed = None, None

    def _after_fork(self):
        self._lock = Lock()

    def ready(self, wait=None):
        """Whether every library dish is read. The first time takes most of a minute for a whole city."""
        with self._lock:
            if self._reader is None:
                self._reader = Thread(target=self._read, name="suggestion-nutrition", daemon=True)
                self._reader.start()
        self._reader.join(WAIT if wait is None else wait)
        if self._failed is not None:
            _forget(self)
            raise self._failed
        return not self._reader.is_alive()

    def _read(self):
        from app.services import campaign_recipes

        try:
            for index, recipe in enumerate(campaign_recipes.library()):
                for number, _ in self.links.by_recipe.get(index, ()):
                    self.declared(number, recipe)
            self.planner.nutrition_cache.clear()  # What was found is kept here.
        except Exception as exc:  # noqa: BLE001 - told to the request that waits
            self._failed = exc

    def key(self, number, recipe):
        return self.planner._nutrition_recipe_key(recipe, self.links.needs[number].ingredient, self.wanted)

    def declared(self, number, recipe):
        """{position: {nutrient: per 100 g or ml}} of the products that declare enough, cheapest first."""
        recipe_key = self.key(number, recipe)
        if recipe_key is None:
            return {}
        key = (number, recipe_key)
        if key not in self._declared:
            need, found = self.links.needs[number], {}
            with self._lock:
                for position, *_ in sorted(need.prices, key=_unit_price):
                    fact = self.planner.nutrition_evidence(
                        self.products[position], need.ingredient, need.unit, self.wanted, recipe)
                    if (fact and fact.nutrition_unit == need.unit and fact.nutrition_basis
                            and fact.nutrition_preparation == "as_sold" and self.wanted <= fact.nutrition.keys()
                            and all(math.isfinite(fact.nutrition[k]) and fact.nutrition[k] >= 0 for k in self.wanted)):
                        found[position] = {k: fact.nutrition[k] for k in self.wanted}
            self._declared[key] = found
        return self._declared[key]


_shared, _shared_lock = OrderedDict(), Lock()


def _forget(gone):
    with _shared_lock:
        for key in [k for k, v in _shared.items() if v is gone]:
            del _shared[key]


def evidence(prepared, settings, links, wanted):
    key = (id(links), prepared.universe.universe_id, frozenset(wanted))
    with _shared_lock:
        found = _shared.get(key)
        if found is None or found.links is not links:
            found = _shared[key] = Evidence(prepared, settings, links, frozenset(wanted))
        _shared.move_to_end(key)
        while len(_shared) > KEPT:
            _shared.popitem(last=False)
    return found


class Nutrition:
    """One person's limits."""

    def __init__(self, prepared, settings, links, limits):
        from app.services.personal_nutrition import requested_nutrients

        self.links, self.wanted, self.limits = links, requested_nutrients(limits), limits.model_dump()
        self.evidence, self._known = evidence(prepared, settings, links, self.wanted), {}

    def ready(self):
        return self.evidence.ready()

    def products(self, number, recipe):
        """(what tells recipes apart, positions the plan may buy for the ingredient)"""
        return self.evidence.key(number, recipe), self.evidence.declared(number, recipe).keys()

    def of(self, index, recipe):
        """{nutrient: per portion} for the nutrients with a limit, or None when something is undeclared."""
        if index not in self._known:
            self._known[index] = self._sum(index, recipe)
        return self._known[index]

    def _sum(self, index, recipe):
        total, amounts = dict.fromkeys(self.wanted, 0.0), recipe_costs.amounts(recipe)
        for number, need in self.links.by_recipe.get(index, ()):
            amount = amounts.get((need.ingredient, need.unit))
            found = None if amount is None else next(iter(self.evidence.declared(number, recipe).values()), None)
            if found is None:
                return None
            for k in total:
                total[k] += found[k] * amount / 100
        return {k: round(total[k] / recipe.servings, 1) for k in MACROS if k in total}

    def fits(self, index, recipe):
        found = self.of(index, recipe)
        if found is None:
            return False
        low, high = ({k: self.limits.get(f"{side}_{k}") for k in found} for side in ("min", "max"))
        return all((low[k] is None or v >= low[k]) and (high[k] is None or v <= high[k]) for k, v in found.items())


def _unit_price(price):
    _, size, totals, _ = price
    first = next((t for t in totals if t), None)
    return float("inf") if first is None else first / (size or recipe_costs.LOOSE)
