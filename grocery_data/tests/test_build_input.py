"""A municipality's price list is built from its own rows of the live database, not from a copy of all of it."""
import json
import sqlite3
from contextlib import closing

import pytest

from grocery_data.app.services import build_input
from grocery_data.app.services import queue_handover as qh
from grocery_data.app.services.municipal_rollout import add_municipality
from grocery_data.app.services.willys_municipal_scope import approved_snapshot_stores
from grocery_data.tests import test_queue_handover as handover
from grocery_data.tests.test_queue_handover import collect_hemkop, move, rows

root = handover.root


def snapshot(live, identity, chain, scope_key, *, active=1):
    """A second catalogue: the first one's rows under other ids."""
    with closing(sqlite3.connect(live)) as db, db:
        for table in ("collector_runs", "catalog_snapshots", *qh.ROW_TABLES):
            columns = [row[1] for row in db.execute(f"PRAGMA table_info({table})")]
            first = db.execute("SELECT min(id) FROM catalog_snapshots WHERE scope_key='lund:hemkop:4224'").fetchone()[0]
            where = {"collector_runs": "id=(SELECT collector_run_id FROM catalog_snapshots WHERE id=?)", "catalog_snapshots": "id=?"}.get(table, "catalog_snapshot_id=?")
            for row in db.execute(f"SELECT * FROM {table} WHERE {where}", (first,)).fetchall():
                value = dict(zip(columns, row, strict=True))
                for name in {"id", "collector_run_id", "raw_snapshot_id", "source_product_id", "product_id", "price_observation_id"} & set(value):
                    if value[name]:
                        value[name] = f"{identity}-{value[name]}"[:36] if table != "catalog_snapshots" or name != "id" else identity
                if "catalog_snapshot_id" in value:
                    value["catalog_snapshot_id"] = identity
                if table == "catalog_snapshots":
                    value.update(chain=chain, scope_key=scope_key, is_active=active)
                db.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(columns))})", [*value.values()])


async def test_only_the_municipalitys_own_catalogues_are_copied(root, tmp_path):
    await collect_hemkop(root)
    move(root)
    live = root.parent / "grocery_data.sqlite"
    own = rows(live, "SELECT id FROM catalog_snapshots")[0][0]
    snapshot(live, "a", "hemkop", "malmö:hemkop:4114")
    snapshot(live, "b", "willys", "malmö")
    snapshot(live, "c", "willys", "lund")
    snapshot(live, "d", "lidl", "sverige")
    snapshot(live, "e", "coop", "coop:online:730400")
    snapshot(live, "f", "coop", "coop:online:016041")
    snapshot(live, "g", "hemkop", "lund:hemkop:4224", active=0)

    chosen = build_input.catalogues_in_use(live, "1281")
    assert set(chosen) == {own, "c", "d", "e"}  # Lund's Stora Coop is priced from Coop Online Syd.

    assert build_input.has_catalogue(live, "1281") and build_input.has_catalogue(live, "1280")
    assert not build_input.has_catalogue(live, "0184")  # Lidl's leaflet for the whole country is not a catalogue.

    copy = tmp_path / "copy.sqlite3"
    build_input.copy_for_build(live, copy, chosen)
    marks = ", ".join("?" * len(chosen))
    for (name,) in rows(live, "SELECT name FROM sqlite_master WHERE type='table'"):
        only = f" WHERE catalog_snapshot_id IN ({marks})" if name in qh.ROW_TABLES else ""
        assert rows(copy, f"SELECT * FROM {name} ORDER BY rowid") == rows(live, f"SELECT * FROM {name}{only} ORDER BY rowid", chosen if only else ()), name
    assert rows(copy, "SELECT type, name, sql FROM sqlite_master ORDER BY name") == rows(live, "SELECT type, name, sql FROM sqlite_master ORDER BY name")
    assert rows(copy, "SELECT count(*) FROM products") == [(32,)] and rows(live, "SELECT count(*) FROM products") == [(64,)]


async def test_a_shop_that_borrows_prices_brings_the_other_shops_catalogue(root, monkeypatch):
    """Owner decision 2026-12-30: Hemköp Solna Centrum has Hemköp Sundbyberg's prices until it has its own."""
    await collect_hemkop(root)
    move(root)
    live = root.parent / "grocery_data.sqlite"
    snapshot(live, "a", "hemkop", "sundbyberg:hemkop:4168")
    snapshot(live, "b", "hemkop", "sundbyberg:hemkop:4608")
    monkeypatch.setattr("grocery_data.app.services.area_membership.approved_municipal_stores", lambda _: {"4138": None, "4607": None})
    folder = qh.live_folder("hemkop", "0184", None)
    folder.mkdir(parents=True)
    assert not build_input.has_catalogue(live, "0184")  # Hemköp's list of shops has not been read.
    (folder / "source-state.json").write_text(json.dumps({"inventory": {"stores": ["solna"]}}))
    assert build_input.catalogues_in_use(live, "0184") == ["a"] and build_input.has_catalogue(live, "0184")


async def test_rows_that_a_whole_table_points_at_come_along(root, tmp_path):
    await collect_hemkop(root)
    move(root)
    live, copy = root.parent / "grocery_data.sqlite", tmp_path / "copy.sqlite3"
    raw = rows(live, "SELECT id FROM raw_snapshots")[0][0]
    with closing(sqlite3.connect(live)) as db, db:
        db.execute("CREATE TABLE seen (id INTEGER PRIMARY KEY, raw_snapshot_id TEXT REFERENCES raw_snapshots(id))")
        db.execute("INSERT INTO seen VALUES (1, ?)", (raw,))
    build_input.copy_for_build(live, copy, [])
    assert rows(copy, "SELECT id FROM raw_snapshots") == [(raw,)] and rows(copy, "SELECT count(*) FROM products") == [(0,)]


async def test_a_broken_copy_is_never_built_from(root, tmp_path):
    await collect_hemkop(root)
    move(root)
    live = root.parent / "grocery_data.sqlite"
    with closing(sqlite3.connect(live)) as db, db:
        db.execute("DELETE FROM source_products WHERE rowid=1")
    with pytest.raises(RuntimeError, match="not whole"):
        build_input.copy_for_build(live, tmp_path / "copy.sqlite3", [row[0] for row in rows(live, "SELECT id FROM catalog_snapshots")])


@pytest.mark.parametrize(("collected_by", "waits"), [("queue", True), (None, False)])
def test_only_a_queue_collected_municipality_may_wait_for_willys(root, monkeypatch, collected_by, waits):
    monkeypatch.setenv("REFRESH_CITY", "Malmö")
    monkeypatch.setenv("REFRESH_MUNICIPALITY_CODE", "1280")
    monkeypatch.setenv("REFRESH_POSTAL_CODE", "21120")
    monkeypatch.delenv("WILLYS_MUNICIPAL_CONFIG", raising=False)
    add_municipality("1281", "22350", collected_by=collected_by, persist=True)
    live = root.parent / "grocery_data.sqlite"
    if waits:
        assert approved_snapshot_stores(live, "22350") == {}
    else:
        with pytest.raises(ValueError, match="snapshot required"):
            approved_snapshot_stores(live, "22350")
    # A catalogue without its evidence stops the build in either case.
    with closing(sqlite3.connect(live)) as db, db:
        columns = [row[1:4] for row in db.execute("PRAGMA table_info(catalog_snapshots)")]
        db.execute("PRAGMA foreign_keys=OFF")
        value = {name: ("2026-12-29 00:00:00" if "DATE" in kind else 0 if kind in {"INTEGER", "BOOLEAN", "FLOAT"} else "x") for name, kind, _ in columns}
        value.update(chain="willys", scope_key="lund", state="promoted", is_active=1, metrics=json.dumps({}))
        db.execute(f"INSERT INTO catalog_snapshots VALUES ({', '.join('?' * len(value))})", [*value.values()])
    with pytest.raises(ValueError, match="lacks matching municipal evidence"):
        approved_snapshot_stores(live, "22350")
