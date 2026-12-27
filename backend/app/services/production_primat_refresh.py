"""Bounded production refresh of the closed Primat product cache.

The refresh deliberately reuses the accepted frozen-cache contract.  Persisted
rows are identity evidence only: every selected context is matched exactly
against one current store resolution before any product row can enter the
replacement cache.  Provider credentials, HTTP bodies and transport state are
never returned or written.
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from math import isfinite
from pathlib import Path
from typing import Any

from app.models import Product, Store
from app.services.closed_cache_by_store import PackedStore, pack_bundle, write_closed_stores
from app.services.primat_frozen_cache_collect import (
    CanonicalIngredientQuery,
    _query_key,
    build_frozen_external_cache,
    canonical_ingredient_query_surface,
    load_eligible_primat_contexts,
    revalidate_primat_contexts,
)
from app.services.primat_ica_catalog import (
    CatalogStore,
    catalog_products,
    catalog_ready,
    default_catalog_path,
)
from app.services.primat_recipe_queries import RECIPE_QUERIES
from scripts.benchmark_lund_phase_c import _BoundedPrimatProvider

from grocery_data.app.domain import Chain
from grocery_data.app.domain.source_strategy import SourceProvider, source_strategy_for
from grocery_data.app.services.closed_provider_cache import load_closed_provider_cache
from grocery_data.app.services.refresh_diagnostics import source_failure_diagnostic

_MAX_CONTEXTS_PER_PRODUCT_REQUEST = 15
# Owner request 2026-11-22: ICA's prices for more of the recipe ingredients.
# Primat's free plan: 60 calls a minute, 200 rows a call, 20 000 rows a day.
# The 48 benchmark searches keep 100 rows; the recipe searches ask for 50.
_BENCHMARK_LIMIT = 100
_RECIPE_LIMIT = 50
_SECONDS_BETWEEN_SEARCHES = 1.1
# Primat resolves every postcode in a city to its centre; verified stores
# farther out are reached by up to this many lookups near their coordinates.
# A lookup covers its surroundings and is made only for a store still missing,
# so a large city may need more of them (never more than its stores).
_MAX_EXTRA_RESOLVES = 3
_LARGE_CITY_EXTRA_RESOLVES = 40


def _extra_resolve_limit(stores: int) -> int:
    return min(_LARGE_CITY_EXTRA_RESOLVES, max(_MAX_EXTRA_RESOLVES, stores))


def _store_coordinates(database: Path, physical_ids: list[str]) -> dict[str, tuple[float, float]]:
    """Registry coordinates of physical stores, read-only."""

    if not physical_ids:
        return {}
    connection = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)
    try:
        connection.execute("PRAGMA query_only = ON")
        marks = ",".join("?" for _ in physical_ids)
        rows = connection.execute(
            f"SELECT id, latitude, longitude FROM physical_stores WHERE id IN ({marks})",
            physical_ids,
        ).fetchall()
    finally:
        connection.close()
    return {
        str(row[0]): (float(row[1]), float(row[2]))
        for row in rows
        if row[1] is not None and row[2] is not None
    }


def _native_id(store: Any) -> str:
    return str(store.store_id).split(":", 1)[-1]


async def _resolve_city_scope(
    provider: Any,
    database: Path,
    postal_code: str,
    eligible: tuple[Any, ...],
) -> tuple[Any, int]:
    """One postcode lookup, plus lookups near verified stores it missed.

    All lookups come from the same provider observation, so stores share one
    snapshot id and time; the combined resolution keeps the postcode's place.
    """

    resolution = await provider.resolve_store_candidates(postal_code)
    seen = {_native_id(store) for store in resolution.stores}
    missing = [row for row in eligible if row.provider_store_id not in seen]
    coordinates = _store_coordinates(database, [row.physical_store_id for row in missing])
    extra = 0
    stores = list(resolution.stores)
    selected = set(resolution.selected_context_ids)
    raw_rows = resolution.raw_rows
    for row in missing:
        if row.provider_store_id in seen or extra >= _extra_resolve_limit(len(eligible)):
            continue
        point = coordinates.get(row.physical_store_id)
        if point is None:
            continue
        await asyncio.sleep(_SECONDS_BETWEEN_SEARCHES)
        nearby = await provider.resolve_store_candidates(latitude=point[0], longitude=point[1])
        extra += 1
        if (nearby.place_city or "").casefold() != (resolution.place_city or "").casefold():
            continue
        raw_rows += nearby.raw_rows
        selected |= set(nearby.selected_context_ids)
        for store in nearby.stores:
            if _native_id(store) not in seen and store.store_id not in {s.store_id for s in stores}:
                stores.append(store)
                seen.add(_native_id(store))
    if not extra:
        return resolution, 0
    return dataclasses.replace(
        resolution,
        stores=tuple(stores),
        selected_context_ids=frozenset(selected),
        raw_rows=raw_rows,
    ), extra


def _ready_catalog(store_ids: list[str]) -> tuple[CatalogStore | None, bool]:
    """The stored full ICA catalog for these stores, and whether its round is done.

    ``PRIMAT_ICA_CATALOG_SOURCE=true`` turns it on.  A finished round with at
    least ``PRIMAT_ICA_CATALOG_MIN_PRODUCTS`` usable food rows per store
    replaces the nightly searches.  Before the round is done the rows already
    fetched are used together with the searches when
    ``PRIMAT_ICA_CATALOG_PARTIAL`` is ``with_searches`` (each row is a real
    shelf price for that store, within the price-age limit), or alone when it
    is ``only`` (one manual run on a day whose quota the catalog job spent).
    """

    if os.getenv("PRIMAT_ICA_CATALOG_SOURCE", "false").casefold() != "true":
        return None, False
    if not store_ids or any(not store_id.startswith("ica:") for store_id in store_ids):
        return None, False
    try:
        path = default_catalog_path()
    except KeyError:
        return None, False
    if not path.is_file():
        return None, False
    store = CatalogStore(path)
    minimum = int(os.getenv("PRIMAT_ICA_CATALOG_MIN_PRODUCTS", "1000"))
    if catalog_ready(store, store_ids=store_ids, min_products=minimum):
        return store, True
    if _partial_catalog_mode() != "off" and catalog_ready(
        store, store_ids=store_ids, min_products=minimum, require_round=False
    ):
        return store, False
    store.close()
    return None, False


def _catalog_row_age_hours(max_age_hours: float) -> float:
    return max(24.0, max_age_hours - 96.0)


def _partial_catalog_mode() -> str:
    mode = os.getenv("PRIMAT_ICA_CATALOG_PARTIAL", "off").casefold()
    return mode if mode in {"off", "with_searches", "only"} else "off"


def production_query_items() -> tuple[tuple[CanonicalIngredientQuery, int], ...]:
    """The nightly searches with their row limits: the 48, then the recipe queries."""

    base = canonical_ingredient_query_surface().items
    used = {_query_key(item.query) for item in base}
    items = [(item, _BENCHMARK_LIMIT) for item in base]
    for query in RECIPE_QUERIES:
        key = _query_key(query)
        if key and key not in used:
            used.add(key)
            items.append((CanonicalIngredientQuery(canonical=f"recipe:{query}", query=query), _RECIPE_LIMIT))
    return tuple(items)


def _expected_requests() -> int:
    return 1 + len(production_query_items())


def _normalized_postal_code(value: str) -> str:
    digits = "".join(character for character in value if character.isdigit())
    if len(digits) != 5:
        raise ValueError("postal_code must contain exactly five digits")
    return digits


def _normalized_city(value: str) -> str:
    city = " ".join(value.split())
    if not city or len(city) > 100 or any(ord(character) < 32 for character in city):
        raise ValueError("city must be a non-empty printable value")
    return city


def _primat_primary_contexts(database: Path, *, city: str, max_age_hours: float) -> tuple[Any, ...]:
    candidates = load_eligible_primat_contexts(
        database,
        city=city,
        max_age_hours=max_age_hours,
        chains=frozenset(Chain),
        allow_stale_identity_seed=True,
    )
    return tuple(
        context
        for context in candidates
        if source_strategy_for(
            context.chain,
            context_id=context.provider_context_id,
        ).basket_primary.provider
        is SourceProvider.PRIMAT
    )


def _safe_transport_report(
    report: object, *, searches: int | None = None, resolves: int = 1
) -> dict[str, Any]:
    """Copy only the fixed, credential-free bounded-transport counters.

    ``searches`` is the number of product searches made: all of them, or none
    when the stored full catalog supplied the products.
    """

    if not isinstance(report, dict):
        raise TypeError("bounded Primat transport did not expose counters")
    if searches is None:
        searches = _expected_requests() - 1
    expected = resolves + searches
    expected_endpoints = {"/stores/resolve": resolves}
    if searches:
        expected_endpoints["/products"] = searches
    requests = int(report.get("requests", -1))
    denied = int(report.get("denied_requests", -1))
    concurrency = int(report.get("max_concurrency", -1))
    endpoints = report.get("endpoints")
    statuses = report.get("statuses")
    if (
        requests != expected
        or denied != 0
        or concurrency != 1
        or endpoints != expected_endpoints
        or statuses != {"200": expected}
    ):
        raise RuntimeError(f"bounded {expected}-request Primat transport contract failed")
    return {
        "mode": "bounded_primat_live",
        "request_limit": expected,
        "requests": requests,
        "endpoints": expected_endpoints,
        "statuses": {"200": expected},
        "denied_requests": denied,
        "max_concurrency": concurrency,
    }


def plan_city_primat_refresh(
    database: Path,
    city: str,
    max_age_hours: float,
) -> dict[str, Any]:
    """Describe the exact persisted Primat scope without network or writes."""

    normalized_city = _normalized_city(city)
    if not isfinite(max_age_hours) or max_age_hours <= 0:
        raise ValueError("max_age_hours must be finite and positive")
    eligible = _primat_primary_contexts(
        database.resolve(strict=True),
        city=normalized_city,
        max_age_hours=max_age_hours,
    )
    return {
        "city": normalized_city,
        "status": "planned" if eligible else "no_verified_primat_primary_contexts",
        "contexts": [
            {
                "context_id": context.provider_context_id,
                "chain": context.chain.value,
                "coverage": context.coverage.value,
                "mapping_confidence": context.confidence.value,
                "identity_seed_age_hours": float(context.data_age_hours),
            }
            for context in eligible
        ],
        "provider_requests_planned": _expected_requests() if eligible else 0,
        "provider_requests_per_context": 0,
        "credentials_included": False,
    }


def _store_context_key(store: Any) -> tuple[str, str]:
    provenance = store.source_provenance
    if provenance is None or not provenance.provider_store_id:
        raise ValueError("Primat LKG store lacks provider identity provenance")
    return str(store.chain), str(provenance.provider_store_id)


def _merge_context_lkg(
    refreshed: Sequence[PackedStore],
    *,
    postal_code: str,
    lkg_cache: Path,
    failed_contexts: tuple[Any, ...],
    max_age_hours: float,
    expired: list[Any] | None = None,
) -> list[PackedStore]:
    """Merge only failed exact contexts from a fresh closed city cache.

    A failed context whose last known prices are older than ``max_age_hours``
    is left out (and appended to ``expired``): its prices may no longer be
    used, and the price-universe build stops expecting it for the same reason.
    """

    try:
        lkg, _size, _path = load_closed_provider_cache(lkg_cache)
        lkg_stores = [Store.model_validate(row) for row in lkg.stores]
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError("Primat context LKG is not a valid closed cache") from exc
    if lkg.postal_code != postal_code:
        raise ValueError("Primat context LKG has the wrong postal scope")

    required = {(context.chain.value, context.provider_store_id) for context in failed_contexts}
    selected_stores = tuple(store for store in lkg_stores if _store_context_key(store) in required)
    covered = {_store_context_key(store) for store in selected_stores}
    if covered != required:
        # A failed context the last cache already left out (its prices were
        # past the limit then) has no prices to keep, so it stays out. Before
        # 2026-11-29 this stopped every later refresh of the city: Lund kept
        # Gunnesbo's prices from 2026-11-24 after Clemenstorget had expired.
        missing = [context for context in failed_contexts
                   if (context.chain.value, context.provider_store_id) not in covered
                   and float(context.data_age_hours) > max_age_hours]
        if len(missing) != len(required - covered):
            raise ValueError("Primat context LKG does not cover every failed exact context")
        if expired is not None:
            expired.extend(missing)
    now = datetime.now(tz=UTC)
    usable_stores = []
    for store in selected_stores:
        provenance = store.source_provenance
        assert provenance is not None
        age = (now - provenance.source_observed_at.astimezone(UTC)).total_seconds() / 3600
        if age < 0:
            raise ValueError("Primat context LKG observation is in the future")
        if age > max_age_hours:
            if expired is not None:
                expired.extend(
                    context for context in failed_contexts
                    if (context.chain.value, context.provider_store_id) == _store_context_key(store)
                )
            continue
        usable_stores.append(store)
    selected_stores = tuple(usable_stores)
    if not selected_stores:
        return list(refreshed)

    kept = {store.store_id: PackedStore(store) for store in selected_stores}

    def keep(row: dict[str, Any]) -> None:
        packed = kept.get(str(row.get("store_id")))
        if packed is not None:
            packed.add(Product.model_validate(row))

    try:
        load_closed_provider_cache(lkg_cache, on_product=keep)
    except (OSError, TypeError, ValueError) as exc:
        raise ValueError("Primat context LKG is not a valid closed cache") from exc
    if any(not packed.products for packed in kept.values()):
        raise ValueError("Primat context LKG lacks products for a failed context")
    return [*refreshed, *kept.values()]


async def collect_city_primat_cache(
    database: Path,
    city: str,
    postal_code: str,
    output: Path,
    max_age_hours: float,
    lkg_cache: Path | None = None,
) -> dict[str, Any]:
    """Refresh one city's verified Primat-primary contexts into a closed cache.

    The operation spends one store-resolution request and one sequential
    product request for each of the shared 48 canonical queries and the
    recipe-ingredient queries (``production_query_items``).  An existing
    output is replaced only after exact identity revalidation, complete
    collection and closed-schema validation have all succeeded.
    """

    normalized_city = _normalized_city(city)
    normalized_postal = _normalized_postal_code(postal_code)
    if not isfinite(max_age_hours) or max_age_hours <= 0:
        raise ValueError("max_age_hours must be finite and positive")

    resolved_database = database.resolve(strict=True)
    resolved_output = output.resolve()
    if resolved_database == resolved_output:
        raise ValueError("Primat cache output must not overwrite its identity database")

    eligible = _primat_primary_contexts(
        resolved_database,
        city=normalized_city,
        max_age_hours=max_age_hours,
    )
    if not eligible:
        return {
            "status": "SKIPPED",
            "reason_code": "no_verified_primat_primary_contexts",
            "city": normalized_city,
            "postal_code": normalized_postal,
            "contexts": 0,
            "provider_requests": 0,
            "output_written": False,
            "credentials_included": False,
            "raw_http_included": False,
        }
    surface = canonical_ingredient_query_surface()
    searches = production_query_items()
    exact_contexts = frozenset(
        (context.chain.value, context.provider_context_id) for context in eligible
    )
    provider = _BoundedPrimatProvider.load(
        exact_contexts=exact_contexts,
        max_requests=1 + _extra_resolve_limit(len(eligible)) + len(searches),
        context_bootstrap=False,
    )
    stage = "store_resolution"
    query = None
    native_store_ids = []
    context_diagnostics = []
    catalog = None
    try:
        resolution, extra_resolves = await _resolve_city_scope(
            provider, resolved_database, normalized_postal, eligible
        )
        stage = "exact_context_revalidation"
        contexts = []
        failed_contexts = []
        for persisted in eligible:
            try:
                [current] = revalidate_primat_contexts(
                    resolution,
                    (persisted,),
                    city=normalized_city,
                )
            except ValueError as exc:
                failed_contexts.append(persisted)
                context_diagnostics.append({
                    "context_id": persisted.provider_context_id,
                    "required_coverage": persisted.coverage.value,
                    "diagnostic": source_failure_diagnostic(exc),
                })
                continue
            contexts.append(current)
        contexts = tuple(contexts)
        failed_contexts = tuple(failed_contexts)
        expired_contexts: list[Any] = []
        if not contexts:
            raise ValueError("current Primat resolution revalidated no exact contexts")
        native_store_ids = sorted(context.store.store_id for context in contexts)
        if failed_contexts and lkg_cache is None:
            # No complete replacement can be built. Do not spend the product
            # requests only to misattribute this identity/coverage failure to
            # the last product query at closed-cache validation.
            raise ValueError("failed Primat contexts require a fresh per-context LKG")

        collected: dict[str, list[Any]] = defaultdict(list)
        zero_result_queries = 0
        catalog_rows = catalog_skipped = 0
        catalog, catalog_complete = _ready_catalog(native_store_ids)
        if len(native_store_ids) > _MAX_CONTEXTS_PER_PRODUCT_REQUEST and (
            catalog is None or not (catalog_complete or _partial_catalog_mode() == "only")
        ):
            # A search reaches 15 stores; a larger city needs the full catalog.
            raise ValueError("verified Primat context scope exceeds one bounded product request")
        if catalog is None:
            source_mode = "searches"
        elif catalog_complete or _partial_catalog_mode() == "only":
            source_mode = "catalog"
        else:
            source_mode = "catalog_and_searches"
        catalog_keys: set[tuple[str, str]] = set()
        # The cache's store carries the oldest row's time, and its prices
        # pass the age limit from then. Rows at most limit - 96 h old keep
        # the store usable until the next Primat run (Mon/Thu, <= 4 days).
        oldest = resolution.observed_at - timedelta(hours=_catalog_row_age_hours(max_age_hours))

        def shelf(store_id: str) -> list[Any]:
            nonlocal catalog_rows, catalog_skipped
            products = []
            for row, fetched_at in catalog_products(
                catalog, store_ids=[store_id], not_before=oldest
            ):
                try:
                    product = provider._parse_product(row)
                except (TypeError, ValueError):
                    product = None
                if product is None or product.source_provenance is None:
                    catalog_skipped += 1
                    continue
                observed = min(fetched_at, resolution.observed_at)
                products.append(product.model_copy(update={
                    "name": row.get("shelf_name") or product.name,
                    "source_provenance": product.source_provenance.model_copy(
                        update={"source_observed_at": observed}
                    )
                }))
                catalog_rows += 1
            return products

        if source_mode == "catalog":
            searches = []  # Each store is read from the catalog when it is packed.
        elif source_mode == "catalog_and_searches":
            stage = "catalog_products"
            for store_id in native_store_ids:
                collected[store_id] = shelf(store_id)
                catalog_keys.update((row.store_id, row.product_id) for row in collected[store_id])
        for index, (item, limit) in enumerate(searches):
            stage = "product_fetch_and_parse"
            query = item.query
            if index:
                await asyncio.sleep(_SECONDS_BETWEEN_SEARCHES)  # Primat: 60 calls a minute
            requests_before = int(provider.transport_report.get("requests", -1))
            rows = await provider.search_products(item.query, native_store_ids, limit=limit)
            requests_after = int(provider.transport_report.get("requests", -1))
            if requests_after != requests_before + 1:
                raise RuntimeError("canonical ingredient did not spend exactly one request")
            zero_result_queries += not rows
            # The catalog row carries the package size the search row lacks.
            for row in rows:
                if (row.store_id, row.product_id) not in catalog_keys:
                    collected[row.store_id].append(row)

        transport = _safe_transport_report(
            provider.transport_report, searches=len(searches), resolves=1 + extra_resolves
        )
        if set(collected) - set(native_store_ids):
            stage = "closed_product_validation"
            raise ValueError("Primat cache product falls outside the eligible context scope")
        packed = []
        for context in sorted(contexts, key=lambda row: row.store.store_id):
            store_id = context.store.store_id
            if source_mode == "catalog":
                stage = "catalog_products"
                products = shelf(store_id)
            else:
                products = collected.pop(store_id, [])
            stage = "closed_product_validation"
            packed.append(pack_bundle(build_frozen_external_cache(
                resolution,
                (context,),
                products,
                catalog_window_hours=max_age_hours if source_mode != "searches" else None,
            )))
        products_by_store = {row.store.store_id: row.products for row in packed}
        if failed_contexts:
            if lkg_cache is None:
                raise ValueError("failed Primat contexts require a fresh per-context LKG")
            stage = "context_lkg_validation"
            packed = _merge_context_lkg(
                packed,
                postal_code=resolution.postal_code,
                lkg_cache=lkg_cache,
                failed_contexts=failed_contexts,
                max_age_hours=max_age_hours,
                expired=expired_contexts,
            )
    except Exception as exc:
        exc.refresh_diagnostic = {
            **source_failure_diagnostic(exc),
            "stage": stage,
            "query": query,
            "store_ids": native_store_ids,
            "provider_requests": int(provider.transport_report.get("requests", 0)),
            "context_failures": context_diagnostics,
        }
        raise
    finally:
        if catalog is not None:
            catalog.close()
        await provider.aclose()

    written = write_closed_stores(
        resolved_output, postal_code=resolution.postal_code, stores=packed)
    return {
        "status": "PASS",
        "city": normalized_city,
        "postal_code": normalized_postal,
        "optimizer_runs": 0,
        "transport": transport,
        "surface": {
            "schema_version": surface.schema_version,
            "sha256": surface.sha256,
            "canonical_ingredients": len(surface.items),
            "recipe_queries": max(0, len(searches) - len(surface.items)),
            "queries": len(searches),
            "zero_result_queries": zero_result_queries,
            "source": source_mode,
            "catalog_products": catalog_rows,
            "catalog_rows_skipped": catalog_skipped,
        },
        "contexts": [
            {
                "context_id": context.eligible.provider_context_id,
                "chain": context.eligible.chain.value,
                "coverage": context.eligible.coverage.value,
                "mapping_confidence": context.eligible.confidence.value,
                "identity_seed_age_hours": float(context.eligible.data_age_hours),
                "stale_identity_seed": (float(context.eligible.data_age_hours) > max_age_hours),
                "products": products_by_store[context.store.store_id],
            }
            for context in contexts
        ]
        + [
            {
                "context_id": context.provider_context_id,
                "chain": context.chain.value,
                "coverage": context.coverage.value,
                "mapping_confidence": context.confidence.value,
                "identity_seed_age_hours": float(context.data_age_hours),
                "status": "lkg_expired" if context in expired_contexts else "lkg_retained",
            }
            for context in failed_contexts
        ],
        "context_failures": len(failed_contexts),
        "context_lkg_used": len(failed_contexts) - len(expired_contexts),
        "context_lkg_expired": len(expired_contexts),
        "output": {
            "file": resolved_output.name,
            "bytes": written["bytes"],
            "sha256": written["sha256"],
            "schema_version": written["schema_version"],
            "stores": written["stores"],
            "products": written["products"],
            "credentials_included": False,
            "headers_included": False,
            "cookies_included": False,
            "raw_http_included": False,
        },
    }


__all__ = ["collect_city_primat_cache", "plan_city_primat_refresh"]
