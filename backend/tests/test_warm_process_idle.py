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
