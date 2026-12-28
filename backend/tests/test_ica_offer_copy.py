"""The nightly copy of ICA's offers leaves out history the price build never reads (2026-12-28)."""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from app.providers.ica_area_offers import qualification_evidence
from app.providers.ica_ordinary_prices import remembered_rows

from deploy.scripts.storage_maintenance import sha256
from grocery_data.app.domain import Chain, RawFetch
from grocery_data.app.services import ica_offer_copy
from grocery_data.app.services.ica_offer_copy import copy_offers
from grocery_data.app.services.snapshot_retention import TOMBSTONE
from grocery_data.app.storage import (
    IcaDiscoveryEventModel,
    IcaProductRegistryModel,
    create_database_engine,
    create_schema,
    create_session_factory,
)
from grocery_data.app.storage.models import (
    CatalogSnapshotModel,
    CollectorRunModel,
    PriceObservationModel,
    PromotionModel,
    StoreModel,
)
from grocery_data.app.storage.repositories import RawSnapshotRepository
from grocery_data.tests.test_storage_core import _product, _source_product

NOW = datetime(2026, 12, 28, 5, tzinfo=UTC)
FIELDS = {"variant_count": 1, "verified_store_scope": True,
          "purchase_terms": {"identity_scope": "product", "critical_blockers": [], "deposit_status": "not_applicable"}}


class History:
    def __init__(self, session):
        self.session, self.number, self.latest = session, 0, {}
        self.store = {n: StoreModel(id=f"store-{n}", chain="ica", external_id=n, name=f"ICA {n}",
                                    coverage="offers_only", raw_reference="r") for n in "12"}
        session.add_all([*self.store.values(), IcaProductRegistryModel(
            id="seen", external_product_id="x", first_seen_at=NOW, last_seen_at=NOW, metadata_level="basic")])
        session.flush()

    def collect(self, days, shop, items, *, kind="offer-rows", state="promoted"):
        """One collection ``days`` ago; the newest published one of a shop is the active one."""
        self.number += 1
        name, at = f"s{self.number}", NOW - timedelta(days=days)
        published = state == "promoted"
        self.session.add(CollectorRunModel(id=f"run-{name}", chain="ica", scope={}, status="completed",
                                           connector_version="t", started_at=at, finished_at=at, successful=True))
        self.session.flush()
        previous = self.latest.get(shop) if published else None
        if previous is not None:
            previous.is_active = False
            self.session.flush()
        row = CatalogSnapshotModel(
            id=name, chain="ica", scope_key=f"lund:ica:{shop}:{kind}", coverage="offers_only", state=state,
            is_active=published, collector_run_id=f"run-{name}", connector_version="t",
            parser_version="ica-parser-v9", created_at=at,
            previous_active_snapshot_id=previous.id if previous is not None else None)
        self.session.add(row)
        self.session.flush()
        if published:
            self.latest[shop] = row
        raw = RawSnapshotRepository(self.session).record_fetch(RawFetch(
            chain=Chain.ICA, store_external_id=shop, kind="offers", method="GET", url=f"https://example.invalid/{name}",
            fetched_at=at, http_status=200, content_type="application/json", payload=name.encode(),
            connector_version="t"), catalog_snapshot_id=name, payload_location=f"raw/ica/{name}.json")
        for gtin, price, category in items:
            self.number += 1
            source = _source_product(self.session, snapshot_id=name, raw_id=raw.id, store_id=f"store-{shop}",
                                     observed_at=at, suffix=str(self.number))
            source.chain, source.store_external_id = Chain.ICA.value, shop
            source.gtin, source.external_product_id = gtin, f"{gtin}-{self.number}"
            source.source_fields = {**FIELDS, "price_evidence": {
                "reference_regular": price, "reference_label": "stores.regularPrice"}}
            product = _product(self.session, source_product=source, observed_at=at)
            product.chain, product.store_external_id, product.gtin = Chain.ICA.value, shop, gtin
            product.category_path = [category]
            seen = PriceObservationModel(
                catalog_snapshot_id=name, product_id=product.id, source_product_id=source.id,
                store_id=f"store-{shop}", raw_snapshot_id=raw.id, observed_at=at, sale_price=Decimal(10))
            self.session.add(seen)
            self.session.flush()
            self.session.add(PromotionModel(
                catalog_snapshot_id=name, source_product_id=source.id, product_id=product.id,
                store_id=f"store-{shop}", raw_snapshot_id=raw.id, price_observation_id=seen.id,
                offer_fingerprint=f"{self.number:064x}", type="price", parser_version="ica-parser-v9"))
            self.session.add(IcaDiscoveryEventModel(
                registry_product_id="seen", store_id=f"store-{shop}", source="offers_page", source_page="p",
                raw_snapshot_id=raw.id, observed_at=at, event_fingerprint=f"{self.number:064x}"))
        self.session.flush()
        return name


@pytest.fixture
def offers(tmp_path, monkeypatch):
    monkeypatch.setenv("PRICE_UNIVERSE_CACHE_ROOT", str(tmp_path / "universes"))
    database = tmp_path / "20261227T050000-aaaaaaaa.sqlite"
    engine = create_database_engine("sqlite:///" + database.as_posix())
    create_schema(engine)
    dry, fresh = "Skafferi", "Frukt & Grönt"
    names = {}
    with create_session_factory(engine)() as session:
        history = History(session)
        names["old, replaced"] = history.collect(55, "1", [("A", "10", dry)])
        names["old, only price"] = history.collect(50, "1", [("A", "11", dry), ("B", "20", dry), ("C", "5", fresh)])
        # Bananas sold as groceries once, then as fresh food: both can be the newest usable row.
        names["old, other shop"] = history.collect(45, "2", [("A", "12", dry), ("D", "7", dry)])
        names["never published"] = history.collect(40, "1", [("Z", "99", dry)], kind="offers", state="health_checked")
        names["refused"] = history.collect(20, "1", [("Z", "98", dry)], kind="offers", state="rejected")
        names["two weeks"] = history.collect(13, "2", [("D", "8", fresh), ("E", "6", fresh)])
        for days in (6, 5, 4, 1, 0):
            names[f"{days} days"] = history.collect(days, "1", [("A", "13", dry), ("F", "30", dry)])
            history.collect(days, "1", [("A", "13", dry)], kind="offers", state="health_checked")
            names[f"{days} days, other"] = history.collect(days, "2", [("G", "40", dry)])
        session.commit()
    engine.dispose()
    return database, tmp_path / "20261228T050000-bbbbbbbb.sqlite", names


def _rows(database, sql):
    with sqlite3.connect(database) as db:
        return db.execute(sql).fetchall()


def test_every_later_build_finds_the_same_prices(offers):
    source, target, _ = offers
    before = sha256(source)
    result = copy_offers(source, target, now=NOW)
    assert result["history"] == "trimmed" and sha256(source) == before
    assert qualification_evidence(target) == qualification_evidence(source) != {}
    seen = set()
    for days in (0, 1, 2, 5, 10, 14, 15, 20, 47, 54, 59, 60, 61):
        at = NOW + timedelta(days=days)
        expected = remembered_rows(source, {"1", "2"}, now=at)
        assert remembered_rows(target, {"1", "2"}, now=at) == expected
        seen.update((shop, row["gtin"], row["regular_price"]) for shop, rows in expected.items() for row in rows)
    # D is remembered as fresh first, then from the older row; Z was never published.
    assert {("2", "D", 8.0), ("2", "D", 7.0), ("1", "B", 20.0)} <= seen
    assert not any(gtin == "Z" for _, gtin, _ in seen)


def test_only_rows_nobody_reads_are_left_out(offers):
    source, target, names = offers
    copy_offers(source, target, now=NOW)
    left = {row[0] for row in _rows(target, "SELECT DISTINCT catalog_snapshot_id FROM products")}
    assert left.isdisjoint({names["old, replaced"], names["never published"]})
    assert {names[f"{days} days"] for days in (6, 5, 4, 1, 0)} <= left
    assert [row[0] for row in _rows(target, "SELECT gtin FROM products WHERE catalog_snapshot_id="
                                    f"'{names['old, only price']}'")] == ["B"]
    assert not _rows(target, "SELECT 1 FROM promotions WHERE catalog_snapshot_id="
                             f"'{names['old, only price']}'")
    # Every collection keeps its identity, times and raw page references.
    for table in ("collector_runs", "raw_snapshots", "stores", "ica_product_registry"):
        assert _rows(target, f"SELECT * FROM {table}") == _rows(source, f"SELECT * FROM {table}")
    columns = "id,scope_key,state,is_active,previous_active_snapshot_id,created_at"
    assert _rows(target, f"SELECT {columns} FROM catalog_snapshots") == _rows(
        source, f"SELECT {columns} FROM catalog_snapshots")
    retired = {row[0] for row in _rows(target, "SELECT id FROM catalog_snapshots WHERE "
                                               f"json_extract(metrics,'$.{TOMBSTONE}') IS NOT NULL")}
    assert names["old, replaced"] in retired and retired.isdisjoint(left)
    assert not _rows(target, "PRAGMA foreign_key_check")
    assert 0 < len(_rows(target, "SELECT 1 FROM ica_discovery_events")) < len(
        _rows(source, "SELECT 1 FROM ica_discovery_events"))
    # The next night starts from this copy and changes nothing more.
    again = target.with_name("20261228T060000-cccccccc.sqlite")
    copy_offers(target, again, now=NOW)
    for table in ("products", "source_products", "promotions", "price_observations"):
        assert _rows(again, f"SELECT * FROM {table}") == _rows(target, f"SELECT * FROM {table}")


def test_a_collection_in_a_published_list_or_incident_is_kept_whole(offers, tmp_path):
    source, target, names = offers
    active = tmp_path / "universes" / "active"
    active.mkdir(parents=True)
    (active / "city-lund.json").write_text(json.dumps({"sources": [names["old, replaced"]]}))
    operations = tmp_path / "reports" / "operations"
    operations.mkdir(parents=True)
    (operations / "source-incidents.json").write_text(json.dumps({"snapshot_id": names["refused"]}))
    copy_offers(source, target, now=NOW)
    for name in ("old, replaced", "refused"):
        for table in ("products", "promotions", "price_observations"):
            assert _rows(target, f"SELECT 1 FROM {table} WHERE catalog_snapshot_id='{names[name]}'")


def test_losing_any_row_that_is_needed_copies_the_whole_database(offers, monkeypatch):
    source, target, _ = offers
    trim, lost = ica_offer_copy._trim, []

    def trim_too_much(db, *, kept, rows, now):
        # The others are in collections that are kept whole; nothing can take them away.
        old = sorted(identity for identity, snapshot in db.execute(
            "SELECT id,catalog_snapshot_id FROM products") if identity in rows and snapshot not in kept)
        lost.append((old[len(lost)], len(old)))
        trim(db, kept=kept, rows=rows - {lost[-1][0]}, now=now)

    monkeypatch.setattr(ica_offer_copy, "_trim", trim_too_much)
    while not lost or len(lost) < lost[0][1]:
        copy = target.with_name(f"2026122{len(lost)}T060000-dddddddd.sqlite")
        assert copy_offers(source, copy, now=NOW)["history"] == "kept"
        assert _rows(copy, "SELECT * FROM products") == _rows(source, "SELECT * FROM products")
    assert len({row for row, _ in lost}) == lost[0][1] >= 5


@pytest.mark.parametrize("fault", ["unreadable pointer", "other table"])
def test_anything_unexpected_copies_the_whole_database(offers, tmp_path, fault):
    source, target, names = offers
    if fault == "unreadable pointer":
        active = tmp_path / "universes" / "active"
        active.mkdir(parents=True)
        (active / "city-lund.json").write_text("{")
    else:
        with sqlite3.connect(source) as db:
            db.execute("CREATE TABLE another (promotion TEXT REFERENCES promotions(id))")
            db.execute("INSERT INTO another SELECT id FROM promotions WHERE catalog_snapshot_id=?",
                       (names["old, replaced"],))
    result = copy_offers(source, target, now=NOW)
    assert result["history"] == "kept"
    for table in ("products", "promotions", "ica_discovery_events"):
        assert _rows(target, f"SELECT * FROM {table}") == _rows(source, f"SELECT * FROM {table}")


def test_no_work_files_are_left(offers):
    source, target, _ = offers
    stopped = source.with_name(".ica-copy-stopped")
    stopped.mkdir()
    (stopped / "work.sqlite").write_bytes(b"half")
    copy_offers(source, target, now=NOW)
    assert not list(source.parent.glob(".ica-copy-*"))
    with pytest.raises(ValueError, match="new database file"):
        copy_offers(source, target, now=NOW)
