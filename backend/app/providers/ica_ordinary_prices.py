"""Ordinary prices an ICA shop has shown beside its own campaigns.

Owner decision 2026-12-17: a shop Smako knows only through its campaigns keeps
the ordinary price the campaign showed, also after the campaign has ended. The
price is that shop's own (``stores.regularPrice``), for one exact barcode and a
fixed package. It carries the day it was seen and is replaced by a newer one.
Shops with a collected catalogue keep using that and get nothing from here.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.providers.base import GroceryPriceProvider

from grocery_data.app.domain.campaign_validity import REMEMBERED_PRICE_ROLE

# Checked 2026-12-17 against the two collected ICA catalogues: prices from ended
# campaigns were still right for most packaged goods two months later, while
# nearly every large miss was fresh fruit or vegetables.
MAX_AGE = timedelta(days=60)
MAX_AGE_FRESH = timedelta(days=14)
FRESH_CATEGORY = "Frukt & Grönt"
PARSERS = ("ica-parser-v7", "ica-parser-v8", "ica-parser-v9")


def _observed(value) -> datetime:
    result = datetime.fromisoformat(str(value))
    return result if result.tzinfo else result.replace(tzinfo=UTC)


def remembered_rows(database: Path, accounts, *, now: datetime) -> dict[str, list[dict]]:
    """The newest usable ordinary price per shop and barcode, from promoted observations only."""
    accounts = sorted(accounts)
    if not accounts:
        return {}
    marks = lambda values: ",".join("?" for _ in values)
    with sqlite3.connect(f"file:{Path(database).resolve().as_posix()}?mode=ro&immutable=1", uri=True) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(f"""
            SELECT p.id, p.store_external_id, p.gtin, p.name, p.brand, p.category_path, p.canonical_food,
                   p.product_role, p.product_form, p.semantic_confidence, p.sale_model, p.quantity_confidence,
                   p.package_quantity, p.package_unit, p.usable_quantity, p.usable_unit, p.sale_unit,
                   p.observed_at, p.catalog_snapshot_id, sp.source_fields
            FROM products p JOIN source_products sp ON sp.id=p.source_product_id
            JOIN catalog_snapshots cs ON cs.id=p.catalog_snapshot_id
            WHERE cs.state='promoted' AND cs.chain='ica' AND cs.coverage='offers_only'
              AND cs.parser_version IN ({marks(PARSERS)}) AND cs.scope_key LIKE '%:offer-rows'
              AND p.store_external_id IN ({marks(accounts)}) AND p.gtin IS NOT NULL
              AND p.sale_model='fixed_package' AND p.quantity_confidence='exact'
              AND substr(p.observed_at, 1, 10) >= ?
            ORDER BY p.observed_at, p.id""",
            (*PARSERS, *accounts, (now - MAX_AGE).date().isoformat()))
        newest: dict[tuple[str, str], dict] = {}
        for raw in rows:
            fields = json.loads(raw["source_fields"] or "{}")
            evidence, terms = fields.get("price_evidence") or {}, fields.get("purchase_terms") or {}
            if (fields.get("variant_count") != 1 or fields.get("verified_store_scope") is not True
                    or evidence.get("reference_label") != "stores.regularPrice"
                    or terms.get("critical_blockers") or terms.get("identity_scope") not in {None, "product"}
                    or terms.get("deposit_status") not in {None, "not_applicable"}):
                continue
            try:
                price, observed = float(evidence.get("reference_regular") or 0), _observed(raw["observed_at"])
            except ValueError:
                continue
            categories = json.loads(raw["category_path"] or "[]")
            limit = MAX_AGE_FRESH if FRESH_CATEGORY in categories else MAX_AGE
            if not 0 < price < 100_000 or not now - limit <= observed <= now + timedelta(hours=1):
                continue
            row = dict(raw)
            row.pop("source_fields")
            newest[(raw["store_external_id"], raw["gtin"])] = {
                **row, "category_path": categories, "regular_price": price, "observed_at": observed}
    result: dict[str, list[dict]] = {}
    for (account, _), row in sorted(newest.items()):
        result.setdefault(account, []).append(row)
    return result


class IcaOrdinaryPriceProvider(GroceryPriceProvider):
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
                      if store.coverage == "offers_only"}
            try:
                rows = remembered_rows(self.database, places, now=self.now or datetime.now(UTC))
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

    def _product(self, store, account, row):
        observed = row["observed_at"]
        product = self.base.own._product_from_row({
            **row, "id": f"{row['id']}:ordinarie", "sale_price": row["regular_price"],
            "store_id": store.store_id, "store_name": store.name, "chain": "ica",
            "coverage": "partial_catalog", "price_context_type": "physical_store",
            "source_channel": "offers", "external_store_id": account,
            "source_snapshot_id": row["catalog_snapshot_id"], "source_observed_at": observed.isoformat()})
        if product is None or product.price != row["regular_price"] or product.offers:
            raise ValueError("stored ICA ordinary price was not projected exactly")
        return product.model_copy(update={"source_provenance": product.source_provenance.model_copy(
            update={"source_role": REMEMBERED_PRICE_ROLE, "price_context": "physical_store"})})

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
        return {**self.base.report(), "ica_ordinary_prices": self.diagnostics}

    async def aclose(self):
        await self.base.aclose()
