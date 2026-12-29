"""Runtime composition for an active, snapshot-bound :mod:`price_universe`.

The immutable ``PriceUniverse`` model deliberately knows nothing about provider
I/O or meal planning.  This module is the narrow composition layer used by the
application and deterministic benchmarks:

* collection/prebuild code materialises every eligible context once;
* the existing semantic matcher and economic selector run against local
  indexes, never a chain endpoint;
* a validated prepared object is swapped atomically;
* meal requests only read the active object and its universe-scoped caches.

There is intentionally no lazy build in ``get_for_request``.  A missing or
incompatible active universe is observable and lets the caller either fail in
strict production mode or use an explicitly configured compatibility path.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import pickle
from collections import OrderedDict, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import MISSING, dataclass, field
from dataclasses import fields as dataclass_fields
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from threading import RLock
from time import perf_counter
from typing import Any

from app.models.ingredient import NormalizedIngredient
from app.models.product import Product, ProductCandidate
from app.models.shared_parts import SharedParts
from app.models.store import Store
from app.providers.base import GroceryPriceProvider
from app.services.economic_ingredient_selector import (
    EconomicIngredientPool,
    EconomicIngredientSelector,
    EconomicIngredientSignal,
)
from app.services.ingredient_normalizer import _search_text, canonicalize_ingredient_name
from app.services.ingredient_taxonomy import INGREDIENT_TAXONOMY
from app.services.performance_trace import (
    increment_performance_counter,
    performance_span,
    record_performance_seconds,
)
from app.services.planner_memory import release_idle_memory
from app.services.planner_processes import register_fork_safe
from app.services.price_universe import (
    BasketResultCache,
    CacheStats,
    PackageCostCache,
    PriceUniverse,
    PriceUniverseBuildConfig,
    PriceUniverseBuilder,
    PriceUniverseKey,
    SemanticCandidateCache,
)
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from grocery_data.app.domain.campaign_validity import (
    STOCKHOLM,
    has_active_campaign,
    is_campaign_only,
    is_remembered_price,
)
from grocery_data.app.services.durable_files import atomic_write_bytes

SOURCE_STRATEGY_VERSION = (
    "federated-source-strategy-v4-shared-member-contracts-exact-identity"
)
NORMALIZER_VERSION = "ingredient-normalizer-v2-opaque-comparison-units"
TAXONOMY_VERSION = "economic-taxonomy-v2"
MATCHER_VERSION = "product-matcher-v1"
PACKAGE_CALCULATOR_VERSION = "basket-calculator-v3-purchase-planning"
BASKET_OPTIMIZER_VERSION = "basket-optimizer-v1"
MENU_SEARCH_VERSION = "menu-beam-search-conditioned-v1"

# Snapshot-bound exact semantic cache for the stable representative basket.
# These are also common weekly-grocery requirements.  They intentionally use
# the public canonical query strings exercised by the golden benchmark; the
# precomputation runs during refresh and never in a meal request.
PRECOMPUTED_CANONICAL_REQUIREMENTS: tuple[NormalizedIngredient, ...] = (
    NormalizedIngredient(canonical_name="milk", required_quantity=1000, unit="ml"),
    NormalizedIngredient(canonical_name="eggs", required_quantity=12, unit="st"),
    NormalizedIngredient(canonical_name="potato", required_quantity=1000, unit="g"),
    NormalizedIngredient(canonical_name="ris", required_quantity=1000, unit="g"),
    NormalizedIngredient(canonical_name="pasta", required_quantity=1000, unit="g"),
    NormalizedIngredient(canonical_name="chicken_meat", required_quantity=1000, unit="g"),
    NormalizedIngredient(canonical_name="minced_beef", required_quantity=500, unit="g"),
    NormalizedIngredient(canonical_name="yellow_onion", required_quantity=1000, unit="g"),
    NormalizedIngredient(canonical_name="carrot", required_quantity=1000, unit="g"),
    NormalizedIngredient(
        canonical_name="krossade_tomater",
        required_quantity=400,
        unit="g",
    ),
    NormalizedIngredient(canonical_name="cheese", required_quantity=500, unit="g"),
    NormalizedIngredient(
        canonical_name="creme_fraiche",
        required_quantity=500,
        unit="ml",
    ),
    NormalizedIngredient(canonical_name="red_lentils", required_quantity=500, unit="g"),
)


logger = logging.getLogger(__name__)


def normalized_memberships(
    memberships: Mapping[str, bool] | None,
    *,
    use_member_prices: bool = False,
) -> dict[str, bool]:
    """Return the complete stable membership vector used in cache identity."""

    chains = ("ica", "coop", "willys", "hemkop", "citygross", "lidl")
    if memberships:
        supplied = {
            str(chain).casefold().strip(): bool(value) for chain, value in memberships.items()
        }
        return {chain: supplied.get(chain, False) for chain in chains}
    return {chain: bool(use_member_prices) for chain in chains}


class PriceUniverseDataStatus(BaseModel):
    """Consumer-safe active-universe and price-age metadata."""

    model_config = ConfigDict(frozen=True)

    price_universe_id: str
    built_at: datetime
    snapshot_ids: tuple[str, ...]
    product_count: int = Field(ge=0)
    canonical_index_count: int = Field(ge=0)
    oldest_price_age_hours: float = Field(ge=0)
    oldest_usable_price_age_hours: float | None = Field(default=None, ge=0)
    hours_until_oldest_usable_stale: float | None = Field(default=None, ge=0)
    usable_context_count: int = Field(default=0, ge=0)
    excluded_stale_context_count: int = Field(default=0, ge=0)
    excluded_stale_context_ids: tuple[str, ...] = ()
    retained_older_base_context_ids: tuple[str, ...] = ()
    base_price_policy: str = "retain-until-replaced"
    status: str
    cache_state: str | None = None
    live_chain_requests: int = 0


class CanonicalCandidateArtifact(BaseModel):
    """One serialization-safe row of the prevalidated semantic cache."""

    model_config = ConfigDict(frozen=True)

    canonical: str = Field(min_length=1)
    candidates: tuple[ProductCandidate, ...] = ()


class PreparedPriceUniverseArtifact(BaseModel):
    """Restart cache for an exact precomputed pool and its immutable indexes."""

    model_config = ConfigDict(frozen=True)

    schema_version: str = "prepared-price-universe-v1"
    universe: PriceUniverse
    stores: tuple[Store, ...]
    ingredients: tuple[EconomicIngredientSignal, ...]
    canonical_candidates: tuple[CanonicalCandidateArtifact, ...]
    semantic_canonical_candidates: tuple[CanonicalCandidateArtifact, ...] = ()
    matched_canonical_candidates: tuple[CanonicalCandidateArtifact, ...] = ()
    search_queries_executed: int = Field(ge=0)
    products_considered: int = Field(ge=0)
    source_name: str = Field(min_length=1)
    oldest_observed_at: datetime

    @model_validator(mode="after")
    def validate_lineage(self) -> PreparedPriceUniverseArtifact:
        if self.schema_version != "prepared-price-universe-v1":
            raise ValueError("unsupported prepared PriceUniverse schema")
        if self.oldest_observed_at.tzinfo is None or self.oldest_observed_at.utcoffset() is None:
            raise ValueError("oldest_observed_at must be timezone-aware")
        store_ids = {store.store_id for store in self.stores}
        if not store_ids or not store_ids.issubset(set(self.universe.indexes.context_order)):
            raise ValueError("artifact stores disagree with universe contexts")
        rows = [row.canonical for row in self.canonical_candidates]
        if rows != sorted(set(rows)):
            raise ValueError("artifact canonical candidate keys must be unique and sorted")
        snapshot_ids = set(self.universe.key.snapshot_ids)
        for row in self.canonical_candidates:
            expected = canonicalize_ingredient_name(row.canonical)
            for candidate in row.candidates:
                provenance = candidate.source_provenance
                if candidate.store_id not in store_ids:
                    raise ValueError("artifact candidate references an unknown context")
                if provenance is None or provenance.source_snapshot_id not in snapshot_ids:
                    raise ValueError("artifact candidate lacks universe snapshot provenance")
                if canonicalize_ingredient_name(candidate.canonical_name) != expected:
                    raise ValueError("artifact candidate canonical identity disagrees with its key")
        signals = {signal.canonical for signal in self.ingredients}
        if signals != set(rows):
            raise ValueError("artifact signals and canonical candidates disagree")
        semantic_rows = [row.canonical for row in self.semantic_canonical_candidates]
        if semantic_rows and semantic_rows != sorted(set(semantic_rows)):
            raise ValueError("artifact semantic candidate keys must be unique and sorted")
        if semantic_rows and set(semantic_rows) != signals:
            raise ValueError("artifact signals and semantic candidates disagree")
        for row in self.semantic_canonical_candidates:
            expected = canonicalize_ingredient_name(row.canonical)
            for candidate in row.candidates:
                provenance = candidate.source_provenance
                if candidate.store_id not in store_ids:
                    raise ValueError("artifact semantic candidate references an unknown context")
                if provenance is None or provenance.source_snapshot_id not in snapshot_ids:
                    raise ValueError(
                        "artifact semantic candidate lacks universe snapshot provenance"
                    )
                if canonicalize_ingredient_name(candidate.canonical_name) != expected:
                    raise ValueError(
                        "artifact semantic candidate canonical identity disagrees with its key"
                    )
        matched_rows = [row.canonical for row in self.matched_canonical_candidates]
        if matched_rows and matched_rows != sorted(set(matched_rows)):
            raise ValueError("artifact matched candidate keys must be unique and sorted")
        for row in self.matched_canonical_candidates:
            expected = canonicalize_ingredient_name(row.canonical)
            for candidate in row.candidates:
                provenance = candidate.source_provenance
                if candidate.store_id not in store_ids:
                    raise ValueError("artifact matched candidate references an unknown context")
                if provenance is None or provenance.source_snapshot_id not in snapshot_ids:
                    raise ValueError(
                        "artifact matched candidate lacks universe snapshot provenance"
                    )
                if canonicalize_ingredient_name(candidate.canonical_name) != expected:
                    raise ValueError(
                        "artifact matched candidate canonical identity disagrees with its key"
                    )
        return self

    def economic_pool(self) -> EconomicIngredientPool:
        return EconomicIngredientPool(
            ingredients=list(self.ingredients),
            candidates_by_name={
                row.canonical: list(row.candidates) for row in self.canonical_candidates
            },
            semantic_candidates_by_name={
                row.canonical: list(row.candidates) for row in self.semantic_canonical_candidates
            },
            matched_candidates_by_name={
                row.canonical: list(row.candidates) for row in self.matched_canonical_candidates
            },
            search_queries_executed=self.search_queries_executed,
            products_considered=self.products_considered,
        )

    def restore(self) -> PreparedPriceUniverse:
        return PreparedPriceUniverse(
            universe=self.universe,
            stores=self.stores,
            economic_pool=self.economic_pool(),
            source_name=self.source_name,
            oldest_observed_at=self.oldest_observed_at.astimezone(UTC),
        )

    @classmethod
    def from_file(cls, path: Path) -> PreparedPriceUniverseArtifact:
        """Validate the same closed schema without a complete JSON parse tree.

        Product/candidate/index rows use their native JSON validators. The
        ordinary enclosing models then check every cross-row digest, index,
        context, snapshot and lineage relation. No row or field is omitted.
        """
        from app.services.price_universe import IndexEntry, StoreAvailabilityEntry

        from grocery_data.app.services import packed_json
        from grocery_data.app.services.json_document_reader import JsonDocumentReader

        parts = SharedParts()

        def product(raw):
            return parts.adopt(Product.model_validate_json(raw))

        def candidate(raw):
            return parts.adopt(ProductCandidate.model_validate_json(raw))

        with packed_json.open_text(path) as source:
            reader = JsonDocumentReader(source)

            def candidates():
                value = reader.object({'candidates':lambda:reader.array(
                    lambda:reader.value(candidate))})
                return CanonicalCandidateArtifact.model_validate(value)

            def indexes():
                entries = {name:lambda:reader.array(lambda:reader.value(IndexEntry.model_validate_json))
                    for name in ('canonical','gtin','chain','context','category','role','purchase_model','name_token')}
                entries['store_availability'] = lambda:reader.array(
                    lambda:reader.value(StoreAvailabilityEntry.model_validate_json))
                return reader.object(entries)

            def universe():
                return reader.object({'products':lambda:reader.array(lambda:reader.value(product)),
                                      'indexes':indexes})

            fields = {name:lambda:reader.array(candidates) for name in (
                'canonical_candidates','semantic_canonical_candidates','matched_canonical_candidates')}
            fields['universe'] = universe
            try:
                value = reader.object(fields)
                reader.finish()
            finally:
                record_performance_seconds('price_universe_file_read',reader.read_seconds)
        return cls.model_validate(value)


class MenuSearchResultCache:
    """Small universe-scoped cache of deterministic multi-mode search results."""

    def __init__(self, *, max_entries: int = 64) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least one")
        self.max_entries = max_entries
        self._after_fork()
        register_fork_safe(self)
        self._values: OrderedDict[str, Any] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def _after_fork(self) -> None:
        # Held for as long as the app computes a value, up to seconds.
        self._lock = RLock()
        self._compute_lock = RLock()

    def get_or_compute(self, key: str, factory: Callable[[], Any]) -> Any:
        with self._compute_lock:
            with self._lock:
                if key in self._values:
                    self._hits += 1
                    increment_performance_counter("menu_search_result_cache_hits")
                    increment_performance_counter("cache_hits")
                    value = self._values.pop(key)
                    self._values[key] = value
                    return value
                self._misses += 1
                increment_performance_counter("menu_search_result_cache_misses")
                increment_performance_counter("cache_misses")
            value = factory()
            with self._lock:
                self._values[key] = value
                if len(self._values) > self.max_entries:
                    self._values.popitem(last=False)
                    self._evictions += 1
                return value

    @property
    def stats(self) -> CacheStats:
        with self._lock:
            return CacheStats(
                hits=self._hits,
                misses=self._misses,
                evictions=self._evictions,
                entries=len(self._values),
            )


class PricingProjectionCache:
    """Small universe-local cache for request-time eligibility projections."""

    def __init__(self, max_entries: int = 32) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least one")
        self.max_entries = max_entries
        self._values: OrderedDict[str, EconomicIngredientPool] = OrderedDict()
        self._after_fork()
        register_fork_safe(self)
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def _after_fork(self) -> None:
        # Held for as long as the app computes a value, up to seconds.
        self._lock = RLock()
        self._compute_lock = RLock()

    def get_or_compute(
        self,
        key: str,
        factory: Callable[[], EconomicIngredientPool],
    ) -> EconomicIngredientPool:
        with self._compute_lock:
            with self._lock:
                if key in self._values:
                    self._hits += 1
                    increment_performance_counter("pricing_projection_cache_hits")
                    value = self._values.pop(key)
                    self._values[key] = value
                    return value
                self._misses += 1
                increment_performance_counter("pricing_projection_cache_misses")
            value = factory()
            with self._lock:
                self._values[key] = value
                if len(self._values) > self.max_entries:
                    self._values.popitem(last=False)
                    self._evictions += 1
                return value

    @property
    def stats(self) -> CacheStats:
        with self._lock:
            return CacheStats(
                hits=self._hits,
                misses=self._misses,
                evictions=self._evictions,
                entries=len(self._values),
            )


@dataclass(frozen=True, slots=True)
class RequestPriceUniverseView:
    """Usable request-local subset of one immutable shared PriceUniverse.

    A provider LKG can age past the configured policy between daily builds.
    The shared artifact remains auditable and unchanged, while planning uses
    retained base prices and campaigns within their verified validity dates.
    """

    stores: tuple[Store, ...]
    economic_pool: EconomicIngredientPool
    usable_context_ids: tuple[str, ...]
    excluded_stale_context_ids: tuple[str, ...]
    cache_identity: str
    # (kind of candidates in the pool, food) -> positions of the usable products.
    positions: Callable[[str, str], Iterable[int]] = field(repr=False, compare=False)


def menu_search_cache_key(
    universe: PriceUniverse,
    recipes: Sequence[BaseModel],
    request_payload: Mapping[str, Any],
    *,
    fields_set: Iterable[str] = (),
) -> str:
    """Hash every input capable of changing deterministic beam-search output."""

    payload = {
        "universe_id": universe.universe_id,
        "algorithm_version": MENU_SEARCH_VERSION,
        "request": dict(request_payload),
        "request_fields_set": sorted(set(fields_set)),
        "recipes": [
            recipe.model_dump(mode="json", exclude_computed_fields=True) for recipe in recipes
        ],
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


# Missing trustworthy timestamps are deliberately ancient. Such a context can
# never slip into a consumer basket as implicitly current.
UNKNOWN_OBSERVATION = datetime.min.replace(tzinfo=UTC)


def context_observations(
    products: Iterable[Product],
) -> tuple[tuple[Product, ...], frozenset[str], dict[str, datetime]]:
    """Campaign products, shops with a base range, and each shop's oldest price.

    Takes a whole list or the products of one shop: no shop affects another.
    """
    products = tuple(products)
    # A remembered ordinary price (is_remembered_price) does not make the
    # shop's range known, so its shop still counts as a campaign shop.
    campaigns = tuple(p for p in products if is_campaign_only(p) or is_remembered_price(p))
    base_ids = frozenset(
        p.store_id for p in products if not (is_campaign_only(p) or is_remembered_price(p)))
    better_dated = base_ids | {p.store_id for p in campaigns if is_campaign_only(p)}
    observed: dict[str, datetime] = {}
    for product in products:
        if is_campaign_only(product) and product.store_id in base_ids:
            # An old but date-valid optional campaign cannot age its base.
            continue
        if is_remembered_price(product) and product.store_id in better_dated:
            continue  # Shown with its own date; the shop's other prices are newer.
        provenance = product.source_provenance
        observed_at = provenance.source_observed_at if provenance is not None else None
        if observed_at is None or observed_at.tzinfo is None or observed_at.utcoffset() is None:
            observed[product.store_id] = UNKNOWN_OBSERVATION
            continue
        observed_at = observed_at.astimezone(UTC)
        observed[product.store_id] = min(observed.get(product.store_id, observed_at), observed_at)
    return campaigns, base_ids, observed


@dataclass(frozen=True, slots=True, weakref_slot=True)
class PreparedPriceUniverse:
    """One validated universe plus the meal-ready semantic/economic projection."""

    universe: PriceUniverse
    stores: tuple[Store, ...]
    economic_pool: EconomicIngredientPool
    source_name: str
    source_diagnostics: tuple[dict[str, Any], ...] = ()
    oldest_observed_at: datetime = field(default_factory=lambda: datetime.now(tz=UTC))
    semantic_cache: SemanticCandidateCache = field(default_factory=SemanticCandidateCache)
    package_cache: PackageCostCache = field(default_factory=PackageCostCache)
    basket_cache: BasketResultCache = field(default_factory=BasketResultCache)
    menu_search_cache: MenuSearchResultCache = field(default_factory=MenuSearchResultCache)
    effective_menu_search_cache: MenuSearchResultCache = field(
        default_factory=MenuSearchResultCache
    )
    pricing_projection_cache: PricingProjectionCache = field(
        default_factory=PricingProjectionCache
    )
    product_search_cache: MenuSearchResultCache = field(default_factory=MenuSearchResultCache)
    product_search_index: Any = field(init=False, repr=False)
    _context_oldest_observed_at: tuple[tuple[str, datetime], ...] = field(
        init=False,
        repr=False,
    )
    # The campaigns of each shop without a base range; {shop: products}.
    _shop_campaigns: Mapping[str, Sequence[Product]] = field(init=False, repr=False)
    _base_context_ids: frozenset[str] = field(init=False, repr=False)
    _campaign_days: OrderedDict[date, frozenset[str]] = field(default_factory=OrderedDict, init=False, repr=False, compare=False)
    _campaign_days_lock: Any = field(default_factory=RLock, init=False, repr=False, compare=False)
    _online_stand_ins: Any = field(default=None, init=False, repr=False, compare=False)
    _store_companions: Any = field(default=None, init=False, repr=False, compare=False)
    _position_of: Any = field(default=None, init=False, repr=False, compare=False)
    _product_keys: Any = field(default=None, init=False, repr=False, compare=False)
    # Set when the list is read from its file (price_list_on_disk): what was worked out for it before.
    ahead: Any = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Freeze per-context freshness once; health checks stay O(contexts)."""

        from app.services.product_search import ProductSearchIndex

        object.__setattr__(self, "product_search_index", ProductSearchIndex(self))

        store_ids = {store.store_id for store in self.stores}
        campaigns, base_ids, observed = context_observations(self.universe.products)
        self._set_observations(store_ids, campaigns, base_ids, observed)

    def _set_observations(self, store_ids, campaigns, base_ids, observed) -> None:
        by_shop: dict[str, list[Product]] = {}
        for product in campaigns:
            if product.store_id not in base_ids:
                by_shop.setdefault(product.store_id, []).append(product)
        object.__setattr__(self, "_shop_campaigns", {shop: tuple(rows) for shop, rows in by_shop.items()})
        object.__setattr__(self, "_base_context_ids", base_ids)
        object.__setattr__(
            self,
            "_context_oldest_observed_at",
            tuple(
                (store_id, observed.get(store_id, UNKNOWN_OBSERVATION))
                for store_id in sorted(store_ids)
            ),
        )

    @classmethod
    def outline(
        cls, artifact: PreparedPriceUniverseArtifact, *, campaigns, base_ids, observed
    ) -> PreparedPriceUniverse:
        """Everything about a list except its products and product search.

        A build or check that reads one shop at a time ends here: status,
        freshness, stores and the economic pool answer as for a loaded list.
        Never activated: it has nothing to plan with.
        """
        prepared = object.__new__(cls)
        prepared.__setstate__({
            "universe": artifact.universe,
            "stores": artifact.stores,
            "economic_pool": artifact.economic_pool(),
            "source_name": artifact.source_name,
            "source_diagnostics": (),
            "oldest_observed_at": artifact.oldest_observed_at.astimezone(UTC),
            "product_search_index": None,
            "_context_oldest_observed_at": (),
            "_shop_campaigns": {},
            "_base_context_ids": frozenset(),
        })
        prepared._set_observations(
            {store.store_id for store in artifact.stores}, campaigns, base_ids, observed)
        return prepared

    # A binary snapshot (price_universe_snapshot) holds the validated data and
    # the finished indexes; caches and locks start empty on load, as after a
    # JSON load, and register themselves with the planner processes again.
    _SNAPSHOT_FIELDS = ("universe", "stores", "economic_pool", "source_name", "source_diagnostics",
                        "oldest_observed_at", "product_search_index", "_context_oldest_observed_at",
                        "_shop_campaigns", "_base_context_ids")

    def __getstate__(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in self._SNAPSHOT_FIELDS}

    def __setstate__(self, state: dict[str, Any]) -> None:
        for name in self._SNAPSHOT_FIELDS:
            object.__setattr__(self, name, state[name])
        for item in dataclass_fields(self):
            if item.name in self._SNAPSHOT_FIELDS:
                continue
            if item.default_factory is not MISSING:
                object.__setattr__(self, item.name, item.default_factory())
            elif item.default is not MISSING:
                object.__setattr__(self, item.name, item.default)
        if self.product_search_index is not None:
            self.product_search_index.belong_to(self)

    def forget_answers(self) -> None:
        """Empty the caches of answers; whoever is using them now keeps them until done."""
        for item in dataclass_fields(self):
            if item.name.endswith("_cache") and item.default_factory is not MISSING:
                object.__setattr__(self, item.name, item.default_factory())

    @property
    def oldest_base_observed_at(self) -> datetime | None:
        """The oldest ordinary price; None without one of known age."""
        ages = [seen for store_id, seen in self._context_oldest_observed_at
                if store_id in self._base_context_ids and seen != UNKNOWN_OBSERVATION]
        return min(ages, default=None)

    def _active_campaign_contexts(self, on_date: date) -> frozenset[str]:
        """Pure existential campaign evidence for this immutable price artifact.

        Read dependencies are the prepared product/offer/provenance values and
        the Stockholm purchase DAY. No prices, age, membership, facts, pantry,
        owner or menu approvals are cached. New artifacts own new caches; even
        negative results expire at the next day without a new snapshot ID.
        Keep two days for bounded clock-boundary overlap and single-flight the
        scan. Finishing a retired object's scan only updates that old object.
        """
        with self._campaign_days_lock:
            cached = self._campaign_days.get(on_date)
            if cached is not None:
                self._campaign_days.move_to_end(on_date)
                return cached
            result = frozenset(
                shop for shop, products in self._shop_campaigns.items()
                if any(is_remembered_price(p) or has_active_campaign(p, on_date) for p in products))
            self._campaign_days[on_date] = result
            if len(self._campaign_days) > 2:
                self._campaign_days.popitem(last=False)
            return result

    def _context_partition(
        self,
        *,
        now: datetime,
        stale_age_hours: float,
    ) -> tuple[tuple[str, ...], tuple[str, ...], dict[str, float]]:
        if stale_age_hours <= 0:
            raise ValueError("stale_age_hours must be positive")
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("freshness evaluation time must be timezone-aware")
        evaluated_at = now.astimezone(UTC)
        ages = {
            context_id: max(
                0.0,
                (evaluated_at - observed_at).total_seconds() / 3600,
            )
            for context_id, observed_at in self._context_oldest_observed_at
        }
        valid_observations = {
            context_id for context_id, observed_at in self._context_oldest_observed_at
            if observed_at != datetime.min.replace(tzinfo=UTC)
            and observed_at <= evaluated_at + timedelta(hours=1)
        }
        campaign_contexts = self._active_campaign_contexts(now.astimezone(STOCKHOLM).date())
        usable = tuple(
            context_id
            for context_id in sorted(ages)
            if context_id in valid_observations
            and (context_id in self._base_context_ids or context_id in campaign_contexts)
        )
        stale = tuple(
            context_id
            for context_id in sorted(ages)
            if context_id not in usable
        )
        return usable, stale, ages

    @staticmethod
    def _filter_candidates(
        rows: Mapping[str, Sequence[ProductCandidate]],
        usable_context_ids: frozenset[str],
        now: datetime | None = None,
    ) -> dict[str, list[ProductCandidate]]:
        return {
            canonical: selected
            for canonical, candidates in rows.items()
            if (
                selected := [
                    candidate
                    for candidate in candidates
                    if candidate.store_id in usable_context_ids
                    and (not is_campaign_only(candidate) or has_active_campaign(
                        candidate, (now or datetime.now(UTC)).astimezone(STOCKHOLM).date()))
                ]
            )
        }

    @staticmethod
    def _freshness_cache_identity(
        usable_context_ids: tuple[str, ...],
        excluded_stale_context_ids: tuple[str, ...],
    ) -> str:
        payload = json.dumps(
            {
                "usable": usable_context_ids,
                "excluded_stale": excluded_stale_context_ids,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    def request_freshness_identity(
        self,
        *,
        now: datetime | None = None,
        stale_age_hours: float = 48.0,
    ) -> str:
        """Return the cheap cache/admission identity without cloning the pool."""

        usable, stale, _ages = self._context_partition(
            now=now or datetime.now(tz=UTC),
            stale_age_hours=stale_age_hours,
        )
        identity = self._freshness_cache_identity(usable, stale)
        # Prices and items learned from receipts (receipt_prices.py) change plans at once.
        from app.services.receipt_prices import version as receipt_version

        learned = receipt_version()
        if learned:
            identity += f":receipts-{learned}"
        # Catalog products also carry promotions. A new retail day must never
        # reuse yesterday's discounted menu merely because contexts are equal.
        return identity + ":" + (now or datetime.now(UTC)).astimezone(STOCKHOLM).date().isoformat()

    def online_stand_ins(self) -> dict[str, frozenset[str]]:
        """Online shops whose whole range a physical store carries.

        Owner decision 2026-11-17: Stora Coop has the same range as Coop
        Online Syd in Skåne and is priced from it (``owner_assigned_base_price``).
        Wherever such a store exists the online shop is never shown or chosen;
        a selection of it means its stand-ins.
        """
        cached = self._online_stand_ins
        if cached is not None:
            return cached
        online: dict[str, set[str]] = {}
        for store in self.stores:
            if str(store.price_context_type or "").casefold() == "online_fulfillment":
                for key in {store.source_store_id,
                            getattr(store.source_provenance, "provider_store_id", None)} - {None}:
                    online.setdefault(key, set()).add(store.store_id)
        stand_ins: dict[str, set[str]] = {}
        for store in self.stores:
            provenance = store.source_provenance
            if provenance is None or provenance.source_role != "owner_assigned_base_price":
                continue
            matches = online.get(provenance.provider_store_id, set())
            if len(matches) == 1:
                stand_ins.setdefault(next(iter(matches)), set()).add(store.store_id)
        result = {key: frozenset(value) for key, value in stand_ins.items()}
        object.__setattr__(self, "_online_stand_ins", result)
        return result

    def store_companions(self) -> dict[str, frozenset[str]]:
        """Price contexts of one shop shown as one store.

        Hemköp publishes its catalogue (online store prices) and the shop's own
        campaigns as two contexts with the same address. The one with most
        products represents the shop; choosing it includes the others.
        """
        if self._store_companions is not None:
            return self._store_companions
        counts: dict[str, int] = {}
        for product in self.universe.products:
            counts[product.store_id] = counts.get(product.store_id, 0) + 1
        groups: dict[tuple[str, str], list[Store]] = {}
        for store in self.stores:
            address = " ".join(str(store.address or "").casefold().split())
            if address and str(store.price_context_type or "").casefold() != "online_fulfillment":
                groups.setdefault((store.chain, address), []).append(store)
        result = {}
        for members in groups.values():
            # Same chain, name and address, priced as different kinds of context.
            if (len(members) > 1 and len({m.name.casefold() for m in members}) == 1
                    and len({str(m.price_context_type or "").casefold() for m in members}) == len(members)):
                lead = max(members, key=lambda m: (counts.get(m.store_id, 0), m.store_id))
                result[lead.store_id] = frozenset(m.store_id for m in members) - {lead.store_id}
        object.__setattr__(self, "_store_companions", result)
        return result

    def campaign_only_products(self, context_id: str) -> tuple[Product, ...]:
        """The shop's products with a campaign and no ordinary price."""
        if self.ahead is None:
            return tuple(p for p in self.universe.products_for_context(context_id) if is_campaign_only(p))
        # A list on disk knows which they are, so the shop's whole range is not read.
        return tuple(self.universe.products[n] for n in self.universe.indexes.positions("context", context_id)
                     if n in self.ahead.campaign_only)

    @property
    def position_of(self) -> Mapping[tuple[str, str], int]:
        """{(shop, product id): position}, the same for every plan."""
        if self._position_of is None:
            object.__setattr__(self, "_position_of", {
                (p.store_id, p.product_id): n for n, p in enumerate(self.universe.products)})
        return self._position_of

    @property
    def product_keys(self) -> Mapping[int, str]:
        """{position: the search index's key of the product}"""
        if self._product_keys is None:
            object.__setattr__(self, "_product_keys", {
                n: key for key, positions in self.product_search_index.groups.items() for n in positions})
        return self._product_keys

    def _usable_pool(self, allowed: frozenset[str], evaluated_at: datetime):
        """(the pool with candidates from the allowed shops, the view's ``positions``)"""
        kinds = ("candidates_by_name", "semantic_candidates_by_name", "matched_candidates_by_name",
                 "projection_shortlist_support_by_name")
        maps = {kind: self._filter_candidates(getattr(self.economic_pool, kind), allowed, evaluated_at) for kind in kinds}
        retained = set().union(*(rows.keys() for rows in maps.values()))

        def positions(kind, food):
            found = (self.position_of.get((c.store_id, c.product_id)) for c in maps[kind].get(food, ()))
            return [n for n in found if n is not None]

        return self.economic_pool.model_copy(update={
            **maps, "ingredients": [s for s in self.economic_pool.ingredients if s.canonical in retained]}), positions

    def request_view(
        self,
        *,
        now: datetime | None = None,
        stale_age_hours: float = 48.0,
        allowed_context_ids: tuple[str, ...] = (),
    ) -> RequestPriceUniverseView:
        """Retain qualified base prices; exclude unavailable campaign contexts."""

        evaluated_at = now or datetime.now(tz=UTC)
        usable, stale, _ages = self._context_partition(
            now=evaluated_at,
            stale_age_hours=stale_age_hours,
        )
        allowed = frozenset(usable)
        # An online shop with a usable physical stand-in is replaced by it.
        stand_ins = {online: ids & allowed for online, ids in self.online_stand_ins().items() if ids & allowed}
        if allowed_context_ids:
            selected = set(allowed_context_ids)
            for online in selected & stand_ins.keys():
                selected |= stand_ins[online]
            for lead, others in self.store_companions().items():
                if lead in selected or selected & others:
                    selected |= {lead} | (others & allowed)
            if selected - allowed:
                raise ValueError("Valda inköpsställen saknas eller har för gamla priser i vald kommun.")
            allowed = frozenset(selected)
        allowed -= stand_ins.keys()
        usable = tuple(identity for identity in usable if identity in allowed)
        read_ahead = self.ahead.usable_pool if self.ahead is not None else self._usable_pool
        pool, positions = read_ahead(allowed, evaluated_at)
        return RequestPriceUniverseView(
            stores=tuple(store for store in self.stores if store.store_id in allowed),
            economic_pool=pool,
            usable_context_ids=usable,
            excluded_stale_context_ids=stale,
            cache_identity=self.request_freshness_identity(now=evaluated_at, stale_age_hours=stale_age_hours)
                + (":selection:" + hashlib.sha256(json.dumps(sorted(allowed)).encode()).hexdigest() if allowed_context_ids else ""),
            positions=positions,
        )

    def to_artifact(self) -> PreparedPriceUniverseArtifact:
        """Freeze the exact post-semantic pool for fast process restarts."""

        return PreparedPriceUniverseArtifact(
            universe=self.universe,
            stores=self.stores,
            ingredients=tuple(self.economic_pool.ingredients),
            canonical_candidates=tuple(
                CanonicalCandidateArtifact(
                    canonical=canonical,
                    candidates=tuple(self.economic_pool.candidates_by_name[canonical]),
                )
                for canonical in sorted(self.economic_pool.candidates_by_name)
            ),
            semantic_canonical_candidates=tuple(
                CanonicalCandidateArtifact(
                    canonical=canonical,
                    candidates=tuple(self.economic_pool.semantic_candidates_by_name[canonical]),
                )
                for canonical in sorted(self.economic_pool.semantic_candidates_by_name)
            ),
            matched_canonical_candidates=tuple(
                CanonicalCandidateArtifact(
                    canonical=canonical,
                    candidates=tuple(self.economic_pool.matched_candidates_by_name[canonical]),
                )
                for canonical in sorted(self.economic_pool.matched_candidates_by_name)
            ),
            search_queries_executed=self.economic_pool.search_queries_executed,
            products_considered=self.economic_pool.products_considered,
            source_name=self.source_name,
            oldest_observed_at=self.oldest_observed_at,
        )

    def to_json(self, *, indent: int | None = None) -> str:
        return self.to_artifact().model_dump_json(indent=indent)

    def status(
        self,
        *,
        now: datetime | None = None,
        warning_age_hours: float = 36.0,
        stale_age_hours: float = 48.0,
        cache_state: str | None = None,
    ) -> PriceUniverseDataStatus:
        if warning_age_hours <= 0 or stale_age_hours <= warning_age_hours:
            raise ValueError("freshness thresholds must be positive and ordered")
        evaluated_at = now or datetime.now(tz=UTC)
        if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
            raise ValueError("freshness evaluation time must be timezone-aware")
        age = max(
            0.0,
            (evaluated_at.astimezone(UTC) - self.oldest_observed_at).total_seconds() / 3600,
        )
        usable_contexts, stale_contexts, context_ages = self._context_partition(
            now=evaluated_at,
            stale_age_hours=stale_age_hours,
        )
        usable_ages = [context_ages[context_id] for context_id in usable_contexts
                       if context_id in self._base_context_ids]
        oldest_usable_age = max(usable_ages) if usable_ages else None
        if not usable_contexts:
            status = "stale"
        elif stale_contexts or (oldest_usable_age is not None and oldest_usable_age >= stale_age_hours):
            status = "degraded"
        elif oldest_usable_age is not None and oldest_usable_age >= warning_age_hours:
            status = "aging"
        else:
            status = "fresh"
        return PriceUniverseDataStatus(
            price_universe_id=self.universe.universe_id,
            built_at=self.universe.built_at,
            snapshot_ids=self.universe.key.snapshot_ids,
            product_count=self.universe.stats.post_pruning_products,
            canonical_index_count=self.universe.stats.canonical_index_count,
            oldest_price_age_hours=round(age, 3),
            oldest_usable_price_age_hours=(
                round(oldest_usable_age, 3)
                if oldest_usable_age is not None
                else None
            ),
            hours_until_oldest_usable_stale=None,
            retained_older_base_context_ids=tuple(
                context_id for context_id in usable_contexts
                if context_id in self._base_context_ids
                and context_ages[context_id] >= stale_age_hours
            ),
            usable_context_count=len(usable_contexts),
            excluded_stale_context_count=len(stale_contexts),
            excluded_stale_context_ids=stale_contexts,
            status=status,
            cache_state=cache_state,
        )


class LocalPriceUniverseProvider(GroceryPriceProvider):
    """Read-only provider facade over one immutable ``PriceUniverse``.

    It exists so the established ``EconomicIngredientSelector`` remains the
    sole owner of semantic, taxonomy, quantity and package gates.  Search only
    narrows the input surface; it never declares a product semantically valid.
    """

    source_name = "price-universe"

    def __init__(self, universe: PriceUniverse, stores: Sequence[Store]) -> None:
        # A shared universe exposes all contracts as evidence but its provider
        # projection is always public. UserPricingContext is applied later.
        super().__init__(use_member_prices=False)
        self.universe = universe
        self._stores = tuple(stores)
        self._stores_by_id = {store.store_id: store for store in stores}
        query_map: dict[str, list[tuple[str, tuple[str, ...]]]] = defaultdict(list)
        for entry in INGREDIENT_TAXONOMY:
            query_map[_search_text(entry.search_query)].append(
                (entry.canonical, tuple(entry.identity_terms))
            )
        self._query_map = {key: tuple(value) for key, value in query_map.items()}

    async def find_stores(self, postal_code: str) -> list[Store]:
        digits = "".join(character for character in postal_code if character.isdigit())
        if digits not in self.universe.key.postal_codes:
            return []
        return list(self._stores)

    async def search_products(self, query: str, store_ids: list[str]) -> list[Product]:
        allowed = tuple(sorted(set(store_ids) & self._stores_by_id.keys()))
        if not query.strip() or not allowed:
            return []
        definitions = self._query_map.get(_search_text(query), ((query, (query,)),))
        selected: dict[tuple[str, str, str], Product] = {}
        for canonical, lexical_terms in definitions:
            for product in self.universe.semantic_prefilter(
                canonical,
                allowed_context_ids=allowed,
                lexical_terms=lexical_terms,
            ):
                provenance = product.source_provenance
                key = (
                    product.store_id,
                    product.gtin or product.product_id,
                    provenance.source_provider if provenance is not None else "",
                )
                selected.setdefault(key, product)
        rows = tuple(
            sorted(
                selected.values(),
                key=lambda row: (
                    row.store_id,
                    row.name.casefold(),
                    row.product_id,
                ),
            )
        )
        increment_performance_counter("price_universe_prefilter_products", len(rows))
        return list(rows)

    async def get_store_products(self, store_id: str) -> list[Product]:
        if store_id not in self._stores_by_id:
            return []
        return list(self.universe.products_for_context(store_id))

    async def get_offers(self, store_id: str) -> list[Product]:
        return [
            product
            for product in await self.get_store_products(store_id)
            if product.active_offers()
        ]


class PreparedPriceUniverseManager:
    """Process-local active prepared universes with build-before-swap semantics."""

    def __init__(
        self,
        *,
        build_config: PriceUniverseBuildConfig | None = None,
        max_load_concurrency: int = 4,
    ) -> None:
        if max_load_concurrency < 1:
            raise ValueError("max_load_concurrency must be at least one")
        self.builder = PriceUniverseBuilder(build_config)
        self.max_load_concurrency = max_load_concurrency
        self._lock = RLock()
        self._active: dict[str, PreparedPriceUniverse] = {}
        self._build_locks: dict[str, asyncio.Lock] = {}
        self.loaded_snapshots: set[Path] = set()
        self.artifacts: dict[str, Path] = {}  # {scope: the published file its list was read from}
        self.waiting: dict[str, Path] = {}  # {scope: a published file that is not read before its list lies on disk}

    def get_active(self, scope_id: str) -> PreparedPriceUniverse | None:
        with self._lock:
            return self._active.get(scope_id)

    def active_universes(self) -> tuple[PreparedPriceUniverse, ...]:
        with self._lock:
            return tuple(self._active.values())

    def get_for_request(
        self,
        postal_code: str,
        memberships: Mapping[str, bool],
    ) -> PreparedPriceUniverse | None:
        """Return the one shared artifact for a postal scope.

        The memberships argument remains for API compatibility only.
        Eligibility never selects or rebuilds an artifact; it is evaluated on
        the immutable contract set at request time.
        """

        digits = "".join(character for character in postal_code if character.isdigit())
        with self._lock:
            postal_matches = [
                prepared
                for prepared in self._active.values()
                if digits in prepared.universe.key.postal_codes
            ]
        if len(postal_matches) > 1:
            raise RuntimeError("multiple active price universes match the request")
        return postal_matches[0] if postal_matches else None

    def activate(self, prepared: PreparedPriceUniverse) -> PreparedPriceUniverse | None:
        """Swap one already validated object under a short critical section."""

        scope = prepared.universe.key.scope_id
        with self._lock:
            previous = self._active.get(scope)
            self._active[scope] = prepared
        if previous is not None and previous is not prepared:
            # Process caches drop the replaced universe now (universe_retirement).
            from app.services.universe_retirement import retire
            retire(previous)
        return previous

    def load_and_activate(self, payload: str | bytes) -> PreparedPriceUniverse:
        """Validate a closed local artifact fully before an atomic swap."""

        with performance_span("load_serialized_price_universe"):
            with performance_span("price_universe_parse_and_validate"):
                artifact = PreparedPriceUniverseArtifact.model_validate_json(payload)
            prepared = self._restore_and_activate(artifact)
        return prepared

    def _restore_and_activate(self, artifact: PreparedPriceUniverseArtifact) -> PreparedPriceUniverse:
        # Validation and index construction have different temporary graphs.
        # Keep every live old reader and the validated candidate, reclaiming
        # only unreachable objects before allocating the next phase.
        release_idle_memory()
        with performance_span("price_universe_restore_indexes"):
            prepared = artifact.restore()
        del artifact
        release_idle_memory()
        with performance_span("price_universe_atomic_activation"):
            self.activate(prepared)
        increment_performance_counter("price_universe_serialized_loads")
        return prepared

    def load_file_and_activate(self, path: Path, *, whole: bool = False) -> PreparedPriceUniverse:
        """The published list. Read from its file on disk (lists_on_disk) when there is one;
        ``whole`` always reads all of it into memory."""
        # The site answers while a new list is read, and the list stays: no
        # collection looks through it, now or during the first plan. The list
        # it replaces is still in use here; it is freed when the app swaps them.
        from app.services import lists_on_disk
        from app.services.planner_memory import building_what_stays
        resolved = path.resolve(strict=True)
        prepared = None if whole else lists_on_disk.open_saved(resolved)
        if prepared is not None:
            with performance_span("price_universe_atomic_activation"):
                self.activate(prepared)
            increment_performance_counter("price_universe_disk_loads")
        else:
            with building_what_stays():
                prepared = self._load_file_and_activate(resolved, keep_snapshot=not whole)
        self.artifacts[prepared.universe.key.scope_id] = resolved
        return prepared

    def _load_file_and_activate(self, resolved: Path, *, keep_snapshot: bool) -> PreparedPriceUniverse:
        snapshot = self._snapshot_for(resolved)
        if snapshot is not None:
            from app.services import price_universe_snapshot

            with performance_span("load_price_universe_snapshot"):
                prepared = price_universe_snapshot.read(snapshot[0], source_sha256=snapshot[1])
            if prepared is not None:
                self.loaded_snapshots.add(snapshot[0])
                with performance_span("price_universe_atomic_activation"):
                    self.activate(prepared)
                increment_performance_counter("price_universe_snapshot_loads")
                return prepared

        def read_artifact():
            with performance_span("price_universe_parse_and_validate"):
                return PreparedPriceUniverseArtifact.from_file(resolved)

        # The parser frame and its complete JSON bytes end before indexes
        # are restored; only validated domain values cross that boundary.
        with performance_span("load_serialized_price_universe"):
            prepared = self._restore_and_activate(read_artifact())
        if snapshot is not None and keep_snapshot:
            from app.services import price_universe_snapshot

            try:
                with performance_span("write_price_universe_snapshot"):
                    price_universe_snapshot.write(prepared, snapshot[0], source_sha256=snapshot[1])
                self.loaded_snapshots.add(snapshot[0])
            except (OSError, pickle.PicklingError, TypeError, AttributeError) as exc:
                # Only the next start's speed depends on it.
                logger.warning("prepared_snapshot_not_written error_type=%s", type(exc).__name__)
        return prepared

    @staticmethod
    def _snapshot_for(artifact: Path) -> tuple[Path, str] | None:
        """Where this artifact's snapshot belongs (None: snapshots off)."""
        from app.services import price_universe_snapshot

        root = price_universe_snapshot.snapshot_root()
        if root is None:
            return None
        stem = artifact.stem
        if len(stem) == 64 and all(c in "0123456789abcdef" for c in stem):
            source = stem  # content-addressed: the name is the verified SHA-256
        else:
            with artifact.open("rb") as file:
                source = hashlib.file_digest(file, "sha256").hexdigest()
        return price_universe_snapshot.snapshot_path(root, source), source

    @staticmethod
    def write_artifact(prepared: PreparedPriceUniverse, path: Path) -> None:
        """Atomically persist a credential-free local restart cache."""

        destination = path.resolve()
        atomic_write_bytes(
            destination,
            # Produce native JSON bytes without a second full Unicode copy.
            # No caller local retains them during scratch-file validation.
            TypeAdapter(PreparedPriceUniverseArtifact).dump_json(prepared.to_artifact()),
            reserve_bytes=64 * 1024 * 1024,
            validator=PreparedPriceUniverseArtifact.from_file,
        )

    @staticmethod
    def write_unread_artifact(prepared: PreparedPriceUniverse, path: Path) -> None:
        """Like ``write_artifact``, for a caller that reads the file back itself.

        The price build does so once ``prepared`` is out of memory, before the
        file gets its real name; both at once filled the server's memory.
        """

        atomic_write_bytes(
            path.resolve(),
            TypeAdapter(PreparedPriceUniverseArtifact).dump_json(prepared.to_artifact()),
            reserve_bytes=64 * 1024 * 1024,
        )

    @staticmethod
    async def _precompute_canonical_matches(
        provider: GroceryPriceProvider,
        stores: Sequence[Store],
        selector: EconomicIngredientSelector,
    ) -> tuple[dict[str, list[ProductCandidate]], int]:
        """Build exact matcher outputs for stable non-menu basket queries.

        The economic selector already owns the authoritative menu pool.  This
        companion cache preserves the broader, pre-taxonomy ProductMatcher
        result needed by arbitrary quantity baskets and golden equivalence.
        Test selectors without a matcher deliberately skip this optional
        production precomputation.
        """

        matcher = getattr(selector, "matcher", None)
        if matcher is None:
            return {}, 0
        store_ids = [store.store_id for store in stores]
        from app.services.ordered_searches import ordered_searches

        searches = ordered_searches(
            PRECOMPUTED_CANONICAL_REQUIREMENTS,
            lambda requirement: provider.search_products(requirement.canonical_name, store_ids),
            concurrency=max(1, int(getattr(selector, "concurrency", 1))),
        )
        matched: dict[str, list[ProductCandidate]] = {}
        products_considered = 0
        # One result at a time: all of them together filled the server's memory.
        for _ in PRECOMPUTED_CANONICAL_REQUIREMENTS:
            with performance_span("precompute_canonical_search"):
                requirement, products = await anext(searches)
            products_considered += len(products)
            with performance_span("precompute_canonical_matching"):
                matched[requirement.canonical_name] = matcher.match(
                    requirement,
                    products,
                    store_ids=store_ids,
                )
            del products
        await searches.aclose()  # it still refers to the last result
        increment_performance_counter(
            "precomputed_canonical_queries",
            len(PRECOMPUTED_CANONICAL_REQUIREMENTS),
        )
        increment_performance_counter(
            "precomputed_canonical_products",
            products_considered,
        )
        increment_performance_counter(
            "precomputed_canonical_candidates",
            sum(len(rows) for rows in matched.values()),
        )
        return matched, products_considered

    async def build_and_activate(
        self,
        *,
        city: str,
        postal_codes: Sequence[str],
        provider: GroceryPriceProvider,
        memberships: Mapping[str, bool],
        selector: EconomicIngredientSelector,
        built_at: datetime | None = None,
        source_strategy_version: str = SOURCE_STRATEGY_VERSION,
    ) -> PreparedPriceUniverse:
        """Materialise, validate and prepare a universe outside meal requests."""

        normalized_city = " ".join(city.casefold().split())
        if not normalized_city:
            raise ValueError("city is required")
        normalized_postals = tuple(
            sorted(
                {
                    "".join(character for character in code if character.isdigit())
                    for code in postal_codes
                }
            )
        )
        if not normalized_postals or any(len(code) != 5 for code in normalized_postals):
            raise ValueError("at least one five-digit postal code is required")
        scope = f"city:{normalized_city}"
        with self._lock:
            build_lock = self._build_locks.setdefault(scope, asyncio.Lock())
        async with build_lock:
            with performance_span("load_promoted_snapshots"):
                stores = await provider.find_stores(normalized_postals[0])
                stores = sorted(
                    {store.store_id: store for store in stores}.values(),
                    key=lambda store: store.store_id,
                )
                if not stores:
                    raise ValueError("provider returned no eligible price contexts")
            store_snapshots = {
                provenance.source_snapshot_id
                for store in stores
                if (provenance := store.source_provenance) is not None
            }
            if not store_snapshots or any(store.source_provenance is None for store in stores):
                raise ValueError("active contexts lack snapshot provenance")
            # Retained as an all-false compatibility vector in the schema.
            # Shared artifacts are never profiled by a user's memberships.
            membership_vector = normalized_memberships({})
            preliminary_key = PriceUniverseKey.create(
                city=normalized_city,
                postal_codes=normalized_postals,
                snapshot_ids=store_snapshots,
                memberships=membership_vector,
                source_strategy_version=source_strategy_version,
                normalizer_version=NORMALIZER_VERSION,
                taxonomy_version=TAXONOMY_VERSION,
            )
            current = self.get_active(scope)
            if current is not None and current.universe.universe_id == preliminary_key.universe_id:
                increment_performance_counter("price_universe_cache_hits")
                increment_performance_counter("cache_hits")
                return current
            # This is intentionally the established, unpruned selector path.
            # The canonical index is a safe accelerator surface, but a frozen
            # Lund equivalence probe showed that source rows without structured
            # canonical metadata still contribute valid products.  Precompute
            # the authoritative pool once during refresh instead of accepting
            # an unmeasured top-K approximation in a user request.
            pool_started = perf_counter()
            with performance_span("precompute_economic_ingredient_pool"):
                pool = await selector.select(provider, stores)
            if not pool.ingredients or not pool.candidates_by_name:
                raise ValueError("prepared universe produced no verified economic pool")
            exact_matches, exact_products_considered = await self._precompute_canonical_matches(
                provider, stores, selector
            )
            if exact_matches:
                pool = pool.model_copy(
                    update={
                        "matched_candidates_by_name": {
                            **pool.matched_candidates_by_name,
                            **exact_matches,
                        },
                        "search_queries_executed": (
                            pool.search_queries_executed + len(exact_matches)
                        ),
                        "products_considered": (
                            pool.products_considered + exact_products_considered
                        ),
                    }
                )
            with performance_span("load_promoted_products"):
                semaphore = asyncio.Semaphore(self.max_load_concurrency)
                parts = SharedParts()

                async def load(store: Store) -> list[Product]:
                    async with semaphore:
                        rows = await provider.get_store_products(store.store_id)
                    return [parts.adopt(row) for row in rows if row.store_id == store.store_id]

                product_groups = await asyncio.gather(*(load(store) for store in stores))
            products = [product for group in product_groups for product in group]
            if not products:
                raise ValueError("provider returned no products for the active contexts")
            snapshots = {
                provenance.source_snapshot_id
                for row in (*stores, *products)
                if (provenance := row.source_provenance) is not None
            }
            if not snapshots:
                raise ValueError("active contexts lack snapshot provenance")
            key = PriceUniverseKey.create(
                city=normalized_city,
                postal_codes=normalized_postals,
                snapshot_ids=snapshots,
                memberships=membership_vector,
                source_strategy_version=source_strategy_version,
                normalizer_version=NORMALIZER_VERSION,
                taxonomy_version=TAXONOMY_VERSION,
            )
            current = self.get_active(scope)
            if current is not None and current.universe.universe_id == key.universe_id:
                increment_performance_counter("price_universe_cache_hits")
                increment_performance_counter("cache_hits")
                return current
            increment_performance_counter("price_universe_cache_misses")
            increment_performance_counter("cache_misses")
            universe = await asyncio.to_thread(
                self.builder.build,
                key,
                products,
                built_at=built_at,
            )
            increment_performance_counter(
                "price_universe_semantic_candidates",
                sum(len(rows) for rows in pool.candidates_by_name.values()),
            )
            observed = [
                provenance.source_observed_at.astimezone(UTC)
                for product in products
                if (provenance := product.source_provenance) is not None
            ]
            diagnostics = tuple(
                row.model_dump(mode="json")
                for row in getattr(provider, "diagnostics", ())
                if hasattr(row, "model_dump")
            )
            prepared = PreparedPriceUniverse(
                universe=universe,
                stores=tuple(stores),
                economic_pool=pool,
                source_name=str(getattr(provider, "source_name", "price-universe")),
                source_diagnostics=diagnostics,
                oldest_observed_at=min(observed),
            )
            increment_performance_counter("price_universe_builds")
            increment_performance_counter(
                "price_universe_pool_build_ms",
                round((perf_counter() - pool_started) * 1000),
            )
            self.activate(prepared)
            return prepared

    def status(self, scope_id: str) -> dict[str, Any]:
        prepared = self.get_active(scope_id)
        if prepared is None:
            return {
                "scope_id": scope_id,
                "active": False,
            }
        status = prepared.status()
        return {
            "scope_id": scope_id,
            "active": True,
            "universe_id": status.price_universe_id,
            "built_at": status.built_at,
            "snapshot_ids": status.snapshot_ids,
            "product_count": status.product_count,
            "raw_product_count": prepared.universe.stats.raw_products,
            "canonical_index_count": status.canonical_index_count,
            "oldest_price_age_hours": status.oldest_price_age_hours,
            "oldest_usable_price_age_hours": status.oldest_usable_price_age_hours,
            "hours_until_oldest_usable_stale": (
                status.hours_until_oldest_usable_stale
            ),
            "usable_context_count": status.usable_context_count,
            "excluded_stale_context_count": status.excluded_stale_context_count,
            "excluded_stale_context_ids": status.excluded_stale_context_ids,
            "retained_older_base_context_ids": status.retained_older_base_context_ids,
            "base_price_policy": status.base_price_policy,
            "freshness": status.status,
            "semantic_cache": prepared.semantic_cache.stats.model_dump(),
            "package_cache": prepared.package_cache.stats.model_dump(),
            "basket_cache": prepared.basket_cache.stats.model_dump(),
            "menu_search_cache": prepared.menu_search_cache.stats.model_dump(),
            "effective_menu_search_cache": (
                prepared.effective_menu_search_cache.stats.model_dump()
            ),
            "pricing_projection_cache": (
                prepared.pricing_projection_cache.stats.model_dump()
            ),
        }


GLOBAL_PREPARED_PRICE_UNIVERSES = PreparedPriceUniverseManager()


__all__ = [
    "BASKET_OPTIMIZER_VERSION",
    "GLOBAL_PREPARED_PRICE_UNIVERSES",
    "MATCHER_VERSION",
    "MENU_SEARCH_VERSION",
    "NORMALIZER_VERSION",
    "PACKAGE_CALCULATOR_VERSION",
    "PRECOMPUTED_CANONICAL_REQUIREMENTS",
    "SOURCE_STRATEGY_VERSION",
    "TAXONOMY_VERSION",
    "CanonicalCandidateArtifact",
    "LocalPriceUniverseProvider",
    "MenuSearchResultCache",
    "PreparedPriceUniverse",
    "PreparedPriceUniverseArtifact",
    "PreparedPriceUniverseManager",
    "PriceUniverseDataStatus",
    "PricingProjectionCache",
    "RequestPriceUniverseView",
    "menu_search_cache_key",
    "normalized_memberships",
]
