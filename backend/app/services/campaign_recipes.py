"""Which of Smako's recipes can use each campaign item.

The answer comes from the planner's own ingredient matching
(PersonalPlanner.resolve), never from name likeness, so a recipe suggested for
an item can also be planned with it. The links are the same for everyone and
are worked out once per price universe in the background; a person's diet,
allergies and other choices are applied when they look (store_map.py).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import weakref
from collections import OrderedDict
from contextlib import suppress
from dataclasses import dataclass, field
from functools import cached_property

from app.services.planner_memory import building_what_stays
from app.services.universe_retirement import on_retire

logger = logging.getLogger(__name__)
SKIPPED = frozenset({"salt", "svartpeppar", "vatten"})
# How much the item matters in the dish; frying fat alone is no reason to cook it.
ROLES = {"primary": 0, "vegetable": 1, "side": 1, "sauce": 2, "flavour": 3}
PORTIONS = 2
KEPT_HOUSEHOLDS = 8  # Pairs of (staples at home, portions) whose amounts are kept.
KEPT_AMOUNTS = 16_000  # Pairs of (need, amount) with the cheapest purchase in every shop; one portion size has 3,000.
_PAUSE = 0.004  # Lets people's requests in between two ingredients.

_lock = threading.Lock()
_library_lock = threading.Lock()
_links: dict[int, Links] = {}
_building: set[int] = set()
_progress: dict[int, int] = {}  # Per cent done of the work going on now.
_retry_at: dict[int, float] = {}  # After a failure; every visit to the map would otherwise start over.
_kept: OrderedDict[tuple, tuple] = OrderedDict()  # See once().
RETRY_SECONDS = 600


@dataclass(frozen=True)
class Need:
    ingredient: str
    unit: str
    # (position in library(), role rank)
    recipes: tuple[tuple[int, int], ...]
    # The price contexts that sell something for it, campaign or not.
    stores: tuple[str, ...] = ()
    # Every product that can be bought for it: (position in the universe, amount per
    # purchase, totals for 1, 2, ... purchases, packages per purchase); see recipe_costs.py.
    prices: tuple[tuple[int, float, tuple[float | None, ...], int], ...] = field(default=(), repr=False)
    # Frying fat and the like: part of the price, but no reason to suggest the dish.
    aside: bool = False


@dataclass(frozen=True, eq=False)  # Compared and cached as one object.
class Links:
    universe_id: str
    needs: tuple[Need, ...]
    # (store_id, product_id) -> needs the item can cover
    products: dict[tuple[str, str], tuple[int, ...]] = field(repr=False)

    @cached_property
    def by_recipe(self):
        """{position in library(): [(number of the need, need)]}"""
        result = {}
        for number, need in enumerate(self.needs):
            for recipe, _ in need.recipes:
                result.setdefault(recipe, []).append((number, need))
        return result

    @cached_property
    def foods_at(self):
        """{position: the foods, with unit, that the product can be bought for}"""
        found = {}
        for need in self.needs:
            for position, *_ in need.prices:
                found.setdefault(position, set()).add((need.ingredient, need.unit))
        return found

    @cached_property
    def _to_buy(self):
        return OrderedDict()

    def to_buy(self, index, recipe, home):
        """``recipe_costs.to_buy`` for a dish of the library, kept for the next person.

        ``recipe`` is dish ``index`` in some number of portions. Everybody with the same
        staples at home and as many portions needs the same amounts (2026-12-27).
        """
        from app.services.recipe_costs import to_buy

        key = (home, recipe.servings)
        known = self._to_buy.get(key)
        if known is None:
            known = self._to_buy[key] = {}
            while len(self._to_buy) > KEPT_HOUSEHOLDS:
                with suppress(KeyError):  # Somebody else's thread took it.
                    self._to_buy.popitem(last=False)
        if index not in known:
            known[index] = to_buy(recipe, self.by_recipe.get(index, ()), home)
        return known[index]

    kept_amounts = KEPT_AMOUNTS

    @cached_property
    def _lowest(self):
        return {}

    def lowest(self, number, amount, products, *, keep=True):
        """[(price context, (to pay, used), position)]: the cheapest purchase of ``amount`` in each shop.

        The same for everybody, so it is kept for the next person when ``amount`` is one that
        dishes ask for. Who avoids the cheapest product has to look at the others too.
        """
        from app.services.recipe_costs import buy, shop_at

        key = (number, amount)
        if (known := self._lowest.get(key)) is not None:
            return known
        best, shop_of = {}, shop_at(products)
        for position, *terms in self.needs[number].prices:
            if (found := buy(terms, amount)) is None:
                continue
            context = shop_of(position)
            if context not in best or found < best[context][0]:
                best[context] = (found, position)
        answer = tuple((context, *row) for context, row in best.items())
        if keep:
            if len(self._lowest) >= self.kept_amounts:
                self._lowest.clear()
            self._lowest[key] = answer
        return answer


def library():
    from app.services.recipe_library import _registered_portions

    # One thread at a time: after a start the first call prepares every portion size.
    with _library_lock:
        return _library(_registered_portions(PORTIONS))


_library_cache: tuple[object, tuple] | None = None


def _library(recipes):
    global _library_cache
    if _library_cache is None or _library_cache[0] is not recipes:
        _library_cache = (recipes, tuple(r for r in recipes if r.design is not None and not r.design.scaled_from))
    return _library_cache[1]


def is_campaign(product, offer):
    """An offer is a campaign unless it has no end and costs what the shelf price does.

    Hemköp marks about a hundred everyday prices per shop "Alltid bra pris!" and
    ICA lists some household goods the same way: no end date and no saving, so
    they are ordinary prices, not campaigns (QA 2026-12-18).
    """
    if offer.valid_to is not None or not offer.price or not product.price:
        return True
    return offer.price < product.price * (offer.required_packages or 1) - 0.005


def once(prepared, what, work):
    """``work()`` for a price list, kept until the list is replaced; nobody may change the answer.

    Reading every product takes a tenth of a second in a large city, and nobody else is
    answered meanwhile. The map and the suggestions did it at every visit (2026-12-28).
    """
    key = (id(prepared), what)
    with _lock:
        if (found := _kept.get(key)) is not None and found[0]() is prepared:
            _kept.move_to_end(key)
            return found[1]
    answer = work()
    with _lock:
        _kept[key] = (weakref.ref(prepared), answer)  # Never what keeps a replaced list in memory.
        while len(_kept) > 240:  # Some for each of forty municipalities.
            _kept.popitem(last=False)
    return answer


def forget(prepared):
    """Let go of what ``once`` keeps for a price list that nobody asks about."""
    with _lock:
        for key in [k for k in _kept if k[0] == id(prepared)]:
            del _kept[key]


def campaign_positions(prepared, on_date=None):
    """Items with a campaign that is not over; with a date, only those valid that day."""
    products, ahead = prepared.universe.products, getattr(prepared, "ahead", None)
    # A list on disk knows which products have a campaign at all, so only those are read.
    places = range(len(products)) if ahead is None else ahead.with_campaigns
    if on_date is not None:
        return once(prepared, ("campaigns", on_date), lambda: [
            i for i in places for p in (products[i],) if any(o.is_active(on_date) and is_campaign(p, o) for o in p.offers)])
    today = _today()
    return once(prepared, ("campaigns from", today), lambda: [
        i for i in places if has_campaign_ahead(products[i], today)])


def has_campaign_ahead(product, today=None):
    """Whether the item has a campaign that is not over."""
    today = today or _today()
    return any((o.valid_to is None or o.valid_to >= today) and is_campaign(product, o) for o in product.offers)


def _today():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("Europe/Stockholm")).date()


def current(prepared):
    if (ahead := getattr(prepared, "ahead", None)) is not None:
        return ahead.links
    with _lock:
        found = _links.get(id(prepared))
    return found if found is not None and found.universe_id == prepared.universe.universe_id else None


def progress(prepared):
    """How many per cent of the prices are worked out, or None when that is not known."""
    return _progress.get(id(prepared))


def build(prepared, settings, *, pause=_PAUSE):
    from app.models.personal import TasteProfile
    from app.services.background_work import plain_request
    from app.services.ingredient_preparations import input_quantity, method_for
    from app.services.personal_planner import PersonalPlanner
    from app.services.personal_policy import PolicyConflict
    from app.services.recipe_costs import LARGEST_SERVINGS, Checkout

    # The prices a person's own plan uses (core.js baseRequest), member prices included.
    request = plain_request(prepared).model_copy(update={"membership_price_policy": "all_advertised"})
    planner = PersonalPlanner(request, settings, prepared, {
        "id": "store-map", "revision": 0, "profile": None, "items": [], "reservations": {}, "events": {}})
    campaigns = frozenset(campaign_positions(prepared))
    checkout = Checkout(planner)
    demands, largest = {}, {}
    for number, recipe in enumerate(library()):
        roles = {}
        for item in recipe.ingredients:
            rank = ROLES.get(item.role)
            if rank is not None:
                name = item.canonical_name
                roles[name] = min(rank, roles.get(name, rank))
        for item in planner.service.normalizer.normalize_and_aggregate([recipe]):
            name = item.canonical_name
            if name in SKIPPED:
                continue
            key = (name, item.unit, planner.recipe_computations.forms_for(recipe, name), name not in roles)
            demands.setdefault(key, (recipe, item.required_quantity, []))[2].append((number, roles.get(name, 9)))
            method = method_for(recipe, name)
            amount = input_quantity(method, {name: item.required_quantity}) if method else item.required_quantity
            largest[key] = max(largest.get(key, 0), amount * LARGEST_SERVINGS / PORTIONS)
        if pause and number % 20 == 0:
            time.sleep(pause)
    needs, products = [], {}
    taste = TasteProfile()
    for done, (key, (recipe, quantity, recipes)) in enumerate(demands.items()):
        _progress[id(prepared)] = done * 100 // len(demands)
        name, unit, _, aside = key
        try:
            found = planner.resolve(name, quantity, unit, profile=taste, recipe=recipe)
        except PolicyConflict:
            found = ()  # Nobody sells it now, so its dishes cannot be planned.
        finally:
            if pause:
                time.sleep(pause)
        stores, prices = set(), []
        for position, candidate in found:
            product = prepared.universe.products[position]
            stores.add(product.store_id)
            if terms := checkout.terms(name, unit, candidate, largest[key]):
                prices.append((position, *terms))
            if aside or position not in campaigns:
                continue
            products.setdefault((product.store_id, product.product_id), []).append(len(needs))
        needs.append(Need(name, unit, tuple(recipes), tuple(sorted(stores)), tuple(prices), aside))
    return Links(prepared.universe.universe_id, tuple(needs), {k: tuple(v) for k, v in products.items()})


def _path(prepared):
    from app.services.price_universe_snapshot import code_fingerprint, snapshot_root

    root = snapshot_root()
    if root is None:
        return None
    from hashlib import sha256

    from app.services.recipe_library import library_version

    version = sha256(f"{prepared.universe.universe_id}:{code_fingerprint()}:{library_version()}".encode()).hexdigest()
    return root / "campaign-recipes" / f"{version[:40]}.json"


def _read(path, prepared):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    needs = tuple(Need(n, u, tuple((a, b) for a, b in r), tuple(s), tuple((i, z, tuple(t), g) for i, z, t, g in p), aside)
                  for n, u, r, s, p, aside in data["needs"])
    return Links(prepared.universe.universe_id, needs, {(s, p): tuple(n) for s, p, n in data["products"]})


def _write(path, links):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps({
        "needs": [[n.ingredient, n.unit, n.recipes, n.stores, n.prices, n.aside] for n in links.needs],
        "products": [[s, p, n] for (s, p), n in links.products.items()],
    }), encoding="utf-8")
    temporary.replace(path)
    for old in sorted(path.parent.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[6:]:
        old.unlink(missing_ok=True)


def load_or_build(prepared, settings):
    """In a worker thread. Safe to call again; only one build runs per universe."""
    if (found := current(prepared)) is not None:
        return found
    with _lock:
        if id(prepared) in _building or time.monotonic() < _retry_at.get(id(prepared), 0):
            return None
        _building.add(id(prepared))
    started = time.monotonic()
    try:
        path = _path(prepared)
        links = _read(path, prepared) if path is not None and path.is_file() else None
        if links is None:
            with building_what_stays():
                links = build(prepared, settings)
            if path is not None:
                try:
                    _write(path, links)
                except OSError as exc:
                    logger.warning("campaign_recipes_not_stored error_type=%s", type(exc).__name__)
        with _lock:
            _links[id(prepared)] = links
            while len(_links) > 4:
                _links.pop(next(iter(_links)))
        logger.info("campaign_recipes_ready scope=%s needs=%s items=%s seconds=%.1f",
                    prepared.universe.key.scope_id, len(links.needs), len(links.products), time.monotonic() - started)
        return links
    except Exception as exc:  # noqa: BLE001 -- the map still shows shops and campaigns.
        logger.warning("campaign_recipes_failed error_type=%s", type(exc).__name__)
        with _lock:
            _retry_at[id(prepared)] = time.monotonic() + RETRY_SECONDS
        return None
    finally:
        with _lock:
            _building.discard(id(prepared))
            _progress.pop(id(prepared), None)


def prepare(prepared, settings):
    """Start the work in the background when somebody opens the map before it is ready."""
    from app.services.campaign_images import prepare as prepare_images

    # Reading every campaign from a list on disk takes a second, and everybody who asks for
    # suggestions comes here (2026-12-28).
    prepare_images(prepared.universe.universe_id, lambda: [
        prepared.universe.products[i] for i in campaign_positions(prepared)])
    if current(prepared) is None:
        threading.Thread(target=load_or_build, args=(prepared, settings), name="smako-campaign-recipes",
                         daemon=True).start()


def schedule(application, settings, prepared, manager, *, delay=20.0):
    """After a start or a new price universe, once the planner's own preparation is done."""
    import asyncio
    import contextlib

    if os.getenv("SMAKO_STORE_MAP_PREWARM", "1") == "0":
        return "disabled"
    tasks = getattr(application.state, "store_map_tasks", None)
    if tasks is None:
        tasks = application.state.store_map_tasks = set()

    async def work():
        from app.services.background_work import after_source_preparation

        with contextlib.suppress(Exception):
            await asyncio.sleep(delay)
            await after_source_preparation(application, delay)
            if manager.get_active(prepared.universe.key.scope_id) is prepared:
                await asyncio.to_thread(prepare, prepared, settings)
                while (id(prepared) not in _retry_at
                       and manager.get_active(prepared.universe.key.scope_id) is prepared):
                    if current(prepared) is not None:
                        threading.Thread(target=_with_links, args=(prepared,), name="smako-first-suggestions",
                                         daemon=True).start()
                        break
                    await asyncio.sleep(1)

    task = asyncio.get_running_loop().create_task(work())
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return "scheduled"


def _with_links(prepared):
    """What people soon ask for, once the dishes are worked out."""
    from app.services import meal_suggestions

    try:
        with building_what_stays():
            meal_suggestions.warm(prepared, pause=_PAUSE)
    except Exception as exc:  # noqa: BLE001 - the first person who asks waits for it instead.
        logger.warning("first_suggestions_failed error_type=%s", type(exc).__name__)


async def close(application):
    import asyncio
    import contextlib

    for task in list(getattr(application.state, "store_map_tasks", ())):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


@on_retire
def _drop(prepared):
    with _lock:
        _links.pop(id(prepared), None)
        _retry_at.pop(id(prepared), None)
        for key in [k for k in _kept if k[0] == id(prepared)]:
            del _kept[key]
