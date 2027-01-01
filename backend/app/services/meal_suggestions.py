"""Dishes that fit beside the ones the person has chosen, cheapest to add first.

Owner decision 2026-12-22: the person chooses recipes (campaigns, own recipes)
and Smako only fills in with suggestions; nobody gets a whole week made from
nothing. So there is no week search here. Each library dish gets the price of
*adding it*: what is left to buy after the pantry and after what the chosen
dishes leave over in the packages they already need.

Owner decision 2026-12-23: the same suggestions fill the empty meals of a week
(``fill``), and they follow Gillar extra, the nutrition limits and the organic
share too. What the plan would refuse is not suggested.

The prices are the planner's own (campaign_recipes.py, recipe_costs.py), worked
out once per price universe. The plan still checks and prices the dish exactly
when the person adds it, so these prices are shown as approximate.
"""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations

from app.services import campaign_recipes, recipe_costs

# Never served as "at home": what the row covers is not what a recipe asks for.
_OTHER_FORMS = frozenset({"cooked_drained", "preserved_drained"})
# A second dish with the same main ingredient ranks as if it cost this much more.
SAME_MAIN_INGREDIENT = 1.3
# Per step of general popularity (1-5) under the top.
LESS_POPULAR = 0.05
# For the shops of a whole week: dishes of each kind that rank them, how many get the real choice.
SAMPLE, TRIED = 120, 8
NOWHERE, MISSING = 1e9, 1e4  # The price where nobody sells it, and of a meal or a like left out.
_NOBODY = (NOWHERE, 0.0)
POOL = 8  # Dishes priced exactly for each one shown, so that variety has a choice.


# Owner decision 2026-12-22: the cheapest dishes alone were nearly all lentils, chickpeas
# and tofu, so of every six shown one is fish, one meat, one chicken and the rest vegetarian.
MIX = ("fish", "meat", "chicken")
MIX_OF = 6


@dataclass(frozen=True)
class Week:
    """What is already decided. ``recipes`` have the person's own portions."""

    recipes: tuple = ()
    dinners: tuple = ()  # Those of them that are dinners.
    store_ids: tuple[str, ...] = ()  # The shops the plan buys in now.


class Row(list):
    """[(to pay, of which used) or None] per column, and the least anybody has to pay."""

    __slots__ = ("least",)

    def __init__(self, prices):
        super().__init__(prices)
        self.least = min((p[0] for p in self if p), default=None)


class Adding:
    """Prices for adding a dish to one person's week."""

    def __init__(self, prepared, links, week, shopping, *, pantry=(), home=(), accepted=None,
                 organic=None, share=0, nutrition=None):
        from app.services.personal_planner import extra_store_saving
        from app.services.store_picks import shop_contexts

        self.links, self.home, self.accepted = links, frozenset(home), accepted
        self.products = prepared.universe.products
        self.shop_at = recipe_costs.shop_at(self.products)
        online = {s.store_id for s in prepared.stores
                  if str(s.price_context_type or "").casefold() == "online_fulfillment"}
        chosen = {shop_contexts(prepared, s) - online for s in week.store_ids} - {frozenset()}
        allowed = {shop_contexts(prepared, s) - online
                   for s in (shopping.store_ids or [s.store_id for s in prepared.stores])} - {frozenset()}
        # Column 0 is every shop of the week together; each other shop has its own.
        self.column = {context: 0 for shop in chosen for context in shop}
        for number, shop in enumerate(sorted(allowed - chosen, key=sorted), 1):
            for context in shop:
                self.column.setdefault(context, number)
        self.columns = 1 + max(self.column.values(), default=0)
        self.has_week = bool(chosen)
        self.limit = None if shopping.max_stores is None else max(0, shopping.max_stores - len(chosen))
        self.extra = extra_store_saving()
        self.numbers = {}
        for number, need in enumerate(links.needs):
            self.numbers.setdefault((need.ingredient, need.unit), []).append(number)
        self._suits, self._costs, self._organic_costs, self._rows = {}, {}, {}, {}
        self.organic, self.share = organic, share  # product -> bool, and the least part of the cost (0-1).
        self.nutrition = nutrition
        self.stock, self.needed_for = self._stock(prepared, pantry), {}
        self.needed = self._needed(week.recipes)
        # What the chosen dishes need, in every shop; a food nobody sells says nothing about the shops.
        self.together = [row for (key, amount) in self.needed.items()
                         if any(row := self._in_shops(self.numbers[key][0], max(0.0, amount - self.stock.get(key, 0)),
                                                       self.needed_for[key]))]
        self.only, self._least = None, None

    def _suitable(self, position):
        if self.accepted is None:
            return True
        if position not in self._suits:
            self._suits[position] = self.accepted(self.products[position])
        return self._suits[position]

    def _stock(self, prepared, pantry):
        """{(ingredient, unit): amount at home that a recipe can use}"""
        from app.services.ingredient_normalizer import canonicalize_ingredient_name

        stock = {}
        for item in pantry:
            if (item.unusable or not item.food or not item.quantity or item.prepared_origin
                    or item.form in _OTHER_FORMS):
                continue
            if item.product_key:
                positions = prepared.product_search_index.groups.get(item.product_key, ())
                keys = {k for p in positions if self._suitable(p) for k in self.links.foods_at.get(p, ())}
            elif self.accepted is not None:
                continue  # A typed name says nothing about allergens.
            else:
                keys = {(canonicalize_ingredient_name(item.name), item.unit)}
            # One package covers one food; a product that fits several counts for the first only.
            for key in sorted(k for k in keys if k in self.numbers and k[1] == item.unit)[:1]:
                stock[key] = stock.get(key, 0) + item.quantity
        return stock

    def _needed(self, recipes):
        """{(ingredient, unit): amount the chosen dishes need}; eggs for yolk and white count once."""
        needed = {}
        for recipe in recipes:
            amounts = recipe_costs.amounts(recipe)
            needs = [(self.numbers[key][0], self.links.needs[self.numbers[key][0]]) for key in amounts if key in self.numbers]
            for number, amount in recipe_costs.to_buy(recipe, needs, self.home) or ():
                need = self.links.needs[number]
                key = (need.ingredient, need.unit)
                needed[key] = needed.get(key, 0) + amount
                self.needed_for.setdefault(key, recipe)
        return needed

    def _may_buy(self, number, recipe):
        """(for the cache, positions or None for all): with nutrition limits only products that declare them."""
        return (None, None) if self.nutrition is None else self.nutrition.products(number, recipe)

    def _in_shops(self, number, amount, recipe, *, keep=False):
        """[cheapest purchase of ``amount`` per column]; (0, 0) when nothing has to be bought.

        ``keep``: other people's dishes ask for the same amount.
        """
        kind, may = self._may_buy(number, recipe)
        key = (number, round(amount, 3), kind)
        if key not in self._costs:
            row = [None] * self.columns
            if amount <= 1e-6:
                row = [(0.0, 0.0)] * self.columns
            else:
                others = set()  # Shops whose cheapest product the person may not have.
                for context, found, position in self.links.lowest(number, amount, self.products, keep=keep):
                    if (column := self.column.get(context)) is None:
                        continue
                    if (may is not None and position not in may) or not self._suitable(position):
                        others.add(context)
                    elif row[column] is None or found < row[column]:
                        row[column] = found
                for position, *terms in self.links.needs[number].prices if others else ():
                    if ((context := self.shop_at(position)) not in others
                            or (found := recipe_costs.buy(terms, amount)) is None):
                        continue
                    column = self.column[context]
                    if ((row[column] is None or found < row[column]) and (may is None or position in may)
                            and self._suitable(position)):
                        row[column] = found
            self._costs[key] = Row(row)
        return self._costs[key]

    def row(self, number, amount, recipe):
        """[(more to pay, of which used)] per column for ``amount`` more of the ingredient."""
        key = (number, round(amount, 3), self._may_buy(number, recipe)[0])
        if key not in self._rows:
            self._rows[key] = self._row(number, amount, recipe)
        return self._rows[key]

    def _row(self, number, amount, recipe):
        need = self.links.needs[number]
        key = (need.ingredient, need.unit)
        before, stock = self.needed.get(key, 0), self.stock.get(key, 0)
        if not before and not stock:
            return self._in_shops(number, amount, recipe, keep=True)  # Nothing to share with: most foods of most dishes.
        bought, wanted = max(0.0, before - stock), max(0.0, before + amount - stock)
        with_it, without = self._in_shops(number, wanted, recipe), self._in_shops(number, bought, recipe)
        alone = self._in_shops(number, wanted - bought, recipe, keep=not stock)
        row = []
        for column in range(self.columns):
            options = [alone[column]]
            if (column == 0 or not self.has_week) and with_it[column] and without[column]:
                more = with_it[column][0] - without[column][0]
                options.append((max(0.0, more), max(0.0, with_it[column][1] - without[column][1])))
            row.append(min((o for o in options if o), default=None))
        return Row(row)

    def _organic_row(self, number, amount, recipe):
        """[cheapest organic purchase per column] for what has to be bought for ``amount`` more."""
        need = self.links.needs[number]
        key = (need.ingredient, need.unit)
        before, stock = self.needed.get(key, 0), self.stock.get(key, 0)
        amount = max(0.0, before + amount - stock) - max(0.0, before - stock)
        kind, may = self._may_buy(number, recipe)
        key = (number, round(amount, 3), kind)
        if key not in self._organic_costs:
            row = [None] * self.columns
            for position, *terms in need.prices if amount > 1e-6 else ():
                product = self.products[position]
                column = self.column.get(product.store_id)
                if column is None or (found := recipe_costs.buy(terms, amount)) is None:
                    continue
                if (row[column] is None or found < row[column]) and (
                        may is None or position in may) and self._suitable(position) and self.organic(product):
                    row[column] = found
            self._organic_costs[key] = row
        return self._organic_costs[key]

    def organic_total(self, index, recipe, rows):
        """As ``total``, with ``share`` of what the dish costs being organic; None when that is impossible."""
        amounts = self.links.to_buy(index, recipe, self.home) or ()
        plain = [row for _, row in rows]
        organic = [self._organic_row(number, amount, recipe)
                   for (number, _), (_, amount) in zip(rows, amounts, strict=True)]

        def shared(bought):
            """What the dish costs of ``bought``: its cheapest purchases, then its organic ones."""
            return _with_share(bought[:len(plain)], [p if p[0] < NOWHERE else None for p in bought[len(plain):]], self.share)

        if self.only is not None:
            bought = self._bought(plain, self.only)
            return None if None in bought else shared(bought + [p or _NOBODY for p in self._bought(organic, self.only)])
        chosen = len(self.together)
        found = self._best((*plain, *organic), len(plain), lambda bought: (
            cost[0] + sum(p[0] for p in bought[:chosen]) if (cost := shared(bought[chosen:])) else None))
        if found is None:
            return self.organic_total(index, recipe, rows) if chosen and not self.together else None
        dearer, bought = found
        cost = shared(bought)
        return cost[0] + dearer, cost[1]

    def rows(self, index, recipe):
        found = self.links.to_buy(index, recipe, self.home)
        return None if not found else [(number, self.row(number, amount, recipe)) for number, amount in found]

    def total(self, rows):
        """(more to pay, used) in the week's shops and as many more as the plan may use, or None."""
        rows = [row for _, row in rows]
        if self.only is not None:
            bought = self._bought(rows, self.only)
            return None if None in bought else (sum(b[0] for b in bought), sum(b[1] for b in bought))
        if self.together and (found := self._best(rows, len(rows))) is not None:
            dearer, bought = found
            return sum(b[0] for b in bought) + dearer, sum(b[1] for b in bought)
        if self.together:
            return None
        return recipe_costs.cheapest([list(c) for c in zip(*rows, strict=True)], self.limit, self.extra)

    @staticmethod
    def _bought(rows, here):
        """[the cheapest purchase of each row in these shops]"""
        return [min((row[c] for c in here if row[c]), default=None) for row in rows]

    def _best(self, rows, counted, price=None):
        """(how much dearer the chosen dishes get, the purchases of ``rows``) where it all costs least.

        One plan buys everything in the same few shops, so shops that do not sell what the chosen
        dishes need are left out. An extra shop has to save ``extra`` kronor, which nobody pays.
        When the chosen dishes cannot be bought together at all they are forgotten, and the answer is
        None: the plan will say so.
        """
        def shops(rows):
            return [list(c) for c in zip(*rows, strict=True)]

        if self.together and self._least is None:
            alone = recipe_costs.best_shops(shops(self.together), self.most, self.extra)
            if alone is None:
                self.together = []
                return None
            self._least = sum(p[0] for p in alone)
        chosen = len(self.together)
        found = recipe_costs.best_shops(shops((*self.together, *rows)), self.most, self.extra,
                                        counted=chosen + counted, price=price)
        if found is None:
            return None
        return max(0.0, sum(p[0] for p in found[:chosen]) - (self._least or 0.0)), found[chosen:]

    def chosen_cost(self, here):
        """What the chosen dishes cost in these shops, or None when they do not sell it all."""
        total = 0.0
        for row in self.together:
            cheapest = min((row[c][0] for c in here if row[c]), default=None)
            if cheapest is None:
                return None
            total += cheapest
        return total

    def groups(self, size):
        """The shops the plan may use together: the week's own and ``size`` more."""
        first = (0,) if self.has_week else ()
        return [(*first, *more) for more in combinations(range(1, self.columns), size)]

    @property
    def most(self):
        return min(self.columns - 1, recipe_costs.MOST_EXTRA_SHOPS if self.limit is None else
                   min(self.limit, recipe_costs.MOST_EXTRA_SHOPS))

    def from_pantry(self, index, recipe):
        names = []
        for number, amount in self.links.to_buy(index, recipe, self.home) or ():
            need = self.links.needs[number]
            key = (need.ingredient, need.unit)
            left = self.stock.get(key, 0) - self.needed.get(key, 0)
            if left > 1e-6 and amount > 0:
                names.append({"name": need.ingredient, "enough": left + 1e-6 >= amount})
        return names


def _with_share(plain, organic, share):
    """(to pay, used) when organic goods are ``share`` of the cost, or None.

    ``plain`` has the cheapest purchase per ingredient and ``organic`` the cheapest organic one or
    None. Those that cost least extra for their price are swapped first.
    """
    chosen, swapped = list(plain), [bool(o and o[0] <= p[0] + 0.005) for p, o in zip(plain, organic, strict=True)]

    def missing():
        return share * sum(c[0] for c in chosen) - sum(c[0] for c, s in zip(chosen, swapped, strict=True) if s) > 1e-8

    order = sorted((n for n, o in enumerate(organic) if o and not swapped[n]),
                   key=lambda n: (organic[n][0] - plain[n][0]) / organic[n][0])
    for n in order:
        if not missing():
            break
        chosen[n], swapped[n] = organic[n], True
    if missing():
        return None
    for n in reversed(order):  # A later, larger swap can have made an earlier one unnecessary.
        if swapped[n]:
            chosen[n], swapped[n] = plain[n], False
            if missing():
                chosen[n], swapped[n] = organic[n], True
    return sum(c[0] for c in chosen), sum(c[1] for c in chosen)


def _main_ingredient(recipe):
    return next((i.canonical_name or i.name for i in recipe.ingredients if i.role == "primary"), None)


def _kind(recipe):
    from app.services.personal_policy import protein_category

    category = protein_category(recipe)
    return "fish" if category == "shellfish" else category if category in MIX else "vegetarian"


def _only_seasoned(recipe):
    """Fish sauce, anchovies or the like, but no fish or shellfish to eat.

    The planner counts it as a fish dinner (it is not vegetarian), but nobody who asks for
    fish means an omelette with fish sauce (found on beta 2026-12-25).
    """
    from app.services.diet_policy import FINFISH_INGREDIENTS, FISH_SEASONINGS, SHELLFISH_INGREDIENTS
    from app.services.ingredient_normalizer import canonicalize_ingredient_name

    names = {canonicalize_ingredient_name(i.canonical_name or i.name) for i in recipe.ingredients}
    return bool(names & FISH_SEASONINGS) and not names & (FINFISH_INGREDIENTS | SHELLFISH_INGREDIENTS)


@lru_cache(maxsize=2)
def _kinds(_library):
    """The kind of every library dish, "seasoned" for fish only as a seasoning; worked out once per library."""
    return tuple("seasoned" if (kind := _kind(recipe)) == "fish" and _only_seasoned(recipe) else kind
                 for recipe in campaign_recipes.library())


@lru_cache(maxsize=256)
def _naming(term, _library):
    """The library dishes that name a food the person likes, as the planner reads it."""
    from app.services.personal_policy import recipe_names

    return frozenset(n for n, recipe in enumerate(campaign_recipes.library()) if recipe_names(term, recipe))


def warm(prepared, *, portions=(2, 4), home=("salt", "svartpeppar", "rapsolja"), pause=0.0):
    """Work out what a usual household's first suggestions need, before anybody asks.

    ``home`` is what the page has ticked from the start (core.js DEFAULTS). It takes a few
    seconds for each portion size, and other requests are let in between the dishes.
    """
    links = campaign_recipes.current(prepared)
    if links is None:
        return
    _kinds(id(campaign_recipes.library()))
    if getattr(prepared, "ahead", None) is None:  # A list on disk has them in its file.
        for number, amount in usual_needs(links, portions=portions, home=home, pause=pause):
            links.lowest(number, amount, prepared.universe.products)


def usual_needs(links, *, portions=(2, 4), home=("salt", "svartpeppar", "rapsolja"), pause=0.0):
    """(number of the need, amount) for every dish of the library, as ``warm`` describes."""
    for servings in portions:
        for index, recipe in enumerate(campaign_recipes.library()):
            yield from links.to_buy(index, recipe_costs.in_portions(recipe, servings), frozenset(home)) or ()
            if pause and index % 20 == 0:
                time.sleep(pause)


ALLOWED = {"mixed": ("vegetarian", *MIX), "meat": ("meat", "chicken"), "pescetarian": ("vegetarian", "fish")}


def _spread(places, kinds, count, allowed):
    """``places`` without those no dish can take; other allowed kinds get them."""
    places = {k: min(places.get(k, 0), kinds.get(k, 0)) for k in ("vegetarian", *MIX)}
    while (left := count - sum(places.values())) > 0:
        room = [k for k in allowed if kinds.get(k, 0) > places[k]]
        if not room:
            break
        for k in room[:left]:
            places[k] += 1
    return places


def _places(kinds, count):
    """{kind: how many of ``count``} for a list to choose from, vegetarian for the rest."""
    places = {k: min(len(range(n, count, MIX_OF)), kinds.get(k, 0)) for n, k in enumerate(MIX)}
    return _spread({**places, "vegetarian": count - sum(places.values())}, kinds, count, ALLOWED["mixed"])


def _week_places(have, count, diet, distribution, rules):
    """({kind: places}, {kind: places a rule asks for}, kinds free to use) for ``count`` more dinners.

    ``have`` counts the dinners already chosen. The person's own distribution decides, otherwise
    the owner's rules for a week (planning_rules.py); what is left over is fish once, then vegetarian.
    """
    from app.services.planning_rules import table_value

    total, allowed = sum(have.values()) + count, ALLOWED.get(diet, ("vegetarian",))
    must = Counter()

    def least(kinds, number):
        for _ in range(max(0, number - sum(have[k] for k in kinds))):
            must[min(kinds, key=lambda k: have[k] + must[k])] += 1

    if distribution:
        for kind, number in distribution.items():
            least((kind,), number)
        allowed = tuple(k for k in allowed if k not in distribution)
    elif diet == "mixed":
        least(("meat", "chicken"), table_value(rules.mixed_meat_min, total))
        least(("fish",), table_value(rules.mixed_fish_min, total))
        least(("vegetarian",), table_value(rules.mixed_vegetarian_min, total))
    elif diet == "pescetarian":
        least(("fish",), table_value(rules.pescetarian_fish_min, total))
    while sum(must.values()) > count:  # Too few places for every rule: the most common kind gives way.
        must[max(must, key=lambda k: must[k])] -= 1
    places = Counter(must)
    for _ in range(count - sum(places.values())):
        if not allowed:
            break
        if "fish" in allowed and not have["fish"] + places["fish"]:
            kind = "fish"
        elif "vegetarian" in allowed:
            kind = "vegetarian"
        else:
            kind = min(allowed, key=lambda k: have[k] + places[k])
        places[kind] += 1
    return places, must, allowed


class Variety:
    """What the week has so far, and which dishes would make it one-sided."""

    def __init__(self, recipes, size=0, *, cuisines=0, rules=None):
        from app.services.personal_policy import cuisine_cap

        self.mains = [m for r in recipes if (m := _main_ingredient(r))]
        self.least_cuisines, self.rules = cuisines, rules
        # The caps are the planner's for a whole week; a list to choose from has none.
        self.week = bool(size)
        self.cuisine_cap = cuisine_cap(size, rules) if size else None
        self.cuisines, self.meats, self.against = Counter(), Counter(), 0
        for recipe in recipes:
            self._count(recipe)

    def _count(self, recipe):
        if (design := getattr(recipe, "design", None)) and design.cuisines:
            self.cuisines[design.cuisines[0]] += 1
        if meat := _meat(recipe):
            self.meats[meat] += 1

    def add(self, recipe):
        self.against += self.strain(recipe)
        self.mains.append(_main_ingredient(recipe))
        self._count(recipe)

    def strain(self, recipe):
        """How many of the week's rules the dish would go against."""
        if not self.week:
            return 0
        from app.services.personal_policy import meat_kind_cap

        cuisine = recipe.design.cuisines[0] if recipe.design.cuisines else None
        found = int(len(self.cuisines) < self.least_cuisines and self.cuisines[cuisine] > 0)
        found += int(self.cuisine_cap is not None and self.cuisines[cuisine] >= self.cuisine_cap)
        if meat := _meat(recipe):
            cap = meat_kind_cap(sum(self.meats.values()) + 1, self.rules)
            found += int(cap is not None and self.meats[meat] >= cap)
        return found


def _meat(recipe):
    from app.services.personal_policy import MEAT_CATEGORIES, meat_kind, protein_category

    return meat_kind(recipe) if protein_category(recipe) in MEAT_CATEGORIES else None


def _cheapest(adding, waiting, count, variety, used):
    """The ``count`` cheapest to add of ``waiting`` (sorted by its lower bound), with some variety.

    ``used`` holds the dishes chosen so far; both it and ``variety`` get the new ones.
    """
    if count < 1:
        return []
    # ``least`` never exceeds the real price, so the search stops when no later dish can be cheaper.
    priced, best_of = [], {}
    for least, factor, base, index, wanted, rows in waiting:
        if base in used:
            continue
        if len(best_of) >= count * POOL and least >= sorted(best_of.values())[count * POOL - 1]:
            break
        found = adding.organic_total(index, wanted, rows) if adding.share else adding.total(rows)
        if found is None:
            continue
        rank = found[0] * factor
        if rank < best_of.get(base, float("inf")):
            best_of[base] = rank
            priced.append((rank, base, index, wanted, found))
    priced, chosen = [p for p in priced if p[0] == best_of[p[1]]], []
    while priced and len(chosen) < count:
        best = min(priced, key=lambda p: (
            variety.strain(p[3]),
            (p[0] + 1) * SAME_MAIN_INGREDIENT ** variety.mains.count(_main_ingredient(p[3])), p[1]))
        chosen.append(best)
        variety.add(best[3])
        used.add(best[1])
        priced = [p for p in priced if p[1] != best[1]]
    return chosen


def suggest(prepared, choices, *, week=None, servings=2, shopping=None, pantry=(), at_home=(),
            meal_type="dinner", disliked=(), skip=(), count=6, popularity_floor=None, mixed=True,
            fill=False, protein=None, distribution=None, likes=(), limits=None, organic_percent=0, varied=False, settings=None):
    """``count`` dishes to choose between, or ``ready: False`` while the prices are being worked out.

    ``mixed`` shows the cheapest of each kind (MIX); without it the cheapest dishes of all.
    ``fill`` chooses dishes for ``count`` empty meals of the week instead, by the week's own rules.
    ``protein`` keeps one kind of dish, of any meal type.
    The cheapest size of a dish is suggested; its other sizes that fit are in ``sizes``, with their prices.
    """
    from app.services import recipe_sizes, store_map
    from app.services.planning_rules import load
    from app.services.recipe_popularity import popularity
    from app.services.recipe_search import _summary

    links = campaign_recipes.current(prepared)
    if links is None:
        return {"ready": False, "progress": campaign_recipes.progress(prepared), "suggestions": []}
    rules = load()
    if popularity_floor is None:
        popularity_floor = rules.popularity_floor
    week, dinner, nutrition, organic = week or Week(), meal_type == "dinner", None, None
    if limits is not None and limits.active:
        from app.services.suggestion_nutrition import Nutrition

        nutrition = Nutrition(prepared, settings, links, limits)
        if not nutrition.ready():
            return {"ready": False, "suggestions": []}
    if organic_percent:
        fact_of = store_map.product_facts(prepared)

        def organic(product):
            return bool((fact := fact_of(product)) and fact.organic is True)

    adding = Adding(prepared, links, week, shopping or store_map.ANYWHERE, pantry=pantry,
                    # With allergies or nutrition limits the planner buys the staples too, to read their declarations.
                    home=() if choices.profile().allergies or nutrition else at_home,
                    accepted=store_map._checker(prepared, choices) if choices.avoided else None,
                    organic=organic, share=organic_percent / 100, nutrition=nutrition)
    taken = {r.design.base_id for r in week.recipes if getattr(r, "design", None)} | set(disliked) | set(skip)
    suitable, library = store_map.suitable_recipes(choices), campaign_recipes.library()
    waiting, kinds = [], _kinds(id(library)) if dinner or protein else None
    for index in suitable:
        if protein and kinds[index] != protein:
            continue
        if fill and kinds and kinds[index] == "seasoned":
            continue  # It fits neither the week's fish dinner nor its vegetarian one.
        recipe = library[index]
        base = recipe.design.base_id
        liked = popularity(base) or 3
        if base in taken or meal_type not in recipe.design.meal_types or liked < popularity_floor:
            continue
        wanted = recipe_costs.in_portions(recipe, servings)
        if nutrition and not nutrition.fits(index, wanted):
            continue
        rows = adding.rows(index, wanted)
        if not rows:
            continue
        least = 0.0
        for _, row in rows:
            if row.least is None:
                break  # Nobody the person shops at sells it.
            least += row.least
        else:
            factor = 1 + LESS_POPULAR * (5 - liked)
            waiting.append((least * factor, factor, base, index, wanted, rows))
    waiting.sort(key=lambda w: w[:1] + w[2:4])
    by_kind = dinner and not protein and (mixed or fill)
    groups, must = {}, Counter()
    for row in waiting:
        kind = kinds[row[3]] if by_kind else "all"
        groups.setdefault("vegetarian" if kind == "seasoned" else kind, []).append(row)  # Among the rest.
    places = {"all": count}
    if by_kind:
        available = {k: len({w[2] for w in rows}) for k, rows in groups.items()}
        if fill:
            have = Counter(_kind(r) for r in week.dinners)
            places, must, free = _week_places(have, count, choices.diet, distribution or {}, rules)
            places = _spread(places, available, sum(places.values()), free)
        else:
            places = _places(available, count)
    size = len(week.dinners) + count if fill and dinner else 0
    terms = list(dict.fromkeys(likes)) if dinner else []

    def choose():
        """(dishes, what became of the likes, rules gone against) in the shops ``adding`` looks at now."""
        variety = Variety(week.dinners if size else week.recipes, size, cuisines=3 if varied and size >= 3 else 0, rules=rules)
        chosen, used, left = [], set(), Counter(places)
        told = _add_likes(adding, terms, week, groups, left, Counter(must), variety, used, chosen, library,
                          own=distribution or {})
        for kind in ("all", *MIX, "vegetarian"):
            chosen += _cheapest(adding, groups.get(kind, ()), left.get(kind, 0), variety, used)
        return chosen, told, variety.against

    if fill:
        chosen, told = _in_the_same_shops(adding, groups, places, terms, library, choose)
    else:
        chosen, told, _ = choose()
    chosen.sort(key=lambda p: (p[0], p[1]))

    def shown(index, wanted, found):
        return {
            **_summary(wanted),
            "adds": {"total": round(found[0], 2), "portion": round(found[1] / wanted.servings, 2)},
            "from_pantry": adding.from_pantry(index, wanted),
            "likes": [t for t in terms if index in _naming(t, id(library))],
            **({"nutrition": nutrition.of(index, wanted)} if nutrition else {}),
        }

    fitting = {} if fill else {w[3]: w for w in waiting}  # A whole week is chosen together, for its price.

    def with_sizes(index, wanted, found):
        rows = []
        for other in recipe_sizes.siblings(library[index], library).values() if fitting else ():
            if other == index:
                rows.append(shown(index, wanted, found))
            elif other in fitting:
                *_, amounts, costs = fitting[other]
                cost = adding.organic_total(other, amounts, costs) if adding.share else adding.total(costs)
                if cost is not None:
                    rows.append(shown(other, amounts, cost))
        return {**shown(index, wanted, found), **({"sizes": rows} if len(rows) > 1 else {})}

    return {"ready": True, "likes": told, "suggestions": [with_sizes(*p[2:]) for p in chosen]}


def _in_the_same_shops(adding, groups, places, terms, library, choose):
    """The dishes for the empty meals, all bought in the same few shops as the chosen ones.

    Each dish in its own two cheapest shops would make a week that the plan has to buy in more
    shops than the person allows. The shops are ranked by the cheapest dishes there; the best of
    them get the real choice. The first with every meal, the likes and the week's rules wins, then the cost.
    """
    named, sample = [_naming(t, id(library)) for t in terms], {}
    for kind, rows in groups.items():
        if places.get(kind, 0) or named:
            kept = rows[:SAMPLE] + [w for w in rows[SAMPLE:] if any(w[3] in n for n in named)][:SAMPLE]
            sample[kind] = [(w[0], w[1], w[2], tuple(n for n, those in enumerate(named) if w[3] in those),
                             [[p[0] if p else NOWHERE for p in column] for column in zip(*(row for _, row in w[5]), strict=True)])
                            for w in kept]

    def rank(here):
        cost = adding.chosen_cost(here)
        if cost is None:
            return None
        found, liked = cost + adding.extra * len(here), set()
        for kind, dishes in sample.items():
            prices, wanted = {}, places.get(kind, 0)
            # The dishes come with the lowest price they have anywhere first. Once that is above
            # what the last meal costs here, only a like that is still missing is looked for.
            enough = NOWHERE if wanted else 0.0
            for least, factor, base, likes, columns in dishes:
                if least >= enough and liked.issuperset(likes):
                    continue
                price = sum(map(min, *(columns[c] for c in here)) if len(here) > 1 else columns[here[0]])
                if price < NOWHERE:
                    liked.update(likes)
                    if price * factor < min(enough, prices.get(base, NOWHERE)):
                        prices[base] = price * factor
                        if len(prices) >= wanted:
                            enough = sorted(prices.values())[wanted - 1]
            cheapest = sorted(prices.values())[:wanted]
            found += sum(cheapest) + MISSING * (wanted - len(cheapest))
        return found + MISSING * (len(named) - len(liked))

    def ranked(groups):
        return sorted((cost, here) for here in groups if here and (cost := rank(here)) is not None)

    best = ranked(here for size in range(min(2, adding.most) + 1) for here in adding.groups(size))
    if not best and adding.together:
        adding.together = []  # The chosen dishes cannot be bought together; the plan will say so.
        return _in_the_same_shops(adding, groups, places, terms, library, choose)
    for _ in range(2, adding.most):
        wider = {tuple(sorted({*here, c})) for _, here in best[:TRIED] for c in range(1, adding.columns)}
        best = sorted({*best[:TRIED], *ranked(wider)})
    result = None
    for _, here in best[:TRIED]:
        adding.only = here
        chosen, told, against = choose()
        key = (-len(chosen), sum(t["status"] != "included" for t in told), against,
               adding.chosen_cost(here) + adding.extra * len(here) + sum(p[0] for p in chosen))
        if result is None or key < result[0]:
            result = key, chosen, told
    adding.only = None
    return result[1:] if result else choose()[:2]


def _add_likes(adding, terms, week, groups, places, must, variety, used, chosen, library, own=()):
    """Every food the person likes in at least one dinner (owner decision 2026-11-15), when there is room.

    Takes a place of the dish's own kind, or one that no rule asks for. The rules count meat and
    chicken as one kind, so they may take each other's place unless the person's distribution (``own``)
    names them. Says how each went.
    """
    from app.services.personal_policy import recipe_names

    either = {} if "meat" in own or "chicken" in own else {"meat": "chicken", "chicken": "meat"}

    def place_of(kind):
        return next((k for k in (kind, either.get(kind)) if k and places.get(k, 0)), None)

    told = []
    for term in terms:
        named = _naming(term, id(library))
        if any(recipe_names(term, r) for r in week.dinners) or any(p[2] in named for p in chosen):
            told.append({"term": term, "status": "included"})
            continue
        liked = {k: found for k, rows in groups.items() if (found := [w for w in rows if w[3] in named])}
        spare = [k for k, n in places.items() if n > must[k]]
        room = [k for k in liked if place_of(k)] or (list(liked) if spare else [])
        waiting = sorted((w for k in room for w in liked[k]), key=lambda w: w[:1] + w[2:4])
        found = _cheapest(adding, waiting, 1, variety, used)
        if found:
            kind = next(k for k in room if any(w[3] == found[0][2] for w in liked[k]))
            place = place_of(kind) or max(spare, key=lambda k: places[k] - must[k])
            places[place] -= 1
            must[place] = min(must[place], places[place])
            chosen += found
        told.append({"term": term, "status": "included" if found else "not_included" if liked else "not_available"})
    return told
