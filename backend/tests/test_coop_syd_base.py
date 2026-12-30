"""Explicit owner policy, exact public destinations and ordinary checkout."""

import json
from copy import deepcopy
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path

import pytest
from app.errors import PriceProviderError
from app.models import OfferMetadata, Product, SourceProvenance, Store
from app.providers.coop_syd_base import CoopSydBaseProvider, assigned_stores
from app.providers.federated import FederatedGroceryPriceProvider

from grocery_data.app.domain import coop_syd_base as table
from grocery_data.tests.test_coop_municipality import inventory as real_inventory

EVIDENCE = Path(table.__file__).parents[1] / "connectors/coop/fixtures/stora_coop_webshops_2026_12_30.json"
OBSERVED = datetime(2026, 10, 29, 9, tzinfo=UTC)
_inventory = lru_cache(maxsize=2)(real_inventory)


def inventory(code, city):
    return deepcopy(_inventory(code, city))


def product(**updates):
    fields = {
        "product_id": "source-milk", "name": "Mjölk", "canonical_name": "mjölk", "category": "Mejeri",
        "store_id": "online-local", "store_name": "Coop Online Syd", "chain": "coop",
        "gtin": "7300156578167", "package_quantity": 1500, "package_unit": "ml",
        "usable_quantity": 1500, "usable_unit": "ml", "quantity_confidence": "exact",
        "sale_model": "fixed_package", "price": 15.5, "effective_price": 9,
        "member_price": 9, "offers": [OfferMetadata(kind="member", description="Online member",
            member_program="coop", price=9, max_quantity=1,
            valid_from=date(2026, 10, 26), valid_to=date(2026, 11, 1))],
        "source_provenance": SourceProvenance(
            source_provider="own", source_channel="catalog", source_snapshot_id="real-source",
            source_observed_at=OBSERVED, provider_store_id="730400",
            price_context="online_fulfillment", chain="coop",
        ),
    }
    return Product(**(fields | updates))


class Provider:
    def __init__(self, stores=(), products=None):
        self.stores, self.products = list(stores), products or {}

    def release_products(self):
        pass

    async def find_stores(self, postal):
        return self.stores

    async def exact_online_context(self, chain, context_id, *, city):
        return [s for s in self.stores if s.chain == chain and s.source_store_id == context_id]

    async def get_store_products(self, store):
        assert store in {s.store_id for s in self.stores}
        return self.products.get(store, [])

    async def search_products(self, query, stores):
        return [p for s in stores for p in self.products.get(s, [])]

    async def get_offers(self, store):
        return [p for p in self.products.get(store, []) if p.offers]

    def report(self):
        return {}


def source():
    p = product()
    store = Store(store_id="online-local", name="Coop Online Syd", chain="coop", city="Lund",
                  source_store_id="730400", price_context_type="online_fulfillment",
                  coverage="full_online_catalog", source_provenance=p.source_provenance)
    return Provider([store], {store.store_id: [p, product(product_id="no-base", price=None)]})


def physical(official):
    s = Store(store_id="temporary", chain="coop", name=official["name"], city=official["city"],
              address=official["address"], postal_code=official["postal_code"],
              physical_store_external_id=official["external_id"],
              price_context_type="physical_store", coverage="offers_only")
    return s.model_copy(update={"store_id": FederatedGroceryPriceProvider._context_id(s)})


@pytest.mark.parametrize("code,city,expected", [
    ("1281", "Lund", {"2696"}), ("1280", "Malmö", {"3850", "3853"}),
])
@pytest.mark.parametrize("has_campaign", [False, True])
@pytest.mark.parametrize("native_product_id", [False, True])
@pytest.mark.slow
async def test_one_physical_checkout_ordinary_source_and_unchanged_campaign(code, city, expected, has_campaign, native_product_id):
    inv = inventory(code, city)
    targets = assigned_stores(inv)
    assert set(targets) == expected
    official = next(iter(targets.values()))
    shop = physical(official)
    campaign = product(product_id="physical-offer", store_id=shop.store_id, store_name=shop.name,
                       price=None, member_price=None, offers=[OfferMetadata(
                           kind="campaign", description="Physical campaign", price=12, max_quantity=2,
                           valid_from=date(2026, 10, 26), valid_to=date(2026, 11, 1),
                       )])
    base = Provider([shop] if has_campaign else [], {shop.store_id: [campaign]} if has_campaign else {})
    own = source()
    if native_product_id:
        own.products["online-local"] = [p.model_copy(update={
            "source_provenance": p.source_provenance.model_copy(update={
                "provider_store_id": "online-local", "price_context": None,
            }),
        }) for p in own.products["online-local"]]
    provider = CoopSydBaseProvider(base, own, inventory=inv)
    stores = await provider.find_stores("22350" if city == "Lund" else "21120")
    assert len(stores) == len(expected) and len({s.store_id for s in stores}) == len(stores)
    for target in stores:
        assert target.price_label == "Ordinarie pris"
        assert target.price_semantics == "online_price"
        assert target.price_context_type == "physical_store"
        rows = await provider.get_store_products(target.store_id)
        projected = [p for p in rows if p.source_provenance.source_role == "owner_assigned_base_price"]
        assert len(projected) == 1
        p = projected[0]
        assert (p.price, p.effective_price, p.member_price, p.offers, p.promotion_groups) == (15.5, 15.5, None, [], ())
        assert p.package_quantity == 1500 and p.gtin == "7300156578167"
        assert p.source_provenance.provider_store_id == "730400"
        assert p.source_provenance.source_snapshot_id == "real-source"
        assert p.source_provenance.source_observed_at == OBSERVED
        assert p.source_provenance.price_context == "online_fulfillment"
        assert p.store_id == target.store_id and p.store_name == target.name
        assert await provider.search_products("mjölk", [target.store_id]) == rows
        if has_campaign and target.store_id == shop.store_id:
            assert rows[0] is campaign
            assert (await provider.get_offers(target.store_id))[0] is campaign
            assert rows[0].offers[0].max_quantity == 2
        else:
            assert await provider.get_offers(target.store_id) == []
    assert len(await provider.find_stores("22350")) == len(stores)


async def test_smaller_coop_is_not_assigned_and_online_prices_remain_a_separate_source():
    inv = inventory("1281", "Lund")
    small = physical(next(r["store"] for r in inv["stores"] if r["store"]["external_id"] == "3839"))
    online = source().stores[0]
    base = Provider([small, online])
    provider = CoopSydBaseProvider(base, source(), inventory=inv)
    result = await provider.find_stores("22350")
    assert small in result and online in result
    assert small.coverage == "offers_only" and small.price_label is None
    assert await provider.get_store_products(small.store_id) == []


async def test_piece_checkout_cannot_retain_an_online_discount():
    own = source()
    own.products["online-local"] = [product(sale_model="sold_by_piece", piece_price=9)]
    provider = CoopSydBaseProvider(Provider(), own, inventory=inventory("1281", "Lund"))
    stores = await provider.find_stores("22350")
    p = (await provider.get_store_products(stores[0].store_id))[0]
    assert p.piece_price == p.price == p.effective_price == p.sale_price == 15.5
    assert p.offers == [] and p.member_price is None


@pytest.mark.parametrize("change", ["ledger", "unknown_municipality", "wrong_source", "duplicate_source", "foreign_product"])
async def test_no_assignment_for_unverified_destination_or_source(change):
    inv = inventory("1281", "Lund")
    row = next(r for r in inv["stores"] if r["store"]["external_id"] == "2696")
    own = source()
    if change == "ledger":
        row["store"]["source_fields"]["ledger_account_number"] = "wrong"
    elif change == "unknown_municipality":
        row["geographic_evidence"]["status"] = "unknown"
    elif change == "wrong_source":
        own.stores = [own.stores[0].model_copy(update={"source_store_id": "730500"})]
    elif change == "duplicate_source":
        own.stores *= 2
    else:
        own.products["online-local"][0] = product(source_provenance=product().source_provenance.model_copy(
            update={"provider_store_id": "foreign-store"}))
    with pytest.raises((ValueError, PriceProviderError)):
        provider = CoopSydBaseProvider(Provider(), own, inventory=inv)
        await provider.find_stores("22350")


STOCKHOLM = {"3706": "016041", "16170": "016170", "1958": "030500",
             "2207": "035000", "657": "252700", "2275": "256600"}


def webshop(context_id):
    p = product(store_id=f"online-{context_id}", source_provenance=product().source_provenance.model_copy(
        update={"provider_store_id": context_id, "source_snapshot_id": f"snap-{context_id}"}))
    store = Store(store_id=f"online-{context_id}", name=f"Coop online {context_id}", chain="coop",
                  city="Stockholm", source_store_id=context_id, price_context_type="online_fulfillment",
                  coverage="full_online_catalog", source_provenance=p.source_provenance)
    return store, p


@pytest.mark.slow
async def test_stockholm_each_store_is_priced_by_its_own_webshop_and_a_gap_stays_local():
    """Owner decision 2026-12-21; ledger account = the store's online context."""
    inv = inventory("0180", "Stockholm")
    targets = assigned_stores(inv)
    assert {identity: row["source_fields"]["ledger_account_number"]
            for identity, row in targets.items()} == STOCKHOLM
    shops = [webshop(ctx) for ctx in sorted(STOCKHOLM.values()) if ctx != "016170"]
    own = Provider([s for s, _p in shops], {s.store_id: [p] for s, p in shops})
    provider = CoopSydBaseProvider(Provider(), own, inventory=inv)
    stores = await provider.find_stores("11366")
    by_identity = {s.physical_store_external_id: s for s in stores}
    assert set(by_identity) == set(STOCKHOLM) - {"16170"}
    for identity, store in by_identity.items():
        rows = await provider.get_store_products(store.store_id)
        assert [r.source_provenance.provider_store_id for r in rows] == [STOCKHOLM[identity]]
        assert rows[0].source_provenance.source_snapshot_id == f"snap-{STOCKHOLM[identity]}"
        assert rows[0].product_id.endswith(":stora-syd:" + identity)
        assert (rows[0].price, rows[0].member_price, rows[0].offers) == (15.5, None, [])
    report = provider.report()["stora_coop_syd_base"]
    assert report["policy"] == "coop-own-webshop-base-v1"
    assert report["stores"]["16170"]["status"] == "source_unavailable"
    assert report["stores"]["3706"]["source_context_id"] == "016041"


@pytest.mark.slow
async def test_stockholm_webshop_never_prices_another_store():
    inv = inventory("0180", "Stockholm")
    store, p = webshop("016041")
    wrong = store.model_copy(update={"source_store_id": "035000"})
    provider = CoopSydBaseProvider(Provider(), Provider([wrong], {wrong.store_id: [p]}), inventory=inv)
    stores = await provider.find_stores("11366")
    assert "3706" not in {s.physical_store_external_id for s in stores}
    assert provider.report()["stora_coop_syd_base"]["stores"]["3706"]["status"] == "source_unavailable"


def reviewed(monkeypatch, code):
    """An approved store list with this municipality's shops, from the evidence behind the table."""
    rows = [row for row in json.loads(EVIDENCE.read_text(encoding="utf-8"))["rows"] if row["municipality_code"] == code]
    monkeypatch.setattr("app.providers.coop_syd_base.approved_inventory", lambda inventory, *, include_xtra: {
        row["store_id"]: {"name": row["store_name"], "address": row["store_address"], "postal_code": row["store_postal_code"],
                          "city": "Orten", "source_fields": {"source_id_namespace": "coop-public-store-registry",
                                                             "ledger_account_number": row["ledger_account_number"]}}
        for row in rows})
    return {"area": {"municipality_code": code}}


async def test_shops_that_share_the_areas_webshop_get_its_prices_and_it_is_read_once(monkeypatch):
    """Owner decision 2026-12-30: Tomtebo in Umeå has no webshop of its own; Coop serves it from Ersboda's."""
    inv = reviewed(monkeypatch, "2480")
    shops, reads = [webshop("231400")], []

    class Counting(Provider):
        async def get_store_products(self, store):
            reads.append(store)
            return await super().get_store_products(store)

    own = Counting([s for s, _p in shops], {s.store_id: [p] for s, p in shops})
    provider = CoopSydBaseProvider(Provider(), own, inventory=inv)
    by_identity = {s.physical_store_external_id: s for s in await provider.find_stores("90422")}
    assert set(by_identity) == {"1437", "3516"} and reads == ["online-231400"]
    ids = set()
    for identity, store in by_identity.items():
        (row,) = await provider.get_store_products(store.store_id)
        assert row.source_provenance.provider_store_id == "231400" and row.store_name == store.name and row.price == 15.5
        ids.add(row.product_id)
        assert row.product_id.endswith(":stora-syd:" + identity)
    assert len(ids) == 2
    report = provider.report()["stora_coop_syd_base"]
    assert report["stores"]["232400"]["status"] == "source_unavailable"  # Avion's own is missing: only Avion waits.
    assert report["stores"]["3516"]["source_context_id"] == "231400"


async def test_helsingborgs_stora_coop_have_coop_online_syd(monkeypatch):
    provider = CoopSydBaseProvider(Provider(), source(), inventory=reviewed(monkeypatch, "1283"))
    stores = await provider.find_stores("25220")
    assert {s.physical_store_external_id for s in stores} == {"3852", "3854"}
    assert all("Syd" not in s.name and s.price_label == "Ordinarie pris" for s in stores)


async def test_own_finds_a_webshop_by_exact_id_without_a_pickup_link():
    """Real /stores rows for a webshop have no city, postal code or pickup link."""
    import httpx
    from app.providers.own import OwnGroceryPriceProvider

    def row(**updates):
        return {"id": "local-1", "chain": "coop", "external_id": "016041", "name": "Coop Hagastaden",
                "city": None, "postal_code": None, "coverage": "full_online_catalog",
                "price_context_type": "online_fulfillment", "physical_store_external_id": None,
                "price_semantics": "online_price", "active": True, "snapshot_id": "snap",
                "observed_at": datetime.now(UTC).isoformat(), "data_age_hours": 1,
                "connector_status": "healthy", "source_provider": "own", "source_channel": "catalog",
                "source_observed_at": datetime.now(UTC).isoformat(),
                "source_snapshot_id": "snap"} | updates

    rows = [row(), row(id="local-2", external_id="016042"), row(id="local-3", active=False),
            row(id="local-4", coverage="offers_only"), row(id="local-5", physical_store_external_id="3706")]
    client = httpx.AsyncClient(base_url="http://own.example", transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"stores": rows})))
    own = OwnGroceryPriceProvider(base_url="http://own.example", client=client)
    found = await own.exact_online_context("coop", "016041", city="Stockholm")
    assert [(s.store_id, s.source_store_id, s.city) for s in found] == [("local-1", "016041", "Stockholm")]
    assert found[0].source_provenance.provider_store_id == "016041"
    assert await own.exact_online_context("coop", "999999", city="Stockholm") == []
    await client.aclose()
