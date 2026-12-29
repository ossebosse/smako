"""ICA's whole range for a municipality that the collection queue serves.

Primat's daily job (primat_ica_catalog.py) reads one ICA shop after another, in every
municipality the queue collects. This module closes the shops whose round is done into the
same kind of cache that Lund's and Malmö's ICA prices come from. It asks nobody: the rows
and Primat's own facts about each shop are already saved.

Which shop a range belongs to is never guessed. ICA's own register gives the shops in the
municipality by ICA's account number, and Primat uses the same number. A shop that ICA does
not place there, or whose facts at Primat have changed since they were approved, is left out
and named in the result.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
from app.models import Product
from app.providers.primat import PrimatPriceProvider, PrimatStoreResolution
from app.services.closed_cache_by_store import PackedStore, pack_bundle, write_closed_stores
from app.services.primat_frozen_cache_collect import (
    EligiblePrimatContext,
    build_frozen_external_cache,
    revalidate_primat_contexts,
)
from app.services.primat_ica_catalog import CatalogStore, catalog_products, catalog_ready
from app.services.primat_store_discovery_export import primat_store_discovery_bundle
from sqlalchemy.orm import Session

from grocery_data.app.domain import Chain, CoverageLevel, PhysicalStore, SourceProvider, SourceStore
from grocery_data.app.domain.store import StoreIdentityMatchConfidence
from grocery_data.app.services.closed_provider_context_activation import (
    validate_closed_primat_context_links,
)
from grocery_data.app.services.official_store_discovery import stable_physical_store_id
from grocery_data.app.services.provider_store_identity import ProviderStoreIdentityMappingService
from grocery_data.app.storage import (
    PhysicalStoreRepository,
    ProviderStoreIdentityMappingRepository,
    create_database_engine,
)


@dataclass
class ClosedIca:
    """``path`` is None when no shop could be used."""

    path: Path | None
    shops: dict[str, int] = field(default_factory=dict)  # shop -> products
    left_out: dict[str, str] = field(default_factory=dict)  # shop -> why


class _SavedRows(PrimatPriceProvider):
    """The ordinary reader of Primat's rows, without a key and without a way out."""

    def __init__(self, snapshot_id: str, observed_at: datetime) -> None:
        def refuse(request: httpx.Request) -> httpx.Response:
            raise RuntimeError("saved Primat rows are read without asking Primat")

        super().__init__("saved-rows", client=httpx.AsyncClient(
            base_url="http://saved-rows.invalid/", transport=httpx.MockTransport(refuse)))
        self._observation_id, self._observed_at = snapshot_id, observed_at

    def shop(self, row: Mapping[str, Any]):
        place = row.get("coordinates") or {}
        store = self._parse_resolved_store({
            **row, "postal_code": row.get("postcode"),
            "latitude": place.get("latitude"), "longitude": place.get("longitude")}, place={})
        if store is not None:
            self._stores[store.store_id] = store
        return store

    def products(self, catalog: CatalogStore, shop: str) -> list[Product]:
        found = []
        for row, fetched_at in catalog_products(
            catalog, store_ids=[shop], not_before=datetime.min.replace(tzinfo=UTC)
        ):
            try:
                product = self._parse_product(row)
            except (TypeError, ValueError):
                continue
            if product is None or product.source_provenance is None:
                continue
            found.append(product.model_copy(update={
                "name": row.get("shelf_name") or product.name,
                "source_provenance": product.source_provenance.model_copy(
                    update={"source_observed_at": min(fetched_at, self._observed_at)})}))
        return found


def _register(session: Session, shops: Sequence[SourceStore], seen_at: datetime) -> None:
    """The official shops, as for the other chains' municipal shops."""
    for shop in shops:
        PhysicalStoreRepository(session).upsert(PhysicalStore(
            id=stable_physical_store_id(shop.chain, shop.external_id), chain=shop.chain,
            external_store_id=shop.external_id, name=shop.name, address=shop.address,
            postal_code=shop.postal_code, city=shop.city, latitude=shop.latitude, longitude=shop.longitude,
            official_source=shop.source_fields.get("official_store_url") or "https://www.ica.se/butiker/",
            discovered_at=seen_at, last_seen_at=seen_at), seen_at=seen_at)


def close_for_build(
    *, catalogue: Path, database_url: str, city: str, postal_code: str, shops: Sequence[str],
    official: Mapping[str, SourceStore], output: Path, max_age_hours: float, minimum_products: int = 1000,
) -> ClosedIca:
    """``shops``: finished shops, "ica:<number>". ``official``: ICA's own shops in the municipality by number."""

    result = ClosedIca(None)
    catalog, engine = CatalogStore(catalogue), create_database_engine(database_url)
    try:
        saved: dict[str, tuple[dict[str, Any], datetime]] = {}
        for shop in sorted(set(shops)):
            row = catalog.db.execute("SELECT store_json, seen_at FROM stores WHERE store_id=?", (shop,)).fetchone()
            if shop.removeprefix("ica:") not in official:
                result.left_out[shop] = "not_in_icas_own_register"
            elif row is None or row[0] is None:
                result.left_out[shop] = "facts_not_saved_yet"
            elif not catalog_ready(catalog, store_ids=[shop], min_products=minimum_products):
                result.left_out[shop] = "too_few_products"
            else:
                saved[shop] = json.loads(row[0]), datetime.fromisoformat(row[1])
        if not saved:
            return result

        observed = min(at for _row, at in saved.values())
        digest = hashlib.sha256(json.dumps(
            [[shop, row, at.isoformat()] for shop, (row, at) in saved.items()], ensure_ascii=False,
            sort_keys=True).encode()).hexdigest()
        reader = _SavedRows(f"primat-catalogue-{digest[:32]}", observed)
        resolution = PrimatStoreResolution(
            postal_code=postal_code, place_city=city, raw_rows=len(saved), selected_context_ids=frozenset(),
            stores=tuple(store for row, _at in saved.values() if (store := reader.shop(row)) is not None),
            observed_at=observed, source_snapshot_id=reader._observation_id, response_sha256=digest,
            response_status=200, response_content_type="application/json",
            response_host="primat.nu", response_path="/api/v3/stores")
        numbers = {shop.removeprefix("ica:") for shop in saved}
        candidates = {row.provider_store_id: row for row in primat_store_discovery_bundle(resolution).items}

        contexts = []
        with Session(engine) as session, session.begin():
            _register(session, [official[number] for number in sorted(numbers)], observed)
            session.flush()
            ProviderStoreIdentityMappingService(session).reconcile(
                primat_store_discovery_bundle(resolution), city=city, persist=True,
                chains=frozenset({Chain.ICA}), external_store_ids=numbers)
            session.flush()
            mappings = ProviderStoreIdentityMappingRepository(session)
            for number in sorted(numbers):
                physical = PhysicalStoreRepository(session).get_by_external_id(Chain.ICA, number)
                mapping = mappings.get(physical.id, provider=SourceProvider.PRIMAT) if physical else None
                candidate = candidates.get(number)
                if candidate is None or candidate.coverage is not CoverageLevel.FULL_CATALOG:
                    result.left_out[f"ica:{number}"] = "not_a_whole_range"
                elif mapping is None or mapping.status != "verified" or mapping.confidence != "exact_id" \
                        or mapping.provider_store_id != number:
                    result.left_out[f"ica:{number}"] = mapping.status if mapping else "no_identity"
                else:
                    contexts.append(EligiblePrimatContext(
                        physical_store_id=physical.id, physical_store_external_id=number,
                        provider_context_id=mapping.provider_context_id, provider_store_id=number,
                        chain=Chain.ICA, coverage=candidate.coverage,
                        price_context_type=candidate.price_context_type,
                        confidence=StoreIdentityMatchConfidence.EXACT_ID,
                        verified_identity_fingerprint=mapping.verified_identity_fingerprint,
                        snapshot_id=resolution.source_snapshot_id, observed_at=observed, data_age_hours=Decimal(0)))

        packed: list[PackedStore] = []
        for context in contexts:  # One shop's products in memory at a time.
            [current] = revalidate_primat_contexts(resolution, (context,), city=city)
            shop = current.store.store_id
            products = reader.products(catalog, shop)
            if len(products) < minimum_products:
                result.left_out[shop] = "too_few_products"
                continue
            packed.append(pack_bundle(build_frozen_external_cache(
                resolution, (current,), products, catalog_window_hours=max_age_hours)))
            result.shops[shop] = packed[-1].products
        if not packed:
            return result
        output.parent.mkdir(parents=True, exist_ok=True)
        write_closed_stores(output, postal_code=postal_code, stores=packed)
        # The same question the refresh asks before it takes the file into use: never a surprise there.
        with Session(engine) as session:
            report = validate_closed_primat_context_links(session, output)
        if report.status != "activated":
            output.unlink()
            raise ValueError("ICA shops without an exact approved link: " + ", ".join(
                f"{row.provider_store_id} {row.reason}" for row in report.items if row.status != "activated"))
        result.path = output
        return result
    finally:
        catalog.close()
        engine.dispose()
