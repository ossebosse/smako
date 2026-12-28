"""Build and check a municipality's price list a few shops at a time.

The build held every shop's products in memory at once, and so did the check
of the finished file. Stockholm with full ICA and Willys ranges would have
needed about 11 GB for it (measured 2026-12-27); a server for forty
municipalities cannot grow with the largest of them. A list is sorted by shop
first, and matching, pruning and freshness never compare the products of two
shops, so the shops can be read, written and forgotten in turn. The result is
byte for byte the file the whole-list build writes
(``test_price_universe_by_store.py``).
"""
from __future__ import annotations

import hashlib
import os
import shutil
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from uuid import uuid4

from app.models.product import Product, ProductCandidate
from app.models.shared_parts import SharedParts
from app.models.store import Store
from app.providers.base import GroceryPriceProvider
from app.services.economic_ingredient_selector import EconomicIngredientSelector
from app.services.performance_trace import increment_performance_counter, performance_span
from app.services.price_universe import (
    IndexEntry,
    PriceUniverse,
    PriceUniverseBuildConfig,
    PriceUniverseBuildStats,
    PriceUniverseError,
    PriceUniverseIndexes,
    PriceUniverseKey,
    StoreAvailabilityEntry,
    UniverseCollector,
    _add_to_digest,
    _product_sort_key,
    check_product,
)
from app.services.price_universe_runtime import (
    NORMALIZER_VERSION,
    PRECOMPUTED_CANONICAL_REQUIREMENTS,
    SOURCE_STRATEGY_VERSION,
    TAXONOMY_VERSION,
    CanonicalCandidateArtifact,
    PreparedPriceUniverse,
    PreparedPriceUniverseArtifact,
    context_observations,
    normalized_memberships,
)
from app.services.product_matcher import match_order
from app.services.semantic_verdicts import SemanticVerdicts
from pydantic import TypeAdapter

from grocery_data.app.services import packed_json
from grocery_data.app.services.durable_files import require_free_space

# Campaign-only shops hold a few hundred rows each; reading them together
# saves searches. A shop with an ordinary range is read alone.
MAX_SMALL_STORES = 25
_NO_PRODUCTS = b'"products":[]'
_RESERVE_BYTES = 64 * 1024 * 1024


def store_groups(stores: Sequence[Store]) -> list[list[Store]]:
    """Consecutive shops to read together, in the order of the list."""
    groups: list[list[Store]] = []
    small = False
    for store in stores:
        campaign_only = store.coverage == "offers_only"
        if campaign_only and small and len(groups[-1]) < MAX_SMALL_STORES:
            groups[-1].append(store)
        else:
            groups.append([store])
        small = campaign_only
    return groups


class _Observations:
    """Freshness of the shops read so far."""

    def __init__(self) -> None:
        self.campaigns: list[Product] = []
        self.base_ids: set[str] = set()
        self.observed: dict[str, datetime] = {}

    def add_store(self, products: Sequence[Product]) -> None:
        campaigns, base_ids, observed = context_observations(products)
        self.campaigns.extend(campaigns)
        self.base_ids |= base_ids
        self.observed.update(observed)

    def outline(self, artifact: PreparedPriceUniverseArtifact) -> PreparedPriceUniverse:
        return PreparedPriceUniverse.outline(
            artifact, campaigns=tuple(self.campaigns), base_ids=frozenset(self.base_ids),
            observed=self.observed)


async def build_list_by_store(
    path: Path,
    *,
    city: str,
    postal_codes: Sequence[str],
    provider: GroceryPriceProvider,
    memberships: Mapping[str, bool],
    selector: EconomicIngredientSelector,
    built_at: datetime | None = None,
    source_strategy_version: str = SOURCE_STRATEGY_VERSION,
    config: PriceUniverseBuildConfig | None = None,
    release: Callable[[], None] = lambda: None,
) -> PreparedPriceUniverse:
    """Write the list to ``path`` and return its outline (without products).

    ``release`` is called when a group of shops is finished, so that sources
    can forget what they read. The file is not a published list: the caller
    checks it with ``check_list_by_store`` before giving it its real name.
    """
    del memberships  # Shared lists are never profiled by a user's memberships.
    normalized_city = " ".join(city.casefold().split())
    if not normalized_city:
        raise ValueError("city is required")
    normalized_postals = tuple(
        sorted({"".join(c for c in code if c.isdigit()) for code in postal_codes})
    )
    if not normalized_postals or any(len(code) != 5 for code in normalized_postals):
        raise ValueError("at least one five-digit postal code is required")
    with performance_span("load_promoted_snapshots"):
        found = await provider.find_stores(normalized_postals[0])
        stores = sorted({s.store_id: s for s in found}.values(), key=lambda s: s.store_id)
        if not stores:
            raise ValueError("provider returned no eligible price contexts")
        if any(store.source_provenance is None for store in stores):
            raise ValueError("active contexts lack snapshot provenance")
    release()

    pool_started = perf_counter()
    snapshots = {store.source_provenance.source_snapshot_id for store in stores}
    membership_vector = normalized_memberships({})

    def key_for(snapshot_ids: set[str]) -> PriceUniverseKey:
        return PriceUniverseKey.create(
            city=normalized_city,
            postal_codes=normalized_postals,
            snapshot_ids=snapshot_ids,
            memberships=membership_vector,
            source_strategy_version=source_strategy_version,
            normalizer_version=NORMALIZER_VERSION,
            taxonomy_version=TAXONOMY_VERSION,
        )

    config = config or PriceUniverseBuildConfig()
    # Only its membership choices are read while products pass by; the final
    # key needs every product's snapshot first.
    key = key_for(snapshots)
    matcher = selector.matcher
    needs = [(entry.search_query, entry.canonical, selector.requirement(entry))
             for entry in selector.taxonomy]
    exact = [(need.canonical_name, need.canonical_name, need)
             for need in PRECOMPUTED_CANONICAL_REQUIREMENTS]
    matched = [{name: [] for _query, name, _need in rows} for rows in (needs, exact)]
    judged = SemanticVerdicts()
    verdicts = [{name: judged.for_ingredient() for name in names} for names in matched]
    considered = [0, 0]
    parts = SharedParts()
    collector = UniverseCollector(config)
    observations = _Observations()
    oldest: datetime | None = None
    dump = TypeAdapter(Product).dump_json
    rows_path = path.with_name(f"{path.name}.{uuid4().hex}.rows")
    try:
        with rows_path.open("xb") as rows_file:
            for group in store_groups(stores):
                store_ids = [store.store_id for store in group]
                for part, wanted in enumerate((needs, exact)):
                    by_query: dict[str, list] = {}
                    for query, name, need in wanted:
                        by_query.setdefault(query, []).append((name, need))
                    for query, names in by_query.items():
                        with performance_span("source_reconciliation"):
                            products = await provider.search_products(query, store_ids)
                        considered[part] += len(products)
                        with performance_span("canonical_matching"):
                            for name, need in names:
                                matched[part][name].extend(
                                    parts.adopt(candidate) for candidate in matcher.match(
                                        need, products, store_ids=store_ids,
                                        verdicts=verdicts[part][name]))
                        del products
                for store in group:
                    with performance_span("load_promoted_products"):
                        loaded = await provider.get_store_products(store.store_id)
                        products = sorted(
                            (parts.adopt(p) for p in loaded if p.store_id == store.store_id),
                            key=_product_sort_key)
                        del loaded
                    with performance_span("build_price_universe"):
                        for product in products:
                            check_product(key, product, config)
                            provenance = product.source_provenance
                            if provenance is not None:
                                snapshots.add(provenance.source_snapshot_id)
                                seen = provenance.source_observed_at.astimezone(UTC)
                                oldest = seen if oldest is None else min(oldest, seen)
                            rows_file.write(b"," if collector.count else b"")
                            rows_file.write(dump(product))
                            collector.add(product)
                        observations.add_store(products)
                    del products
                release()
        if not collector.count:
            raise ValueError("provider returned no products for the active contexts")
        for names in matched:
            for candidates in names.values():
                candidates.sort(key=match_order)
        with performance_span("precompute_economic_ingredient_pool"):
            pool = selector.pool_from_matches(matched[0], considered[0])
        if not pool.ingredients or not pool.candidates_by_name:
            raise ValueError("prepared universe produced no verified economic pool")
        key = key_for(snapshots)
        with performance_span("build_price_universe"):
            indexes, counts = collector.finish()
        for name in ("raw_products", "eligible_products", "canonical_mappings"):
            increment_performance_counter(f"price_universe_{name}", counts[name])
        increment_performance_counter("price_universe_builds")
        timestamp = built_at or datetime.now(tz=UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("built_at must be timezone-aware")
        artifact = _without_products(
            {
                "stores": tuple(stores),
                "ingredients": tuple(pool.ingredients),
                "canonical_candidates": _rows(pool.candidates_by_name),
                "semantic_canonical_candidates": _rows(pool.semantic_candidates_by_name),
                "matched_canonical_candidates": _rows(
                    {**pool.matched_candidates_by_name, **matched[1]}),
                "search_queries_executed": pool.search_queries_executed + len(matched[1]),
                "products_considered": pool.products_considered + considered[1],
                "source_name": str(getattr(provider, "source_name", "price-universe")),
                "oldest_observed_at": oldest,
            },
            {
                "universe_id": key.universe_id,
                "key": key,
                "built_at": timestamp.astimezone(UTC),
                "products_digest": collector.products_digest,
                "indexes": {name: getattr(indexes, name) for name in type(indexes).model_fields},
                "stats": PriceUniverseBuildStats(
                    **counts, build_time_ms=round((perf_counter() - pool_started) * 1000, 3)),
            },
            product_count=collector.count,
            products_digest=collector.products_digest,
        )
        with performance_span("write_price_universe"):
            _write_list(path, artifact, rows_path)
        return observations.outline(artifact)
    finally:
        rows_path.unlink(missing_ok=True)


def _rows(candidates: Mapping[str, list[ProductCandidate]]) -> tuple[CanonicalCandidateArtifact, ...]:
    return tuple(CanonicalCandidateArtifact(canonical=name, candidates=tuple(candidates[name]))
                 for name in sorted(candidates))


def _write_list(path: Path, artifact: PreparedPriceUniverseArtifact, rows_path: Path) -> None:
    """The artifact's ordinary JSON with the product rows put in their place."""
    document = TypeAdapter(PreparedPriceUniverseArtifact).dump_json(artifact)
    # Quotes inside a value are escaped, so this can only be the empty field.
    head, field, tail = document.partition(_NO_PRODUCTS)
    if not field:
        raise PriceUniverseError("the list's product field is missing")
    size = len(document) + rows_path.stat().st_size
    require_free_space(path.parent, required_bytes=size, reserve_bytes=_RESERVE_BYTES)
    pack = size > packed_json.PACK_ABOVE_BYTES
    with path.open("xb") as file:
        with packed_json.packed_into(file) if pack else nullcontext(file) as out:
            out.write(head + field[:-1])
            with rows_path.open("rb") as rows:
                shutil.copyfileobj(rows, out, 1024 * 1024)
            out.write(field[-1:] + tail)
            written = out.tell()
        file.flush()
        os.fsync(file.fileno())
    if written != size or (not pack and path.stat().st_size != size):
        raise OSError("the list's size differs from what was written")


_last_checked: tuple[str, Callable[[str], None] | None, PreparedPriceUniverse] | None = None


def check_list_by_store(
    path: Path, *, check_key: Callable[[str], None] | None = None
) -> PreparedPriceUniverse:
    """Validate a list file; see ``_check_list`` for what that means.

    A refresh checks the same list three times: when it is built, before it is
    published and once it is active. Malmö took two minutes each time
    (2026-12-28). A file with exactly the bytes this process has just approved,
    under the same key rule, gets the same answer without being read through.
    """
    global _last_checked
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if _last_checked and _last_checked[0] == digest and check_key in (None, _last_checked[1]):
        return _last_checked[2]
    _last_checked = None
    checked = _check_list(path, check_key)
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != digest:
            raise ValueError("the list changed while it was checked")
    _last_checked = digest, check_key, checked
    return checked


def forget_checked_list() -> None:
    """Let go of the list once nothing will ask about it again."""
    global _last_checked
    _last_checked = None


def _check_list(path: Path, check_key: Callable[[str], None] | None) -> PreparedPriceUniverse:
    """Validate a list file as strictly as loading it, a shop at a time.

    Every row passes its own model, every shop's prices are indexed for
    product search as at activation, and the digest, index, context, snapshot
    and lineage relations are those of ``PreparedPriceUniverseArtifact``.
    Returns the outline. ``check_key`` sees every key in the file, also those
    the models would ignore.
    """
    from grocery_data.app.services.json_document_reader import JsonDocumentReader

    parts = SharedParts()
    digest = _Digest()
    observations = _Observations()
    current: list[Product] = []
    seen: set[str] = set()

    def finish_store() -> None:
        if not current:
            return
        store_id = current[0].store_id
        if store_id in seen:
            raise ValueError("the list's products are not in shop order")
        seen.add(store_id)
        _index_store(current)
        observations.add_store(current)
        current.clear()

    def product(raw: str) -> None:
        row = parts.adopt(Product.model_validate_json(raw))
        if current and current[0].store_id != row.store_id:
            finish_store()
        digest.add(row)
        current.append(row)

    with packed_json.open_text(path) as source:
        reader = JsonDocumentReader(source, check_key=check_key)

        def rows(validate):
            return lambda: reader.array(lambda: reader.value(validate))

        def candidates():
            return CanonicalCandidateArtifact.model_validate(reader.object({"candidates": rows(
                lambda raw: parts.adopt(ProductCandidate.model_validate_json(raw)))}))

        def indexes():
            entries = {name: rows(IndexEntry.model_validate_json) for name in (
                "canonical", "gtin", "chain", "context", "category", "role", "purchase_model",
                "name_token")}
            return reader.object(
                {**entries, "store_availability": rows(StoreAvailabilityEntry.model_validate_json)})

        def universe():
            value = reader.object({"products": rows(product), "indexes": indexes})
            finish_store()
            if not isinstance(value, dict) or not isinstance(value.get("products"), list):
                raise ValueError("the list has no products")  # noqa: TRY004 - a wrong document
            return value

        fields = {name: lambda: reader.array(candidates) for name in (
            "canonical_candidates", "semantic_canonical_candidates",
            "matched_canonical_candidates")}
        value = reader.object({**fields, "universe": universe})
        reader.finish()
    if not isinstance(value, dict) or not isinstance(value.get("universe"), dict):
        raise ValueError("the file is not a price list")  # noqa: TRY004 - a wrong document
    return observations.outline(_without_products(
        value, value["universe"], product_count=digest.count, products_digest=digest.value))


_POSITIONS = ("canonical", "gtin", "chain", "context", "category", "role", "purchase_model",
              "name_token")


def _without_products(
    values: Mapping, universe: Mapping, *, product_count: int, products_digest: str
) -> PreparedPriceUniverseArtifact:
    """The validated artifact with no products in it, checked against theirs.

    Models check themselves whenever they are placed in another, so an empty
    list that is right about being empty passes them all; its real positions
    and digest are then checked against the products the caller has read.
    """
    empty = PriceUniverse.model_validate({
        **universe, "products": (), "products_digest": _Digest().value,
        "indexes": {**universe["indexes"], **dict.fromkeys(_POSITIONS, ())}})
    complete = empty.model_copy(update={
        "products_digest": universe["products_digest"],
        "indexes": PriceUniverseIndexes.model_validate(universe["indexes"])})
    complete.check_products(product_count, products_digest)
    artifact = PreparedPriceUniverseArtifact.model_validate({**values, "universe": empty})
    return artifact.model_copy(update={"universe": complete})


class _Digest:
    def __init__(self) -> None:
        self._hash = hashlib.sha256()
        self.count = 0

    def add(self, product: Product) -> None:
        _add_to_digest(self._hash, product)
        self.count += 1

    @property
    def value(self) -> str:
        return self._hash.hexdigest()


@dataclass
class _OneStore:
    """What the search index reads of a price list."""

    stores: tuple[SimpleNamespace, ...]
    universe: SimpleNamespace


def _index_store(products: Sequence[Product]) -> None:
    """The search index proves that every row's price contracts can be read."""
    from app.services.product_search import ProductSearchIndex

    first = products[0]
    ProductSearchIndex(_OneStore(  # type: ignore[arg-type]
        stores=(SimpleNamespace(store_id=first.store_id, chain=first.chain or ""),),
        universe=SimpleNamespace(products=products)))
