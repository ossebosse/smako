"""Build a closed production PriceUniverse from refreshed local data.

This module is deliberately an admin/refresh boundary.  It reads one explicit
SQLite database through an immutable, query-only connection, serves that data
to :class:`OwnGroceryPriceProvider` through an in-process ASGI transport, and
optionally combines it with an already-sanitized frozen external cache.  No
socket access is permitted while the universe is materialised.

The resulting file is a *candidate* artifact.  This service never calls
``PreparedUniverseArtifactStore`` and therefore never changes the active
production manifest; validation and activation belong to the caller.
"""

from __future__ import annotations

import json
import logging
import re
import socket
import sqlite3
import zlib
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

import httpx
from app.config import Settings
from app.models import Product, Store
from app.providers import FederatedGroceryPriceProvider, ProviderBinding
from app.providers.base import GroceryPriceProvider
from app.providers.exact_identity_bridge import load_exact_identity_bridge
from app.providers.own import OwnGroceryPriceProvider
from app.services.meal_plan_optimizer import MealPlanService
from app.services.performance_trace import activate_performance_trace
from app.services.planner_memory import release_idle_memory
from app.services.price_universe_runtime import (
    PreparedPriceUniverseArtifact,
)
from fastapi import FastAPI
from pydantic import TypeAdapter
from sqlalchemy.pool import NullPool

from grocery_data.app.api.catalog import router as catalog_router
from grocery_data.app.api.common import OLDEST_PRICE_IN_UNCHANGING_DATABASE
from grocery_data.app.api.registry import router as registry_router
from grocery_data.app.domain import Chain, CoverageLevel, is_complete_catalog_coverage
from grocery_data.app.domain.source_strategy import (
    CHAIN_SOURCE_STRATEGIES,
    OWN_CATALOG,
    PRIMAT_CATALOG,
    SourceProvider,
    source_strategy_for,
)
from grocery_data.app.storage import create_database_engine, create_session_factory

from .primat_frozen_cache_collect import load_eligible_primat_contexts
from .primat_phase_c_export import FrozenExternalCacheBundle

LOGGER = logging.getLogger(__name__)
_PRODUCT_ROWS = TypeAdapter(tuple[Product, ...])

_FORBIDDEN_CACHE_KEY = re.compile(
    r"(?:authorization|cookie|set[_-]?cookie|api[_-]?key|access[_-]?token|"
    r"refresh[_-]?token|client[_-]?secret|session|clearance)",
    flags=re.IGNORECASE,
)
class NetworkAccessBlockedError(RuntimeError):
    """A PriceUniverse build attempted to leave its local process."""


class _CountingASGITransport(httpx.AsyncBaseTransport):
    """Count internal API calls without changing the ordinary OWN adapter."""

    def __init__(self, application: FastAPI) -> None:
        self._inner = httpx.ASGITransport(app=application)
        self.requests = 0
        self.statuses: Counter[str] = Counter()
        self.methods: Counter[str] = Counter()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        self.methods[request.method] += 1
        response = await self._inner.handle_async_request(request)
        self.statuses[str(response.status_code)] += 1
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()

    def report(self) -> dict[str, object]:
        return {
            "requests": self.requests,
            "methods": dict(sorted(self.methods.items())),
            "statuses": dict(sorted(self.statuses.items())),
            "network_requests": 0,
        }


@dataclass(slots=True)
class _FrozenStoreRows:
    """One shop's validated rows, packed, and what its checks need to know.

    A full ICA shop has about 17,000 rows. As objects all of a city's shops
    take several GB; packed they take a few percent of that.
    """

    products: int = 0
    lineage: set[tuple[Chain, str | None]] = field(default_factory=set)
    newest: datetime | None = None
    _seen: set[str] = field(default_factory=set)
    _chunks: list[bytes] = field(default_factory=list)
    _packer: Any = field(default_factory=lambda: zlib.compressobj(1))

    def add(self, raw: str, product: Product) -> None:
        if product.product_id in self._seen:
            raise ValueError("external cache contains duplicate product identities")
        if product.chain is None:
            raise ValueError("external cache product chain does not match its store")
        provenance = product.source_provenance
        if (
            provenance is None
            or provenance.source_provider != "primat"
            or provenance.source_channel != "catalog"
        ):
            raise ValueError("external cache product lacks matching Primat catalog provenance")
        observed = _aware(provenance.source_observed_at, field="external product observation")
        self.newest = observed if self.newest is None else max(self.newest, observed)
        self.lineage.add((_chain(product.chain), provenance.source_snapshot_id))
        self._seen.add(product.product_id)
        self._chunks.append(self._packer.compress(
            (b"," if self.products else b"[") + raw.encode("utf8")))
        self.products += 1

    def close(self) -> None:
        self._chunks = [b"".join((*self._chunks, self._packer.compress(b"]"),
                                  self._packer.flush()))]
        self._packer = None
        self._seen = set()

    def read(self) -> tuple[Product, ...]:
        return _PRODUCT_ROWS.validate_json(zlib.decompress(self._chunks[0]))


class _FrozenExternalCacheProvider(GroceryPriceProvider):
    """Read-only provider over one validated credential-free cache."""

    source_name = "primat-frozen"
    search_ignores_query = True
    attribution_text = "Fryst credential-free licensierad kandidatyta"

    def __init__(
        self,
        stores: Sequence[Store],
        rows: Mapping[str, _FrozenStoreRows],
        *,
        postal_code: str,
    ) -> None:
        super().__init__(use_member_prices=False)
        self._postal_code = postal_code
        self._stores = tuple(stores)
        self._rows = dict(rows)
        self._calls: Counter[str] = Counter()

    def _products_of(self, store_ids: Iterable[str]) -> Iterator[Product]:
        """Fresh objects each time, a shop at a time in the file's order."""
        allowed = set(store_ids)
        for store_id, rows in self._rows.items():
            if store_id in allowed:
                yield from rows.read()

    async def find_stores(self, postal_code: str) -> list[Store]:
        self._calls["find_stores"] += 1
        return (
            [store.model_copy(deep=True) for store in self._stores]
            if _postal_code(postal_code) == self._postal_code
            else []
        )

    async def search_products(self, query: str, store_ids: list[str]) -> list[Product]:
        del query
        self._calls["search_products"] += 1
        # ProductMatcher remains the semantic authority.  Returning the closed
        # bounded cache prevents provider-query aliases from dropping valid
        # products during refresh-time materialisation.
        return list(self._products_of(store_ids))

    async def get_store_products(self, store_id: str) -> list[Product]:
        self._calls["get_store_products"] += 1
        return list(self._products_of((store_id,)))

    async def get_offers(self, store_id: str) -> list[Product]:
        self._calls["get_offers"] += 1
        return [
            product for product in self._products_of((store_id,)) if product.active_offers()
        ]

    def report(self) -> dict[str, object]:
        return {
            "stores": len(self._stores),
            "products": sum(rows.products for rows in self._rows.values()),
            "calls": dict(sorted(self._calls.items())),
            "network_requests": 0,
        }

    @property
    def identity_products(self) -> Iterator[Product]:
        """Build inputs for offline exact-identity indexing, read once in turn."""

        return self._products_of(self._rows)


def _postal_code(value: str) -> str:
    digits = "".join(character for character in value if character.isdigit())
    if len(digits) != 5:
        raise ValueError("postal_code must contain exactly five digits")
    return digits


def _city(value: str) -> str:
    normalized = " ".join(value.split())
    if not normalized:
        raise ValueError("city is required")
    return normalized


def _file_state(path: Path) -> tuple[object, ...]:
    """Return a cheap mutation guard for an immutable build input."""

    resolved = path.resolve(strict=True)
    stat = resolved.stat()
    sidecars: list[tuple[str, bool, int, int]] = []
    for suffix in ("-journal", "-shm", "-wal"):
        sidecar = resolved.with_name(resolved.name + suffix)
        if sidecar.exists():
            sidecar_stat = sidecar.stat()
            sidecars.append(
                (suffix, True, sidecar_stat.st_size, sidecar_stat.st_mtime_ns)
            )
        else:
            sidecars.append((suffix, False, 0, 0))
    return (
        stat.st_size,
        stat.st_mtime_ns,
        getattr(stat, "st_ino", 0),
        tuple(sidecars),
    )


def _database_columns(path: Path, table: str) -> frozenset[str]:
    connection = sqlite3.connect(
        f"file:{path.resolve(strict=True).as_posix()}?mode=ro&immutable=1",
        uri=True,
    )
    try:
        connection.execute("PRAGMA query_only=ON")
        return frozenset(str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})"))
    finally:
        connection.close()


def _read_only_engine(database: Path) -> tuple[Any, Any, bool]:
    """Create an immutable SQLite-backed session factory for the ASGI API."""

    resolved = database.resolve(strict=True)
    if not resolved.is_file():
        raise ValueError("database must be a regular SQLite file")
    columns = _database_columns(resolved, "stores")
    if not columns:
        raise ValueError("database lacks the stores table")
    compatibility_needed = not {
        "price_context_type",
        "physical_store_external_id",
    }.issubset(columns)

    def creator() -> sqlite3.Connection:
        connection = sqlite3.connect(
            f"file:{resolved.as_posix()}?mode=ro&immutable=1",
            uri=True,
            check_same_thread=False,
        )
        if compatibility_needed:
            connection.execute(
                """
                CREATE TEMP VIEW stores AS
                SELECT *,
                       NULL AS price_context_type,
                       NULL AS physical_store_external_id
                FROM main.stores
                """
            )
        connection.execute("PRAGMA query_only=ON")
        return connection

    engine = create_database_engine(
        "sqlite+pysqlite://",
        creator=creator,
        poolclass=NullPool,
    )
    sessions = create_session_factory(engine)
    sessions.configure(info={OLDEST_PRICE_IN_UNCHANGING_DATABASE: {}})  # opened with immutable=1
    return engine, sessions, compatibility_needed


def _read_only_app(session_factory: Any) -> FastAPI:
    application = FastAPI(
        title="Immutable production PriceUniverse source",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.state.session_factory = session_factory
    application.include_router(catalog_router)
    application.include_router(registry_router)
    return application


@contextmanager
def _network_disabled() -> Iterator[dict[str, int]]:
    """Deny DNS and socket connection attempts for the complete build phase."""

    attempts = {"count": 0}
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_create_connection = socket.create_connection
    original_getaddrinfo = socket.getaddrinfo

    def denied(*_args: object, **_kwargs: object) -> Any:
        attempts["count"] += 1
        raise NetworkAccessBlockedError("network disabled during PriceUniverse build")

    socket.socket.connect = denied  # type: ignore[method-assign]
    socket.socket.connect_ex = denied  # type: ignore[method-assign]
    socket.create_connection = denied  # type: ignore[assignment]
    socket.getaddrinfo = denied  # type: ignore[assignment]
    try:
        yield attempts
    finally:
        socket.socket.connect = original_connect  # type: ignore[method-assign]
        socket.socket.connect_ex = original_connect_ex  # type: ignore[method-assign]
        socket.create_connection = original_create_connection
        socket.getaddrinfo = original_getaddrinfo


def _assert_sanitized(value: object, *, path: str = "$") -> None:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            key_text = str(key)
            if _FORBIDDEN_CACHE_KEY.search(key_text):
                raise ValueError(f"external cache contains a forbidden field at {path}")
            _assert_sanitized(nested, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, nested in enumerate(value):
            _assert_sanitized(nested, path=f"{path}[{index}]")
    elif isinstance(value, str) and "bearer " in value.casefold():
        raise ValueError(f"external cache contains a credential-shaped value at {path}")


def _aware(value: datetime, *, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(UTC)


def _fresh(value: datetime, *, now: datetime, max_age_hours: float, field: str) -> None:
    observed = _aware(value, field=field)
    age = (now - observed).total_seconds() / 3600
    if age < -1:
        raise ValueError(f"{field} is in the future")


def _chain(value: str | None) -> Chain:
    try:
        return Chain(str(value or "").casefold().strip())
    except ValueError as exc:
        raise ValueError("external cache contains an unsupported chain") from exc


def _coverage(store: Store) -> CoverageLevel:
    provenance = store.source_provenance
    raw = store.coverage or store.tier or (provenance.coverage if provenance else None)
    try:
        coverage = CoverageLevel(str(raw or "").casefold())
    except ValueError as exc:
        raise ValueError("external cache store has invalid coverage") from exc
    if not is_complete_catalog_coverage(coverage):
        raise ValueError("external cache store is not basket-complete")
    return coverage


def _identity_values(store: Store) -> frozenset[str]:
    provenance = store.source_provenance
    return frozenset(
        str(value).strip()
        for value in (
            store.store_id,
            store.source_store_id,
            provenance.provider_store_id if provenance is not None else None,
        )
        if value is not None and str(value).strip()
    )


def _context_matches(store: Store, provider_context_id: str, provider_store_id: str) -> bool:
    identities = _identity_values(store)
    expected = {provider_context_id, provider_store_id}
    return any(
        expected_id == identity or expected_id.endswith(f":{identity}")
        for expected_id in expected
        for identity in identities
    )


def _read_external_cache(
    path: Path,
) -> tuple[FrozenExternalCacheBundle, dict[str, _FrozenStoreRows]]:
    """Validate every row of the file while holding one product at a time.

    Returns the envelope without products and the packed rows of each shop.
    """

    from grocery_data.app.services.json_document_reader import JsonDocumentReader

    rows: dict[str, _FrozenStoreRows] = {}

    def product(raw: str) -> None:
        _assert_sanitized(json.loads(raw), path="$.products")
        row = Product.model_validate_json(raw)
        rows.setdefault(row.store_id, _FrozenStoreRows()).add(raw, row)

    with path.resolve(strict=True).open("r", encoding="utf-8") as source:
        reader = JsonDocumentReader(source)
        payload = reader.object(
            {"products": lambda: reader.array(lambda: reader.value(product))})
        reader.finish()
    if not isinstance(payload, dict) or not isinstance(payload.get("products"), list):
        raise ValueError("external cache must contain stores and products")  # noqa: TRY004
    payload["products"] = ()
    _assert_sanitized(payload)
    for store_rows in rows.values():
        store_rows.close()
    return FrozenExternalCacheBundle.model_validate(payload), rows


def _load_external_cache(
    path: Path,
    *,
    database: Path,
    city: str,
    postal_code: str,
    max_age_hours: float,
    now: datetime,
    external_store_ids: Collection[str] | None = None,
) -> tuple[_FrozenExternalCacheProvider, frozenset[Chain]]:
    bundle, rows = _read_external_cache(path)
    if external_store_ids is not None:
        # The cache was closed for exactly this municipality (ica_catalogue_base.py), so its
        # shops are the scope. One that ICA no longer places here is left out.
        kept = tuple(s for s in bundle.stores if s.source_store_id in external_store_ids)
        if len(kept) != len(bundle.stores):
            LOGGER.warning("price_universe city=%s left out shops outside the municipality: %s", city,
                           ", ".join(sorted({s.store_id for s in bundle.stores} - {s.store_id for s in kept})))
            bundle = bundle.model_copy(update={"stores": kept})
            rows = {store.store_id: rows[store.store_id] for store in kept if store.store_id in rows}
        external_store_ids = frozenset(str(store.source_store_id) for store in kept)
    if bundle.postal_code != postal_code:
        raise ValueError("external cache postal_code does not match the requested scope")
    _fresh(
        bundle.captured_at,
        now=now,
        max_age_hours=max_age_hours,
        field="external cache captured_at",
    )
    if not bundle.stores or not rows:
        raise ValueError("external cache must contain stores and products")

    store_ids: set[str] = set()
    store_chains: dict[str, Chain] = {}
    store_snapshots: dict[str, str] = {}
    for store in bundle.stores:
        if store.store_id in store_ids:
            raise ValueError("external cache contains duplicate store IDs")
        store_ids.add(store.store_id)
        chain = _chain(store.chain)
        if PRIMAT_CATALOG not in CHAIN_SOURCE_STRATEGIES[chain].configured_catalog_sources:
            raise ValueError("external cache chain is not configured for Primat")
        _coverage(store)
        provenance = store.source_provenance
        if (
            provenance is None
            or provenance.source_provider != "primat"
            or provenance.source_channel != "catalog"
            or not provenance.source_snapshot_id
        ):
            raise ValueError("external cache store lacks Primat catalog provenance")
        _fresh(
            provenance.source_observed_at,
            now=now,
            max_age_hours=max_age_hours,
            field="external store observation",
        )
        store_chains[store.store_id] = chain
        store_snapshots[store.store_id] = provenance.source_snapshot_id

    configured_primat_chains = frozenset(
        chain
        for chain in Chain
        if PRIMAT_CATALOG in CHAIN_SOURCE_STRATEGIES[chain].configured_catalog_sources
    )
    eligible_candidates = load_eligible_primat_contexts(
        database,
        city=city,
        max_age_hours=max_age_hours,
        now=now,
        chains=configured_primat_chains,
        external_store_ids=external_store_ids,
    )
    eligible = tuple(
        row
        for row in eligible_candidates
        if source_strategy_for(
            row.chain,
            context_id=row.provider_context_id,
        ).basket_primary.provider
        is SourceProvider.PRIMAT
    )
    # A context whose last verified observation is past the price-age limit
    # is no longer eligible; its cached rows are left out rather than failing
    # the build (owner decision 2026-11-23: one 14-day price-age limit).
    expired = tuple(
        row
        for row in load_eligible_primat_contexts(
            database,
            city=city,
            max_age_hours=max_age_hours,
            now=now,
            chains=configured_primat_chains,
            allow_stale_identity_seed=True,
            external_store_ids=external_store_ids,
        )
        if row.provider_context_id not in {item.provider_context_id for item in eligible}
        and source_strategy_for(row.chain, context_id=row.provider_context_id)
        .basket_primary.provider is SourceProvider.PRIMAT
    )
    matched_context_ids: set[str] = set()
    expired_store_ids: set[str] = set()
    for store in bundle.stores:
        chain = store_chains[store.store_id]
        matches = [
            row
            for row in eligible
            if row.chain is chain
            and _context_matches(store, row.provider_context_id, row.provider_store_id)
        ]
        if not matches and any(
            row.chain is chain
            and _context_matches(store, row.provider_context_id, row.provider_store_id)
            for row in expired
        ):
            expired_store_ids.add(store.store_id)
            continue
        if len(matches) != 1:
            raise ValueError("external cache store lacks one exact fresh persisted context link")
        match = matches[0]
        provenance = store.source_provenance
        assert provenance is not None
        if match.snapshot_id != provenance.source_snapshot_id:
            raise ValueError("external cache snapshot does not match the active context link")
        matched_context_ids.add(match.provider_context_id)
    eligible_context_ids = {row.provider_context_id for row in eligible}
    # Lund 2026-12-01..02: with no hard price-age limit (owner decision
    # 2026-12-01) an ICA store last seen in September became eligible again,
    # but the cache, captured in November, never held it, so every build
    # failed here and Lund kept yesterday's prices. A store last observed
    # before the cache was captured and still not in it was left out by the
    # collector on purpose (see production_primat_refresh); leave it out here
    # too. A store observed after the capture still stops the build.
    missing = {
        row.provider_context_id: row
        for row in eligible
        if row.provider_context_id not in matched_context_ids
    }
    newer = sorted(
        context_id for context_id, row in missing.items() if row.observed_at > bundle.captured_at
    )
    if not matched_context_ids <= eligible_context_ids or newer:
        raise ValueError("external cache does not equal the complete eligible context scope")
    if missing:
        LOGGER.warning(
            "price_universe city=%s left out %d eligible Primat context(s) the cache "
            "captured at %s never held: %s",
            city, len(missing), bundle.captured_at.isoformat(), ", ".join(sorted(missing)),
        )

    if expired_store_ids:
        bundle = bundle.model_copy(update={
            "stores": tuple(s for s in bundle.stores if s.store_id not in expired_store_ids),
        })
        rows = {store_id: row for store_id, row in rows.items()
                if store_id not in expired_store_ids}
        if not bundle.stores or not rows:
            raise ValueError("external cache holds only expired contexts")
        store_ids -= expired_store_ids
        for store_id in expired_store_ids:
            store_chains.pop(store_id, None)
            store_snapshots.pop(store_id, None)
    chains = frozenset(store_chains.values())

    for store_id, row in rows.items():
        if store_id not in store_ids:
            raise ValueError("external cache product belongs to an unknown store")
        if any(chain is not store_chains[store_id] for chain, _snapshot in row.lineage):
            raise ValueError("external cache product chain does not match its store")
        if any(snapshot != store_snapshots[store_id] for _, snapshot in row.lineage):
            raise ValueError("external cache product lacks matching Primat catalog provenance")
        assert row.newest is not None
        _fresh(
            row.newest,
            now=now,
            max_age_hours=max_age_hours,
            field="external product observation",
        )

    return (
        _FrozenExternalCacheProvider(bundle.stores, rows, postal_code=postal_code),
        chains,
    )


def _build_settings() -> Settings:
    """Return the quality policy used by the production optimized path."""

    return Settings(
        price_provider="federated",
        meal_plan_strategy="optimized",
        openai_api_key=None,
        allow_mock_fallback=False,
        allow_medium_semantic_matches=False,
        allow_estimated_quantities=True,
        allow_unknown_quantities=False,
        allow_unknown_sale_model=False,
    )


async def build_city_price_universe(
    database: Path,
    city: str,
    postal_code: str,
    external_cache: Path | None,
    output: Path,
    max_price_age_hours: float,
    ica_offer_store_ids: frozenset[str] = frozenset(),
    ica_offer_database: Path | None = None,
    ica_municipal_stores: dict | None = None,
    hemkop_offer_database: Path | None = None,
    hemkop_municipal_stores: dict | None = None,
    coop_offer_database: Path | None = None,
    coop_municipality_inventory: dict | None = None,
    coop_offer_sources: tuple | list = (),
    coop_offer_source_errors: tuple | list = (),
    coop_syd_base_inventory: dict | None = None,
    lidl_municipal_enabled: bool = False,
    lidl_sources: tuple | list = (),
    lidl_source_errors: tuple | list = (),
    willys_flyer_enabled: bool = False,
    willys_flyer_sources: tuple | list = (),
    willys_flyer_source_errors: tuple | list = (),
    citygross_municipal_enabled: bool = False,
    citygross_sources: tuple | list = (),
    citygross_source_errors: tuple | list = (),
    external_store_ids: Collection[str] | None = None,
) -> dict[str, object]:
    """Build and atomically write one validated, inactive candidate artifact.

    ``external_cache=None`` produces an OWN-only universe.  Supplying a cache
    uses the central chain strategy to merge only exact, fresh, persisted
    Primat contexts.  Neither mode grants fallback permission.
    ``external_store_ids``: the chain's own numbers of the shops in a municipality the
    collection queue serves; its external cache may then hold only some of them.
    """

    started = perf_counter()
    normalized_city = _city(city)
    normalized_postal = _postal_code(postal_code)
    if not isfinite(max_price_age_hours) or max_price_age_hours <= 0:
        raise ValueError("max_price_age_hours must be finite and positive")
    database = database.resolve(strict=True)
    if not database.is_file():
        raise ValueError("database must be a regular SQLite file")
    external_cache = external_cache.resolve(strict=True) if external_cache is not None else None
    if external_cache is not None and not external_cache.is_file():
        raise ValueError("external_cache must be a regular file")
    output = output.resolve()
    if output.exists() and not output.is_file():
        raise ValueError("output must be a regular file path")
    if output == database or output == external_cache:
        raise ValueError("output must not overwrite a build input")

    now = datetime.now(tz=UTC)
    database_before = _file_state(database)
    external_before = _file_state(external_cache) if external_cache is not None else None
    setup_started = perf_counter()
    frozen: _FrozenExternalCacheProvider | None = None
    external_chains: frozenset[Chain] = frozenset()
    if external_cache is not None:
        frozen, external_chains = _load_external_cache(
            external_cache,
            database=database,
            city=normalized_city,
            postal_code=normalized_postal,
            max_age_hours=max_price_age_hours,
            now=now,
            external_store_ids=external_store_ids,
        )
    # A municipality the queue collects may have campaigns or ICA only.
    may_be_empty = external_cache is None or external_store_ids is not None
    engine, session_factory, compatibility_view = _read_only_engine(database)
    transport = _CountingASGITransport(_read_only_app(session_factory))
    client = httpx.AsyncClient(
        transport=transport,
        base_url="http://immutable-grocery-data.local/",
        timeout=60.0,
    )
    from grocery_data.app.services.willys_municipal_scope import approved_snapshot_stores

    municipal_willys_stores = approved_snapshot_stores(database, normalized_postal)
    from grocery_data.app.services.hemkop_municipal_job import catalog_stores

    own = OwnGroceryPriceProvider(
        base_url="http://immutable-grocery-data.local",
        max_age_hours=max_price_age_hours,
        include_offers_only=bool(ica_offer_store_ids),
        include_conditional_offer_products=bool(ica_offer_store_ids),
        use_member_prices=False,
        client=client,
        municipal_willys_stores=municipal_willys_stores,
        municipal_hemkop_stores=catalog_stores(normalized_city),
    )
    extra_sources: list[OwnGroceryPriceProvider] = []
    packed_sources: list[Any] = []
    bindings: list[ProviderBinding] = []
    own_chains = frozenset(
        chain
        for chain, strategy in CHAIN_SOURCE_STRATEGIES.items()
        if OWN_CATALOG in strategy.configured_catalog_sources
    )
    if own_chains:
        bindings.append(
            ProviderBinding(
                source=OWN_CATALOG,
                provider=own,
                chains=own_chains,
            )
        )

    if frozen is not None:
        bindings.append(
            ProviderBinding(
                source=PRIMAT_CATALOG,
                provider=frozen,
                chains=external_chains,
            )
        )
    federated_provider = FederatedGroceryPriceProvider(
        bindings,
        strategies=CHAIN_SOURCE_STRATEGIES,
        allow_fallback=False,
        own_sources_only=external_cache is None,
        may_be_empty=may_be_empty,
        max_price_age_hours=max_price_age_hours,
        use_member_prices=False,
        memberships={chain: False for chain in Chain},
    )
    identity_bridge = load_exact_identity_bridge(
        database,
        external_products=(frozen.identity_products if frozen is not None else ()),
        # The source-bound row-approved channel replaces legacy ICA imports.
        # Never attach an older copy of the same campaign with a different cap ID.
        exclude_offer_chains=frozenset({Chain.ICA}) if ica_offer_store_ids else frozenset(),
    )
    provider = identity_bridge.bind(federated_provider)
    offer_engine = offer_client = None
    if ica_offer_store_ids:
        from app.providers.ica_area_offers import IcaAreaOfferProvider
        offer_database = ica_offer_database or database
        offer_own = own
        offer_setup_error = None
        if ica_offer_database is not None and ica_offer_database.is_file():
            try:
                offer_engine, offer_sessions, _ = _read_only_engine(ica_offer_database)
                offer_client = httpx.AsyncClient(transport=_CountingASGITransport(_read_only_app(offer_sessions)),
                                                base_url="http://optional-ica-offers.local/")
                offer_own = OwnGroceryPriceProvider("http://optional-ica-offers.local", client=offer_client,
                                                   include_offers_only=True, include_conditional_offer_products=True,
                                                   max_age_hours=max_price_age_hours)
                extra_sources.append(offer_own)
            except (OSError, ValueError, sqlite3.Error) as exc:
                offer_setup_error = type(exc).__name__
        provider = IcaAreaOfferProvider(provider, offer_own, database=offer_database,
                                       city=normalized_city, account_ids=ica_offer_store_ids,
                                       municipal_stores=ica_municipal_stores)
        if offer_setup_error:
            provider.evidence = {}
            provider.diagnostics["setup"] = {"status": "error", "error": offer_setup_error}
        else:
            from app.providers.ica_ordinary_prices import IcaOrdinaryPriceProvider

            provider = IcaOrdinaryPriceProvider(provider, database=offer_database, now=now)
    coop_resources = []
    if hemkop_offer_database and hemkop_municipal_stores:
        from app.providers.hemkop_municipality_offers import HemkopMunicipalityOfferProvider
        hemkop_own, hemkop_setup_error = own, None
        try:
            hemkop_engine, hemkop_sessions, _ = _read_only_engine(hemkop_offer_database)
            hemkop_client = httpx.AsyncClient(transport=_CountingASGITransport(_read_only_app(hemkop_sessions)),
                                            base_url='http://optional-hemkop-offers.local/')
            hemkop_own = OwnGroceryPriceProvider('http://optional-hemkop-offers.local', client=hemkop_client,
                include_offers_only=True, include_conditional_offer_products=True, max_age_hours=max_price_age_hours)
            extra_sources.append(hemkop_own)
            coop_resources.append((hemkop_client, hemkop_engine))
        except (OSError, ValueError, sqlite3.Error) as exc:
            hemkop_setup_error = type(exc).__name__
        provider = HemkopMunicipalityOfferProvider(provider, hemkop_own, database=hemkop_offer_database,
            city=normalized_city, account_ids=frozenset(hemkop_municipal_stores), municipal_stores=hemkop_municipal_stores)
        if hemkop_setup_error:
            provider.evidence = {}
            provider.diagnostics['setup'] = {'status': 'error', 'error': hemkop_setup_error}
        else:
            from app.providers.hemkop_ordinary_prices import HemkopOrdinaryPriceProvider

            provider = HemkopOrdinaryPriceProvider(provider, database=hemkop_offer_database)
    from grocery_data.app.domain.hemkop_nearby_base import POLICY_VERSION as HEMKOP_NEARBY_POLICY
    from grocery_data.app.domain.hemkop_nearby_base import borrowed

    hemkop_borrows = bool(borrowed(hemkop_municipal_stores or ()))
    if hemkop_borrows:
        from app.providers.hemkop_nearby_base import HemkopNearbyBaseProvider

        provider = HemkopNearbyBaseProvider(provider, own, database=database, shops=hemkop_municipal_stores)
        packed_sources.append(provider)
    coop_sources = list(coop_offer_sources)
    if coop_municipality_inventory is not None:
        coop_sources.append({"database": coop_offer_database, "inventory": coop_municipality_inventory})
    for source in coop_sources:
        from app.providers.coop_municipality_offers import CoopMunicipalityOfferProvider

        try:
            if source["inventory"]["area"]["city"].casefold() != normalized_city.casefold():
                raise ValueError("Coop source municipality does not match the build")
            if source["database"] is None:
                raise ValueError("explicit approved Coop offers database required")
            coop_engine, coop_sessions, _ = _read_only_engine(source["database"])
            coop_client = httpx.AsyncClient(transport=_CountingASGITransport(_read_only_app(coop_sessions)),
                                           base_url="http://optional-coop-offers.local/")
            coop_resources.append((coop_client, coop_engine))
            coop_own = OwnGroceryPriceProvider("http://optional-coop-offers.local", client=coop_client,
                include_offers_only=True, include_conditional_offer_products=True,
                max_age_hours=max_price_age_hours, use_member_prices=False)
            extra_sources.append(coop_own)
            provider = CoopMunicipalityOfferProvider(provider, coop_own, database=source["database"],
                inventory=source["inventory"], include_xtra=source.get("include_xtra", False))
        except (OSError, ValueError, sqlite3.Error) as exc:
            provider.coop_setup_error = type(exc).__name__
    citygross_resources, citygross_loaded = [], []
    citygross_errors = list(citygross_source_errors)
    if citygross_municipal_enabled:
        from app.providers.citygross_municipality import CityGrossMunicipalityProvider
        for source in citygross_sources:
            try:
                cg_engine, cg_sessions, _ = _read_only_engine(source["database"])
                cg_client = httpx.AsyncClient(
                    transport=_CountingASGITransport(_read_only_app(cg_sessions)),
                    base_url="http://municipal-citygross.local/")
                citygross_resources.append((cg_client, cg_engine))
                cg_own = OwnGroceryPriceProvider("http://municipal-citygross.local", client=cg_client,
                    include_offers_only=True, include_conditional_offer_products=True,
                    max_age_hours=max_price_age_hours, use_member_prices=False)
                extra_sources.append(cg_own)
                citygross_loaded.append({**source, "own": cg_own})
            except (OSError, ValueError, sqlite3.Error) as exc:
                citygross_errors.append({"status": "source_setup_failed", "error_type": type(exc).__name__})
        provider = CityGrossMunicipalityProvider(provider, citygross_loaded,
                                               allow_empty_base=may_be_empty)
    lidl_resources, lidl_loaded = [], []
    lidl_errors = list(lidl_source_errors)
    if lidl_municipal_enabled:
        from app.providers.lidl_municipality import LidlMunicipalityProvider
        for source in lidl_sources:
            try:
                ld_engine, ld_sessions, _ = _read_only_engine(source["database"])
                ld_client = httpx.AsyncClient(
                    transport=_CountingASGITransport(_read_only_app(ld_sessions)),
                    base_url="http://municipal-lidl.local/")
                lidl_resources.append((ld_client, ld_engine))
                ld_own = OwnGroceryPriceProvider("http://municipal-lidl.local", client=ld_client,
                    include_offers_only=True, include_conditional_offer_products=True,
                    max_age_hours=max_price_age_hours, use_member_prices=False)
                extra_sources.append(ld_own)
                lidl_loaded.append({**source, "own": ld_own})
            except (OSError, ValueError, sqlite3.Error) as exc:
                lidl_errors.append({"status": "source_setup_failed", "error_type": type(exc).__name__})
        provider = LidlMunicipalityProvider(provider, lidl_loaded,
                                               allow_empty_base=may_be_empty)
    willys_flyer_resources, willys_flyer_loaded = [], []
    willys_flyer_errors = list(willys_flyer_source_errors)
    if willys_flyer_enabled:
        from app.providers.willys_flyers import WillysFlyerProvider
        for source in willys_flyer_sources:
            try:
                wf_engine, wf_sessions, _ = _read_only_engine(source["database"])
                wf_client = httpx.AsyncClient(
                    transport=_CountingASGITransport(_read_only_app(wf_sessions)),
                    base_url="http://municipal-willys-flyer.local/")
                willys_flyer_resources.append((wf_client, wf_engine))
                wf_own = OwnGroceryPriceProvider("http://municipal-willys-flyer.local", client=wf_client,
                    include_offers_only=True, include_conditional_offer_products=True,
                    max_age_hours=max_price_age_hours, use_member_prices=False)
                extra_sources.append(wf_own)
                willys_flyer_loaded.append({**source, "own": wf_own})
            except (OSError, ValueError, sqlite3.Error) as exc:
                willys_flyer_errors.append({"status": "source_setup_failed", "error_type": type(exc).__name__})
        provider = WillysFlyerProvider(provider, willys_flyer_loaded,
                                               allow_empty_base=may_be_empty)
    if coop_syd_base_inventory is not None:
        from app.providers.coop_syd_base import CoopSydBaseProvider

        provider = CoopSydBaseProvider(provider, own, inventory=coop_syd_base_inventory)
        packed_sources.append(provider)
    setup_ms = (perf_counter() - setup_started) * 1000

    staging = output.with_name(f".{output.name}.{uuid4().hex}.candidate")
    staging_temporary = staging.with_name(staging.name + ".tmp")
    sources = [own, *extra_sources, *packed_sources]
    for source in (own, *extra_sources):
        source.serves_a_build = True

    def release_sources() -> None:
        for source in sources:
            source.release_products()

    prepared = None
    network_attempts = 0
    build_ms = serialization_ms = validation_ms = 0.0
    performance = None
    try:
        service = MealPlanService(_build_settings())
        # The searches read local files in this process, so several at once
        # gain no time and each holds a copied catalogue in memory.
        service.economic_selector.concurrency = 1
        from app.services.price_universe_by_store import build_list_by_store, check_list_by_store
        from app.services.price_universe_runtime import SOURCE_STRATEGY_VERSION

        from grocery_data.app.services.prepared_universe_activation import _assert_allowed_key

        strategy_version = SOURCE_STRATEGY_VERSION
        if coop_syd_base_inventory is not None:
            from app.providers.coop_syd_base import assigned_stores

            from grocery_data.app.domain.coop_syd_base import policy_version

            if assigned_stores(coop_syd_base_inventory):
                strategy_version += "+" + str(policy_version(
                    coop_syd_base_inventory.get("area", {}).get("municipality_code")))
        if hemkop_borrows:
            strategy_version += "+" + HEMKOP_NEARBY_POLICY
        build_started = perf_counter()
        with activate_performance_trace() as trace, _network_disabled() as attempts:
            try:
                # A few shops at a time, each forgotten once written: the
                # whole list never has to fit in memory.
                prepared = await build_list_by_store(
                    staging,
                    city=normalized_city,
                    postal_codes=(normalized_postal,),
                    provider=provider,
                    memberships={chain.value: False for chain in Chain},
                    selector=service.economic_selector,
                    built_at=now,
                    source_strategy_version=strategy_version,
                    release=release_sources,
                )
            finally:
                network_attempts = attempts["count"]
        build_ms = (perf_counter() - build_started) * 1000
        performance = trace.snapshot()
        if network_attempts:
            raise NetworkAccessBlockedError("PriceUniverse build attempted live network access")
        if municipal_willys_stores is not None:
            represented = {s.source_store_id for s in prepared.stores if s.chain.casefold() == "willys"
                           and s.price_context_type == "online_store"}
            if represented != set(municipal_willys_stores):
                raise RuntimeError("municipal Willys source contexts missing from prepared universe")
        if database_before != _file_state(database):
            raise RuntimeError("database changed during immutable PriceUniverse build")
        if external_cache is not None and external_before != _file_state(external_cache):
            raise RuntimeError("external cache changed during PriceUniverse build")

        serialization_ms = performance.timings_ms.get("write_price_universe", 0.0)
        status = prepared.status(now=now)
        built = {
            "price_universe_id": prepared.universe.universe_id,
            "built_at": prepared.universe.built_at,
            "snapshot_ids": list(prepared.universe.key.snapshot_ids),
            "stores": len(prepared.stores),
            "raw_products": prepared.universe.stats.raw_products,
            "eligible_products": prepared.universe.stats.eligible_products,
            "canonical_mappings": prepared.universe.stats.canonical_mappings,
            "post_pruning_products": prepared.universe.stats.post_pruning_products,
            "exact_menu_candidates": sum(
                len(rows) for rows in prepared.economic_pool.candidates_by_name.values()
            ),
            "oldest_price_age_hours": status.oldest_price_age_hours,
        }
        product_count = prepared.universe.stats.raw_products
        del prepared, service
        release_idle_memory()

        validation_started = perf_counter()
        # With publication's own rule for keys, so that it need not read the same file again.
        restored = check_list_by_store(staging, check_key=_assert_allowed_key)
        if restored.universe.universe_id != built["price_universe_id"]:
            raise RuntimeError("serialized PriceUniverse identity changed during validation")
        if restored.universe.stats.raw_products != product_count:
            raise RuntimeError("serialized PriceUniverse product count changed during validation")
        del restored
        validation_ms = (perf_counter() - validation_started) * 1000

        if database_before != _file_state(database):
            raise RuntimeError("database changed before PriceUniverse artifact publication")
        if external_cache is not None and external_before != _file_state(external_cache):
            raise RuntimeError("external cache changed before PriceUniverse artifact publication")
        output.parent.mkdir(parents=True, exist_ok=True)
        staging.replace(output)

        diagnostics = [
            row.model_dump(mode="json")
            for row in (
                *federated_provider.diagnostics,
                *federated_provider.context_diagnostics,
            )
        ]
        return {
            "status": "PASS",
            "build": "production_price_universe",
            "persistent_activation": False,
            "mode": "federated" if external_cache is not None else "own_only",
            "city": normalized_city,
            "postal_code": normalized_postal,
            **built,
            "artifact": {
                "file": output.name,
                "bytes": output.stat().st_size,
                "schema_version": PreparedPriceUniverseArtifact.model_fields[
                    "schema_version"].default,
                "validated": True,
            },
            "timing_ms": {
                "setup": round(setup_ms, 3),
                "build": round(build_ms, 3),
                "serialization": round(serialization_ms, 3),
                "validation_load": round(validation_ms, 3),
                "total": round((perf_counter() - started) * 1000, 3),
                **performance.timings_ms,
            },
            "operation_counters": performance.operation_counters,
            "provider_metrics": {
                "own_asgi": transport.report(),
                "external_cache": frozen.report() if frozen is not None else None,
                "exact_identity_bridge": provider.report(),
                "source_resolution": diagnostics,
            },
            "network_attempts": network_attempts,
            "coop_optional_setup_error": getattr(provider, "coop_setup_error", None),
            "coop_source_errors": list(coop_offer_source_errors),
            "citygross_source_errors": citygross_errors,
            "lidl_source_errors": lidl_errors,
            "willys_flyer_source_errors": willys_flyer_errors,
            "database_read_only": True,
            "database_unchanged": database_before == _file_state(database),
            "external_cache_unchanged": (
                None
                if external_cache is None
                else external_before == _file_state(external_cache)
            ),
            "legacy_compatibility_view": compatibility_view,
        }
    finally:
        await provider.aclose()
        await client.aclose()
        if offer_client is not None:
            await offer_client.aclose()
        if offer_engine is not None:
            offer_engine.dispose()
        for ld_client, ld_engine in lidl_resources:
            await ld_client.aclose()
            ld_engine.dispose()
        for wf_client, wf_engine in willys_flyer_resources:
            await wf_client.aclose()
            wf_engine.dispose()
        for cg_client, cg_engine in citygross_resources:
            await cg_client.aclose()
            cg_engine.dispose()
        for coop_client, coop_engine in coop_resources:
            await coop_client.aclose()
            coop_engine.dispose()
        engine.dispose()
        staging.unlink(missing_ok=True)
        staging_temporary.unlink(missing_ok=True)


__all__ = ["NetworkAccessBlockedError", "build_city_price_universe"]
