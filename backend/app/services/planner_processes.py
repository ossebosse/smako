"""Split planner work over the machine's cores (owner goal 2026-11-17).

Smako's planner is Python and runs on one core at a time. The work that
dominates a first plan in a large area – pricing every candidate recipe on
its own in every selected store – is independent per recipe. This module runs
such work in forked worker processes: each child starts as an exact copy of
the planner (prepared universe, product facts, warm caches) without loading
or copying anything, does its slice, and sends back only small, picklable
results. The parent keeps every decision: it merges the results into the same
rows a serial run would produce and continues exactly as before.

Safety:
- Linux only (``os.fork``); anything else, a failed fork, a crashed or late
  child, or an unreadable answer means the parent does that slice itself.
- Children never write files, logs or shared caches; they exit with
  ``os._exit`` so no atexit handler, flush or finaliser of the parent runs.
- A child that waits on a lock another thread held at fork time is killed at
  the slice deadline; the parent then does the work itself.

Budget (``reserve_processes``): every extra process, a plan's own or a
qualification worker, takes one slot from a single allocator in the app
process. A slot needs a free core (``SMAKO_PLANNER_PROCESSES``, default every
core but one, at most 8) AND room in memory now: CPython writes a reference
count into every object a process reads, so a child copies whatever it
touches. The allocator expects the largest child of the same kind seen so
far (``observe_child``): a plan's own process copies up to 2.7 GB, a
qualification worker 0.2–0.45 GB (Malmö, 2026-11-18). What a running plan
has copied is already gone from the free memory; only what it may still
copy is held back. Three plans with their own
workers ran a 7 GB container out of memory before the allocator existed. Plans running at the same time share the cores.
Children are marked as the first processes to stop if memory still runs out,
so the web app itself is never the one stopped.

Several people at once (``run_plan_in_process``): each plan runs in its own
forked process when a slot is free, so plans no longer take turns on one
core. A plan's own process takes one slot; when its qualification starts it
asks the app process over a pipe for workers, granted with the plans and the
memory of that moment. The child reports its stages through a pipe and sends back the plan (or
its error) together with what it learned for later plans: the qualification
rows, package quotes and product resolutions it computed
(``register_warm_cache``). The parent stops a child when the request is
cancelled, and plans in its own thread if a child dies or no slot is free.
``SMAKO_PLAN_PROCESSES=0`` turns this off.
"""
from __future__ import annotations

import contextvars
import itertools
import logging
import os
import pickle
import select
import signal
import struct
import sys
import threading
import time
import warnings
import weakref
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress

from app.services.universe_retirement import on_retire

_MIN_ITEMS_PER_WORKER = 24
_MEMORY_HEADROOM = 0.75  # share of the memory available now that children may use
logger = logging.getLogger(__name__)

# Allocator state, in the app process: plans running now and slots in use.
_running_plans = 0
_slots_in_use = 0
# Memory promised to running children: workers by their estimate; a plan's
# own process by what it may still copy (estimate minus what it has).
_worker_slots = 0
_worker_bytes = 0
_plan_children: dict[object, list[int]] = {}
_running_lock = threading.Lock()
# In a plan's own process: the pipes to ask the app process for workers.
_parent_channel: tuple[int, int] | None = None


def _close_inherited_sockets() -> None:
    """Close the web process's sockets in a forked plan process (2026-12-04).

    A forked child holds a copy of every connection that was open at the fork.
    When the web process later closes an idle keep-alive connection, the copy
    keeps it open: no FIN reaches the proxy, which sends its next request on
    it, and nobody reads it (504 after 60 s; owner reports of plan starts and
    page loads that never answered). Plan processes talk to their parent
    through pipes and never use these sockets.
    """
    import stat
    # The web process's event loop names one of these sockets as the signal
    # wakeup descriptor; its number may be reused for a pipe in this child.
    try:
        signal.set_wakeup_fd(-1)
    except (ValueError, OSError):  # not the main thread of this child
        pass
    try:
        fds = [int(name) for name in os.listdir("/proc/self/fd")]
    except OSError:
        return
    for fd in fds:
        if fd <= 2:
            continue
        try:
            if stat.S_ISSOCK(os.fstat(fd).st_mode):
                os.close(fd)
        except OSError:  # the listing's own descriptor, already closed
            pass


def _child_after_fork() -> None:
    import gc
    global _running_lock, _running_plans, _slots_in_use, _parent_channel, _worker_slots, _worker_bytes
    _running_lock = threading.Lock()  # another thread may have held it at the fork
    _running_plans = _slots_in_use = _worker_slots = _worker_bytes = 0
    _plan_children.clear()
    _last_run.update(worker=0, per_item=0.0)
    _parent_channel = None
    _close_inherited_sockets()
    # The web process shortens the interpreter's thread turns for its event
    # loop (loop_watchdog); a plan process has no event loop to favour.
    from app.services.loop_watchdog import DEFAULT_SWITCH_INTERVAL
    sys.setswitchinterval(DEFAULT_SWITCH_INTERVAL)
    # Everything inherited stays out of this child's garbage collection: a
    # collection writes to every object it visits and so copies its memory.
    gc.freeze()
    try:  # if memory runs out after all, stop a child, never the web app
        with open("/proc/self/oom_score_adj", "w") as adj:
            adj.write("800")
    except OSError:
        pass


def _fork_supported() -> bool:
    return hasattr(os, "fork") and sys.platform == "linux"


def cpu_budget() -> int:
    """Extra processes the cores allow for the whole app."""
    if not _fork_supported():
        return 0
    raw = os.environ.get("SMAKO_PLANNER_PROCESSES")
    if raw is not None:
        try:
            return max(0, int(raw))
        except ValueError:
            return 0
    return max(0, min(8, _cores() - 1))


def _cores() -> int:
    """Cores this container may use: the machine's, or fewer under a CPU quota."""
    cores = os.cpu_count() or 1
    try:
        with open("/sys/fs/cgroup/cpu.max") as limit:
            quota, period = limit.read().split()[:2]
        if quota != "max":
            cores = min(cores, max(1, -(-int(quota) // int(period))))
    except (OSError, ValueError):
        pass
    return cores


def _read_int(path: str) -> int | None:
    try:
        with open(path) as handle:
            text = handle.read().strip()
    except OSError:
        return None
    return int(text) if text.isdigit() else None


def _available_bytes() -> int | None:
    """Memory that may still be used now: the container's limit and the machine's."""
    values = []
    limit, current = _read_int("/sys/fs/cgroup/memory.max"), _read_int("/sys/fs/cgroup/memory.current")
    if limit is not None and current is not None:
        values.append(limit - current)
    try:
        with open("/proc/meminfo") as info:
            for line in info:
                if line.startswith("MemAvailable:"):
                    values.append(int(line.split()[1]) * 1024)
                    break
    except OSError:
        pass
    return min(values) if values else None


def _own_anon_bytes() -> int | None:
    try:
        with open("/proc/self/status") as status:
            for line in status:
                if line.startswith("RssAnon:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return None


# The most memory a child of each kind has copied so far (``observe_child``):
# a plan's own process and a qualification worker differ tenfold. Measured on
# the beta 2026-11-18: a Malmö plan's process copies up to 2.7 GB (it reads
# the whole price universe and builds its caches), a worker 0.2–0.45 GB.
# Until one is seen, half of this process's private memory, at most these.
_observed_peak = {"plan": 0, "worker": 0}
_UNSEEN_CHILD_BYTES = {"plan": 3 << 30, "worker": 1 << 30}
# A qualification worker's copy grows with the recipes it qualifies (it fills
# its own caches) on top of a fixed part (what the fork touches at once):
# about 0.5 GB at the start, 0.75 GB for 329 Malmö recipes, 1.5 GB for 1,148,
# so about 0.9 MB per recipe. Sizing a worker by the largest one seen made one
# worker look too big for two, so a plan kept getting one worker with half
# the recipes each time; sizing by memory per recipe without the fixed part
# (2.4 MB from 329-recipe slices) left the next plan none. Workers are sized
# as the fixed part plus the most memory per recipe seen, for their slice.
_observed_per_item = 0.0
_PER_ITEM_MIN_SLICE = 100  # smaller slices are mostly fixed cost
_WORKER_FIXED_BYTES = 512 << 20
# The estimates follow the last few finished children, not the largest ever:
# the first plan after a start fills every cache from nothing and copied far
# more per recipe than later ones, and a maximum kept forever left every later
# plan one worker (2026-11-18). A running child still raises them at once.
_RECENT_CHILDREN = 8
_recent = {"plan": deque(maxlen=_RECENT_CHILDREN), "worker": deque(maxlen=_RECENT_CHILDREN),
           "per_item": deque(maxlen=_RECENT_CHILDREN)}
# In a plan's own process: its latest workers, reported to the app process.
_last_run = {"worker": 0, "per_item": 0.0}


def _private_dirty(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/smaps_rollup") as rollup:
            for line in rollup:
                if line.startswith("Private_Dirty:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        pass
    return None


def observe_child(pid: int, kind: str = "worker") -> int | None:
    """Note how much memory a running child has copied (its private pages)."""
    size = _private_dirty(pid)
    if size is not None:
        note_child_peak(kind, size)
    return size


def note_child_peak(kind: str, size: int, items: int = 0) -> None:
    """A child's copied memory, measured here or reported by a plan's process."""
    global _observed_per_item
    if size and size > _observed_peak[kind]:
        _observed_peak[kind] = size
    if kind == "worker" and size and _per_item(size, items):
        _observed_per_item = max(_observed_per_item, _per_item(size, items))


def settle_child(kind: str, size: int, per_item: float = 0.0) -> None:
    """A finished child's largest copy: the estimates become the recent maximum."""
    global _observed_per_item
    if size:
        _recent[kind].append(size)
        _observed_peak[kind] = max(_recent[kind])
    if kind == "worker" and per_item:
        _recent["per_item"].append(float(per_item))
        _observed_per_item = max(_recent["per_item"])


def _per_item(size: int, items: int) -> float:
    return max(0, size - _WORKER_FIXED_BYTES) / items if items >= _PER_ITEM_MIN_SLICE else 0.0


def _worker_bytes_for(items: int, workers: int) -> int | None:
    """One of ``workers`` workers' expected memory when ``items`` are shared
    with this process (which does a slice itself)."""
    if not _observed_per_item or not items:
        return _child_bytes("worker")
    share = -(-items // (workers + 1))
    # 10 % margin: both parts are measured maxima of recent workers.
    return int((_WORKER_FIXED_BYTES + _observed_per_item * share) * 1.1)


def _child_bytes(kind: str = "worker") -> int | None:
    """Expected memory of one more child of ``kind``: the largest seen, +25 %.

    A child copies only what it changes, not its parent's size. The earlier
    floor of half the parent's private memory grew with the warm caches, and
    one peak for every child let a plan's 2.7 GB process stand for every
    worker: on 2026-11-18 a new nutrition requirement got no worker at all
    and took 60–80 s of qualification on one core.
    """
    own = _own_anon_bytes()
    if not own:
        return None
    if _observed_peak[kind]:
        return int(_observed_peak[kind] * 1.25)
    return int(min(own / 2, _UNSEEN_CHILD_BYTES[kind]))


def _promised_bytes(exclude: object | None = None) -> int:
    """Memory running children may still take: not counted in what is free now."""
    with _running_lock:
        plans = sum(max(0, estimate - copied) for token, (estimate, copied) in _plan_children.items()
                    if token is not exclude)
        return _worker_bytes + plans


def memory_slots(kind: str = "worker") -> int:
    """More children of ``kind`` that fit in memory now (unknown memory: none).

    What running plans have copied is already gone from the free memory; what
    they may still copy, and every running worker's estimate, is held back,
    so plans starting at once never each see the same free memory.
    """
    if os.environ.get("SMAKO_PLANNER_MEMORY_CHECK", "1") == "0":
        return 1 << 16
    available, child = _available_bytes(), _child_bytes(kind)
    if not available or not child:
        return 0
    return max(0, int((available * _MEMORY_HEADROOM - _promised_bytes()) // child))


def reserve_processes(wanted: int, items: int = 0, plan: object | None = None) -> int:
    """Take up to ``wanted`` worker slots; returns how many were granted (maybe 0).

    With ``items`` (the recipes to share) each worker is sized by its slice:
    more workers each take fewer recipes and so copy less. For a plan's own
    process (``plan``), that process qualifies one slice itself: it counts as
    one more worker instead of its whole expected growth, which comes later,
    in the week search, after the workers are gone. Holding back that growth
    as well left a Malmö nutrition plan one worker (2026-11-18), whose slice
    then ran past half the time and was redone in the plan.
    """
    global _slots_in_use, _worker_slots, _worker_bytes
    if wanted <= 0:
        return 0
    unlimited = os.environ.get("SMAKO_PLANNER_MEMORY_CHECK", "1") == "0"
    available = _available_bytes()
    # While a price refresh runs, the memory it may still take is not free
    # (2026-12-05: a refresh grew to 6 GB and the app was restarted). Only
    # extra workers are held back; a plan's own process is not.
    from app.services.refresh_activity import reserve_bytes
    held_back = 0 if unlimited or not available else reserve_bytes()
    if held_back:
        available = max(1, available - held_back)
    with _running_lock:
        cores = min(wanted, cpu_budget() - _slots_in_use)
    if unlimited:
        granted, child = max(0, cores), 0
    elif not available or not _own_anon_bytes():
        granted, child = 0, 0
    else:
        budget = available * _MEMORY_HEADROOM - _promised_bytes(exclude=plan)
        granted, child = 0, 0
        for count in range(max(0, cores), 0, -1):
            each = _worker_bytes_for(items, count) if items else _child_bytes("worker")
            if each and (count + (plan is not None)) * each <= budget:
                granted, child = count, each
                break
    with _running_lock:
        granted = max(0, min(granted, cpu_budget() - _slots_in_use))
        _slots_in_use += granted
        _worker_slots += granted
        _worker_bytes += granted * child
    if items and not unlimited:
        logging.getLogger("uvicorn.error").info("planner_workers wanted=%d cores=%d granted=%d items=%d each_mb=%d available_mb=%d "
                    "promised_mb=%d per_recipe_kb=%d refresh_reserve_mb=%d", wanted, cores, granted, items, child >> 20,
                    (available or 0) >> 20, _promised_bytes(exclude=plan) >> 20, int(_observed_per_item) >> 10,
                    held_back >> 20)
    return granted


def release_processes(count: int) -> None:
    global _slots_in_use, _worker_slots, _worker_bytes
    if count > 0:
        with _running_lock:
            count = min(count, _worker_slots)
            if _worker_slots:
                _worker_bytes -= _worker_bytes * count // _worker_slots
            _worker_slots -= count
            _slots_in_use = max(0, _slots_in_use - count)
            if not _worker_slots:
                _worker_bytes = 0


def reserve_plan_process() -> object | None:
    """A slot for one plan's own process, or None (the plan runs here)."""
    global _slots_in_use
    memory = memory_slots("plan")
    estimate = _child_bytes("plan") or 0
    with _running_lock:
        if min(cpu_budget() - _slots_in_use, memory) < 1:
            return None
        _slots_in_use += 1
        token = object()
        _plan_children[token] = [estimate, 0]
        return token


def observe_plan_process(token: object, pid: int) -> None:
    size = observe_child(pid, "plan")
    if size is not None:
        with _running_lock:
            if token in _plan_children:
                _plan_children[token][1] = max(_plan_children[token][1], size)


def release_plan_process(token: object | None) -> None:
    global _slots_in_use
    if token is None:
        return
    with _running_lock:
        held = _plan_children.pop(token, None)
        if held is not None:
            _slots_in_use = max(0, _slots_in_use - 1)
    if held is not None and held[1]:
        settle_child("plan", held[1])


def _fair_share() -> int:
    with _running_lock:
        running = max(1, _running_plans)
    return cpu_budget() // running


def worker_count() -> int:
    """Worker processes one plan would ask for now (its share of the cores)."""
    return _fair_share()


# Background work (the warm-up after a start) gets no worker and stops as
# soon as a person's plan is admitted, so people's plans always come first. After the
# 2026-11-17 activation the warm-up took every worker for ten minutes after a
# start, and the first plans of real people ran out of time beside it. With
# one worker (2026-11-18) that worker qualified 1,149 recipes for all four
# nutrients: 2.6 GB held back and 1.7 MB per recipe in the estimates, so a
# person's protein plan beside it got no worker and ran out of time. The
# warm-up's Malmö rounds ended at their deadline either way.
_background = contextvars.ContextVar("smako_background_work", default=False)
# It used to run at the lowest CPU priority (nice 19). A thread in the app
# process shares Python's interpreter lock with the thread that answers every
# request: with all cores busy with a plan, the starved thread kept the lock
# for long stretches and the app stopped answering for over a minute after
# the 2026-11-19 activations (a new plan request timed out; the first plan ran
# out of time). It keeps the ordinary priority and yields instead.
_BACKGROUND_WORKERS = 0


def run_in_background_thread(work: Callable[[], object], name: str = "smako-background", *,
                             stop: threading.Event | None = None):
    """Run ``work`` in its own thread; returns a concurrent Future.

    Setting ``stop`` makes the work's next ``check_cancelled`` raise
    ``asyncio.CancelledError`` in that thread, which the Future then carries.
    """
    from concurrent.futures import Future

    from app.services import plan_jobs

    future: Future = Future()

    def target():
        _background.set(True)
        if stop is not None:
            plan_jobs._work_cancellation.set(stop)
        try:
            future.set_result(work())
        except BaseException as error:  # noqa: BLE001 - handed to the caller
            future.set_exception(error)

    threading.Thread(target=target, name=name, daemon=True).start()
    return future


@contextmanager
def qualification_workers(items: int = 0) -> Iterator[int]:
    """Workers this plan's qualification may fork now (slots held meanwhile).

    In a plan's own process the app process decides, with the plans and the
    memory of that moment; the plan's own process is already one of its cores.
    """
    background = _background.get()
    if free_threaded():  # threads share memory: only the cores count
        yield min(_fair_share(), _BACKGROUND_WORKERS) if background else _fair_share()
        return
    if _parent_channel is not None:
        granted = _ask_parent("reserve", items)
        try:
            yield granted
        finally:
            # The workers' size, measured in this process, for the allocator.
            _ask_parent("release", granted, _last_run["worker"], _last_run["per_item"])
        return
    granted = reserve_processes(min(_fair_share(), _BACKGROUND_WORKERS) if background else _fair_share(), items)
    try:
        yield granted
    finally:
        release_processes(granted)


def _ask_parent(kind: str, count: int, *extra) -> int:
    write, reply = _parent_channel
    _send(write, (kind, count, *extra))
    if kind != "reserve":
        return 0
    data = b""
    while len(data) < 4:
        chunk = os.read(reply, 4 - len(data))
        if not chunk:
            return 0
        data += chunk
    return struct.unpack("!I", data)[0]


def free_threaded() -> bool:
    """Python without the GIL: threads run at the same time and share memory."""
    return hasattr(sys, "_is_gil_enabled") and not sys._is_gil_enabled()


def plan_processes_enabled() -> bool:
    if free_threaded():
        return False  # plans are threads already; nothing to copy
    return _fork_supported() and os.environ.get("SMAKO_PLAN_PROCESSES", "1") not in {"0", "false", ""}


# Caches whose new entries a plan process sends back, and whose locks a child
# must not inherit held by a thread that does not exist in the child.
_ids = itertools.count()
_warm_caches: dict[int, weakref.ref] = {}
_fork_safe = weakref.WeakSet()


def register_warm_cache(cache) -> None:
    """``cache`` has start_journal(), journal() and absorb(entries)."""
    key = next(_ids)
    _warm_caches[key] = weakref.ref(cache, lambda _ref, key=key: _warm_caches.pop(key, None))


def register_fork_safe(obj) -> None:
    """``obj._after_fork()`` replaces its locks in a newly forked child."""
    _fork_safe.add(obj)


_LOCKS = {type(threading.Lock()): threading.Lock, type(threading.RLock()): threading.RLock}


def _renew_locks(owner) -> None:
    for name, value in list(vars(owner).items()):
        if (new := _LOCKS.get(type(value))) is not None:
            setattr(owner, name, new())


def _reinit_after_fork() -> None:
    """New locks for everything the app keeps in its modules, and for what is registered.

    The thread that held a lock at the fork does not exist in the child, so nobody would
    ever release it: a list then waited for its whole time limit (93 s for five chosen
    recipes when three people asked at once, measured 2026-12-28).
    """
    for name, module in list(sys.modules.items()):
        if name.startswith(("app.", "grocery_data.")) and module is not None:
            _renew_locks(module)
            for value in list(vars(module).values()):
                if type(value).__module__.startswith(("app.", "grocery_data.")) and hasattr(value, "__dict__"):
                    with suppress(Exception):
                        _renew_locks(value)
    for obj in list(_fork_safe):
        try:
            obj._after_fork()
        except Exception:  # noqa: BLE001, S110 - a child that then hangs is stopped by its parent
            pass


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reinit_after_fork)


def run_in_processes(items: Sequence, work: Callable[[Sequence], object], *, timeout: float,
                     workers: int | None = None, here: bool = False) -> tuple[list, list[int]]:
    """Run ``work`` over slices of ``items`` in forked children.

    Returns the answers of the slices that finished (in slice order) and the
    indexes of the slices that produced nothing (to be done by the caller).
    ``work`` must return something picklable. With ``here`` this process
    does the first slice itself while the children do the rest, so ``workers``
    children keep ``workers + 1`` cores busy.
    """
    workers = worker_count() if workers is None else workers
    slices = _slices(len(items), workers + (1 if here else 0))
    if len(slices) < 2:
        return [], list(range(len(slices)))
    children = {}
    missing = []
    for index, (start, stop) in enumerate(slices):
        if here and index == 0:
            continue
        read, write = os.pipe()
        try:
            with warnings.catch_warnings():
                # 3.12 warns about fork in a threaded process; see module notes.
                warnings.simplefilter("ignore", DeprecationWarning)
                pid = os.fork()
        except OSError:
            os.close(read)
            os.close(write)
            missing.append(index)
            continue
        if pid == 0:  # child
            status = 1
            try:
                os.close(read)
                _child_after_fork()
                answer = pickle.dumps(work(items[start:stop]), protocol=pickle.HIGHEST_PROTOCOL)
                with os.fdopen(write, "wb") as out:
                    out.write(answer)
                status = 0
            except BaseException:  # noqa: BLE001 - the parent redoes this slice
                status = 1
            finally:
                os._exit(status)
        os.close(write)
        children[read] = (pid, index, bytearray())
    deadline = time.monotonic() + max(0.0, timeout)
    answers: dict[int, object] = {}
    if here:
        try:
            answers[0] = work(items[slices[0][0]:slices[0][1]])
        except Exception:  # noqa: BLE001 - redone by the caller, as a child's slice would be
            missing.append(0)
    largest: dict[int, int] = {}
    try:
        _wait_for_children(children, slices, deadline, answers, missing, largest)
    finally:
        _settle_workers(largest, slices)
    return [answers[i] for i in sorted(answers)], sorted(missing)


def in_plan_process() -> bool:
    """Whether this is a plan's own process or a warm one, not the app itself."""
    return _parent_channel is not None


def memory_for(size: int) -> bool:
    """Whether background work of this size fits beside what running plans may still copy."""
    available = _available_bytes()
    return available is None or available - _promised_bytes() >= size


def copied_bytes() -> int | None:
    """The memory this process has for itself, on top of what it shares with the app."""
    return _private_dirty(os.getpid())


def run_aside(work: Callable[[], object], *, timeout: float):
    """Background work in a copy of the app, at the lowest priority; None if it did not finish.

    In the app itself it would hold the interpreter lock that every page needs.
    """
    if not _fork_supported():
        return work()
    read, write = os.pipe()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        pid = os.fork()
    if pid == 0:  # pragma: no cover - the copy
        status = 1
        try:
            os.close(read)
            _child_after_fork()
            os.nice(19)
            _send(write, work())
            status = 0
        except BaseException:  # noqa: BLE001 - the caller sees that nothing came
            import traceback
            traceback.print_exc()
        finally:
            os._exit(status)
    os.close(write)
    buffer, deadline = bytearray(), time.monotonic() + timeout
    try:
        while (left := deadline - time.monotonic()) > 0:
            if not select.select([read], [], [], min(left, 1.0))[0]:
                continue
            if not (chunk := os.read(read, 1 << 20)):
                break
            buffer.extend(chunk)
        return next(_frames(buffer), None)
    finally:
        os.close(read)
        _stop(pid)


def _settle_workers(largest: dict[int, int], slices) -> None:
    peak, per_item = 0, 0.0
    for index, size in largest.items():
        items = slices[index][1] - slices[index][0]
        settle_child("worker", size, _per_item(size, items))
        peak, per_item = max(peak, size), max(per_item, _per_item(size, items))
    if largest:
        _last_run.update(worker=peak, per_item=per_item)


def _wait_for_children(children, slices, deadline, answers, missing, largest) -> None:
    sampled = 0.0
    while children:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        if time.monotonic() - sampled >= 1:
            sampled = time.monotonic()
            for pid, index, _ in children.values():
                size = observe_child(pid)
                if size is not None:
                    largest[index] = max(largest.get(index, 0), size)
                    note_child_peak("worker", size, slices[index][1] - slices[index][0])
        ready, _, _ = select.select(list(children), [], [], min(left, 1.0))
        for fd in ready:
            pid, index, buffer = children[fd]
            chunk = os.read(fd, 1 << 20)
            if chunk:
                buffer.extend(chunk)
                continue
            os.close(fd)
            del children[fd]
            _, status = os.waitpid(pid, 0)
            if status == 0:
                try:
                    answers[index] = pickle.loads(bytes(buffer))
                    continue
                except Exception:  # noqa: BLE001 - an unreadable answer is redone here
                    status = 1
            missing.append(index)
    for fd, (pid, index, _) in children.items():  # late: stop and redo here
        try:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
        except OSError:
            pass
        os.close(fd)
        missing.append(index)


def run_in_threads(items: Sequence, make_work: Callable[[], Callable[[Sequence], object]], *,
                   workers: int) -> tuple[list, list[int]]:
    """Free-threaded counterpart of ``run_in_processes(here=True)``.

    ``make_work()`` gives each slice its own work function (its own planner
    copy); every thread runs in a copy of this thread's context, so deadline,
    cancellation and cache sessions behave as here. Returns the answers in
    slice order and the slices that failed.
    """
    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    slices = _slices(len(items), workers + 1)
    if len(slices) < 2:
        return [], list(range(len(slices)))
    tasks = [(index, make_work(), items[a:b]) for index, (a, b) in enumerate(slices)]
    answers, missing = {}, []
    with ThreadPoolExecutor(max_workers=len(slices) - 1, thread_name_prefix="smako-qualify") as pool:
        futures = {index: pool.submit(contextvars.copy_context().run, work, part)
                   for index, work, part in tasks[1:]}
        index, work, part = tasks[0]
        try:
            answers[index] = work(part)
        except Exception:  # noqa: BLE001 - redone by the caller
            missing.append(index)
        for index, future in futures.items():
            try:
                answers[index] = future.result()
            except Exception:
                logger.warning("qualification thread failed; its slice is redone", exc_info=True)
                missing.append(index)
    return [answers[i] for i in sorted(answers)], sorted(missing)


def slices_of(items: Sequence, workers: int) -> list[Sequence]:
    return [items[a:b] for a, b in _slices(len(items), workers)]


def _slices(count: int, workers: int) -> list[tuple[int, int]]:
    parts = min(workers, count // _MIN_ITEMS_PER_WORKER)
    if parts < 2:
        return [(0, count)] if count else []
    size, extra = divmod(count, parts)
    bounds, start = [], 0
    for part in range(parts):
        stop = start + size + (part < extra)
        bounds.append((start, stop))
        start = stop
    return bounds


def _send(fd: int, message) -> None:
    data = pickle.dumps(message, protocol=pickle.HIGHEST_PROTOCOL)
    view = memoryview(struct.pack("!Q", len(data)) + data)
    while view:
        view = view[os.write(fd, view):]


def _frames(buffer: bytearray):
    while len(buffer) >= 8:
        (size,) = struct.unpack("!Q", buffer[:8])
        if len(buffer) < 8 + size:
            return
        data = bytes(buffer[8:8 + size])
        del buffer[:8 + size]
        yield pickle.loads(data)


def _warm_journals():
    caches = {key: ref() for key, ref in list(_warm_caches.items())}
    return {key: cache for key, cache in caches.items() if cache is not None}


def start_warm_journals():
    """In a child: record what the registered caches compute from now on."""
    if os.environ.get("SMAKO_PLANNER_RETURN_CACHES", "1") == "0":
        return {}
    caches = _warm_journals()
    for cache in caches.values():
        cache.start_journal()
    return caches


def warm_journals(caches) -> dict:
    return {key: cache.journal() for key, cache in caches.items()}


def absorb_warm(warm) -> int:
    """In the parent: keep what a child computed (registered caches only)."""
    caches, added = _warm_journals(), 0
    for key, entries in (warm or {}).items():
        cache = caches.get(key)
        if cache is not None and entries:
            try:
                added += cache.absorb(entries) or 0
            except Exception:
                logger.warning("plan_process could not keep warm entries", exc_info=True)
    return added


def run_plan_in_process(work: Callable[[], object]):
    """Run one whole plan (``work``) in its own process; see the module notes.

    Called from the request's worker thread, whose context (deadline, stage
    reporters, cancellation) the child inherits. Returns ``work()``'s value or
    raises its error, as running it here would. Without a free slot the plan
    runs here, as before.
    """
    from app.services import plan_jobs

    global _running_plans
    with _running_lock:
        _running_plans += 1
    slot = None
    try:
        if plan_processes_enabled():
            slot = reserve_plan_process()
        if slot is None:
            return work()
        for attempt in range(1, _STUCK_STARTS + 1):
            read, write = os.pipe()
            reply_read, reply_write = os.pipe()
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", DeprecationWarning)
                    pid = os.fork()
            except OSError:
                for fd in (read, write, reply_read, reply_write):
                    os.close(fd)
                return work()
            if pid == 0:  # child
                _run_plan_child(work, read, write, reply_read, reply_write)
            os.close(write)
            os.close(reply_read)
            try:
                return _await_plan_child(work, pid, read, reply_write, plan_jobs, slot)
            except _ChildStuck:
                logger.warning("plan_process_stuck_at_start attempt=%s of %s", attempt, _STUCK_STARTS)
            finally:
                os.close(reply_write)
        raise RuntimeError("plan process did not start")
    finally:
        release_plan_process(slot)
        with _running_lock:
            _running_plans -= 1


def _run_plan_child(work, read, write, reply_read, reply_write):  # pragma: no cover - runs in the child
    global _parent_channel
    status = 1
    try:
        os.close(read)
        os.close(reply_write)
        _child_after_fork()
        _parent_channel = (write, reply_read)
        from app.services import plan_jobs
        plan_jobs._stage_reporter.set(lambda stage, progress: _send(write, ("stage", stage, progress)))
        plan_jobs._engine_reporter.set(lambda limit: _send(write, ("engine", limit)))
        caches = start_warm_journals()
        try:
            outcome = ("result", work())
        except BaseException as error:  # noqa: BLE001 - sent to the parent, raised there
            outcome = ("error", error)
        warm = warm_journals(caches)
        try:
            _send(write, (*outcome, warm))
        except Exception:  # noqa: BLE001 - e.g. an error that cannot be pickled
            _send(write, ("lost", None, warm))
        status = 0
    except BaseException:  # noqa: BLE001, S110 - the parent plans itself
        pass
    finally:
        os._exit(status)


def _await_plan_child(work, pid, read, reply, plan_jobs, slot=None):
    buffer, final, sampled, held, grace = bytearray(), None, 0.0, 0, None
    stop = plan_jobs._work_cancellation.get()
    stage_reporter, engine_reporter = plan_jobs._stage_reporter.get(), plan_jobs._engine_reporter.get()
    watch = _ChildWatch(pid, plan_jobs)
    try:
        while True:
            if stop is not None and stop.is_set() and final is None:
                grace = _stop_grace(grace, plan_jobs)
                if time.monotonic() >= grace:
                    _stop(pid)
                    pid = None
                    plan_jobs.check_cancelled()  # raises the cancellation
            ready, _, _ = select.select([read], [], [], 0.25)
            if not ready:
                if time.monotonic() - sampled >= 1:
                    sampled = time.monotonic()
                    observe_plan_process(slot, pid)
                    if final is None:
                        problem = watch.problem()
                        if problem is not None:
                            _stop(pid)
                            pid = None
                            raise problem
                continue
            chunk = os.read(read, 1 << 20)
            if not chunk:
                break
            watch.heard = True
            buffer.extend(chunk)
            for message in _frames(buffer):
                if message[0] == "stage" and stage_reporter:
                    stage_reporter(message[1], message[2])
                elif message[0] == "engine" and engine_reporter:
                    engine_reporter(message[1])
                elif message[0] == "reserve":
                    # The plan's own process is one core already.
                    granted = reserve_processes(max(0, _fair_share() - 1), message[1], plan=slot)
                    held += granted
                    try:
                        os.write(reply, struct.pack("!I", granted))
                    except OSError:
                        pass
                elif message[0] == "release":
                    if len(message) > 3 and message[2]:
                        settle_child("worker", message[2], message[3])
                    release_processes(min(held, message[1]))
                    held -= min(held, message[1])
                elif message[0] in {"result", "error", "lost"}:
                    final = message
    finally:
        release_processes(held)
        os.close(read)
        if pid is not None:
            try:
                os.waitpid(pid, 0)
            except OSError:
                pass
    if final is None or final[0] == "lost":
        if final is not None:
            absorb_warm(final[2])
        plan_jobs.check_cancelled()  # a stopped plan is never planned again here
        logger.warning("plan_process lost=%s; planning in the request thread", "answer" if final else "child")
        return work()
    absorb_warm(final[2])
    if final[0] == "error":
        raise final[1]
    return final[1]


# A plan stopped at its time limit reaches the same limit in its own process
# (the deadline travels with it) and answers within moments. Waiting that long
# keeps a warm process and its caches (rows qualified so far included) instead
# of killing it; a fresh process's caches are absorbed as after any answer.
# Any other stop (a closed connection, shutdown) ends the process at once.
_DEADLINE_STOP_GRACE_SECONDS = 3.0


def _stop_grace(grace, plan_jobs) -> float:
    if grace is not None:
        return grace
    if plan_jobs.remaining_planning_seconds() == 0.0:
        return time.monotonic() + _DEADLINE_STOP_GRACE_SECONDS
    return time.monotonic()


def _stop(pid) -> None:
    try:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    except OSError:
        pass


# Beta 2026-12-04: a plan process forked while another thread of the app was
# inside SQLite waited forever on SQLite's own mutex, which no thread of the
# copy would ever release (one thread, futex wait, 4.9 s CPU in 16 minutes).
# The time limit is checked inside the plan process, so the app waited for
# it forever. A process that has sent nothing yet and uses no CPU is stopped
# and the plan forked again; past the time limit the app stops it itself.
STUCK_AFTER_SECONDS = 10.0
STUCK_IDLE_SECONDS = 5.0
_STUCK_STARTS = 3
DEADLINE_GUARD_SECONDS = 15.0


class _ChildStuck(Exception):
    """A plan process that never started (stopped; the plan is forked again)."""


def _cpu_ticks(pid) -> int | None:
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            fields = handle.read().rsplit(b")", 1)[1].split()
        return int(fields[11]) + int(fields[12])  # utime + stime
    except (OSError, IndexError, ValueError):
        return None


class _ChildWatch:
    def __init__(self, pid, plan_jobs):
        self.pid, self.plan_jobs, self.heard = pid, plan_jobs, False
        self.started = self.cpu_at = time.monotonic()
        self.cpu, self.expired = None, None

    def problem(self) -> BaseException | None:
        now = time.monotonic()
        if self.plan_jobs.remaining_planning_seconds() == 0.0:
            self.expired = self.expired or now
            if now - self.expired >= DEADLINE_GUARD_SECONDS:
                logger.warning("plan_process_past_deadline seconds=%s", DEADLINE_GUARD_SECONDS)
                return self.plan_jobs.PlanningDeadlineExceeded("The complete planning deadline expired")
        if self.heard or now - self.started < STUCK_AFTER_SECONDS:
            return None
        cpu = _cpu_ticks(self.pid)
        if cpu is None:
            return None
        if cpu != self.cpu:
            self.cpu, self.cpu_at = cpu, now
            return None
        return _ChildStuck() if now - self.cpu_at >= STUCK_IDLE_SECONDS else None


class SpeculativeWorkers:
    """Forked workers that evaluate items before the caller asks for them.

    The week search proposes menus one at a time and decides after each one.
    Which menus come next is predictable as long as the best week does not
    change, so workers forked from the searching process price the predicted
    ones meanwhile. The search itself is unchanged: it takes a worker's answer
    when one exists for exactly the menu it is at, and otherwise prices the
    menu itself, as before. A wrong prediction only costs a worker's time.

    ``work(payload)`` runs in a worker and returns something picklable. Each
    answer is ``("ok", value)`` or ``("error", exception)``; a worker that
    cannot answer sends ``("failed", None)`` and the caller computes itself.
    Workers inherit the searching process's state at the fork, so they must
    only read it; they never write files, logs or shared caches.
    """

    KEEP_ANSWERS = 256
    DEPTH = 2

    def __init__(self, work: Callable, workers: int, errors: tuple = (ValueError,)):
        self.work, self.errors, self.children, self.idle = work, errors, [], []
        self.in_flight: dict = {}   # key -> child index
        self.done: dict = {}        # key -> answer, until taken
        self.buffers: dict[int, bytearray] = {}
        self.stats = {"workers": 0, "submitted": 0, "used": 0, "failed": 0}
        for index in range(max(0, workers)):
            child = self._fork(index)
            if child is None:
                break
            self.children.append(child)
        # Two menus queued per worker: one priced while the next waits, so a
        # worker never idles while the search reads its answer.
        self.idle = [index for _ in range(self.DEPTH) for index in range(len(self.children))]
        self.stats["workers"] = len(self.children)

    def _fork(self, index):
        child_in, to_child = os.pipe()     # (read end, write end)
        from_child, child_out = os.pipe()
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                pid = os.fork()
        except OSError:
            for fd in (to_child, child_in, child_out, from_child):
                os.close(fd)
            return None
        if pid == 0:  # pragma: no cover - runs in the worker
            status = 1
            try:
                os.close(to_child)
                os.close(from_child)
                _child_after_fork()
                from app.services import plan_jobs
                plan_jobs._stage_reporter.set(None)
                plan_jobs._engine_reporter.set(None)
                buffer = bytearray()
                while True:
                    chunk = os.read(child_in, 1 << 20)
                    if not chunk:
                        break
                    buffer.extend(chunk)
                    for key, payload in _frames(buffer):
                        try:
                            answer = ("ok", self.work(payload))
                        except self.errors as error:  # what the caller would raise itself
                            answer = ("error", error.with_traceback(None))
                        except BaseException:  # noqa: BLE001 - the caller computes itself
                            answer = ("failed", None)
                        try:
                            _send(child_out, (key, answer))
                        except Exception:  # noqa: BLE001 - e.g. an unpicklable answer
                            _send(child_out, (key, ("failed", None)))
                status = 0
            except BaseException:  # noqa: BLE001, S110 - the caller computes itself
                pass
            finally:
                os._exit(status)
        os.close(child_in)
        os.close(child_out)
        self.buffers[from_child] = bytearray()
        return {"pid": pid, "to": to_child, "from": from_child}

    def can_take(self) -> bool:
        return bool(self.idle)

    def knows(self, key) -> bool:
        return key in self.in_flight or key in self.done

    def submit(self, key, payload) -> bool:
        if not self.idle or self.knows(key):
            return False
        index = self.idle.pop()
        try:
            _send(self.children[index]["to"], (key, payload))
        except OSError:
            return False
        self.in_flight[key] = index
        self.stats["submitted"] += 1
        return True

    def collect(self, timeout: float = 0.0) -> None:
        """Read the answers that are ready (waiting at most ``timeout`` seconds)."""
        live = {c["from"]: i for i, c in enumerate(self.children) if c["from"] is not None}
        if not live or not self.in_flight:
            return
        ready, _, _ = select.select(list(live), [], [], timeout)
        for fd in ready:
            chunk = os.read(fd, 1 << 20)
            if not chunk:  # the worker is gone: what it had is computed by the caller
                index = live[fd]
                self._drop(index)
                continue
            buffer = self.buffers[fd]
            buffer.extend(chunk)
            for key, answer in _frames(buffer):
                index = self.in_flight.pop(key, None)
                if index is not None:
                    self.idle.append(index)
                self.done[key] = answer
                while len(self.done) > self.KEEP_ANSWERS:  # predictions the search left behind
                    del self.done[next(iter(self.done))]

    def _drop(self, index):
        child = self.children[index]
        for key in [k for k, i in self.in_flight.items() if i == index]:
            del self.in_flight[key]
        for name in ("to", "from"):
            if child[name] is not None:
                try:
                    os.close(child[name])
                except OSError:
                    pass
                child[name] = None
        self.idle = [i for i in self.idle if i != index]

    def take(self, key, timeout: float, refill: Callable | None = None):
        """The answer for ``key``: waits while a worker has it, else None.

        ``refill`` hands idle workers more work while this waits. Without it,
        workers that finished sat idle until the one answer the caller needed
        arrived (2026-11-18: 23 of 34 s waiting in a Malmö week search).
        """
        deadline = time.monotonic() + timeout
        while key in self.in_flight and time.monotonic() < deadline:
            self.collect(min(0.05, max(0.0, deadline - time.monotonic())))
            if refill is not None and self.idle and key in self.in_flight:
                refill()
        answer = self.done.pop(key, None)
        if answer is None or answer[0] == "failed":
            if answer is not None:
                self.stats["failed"] += 1
            return None
        self.stats["used"] += 1
        return answer

    def forget(self, keep) -> None:
        """Drop finished answers the caller no longer expects (bounded memory)."""
        for key in [k for k in self.done if k not in keep]:
            del self.done[key]

    def close(self) -> None:
        for index, child in enumerate(self.children):
            if child["to"] is not None:
                try:
                    os.close(child["to"])
                except OSError:
                    pass
                child["to"] = None
        for child in self.children:
            try:
                os.kill(child["pid"], signal.SIGKILL)
                os.waitpid(child["pid"], 0)
            except OSError:
                pass
            if child["from"] is not None:
                try:
                    os.close(child["from"])
                except OSError:
                    pass
                child["from"] = None


@contextmanager
def speculative_workers(work: Callable, errors: tuple = (ValueError,)) -> Iterator[SpeculativeWorkers | None]:
    """Workers for ``work`` from this plan's share of the cores and memory, or None."""
    if not _fork_supported() or free_threaded():
        yield None
        return
    with qualification_workers() as granted:
        if granted < 1:
            yield None
            return
        pool = SpeculativeWorkers(work, granted, errors)
        try:
            yield pool if pool.children else None
        finally:
            pool.close()


# --- Warm plan processes (owner decision 2026-11-19) -------------------------
#
# A plan in a freshly forked process was about half as fast as the same plan
# in a process that had planned before: measured on the beta's Malmö data, the
# week search took 36 s in a new plan process and 18 s in a warm one. A new
# process copies every page of the app's memory it touches (copy-on-write) and
# starts with empty caches of its own. Warm plan processes are forked once and
# kept: each plans one request at a time, keeps its copied pages and caches,
# and takes the next plan. They are retired when the price universe they hold
# is no longer the active one, after many plans, when they grow too large, or
# when nobody has planned for ten minutes (SMAKO_WARM_IDLE_SECONDS);
# a plan that finds none free runs in a new process as before.

class WarmStale(Exception):
    """The warm process holds another price universe than the request needs."""


_WARM_RUNNERS: dict[str, Callable] = {}
_warm_lock = threading.Lock()
_warm_idle: list[dict] = []
_warm_all: list[dict] = []


def register_warm_runner(name: str, runner: Callable) -> None:
    """``runner(payload)`` runs one plan in a warm process; it must be a
    module-level function, as the process was forked with it already loaded."""
    _WARM_RUNNERS[name] = runner


def _warm_settings():
    workers = int(os.environ.get("SMAKO_WARM_PLAN_PROCESSES", "2") or 0)
    plans = int(os.environ.get("SMAKO_WARM_PLANS_PER_PROCESS", "40") or 40)
    limit = int(os.environ.get("SMAKO_WARM_PROCESS_LIMIT_MB", "4096") or 4096) << 20
    return workers, plans, limit


def _warm_retire(worker: dict) -> None:
    with _warm_lock:
        if worker in _warm_all:
            _warm_all.remove(worker)
        if worker in _warm_idle:
            _warm_idle.remove(worker)
    for name in ("jobs", "results", "reply"):
        if worker.get(name) is not None:
            try:
                os.close(worker[name])
            except OSError:
                pass
            worker[name] = None
    _stop(worker["pid"])


def _warm_keep(worker: dict) -> None:
    """Keep a warm process for the next plan, but not when nobody plans.

    An unused one held 4 GB for as long as the app ran, and there may be two. The nightly
    price build needs that memory (measured on the beta 2026-12-27: 5.3 GB free without
    it, 2.2 GB with one). The next plan after a pause starts in a new process.
    """
    plans = worker["plans"]

    def stop_if_unused():
        with _warm_lock:
            if worker not in _warm_idle or worker["plans"] != plans:
                return
            _warm_idle.remove(worker)  # No plan can take it from here on.
        _warm_retire(worker)

    with _warm_lock:
        _warm_idle.append(worker)
    timer = threading.Timer(float(os.environ.get("SMAKO_WARM_IDLE_SECONDS", "600") or 600), stop_if_unused)
    timer.daemon = True
    timer.start()


def retire_warm_processes() -> None:
    """Stop every idle warm process (for example after a new price universe)."""
    with _warm_lock:
        idle = list(_warm_idle)
    for worker in idle:
        _warm_retire(worker)


# Bumped when a price universe is replaced (universe_retirement). A warm process
# forked before keeps its own copy of the replaced universe for as long as it
# lives: the app released it, so its pages are the warm process's alone (owner
# report 2026-12-04: memory grew after each night's reloads). Idle ones stop
# at once; a busy one finishes its plan and is not reused.
_warm_generation = 0


def _retire_warm_on_new_universe(_previous) -> None:
    global _warm_generation
    with _warm_lock:
        _warm_generation += 1
    retire_warm_processes()


on_retire(_retire_warm_on_new_universe)


def _warm_take():
    workers, _, _ = _warm_settings()
    with _warm_lock:
        if _warm_idle:
            return _warm_idle.pop()
        if len(_warm_all) >= workers:
            return None
        placeholder = {"pid": None}
        _warm_all.append(placeholder)
    worker = _warm_fork()
    with _warm_lock:
        _warm_all.remove(placeholder)
        if worker is not None:
            _warm_all.append(worker)
    return worker


def _warm_fork():
    generation = _warm_generation  # before the fork: what the process will hold
    jobs_read, jobs_write = os.pipe()
    results_read, results_write = os.pipe()
    reply_read, reply_write = os.pipe()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            pid = os.fork()
    except OSError:
        for fd in (jobs_read, jobs_write, results_read, results_write, reply_read, reply_write):
            os.close(fd)
        return None
    if pid == 0:  # pragma: no cover - the warm process
        _warm_main(jobs_read, jobs_write, results_read, results_write, reply_read, reply_write)
    for fd in (jobs_read, results_write, reply_read):
        os.close(fd)
    return {"pid": pid, "jobs": jobs_write, "results": results_read, "reply": reply_write,
            "plans": 0, "buffer": bytearray(), "generation": generation}


def _warm_main(jobs_read, jobs_write, results_read, results_write, reply_read, reply_write):  # pragma: no cover
    global _parent_channel
    status = 1
    try:
        for fd in (jobs_write, results_read, reply_write):
            os.close(fd)
        _child_after_fork()
        buffer = bytearray()
        while True:
            chunk = os.read(jobs_read, 1 << 20)
            if not chunk:
                break
            buffer.extend(chunk)
            for name, payload, context in _frames(buffer):
                _parent_channel = (results_write, reply_read)
                outcome = contextvars.Context().run(_warm_job, name, payload, context, results_write)
                try:
                    _send(results_write, (*outcome, {}))
                except Exception:  # noqa: BLE001 - e.g. an error that cannot be pickled
                    _send(results_write, ("lost", None, {}))
                del outcome
                # Once the answer is out: collect this plan's garbage and freeze
                # what stays (its caches), so the next plan's collections look
                # only at its own objects (2.2 s per plan otherwise, measured).
                # Never unfreeze: that would copy the app's whole memory here.
                import gc
                gc.collect()
                gc.freeze()
        status = 0
    except BaseException:  # noqa: BLE001 - the app plans in a new process
        import traceback
        traceback.print_exc()
    finally:
        os._exit(status)


def _warm_job(name, payload, context, write):  # pragma: no cover - runs in the warm process
    from app.services import plan_jobs
    from app.services.planning_diagnostics import DIAGNOSTIC_DETAIL

    _last_run.update(worker=0, per_item=0.0)
    DIAGNOSTIC_DETAIL.set(context.get("detail", "full"))
    plan_jobs.job_reference.set(context.get("job_reference"))
    if context.get("deadline") is not None:
        plan_jobs._deadline_clock.set(plan_jobs._DeadlineClock(credit=context.get("credit", 0.0)))
        plan_jobs._planning_deadline.set(context["deadline"])
    plan_jobs._stage_reporter.set(lambda stage, progress: _send(write, ("stage", stage, progress)))
    plan_jobs._engine_reporter.set(lambda limit: _send(write, ("engine", limit)))
    try:
        return ("result", _WARM_RUNNERS[name](payload))
    except WarmStale:
        return ("stale", None)
    except BaseException as error:  # noqa: BLE001 - sent to the app, raised there
        return ("error", error)


def run_plan_warm(name: str, payload, fallback: Callable[[], object]):
    """Run a registered plan in a warm process; otherwise as run_plan_in_process."""
    try:
        return _run_plan_warm(name, payload, fallback)
    except _ChildStuck:
        logger.warning("warm_plan_process_stuck; planning in a new process")
        return run_plan_in_process(fallback)


def _run_plan_warm(name: str, payload, fallback: Callable[[], object]):
    from app.services import plan_jobs
    from app.services.planning_diagnostics import DIAGNOSTIC_DETAIL

    if name not in _WARM_RUNNERS or not plan_processes_enabled() or _warm_settings()[0] < 1:
        return run_plan_in_process(fallback)
    global _running_plans
    with _running_lock:
        _running_plans += 1
    slot, worker, keep = None, None, False
    try:
        slot = reserve_plan_process()
        if slot is None:
            return fallback()
        worker = _warm_take()
        if worker is None:
            release_plan_process(slot)
            slot = None
            with _running_lock:
                _running_plans -= 1
            try:
                return run_plan_in_process(fallback)
            finally:
                with _running_lock:
                    _running_plans += 1
        deadline = plan_jobs._planning_deadline.get()
        context = {"detail": DIAGNOSTIC_DETAIL.get(), "job_reference": plan_jobs.job_reference.get(),
                   "deadline": deadline, "credit": plan_jobs._credit()}
        try:
            _send(worker["jobs"], (name, payload, context))
        except OSError:
            _warm_retire(worker)
            worker = None
            return fallback()
        final, keep = _await_warm(worker, plan_jobs, slot)
        worker["plans"] += 1
        if final is None or final[0] in {"lost", "stale"}:
            plan_jobs.check_cancelled()  # a stopped plan is never planned again here
            if final is not None and final[0] == "stale":
                logger.info("warm_plan_process stale; retiring idle warm processes")
                retire_warm_processes()
            keep = keep and final is not None and final[0] != "stale"
            return fallback()
        if final[0] == "error":
            raise final[1]
        return final[1]
    finally:
        if worker is not None:
            _, plans, limit = _warm_settings()
            size = _private_dirty(worker["pid"]) if keep else None
            current = worker.get("generation") == _warm_generation
            if keep and current and worker["plans"] < plans and size is not None and size < limit:
                _warm_keep(worker)
            else:
                _warm_retire(worker)
        release_plan_process(slot)
        with _running_lock:
            _running_plans -= 1


def _await_warm(worker, plan_jobs, slot):
    """Relay one plan's messages; returns (final message or None, keep the process)."""
    stop = plan_jobs._work_cancellation.get()
    stage_reporter, engine_reporter = plan_jobs._stage_reporter.get(), plan_jobs._engine_reporter.get()
    read, reply, buffer = worker["results"], worker["reply"], worker["buffer"]
    held, sampled, grace = 0, 0.0, None
    watch = _ChildWatch(worker["pid"], plan_jobs)
    try:
        while True:
            if stop is not None and stop.is_set():
                grace = _stop_grace(grace, plan_jobs)
                if time.monotonic() >= grace:
                    _warm_retire(worker)  # its plan is half done: never reuse it
                    plan_jobs.check_cancelled()
                    return None, False
            ready, _, _ = select.select([read], [], [], 0.25)
            if not ready:
                if time.monotonic() - sampled >= 1:
                    sampled = time.monotonic()
                    observe_plan_process(slot, worker["pid"])
                    problem = watch.problem()
                    if problem is not None:
                        _warm_retire(worker)
                        raise problem
                continue
            chunk = os.read(read, 1 << 20)
            if not chunk:
                return None, False
            watch.heard = True
            buffer.extend(chunk)
            for message in _frames(buffer):
                if message[0] == "stage" and stage_reporter:
                    stage_reporter(message[1], message[2])
                elif message[0] == "engine" and engine_reporter:
                    engine_reporter(message[1])
                elif message[0] == "reserve":
                    granted = reserve_processes(max(0, _fair_share() - 1), message[1], plan=slot)
                    held += granted
                    try:
                        os.write(reply, struct.pack("!I", granted))
                    except OSError:
                        pass
                elif message[0] == "release":
                    if len(message) > 3 and message[2]:
                        settle_child("worker", message[2], message[3])
                    release_processes(min(held, message[1]))
                    held -= min(held, message[1])
                elif message[0] in {"result", "error", "lost", "stale"}:
                    return message, True
    finally:
        release_processes(held)
