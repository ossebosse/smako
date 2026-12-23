"""Nutrition per portion of a suggested dish, to keep it within the person's limits.

The values are the planner's own evidence (PersonalPlanner.nutrition_evidence)
for the cheapest product that has any, per ingredient. The plan checks the
products it really buys, so these numbers only sort out what cannot fit. A dish
with an ingredient nobody declares is left out, as the plan would refuse it.
"""

from __future__ import annotations

import math

from app.services import recipe_costs

MACROS = ("protein_g", "carbs_g", "fat_g", "kcal")


class Nutrition:
    def __init__(self, prepared, settings, links, limits):
        from app.services.nutrition_prewarm import plain_request
        from app.services.personal_nutrition import requested_nutrients
        from app.services.personal_planner import PersonalPlanner

        self.links, self.products = links, prepared.universe.products
        self.wanted, self.limits = requested_nutrients(limits), limits.model_dump()
        # Only asked for its evidence; nothing is planned.
        self.planner = PersonalPlanner(plain_request(prepared), settings, prepared, {
            "id": "suggestions", "revision": 0, "profile": None, "items": [], "reservations": {}, "events": {}})
        self._declared, self._known = {}, {}

    def _evidence(self, number, need, recipe):
        """{nutrient: per 100 g or ml} of the cheapest declared product, or None."""
        recipe_key = self.planner._nutrition_recipe_key(recipe, need.ingredient, self.wanted)
        if recipe_key is None:
            return None
        key = (number, recipe_key)
        if key not in self._declared:
            self._declared[key] = None
            for position, *_ in sorted(need.prices, key=_unit_price):
                fact = self.planner.nutrition_evidence(
                    self.products[position], need.ingredient, need.unit, self.wanted, recipe)
                if (fact and fact.nutrition_unit == need.unit and fact.nutrition_basis
                        and fact.nutrition_preparation == "as_sold" and self.wanted <= fact.nutrition.keys()
                        and all(math.isfinite(fact.nutrition[k]) and fact.nutrition[k] >= 0 for k in self.wanted)):
                    self._declared[key] = {k: fact.nutrition[k] for k in self.wanted}
                    break
        return self._declared[key]

    def of(self, index, recipe):
        """{nutrient: per portion} for the nutrients with a limit, or None when something is undeclared."""
        if index not in self._known:
            self._known[index] = self._sum(index, recipe)
        return self._known[index]

    def _sum(self, index, recipe):
        total, amounts = dict.fromkeys(self.wanted, 0.0), recipe_costs.amounts(recipe)
        for number, need in self.links.by_recipe.get(index, ()):
            amount = amounts.get((need.ingredient, need.unit))
            found = None if amount is None else self._evidence(number, need, recipe)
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
