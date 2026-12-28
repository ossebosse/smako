"""An unused warm plan process gives its memory back. No fork here, so it runs on every system."""
import pytest
from app.services import planner_processes as pp


@pytest.mark.parametrize("used_again", [False, True])
def test_a_warm_process_nobody_uses_gives_its_memory_back(monkeypatch, used_again):
    """2026-12-27: one held 4 GB on the beta long after its plan was done."""
    stopped, timers = [], []

    class Timer:
        def __init__(self, seconds, call):
            timers.append((seconds, call))

        def start(self):
            pass

    monkeypatch.setattr(pp, "_stop", stopped.append)
    monkeypatch.setattr(pp.threading, "Timer", Timer)
    worker = {"pid": 4711, "plans": 1}
    monkeypatch.setattr(pp, "_warm_idle", [])
    monkeypatch.setattr(pp, "_warm_all", [worker])
    pp._warm_keep(worker)
    assert timers[0][0] == 600 and pp._warm_idle == [worker] and not stopped
    if used_again:  # Taken by a new plan, and kept again after it.
        assert pp._warm_take() is worker
        timers[0][1]()
        assert not stopped
        worker["plans"] += 1
        pp._warm_keep(worker)
        timers[0][1]()
        assert not stopped and pp._warm_idle == [worker]
    timers[-1][1]()
    assert stopped == [4711] and not pp._warm_idle and not pp._warm_all


def test_a_new_plan_process_gets_its_own_unlocked_locks():
    """2026-12-28: a copy of the app made while someone held a lock waited for it until its time was up."""
    from app.models import compact
    from app.services import receipt_prices
    from app.services.price_universe_runtime import (
        GLOBAL_PREPARED_PRICE_UNIVERSES,
        MenuSearchResultCache,
    )

    cache = MenuSearchResultCache()
    held = [compact._POOL_LOCK, receipt_prices._LOCK, GLOBAL_PREPARED_PRICE_UNIVERSES._lock, cache._compute_lock]
    pp._reinit_after_fork()  # What a new process does first.
    new = [compact._POOL_LOCK, receipt_prices._LOCK, GLOBAL_PREPARED_PRICE_UNIVERSES._lock, cache._compute_lock]
    assert all(a is not b and type(a) is type(b) for a, b in zip(held, new, strict=True))
