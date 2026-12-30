"""Hemköp Solna Centrum borrows Hemköp Sundbyberg's ordinary prices (owner decision 2026-12-30). Synthetic rows."""
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from types import SimpleNamespace

import httpx
import pytest
from app.models import OfferMetadata, Product, SourceProvenance, Store
from app.providers.hemkop_nearby_base import HemkopNearbyBaseProvider
from app.providers.own import OwnGroceryPriceProvider

from grocery_data.app.domain.campaign_validity import REMEMBERED_PRICE_ROLE
from grocery_data.app.domain.hemkop_nearby_base import borrowed

SEEN = datetime(2026, 12, 29, 21, tzinfo=UTC)
CENTRUM = "context:hemkop:centrum"


def item(name, price, *, store="own-4168", offers=(), article=None, channel="catalog", role="basket", **changes):
    return Product(**{
        "product_id": name.lower(), "name": name, "canonical_name": name.lower(), "category": "Mejeri", "chain": "hemkop",
        "store_id": store, "store_name": "Hemköp", "package_quantity": 500, "package_unit": "ml", "usable_quantity": 500,
        "usable_unit": "ml", "quantity_confidence": "exact", "sale_model": "fixed_package", "price": price,
        "effective_price": price or offers[0].price, "offers": list(offers), "price_context_type": "online_store",
        "source_provenance": SourceProvenance(
            source_provider="own", source_channel=channel, source_snapshot_id="range-4168", source_observed_at=SEEN,
            source_role=role, provider_store_id="4168", price_context="online_store", retailer_product_id=article,
            retailer_id_namespace="hemkop:public-product" if article else None)} | changes)


def deal(price, packages=1):
    return OfferMetadata(kind="multipack" if packages > 1 else "campaign", description="Kampanj", price=price,
                         required_packages=packages, valid_from=date(2026, 12, 28), valid_to=date(2027, 1, 3))


def centrum(**changes):
    return Store(**{"store_id": CENTRUM, "name": "Hemköp Solna Centrum", "chain": "hemkop", "city": "Solna",
                    "postal_code": "17145", "address": "Postgången 40", "physical_store_external_id": "4138",
                    "source_store_id": "4138", "price_context_type": "physical_store", "coverage": "offers_only",
                    "tier": "offers_only", **changes})


class Shops:
    """The campaign providers below it: Solna's shops and what they show themselves."""

    def __init__(self, stores=(), products=()):
        self.stores, self.products = list(stores), list(products)

    async def find_stores(self, postal): return self.stores
    async def get_store_products(self, store): return [p for p in self.products if p.store_id == store]
    async def search_products(self, query, stores): return [p for p in self.products if p.store_id in stores]
    async def get_offers(self, store): return [p for p in await self.get_store_products(store) if p.offers]
    def report(self): return {}


class Range:
    """Sundbyberg's collected range in the build's closed database."""

    def __init__(self, *products, found=True):
        self.products, self.found = list(products), found

    async def exact_store_catalogue(self, chain, shop, *, city):
        assert (chain, shop, city) == ("hemkop", "4168", "Sundbyberg")
        lineage = SourceProvenance(source_provider="own", source_channel="catalog", source_snapshot_id="range-4168",
                                   source_observed_at=SEEN, provider_store_id="4168")
        return [Store(store_id="own-4168", name="Hemköp Sundbyberg Sturegatan", chain="hemkop", city="Sundbyberg",
                      source_store_id="4168", source_provenance=lineage)] if self.found else []

    async def get_store_products(self, store): return self.products
    def release_products(self): pass


def provider(tmp_path, base, own, shops=("4138", "4607")):
    path = tmp_path / "closed.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE products (id, external_product_id, catalog_snapshot_id)")
        db.executemany("INSERT INTO products VALUES (?, ?, 'range-4168')", [(p.product_id, f"{p.product_id}_ST") for p in own.products])
    official = {shop: SimpleNamespace(name="Hemköp Solna Centrum", city="Solna", address="Postgången 40", postal_code="171 45",
                                      latitude=59.36, longitude=18.0) for shop in shops}
    return HemkopNearbyBaseProvider(base, own, database=path, shops=official)


def test_only_solna_centrum_borrows():
    assert {k: v.shop for k, v in borrowed(["4138", "4607", "4647", "4655", "4168"]).items()} == {"4138": "4168"}


async def test_the_borrowed_price_says_whose_it_is_and_brings_no_campaigns(tmp_path):
    huvudsta = centrum(store_id="context:hemkop:huvudsta", physical_store_external_id="4607", source_store_id="4607")
    borrowing = provider(tmp_path, Shops([centrum(), huvudsta]), Range(item("Mjölk", 15.5, offers=[deal(9)], member_price=8), item("Ost", None, offers=[deal(50)])))
    stores = {s.store_id: s for s in await borrowing.find_stores("17145")}
    assert stores["context:hemkop:huvudsta"] == huvudsta and len(stores) == 2
    shop = stores[CENTRUM]
    assert (shop.coverage, shop.price_label, shop.name) == ("full_online_catalog", "Ungefärligt pris från Hemköp Sundbyberg", "Hemköp Solna Centrum")
    assert shop.source_provenance.approximate_from == "Hemköp Sundbyberg" and shop.source_provenance.source_observed_at == SEEN
    (milk,) = await borrowing.get_store_products(CENTRUM)  # A campaign without an ordinary price is not borrowed.
    assert (milk.price, milk.effective_price, milk.member_price, milk.offers) == (15.5, 15.5, None, [])
    assert (milk.store_id, milk.store_name, milk.price_context_type) == (CENTRUM, "Hemköp Solna Centrum", "physical_store")
    lineage = milk.source_provenance
    assert (lineage.approximate_from, lineage.provider_store_id, lineage.source_snapshot_id, lineage.source_role) == (
        "Hemköp Sundbyberg", "4168", "range-4168", "basket")  # Facts and reviews of the article still apply.
    assert await borrowing.get_store_products("context:hemkop:huvudsta") == [] == await borrowing.get_offers(CENTRUM)


async def test_the_shops_own_prices_win(tmp_path):
    own = [item("Grädde", 16.98, store=CENTRUM, article="grädde_ST", channel="offers", role=REMEMBERED_PRICE_ROLE),
           item("Grädde", None, store=CENTRUM, article="grädde_ST", channel="offers", offers=[deal(12)], product_id="kampanj"),
           item("Smör", None, store=CENTRUM, article="smör_ST", channel="offers", offers=[deal(40)]),
           item("Yoghurt", None, store=CENTRUM, article="yoghurt_ST", channel="offers", offers=[deal(50, 2)]),
           item("Läsk", None, store=CENTRUM, channel="offers", offers=[deal(20)])]
    borrowing = provider(tmp_path, Shops([centrum()], own), Range(
        item("Grädde", 15.0), item("Smör", 39.9), item("Yoghurt", 29.9), item("Läsk", 18.0), item("Mjölk", 15.5)))
    await borrowing.find_stores("17145")
    rows = await borrowing.get_store_products(CENTRUM)
    assert rows[:5] == own
    # Cream has an ordinary price of the shop's own, and butter's campaign is dearer than the borrowed
    # price, which therefore is wrong. A campaign of several sorts says nothing about one article.
    assert {p.name: p.price for p in rows[5:]} == {"Yoghurt": 29.9, "Läsk": 18.0, "Mjölk": 15.5}
    assert borrowing.report()["hemkop_nearby_base"]["shops"]["4138"]["left_out_for_the_shops_own"] == 2


async def test_a_shop_without_campaigns_is_placed_by_hemkops_register(tmp_path):
    borrowing = provider(tmp_path, Shops(), Range(item("Mjölk", 15.5)))
    (shop,) = await borrowing.find_stores("17145")
    assert (shop.name, shop.postal_code, shop.physical_store_external_id) == ("Hemköp Solna Centrum", "17145", "4138")
    assert shop.store_id.startswith("context:hemkop:")
    assert [p.name for p in await borrowing.get_store_products(shop.store_id)] == ["Mjölk"]


@pytest.mark.parametrize("own", [Range(found=False), Range(), Range(item("Mjölk", 15.5, store="another"))])
async def test_without_the_source_only_this_shop_is_without_ordinary_prices(tmp_path, own):
    campaign = item("Grädde", None, store=CENTRUM, channel="offers", offers=[deal(12)])
    borrowing = provider(tmp_path, Shops([centrum()], [campaign]), own)
    assert await borrowing.find_stores("17145") == [centrum()]
    assert await borrowing.get_store_products(CENTRUM) == [campaign]
    assert borrowing.report()["hemkop_nearby_base"]["shops"]["4138"]["status"] == "source_unavailable"


async def test_a_range_of_its_own_ends_the_borrowing(tmp_path):
    web = centrum(store_id="own-4138", price_context_type="online_store", coverage="full_online_catalog")
    borrowing = provider(tmp_path, Shops([centrum(), web]), Range(item("Mjölk", 15.5)))
    assert await borrowing.find_stores("17145") == [centrum(), web]
    assert await borrowing.get_store_products("own-4138") == []


async def test_the_other_shop_is_found_by_its_exact_number():
    def row(**changes):
        return {"id": "s1", "external_id": "4168", "chain": "hemkop", "name": "Hemköp Sundbyberg Sturegatan", "city": "Sundbyberg",
                "postal_code": "17231", "address": "Sturegatan 5", "coverage": "full_online_catalog", "active": True,
                "price_context_type": "online_store", "physical_store_external_id": "4168", "snapshot_id": "range-4168",
                "connector_status": "healthy", "data_age_hours": 1, "observed_at": datetime.now(UTC).isoformat()} | changes

    rows = [row(), row(id="s2", external_id="4608", physical_store_external_id="4608"), row(id="s3", chain="willys"),
            row(id="s4", coverage="offers_only"), row(id="s5", active=False)]
    asked = []

    def answer(request):
        asked.append(request.url.params.get("city"))
        return httpx.Response(200, json={"items": rows})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer), base_url="https://own.example/") as client:
        own = OwnGroceryPriceProvider("https://own.example", client=client, municipal_hemkop_stores={})
        assert [s.store_id for s in await own.exact_store_catalogue("hemkop", "4168", city="Sundbyberg")] == ["s1"]
        assert not await own.exact_store_catalogue("hemkop", "4138", city="Sundbyberg")
    assert asked == ["Sundbyberg", "Sundbyberg"]
