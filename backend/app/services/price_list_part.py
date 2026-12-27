"""A price list with only some of its shops, which answers as the whole list does.

Owner decision 2026-12-27: the app is to hold the shops people have chosen, not
every shop of every municipality; forty municipalities do not fit in memory
otherwise. Products, matches and prices belong to one shop each, so a part
keeps the rows of its shops. Three things are learned from all shops together
and go with the part, or it would answer differently (measured on the beta's
Malmö list, where egg yolk and gnocchi did):

- the words of the whole list: a search widens a word only when no shop has it,
- the product facts, which one chain's listing completes for another's,
- the store categories of the same product, which say what kind of goods it is.

Members' receipts can show that a chosen shop sells a barcode only another shop
lists (receipt_prices): that shop and those rows are lent to the part. So the
part may hold more shops than the chosen ones, and a request always names its own.

A part is made from a list that has been validated and is never written over it.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from app.models.store import Store
from app.services.price_universe import IndexEntry, PriceUniverseIndexes, StoreAvailabilityEntry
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
    elsewhere: tuple[Store, ...] = ()  # The list's other shops, without their products.
    receipts: int = 0  # What members' receipts had taught Smako when the part was made.
    links: Any = None  # campaign_recipes.Links, once they are worked out


def with_companions(prepared: PreparedPriceUniverse, store_ids: Iterable[str]) -> frozenset[str]:
    """The price contexts the planner reads for the chosen shops (``PersonalPlanner.__init__``)."""
    wanted = set(store_ids)
    for online, shops in prepared.online_stand_ins().items():
        if online in wanted:
            wanted |= shops  # The online shop stays, so that a saved choice of it is understood.
    for lead, others in prepared.store_companions().items():
        if lead in wanted or wanted & others:
            wanted |= {lead} | others
    return frozenset(wanted)


def part_of(prepared: PreparedPriceUniverse, store_ids: Iterable[str], *, facts, links=None) -> PreparedPriceUniverse:
    """The list for these shops. ``facts`` and ``links`` are those of the whole list."""
    from app.services.campaign_recipes import Links, Need
    from app.services.generic_items import generic_item_index
    from app.services.personal_source_facts import FactsCollection
    from app.services.receipt_prices import gtin_key, sold_in
    from app.services.receipt_prices import version as receipts_version

    if getattr(prepared, "part", None) is not None:
        raise ValueError("a part is made from a whole list")
    shops = with_companions(prepared, store_ids)
    if unknown := shops - {store.store_id for store in prepared.stores}:
        raise ValueError("shops outside the price list: " + ", ".join(sorted(unknown)))
    whole, receipts = prepared.universe, receipts_version()
    on_receipts = sold_in(shops)
    lent = {n for entry in whole.indexes.gtin if gtin_key(entry.key) in on_receipts
            for n in entry.product_indexes} if on_receipts else set()
    kept = [n for n, product in enumerate(whole.products) if product.store_id in shops or n in lent]
    place = {old: new for new, old in enumerate(kept)}
    products = tuple(whole.products[n] for n in kept)
    rows = {(product.store_id, product.product_id) for product in products}
    present = {store_id for store_id, _ in rows} | shops
    stand_ins = prepared.online_stand_ins()
    name = hashlib.sha256(json.dumps([sorted(shops), receipts if lent else 0]).encode()).hexdigest()
    universe = whole.model_copy(update={
        "universe_id": f"{whole.universe_id}:shops:{name[:16]}",
        "products_digest": hashlib.sha256(f"{whole.products_digest}:{name}".encode()).hexdigest(),
        "products": products,
        "indexes": _indexes(whole.indexes, place, products),
    })
    pool = prepared.economic_pool
    pool = pool.model_copy(update={field: {
        food: found for food, candidates in getattr(pool, field).items()
        if (found := [c for c in candidates if (c.store_id, c.product_id) in rows])} for field in _POOLS})
    evidence = generic_item_index(prepared)
    if links is not None:
        links = Links(universe.universe_id, tuple(
            Need(n.ingredient, n.unit, n.recipes, tuple(s for s in n.stores if s in shops),
                 tuple((place[p], *terms) for p, *terms in n.prices if p in place and p not in lent), n.aside)
            for n in links.needs), {key: needs for key, needs in links.products.items() if key[0] in shops})
    result = object.__new__(PreparedPriceUniverse)
    state = {field: None for field in PreparedPriceUniverse._SNAPSHOT_FIELDS} | {
        "universe": universe,
        "stores": tuple(store for store in prepared.stores if store.store_id in present),
        "economic_pool": pool,
        "source_name": prepared.source_name,
        "source_diagnostics": prepared.source_diagnostics,
        "oldest_observed_at": prepared.oldest_observed_at,
    }
    result.__setstate__(state)
    object.__setattr__(result, "part", ListPart(
        whole.universe_id,
        FactsCollection({key: fact for key, fact in facts.items() if key in rows},
                        source_manifests=getattr(facts, "source_manifests", ())),
        tuple(evidence.categories(n) for n in kept),
        tuple(store for store in prepared.stores
              if store.store_id not in present and store.store_id not in stand_ins),
        receipts, links))
    object.__setattr__(result, "product_search_index",
                       prepared.product_search_index.part_for(result, place))
    result._set_observations({s.store_id for s in result.stores}, *context_observations(products))
    return result


def _indexes(whole: PriceUniverseIndexes, place: Mapping[int, int], products) -> PriceUniverseIndexes:
    """The same entries in the part's own positions; what no shop of the part has is left out."""
    fields = {field: tuple(
        IndexEntry.model_construct(key=entry.key, product_indexes=positions)
        for entry in getattr(whole, field)
        if (positions := tuple(place[n] for n in entry.product_indexes if n in place))) for field in _POSITIONS}
    contexts = tuple(sorted({product.store_id for product in products}))
    bits = {context: 1 << n for n, context in enumerate(contexts)}
    return PriceUniverseIndexes(
        **fields, context_order=contexts, store_availability=tuple(
            StoreAvailabilityEntry(canonical=entry.key, context_mask=sum(
                {bits[products[n].store_id] for n in entry.product_indexes})) for entry in fields["canonical"]))

