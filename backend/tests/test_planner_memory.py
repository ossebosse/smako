"""Memory reclamation never invalidates live request-owned state."""
import gc
import weakref

import pytest
from app.services import planner_memory


class State:
    pass


@pytest.mark.parametrize("generation", [1, 2])
def test_unreachable_cycles_are_collected_and_live_state_is_retained(monkeypatch, generation):
    monkeypatch.setattr(planner_memory, "_allocator_trim", lambda: None)
    live = State()
    live.certificate = {"owner": "synthetic", "winner": ["same-exact-recipe"]}
    unused = State()
    unused.cycle = unused
    reference = weakref.ref(unused)
    previous = gc.isenabled()
    gc.disable()
    try:
        del unused
        assert reference() is not None
        report = planner_memory.release_idle_memory(generation=generation)
    finally:
        if previous:
            gc.enable()
    assert reference() is None
    assert live.certificate == {"owner": "synthetic", "winner": ["same-exact-recipe"]}
    assert report["allocator_supported"] is False
    assert report["allocator_released"] is None
    assert report["generation"] == generation


@pytest.mark.asyncio
async def test_admission_cleanup_is_shared_once_across_worker_contexts_and_reset():
    import asyncio

    assert not planner_memory.consume_admission_cleanup()
    with planner_memory.admission_cleanup_scope():
        claimed = await asyncio.gather(*(asyncio.to_thread(
            planner_memory.consume_admission_cleanup) for _ in range(8)))
        assert claimed.count(True) == 1
        assert not planner_memory.consume_admission_cleanup()
    assert not planner_memory.consume_admission_cleanup()


def test_nested_or_failed_scope_does_not_consume_or_leak_another_jobs_credit():
    with planner_memory.admission_cleanup_scope():
        with pytest.raises(RuntimeError), planner_memory.admission_cleanup_scope():
            assert planner_memory.consume_admission_cleanup()
            raise RuntimeError("failed synthetic build")
        assert planner_memory.consume_admission_cleanup()
        assert not planner_memory.consume_admission_cleanup()
    assert not planner_memory.consume_admission_cleanup()


def test_after_a_job_the_frozen_state_is_not_collected_again_until_the_interval(monkeypatch):
    """Owner report 2026-12-04: a full collection after every plan stopped the
    app for 4-5 s. After a job only new objects are collected; the frozen state
    once a day."""
    import gc
    import time

    from app.services import planner_memory

    full = []
    monkeypatch.setattr(planner_memory, "reclaim_and_freeze", lambda: full.append(1) or 0)
    try:
        monkeypatch.setattr(planner_memory, "_last_full_reclaim", time.monotonic())
        young = [[] for _ in range(10)]
        planner_memory.reclaim_after_job()
        assert full == [] and gc.get_freeze_count() >= len(young)
        monkeypatch.setattr(planner_memory, "_last_full_reclaim",
                            time.monotonic() - planner_memory.FULL_RECLAIM_INTERVAL_SECONDS)
        planner_memory.reclaim_after_job()
        assert full == [1]
        planner_memory.reclaim_after_job()  # the full one counts from now
        assert full == [1]
    finally:
        gc.unfreeze()


def test_the_first_job_after_a_start_does_not_collect_everything(monkeypatch):
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("planner_memory_after_a_start", planner_memory.__file__)
    started = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, started)
    spec.loader.exec_module(started)
    started.reclaim_and_freeze = lambda: pytest.fail("a full collection right after a start")
    try:
        started.reclaim_after_job()
    finally:
        gc.unfreeze()


def test_a_full_collection_while_background_work_builds_looks_through_nothing():
    """After every new price list the site stood still for 1-2 s, four times (2026-12-28)."""
    looked_at = []

    def note(phase, info):
        if phase == "stop" and info["generation"] == 2:
            looked_at.append(sum(len(gc.get_objects(n)) for n in range(3)))

    try:
        with planner_memory.building_what_stays():
            gc.callbacks.append(note)
            with planner_memory.building_what_stays():  # two pieces of work at once
                stays = [[number] for number in range(50_000)]
                gc.collect()
            gc.collect()
            gc.callbacks.remove(note)
            assert max(looked_at) < len(stays) / 10
            waiting = State()
            waiting.cycle = waiting
            gone = weakref.ref(waiting)
            del waiting
            gc.collect(1)  # Young garbage is still collected.
            assert gone() is None
        assert planner_memory._aside_before_full_collection not in gc.callbacks
        assert gc.get_freeze_count() >= len(stays)
    finally:
        gc.unfreeze()
