"""Ordinary prices an ICA shop has shown beside its own campaigns.

Owner decision 2026-12-17: a shop Smako knows only through its campaigns keeps
the ordinary price the campaign showed, also after the campaign has ended. The
price is that shop's own (``stores.regularPrice``), for one exact barcode and a
fixed package. It carries the day it was seen and is replaced by a newer one.
Shops with a collected catalogue keep using that and get nothing from here.
"""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from app.providers.base import GroceryPriceProvider

from grocery_data.app.domain.campaign_validity import REMEMBERED_PRICE_ROLE
from grocery_data.app.services.ica_shown_prices import shown_prices, young_enough


def remembered_rows(database: Path, accounts, *, now: datetime) -> dict[str, list[dict]]:
    """The newest usable ordinary price per shop and barcode, from promoted observations only."""
    if not accounts:
        return {}
    with sqlite3.connect(f"file:{Path(database).resolve().as_posix()}?mode=ro&immutable=1", uri=True) as db:
        newest = {(row["store_external_id"], row["gtin"]): row
                  for row in shown_prices(db, accounts, now=now) if young_enough(row, now=now)}
    result: dict[str, list[dict]] = {}
    for (account, _), row in sorted(newest.items()):
        result.setdefault(account, []).append(row)
    return result


class IcaOrdinaryPriceProvider(GroceryPriceProvider):
    chain = "ica"
    source_name = "ica-campaign-ordinary-prices"
    attribution_text = "ICA-butikernas egna ordinarie priser från deras kampanjer"

    def __init__(self, base, *, database: Path, now: datetime | None = None):
        super().__init__(use_member_prices=False)
        self.base, self.database, self.now = base, database, now
        self.stores, self.products, self.diagnostics = {}, {}, {}
        self._loaded = False

    async def find_stores(self, postal_code):
        stores = await self.base.find_stores(postal_code)
        if not self._loaded:
            self._loaded = True
            # Only shops whose identity the campaign source has already proven.
            places = {account: store for account, store in self.base.places.items()
                      if store.coverage == "offers_only" and account not in self.with_a_range(stores)}
            try:
                rows = self.rows(places)
            except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
                # An optional source never stops the ordinary build.
                self.diagnostics["evidence"] = {"status": "error", "error": type(exc).__name__}
                rows = {}
            known = {s.store_id for s in stores}
            for account, found in rows.items():
                store = places[account]
                self.products[store.store_id] = [self._product(store, account, row) for row in found]
                self.diagnostics[account] = {"status": "success", "ordinary_prices": len(found)}
                if store.store_id not in known:
                    self.stores[store.store_id] = store
        return [*stores, *self.stores.values()]

    def with_a_range(self, stores) -> frozenset[str]:
        """Shops whose own range is collected as another price context at the same address."""
        return frozenset()

    def rows(self, places) -> dict[str, list[dict]]:
        return remembered_rows(self.database, places, now=self.now or datetime.now(UTC))

    def retailer_identity(self, row) -> dict:
        return {}

    def _product(self, store, account, row):
        observed = row["observed_at"]
        product = self.base.own._product_from_row({
            **row, "id": f"{row['id']}:ordinarie", "sale_price": row["regular_price"],
            "store_id": store.store_id, "store_name": store.name, "chain": self.chain,
            "coverage": "partial_catalog", "price_context_type": "physical_store",
            "source_channel": "offers", "external_store_id": account,
            "source_snapshot_id": row["catalog_snapshot_id"], "source_observed_at": observed.isoformat()})
        if product is None or product.price != row["regular_price"] or product.offers:
            raise ValueError(f"stored {self.chain} ordinary price was not projected exactly")
        return product.model_copy(update={"source_provenance": product.source_provenance.model_copy(
            update={"source_role": REMEMBERED_PRICE_ROLE, "price_context": "physical_store",
                    **self.retailer_identity(row)})})

    async def search_products(self, query, store_ids):
        base_ids = [s for s in store_ids if s not in self.stores]
        rows = await self.base.search_products(query, base_ids) if base_ids else []
        return [*rows, *(p for s in store_ids for p in self.products.get(s, []))]

    async def get_store_products(self, store_id):
        rows = [] if store_id in self.stores else await self.base.get_store_products(store_id)
        return [*rows, *self.products.get(store_id, [])]

    async def get_offers(self, store_id):
        return [] if store_id in self.stores else await self.base.get_offers(store_id)

    def report(self):
        return {**self.base.report(), f"{self.chain}_ordinary_prices": self.diagnostics}

    async def aclose(self):
        await self.base.aclose()
