"""A price list with only some of its shops, which answers as the whole list does.

Owner decision 2026-12-27: the app is to hold the shops people have chosen, not
every shop of every municipality; forty municipalities do not fit in memory
otherwise. Products, matches and prices belong to one shop each, so a list is
divided into one piece per shop and a frame with what they share, and the pieces
of the chosen shops are joined again. Three things are learned from all shops
together and go with every piece or the frame, or a part would answer differently
(measured on the beta's Malmö list, where egg yolk and gnocchi did):

- the words of the whole list: a search widens a word only when no shop has it,
- the product facts, which one chain's listing completes for another's,
- the store categories of the same product, which say what kind of goods it is.

What the app works out ahead for the whole list goes with the pieces too (the products
found for each food of the library, and the kind of food each declaration names). A
part without them was right but slow: every new choice of shops worked them out again.

Members' receipts can show that a chosen shop sells a barcode only another shop
lists (receipt_prices): that shop and those rows are lent to the part. So the
part may hold more shops than the chosen ones, and a request always names its own.

Pieces keep the positions of the whole list; joining them gives the rows, the
candidates and the prices in the whole list's order. A part is made from a list
that has been validated and is never written over it.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.models.store import Store
from app.services.price_universe import (
    IndexEntry,
    PriceUniverse,
    PriceUniverseIndexes,
    StoreAvailabilityEntry,
)
from app.services.price_universe_runtime import PreparedPriceUniverse, context_observations

_POSITIONS = ("canonical", "gtin", "chain", "context", "category", "role", "purchase_model", "name_token")
_POOLS = ("candidates_by_name", "semantic_candidates_by_name", "matched_candidates_by_name",
          "projection_shortlist_support_by_name")


@dataclass(frozen=True)
class ListPart:
    """What a part knows from the whole list it was made from."""

    whole_id: str
    facts: Mapping
    # Position in the part -> ((store category, whether it is narrow), ...) of the same product anywhere.
    categories: tuple[tuple[tuple[str | None, bool], ...], ...]
    elsewhere: tuple[Store, ...]  # The list's other shops, without their products.
    receipts: int  # What members' receipts had taught Smako when the part was made.
    links: Any  # campaign_recipes.Links, once they are worked out
    found: Mapping[str, Mapping[str, frozenset[int]]]  # found_ahead
    declared: Mapping[int, str]  # declaration_index


@dataclass(frozen=True)
class ListFrame:
    """What the shops of a list share. Holds no products."""

    universe: PriceUniverse  # Without products and indexes.
    pool: Any  # EconomicIngredientPool without candidates.
    foods: Mapping[str, tuple[str, ...]]  # The foods of each kind of candidate, in the list's order.
    stores: tuple[Store, ...]
    stand_ins: Mapping[str, frozenset[str]]
    companions: Mapping[str, frozenset[str]]
    vocabulary: tuple[str, ...]
    chains: tuple[str, ...]
    barcodes: Mapping[str, tuple[str, ...]]  # Barcode -> the shops that list it.
    source_name: str
    source_diagnostics: tuple
    oldest_observed_at: datetime
    facts_version: str
    source_manifests: tuple
    library_foods: tuple[str, ...]  # What the library's recipes ask for, also what nobody sells.
    needs: tuple | None  # campaign_recipes.Need without prices; None before they are worked out.


@dataclass(frozen=True)
class ShopPiece:
    """One shop's rows and everything worked out for them, in the positions of the whole list."""

    store_id: str
    products: Mapping[int, Any]
    categories: Mapping[int, tuple]
    entries: Mapping[str, Mapping[str, tuple[int, ...]]]
    search: Mapping[str, Any]
    candidates: Mapping[str, Mapping[str, tuple]]  # kind -> food -> ((place in the list, candidate), ...)
    facts: Mapping
    prices: Mapping[int, tuple]  # number of the need -> ((place in the list, position, *terms), ...)
    links: Mapping
    found: Mapping[str, Mapping[str, tuple[int, ...]]]  # found_ahead: how -> food -> the shop's products
    declared: Mapping[int, str]


def _with_companions(store_ids, stand_ins, companions) -> frozenset[str]:
    wanted = set(store_ids)
    for online, shops in stand_ins.items():
        if online in wanted:
            wanted |= shops  # The online shop stays, so that a saved choice of it is understood.
    for lead, others in companions.items():
        if lead in wanted or wanted & others:
            wanted |= {lead} | others
    return frozenset(wanted)


def with_companions(prepared: PreparedPriceUniverse, store_ids: Iterable[str]) -> frozenset[str]:
    """The price contexts the planner reads for the chosen shops (``PersonalPlanner.__init__``)."""
    return _with_companions(store_ids, prepared.online_stand_ins(), prepared.store_companions())


def frame_of(prepared: PreparedPriceUniverse, *, facts, links=None) -> ListFrame:
    """What every part of the list needs. ``facts`` and ``links`` are those of the whole list."""
    from dataclasses import replace

    from app.services.meal_prepared_artifacts import prepare_ingredient_search
    from app.services.personal_source_facts import facts_version
    from app.services.receipt_prices import gtin_key

    if getattr(prepared, "part", None) is not None:
        raise ValueError("a part is made from a whole list")
    whole, pool, search = prepared.universe, prepared.economic_pool, prepared.product_search_index
    barcodes = defaultdict(set)
    for entry in whole.indexes.gtin:
        if (barcode := gtin_key(entry.key)) is not None:
            barcodes[barcode] |= {whole.products[n].store_id for n in entry.product_indexes}
    return ListFrame(
        universe=whole.model_copy(update={"products": (), "indexes": PriceUniverseIndexes()}),
        pool=pool.model_copy(update={kind: {} for kind in _POOLS}),
        foods={kind: tuple(getattr(pool, kind)) for kind in _POOLS},
        stores=tuple(prepared.stores), stand_ins=dict(prepared.online_stand_ins()),
        companions=dict(prepared.store_companions()),
        vocabulary=search.vocabulary, chains=tuple(search.chain_contexts),
        barcodes={barcode: tuple(sorted(shops)) for barcode, shops in barcodes.items()},
        source_name=prepared.source_name, source_diagnostics=prepared.source_diagnostics,
        oldest_observed_at=prepared.oldest_observed_at,
        facts_version=getattr(facts, "version", None) or facts_version(facts),
        source_manifests=tuple(getattr(facts, "source_manifests", ())),
        library_foods=tuple(prepare_ingredient_search(prepared)),
        needs=None if links is None else tuple(replace(need, prices=()) for need in links.needs))


def pieces_of(prepared: PreparedPriceUniverse, store_ids: Iterable[str], *, facts, links=None) -> dict[str, ShopPiece]:
    """{shop: its piece}. Goes through the list once, however many shops."""
    from app.services.generic_items import generic_item_index
    from app.services.meal_prepared_artifacts import (
        declaration_index,
        found_ahead,
        own_facts,
    )

    shops = dict.fromkeys(store_ids)
    whole, evidence = prepared.universe, generic_item_index(prepared)
    products, categories, own, prices, linked, ahead, declared = ({shop: {} for shop in shops} for _ in range(7))
    entries = {shop: {field: {} for field in _POSITIONS} for shop in shops}
    candidates = {shop: {kind: {} for kind in _POOLS} for shop in shops}
    shop_at = {}
    for n, product in enumerate(whole.products):
        if product.store_id in shops:
            shop_at[n] = product.store_id
            products[product.store_id][n] = product
            categories[product.store_id][n] = evidence.categories(n)
    for field in _POSITIONS:
        for entry in getattr(whole.indexes, field):
            for n in entry.product_indexes:
                if n in shop_at:
                    entries[shop_at[n]][field].setdefault(entry.key, []).append(n)
    for kind in _POOLS:
        for food, found in getattr(prepared.economic_pool, kind).items():
            for rank, candidate in enumerate(found):
                if candidate.store_id in shops:
                    candidates[candidate.store_id][kind].setdefault(food, []).append((rank, candidate))
    for key, fact in facts.items():
        if key[0] in shops:
            own[key[0]][key] = fact
    if links is not None:
        for number, need in enumerate(links.needs):
            for rank, (n, *terms) in enumerate(need.prices):
                if n in shop_at:
                    prices[shop_at[n]].setdefault(number, []).append((rank, n, *terms))
        for key, needs in links.products.items():
            if key[0] in shops:
                linked[key[0]][key] = needs
    for how, foods in found_ahead(prepared, facts).items():
        for shop in shops:
            ahead[shop][how] = {}
        for food, positions in foods.items():
            for n in positions:
                if n in shop_at:
                    ahead[shop_at[n]][how].setdefault(food, []).append(n)
    for n, kind in declaration_index(whole, facts, own_facts(facts)).items():
        if n in shop_at:
            declared[shop_at[n]][n] = kind
    search = prepared.product_search_index.divided(shops)
    return {shop: ShopPiece(
        shop, products[shop], categories[shop],
        {field: {key: tuple(found) for key, found in entries[shop][field].items()} for field in _POSITIONS},
        search[shop],
        {kind: {food: tuple(found) for food, found in candidates[shop][kind].items()} for kind in _POOLS},
        own[shop], {number: tuple(found) for number, found in prices[shop].items()}, linked[shop],
        {how: {food: tuple(positions) for food, positions in foods.items()} for how, foods in ahead[shop].items()},
        declared[shop]) for shop in shops}


def shops_needed(frame: ListFrame, store_ids: Iterable[str]) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """(the chosen shops with companions, barcodes their receipts know, shops that lend those rows)."""
    from app.services.receipt_prices import sold_in

    shops = _with_companions(store_ids, frame.stand_ins, frame.companions)
    if unknown := shops - {store.store_id for store in frame.stores}:
        raise ValueError("shops outside the price list: " + ", ".join(sorted(unknown)))
    barcodes = sold_in(shops).intersection(frame.barcodes)
    return shops, barcodes, frozenset(shop for barcode in barcodes for shop in frame.barcodes[barcode]) - shops


def join(frame: ListFrame, pieces: Iterable[ShopPiece], shops: frozenset[str],
         barcodes: frozenset[str] = frozenset()) -> PreparedPriceUniverse:
    """The list with these shops, and the rows with these barcodes of the other pieces."""
    from dataclasses import replace

    from app.services.campaign_recipes import Links
    from app.services.personal_source_facts import FactsCollection
    from app.services.product_search import ProductSearchIndex
    from app.services.receipt_prices import gtin_key
    from app.services.receipt_prices import version as receipts_version

    receipts = receipts_version()
    pieces = sorted(pieces, key=lambda piece: min(piece.products, default=-1))
    chosen = [piece for piece in pieces if piece.store_id in shops]
    kept = {n: (product, piece.categories[n]) for piece in pieces for n, product in piece.products.items()
            if piece.store_id in shops or gtin_key(product.gtin) in barcodes}
    order = sorted(kept)
    place = {old: new for new, old in enumerate(order)}
    products = tuple(kept[n][0] for n in order)
    rows = {(product.store_id, product.product_id) for product in products}
    present = {store_id for store_id, _ in rows} | shops
    lent = present != shops
    name = hashlib.sha256(json.dumps([sorted(shops), receipts if lent else 0]).encode()).hexdigest()
    universe = frame.universe.model_copy(update={
        "universe_id": f"{frame.universe.universe_id}:shops:{name[:16]}",
        "products_digest": hashlib.sha256(f"{frame.universe.products_digest}:{name}".encode()).hexdigest(),
        "products": products,
        "indexes": _indexes(pieces, place, products),
    })
    links = None
    if frame.needs is not None:
        prices = defaultdict(list)
        for piece in chosen:
            for number, found in piece.prices.items():
                prices[number] += found
        links = Links(universe.universe_id, tuple(
            replace(need, stores=tuple(shop for shop in need.stores if shop in shops),
                    prices=tuple((place[n], *terms) for _, n, *terms in sorted(prices.get(number, ()), key=_rank)))
            for number, need in enumerate(frame.needs)),
            {key: needs for piece in chosen for key, needs in piece.links.items()})
    ahead = {"library": defaultdict(set, {food: set() for food in frame.library_foods}),
             "reviewed": defaultdict(set), "approved": defaultdict(set)}
    for piece in pieces:
        for how, foods in piece.found.items():
            for food, positions in foods.items():
                ahead[how][food].update(place[n] for n in positions if n in place)
    result = object.__new__(PreparedPriceUniverse)
    result.__setstate__({field: None for field in PreparedPriceUniverse._SNAPSHOT_FIELDS} | {
        "universe": universe,
        "stores": tuple(store for store in frame.stores if store.store_id in present),
        "economic_pool": _pool(frame, pieces, rows),
        "source_name": frame.source_name,
        "source_diagnostics": frame.source_diagnostics,
        "oldest_observed_at": frame.oldest_observed_at,
    })
    object.__setattr__(result, "part", ListPart(
        frame.universe.universe_id,
        FactsCollection({key: fact for piece in pieces for key, fact in piece.facts.items() if key in rows},
                        source_manifests=frame.source_manifests, version=f"{frame.facts_version}:shops:{name}"),
        tuple(kept[n][1] for n in order),
        tuple(store for store in frame.stores
              if store.store_id not in present and store.store_id not in frame.stand_ins),
        receipts, links, {how: {food: frozenset(positions) for food, positions in foods.items()}
                          for how, foods in ahead.items()},
        {place[n]: kind for piece in pieces for n, kind in piece.declared.items() if n in place}))
    object.__setattr__(result, "product_search_index", ProductSearchIndex.joined(
        result, [piece.search for piece in pieces], place, vocabulary=frame.vocabulary, chains=frame.chains))
    result._set_observations({store.store_id for store in result.stores}, *context_observations(products))
    return result


def part_of(prepared: PreparedPriceUniverse, store_ids: Iterable[str], *, facts, links=None) -> PreparedPriceUniverse:
    """The list for these shops, from a whole list in memory."""
    frame = frame_of(prepared, facts=facts, links=links)
    shops, barcodes, lenders = shops_needed(frame, store_ids)
    return join(frame, pieces_of(prepared, shops | lenders, facts=facts, links=links).values(), shops, barcodes)


def _rank(row):
    return row[0]


def _pool(frame, pieces, rows):
    kinds = {}
    for kind in _POOLS:
        found = defaultdict(list)
        for piece in pieces:
            for food, ranked in piece.candidates[kind].items():
                found[food] += [row for row in ranked if (row[1].store_id, row[1].product_id) in rows]
        kinds[kind] = {food: [candidate for _, candidate in sorted(found[food], key=_rank)]
                       for food in frame.foods[kind] if found.get(food)}
    return frame.pool.model_copy(update=kinds)


def _indexes(pieces, place: Mapping[int, int], products) -> PriceUniverseIndexes:
    """The same entries in the part's own positions; what no shop of the part has is left out."""
    fields = {}
    for field in _POSITIONS:
        found = defaultdict(list)
        for piece in pieces:
            for key, positions in piece.entries[field].items():
                found[key] += [place[n] for n in positions if n in place]
        fields[field] = tuple(IndexEntry.model_construct(key=key, product_indexes=tuple(sorted(found[key])))
                              for key in sorted(found) if found[key])
    contexts = tuple(sorted({product.store_id for product in products}))
    bits = {context: 1 << n for n, context in enumerate(contexts)}
    return PriceUniverseIndexes(
        **fields, context_order=contexts, store_availability=tuple(
            StoreAvailabilityEntry(canonical=entry.key, context_mask=sum(
                {bits[products[n].store_id] for n in entry.product_indexes})) for entry in fields["canonical"]))
