"""Dishes that fit beside the ones the person has chosen, cheapest to add first.

Owner decision 2026-12-22: the person chooses recipes (campaigns, own recipes)
and Smako only fills in with suggestions; nobody gets a whole week made from
nothing. So there is no week search here. Each library dish gets the price of
*adding it*: what is left to buy after the pantry and after what the chosen
dishes leave over in the packages they already need.

The prices are the planner's own (campaign_recipes.py, recipe_costs.py), worked
out once per price universe. The plan still checks and prices the dish exactly
when the person adds it, so these prices are shown as approximate.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from app.services import campaign_recipes, recipe_costs

# Never served as "at home": what the row covers is not what a recipe asks for.
_OTHER_FORMS = frozenset({"cooked_drained", "preserved_drained"})
# A second dish with the same main ingredient ranks as if it cost this much more.
SAME_MAIN_INGREDIENT = 1.3
# Per step of general popularity (1-5) under the top.
LESS_POPULAR = 0.05
POOL = 8  # Dishes priced exactly for each one shown, so that variety has a choice.


# Owner decision 2026-12-22: the cheapest dishes alone were nearly all lentils, chickpeas
# and tofu, so of every six shown one is fish, one meat, one chicken and the rest vegetarian.
MIX = ("fish", "meat", "chicken")
MIX_OF = 6


@dataclass(frozen=True)
class Week:
    """What is already decided. ``recipes`` have the person's own portions."""

    recipes: tuple = ()
    store_ids: tuple[str, ...] = ()  # The shops the plan buys in now.


class Adding:
    """Prices for adding a dish to one person's week."""

    def __init__(self, prepared, links, week, shopping, *, pantry=(), home=(), accepted=None):
        from app.services.personal_planner import extra_store_saving
        from app.services.store_picks import shop_contexts

        self.links, self.home, self.accepted = links, frozenset(home), accepted
        self.products = prepared.universe.products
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
        self._suits, self._costs = {}, {}
        self.stock = self._stock(prepared, pantry)
        self.needed = self._needed(week.recipes)

    def _suitable(self, position):
        if self.accepted is None:
            return True
        if position not in self._suits:
            self._suits[position] = self.accepted(self.products[position])
        return self._suits[position]

    def _stock(self, prepared, pantry):
        """{(ingredient, unit): amount at home that a recipe can use}"""
        from app.services.ingredient_normalizer import canonicalize_ingredient_name

        stock, sold_for = {}, None
        for item in pantry:
            if (item.unusable or not item.food or not item.quantity or item.prepared_origin
                    or item.form in _OTHER_FORMS):
                continue
            if item.product_key:
                if sold_for is None:
                    sold_for = {}
                    for need in self.links.needs:
                        for position, *_ in need.prices:
                            sold_for.setdefault(position, set()).add((need.ingredient, need.unit))
                positions = prepared.product_search_index.groups.get(item.product_key, ())
                keys = {k for p in positions if self._suitable(p) for k in sold_for.get(p, ())}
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
        return needed

    def _in_shops(self, number, amount):
        """[cheapest purchase of ``amount`` per column]; (0, 0) when nothing has to be bought."""
        key = (number, round(amount, 3))
        if key not in self._costs:
            row = [None] * self.columns
            if amount <= 1e-6:
                row = [(0.0, 0.0)] * self.columns
            else:
                for position, *terms in self.links.needs[number].prices:
                    column = self.column.get(self.products[position].store_id)
                    if column is None or (found := recipe_costs.buy(terms, amount)) is None:
                        continue
                    if (row[column] is None or found < row[column]) and self._suitable(position):
                        row[column] = found
            self._costs[key] = row
        return self._costs[key]

    def row(self, number, amount):
        """[(more to pay, of which used)] per column for ``amount`` more of the ingredient."""
        need = self.links.needs[number]
        key = (need.ingredient, need.unit)
        before, stock = self.needed.get(key, 0), self.stock.get(key, 0)
        bought, wanted = max(0.0, before - stock), max(0.0, before + amount - stock)
        with_it, without = self._in_shops(number, wanted), self._in_shops(number, bought)
        alone = self._in_shops(number, wanted - bought)
        row = []
        for column in range(self.columns):
            options = [alone[column]]
            if (column == 0 or not self.has_week) and with_it[column] and without[column]:
                more = with_it[column][0] - without[column][0]
                options.append((max(0.0, more), max(0.0, with_it[column][1] - without[column][1])))
            row.append(min((o for o in options if o), default=None))
        return row

    def rows(self, index, recipe):
        found = recipe_costs.to_buy(recipe, self.links.by_recipe.get(index, ()), self.home)
        return None if not found else [(number, self.row(number, amount)) for number, amount in found]

    def total(self, rows):
        """(more to pay, used) in the week's shops and as many more as the plan may use, or None."""
        columns = [list(c) for c in zip(*(row for _, row in rows), strict=True)]
        return recipe_costs.cheapest(columns, self.limit, self.extra)

    def from_pantry(self, index, recipe):
        names = []
        for number, amount in recipe_costs.to_buy(recipe, self.links.by_recipe.get(index, ()), self.home) or ():
            need = self.links.needs[number]
            key = (need.ingredient, need.unit)
            left = self.stock.get(key, 0) - self.needed.get(key, 0)
            if left > 1e-6 and amount > 0:
                names.append({"name": need.ingredient, "enough": left + 1e-6 >= amount})
        return names


def _main_ingredient(recipe):
    return next((i.canonical_name or i.name for i in recipe.ingredients if i.role == "primary"), None)


def _kind(recipe):
    from app.services.personal_policy import protein_category

    category = protein_category(recipe)
    return "fish" if category == "shellfish" else category if category in MIX else "vegetarian"


@lru_cache(maxsize=2)
def _kinds(_library):
    """The kind of every library dish; worked out once per library."""
    return tuple(_kind(recipe) for recipe in campaign_recipes.library())


def _places(kinds, count):
    """{kind: how many of ``count``}, vegetarian for the rest; a kind without dishes leaves its places."""
    places = {k: min(len(range(n, count, MIX_OF)), kinds.get(k, 0)) for n, k in enumerate(MIX)}
    places["vegetarian"] = min(count - sum(places.values()), kinds.get("vegetarian", 0))
    while (left := count - sum(places.values())) > 0:
        room = [k for k in ("vegetarian", *MIX) if kinds.get(k, 0) > places[k]]
        if not room:
            break
        for k in room[:left]:
            places[k] += 1
    return places


def _cheapest(adding, waiting, count, mains):
    """The ``count`` cheapest to add of ``waiting`` (sorted by its lower bound), with some variety.

    ``mains`` holds the main ingredients so far and gets those of the chosen dishes.
    """
    if count < 1:
        return []
    # ``least`` never exceeds the real price, so the search stops when no later dish can be cheaper.
    priced, best_of = [], {}
    for least, factor, base, index, wanted, rows in waiting:
        if len(best_of) >= count * POOL and least >= sorted(best_of.values())[count * POOL - 1]:
            break
        found = adding.total(rows)
        if found is None:
            continue
        rank = found[0] * factor
        if rank < best_of.get(base, float("inf")):
            best_of[base] = rank
            priced.append((rank, base, index, wanted, found))
    priced, chosen = [p for p in priced if p[0] == best_of[p[1]]], []
    while priced and len(chosen) < count:
        best = min(priced, key=lambda p: ((p[0] + 1) * SAME_MAIN_INGREDIENT ** mains.count(_main_ingredient(p[3])), p[1]))
        chosen.append(best)
        mains.append(_main_ingredient(best[3]))
        priced = [p for p in priced if p[1] != best[1]]
    return chosen


def suggest(prepared, choices, *, week=None, servings=2, shopping=None, pantry=(), at_home=(),
            meal_type="dinner", disliked=(), skip=(), count=6, popularity_floor=None, mixed=True):
    """``count`` dishes to choose between, or ``ready: False`` while the prices are being worked out.

    ``mixed`` shows the cheapest of each kind (MIX); without it the cheapest dishes of all.
    """
    from app.services import store_map
    from app.services.recipe_popularity import popularity
    from app.services.recipe_search import _summary

    links = campaign_recipes.current(prepared)
    if links is None:
        return {"ready": False, "suggestions": []}
    if popularity_floor is None:
        from app.services.planning_rules import load

        popularity_floor = load().popularity_floor
    week = week or Week()
    adding = Adding(prepared, links, week, shopping or store_map.ANYWHERE, pantry=pantry,
                    # With allergies the planner buys the staples too, to read their declarations.
                    home=() if choices.profile().allergies else at_home,
                    accepted=store_map._checker(prepared, choices) if choices.avoided else None)
    taken = {r.design.base_id for r in week.recipes if getattr(r, "design", None)} | set(disliked) | set(skip)
    suitable, library = store_map.suitable_recipes(choices), campaign_recipes.library()
    waiting = []
    for index in suitable:
        recipe = library[index]
        base = recipe.design.base_id
        liked = popularity(base) or 3
        if base in taken or meal_type not in recipe.design.meal_types or liked < popularity_floor:
            continue
        wanted = recipe_costs.in_portions(recipe, servings)
        rows = adding.rows(index, wanted)
        if not rows:
            continue
        least = 0.0
        for _, row in rows:
            cheapest = min((p[0] for p in row if p), default=None)
            if cheapest is None:
                break  # Nobody the person shops at sells it.
            least += cheapest
        else:
            factor = 1 + LESS_POPULAR * (5 - liked)
            waiting.append((least * factor, factor, base, index, wanted, rows))
    waiting.sort(key=lambda w: w[:1] + w[2:4])
    groups, kinds = {}, _kinds(id(library)) if mixed else None
    for row in waiting:
        groups.setdefault(kinds[row[3]] if mixed else "all", []).append(row)
    if mixed:
        places = _places({k: len({w[2] for w in rows}) for k, rows in groups.items()}, count)
    else:
        places = {"all": count}
    chosen, mains = [], [m for r in week.recipes if (m := _main_ingredient(r))]
    for kind in ("all", *MIX, "vegetarian"):
        chosen += _cheapest(adding, groups.get(kind, ()), places.get(kind, 0), mains)
    chosen.sort(key=lambda p: (p[0], p[1]))
    return {"ready": True, "suggestions": [{
        **_summary(wanted),
        "adds": {"total": round(found[0], 2), "portion": round(found[1] / wanted.servings, 2)},
        "from_pantry": adding.from_pantry(index, wanted),
    } for _, _, index, wanted, found in chosen]}
