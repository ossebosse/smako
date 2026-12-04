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
    once an hour (and after each price reload)."""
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

