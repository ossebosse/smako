"""What the collection queue has fetched is moved to the live site, not fetched again."""
import gzip
import json
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from grocery_data import collection_queue_cli, municipal_cli
from grocery_data.app.connectors.hemkop.parser import HemkopParser
from grocery_data.app.connectors.willys.municipality_inventory import build_inventory
from grocery_data.app.domain import GeographicArea, RawBatch
from grocery_data.app.services import collection_queue as cq
from grocery_data.app.services import queue_handover as qh
from grocery_data.app.services.collector import GroceryCollector
from grocery_data.app.services.hemkop_municipal_job import persist_official_inventory
from grocery_data.app.services.raw_storage import FilesystemRawSnapshotStore
from grocery_data.app.storage import (
    create_database_engine,
    create_schema,
    create_session_factory,
)
from grocery_data.tests.test_hemkop_full_acceptance import FullFixtureHemkopClient, _full_connector

FIXTURES = Path(__file__).parent / "fixtures"
FREE = 500 * 1024**3
TABLES = ("collector_runs", "catalog_snapshots", *qh.ROW_TABLES)


def rows(path, sql, values=()):
    with sqlite3.connect(path) as db:
        return db.execute(sql, values).fetchall()


@pytest.fixture
def root(tmp_path, monkeypatch):
    live = tmp_path / "live"
    monkeypatch.setenv("GROCERY_DATABASE_URL", "sqlite+pysqlite:///" + (live / "grocery_data.sqlite").as_posix())
    monkeypatch.setenv("PRICE_UNIVERSE_CACHE_ROOT", str(live / "universes"))
    monkeypatch.setenv("GROCERY_RAW_SNAPSHOT_ROOT", str(live / "raw"))
    for setting, folder in cq.SOURCE_ROOTS.items():
        monkeypatch.setenv(setting, str(live / folder))
    monkeypatch.delenv("MUNICIPAL_COLLECTION_SCOPE_PATH", raising=False)
    live.mkdir()
    schema(live / "grocery_data.sqlite")
    ranked = {row["municipality_code"]: row for row in cq.largest_municipalities()}
    cq.write_json(cq.queue_root() / "queue.json", {"schema": cq.SCHEMA, "lanes": list(cq.LANES), "municipalities": {
        code: {"postal_code": ranked[code]["postal_code"], "rank": ranked[code]["rank"], "enabled": True} for code in ("1281", "1280")}})
    return cq.queue_root()


def schema(path):
    engine = create_database_engine("sqlite:///" + Path(path).as_posix())
    create_schema(engine)
    engine.dispose()


async def collect_hemkop(root):
    """Lund's shop list, one of its two catalogues and a campaign folder, as the queue leaves them."""
    register = RawBatch.model_validate_json(gzip.decompress((FIXTURES / "hemkop-municipal-register-20260928.json.gz").read_bytes()))
    boundary = json.loads(gzip.decompress((FIXTURES / "willys-municipality-20260922.json.gz").read_bytes()))["boundary-1281"]
    folder = qh.queue_folder(root, "hemkop", "1281")
    attempt = folder / "attempts/20261226T115604-aa23dd4e"
    attempt.mkdir(parents=True)
    (attempt / "offers.sqlite").write_bytes(b"campaigns")
    (attempt / "offers.sqlite.lock").write_bytes(b"")
    cq.write_json(attempt / "locator.json", register.model_dump(mode="json"))
    inventory = build_inventory(GeographicArea(city="Lund", mode="municipality", municipality_code="1281"), register,
                                [str(attempt / "locator.json")], boundary, parser=HemkopParser())
    cq.write_json(folder / "source-state.json", {"inventory": inventory, "database": str(attempt / "offers.sqlite"),
                                                 "locator": str(attempt / "locator.json"), "approved_store_ids": ["4224"], "store_schedule": {}})
    database = root / "hemkop/grocery_data.sqlite"
    schema(database)
    persist_official_inventory(inventory, database)
    engine = create_database_engine("sqlite:///" + database.as_posix())
    done = await GroceryCollector(create_session_factory(engine), FilesystemRawSnapshotStore(root / "hemkop/raw_snapshots"),
                                  full_catalog_min_products=1).collect_area(
        _full_connector(FullFixtureHemkopClient()), GeographicArea(city="Lund"), scope_key="lund:hemkop:4224")
    engine.dispose()
    assert done.promoted
    return done.snapshot_id


def move(root, code="1281", **options):
    return qh.hand_over(root, code, free_bytes=FREE, minimum_products=1, **options)


async def test_an_approved_catalogue_is_moved_exactly_and_gets_no_newer(root):
    snapshot, live = await collect_hemkop(root), root.parent / "grocery_data.sqlite"
    source, before = root / "hemkop/grocery_data.sqlite", (root / "hemkop/grocery_data.sqlite").read_bytes()
    # The live site already knows the shop, under its own number.
    own = "f" * 32
    columns = [row[1] for row in rows(source, "PRAGMA table_info(stores)")]
    shop = dict(zip(columns, rows(source, "SELECT * FROM stores WHERE external_id='4224'")[0], strict=True))
    with sqlite3.connect(live) as db:
        db.execute(f"INSERT INTO stores ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})", [*{**shop, "id": own}.values()])

    plan = qh.survey(root, "1281")
    assert [(row["lane"], row["scope_key"], row["products"], row["live"]) for row in plan["catalogues"]] == [("hemkop", "lund:hemkop:4224", 8, None)]
    assert "hemkop: 4123" in plan["missing"] and "willys: Lund" in plan["missing"] and "coop: campaigns" in plan["missing"]
    assert not qh.live_folder("hemkop", "1281").exists() and not rows(live, "SELECT * FROM catalog_snapshots")

    assert move(root)["catalogues"][0]["result"] == "moved"
    for table in TABLES:
        same = [name for name in (row[1] for row in rows(source, f"PRAGMA table_info({table})")) if name not in {"store_id", "metrics"}]
        assert rows(source, f"SELECT {', '.join(same)} FROM {table} ORDER BY id") == rows(live, f"SELECT {', '.join(same)} FROM {table} ORDER BY id"), table
    assert rows(live, "SELECT DISTINCT store_id FROM products") == rows(live, "SELECT DISTINCT store_id FROM price_observations") == [(own,)]
    assert rows(live, "SELECT json_extract(metrics, '$.handed_over_from') FROM catalog_snapshots") == [("municipal-queue/hemkop",)]
    assert rows(live, "SELECT snapshot_id, local_store_id, basket_eligible FROM store_context_links WHERE grocery_context_id='own:hemkop:4224'") == [(snapshot, own, 1)]
    assert not rows(live, "SELECT * FROM connector_health")  # Nobody was asked now.
    for location, in rows(live, "SELECT payload_location FROM raw_snapshots"):
        assert (root.parent / "raw" / location).read_bytes() == (root / "hemkop/raw_snapshots" / location).read_bytes()
    assert source.read_bytes() == before

    assert move(root)["catalogues"][0]["result"] == "kept_live"
    assert rows(live, "SELECT count(*) FROM products") == [(8,)]


async def test_the_move_needs_no_room_in_the_containers_small_tmp(root, monkeypatch):
    """Stockholm's Willys filled its 128 MB: the copy's undo pages and the comparison were written there."""
    await collect_hemkop(root)
    said, connect = [], sqlite3.connect

    def listening(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.set_trace_callback(said.append)
        return db

    monkeypatch.setattr(qh.sqlite3, "connect", listening)
    move(root)
    first = said.index("PRAGMA temp_store=MEMORY")
    assert first < next(n for n, line in enumerate(said) if line.startswith("INSERT INTO main."))
    assert not any(" EXCEPT " in line for line in said)


async def test_the_campaign_folder_works_from_its_new_place(root, monkeypatch):
    await collect_hemkop(root)
    move(root)
    folder = qh.live_folder("hemkop", "1281")
    state = json.loads((folder / "source-state.json").read_bytes())
    assert Path(state["database"]).read_bytes() == b"campaigns" and Path(state["database"]).is_relative_to(folder)
    assert "municipal-queue" not in json.dumps(state) and not list(folder.rglob("*.lock"))
    # The job itself accepts it, and only the shop without a catalogue is left to fetch.
    from grocery_data.app.services import hemkop_municipal_job as job

    monkeypatch.setenv("HEMKOP_MUNICIPAL_OFFERS_ENABLED", "true")
    monkeypatch.setenv("REFRESH_MUNICIPALITY_CODE", "1281")
    assert set(job.source_inputs(city="Lund")["hemkop_municipal_stores"]) == {"4224"}
    assert qh.shops_without_catalogue("1281") == {"hemkop": ["4123"], "coop": ["730400"]}
    assert qh.shops_without_catalogue("1280") is None  # Nothing handed over: collected as before.


async def test_an_interrupted_move_goes_on_where_it_stopped(root, monkeypatch):
    snapshot, live = await collect_hemkop(root), root.parent / "grocery_data.sqlite"
    approve = qh.approve
    monkeypatch.setattr(qh, "approve", lambda *a, **k: (_ for _ in ()).throw(OSError("power cut")))
    with pytest.raises(OSError, match="power cut"):
        move(root)
    assert rows(live, "SELECT state, is_active FROM catalog_snapshots") == [("health_checked", 0)]
    folder = qh.live_folder("hemkop", "1281")
    folder.rename(folder.with_name("1281.previous"))
    monkeypatch.setattr(qh, "approve", approve)
    move(root)
    assert rows(live, "SELECT id, state, is_active FROM catalog_snapshots") == [(snapshot, "promoted", 1)]
    assert [path.name for path in folder.parent.iterdir()] == ["1281"]


@pytest.mark.parametrize("fault", ["raw", "rows", "folder", "disk", "live"])
async def test_nothing_is_used_when_something_is_wrong(root, monkeypatch, fault):
    await collect_hemkop(root)
    live, options = root.parent / "grocery_data.sqlite", {}
    if fault == "raw":
        next((root / "hemkop/raw_snapshots").rglob("*.json")).write_bytes(b"{}")
    if fault == "rows":  # A trigger stands for anything that changes a value on the way.
        with sqlite3.connect(live) as db:
            db.execute("CREATE TRIGGER t AFTER INSERT ON price_observations BEGIN UPDATE price_observations SET regular_price=1 WHERE id=NEW.id; END")
    if fault == "folder":
        path = qh.queue_folder(root, "hemkop", "1281") / "source-state.json"
        cq.write_json(path, {**json.loads(path.read_bytes()), "elsewhere": f"see {root}"})
    if fault == "disk":
        options["free_bytes"] = 60 * 1024**3
    if fault == "live":
        options["live_codes"] = {"1281"}
    with pytest.raises(qh.HandoverError):
        qh.hand_over(root, "1281", **{"free_bytes": FREE, "minimum_products": 1, **options})
    assert not rows(live, "SELECT * FROM catalog_snapshots")
    if fault in {"folder", "disk", "live"}:
        assert not qh.live_folder("hemkop", "1281").exists()


async def test_the_ordinary_approval_still_decides(root):
    """The fixture has eight products; the live site asks for at least a hundred."""
    from grocery_data.app.services.snapshot_manager import SnapshotValidationError

    await collect_hemkop(root)
    with pytest.raises(SnapshotValidationError, match="below the configured minimum"):
        qh.hand_over(root, "1281", free_bytes=FREE)
    assert not rows(root.parent / "grocery_data.sqlite", "SELECT * FROM catalog_snapshots WHERE is_active=1")


async def test_a_newer_live_catalogue_is_kept(root):
    await collect_hemkop(root)
    move(root)
    live = root.parent / "grocery_data.sqlite"
    with sqlite3.connect(live) as db:
        # The same rows, as if the live site had collected them itself later on.
        for table in qh.ROW_TABLES:
            db.execute(f"UPDATE {table} SET catalog_snapshot_id='{'e' * 32}'")
        db.execute(f"UPDATE catalog_snapshots SET id='{'e' * 32}'")
        db.execute("UPDATE source_products SET fetched_at='2099-01-01T00:00:00.000000+00:00'")
    plan = move(root)
    assert plan["catalogues"][0]["live"] == "newer" and plan["catalogues"][0]["result"] == "kept_live"
    assert rows(live, "SELECT id FROM catalog_snapshots") == [("e" * 32,)]


async def test_willys_delivery_from_the_owners_computer_is_moved_too(root, monkeypatch, tmp_path):
    from grocery_data.tests.test_willys_municipality import municipal_artifact

    artifact = municipal_artifact(tmp_path, monkeypatch, "1280")
    cq.write_lane_registry(root, "willys", cq.read_queue(root), ["1280"])
    with monkeypatch.context() as lane:
        for name, value in cq.lane_environment(root, "willys", "1280").items():
            lane.setenv(name, value)
        assert (await collection_queue_cli.run_unit("willys", "1280", None, str(artifact)))["status"] == "ok"
    done = qh.hand_over(root, "1280", free_bytes=FREE)
    assert [(row["scope_key"], row["products"], row["shops"], row["result"]) for row in done["catalogues"]] == [("malmö", 400, 4, "moved")]
    live = root.parent / "grocery_data.sqlite"
    assert rows(live, "SELECT chain, scope_key, state, is_active FROM catalog_snapshots") == [("willys", "malmö", "promoted", 1)]
    assert rows(live, "SELECT count(*) FROM stores WHERE is_active=1") == [(4,)]


def test_the_live_folders_are_the_ones_the_jobs_read(root, monkeypatch):
    from grocery_data.app.services import (
        citygross_municipal_job,
        coop_offer_job,
        hemkop_municipal_job,
        lidl_municipal_job,
        willys_flyer_job,
    )

    monkeypatch.setenv("REFRESH_MUNICIPALITY_CODE", "1281")
    for chosen in (True, False):
        if not chosen:
            for setting in cq.SOURCE_ROOTS:
                monkeypatch.delenv(setting)
        assert qh.live_folder("hemkop", "1281") == hemkop_municipal_job.configuration("Lund")[1]
        for lane, job in (("coop", coop_offer_job), ("lidl", lidl_municipal_job), ("citygross", citygross_municipal_job), ("willys_flyer", willys_flyer_job)):
            assert qh.live_folder(lane, "1281") == job.configuration({**qh.os.environ})[0] / "1281"
    text = Path("deploy/scripts/run_daily_refresh.py").read_text(encoding="utf-8")
    assert "database.parent / 'ica-structured-offers'" in text and qh.LIVE_FOLDERS["ica_offers"][1] == "ica-structured-offers"


async def test_the_command_shows_first_and_waits_for_a_running_collection(root, monkeypatch, capsys):
    from grocery_data.app.services.manual_refresh_operations import RefreshRunLock

    await collect_hemkop(root)
    capsys.readouterr()
    assert municipal_cli.main(["handover", "--municipality", "1281"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["applied"] is False and shown["catalogues"][0]["products"] == 8
    assert not qh.live_folder("hemkop", "1281").exists()
    with RefreshRunLock(root / "hemkop/lane.lock"):
        assert municipal_cli.main(["handover", "--municipality", "1281", "--apply"]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "a_collection_is_running"
    monkeypatch.setattr(qh, "hand_over", lambda _root, code, live_codes: {"municipality_code": code, "live": sorted(live_codes)})
    assert municipal_cli.main(["handover", "--municipality", "1281", "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["applied"] is True


async def test_a_first_collection_asks_only_for_what_was_not_handed_over(root, monkeypatch):
    from deploy.scripts import run_daily_refresh as runner

    monkeypatch.setenv("MUNICIPAL_REFRESH_SCOPE", "1281")
    assert runner._first_collection() == ([], "")
    await collect_hemkop(root)
    move(root)
    assert runner._first_collection() == (["hemkop", "coop"], "4123")
    monkeypatch.setattr(qh, "shops_without_catalogue", lambda _code: {"hemkop": [], "coop": []})
    assert runner._first_collection() == (["citygross"], "")
    monkeypatch.delenv("MUNICIPAL_REFRESH_SCOPE")
    assert runner._first_collection() == ([], "")


def test_a_first_list_that_needs_no_collection_does_not_wait_for_the_collection_night(root, monkeypatch, tmp_path):
    """Tried with Stockholm's own data on 2026-12-29: everything was there, and the list would have waited six days."""
    from deploy.scripts import run_daily_refresh as runner

    tuesday = datetime(2026, 12, 29, 9, tzinfo=UTC)
    environment = {**os.environ, "MUNICIPAL_REFRESH_SCOPE": "1281", "REFRESH_CITY": "Lund", "PRICE_COLLECTION_CADENCE": "mon_thu", "PRICE_BASE_COLLECTION_DAYS": "Mon",
                   "PRICE_UNIVERSE_CACHE_ROOT": str(tmp_path / "lists"), "DEMAND_REFRESH_STATE_PATH": str(tmp_path / "state.json"),
                   "GROCERY_DATABASE_URL": f"sqlite:///{tmp_path / 'live.sqlite'}"}
    due = lambda: runner.demand_refresh_plan(now=tuesday, environment=environment)["work_due"]
    monkeypatch.setattr(qh, "shops_without_catalogue", lambda _code, **_kwargs: None)
    assert due() is False  # Never in the queue: everything is collected, on the collection night.
    monkeypatch.setattr(qh, "shops_without_catalogue", lambda _code, **_kwargs: {"hemkop": ["4123"], "coop": []})
    assert due() is False
    monkeypatch.setattr(qh, "shops_without_catalogue", lambda _code, **_kwargs: {"hemkop": [], "coop": []})
    assert due() is True
    (tmp_path / "state.json").write_text(json.dumps({"retry_at": "2026-12-29T10:00:00+00:00"}))
    assert due() is False  # A failed build still waits before it is tried again.


def test_the_overview_names_coop_shops_the_live_site_may_not_ask():
    stockholm = ["016041", "016170", "030500", "035000", "252700", "256600"]
    assert qh.coop_shops_not_allowed("0180", environment={"COOP_ONLINE_CONTEXT_IDS": "730400"}) == stockholm
    assert qh.coop_shops_not_allowed("0180", environment={"COOP_ONLINE_CONTEXT_IDS": "730400, " + ",".join(stockholm)}) == []
    assert qh.coop_shops_not_allowed("1281", environment={"COOP_ONLINE_CONTEXT_IDS": "730400"}) == []
