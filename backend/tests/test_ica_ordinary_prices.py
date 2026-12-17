"""Ordinary prices remembered from an ICA shop's campaigns (owner decision 2026-12-17). Synthetic rows."""
import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from app.models import SourceProvenance, Store
from app.providers.ica_ordinary_prices import IcaOrdinaryPriceProvider, remembered_rows
from app.providers.own import OwnGroceryPriceProvider
from app.services.store_picks import products_catalogue

from backend.tests.test_personal_planning_v2 import NOW as PLAN_DAY
from backend.tests.test_store_map import deal, milk_dinner, prepared, product, run
from grocery_data.app.domain.campaign_validity import (
    REMEMBERED_PRICE_ROLE,
    is_remembered_price,
    remembered_price_label,
)

NOW = datetime(2026, 12, 17, 10, tzinfo=UTC)
COLUMNS = ("id", "store_external_id", "gtin", "name", "brand", "category_path", "canonical_food", "product_role",
           "product_form", "semantic_confidence", "sale_model", "quantity_confidence", "package_quantity",
           "package_unit", "usable_quantity", "usable_unit", "sale_unit", "observed_at", "catalog_snapshot_id",
           "source_product_id")


def database(path, rows):
    with sqlite3.connect(path) as db:
        db.execute(f"CREATE TABLE products ({', '.join(COLUMNS)})")
        db.execute("CREATE TABLE source_products (id, source_fields)")
        db.execute("CREATE TABLE catalog_snapshots (id, state, chain, coverage, parser_version, scope_key)")
        for n, row in enumerate(rows):
            row = dict(row)
            fields = {"variant_count": 1, "verified_store_scope": True,
                      "purchase_terms": {"identity_scope": "product", "critical_blockers": [],
                                         "deposit_status": "not_applicable", **row.pop("terms", {})},
                      "price_evidence": {"reference_regular": row.pop("price", "29.35"),
                                         "reference_label": "stores.regularPrice"}, **row.pop("fields", {})}
            days, state = row.pop("days", 0), row.pop("state", "promoted")
            values = {"id": f"p{n}", "store_external_id": "1", "gtin": "7310865004703", "name": "Vispgrädde",
                      "brand": "Arla", "category_path": '["Mejeri"]', "semantic_confidence": "high",
                      "sale_model": "fixed_package", "quantity_confidence": "exact", "package_quantity": 500,
                      "package_unit": "ml", "usable_quantity": 500, "usable_unit": "ml", "sale_unit": "st",
                      "observed_at": (NOW - timedelta(days=days)).isoformat(), "catalog_snapshot_id": f"s{n}",
                      "source_product_id": f"sp{n}", **row}
            db.execute(f"INSERT INTO products VALUES ({','.join('?' * len(COLUMNS))})",
                       [values.get(c) for c in COLUMNS])
            db.execute("INSERT INTO source_products VALUES (?, ?)", (f"sp{n}", json.dumps(fields)))
            db.execute("INSERT INTO catalog_snapshots VALUES (?, ?, 'ica', 'offers_only', 'ica-parser-v9', ?)",
                       (f"s{n}", state, "lund:ica:1:offer-rows"))
    return path


def test_the_newest_price_is_kept_per_shop_and_barcode(tmp_path):
    path = database(tmp_path / "ica.sqlite", [
        {"days": 1, "price": "31.50"}, {"days": 40, "price": "29.35"}, {"days": 3, "store_external_id": "2"},
        {"days": 0, "store_external_id": "3"}])
    found = remembered_rows(path, {"1", "2"}, now=NOW)
    assert {k: [r["regular_price"] for r in v] for k, v in found.items()} == {"1": [31.5], "2": [29.35]}


@pytest.mark.parametrize("row", [
    {"days": 61}, {"days": 15, "category_path": '["Frukt & Grönt"]'}, {"state": "rejected"}, {"price": None},
    {"price": "0"}, {"gtin": None}, {"sale_model": "sold_by_weight"}, {"quantity_confidence": "estimated"},
    {"fields": {"variant_count": 2}}, {"fields": {"verified_store_scope": False}},
    {"terms": {"identity_scope": "campaign_group"}}, {"terms": {"critical_blockers": ["x"]}},
    {"terms": {"deposit_status": "estimated_separately"}},
])
def test_an_old_or_uncertain_price_is_not_used(tmp_path, row):
    assert remembered_rows(database(tmp_path / "ica.sqlite", [row]), {"1"}, now=NOW) == {}


class Campaigns:
    """The campaign source after it has proven the shops' identities."""

    def __init__(self, *places, listed=()):
        self.places, self.listed = {s.physical_store_external_id: s for s in places}, list(listed)
        self.own = OwnGroceryPriceProvider("http://test", include_offers_only=True,
                                           include_conditional_offer_products=True)

    async def find_stores(self, postal): return self.listed
    async def get_store_products(self, store): return []
    async def search_products(self, query, stores): return []
    async def get_offers(self, store): return []
    def report(self): return {}


def shop(identity="1", coverage="offers_only"):
    return Store(store_id=f"context:ica:{identity}", name="ICA Nära Test", chain="ica", city="Lund",
                 physical_store_external_id=identity, price_context_type="physical_store", coverage=coverage)


async def test_a_shop_without_current_campaigns_keeps_its_ordinary_prices(tmp_path):
    path = database(tmp_path / "ica.sqlite", [{"days": 20}, {"store_external_id": "2"}])
    provider = IcaOrdinaryPriceProvider(Campaigns(shop(), shop("2", "full_catalog")), database=path, now=NOW)
    assert [s.store_id for s in await provider.find_stores("22350")] == ["context:ica:1"]
    (row,) = await provider.get_store_products("context:ica:1")
    assert (row.price, row.effective_price, row.offers, row.package_quantity) == (29.35, 29.35, [], 500)
    assert row.source_provenance.source_observed_at == NOW - timedelta(days=20)
    assert row.source_provenance.provider_store_id == "1" and row.source_provenance.source_snapshot_id == "s0"
    assert remembered_price_label(row) == "Ordinarie pris, sett 27/11"
    # A shop with a collected catalogue gets nothing from here.
    assert not await provider.get_store_products("context:ica:2")


async def test_a_listed_shop_is_not_listed_twice_and_a_broken_source_changes_nothing(tmp_path):
    path = database(tmp_path / "ica.sqlite", [{}])
    assert len(await IcaOrdinaryPriceProvider(Campaigns(shop(), listed=[shop()]), database=path, now=NOW)
               .find_stores("22350")) == 1
    broken = IcaOrdinaryPriceProvider(Campaigns(shop(), listed=[shop()]), database=tmp_path / "none", now=NOW)
    assert len(await broken.find_stores("22350")) == 1
    assert broken.diagnostics["evidence"]["status"] == "error"


def remembered(row, days=30):
    return row.model_copy(update={"source_provenance": SourceProvenance(
        source_provider="own", source_channel="offers", source_snapshot_id="v2-frozen", source_role=REMEMBERED_PRICE_ROLE,
        source_observed_at=PLAN_DAY - timedelta(days=days), store_id=row.store_id, chain="ica")})


def test_the_shop_still_counts_as_a_campaign_shop():
    milk = remembered(product("Mjölk", 1000, "ml", 15, store="ica"))
    area = prepared(milk, product("Grädde", 500, "ml", 30, store="ica", offers=[deal(20)]))
    assert is_remembered_price(next(p for p in area.universe.products if p.name == "Mjölk"))
    only = prepared(milk)
    assert not products_catalogue(only, "ica")
    usable, _, _ = only._context_partition(now=datetime.now(UTC), stale_age_hours=48)
    assert "ica" in usable


def test_the_plan_buys_it_at_that_price_and_says_when_it_was_seen():
    plan = run(prepared(remembered(product("mjölk 3 %", 1000, "ml", 15, store="ica"))), milk_dinner())
    item, seen = plan.optimized_basket.stores[0].items[0], PLAN_DAY - timedelta(days=30)
    assert (item.total_price, item.offer_description) == (15, f"Ordinarie pris, sett {seen.day}/{seen.month}")
