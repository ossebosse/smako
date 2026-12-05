"""The app holds back optional work while a price refresh runs (2026-12-05)."""
import asyncio
import os
from types import SimpleNamespace

import pytest
from app.services import nutrition_prewarm, refresh_activity
from app.services import planner_processes as pp


@pytest.fixture(autouse=True)
def fresh_cache():
    refresh_activity.clear_cache()
    yield
    refresh_activity.clear_cache()


def lock_file(tmp_path):
    folder = tmp_path / refresh_activity.LOCK_FOLDER
    folder.mkdir()
    path = folder / "daily-refresh-abc.lock"
    path.write_bytes(b"\0{}")
    return path


def locks_line(path, kind="FLOCK  ADVISORY  WRITE 5076"):
    info = path.stat()
    major, minor = refresh_activity._device(info.st_dev)
    return f"7: {kind} {major:02x}:{minor:02x}:{info.st_ino} 0 EOF\n"


def test_a_held_refresh_lock_is_found_in_the_kernels_lock_table(tmp_path):
    path = lock_file(tmp_path)
    locks = tmp_path / "locks"
    other = "3: POSIX  ADVISORY  READ 1 fd:01:550919 128 128\n"

    locks.write_text(other + locks_line(path))
    assert refresh_activity.refresh_running(tmp_path, str(locks)) is True
    # Only waiting for the lock is not holding it; no lock means no refresh.
    locks.write_text(other + locks_line(path, "-> FLOCK  ADVISORY  WRITE 9"))
    assert refresh_activity.refresh_running(tmp_path, str(locks)) is False
    locks.write_text(other)
    assert refresh_activity.refresh_running(tmp_path, str(locks)) is False


def test_unknown_means_not_running(tmp_path):
    assert refresh_activity.refresh_running(tmp_path, str(tmp_path / "locks")) is False  # no lock folder
    lock_file(tmp_path)
    assert refresh_activity.refresh_running(tmp_path, str(tmp_path / "missing")) is False


@pytest.mark.skipif(not os.path.exists("/proc/locks"), reason="needs Linux /proc/locks")
def test_a_real_flock_is_seen_without_taking_it(tmp_path):
    import fcntl

    path = lock_file(tmp_path)
    assert refresh_activity.refresh_running(tmp_path) is False
    with open(path, "rb") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert refresh_activity.refresh_running(tmp_path) is True
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    assert refresh_activity.refresh_running(tmp_path) is False


def test_the_reserve_is_counted_only_while_a_refresh_runs(monkeypatch):
    monkeypatch.setattr(refresh_activity, "running_now", lambda: True)
    assert refresh_activity.reserve_bytes() == 6144 << 20
    monkeypatch.setenv("SMAKO_REFRESH_RESERVE_MB", "1024")
    assert refresh_activity.reserve_bytes() == 1 << 30
    monkeypatch.setattr(refresh_activity, "running_now", lambda: False)
    assert refresh_activity.reserve_bytes() == 0


@pytest.mark.skipif(not hasattr(os, "fork"), reason="the memory check runs where plans fork")
def test_extra_workers_leave_room_for_a_running_refresh(monkeypatch):
    monkeypatch.setenv("SMAKO_PLANNER_PROCESSES", "6")
    monkeypatch.setattr(pp, "_available_bytes", lambda: 4 * 2**30)
    monkeypatch.setattr(pp, "_own_anon_bytes", lambda: 2 * 2**30)
    monkeypatch.setattr(pp, "_observed_peak", {"plan": 0, "worker": 0})
    monkeypatch.setattr(pp, "_observed_per_item", 0.0)
    monkeypatch.setattr(refresh_activity, "reserve_bytes", lambda: 2 * 2**30)
    assert pp.reserve_processes(5) == 1  # 75 % of the 2 GB left; 1 GB each
    pp.release_processes(1)
    monkeypatch.setattr(refresh_activity, "reserve_bytes", lambda: 0)
    assert pp.reserve_processes(5) == 3  # as before
    pp.release_processes(3)
    # A plan's own process is not held back: without it the plan runs in the app.
    monkeypatch.setattr(refresh_activity, "reserve_bytes", lambda: 8 * 2**30)
    assert pp.memory_slots("plan") >= 1
    assert pp._slots_in_use == 0


def test_the_warm_ups_wait_until_the_refresh_has_ended(monkeypatch):
    state = {"running": True}
    monkeypatch.setattr(refresh_activity, "running_now", lambda: state["running"])

    async def scenario():
        app = SimpleNamespace(state=SimpleNamespace())
        waiting = asyncio.create_task(nutrition_prewarm._after_source_preparation(app, 0.01))
        await asyncio.sleep(0.1)
        before = waiting.done()
        state["running"] = False
        await asyncio.wait_for(waiting, 5)
        return before

    assert asyncio.run(scenario()) is False


def test_a_refresh_that_never_ends_stops_holding_them_back(monkeypatch):
    monkeypatch.setattr(refresh_activity, "running_now", lambda: True)
    monkeypatch.setattr(nutrition_prewarm, "REFRESH_WAIT_SECONDS", 0.05)
    app = SimpleNamespace(state=SimpleNamespace())
    asyncio.run(asyncio.wait_for(nutrition_prewarm._after_source_preparation(app, 0.01), 5))
