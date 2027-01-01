"""Live municipalities that the collection queue goes on fetching (owner decision 2026-12-29)."""
import json
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from deploy.scripts import run_daily_refresh as runner
from deploy.scripts import run_municipal_collection as worker
from grocery_data import collection_queue_cli, municipal_cli
from grocery_data.app.services import collection_queue as cq
from grocery_data.app.services import queue_handover as qh
from grocery_data.app.services import queue_served as qs
from grocery_data.app.services.campaign_refresh_policy import (
    daily_offer_times,
    scheduled_fetch_due,
)
from grocery_data.app.services.municipal_rollout import (
    add_municipality,
    refresh_scopes,
    scoped_environment,
    validate_registry,
)
from grocery_data.app.services.prepared_universe_activation import PreparedUniverseArtifactStore
from grocery_data.tests import test_queue_handover as handover
from grocery_data.tests.test_queue_handover import collect_hemkop, rows

root = handover.root  # The same two places, the queue's and the live site's.

# Tuesday 10.00 in Sweden: the morning's round began at 05.17 and Monday's at 03.17 the day before.
NOW = datetime(2026, 12, 29, 9, 0, tzinfo=UTC)
CODE = "1281"


@pytest.fixture
def scope(root, monkeypatch):
    """Lund stands in for a municipality that is live and collected by the queue."""
    monkeypatch.setenv("REFRESH_CITY", "Malmö")
    monkeypatch.setenv("REFRESH_MUNICIPALITY_CODE", "1280")
    monkeypatch.setenv("REFRESH_POSTAL_CODE", "21120")
    add_municipality(CODE, "22350", collected_by="queue", persist=True)
    return next(s for s in refresh_scopes() if s["municipality_code"] == CODE)


def asked(root, at, *, lanes=("hemkop",), status="ok"):
    """The queue has asked for this municipality in these chains at this time.

    A test that lets the refresh read the clock asks now as well: a new round begins every morning.
    """
    queue = cq.read_queue(root)
    queue["lanes"] = list(lanes)
    cq.write_json(root / "queue.json", queue)
    for lane in lanes:
        state = cq.read_json(root / lane / "state.json", {})
        for unit in cq.units(root, lane, [CODE]):
            cq.record(state, unit, status=status, started=at, finished=at)
        cq.write_json(root / lane / "state.json", state)


def plan(scope, now=NOW):
    return qs.plan(now=now, environment=scoped_environment(scope))


def test_the_queue_keeps_a_municipality_that_goes_live_and_the_refresh_does_not_ask_for_it(root, scope, monkeypatch, capsys):
    assert scope["collected_by"] == "queue" and scoped_environment(scope)["MUNICIPAL_COLLECTED_BY"] == "queue"
    malmo = next(s for s in refresh_scopes() if s["municipality_code"] == "1280")
    assert "collected_by" not in malmo and scoped_environment(malmo)["MUNICIPAL_COLLECTED_BY"] == ""
    assert collection_queue_cli.live_codes() == {"1280"} and collection_queue_cli.served_codes() == {CODE}
    assert cq.queued_municipalities(cq.read_queue(root), collection_queue_cli.live_codes()) == [CODE]
    # The owner's computer sends Willys' catalogue to the queue as before, not to the live site.
    monkeypatch.setattr(cq, "quiet_until", lambda *a, **k: None)
    monkeypatch.setenv("MUNICIPAL_QUEUE_ENABLED", "true")
    municipal_cli.main(["relay-scopes", "--queued"])
    assert [(r["municipality_code"], r.get("queued", False)) for r in json.loads(capsys.readouterr().out)["municipalities"]] == [("1280", False), (CODE, True)]
    with pytest.raises(ValueError, match="collected"):
        validate_registry({"schema": "municipal-collection-scopes-v1", "cities": {"lund": CODE},
                           "refresh_scopes": {CODE: {**{k: scope[k] for k in ("postal_code", "enabled", "sources")}, "collected_by": "nobody"}}})


def test_a_live_municipality_has_its_campaigns_every_morning_and_its_catalogues_from_monday():
    offers, shop = {"id": CODE, "municipality_code": CODE, "kind": "offers"}, {"id": f"{CODE}:1", "municipality_code": CODE, "kind": "shop"}

    def due(unit, success, *, now=NOW, live=(CODE,), **known):
        return bool(cq.due_units([unit], {"units": {unit["id"]: {"last_success_at": success.isoformat(), **known}}}, now=now, live=live))

    yesterday, this_morning = NOW - timedelta(hours=20), NOW - timedelta(hours=2)
    assert due(offers, yesterday) and not due(offers, this_morning)
    assert not due(offers, yesterday, live=())  # Not live: once a week, as before.
    sunday, monday = NOW - timedelta(days=2), NOW - timedelta(hours=22)
    assert due(shop, sunday) and not due(shop, monday)
    # Shops that did not answer yesterday are asked again tomorrow, but the morning's round comes first.
    tried = {"last_attempt_at": yesterday.isoformat(), "next_attempt_at": (NOW + timedelta(hours=4)).isoformat()}
    assert due(offers, yesterday, **tried)
    # A round that failed altogether waits its turn, and so does a second try this morning.
    assert not due(offers, yesterday, **tried, failures=1)
    assert not due(offers, yesterday, **{**tried, "last_attempt_at": this_morning.isoformat()})


def test_the_jobs_get_the_whole_day_to_come_round_to_each_municipality(root, monkeypatch):
    environment = cq.lane_environment(root, "lidl", CODE, live=True)
    assert (environment["PRICE_COLLECTION_CADENCE"], environment["COLLECTION_WINDOW_HOURS"]) == ("mon_thu", "24")
    assert cq.lane_environment(root, "lidl", CODE)["PRICE_COLLECTION_CADENCE"] == "legacy"
    monkeypatch.setenv("PRICE_COLLECTION_CADENCE", "mon_thu")
    late, yesterday = NOW + timedelta(hours=5), NOW - timedelta(hours=20)

    def offers_due():
        row = {"last_success_at": yesterday.isoformat()}
        daily_offer_times([row], now=late)
        return datetime.fromisoformat(row["next_fetch_at"]) <= late

    tuesday_night = datetime(2026, 12, 28, 20, tzinfo=UTC)  # Monday evening; the store list was read last week.
    assert not offers_due() and scheduled_fetch_due(NOW - timedelta(days=5), now=tuesday_night) > tuesday_night
    monkeypatch.setenv("COLLECTION_WINDOW_HOURS", "24")
    assert offers_due() and scheduled_fetch_due(NOW - timedelta(days=5), now=tuesday_night) == tuesday_night
    monkeypatch.setenv("COLLECTION_WINDOW_HOURS", "200")
    with pytest.raises(ValueError, match="WINDOW"):
        offers_due()


async def test_the_worker_leaves_a_whole_copy_and_the_refresh_takes_it_over(root, scope):
    snapshot, live = await collect_hemkop(root), root.parent / "grocery_data.sqlite"
    asked(root, NOW - timedelta(hours=1))
    worker.leave_ready(root, "hemkop", CODE)
    ready, source = qs.ready_folder(root, "hemkop", CODE), qh.queue_folder(root, "hemkop", CODE)
    attempt = next((source / "attempts").iterdir()).name
    # Large files are the same file under two names, but never a database in use.
    assert os.path.samefile(source / f"attempts/{attempt}/locator.json", ready / f"attempts/{attempt}/locator.json")
    assert not os.path.samefile(source / f"attempts/{attempt}/offers.sqlite", ready / f"attempts/{attempt}/offers.sqlite")
    found = plan(scope)
    assert found["build"] and found["campaigns_ready"] == ["hemkop"] and found["catalogues_ready"] == ["lund:hemkop:4224"]
    assert not qh.live_folder("hemkop", CODE).exists()

    environment = scoped_environment(scope)
    assert qs.take_in(environment=environment, minimum_products=1) == {"campaigns": ["hemkop"], "catalogues": ["lund:hemkop:4224"], "not_taken": {}}
    state = json.loads((qh.live_folder("hemkop", CODE) / "source-state.json").read_bytes())
    assert qh.Path(state["database"]).read_bytes() == b"campaigns" and "municipal-queue" not in json.dumps(state)
    assert rows(live, "SELECT id, state, is_active FROM catalog_snapshots") == [(snapshot, "promoted", 1)]
    assert not ready.exists() and source.is_dir()
    left = plan(scope)
    assert not left["campaigns_ready"] and not left["catalogues_ready"]
    # The next morning's copy replaces it, also when the last one was never taken over.
    for _ in range(2):
        worker.leave_ready(root, "hemkop", CODE)
    qs.take_in(environment=environment, minimum_products=1)
    assert [p.name for p in qh.live_folder("hemkop", CODE).parent.iterdir()] == [CODE]
    assert not list(ready.parent.iterdir())


def test_only_the_database_in_use_is_copied_and_earlier_rounds_are_shared(root):
    """2027-01-01: four of ICA's rounds per municipality were copied twice, and the chain's folder was full."""
    source = qh.queue_folder(root, "ica_offers", CODE)
    source.mkdir(parents=True)
    names = [f"202612{day}T051112-72ac14b{day % 10}.sqlite" for day in (28, 29, 30, 31)]
    for name in [*names, "register.sqlite"]:
        (source / name).write_bytes(name.encode() * 1000)
    (source / f"{names[1]}-wal").write_bytes(b"not finished")
    cq.write_json(source / "structured-source.json", {"database": str(source / names[-1])})
    before = cq.folder_bytes(root / "ica_offers")
    assert qs.leave_ready(root, "ica_offers", CODE)
    ready = qs.ready_folder(root, "ica_offers", CODE)
    shared = {name for name in (p.name for p in source.iterdir()) if os.path.samefile(source / name, ready / name)}
    # The one in use, one with a journal and one that is not a round's keep a file of their own.
    assert shared == {names[0], names[2]}
    assert all((ready / name).read_bytes() == (source / name).read_bytes() for name in [*names, "register.sqlite"])
    # What is shared takes its place on the disk once.
    own = sum(p.stat().st_size for p in ready.iterdir() if p.name not in shared)
    assert cq.folder_bytes(root / "ica_offers") == before + own
    # The next morning today's round is an earlier one, and the live site's copy of it is shared in turn.
    live = qh.live_folder("ica_offers", CODE)
    live.parent.mkdir(parents=True, exist_ok=True)
    qh.put_in_place(ready, live)
    newest = "20270101T051112-72ac14b2.sqlite"
    (source / newest).write_bytes(b"new")
    cq.write_json(source / "structured-source.json", {"database": str(source / newest)})
    assert qs.leave_ready(root, "ica_offers", CODE)
    assert os.path.samefile(source / names[-1], ready / names[-1]) and not os.path.samefile(source / newest, ready / newest)


async def test_a_catalogue_that_does_not_pass_is_left_out_and_not_tried_at_every_pass(root, scope):
    snapshot = await collect_hemkop(root)
    asked(root, NOW)
    worker.leave_ready(root, "hemkop", CODE)
    taken = qs.take_in(environment=scoped_environment(scope))  # Needs 100 products; the shop has 8.
    assert taken["campaigns"] == ["hemkop"] and not taken["catalogues"] and list(taken["not_taken"]) == [snapshot]
    cq.write_json(scoped_environment(scope)["DEMAND_REFRESH_STATE_PATH"], {"not_taken": taken["not_taken"]})
    soon, later = datetime.now(UTC) + timedelta(hours=1), datetime.now(UTC) + timedelta(hours=7)
    assert plan(scope, soon)["not_taken"] == [snapshot] and not plan(scope, soon)["catalogues_ready"]
    assert plan(scope, later)["catalogues_ready"] == ["lund:hemkop:4224"]


async def test_one_list_waits_for_the_mornings_other_chains_but_not_all_day(root, scope, monkeypatch):
    await collect_hemkop(root)
    asked(root, datetime.now(UTC) - timedelta(days=2), lanes=("hemkop", "lidl"))
    worker.leave_ready(root, "hemkop", CODE)
    monkeypatch.setattr(qh, "newer_catalogues", lambda *a, **k: [])
    now = datetime.now(UTC)
    assert plan(scope, now)["build"]  # The first list waits for nobody.
    monkeypatch.setattr(PreparedUniverseArtifactStore, "read_active", lambda self, city: SimpleNamespace(universe_id="u1"))
    waits = plan(scope, now)
    assert not waits["work_due"] and waits["reasons"] == ["waiting_for_the_rest"] and f"lidl: {CODE}" in waits["still_collecting"]
    assert plan(scope, now + timedelta(hours=3, minutes=1))["build"]
    asked(root, now + timedelta(minutes=1), lanes=("hemkop", "lidl"))
    assert plan(scope, now + timedelta(minutes=2))["build"]


def ready_to_build(monkeypatch, codes, *, built=(), catalogue=True):
    done, active = [], dict.fromkeys(built, "old")

    def run(lock, *, started_at, command, status_writer, load_beside):
        done.append((os.environ["REFRESH_CITY"], command[-3:]))
        active[os.environ["REFRESH_CITY"]] = "new"
        status_writer({"runtime_reload": {"status": "deferred"}})
        return 2

    monkeypatch.setattr(runner, "_run_locked", run)
    monkeypatch.setattr(runner, "_write_status", lambda value: None)
    if catalogue:  # The test's shop has too few products to be taken in.
        monkeypatch.setattr(runner, "_has_catalogue", lambda: True)
    monkeypatch.setattr(PreparedUniverseArtifactStore, "read_active",
                        lambda self, city: SimpleNamespace(universe_id=active[city]) if city in active else None)
    monkeypatch.setattr(PreparedUniverseArtifactStore, "active_manifest_bytes",
                        lambda self, city: active[city].encode() if city in active else None)
    return done


async def test_the_list_is_built_without_asking_a_shop_and_a_lost_answer_from_the_app_is_not_a_new_build(root, scope, monkeypatch):
    await collect_hemkop(root)
    asked(root, datetime.now(UTC))
    worker.leave_ready(root, "hemkop", CODE)
    done = ready_to_build(monkeypatch, [CODE])
    path = scoped_environment(scope)["DEMAND_REFRESH_STATE_PATH"]
    monkeypatch.setattr(cq, "quiet_until", lambda *a, **k: None)
    assert [r["exit_code"] for r in runner._refresh_queue_served(None, [scope])] == [2]
    assert done == [("Lund", ["--no-external-refresh", "--chain", "citygross"])]
    state = cq.read_json(path, {})
    assert state["pending_runtime"] == {"universe_id": "new"} and "taken_in_at" not in state and state["failures"] == 0

    loaded = []
    monkeypatch.setattr(runner, "_confirm_loaded_runtime", lambda universe: None)
    monkeypatch.setattr(runner, "_reload_runtime", lambda: loaded.append(1) or {"new_price_universe_id": "new"})
    assert [r["exit_code"] for r in runner._refresh_queue_served(None, [scope])] == [0]
    assert loaded == [1] and len(done) == 1 and "pending_runtime" not in cq.read_json(path, {})
    assert runner._refresh_queue_served(None, [scope]) == []


async def test_a_failed_build_is_tried_again_though_nothing_is_waiting_in_the_queue(root, scope, monkeypatch):
    await collect_hemkop(root)
    asked(root, datetime.now(UTC))
    worker.leave_ready(root, "hemkop", CODE)
    monkeypatch.setattr(cq, "quiet_until", lambda *a, **k: None)
    ready_to_build(monkeypatch, [CODE], built=["Lund"])
    monkeypatch.setattr(runner, "_run_locked", lambda *a, **k: 1)
    assert [r["exit_code"] for r in runner._refresh_queue_served(None, [scope])] == [1]
    now, state = datetime.now(UTC), cq.read_json(scoped_environment(scope)["DEMAND_REFRESH_STATE_PATH"], {})
    assert state["taken_in_at"] and state["failures"] == 1
    assert not plan(scope, now)["work_due"] and plan(scope, now + timedelta(minutes=20))["build"]


async def test_a_list_that_does_not_pass_is_not_taken_for_a_new_one_because_the_old_is_still_there(root, scope, monkeypatch):
    # Jönköping and Eskilstuna 2026-12-30: exit 2, the list of the day before still in use, and nothing was tried again.
    await collect_hemkop(root)
    asked(root, datetime.now(UTC))
    worker.leave_ready(root, "hemkop", CODE)
    monkeypatch.setattr(cq, "quiet_until", lambda *a, **k: None)
    ready_to_build(monkeypatch, [CODE], built=["Lund"])
    build = runner._run_locked
    monkeypatch.setattr(runner, "_run_locked", lambda *a, **k: 2)
    assert [r["exit_code"] for r in runner._refresh_queue_served(None, [scope])] == [2]
    now, path = datetime.now(UTC), scoped_environment(scope)["DEMAND_REFRESH_STATE_PATH"]
    state = cq.read_json(path, {})
    assert state["taken_in_at"] and state["failures"] == 1 and "last_success_at" not in state and "pending_runtime" not in state
    assert not plan(scope, now)["work_due"] and plan(scope, now + timedelta(minutes=20))["build"]
    assert list(collection_queue_cli.lists_not_built()) == [CODE]

    cq.write_json(path, {key: value for key, value in state.items() if key != "retry_at"})
    monkeypatch.setattr(runner, "_run_locked", build)
    runner._refresh_queue_served(None, [scope])
    state = cq.read_json(path, {})
    assert state["failures"] == 0 and state["last_success_at"] and "taken_in_at" not in state
    assert collection_queue_cli.lists_not_built() == {}


def test_lund_and_malmo_go_first_and_the_queue_never_builds_into_their_nights(monkeypatch):
    municipalities = [{"municipality_code": code, "city": code, "postal_code": f"1000{code[-1]}", "sources": ["lidl"], "collected_by": "queue"}
                      for code in ("0180", "0183", "0184")]
    arrived = {"0180": "2026-12-29T06:00:00", "0183": "2026-12-29T05:00:00", "0184": "2026-12-29T07:00:00"}
    monkeypatch.setenv("GROCERY_DATABASE_URL", "sqlite:///unused.sqlite")
    monkeypatch.setattr(qs, "plan", lambda *, now, environment: {"work_due": True, "arrived_at": arrived[environment["MUNICIPAL_REFRESH_SCOPE"]],
                                                                 "state": {"build_seconds": 600}})
    built, clock = [], iter([0, 0, 1_000, 1_900])
    monkeypatch.setattr(runner, "_run_queue_served", lambda lock, *, started_at, load_beside: built.append(os.environ["MUNICIPAL_REFRESH_SCOPE"]) or 0)
    monkeypatch.setattr(cq, "quiet_until", lambda now, *, seconds: None)
    outcomes = runner._refresh_queue_served(None, municipalities, clock=lambda: next(clock))
    assert built == ["0183", "0180"] and outcomes[-1] == {"municipality_code": "0184", "city": "0184", "exit_code": 0, "status": "next_pass"}

    asked_for = []
    monkeypatch.setattr(cq, "quiet_until", lambda now, *, seconds: asked_for.append(seconds) or now)
    assert {r["status"] for r in runner._refresh_queue_served(None, municipalities, clock=lambda: 0)} == {"after_the_live_night"}
    assert len(built) == 2 and asked_for == [750] * 3


def test_the_ordinary_refresh_takes_its_own_municipalities_before_the_queues(root, scope, monkeypatch):
    order = []
    monkeypatch.setenv("DEMAND_REFRESH_ENABLED", "true")
    monkeypatch.setattr("deploy.scripts.backup_schedule.run_due_locked", lambda *, now: None)
    monkeypatch.setattr(runner, "demand_refresh_plan", lambda *, now: {"work_due": True, "sources": {}})
    monkeypatch.setattr(runner, "_run_demand_locked", lambda lock, *, started_at: order.append(os.environ["REFRESH_CITY"]) or 0)
    monkeypatch.setattr(runner, "_refresh_queue_served", lambda lock, scopes: order.append([s["city"] for s in scopes]) or [])
    monkeypatch.setattr(runner, "_write_status", lambda value: None)
    assert runner.main() == 0 and order == ["Malmö", ["Lund"]]


def test_the_next_pass_follows_at_once_while_lists_are_left(root, scope, monkeypatch):
    """2027-01-01: every half hour of lists was followed by a quarter of an hour of nothing."""
    events, held = [], []

    class Lease:
        def acquire(self):
            if held and held.pop(0):
                raise runner.RefreshAlreadyRunningError("held")
            events.append("lock")

        def release(self):
            events.append("free")

    left = {"municipality_code": CODE, "city": "Lund", "exit_code": 0, "status": "next_pass"}
    passes = iter([[left], [{**left, "status": "built", "exit_code": 1}, left], []])
    monkeypatch.setenv("DEMAND_REFRESH_ENABLED", "true")
    monkeypatch.setattr(runner, "_operations_lock", Lease)
    monkeypatch.setattr(runner, "sleep", lambda seconds: events.append(seconds))
    monkeypatch.setattr("deploy.scripts.backup_schedule.run_due_locked", lambda *, now: events.append("backup"))
    monkeypatch.setattr(runner, "demand_refresh_plan", lambda *, now: {"work_due": True, "sources": {}})
    monkeypatch.setattr(runner, "_run_demand_locked", lambda lock, *, started_at: events.append(os.environ["REFRESH_CITY"]) or 0)
    monkeypatch.setattr(runner, "_refresh_queue_served", lambda lock, scopes: next(passes))
    monkeypatch.setattr(runner, "_write_status", lambda value: events.append(value["status"]))
    monkeypatch.setattr("deploy.scripts.storage_maintenance.run_due_locked", lambda: events.append("tidy") or 1 / 0)

    # Every pass begins with the backup and Malmö, and the lock is free in between. The failure is what is answered.
    # Tidying waits until no list is left, and what goes wrong there stops nothing.
    each = ["lock", "backup", "Malmö"]
    assert runner.main() == 1
    assert events == [*each, "complete", "free", 20, *each, "failed", "free", 20, *each, "complete", "tidy", "free"]

    # Somebody took the lock in between: nothing is written over what it does, and it is not waited for.
    events.clear()
    passes, held[:] = iter([[left]]), [False, True]
    assert runner.main() == 0 and events == [*each, "complete", "free", 20]


async def test_a_municipality_with_campaigns_only_waits_for_a_catalogue_without_trying_again(root, scope, monkeypatch):
    await collect_hemkop(root)
    asked(root, datetime.now(UTC))
    worker.leave_ready(root, "hemkop", CODE)
    done = ready_to_build(monkeypatch, [CODE], catalogue=False)
    path = scoped_environment(scope)["DEMAND_REFRESH_STATE_PATH"]
    monkeypatch.setattr(cq, "quiet_until", lambda *a, **k: None)
    brought = qh.bring_catalogues
    monkeypatch.setattr(qh, "bring_catalogues", lambda *a, **k: (_ for _ in ()).throw(ValueError("too few products")))
    assert [r["exit_code"] for r in runner._refresh_queue_served(None, [scope])] == [0]
    state = cq.read_json(path, {})
    assert not done and state["waits_for_catalogue"] and "taken_in_at" not in state
    assert runner._refresh_queue_served(None, [scope]) == []

    monkeypatch.setattr(qh, "bring_catalogues", lambda root, found, *, environment, minimum_products: brought(root, found, environment=environment, minimum_products=1))
    cq.write_json(path, {**state, "not_taken": {}})
    assert [r["exit_code"] for r in runner._refresh_queue_served(None, [scope])] == [2]
    assert len(done) == 1 and "waits_for_catalogue" not in cq.read_json(path, {})


def read_ica(root, tmp_path, monkeypatch, shops):
    """Primat's daily job has finished these ICA shops, number -> when, and the morning's other chains are in."""
    import sqlite3

    asked(root, datetime.now(UTC))
    path = tmp_path / "catalog.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS stores(store_id TEXT PRIMARY KEY, store_json TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS store_rounds(store_id TEXT PRIMARY KEY, municipality_code TEXT, completed_at TEXT)")
        for shop, at in shops.items():
            db.execute("INSERT OR REPLACE INTO stores VALUES (?, '{}')", (shop,))
            db.execute("INSERT OR REPLACE INTO store_rounds VALUES (?,?,?)", (shop, CODE, at and at.isoformat()))
    db.close()
    monkeypatch.setenv("PRIMAT_ICA_CATALOG_DB", str(path))
    monkeypatch.setenv("ICA_PRIMAT_BASE_ENABLED", "true")


def closed_ica(monkeypatch, tmp_path, *, shops=("ica:1",), error=None):
    import sys
    from types import ModuleType

    calls = []

    def close_for_build(**kwargs):
        calls.append(kwargs)
        if error:
            raise error
        path = tmp_path / "ica.json"
        path.write_text("{}")
        return SimpleNamespace(path=path if shops else None, shops=dict.fromkeys(shops, 9000), left_out={})

    module = ModuleType("app.services.ica_catalogue_base")
    module.close_for_build = close_for_build
    monkeypatch.setitem(sys.modules, "app.services.ica_catalogue_base", module)
    monkeypatch.setattr(cq, "quiet_until", lambda *a, **k: None)
    return calls


async def test_a_finished_ica_shop_gives_a_new_list_and_the_next_list_keeps_its_prices(root, scope, monkeypatch, tmp_path):
    calls, seen = closed_ica(monkeypatch, tmp_path), []
    ready_to_build(monkeypatch, [CODE], built=["Lund"])

    def run(lock, *, started_at, command, status_writer, load_beside):
        seen.append((os.environ["OWN_SOURCES_ONLY"], command))
        status_writer({"runtime_reload": {"new_price_universe_id": "old"}})
        return 0

    monkeypatch.setattr(runner, "_run_locked", run)
    monkeypatch.setenv("OWN_SOURCES_ONLY", "true")
    read_ica(root, tmp_path, monkeypatch, {"ica:1": NOW - timedelta(hours=1), "ica:2": None})
    assert runner._refresh_queue_served(None, [scope])[0]["exit_code"] == 0
    assert calls[0]["shops"] == ["ica:1"] and seen[0][0] == "false"
    assert seen[0][1][-2:] == ["--external-cache", f"Lund={tmp_path / 'ica.json'}"] and not (tmp_path / "ica.json").exists()
    assert os.environ["OWN_SOURCES_ONLY"] == "true"
    assert runner._refresh_queue_served(None, [scope]) == []  # Nothing new.

    await collect_hemkop(root)
    asked(root, datetime.now(UTC))
    worker.leave_ready(root, "hemkop", CODE)
    runner._refresh_queue_served(None, [scope])
    assert len(calls) == 1 and seen[1][0] == "false" and "--external-cache" not in seen[1][1]


async def test_an_ica_shop_left_out_for_want_of_a_register_is_used_once_the_register_has_it(root, scope, monkeypatch, tmp_path):
    from grocery_data.app.services import ica_offer_job

    calls, register = closed_ica(monkeypatch, tmp_path), {}
    ready_to_build(monkeypatch, [CODE], built=["Lund"])
    monkeypatch.setattr(ica_offer_job, "stores_in_municipality", lambda *, city, root: register)
    read_ica(root, tmp_path, monkeypatch, {"ica:1": NOW - timedelta(hours=1)})
    path = scoped_environment(scope)["DEMAND_REFRESH_STATE_PATH"]
    cq.write_json(path, {"ica_base": {"ica:1": (NOW - timedelta(hours=1)).isoformat()}, "ica_shops": {},
                         "ica_left_out": {"ica:1": "not_in_icas_own_register"}})
    assert runner._refresh_queue_served(None, [scope]) == []  # It gives no list of its own.

    await collect_hemkop(root)

    def next_morning():
        asked(root, datetime.now(UTC))
        worker.leave_ready(root, "hemkop", CODE)
        assert runner._refresh_queue_served(None, [scope])[0]["exit_code"] == 2

    next_morning()
    assert not calls  # ICA still does not name the shop.
    register["1"] = object()
    next_morning()
    state = cq.read_json(path, {})
    assert calls[0]["shops"] == ["ica:1"] and calls[0]["official"] is register
    assert state["ica_shops"] == {"ica:1": 9000} and state["ica_left_out"] == {}


async def test_ica_that_cannot_be_used_never_stops_the_other_chains(root, scope, monkeypatch, tmp_path):
    calls = closed_ica(monkeypatch, tmp_path, error=ValueError("no link"))
    done = ready_to_build(monkeypatch, [CODE], built=["Lund"])
    read_ica(root, tmp_path, monkeypatch, {"ica:1": NOW - timedelta(hours=1)})
    assert runner._refresh_queue_served(None, [scope])[0]["exit_code"] == 2
    assert done == [("Lund", ["--no-external-refresh", "--chain", "citygross"])] and len(calls) == 1
    state = cq.read_json(scoped_environment(scope)["DEMAND_REFRESH_STATE_PATH"], {})
    assert state["ica_failed"]["reason"] == "no link" and "ica_base" not in state
    assert not qs.plan(now=datetime.now(UTC), environment=scoped_environment(scope))["ica_ready"]
    assert qs.plan(now=datetime.now(UTC) + timedelta(hours=7), environment=scoped_environment(scope))["ica_ready"] == ["ica:1"]


def test_two_failed_lists_with_ica_are_followed_by_one_without(root, scope, monkeypatch, tmp_path):
    closed_ica(monkeypatch, tmp_path)
    ready_to_build(monkeypatch, [CODE], built=["Lund"])
    used, build = [], runner._run_locked

    def run(lock, **known):
        used.append(os.environ.get("OWN_SOURCES_ONLY"))
        return 1 if used[-1] == "false" else build(lock, **known)

    monkeypatch.setattr(runner, "_run_locked", run)
    monkeypatch.setenv("OWN_SOURCES_ONLY", "true")
    read_ica(root, tmp_path, monkeypatch, {"ica:1": NOW - timedelta(hours=1)})
    path = scoped_environment(scope)["DEMAND_REFRESH_STATE_PATH"]
    for _ in range(3):
        runner._refresh_queue_served(None, [scope])
        state = cq.read_json(path, {})
        state.pop("retry_at", None)
        cq.write_json(path, state)
    assert used == ["false", "false", "true"] and state["failures"] == 0
    assert state["ica_failed"]["reason"] == "two_failed_lists"


def test_a_municipality_with_ica_only_gets_its_first_list(root, scope, monkeypatch, tmp_path):
    closed_ica(monkeypatch, tmp_path)
    ready_to_build(monkeypatch, [CODE], catalogue=False)
    monkeypatch.setattr(runner, "_has_catalogue", lambda: False)
    read_ica(root, tmp_path, monkeypatch, {"ica:1": NOW - timedelta(hours=1)})
    assert runner._refresh_queue_served(None, [scope])[0]["exit_code"] == 2
    assert "waits_for_catalogue" not in cq.read_json(scoped_environment(scope)["DEMAND_REFRESH_STATE_PATH"], {})
