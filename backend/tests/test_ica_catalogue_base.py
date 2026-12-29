"""ICA's whole ranges for the municipalities that the collection queue serves (owner decision 2026-12-29)."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from app.services.ica_catalogue_base import close_for_build
from app.services.primat_ica_catalog import CatalogStore
from app.services.production_price_universe_build import _load_external_cache
from sqlalchemy import select
from sqlalchemy.orm import Session

from grocery_data.app.domain import Chain, SourceStore
from grocery_data.app.services.closed_provider_context_activation import (
    activate_closed_primat_context_links,
)
from grocery_data.app.storage import create_database_engine, create_schema
from grocery_data.app.storage.models import ProviderStoreIdentityMappingModel, StoreContextLinkModel

NOW = datetime.now(UTC).replace(microsecond=0)
READ = NOW - timedelta(days=2)
# Postal towns in the municipality of Stockholm. Only the account number says which shop it is.
TOWNS = {"1003417": "Stockholm", "1003618": "Bromma", "1009999": "Solna"}


def shop(number, **changes):
    """One row of Primat's /stores, as its public description says."""
    return {"chain": "ica", "store_id": number, "second_number": None, "name": f"ICA Kvantum {number}",
            "address": f"Gatan {number[-2:]}", "postcode": "16830", "city": TOWNS.get(number, "Stockholm"),
            "coordinates": {"latitude": 59.33, "longitude": 17.95}, "available": True, "tier": "full",
            "confirmed_at": NOW.isoformat(), **changes}


def official(*numbers):
    return {number: SourceStore(chain=Chain.ICA, external_id=number, name=f"ICA Kvantum {number}",
                                address=f"Gatan {number[-2:]}", postal_code="16830", city=TOWNS[number],
                                coverage="offers_only", raw_reference=f"locator#accountNumber={number}",
                                source_fields={"official_store_url": f"https://www.ica.se/butiker/{number}/"})
            for number in numbers}


def read_by_the_job(path, number, products=3, **changes):
    """What a finished round leaves in the catalogue."""
    catalog = CatalogStore(path)
    catalog.save_stores([shop(number, **changes)], NOW)
    catalog.save_round(f"ica:{number}", municipality_code="0180", completed_at=READ.isoformat(), rows=products)
    for n in range(products):
        catalog.upsert_rows([{"chain": "ica", "store_id": number, "product_id": f"p{n}", "name": f"Mjölk {n} 1l Arla",
                              "category": "Mejeri & Ost > Mjölk", "price": 14.9 + n, "available": True}], READ)
        catalog.save_meta("ica", f"p{n}", {"name": f"Mjölk {n}", "amount": 1, "unit": "l"}, READ)
    catalog.commit()
    catalog.close()


@pytest.fixture
def place(tmp_path):
    database = tmp_path / "live.sqlite"
    engine = create_database_engine(f"sqlite:///{database.as_posix()}")
    create_schema(engine)
    engine.dispose()

    def close(shops, register, **changes):
        return close_for_build(**{
            "catalogue": tmp_path / "catalog.sqlite", "database_url": f"sqlite:///{database.as_posix()}",
            "city": "Stockholm", "postal_code": "11122", "shops": [f"ica:{n}" for n in shops],
            "official": official(*register), "output": tmp_path / "ica.json", "max_age_hours": 87600.0,
            "minimum_products": 2, **changes})

    close.database, close.catalogue = database, tmp_path / "catalog.sqlite"
    return close


def links(database, model):
    engine = create_database_engine(f"sqlite:///{database.as_posix()}")
    try:
        with Session(engine) as session:
            return [{c.name: getattr(row, c.name) for c in model.__table__.columns} for row in session.scalars(select(model))]
    finally:
        engine.dispose()


def take_into_use(close, path):
    engine = create_database_engine(f"sqlite:///{close.database.as_posix()}")
    try:
        with Session(engine) as session, session.begin():
            return activate_closed_primat_context_links(session, path, require_complete=True)
    finally:
        engine.dispose()


def load(close, path, numbers):
    return _load_external_cache(path, database=close.database, city="Stockholm", postal_code="11122",
                                max_age_hours=87600.0, now=datetime.now(UTC), external_store_ids=frozenset(numbers))


def test_a_shop_in_another_postal_town_gets_its_prices_through_icas_own_number(place):
    for number in ("1003417", "1003618"):
        read_by_the_job(place.catalogue, number)
    closed = place(["1003417", "1003618"], ["1003417", "1003618"])
    assert closed.shops == {"ica:1003417": 3, "ica:1003618": 3} and closed.left_out == {}
    data = json.loads(closed.path.read_text(encoding="utf-8"))
    assert {s["store_id"]: s["city"] for s in data["stores"]} == {"ica:1003417": "Stockholm", "ica:1003618": "Bromma"}
    assert {(p["name"], p["price"]) for p in data["products"]} == {("Mjölk 0", 14.9), ("Mjölk 1", 15.9), ("Mjölk 2", 16.9)}
    # Prices are as old as the round, never as new as the list of shops.
    assert datetime.fromisoformat(data["captured_at"]) == READ
    # Not usable for anything before the refresh has taken the cache into use.
    assert not any(row["basket_eligible"] for row in links(place.database, StoreContextLinkModel))
    assert take_into_use(place, closed.path).status == "activated"
    provider, chains = load(place, closed.path, ["1003417", "1003618"])
    assert chains == {Chain.ICA} and provider is not None


def test_only_what_ica_places_in_the_municipality_and_primat_has_whole_is_used(place):
    read_by_the_job(place.catalogue, "1003417")
    read_by_the_job(place.catalogue, "1009999")  # Primat's position says Stockholm, ICA says another municipality.
    read_by_the_job(place.catalogue, "1003618", products=1)
    closed = place(["1003417", "1009999", "1003618"], ["1003417", "1003618"])
    assert list(closed.shops) == ["ica:1003417"]
    assert closed.left_out == {"ica:1009999": "not_in_icas_own_register", "ica:1003618": "too_few_products"}


def test_no_cache_when_no_shop_can_be_used(place):
    read_by_the_job(place.catalogue, "1003417", tier="offers_only")
    closed = place(["1003417"], ["1003417"])
    assert closed.path is None and closed.left_out == {"ica:1003417": "not_a_whole_range"}


def test_a_shop_that_changed_at_primat_is_left_out_until_someone_has_looked(place):
    for number in ("1003417", "1003618"):
        read_by_the_job(place.catalogue, number)
    first = place(["1003417", "1003618"], ["1003417", "1003618"])
    take_into_use(place, first.path)
    read_by_the_job(place.catalogue, "1003618", name="Något annat", address="Flyttvägen 1")
    second = place(["1003417", "1003618"], ["1003417", "1003618"])
    assert list(second.shops) == ["ica:1003417"] and second.left_out == {"ica:1003618": "mapping_drift"}
    assert {r["provider_store_id"]: r["status"] for r in links(place.database, ProviderStoreIdentityMappingModel)} == {
        "1003417": "verified", "1003618": "mapping_drift"}
    take_into_use(place, second.path)
    load(place, second.path, ["1003417", "1003618"])


def test_the_next_shop_joins_and_the_first_keeps_its_place(place):
    read_by_the_job(place.catalogue, "1003417")
    take_into_use(place, place(["1003417"], ["1003417", "1003618"]).path)
    read_by_the_job(place.catalogue, "1003618")
    closed = place(["1003417", "1003618"], ["1003417", "1003618"])
    assert len(closed.shops) == 2 and take_into_use(place, closed.path).activated == 2
    assert all(row["basket_eligible"] for row in links(place.database, StoreContextLinkModel))


def test_a_list_is_still_built_when_ica_no_longer_places_a_shop_there(place):
    for number in ("1003417", "1003618"):
        read_by_the_job(place.catalogue, number)
    closed = place(["1003417", "1003618"], ["1003417", "1003618"])
    take_into_use(place, closed.path)
    provider, _chains = load(place, closed.path, ["1003417"])
    assert provider is not None


def test_saved_rows_are_read_without_any_way_to_ask_primat(place):
    from app.services.ica_catalogue_base import _SavedRows

    reader = _SavedRows("snapshot", NOW)
    with pytest.raises(RuntimeError, match="without asking"):
        import asyncio

        asyncio.run(reader._request("GET", "/stores"))


def test_an_older_catalogue_gets_the_shops_facts_at_the_next_run(tmp_path):
    import sqlite3

    path = tmp_path / "old.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE stores(store_id TEXT PRIMARY KEY, name TEXT, city TEXT, tier TEXT, seen_at TEXT)")
        db.execute("INSERT INTO stores VALUES ('ica:1003417','ICA','Stockholm','full',?)", (NOW.isoformat(),))
    db.close()
    catalog = CatalogStore(path)
    assert catalog.db.execute("SELECT store_json FROM stores").fetchone() == (None,)
    catalog.save_stores([shop("1003417")], NOW)
    assert json.loads(catalog.db.execute("SELECT store_json FROM stores").fetchone()[0])["postcode"] == "16830"
    catalog.close()
