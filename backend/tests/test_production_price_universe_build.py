from __future__ import annotations

import socket
import sqlite3
from pathlib import Path

import pytest
from app.services.price_universe_runtime import PreparedPriceUniverseArtifact
from app.services.production_price_universe_build import (
    NetworkAccessBlockedError,
    _assert_sanitized,
    _network_disabled,
    build_city_price_universe,
)

from backend.tests.test_own_provider_grocery_data_contract import _contract_database


def _copy_sqlite_database(source_engine: object, destination: Path) -> None:
    raw_connection = source_engine.raw_connection()  # type: ignore[attr-defined]
    try:
        source = raw_connection.driver_connection
        target = sqlite3.connect(destination)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        raw_connection.close()


@pytest.mark.asyncio
async def test_build_city_price_universe_is_offline_read_only_and_inactive(
    tmp_path: Path,
) -> None:
    source_engine, _factory = _contract_database()
    database = tmp_path / "refreshed.sqlite3"
    output = tmp_path / "prepared-universe.json"
    try:
        _copy_sqlite_database(source_engine, database)
        result = await build_city_price_universe(
            database,
            "Lund",
            "223 50",
            None,
            output,
            48.0,
        )
    finally:
        source_engine.dispose()

    artifact = PreparedPriceUniverseArtifact.model_validate_json(output.read_bytes())
    restored = artifact.restore()
    assert result["status"] == "PASS"
    assert result["persistent_activation"] is False
    assert result["mode"] == "own_only"
    assert result["network_attempts"] == 0
    assert result["database_read_only"] is True
    assert result["database_unchanged"] is True
    assert result["raw_products"] == 1
    assert result["eligible_products"] == 1
    assert restored.universe.universe_id == result["price_universe_id"]
    assert result["provider_metrics"]["own_asgi"]["network_requests"] == 0  # type: ignore[index]


def test_a_build_asks_once_for_a_snapshots_oldest_price_and_the_live_api_every_time(tmp_path: Path) -> None:
    from datetime import timedelta

    from app.services.production_price_universe_build import _read_only_engine
    from sqlalchemy import event, select

    from grocery_data.app.api.common import freshness_for_snapshot
    from grocery_data.app.storage.models import CatalogSnapshotModel, PriceObservationModel

    live_engine, live = _contract_database()
    database = tmp_path / "source.sqlite3"
    _copy_sqlite_database(live_engine, database)
    build_engine, build, _ = _read_only_engine(database)
    asked: list[str] = []

    def oldest(sessions, engine) -> tuple[object, int]:
        asked.clear()

        def seen(_connection, _cursor, statement, *_rest) -> None:
            asked.extend(["asked"] * ("min(price_observations.observed_at)" in statement))

        event.listen(engine, "before_cursor_execute", seen)
        try:
            for _ in range(3):  # every page of products has a session of its own
                with sessions() as session:
                    snapshot = session.scalars(select(CatalogSnapshotModel).where(CatalogSnapshotModel.is_active)).first()
                    answer = freshness_for_snapshot(session, snapshot)["observed_at"]
        finally:
            event.remove(engine, "before_cursor_execute", seen)
        return answer, len(asked)

    try:
        first, times = oldest(live, live_engine)
        assert times == 3 and first is not None
        assert oldest(build, build_engine) == (first, 1)
        with live() as session:
            session.scalars(select(PriceObservationModel)).first().observed_at = first - timedelta(hours=5)
            session.commit()
        assert oldest(live, live_engine) == (first - timedelta(hours=5), 3)
    finally:
        build_engine.dispose()
        live_engine.dispose()


def test_external_cache_sanitization_rejects_transport_secrets() -> None:
    with pytest.raises(ValueError, match="forbidden field"):
        _assert_sanitized({"stores": [], "Authorization": "secret"})

    with pytest.raises(ValueError, match="credential-shaped"):
        _assert_sanitized({"note": "Bearer should-never-be-persisted"})


def test_network_guard_fails_closed_and_reports_attempt() -> None:
    with _network_disabled() as attempts, pytest.raises(NetworkAccessBlockedError):
        socket.getaddrinfo("example.invalid", 443)
    assert attempts == {"count": 1}


def _ica_file(path: Path, change=lambda payload: None) -> tuple[Path, list]:
    import json
    from datetime import UTC, datetime

    from app.models.product import Product
    from app.models.provenance import SourceProvenance
    from app.models.store import Store
    from app.services.primat_phase_c_export import FrozenExternalCacheBundle, write_closed_json

    seen = datetime(2026, 12, 20, 4, tzinfo=UTC)

    def source(store_id: str) -> SourceProvenance:
        return SourceProvenance(
            source_provider="primat", source_channel="catalog", source_snapshot_id=f"s-{store_id}",
            source_observed_at=seen, provider_store_id=store_id)

    names = ("ica:2", "ica:1")
    stores = tuple(Store(store_id=name, name=name, chain="ica", city="Lund",
                         source_provenance=source(name)) for name in names)
    products = [Product(product_id=f"p{row}", name=f"Mjölk {row} åäö", price=10 + row, canonical_name="milk", category="dairy", store_name="ICA",
                        store_id=names[row % 2], chain="ica", source_provenance=source(names[row % 2]))
                for row in range(9)]
    write_closed_json(path, FrozenExternalCacheBundle(
        postal_code="22350", captured_at=seen, stores=stores, products=tuple(products)))
    payload = json.loads(path.read_bytes())
    change(payload)
    path.write_text(json.dumps(payload), encoding="utf8")
    return path, products


@pytest.mark.asyncio
async def test_ica_file_is_read_a_product_at_a_time_with_the_same_rows(tmp_path: Path) -> None:
    from app.services import production_price_universe_build as build

    path, products = _ica_file(tmp_path / "ica.json")
    bundle, rows = build._read_external_cache(path)
    assert bundle.products == ()
    assert [store.store_id for store in bundle.stores] == ["ica:2", "ica:1"]
    provider = build._FrozenExternalCacheProvider(bundle.stores, rows, postal_code="22350")
    for store_id in ("ica:1", "ica:2"):
        wanted = [product for product in products if product.store_id == store_id]
        assert await provider.get_store_products(store_id) == wanted
        assert await provider.search_products("vad som helst", [store_id]) == wanted
    assert sorted(p.product_id for p in provider.identity_products) == [f"p{n}" for n in range(9)]
    assert provider.report()["products"] == 9
    assert await provider.get_store_products("ica:3") == []


@pytest.mark.parametrize(("change", "message"), [
    (lambda p: p["products"].append(p["products"][0]), "duplicate product"),
    (lambda p: p["products"][4].update(chain=None), "chain does not match"),
    (lambda p: p["products"][4].update(source_provenance=None), "Primat catalog provenance"),
    (lambda p: p["products"][4]["source_provenance"].update(source_provider="own"), "Primat catalog provenance"),
    (lambda p: p["products"][4].update(session_id="x"), "forbidden field"),
    (lambda p: p["products"][4].update(name="Bearer abc"), "credential-shaped"),
    (lambda p: p["stores"][0].update(cookie="x"), "forbidden field"),
    (lambda p: p.update(surprise=1), "surprise"),
    (lambda p: p.update(products={}), "stores and products"),
])
def test_ica_file_with_a_wrong_row_is_refused(tmp_path: Path, change, message: str) -> None:
    from app.services.production_price_universe_build import _read_external_cache

    path, _products = _ica_file(tmp_path / "ica.json", change)
    with pytest.raises(ValueError, match=message):
        _read_external_cache(path)
