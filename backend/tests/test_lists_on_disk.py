"""A published list gets its file from a process of its own, and the app opens it (owner goal 2026-12-27)."""
from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

import pytest
from app.services import campaign_recipes, lists_on_disk, planner_processes, price_list_on_disk
from app.services import price_universe_snapshot as snapshots
from app.services.beta_observability import reload_active_price_universe
from app.services.price_universe_runtime import PreparedPriceUniverseManager

from backend.tests.test_personal_planning_v2 import prepared, product
from backend.tests.test_price_universe_snapshot import _artifact


@pytest.fixture
def work(monkeypatch):
    """What was worked out; the work is done here instead of in a process of its own."""
    done = []

    def here(artifact):
        done.append(artifact)
        return lists_on_disk.write(artifact) > 0

    monkeypatch.setattr(lists_on_disk, "_in_a_process", here)
    monkeypatch.setattr(campaign_recipes, "build", lambda prepared, _settings, *, pause: campaign_recipes.Links(
        prepared.universe.universe_id, (), {}))
    return done


@pytest.fixture
def published(tmp_path, monkeypatch):
    monkeypatch.setenv("SMAKO_PREPARED_SNAPSHOT_ROOT", str(tmp_path / "prepared"))
    return _artifact(prepared(product("Mjölk", 1000, "ml", 12, store="ica"),
                              product("Pasta Penne", 500, "g", 11, store="willys", gtin="7310865004703")), tmp_path)


def files():
    return sorted(lists_on_disk.folder().glob("*"))


def test_a_published_list_is_written_once_and_then_read_from_its_file(published, work):
    whole = PreparedPriceUniverseManager().load_file_and_activate(published, whole=True)
    assert whole.ahead is None and not list(lists_on_disk.folder().parent.glob("*.pickle"))
    assert lists_on_disk.open_saved(published) is None

    assert lists_on_disk.make(published) and lists_on_disk.make(published)
    assert work == [published] and len(files()) == 1
    manager = PreparedPriceUniverseManager()
    read = manager.load_file_and_activate(published)
    assert read.ahead is not None and manager.artifacts == {read.universe.key.scope_id: published.resolve()}
    assert manager.get_active(read.universe.key.scope_id) is read
    assert tuple(read.universe.products) == tuple(whole.universe.products)
    assert manager.load_file_and_activate(published, whole=True).ahead is None


def test_a_file_belongs_to_one_version_and_one_set_of_product_facts(published, work, monkeypatch):
    from app.services import personal_source_facts

    assert lists_on_disk.make(published)
    with monkeypatch.context() as other:
        other.setattr(personal_source_facts, "_source_fingerprint", lambda: (("newer", 1, 2),))
        assert lists_on_disk.open_saved(published) is None
    with monkeypatch.context() as other:
        other.setattr(snapshots, "_fingerprint", "b" * 64)
        assert lists_on_disk.open_saved(published) is None
        assert lists_on_disk.make(published)
        assert len(files()) == 2
        # The other version may be running; its file stays for some days.
        lists_on_disk.tidy([published])
        assert len(files()) == 2
        for path in files():
            os.utime(path, (time.time() - lists_on_disk.OTHER_VERSIONS_SECONDS - 60,) * 2)
        lists_on_disk.tidy([published])
        assert [path.name.split("-")[1] for path in files()] == ["b" * 24 + ".tables"]
        lists_on_disk.tidy([])
        assert files() == []


def test_a_list_read_into_memory_at_the_start_leaves_it(published, work):
    manager = PreparedPriceUniverseManager()
    started = manager.load_file_and_activate(published)
    assert started.ahead is None
    assert lists_on_disk.replace_in_memory(manager) == 1
    now = manager.get_active(started.universe.key.scope_id)
    assert now.ahead is not None and now.universe.universe_id == started.universe.universe_id
    assert lists_on_disk.replace_in_memory(manager) == 0 and work == [published]


def test_the_site_keeps_its_list_when_the_file_cannot_be_made(published, monkeypatch):
    monkeypatch.setattr(lists_on_disk, "_in_a_process", lambda _artifact: False)
    manager = PreparedPriceUniverseManager()
    started = manager.load_file_and_activate(published)
    assert lists_on_disk.replace_in_memory(manager) == 0
    assert manager.get_active(started.universe.key.scope_id) is started

    monkeypatch.setattr(planner_processes, "memory_for", lambda _size: False)
    monkeypatch.setattr(lists_on_disk, "WAIT_SECONDS", 0)
    with pytest.raises(lists_on_disk.NoMemory):
        lists_on_disk.make(published)
    assert lists_on_disk.replace_in_memory(manager) == 0
    assert manager.get_active(started.universe.key.scope_id) is started


def test_without_a_folder_lists_stay_in_memory(published, monkeypatch):
    monkeypatch.setenv("SMAKO_LISTS_ON_DISK", "0")
    assert lists_on_disk.folder() is None and not lists_on_disk.make(published)
    assert PreparedPriceUniverseManager().load_file_and_activate(published).ahead is None
    monkeypatch.delenv("SMAKO_LISTS_ON_DISK")
    monkeypatch.delenv("SMAKO_PREPARED_SNAPSHOT_ROOT")
    assert lists_on_disk.folder() is None and not lists_on_disk.make(published)
    lists_on_disk.tidy([published])


async def test_a_new_list_is_made_before_the_swap(published, work, monkeypatch):
    manager, application = PreparedPriceUniverseManager(), SimpleNamespace(state=SimpleNamespace())
    monkeypatch.setattr(campaign_recipes, "schedule", lambda *_a, **_k: None)

    async def prewarmed(_settings, manager):
        return SimpleNamespace(status="not_run")

    result = await reload_active_price_universe(
        application, SimpleNamespace(price_universe_cache_root="unused", price_universe_city="Lund",
                                     price_universe_prewarm_enabled=False),
        artifact_store_factory=lambda _root: SimpleNamespace(resolve_active_artifact=lambda _city: published),
        projection_builder=lambda *_a, **_k: pytest.fail("a list on disk needs no projection of the whole list"),
        prewarm_runner=prewarmed, source_facts_warmer=lambda *_a: None, active_manager=manager)
    [active] = manager.active_universes()
    assert active.ahead is not None and work == [published]
    assert result["changed"] and result["new_price_universe_id"] == active.universe.universe_id
    assert result["pricing_projection"] == "on_disk"
    assert manager.artifacts == {active.universe.key.scope_id: published}


async def test_a_queue_served_list_is_not_read_whole_when_its_file_cannot_be_written(published, monkeypatch):
    from grocery_data.app.services import municipal_rollout

    scopes = {"Solna": {"collected_by": "queue"}, "Malmö": {}}
    monkeypatch.setattr(municipal_rollout, "scope_for_city", scopes.get)
    monkeypatch.setattr(lists_on_disk, "make", lambda _artifact: False)
    monkeypatch.setattr(campaign_recipes, "schedule", lambda *_a, **_k: None)

    async def prewarmed(_settings, manager):
        return SimpleNamespace(status="not_run")

    async def reload(city):
        manager = PreparedPriceUniverseManager()
        await reload_active_price_universe(
            SimpleNamespace(state=SimpleNamespace()),
            SimpleNamespace(price_universe_cache_root="unused", price_universe_city=city, price_universe_prewarm_enabled=False),
            artifact_store_factory=lambda _root: SimpleNamespace(resolve_active_artifact=lambda _city: published),
            projection_builder=lambda *_a, **_k: SimpleNamespace(status="hit"),
            prewarm_runner=prewarmed, source_facts_warmer=lambda *_a: None, active_manager=manager)
        return manager

    assert (await reload("Malmö")).active_universes()[0].ahead is None  # Its own collection: as before.
    with pytest.raises(RuntimeError, match="could not be written"):
        await reload("Solna")


def test_a_list_nobody_asks_about_lets_go_of_what_it_has_read(published, work):
    lists_on_disk.make(published)
    manager = PreparedPriceUniverseManager()
    read = manager.load_file_and_activate(published)
    first, answers = read.universe.products[0], read.package_cache
    assert read.universe.products[0] is first
    assert lists_on_disk.let_unused_go(manager) == 0 and read.package_cache is answers
    assert lists_on_disk.let_unused_go(manager, after=0) == 1
    assert read.package_cache is not answers
    again = read.universe.products[0]
    assert again == first and again is not first
    assert read.ahead.let_go() and not read.ahead.let_go()


def test_the_release_writes_the_file_of_every_area(published, work, monkeypatch):
    monkeypatch.setattr(lists_on_disk, "published", lambda _settings: [published])
    assert lists_on_disk.write_before_release(None) and work == [published]
    assert lists_on_disk.write_before_release(None) and work == [published]
    lists_on_disk.tidy([])
    monkeypatch.setattr(lists_on_disk, "_in_a_process", lambda _artifact: False)
    assert not lists_on_disk.write_before_release(None)
    monkeypatch.setenv("SMAKO_LISTS_ON_DISK", "0")
    assert not lists_on_disk.write_before_release(None)


def test_a_release_writes_as_many_lists_at_a_time_as_there_is_memory_for(tmp_path, monkeypatch):
    """Fifty municipalities of 2-3 minutes each, one at a time, would take hours (2026-12-29)."""
    paths = [tmp_path / f"{n}.json" for n in range(6)]
    for n, path in enumerate(paths):
        path.write_bytes((b"\x1f\x8b" if n == 5 else b"{") + bytes(1_000 * (n + 1)))
    sizes = {path: lists_on_disk.needed(path) for path in paths}
    assert sizes[paths[0]] < sizes[paths[4]] < sizes[paths[5]] <= lists_on_disk.NEEDED_BYTES
    running, most, order, lock = [], [], [], threading.Lock()

    def write(path):
        with lock:
            running.append(path), order.append(path), most.append(len(running))
        time.sleep(0.05)
        with lock:
            running.remove(path)
        return path != paths[2]

    monkeypatch.setattr(lists_on_disk, "_in_a_process", write)
    monkeypatch.setattr(lists_on_disk, "open_saved", lambda path: object() if path in order else None)
    monkeypatch.setattr(planner_processes, "_available_bytes", lambda: 2 * sizes[paths[5]] + 1)
    assert not lists_on_disk.make_all(paths)  # One could not be written; the others were.
    assert sorted(order) == paths and order[0] == paths[5] and max(most) == 2
    order.clear(), most.clear()
    monkeypatch.setattr(planner_processes, "_available_bytes", lambda: 1)
    lists_on_disk.make_all(paths)
    assert max(most) == 1


def test_a_queue_served_list_without_its_file_waits_for_it_and_is_never_read_whole_at_the_start(published, monkeypatch):
    from app import main
    from app.services import municipal_runtime, price_list_limits

    monkeypatch.setattr(municipal_runtime, "configured_areas", lambda _settings: [
        {"city": "Lund"}, {"city": "Solna", "collected_by": "queue"}, {"city": "Kiruna", "collected_by": "queue"}])
    checked = []
    monkeypatch.setattr(price_list_limits, "artifact_store", lambda _root: SimpleNamespace(
        resolve_active_artifact=lambda city, *, verify_hash=True: checked.append((city, verify_hash)) or (None if city == "Kiruna" else published)))
    settings = SimpleNamespace(price_universe_required=True, price_universe_cache_root="unused", price_universe_city="Lund")
    manager = PreparedPriceUniverseManager()
    main.load_configured_price_universe(settings, manager=manager)
    assert manager.waiting == {"city:solna": published} and checked == [("Lund", True), ("Solna", False), ("Kiruna", False)]
    [whole] = manager.active_universes()
    assert whole.ahead is None  # Lund's own list is read into memory, as before.

    # From here on one list stands for both; only the waiting one is looked at.
    scope, written, new = whole.universe.key.scope_id, [], PreparedPriceUniverseManager
    monkeypatch.setattr(lists_on_disk, "_in_a_process", lambda path: written.append(path) or True)
    monkeypatch.setattr(lists_on_disk, "open_saved", lambda path: whole if path in written else None)
    monkeypatch.setattr(lists_on_disk, "WAIT_SECONDS", 0)
    manager = new()
    manager.waiting = {scope: published}
    monkeypatch.setattr(planner_processes, "memory_for", lambda _size: False)
    assert lists_on_disk.replace_in_memory(manager) == 0 and manager.waiting and not written  # Tried again later.
    monkeypatch.setattr(planner_processes, "memory_for", lambda _size: True)
    assert lists_on_disk.replace_in_memory(manager) == 1 and not manager.waiting and written == [published]
    assert manager.get_active(scope) is whole and manager.artifacts == {scope: published}

    manager, damaged = new(), published.with_name("f" * 64 + ".json")
    damaged.write_bytes(published.read_bytes())
    manager.waiting = {scope: damaged}
    assert lists_on_disk.replace_in_memory(manager) == 0 and not manager.waiting and damaged not in written
    # The next start opens the file at once.
    main.load_configured_price_universe(settings, manager=(manager := new()))
    assert not manager.waiting and manager.active_universes() == (whole,)


@pytest.mark.slow
def test_the_file_is_written_by_a_real_process_of_its_own(published, monkeypatch):
    monkeypatch.setenv("COMPLETE_RECIPES_ENABLED", "true")
    assert lists_on_disk.make(published)
    read = lists_on_disk.open_saved(published)
    assert isinstance(read, type(price_list_on_disk.open_list(files()[0], source_sha256=lists_on_disk._place(published)[1])))
    assert read.ahead.links.universe_id == read.universe.universe_id and len(read.ahead.links.needs) > 100
