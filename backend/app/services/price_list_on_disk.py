"""A price list that stays in its file and answers as the whole list in memory does.

Owner goal 2026-12-27: forty municipalities on one server. A list with everything worked
out for it took about 2 GB in memory; this one takes a few MB until somebody uses it, and
then only the products, prices and matches that person's shops and dishes ask for
(disk_tables). Positions, order and values are those of the list it was written from, so
whoever reads ``prepared.universe.products[n]`` or looks a word up needs to know nothing.

``write`` takes a whole list with its product facts and its dishes worked out
(campaign_recipes.Links) and saves what is otherwise worked out when a list is taken into
use: the products found for each food, the kinds of goods, what each declaration names.
``open_list`` gives a ``PreparedPriceUniverse`` whose ``ahead`` holds those answers.

The facts belong to the list: new product facts mean a new file (lists_on_disk).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from datetime import timedelta
from functools import cached_property
from pathlib import Path
from types import MappingProxyType

from app.services.campaign_recipes import Links, Need, is_campaign
from app.services.disk_tables import Keyed, Rows, Tables, TablesWriter, open_tables
from app.services.generic_items import SameProductIndex, generic_item_index, same_product_index
from app.services.price_universe import IndexEntry, PriceUniverseIndexes
from app.services.price_universe_runtime import PreparedPriceUniverse
from app.services.product_search import ProductSearchIndex, _ContractRows

from grocery_data.app.domain.campaign_validity import (
    STOCKHOLM,
    has_active_campaign,
    is_campaign_only,
    is_remembered_price,
)

INDEXES = ("canonical", "gtin", "chain", "context", "category", "role", "purchase_model", "name_token")
POOLS = ("candidates_by_name", "semantic_candidates_by_name", "matched_candidates_by_name",
         "projection_shortlist_support_by_name")
SEARCH = ("postings", "names", "groups", "gtins")
SAME = ("key_of", "gtin_of", "by_key")
FOUND = ("library", "reviewed", "reviewed without facts", "approved")
# Values a list keeps in memory once they are read; about 3 kB each.
KEPT_PRODUCTS, KEPT_CANDIDATES, KEPT_FACTS = 12_000, 6_000, 6_000
_NO_KEY = bytes(16)
# Lists are renewed every morning; the days after cover a morning that fails.
MARKED_DAYS = 3


def write(path: Path, prepared: PreparedPriceUniverse, *, facts, links: Links, source_sha256: str,
          linked=None) -> int:
    """Save a whole list; returns the size of the file. ``linked``: linked_needs.build."""
    from app.services.meal_prepared_artifacts import declaration_index, found_ahead, own_facts
    from app.services.meal_suggestions import usual_needs
    from app.services.product_planning_trace import ProductPlanningTrace
    from app.services.store_map import marks, today

    if prepared.ahead is not None:
        raise ValueError("the list is on disk already")
    universe, pool, search = prepared.universe, prepared.economic_pool, prepared.product_search_index
    products, positions, keys = universe.products, prepared.position_of, prepared.product_keys
    candidates, number_of = [], {}
    for kind in POOLS:
        for rows in getattr(pool, kind).values():
            for candidate in rows:
                if number_of.setdefault(id(candidate), len(candidates)) == len(candidates):
                    candidates.append(candidate)
    shops = sorted({p.store_id for p in products} | {c.store_id for c in candidates})
    shop_number = {shop: n for n, shop in enumerate(shops)}
    with TablesWriter(path, source_sha256=source_sha256) as out:
        out.rows("products", products)
        out.value("shops", tuple(shops))
        out.numbers("shop of", "H", (shop_number[p.store_id] for p in products))
        out.keyed("positions", positions.items())
        out.numbers("search keys", "B", b"".join(
            bytes.fromhex(keys[n]) if n in keys else _NO_KEY for n in range(len(products))))
        out.rows("contracts", (search.contracts._rows.get(n) for n in range(len(products))))
        for field in SEARCH:
            out.keyed(field, getattr(search, field).items())
        for field in INDEXES:
            out.keyed("index " + field, ((e.key, e.product_indexes) for e in getattr(universe.indexes, field)))
        _write_categories(out, generic_item_index(prepared), len(products))

        out.rows("candidates", candidates)
        out.numbers("candidate shops", "H", (shop_number[c.store_id] for c in candidates))
        out.numbers("candidate positions", "i", (positions.get((c.store_id, c.product_id), -1) for c in candidates))
        out.numbers("candidates on campaign only", "B", (is_campaign_only(c) for c in candidates))
        for kind in POOLS:
            out.keyed("pool " + kind, ((food, tuple(number_of[id(c)] for c in rows))
                                       for food, rows in getattr(pool, kind).items()))

        out.keyed("facts", facts.items())
        for how, foods in found_ahead(prepared, facts).items():
            out.keyed("found " + how, ((food, frozenset(found)) for food, found in foods.items()))
        out.value("declared", declaration_index(universe, facts, own_facts(facts), verified_version=facts.version))
        same = same_product_index(prepared)
        for field in SAME:
            out.keyed("same " + field, dict(getattr(same, field)).items())

        out.value("needs", tuple((n.ingredient, n.unit, n.recipes, n.stores, n.aside) for n in links.needs))
        out.rows("need prices", (n.prices for n in links.needs))
        out.keyed("link products", links.products.items())
        out.keyed("foods at", ((n, frozenset(foods)) for n, foods in links.foods_at.items()))
        out.keyed("lowest", {(number, amount): links.lowest(number, amount, products, keep=False)
                             for number, amount in dict.fromkeys(usual_needs(links))}.items())

        linked = linked or {"needs": {}, "codes": {}, "shops": frozenset()}
        out.keyed("linked needs", linked["needs"].items())
        out.keyed("linked codes", linked["codes"].items())
        out.value("linked shops", linked["shops"])

        out.numbers("with campaigns", "I", (
            n for n, p in enumerate(products) if any(is_campaign(p, offer) for offer in p.offers)))
        out.numbers("campaign only", "I", (n for n, p in enumerate(products) if is_campaign_only(p)))
        out.value("remembered", Counter(p.store_id for p in products if is_remembered_price(p)))
        out.value("marks", {(day := today() + timedelta(days=n)).isoformat(): marks(prepared, links, day)
                            for n in range(MARKED_DAYS)})
        trace = ProductPlanningTrace(prepared)
        out.value("followed", (trace.products, trace.omitted_products))
        for name in ("vocabulary", "coffee_related", "non_human_food"):
            out.value(name, getattr(search, name))
        out.value("head", _head(prepared, facts))
        return out.finish()


def _write_categories(out, evidence, count) -> None:
    """Most products share their categories with thousands of others."""
    numbers: dict = {}
    of = [numbers.setdefault(evidence.categories(n), len(numbers)) for n in range(count)]
    out.rows("categories", numbers)
    out.numbers("category of", "I", of)


def _head(prepared, facts) -> dict:
    """What is small and always needed."""
    universe, search = prepared.universe, prepared.product_search_index
    place = {id(p): n for n, p in enumerate(universe.products)}
    snapshots = defaultdict(set)
    for product in universe.products:
        if product.source_provenance is not None:
            snapshots[product.store_id].add(product.source_provenance.source_snapshot_id)
    return {
        "universe": universe.model_copy(update={"products": (), "indexes": PriceUniverseIndexes(
            context_order=universe.indexes.context_order, store_availability=universe.indexes.store_availability)}),
        "pool": prepared.economic_pool.model_copy(update={kind: {} for kind in POOLS}),
        "stores": tuple(prepared.stores), "source_name": prepared.source_name,
        "source_diagnostics": prepared.source_diagnostics, "oldest_observed_at": prepared.oldest_observed_at,
        "observed": prepared._context_oldest_observed_at, "base ids": prepared._base_context_ids,
        "shop campaigns": {shop: tuple(place[id(p)] for p in rows) for shop, rows in prepared._shop_campaigns.items()},
        "stand-ins": prepared.online_stand_ins(), "companions": prepared.store_companions(),
        "chains": dict(search.chain_contexts), "rows": search.row_count,
        "facts version": facts.version, "source manifests": tuple(facts.source_manifests),
        "snapshots": {shop: frozenset(ids) for shop, ids in snapshots.items()},
    }


def open_list(path: Path, *, source_sha256: str) -> PreparedPriceUniverse | None:
    """The list in ``path``, or None when the file is absent, damaged or another list's."""
    tables = open_tables(path, source_sha256=source_sha256)
    if tables is None:
        return None
    head = tables.value("head")
    products = tables.rows("products", kept=KEPT_PRODUCTS, kind=_Products)
    result = object.__new__(PreparedPriceUniverse)
    result.__setstate__({
        "universe": head["universe"].model_copy(update={
            "products": products, "indexes": _indexes(tables, head["universe"].indexes)}),
        "stores": head["stores"],
        "economic_pool": head["pool"].model_copy(update={
            kind: _WholePool(tables, kind) for kind in POOLS}),
        "source_name": head["source_name"],
        "source_diagnostics": head["source_diagnostics"],
        "oldest_observed_at": head["oldest_observed_at"],
        "product_search_index": _SearchIndex(tables, head),
        "_context_oldest_observed_at": head["observed"],
        "_shop_campaigns": {shop: _At(products, places) for shop, places in head["shop campaigns"].items()},
        "_base_context_ids": head["base ids"],
    })
    for name, value in (("_online_stand_ins", head["stand-ins"]), ("_store_companions", head["companions"]),
                        ("_position_of", tables.keyed("positions", kept=20_000)),
                        ("_product_keys", _ProductKeys(tables.numbers("search keys"))),
                        ("ahead", Ahead(tables, products, head))):
        object.__setattr__(result, name, value)
    return result


class _ShopOf(Sequence):
    """Position -> the shop's id, without reading the product."""

    def __init__(self, shops, numbers):
        self._shops, self._numbers = shops, numbers

    def __len__(self) -> int:
        return len(self._numbers)

    def __getitem__(self, position):
        return self._shops[self._numbers[position]]


class _Products(Rows):
    def __init__(self, tables, table, kept):
        super().__init__(tables, table, kept)
        self.shops = _ShopOf(tables.value("shops"), tables.numbers("shop of"))


class _At(Sequence):
    """Some of the products, in this order."""

    def __init__(self, products, places):
        self._products, self._places = products, places

    def __len__(self) -> int:
        return len(self._places)

    def __getitem__(self, n):
        if isinstance(n, slice):
            return tuple(self._products[place] for place in self._places[n])
        return self._products[self._places[n]]


class _ProductKeys(Mapping):
    """{position: the search index's key of the product}"""

    def __init__(self, data):
        self._data = data

    def get(self, position, default=None):
        if position is None or not 0 <= position < len(self._data) // 16:
            return default
        key = bytes(self._data[position * 16:position * 16 + 16])
        return default if key == _NO_KEY else key.hex()

    def __getitem__(self, position):
        if (key := self.get(position)) is None:
            raise KeyError(position)
        return key

    def __iter__(self) -> Iterator[int]:
        return (n for n in range(len(self._data) // 16) if self.get(n) is not None)

    def __len__(self) -> int:
        return sum(1 for _ in self)


class _Entries(Sequence):
    """The entries of one index, for whoever goes through all of them."""

    def __init__(self, lookup: Keyed):
        self._lookup = lookup

    def __len__(self) -> int:
        return len(self._lookup)

    def __iter__(self) -> Iterator[IndexEntry]:
        for key, positions in self._lookup.items():
            yield IndexEntry.model_construct(key=key, product_indexes=positions)

    def __getitem__(self, n):
        return tuple(self)[n]


def _indexes(tables, small: PriceUniverseIndexes) -> PriceUniverseIndexes:
    lookups = {field: tables.keyed("index " + field) for field in INDEXES}
    indexes = PriceUniverseIndexes(context_order=small.context_order, store_availability=small.store_availability)
    # The entries were validated when the list was built; validating reads them all.
    indexes.__dict__.update({field: _Entries(lookup) for field, lookup in lookups.items()})
    indexes._lookups = MappingProxyType(lookups)
    return indexes


class _Contracts(_ContractRows):
    def __init__(self, rows: Rows, count: int):
        self._rows, self._count = rows, count

    def __len__(self) -> int:
        return self._count

    def __iter__(self) -> Iterator[int]:
        return (n for n, row in enumerate(self._rows) if row is not None)

    def __contains__(self, position) -> bool:
        return 0 <= position < len(self._rows) and self._rows[position] is not None

    def __getitem__(self, position):
        if position not in self:
            raise KeyError(position)
        return super().__getitem__(position)


class _SearchIndex(ProductSearchIndex):
    def __init__(self, tables, head):  # ``belong_to`` is called by the list itself.
        self._tables = tables
        self.stores = MappingProxyType({s.store_id: s for s in head["stores"]})
        for field in SEARCH:
            setattr(self, field, tables.keyed(field, kept=4_000))
        self.contracts = _Contracts(tables.rows("contracts", kept=2_000), head["rows"])
        self.chain_contexts, self.row_count = MappingProxyType(head["chains"]), head["rows"]

    @property
    def vocabulary(self):
        return self._tables.value("vocabulary")

    @property
    def coffee_related(self):
        return self._tables.value("coffee_related")

    @property
    def non_human_food(self):
        return self._tables.value("non_human_food")


class _Candidates:
    """The candidates of the economic pool, and which of them a person's shops sell."""

    def __init__(self, tables):
        self.rows = tables.rows("candidates", kept=KEPT_CANDIDATES)
        self.shops, self.names = tables.numbers("candidate shops"), tables.value("shops")
        self.positions = tables.numbers("candidate positions")
        self.campaign_only = tables.numbers("candidates on campaign only")
        self.pools = {kind: tables.keyed("pool " + kind) for kind in POOLS}


class _WholePool(Mapping):
    """food -> every candidate, as in a list in memory."""

    def __init__(self, tables, kind):
        self._rows, self._numbers = tables.rows("candidates", kept=64), tables.keyed("pool " + kind)

    def __getitem__(self, food):
        return [self._rows[n] for n in self._numbers[food]]

    def __iter__(self) -> Iterator[str]:
        return iter(self._numbers)

    def __len__(self) -> int:
        return len(self._numbers)


class _UsablePool(Mapping):
    """food -> the candidates somebody can buy today in the shops they chose; each read when asked for."""

    def __init__(self, candidates: _Candidates, kind, allowed, day):
        self._candidates, self._numbers = candidates, candidates.pools[kind]
        self._allowed, self._day, self._found, self._lists = allowed, day, {}, {}

    def numbers(self, food):
        found = self._found.get(food)
        if found is None:
            every, allowed = self._candidates, self._allowed
            found = self._found[food] = [
                n for n in self._numbers.get(food, ()) if every.shops[n] in allowed
                and (not every.campaign_only[n] or has_active_campaign(every.rows[n], self._day))]
        return found

    def positions(self, food):
        return [place for n in self.numbers(food) if (place := self._candidates.positions[n]) >= 0]

    def get(self, food, default=None):
        if food not in self._lists:
            if not (numbers := self.numbers(food)):
                return default
            # One list for the whole request: caches further on know the candidates by identity.
            self._lists[food] = [self._candidates.rows[n] for n in numbers]
        return self._lists[food]

    def __getitem__(self, food):
        if (found := self.get(food)) is None:
            raise KeyError(food)
        return found

    def __contains__(self, food) -> bool:
        return bool(self.numbers(food))

    def __iter__(self) -> Iterator[str]:
        return (food for food in self._numbers if self.numbers(food))

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __bool__(self) -> bool:
        return any(True for _ in self)


class _Categories(Sequence):
    def __init__(self, tables):
        self._rows, self._of = tables.rows("categories", kept=4_000), tables.numbers("category of")

    def __len__(self) -> int:
        return len(self._of)

    def __getitem__(self, position):
        return self._rows[self._of[position]]


class _Facts(Keyed):
    """Product facts (personal_source_facts.FactsCollection)."""

    version: str
    source_manifests: tuple


class _Need(Need):
    """A need whose prices are read when somebody wants them."""

    @property
    def prices(self):
        return self._rows[self._number]


class _Links(Links):
    """The dishes' needs; what a usual household asks for first is in the file."""

    kept_amounts = 4_000

    def lowest(self, number, amount, products, *, keep=True):
        found = self._usual.get((number, amount))
        return found if found is not None else super().lowest(number, amount, products, keep=keep)


def _links(tables, universe_id) -> Links:
    rows = tables.rows("need prices", kept=1_500)
    needs = []
    for number, (ingredient, unit, recipes, stores, aside) in enumerate(tables.value("needs")):
        need = object.__new__(_Need)
        need.__dict__.update(ingredient=ingredient, unit=unit, recipes=recipes, stores=stores, aside=aside,
                             _rows=rows, _number=number)
        needs.append(need)
    links = _Links(universe_id, tuple(needs), tables.keyed("link products", kept=4_000))
    links.__dict__.update(foods_at=tables.keyed("foods at"), _usual=tables.keyed("lowest", kept=8_000))
    return links


class Ahead:
    """What was worked out for the list when it was written; see ``write``."""

    def __init__(self, tables: Tables, products, head):
        self._tables, self._products, self._universe_id = tables, products, head["universe"].universe_id
        self._pool = head["pool"]
        self.facts = tables.keyed("facts", kept=KEPT_FACTS, kind=_Facts)
        self.facts.version, self.facts.source_manifests = head["facts version"], head["source manifests"]
        self.found = {how: tables.keyed("found " + how, kept=500) for how in FOUND}
        self.categories = _Categories(tables)
        self.with_campaigns = tables.numbers("with campaigns")
        self.snapshots = head["snapshots"]

    @cached_property
    def campaign_only(self):
        """The positions of the products without an ordinary price."""
        return frozenset(self._tables.numbers("campaign only"))

    @property
    def last_read(self) -> float:
        return self._tables.last_read

    def let_go(self) -> int:
        """Forget what has been read, for a list nobody has asked about for a while."""
        return self._tables.let_go()

    @cached_property
    def _candidates(self):
        return _Candidates(self._tables)

    @cached_property
    def linked(self):
        """What the recipes from other sites need; see linked_needs.py."""
        return self._tables.keyed("linked needs", kept=300)

    @cached_property
    def linked_codes(self):
        return self._tables.keyed("linked codes", kept=300)

    @property
    def linked_shops(self):
        return self._tables.value("linked shops")

    @cached_property
    def links(self):
        return _links(self._tables, self._universe_id)

    @cached_property
    def same_products(self):
        index = object.__new__(SameProductIndex)
        index.products = self._products
        for field in SAME:
            setattr(index, field, self._tables.keyed("same " + field))
        return index

    @property
    def declared(self):
        return self._tables.value("declared")

    @cached_property
    def declared_positions(self):
        found = defaultdict(set)
        for position, kind in self.declared.items():
            found[kind].add(position)
        return {kind: frozenset(positions) for kind, positions in found.items()}

    @property
    def remembered(self):
        return self._tables.value("remembered")

    @property
    def marks(self):
        """{day: store_map.marks} for the first days."""
        return self._tables.value("marks")

    def followed(self):
        """(rows, how many more) of ProductPlanningTrace; each plan writes in its own."""
        return self._tables.fresh("followed")

    def usable_pool(self, allowed, evaluated_at):
        """As ``PreparedPriceUniverse._usable_pool``, with each food's candidates read when asked for."""
        every, day = self._candidates, evaluated_at.astimezone(STOCKHOLM).date()
        numbers = frozenset(n for n, shop in enumerate(every.names) if shop in allowed)
        pools = {kind: _UsablePool(every, kind, numbers, day) for kind in POOLS}
        return self._pool.model_copy(update={
            **pools, "ingredients": [s for s in self._pool.ingredients
                                     if any(s.canonical in pool for pool in pools.values())],
        }), lambda kind, food: pools[kind].positions(food)
