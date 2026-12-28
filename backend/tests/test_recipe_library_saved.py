"""The recipe library is read back from a file at the next start (2026-12-28)."""
from __future__ import annotations

import inspect
import os
import threading
import time

import pytest
from app.services import meal_library_content as content
from app.services import price_universe_snapshot as snapshot
from app.services import recipe_library as library
from app.services import recipe_library_saved as saved
from app.services.computed_once import computed_once


@pytest.fixture
def small_library(monkeypatch, tmp_path):
    """One real pack is the whole library, and a folder to save it in."""
    entry = min(content.manifest_entries()["current"], key=lambda e: (content.ROOT / e["file"]).stat().st_size)
    manifest = {"schema_version": content.MANIFEST_SCHEMA, "current": [entry], "history": []}
    monkeypatch.setattr(content, "manifest_entries", lambda root=content.ROOT: manifest)
    monkeypatch.setenv("SMAKO_PREPARED_SNAPSHOT_ROOT", str(tmp_path))
    monkeypatch.setattr(snapshot, "_fingerprint", "a" * 64)
    scaled = dict(library._SCALED)
    library.reset_library_caches()
    yield tmp_path
    monkeypatch.undo()
    library.reset_library_caches()
    library._SCALED.clear()
    library._SCALED.update(scaled)


def _next_start(monkeypatch, *, packs_readable=False):
    library.reset_library_caches()
    library._SCALED.clear()
    if not packs_readable:
        def never(*_args):
            raise AssertionError("the packs were read again")
        monkeypatch.setattr(content, "_entry_recipes", never)


def test_the_next_start_gets_equal_recipes_without_reading_the_packs(small_library, monkeypatch):
    recipes = library._registered()
    portions = {n: library._registered_portions(n) for n in (1, 2, 3, 4, 6)}
    assert recipes and saved.write_if_missing() is True
    assert saved.write_if_missing() is False  # once per code version

    _next_start(monkeypatch)
    assert library._registered() == recipes and library._registered()[0] is not recipes[0]
    assert {n: library._registered_portions(n) for n in portions} == portions
    assert library._current_issued_index(2)
    assert all(library.validate_recipe_design(r) for r in library._registered_portions(2))


def test_everything_read_back_shares_the_same_recipes(small_library, monkeypatch):
    library._registered()
    saved.write_if_missing()
    _next_start(monkeypatch)
    recipes = {id(r) for r in library._registered()}
    # Older versions are looked up through the packs, by the recipe object itself.
    [pack] = content.current_packs().values()
    assert any(id(r) in recipes for r in pack)
    source = next(r for r in library._registered() if library.supports_servings(r, 2))
    before = len(library._SCALED)
    own = library._scaled(source, 2)
    assert len(library._SCALED) == before  # nothing is worked out again
    own.ingredients.clear()
    assert library._scaled(source, 2).ingredients  # and nobody changes what the others get


def test_another_library_or_code_version_reads_the_packs(small_library, monkeypatch):
    recipes = library._registered()
    saved.write_if_missing()
    monkeypatch.setattr(snapshot, "_fingerprint", "b" * 64)
    assert saved.read() is None
    monkeypatch.setattr(snapshot, "_fingerprint", "a" * 64)
    assert saved.read() is not None
    monkeypatch.setattr(library, "LIBRARY_VERSION", "another")
    assert saved.read() is None
    _next_start(monkeypatch, packs_readable=True)
    assert library._registered() == recipes


def test_a_damaged_file_only_costs_time(small_library, monkeypatch):
    recipes = library._registered()
    saved.write_if_missing()
    [file] = small_library.glob("library-*.pickle")
    file.write_bytes(file.read_bytes()[:-20] + b"x" * 20)
    _next_start(monkeypatch, packs_readable=True)
    assert library._registered() == recipes


def test_nothing_is_saved_without_a_folder(small_library, monkeypatch):
    monkeypatch.delenv("SMAKO_PREPARED_SNAPSHOT_ROOT")
    assert saved.write_if_missing() is False and saved.read() is None
    assert not list(small_library.iterdir())


def test_a_second_thread_waits_instead_of_doing_the_same_work():
    calls = []

    @computed_once(maxsize=2)
    def slow(value):
        calls.append(value)
        time.sleep(.05)
        return [value]

    found = []
    threads = [threading.Thread(target=lambda: found.append(slow(1))) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert calls == [1] and len({id(value) for value in found}) == 1
    slow(2), slow(3), slow(3)
    assert calls == [1, 2, 3]
    slow(1)  # only the latest two are kept
    assert calls == [1, 2, 3, 1]
    slow.cache_clear()
    slow(1)
    assert calls[-2:] == [1, 1]


def test_a_failure_is_not_kept():
    results = [ValueError("no"), 7]

    @computed_once(maxsize=1)
    def once():
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    with pytest.raises(ValueError):
        once()
    assert once() == 7 == once()


def test_a_value_already_there_never_waits_for_another():
    release, started = threading.Event(), threading.Event()

    @computed_once(maxsize=4)
    def work(value):
        if value == "slow":
            started.set()
            release.wait(5)
        return value

    work("ready")
    thread = threading.Thread(target=work, args=("slow",))
    thread.start()
    assert started.wait(5)
    begun = time.monotonic()
    assert work("ready") == "ready" and work("new") == "new"
    assert time.monotonic() - begun < 1
    release.set()
    thread.join()


@pytest.mark.skipif(not hasattr(os, "fork"), reason="plan processes are forked on Linux only")
def test_a_forked_plan_process_is_not_stopped_by_a_lock_held_in_the_app():
    release, started = threading.Event(), threading.Event()

    @computed_once(maxsize=1)
    def work():
        if threading.current_thread() is not threading.main_thread():
            started.set()
            release.wait(10)
        return 5

    thread = threading.Thread(target=work)
    thread.start()
    assert started.wait(5)
    pid = os.fork()
    if pid == 0:
        os._exit(work())
    deadline = time.monotonic() + 5
    while (done := os.waitpid(pid, os.WNOHANG))[0] == 0 and time.monotonic() < deadline:
        time.sleep(.02)
    if done[0] == 0:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
    release.set()
    thread.join()
    assert done[0] == pid and os.waitstatus_to_exitcode(done[1]) == 5


def test_the_recipe_pages_do_not_run_in_the_site_s_own_thread():
    from app.api import plan

    for handler in (plan.recipe_search, plan.recipe_library_metadata, plan.recipe_from_library):
        assert not inspect.iscoroutinefunction(handler)
