"""Collection for municipalities that are not live: one worker per chain, side by side.

Started every quarter of an hour by cron when ``MUNICIPAL_QUEUE_ENABLED=true``. Every chain
has its own lock: a new copy takes the chains no other copy is working on, and exits at once
if there are none. Until 2026-12-28 one lock held the whole queue, and a new municipality or
a second try waited up to six hours for another chain's full catalogues. Each step is its own process with the chain's own
folder (see grocery_data/app/services/collection_queue.py), so a step that hangs or runs out
of memory takes nothing else with it. No price list is built and the app is never called.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from grocery_data.app.services import collection_queue as cq

RUN_FOR = timedelta(hours=6)


def run_step(root: Path, lane: str, unit: dict) -> dict:
    env = cq.lane_environment(root, lane, unit["municipality_code"], shop=unit["shop"], live=unit.get("live", False))
    command = [sys.executable, "-m", "grocery_data.collection_queue_cli", "unit", "--lane", lane,
               "--municipality", unit["municipality_code"], *(["--shop", unit["shop"]] if unit["shop"] else []),
               *(["--artifact", unit["artifact"]] if unit.get("artifact") else [])]
    try:
        done = subprocess.run(command, env=env, capture_output=True, text=True, encoding="utf-8", check=False,
                              timeout=cq.UNIT_TIMEOUT_SECONDS,
                              preexec_fn=_yield_to_the_app if sys.platform == "linux" else None)
        return json.loads(done.stdout.strip().splitlines()[-1])
    except subprocess.TimeoutExpired:
        return {"status": "failed", "facts": {"error_type": "timeout"}}
    except (ValueError, IndexError):
        return {"status": "failed", "facts": {"error_type": "step_ended_without_answer"}}


def wait_for_room(root: Path, lane: str, code: str, *, tidy: Callable[[Path, str, str], None],
                  free: Callable[[], int] | None = None) -> str | None:
    """Why the chain must wait for disk, asked again after tidying its folder.

    Tidying otherwise follows a finished step. On 2026-12-31 City Gross's folder was full
    before the first step, so nothing was tidied and 40 municipalities waited.
    """
    def ask():
        return cq.room_to_collect(root, lane, free_bytes=free() if free else shutil.disk_usage(root).free)

    if ask() is None:
        return None
    tidy(root, lane, code)
    return ask()


def receive(root: Path, lane: str, code: str, artifact: Path) -> dict:
    """Take in what the owner's computer has fetched, as a step in the chain's own folder.

    Nothing is published and the live municipalities' lock is not needed. A delivery that
    fails leaves the previous one in place, and the computer sends the same file again.
    """
    from grocery_data.app.services.manual_refresh_operations import RefreshRunLock

    (root / lane).mkdir(parents=True, exist_ok=True)
    with RefreshRunLock(root / lane / "delivery.lock"):
        if reason := wait_for_room(root, lane, code, tidy=tidy_lane):
            return {"status": "failed", "facts": {"error_type": reason}}
        cq.write_lane_registry(root, lane, cq.read_queue(root), [code])
        started = datetime.now(UTC)
        unit = {"id": code, "municipality_code": code, "kind": "delivery", "shop": None}
        result = run_step(root, lane, {**unit, "artifact": str(artifact)})
        state_path = root / lane / "state.json"
        cq.write_json(state_path, cq.record(cq.read_json(state_path, {}), unit, status=result["status"], started=started,
                                            finished=datetime.now(UTC), facts=result.get("facts")))
        if result["status"] == "ok":
            tidy_lane(root, lane, code)
    return result


def tidy_lane(root: Path, lane: str, code: str) -> None:
    done = subprocess.run([sys.executable, "-m", "grocery_data.collection_queue_cli", "tidy"], check=False, capture_output=True,
                          env=cq.lane_environment(root, lane, code), text=True, encoding="utf-8", timeout=3600,
                          preexec_fn=_yield_to_the_app if sys.platform == "linux" else None)
    print(json.dumps({"event": "municipal_collection_tidied", "lane": lane, "exit_code": done.returncode,
                      "removed_bytes": done.stdout.strip()[-200:]}), flush=True)


def leave_ready(root: Path, lane: str, code: str) -> bool:
    """The live site takes it over at its next pass (queue_served.py). Failing leaves yesterday's in use."""
    from grocery_data.app.services import queue_served

    try:
        return queue_served.leave_ready(root, lane, code)
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"event": "municipal_collection_not_left", "lane": lane, "municipality": code,
                          "error_type": type(exc).__name__}), flush=True)
    return False


def _has_news(row: dict, unit: dict, result: dict, now: datetime) -> bool:
    """What is left makes the live site build the price list again, so nothing new is not left again.

    A chain's job answers ``not_due`` when no shop was asked. On 2026-12-30 that was left every
    quarter of an hour for a dozen municipalities, and Stockholm's list was built over and over.
    Once a round it is still left: an earlier copy may have stopped before it left the morning's.
    """
    if (result.get("facts") or {}).get("job_status") != "not_due":
        return True
    left = row.get("left_at")
    return not left or datetime.fromisoformat(left) < cq.rounds(unit["kind"], now)[0]


def _yield_to_the_app() -> None:
    """Low priority, and first to go if the server runs out of memory."""
    os.nice(15)
    try:
        Path("/proc/self/oom_score_adj").write_text("900", encoding="ascii")
    except OSError:
        pass


def run_lane(root: Path, lane: str, live_codes: set[str], *, step: Callable[[Path, str, dict], dict] = run_step,
             tidy: Callable[[Path, str, str], None] = tidy_lane,
             clock: Callable[[], datetime] = lambda: datetime.now(UTC), free: Callable[[], int] | None = None,
             served: Callable[[], set[str]] = set) -> int:
    """Work through what is due until the time is up; returns the number of steps taken.

    ``served``: live municipalities whose prices are collected here. Asked before every step,
    so one that goes live is not a week behind.
    """
    if lane in cq.DELIVERED:
        raise ValueError("this chain is delivered to the server, not fetched by it")
    state_path, stop, steps, last = root / lane / "state.json", clock() + RUN_FOR, 0, None
    while clock() < stop:
        queue, state, now = cq.read_queue(root), cq.read_json(state_path, {}), clock()
        waiting = None
        codes, live = cq.queued_municipalities(queue, live_codes), served()
        due = cq.due_units(cq.units(root, lane, codes), state, now=now, live=live) if lane in queue["lanes"] else []
        if state.get("paused_until") and datetime.fromisoformat(state["paused_until"]) > now:
            waiting = "refused_by_the_shop"
        elif due and cq.quiet_until(now, seconds=cq.expected_seconds(due[0], state)):
            waiting = "live_municipalities_night"
        elif due:
            waiting = wait_for_room(root, lane, due[0]["municipality_code"], tidy=tidy, free=free)
        if state.get("waiting") != waiting:
            state["waiting"] = waiting
            cq.write_json(state_path, state)
        if waiting or not due:
            break
        cq.write_lane_registry(root, lane, queue, codes)
        due[0]["live"] = due[0]["municipality_code"] in live
        result = step(root, lane, due[0])
        cq.write_json(state_path, cq.record(state, due[0], status=result["status"], started=now, finished=clock(),
                                            facts=result.get("facts")))
        row = state["units"][due[0]["id"]]
        if (due[0]["live"] and due[0]["kind"] != "shop" and result["status"] == "ok" and _has_news(row, due[0], result, now)
                and leave_ready(root, lane, due[0]["municipality_code"])):
            row["left_at"] = clock().isoformat()
            cq.write_json(state_path, state)
        steps, last = steps + 1, due[0]["municipality_code"]
        print(json.dumps({"event": "municipal_collection_step", "lane": lane, "unit": due[0]["id"], **result},
                         ensure_ascii=False), flush=True)
    if last:
        tidy(root, lane, last)
    return steps


def main() -> int:
    if os.getenv("MUNICIPAL_QUEUE_ENABLED", "false").casefold() != "true":
        return 0
    from grocery_data.app.services.manual_refresh_operations import (
        RefreshAlreadyRunningError,
        RefreshRunLock,
    )
    from grocery_data.collection_queue_cli import live_codes, served_codes

    root = cq.queue_root()
    root.mkdir(parents=True, exist_ok=True)
    live, failed = live_codes(), []

    def work(lane):
        try:
            with RefreshRunLock(root / lane / "lane.lock"):
                run_lane(root, lane, live, served=served_codes)
        except RefreshAlreadyRunningError:
            return  # An earlier copy is still working on this chain.
        except Exception as exc:  # noqa: BLE001 - one chain never stops the others
            failed.append(lane)
            print(json.dumps({"event": "municipal_collection_lane_failed", "lane": lane,
                              "error_type": type(exc).__name__}), flush=True)

    workers = [threading.Thread(target=work, args=(lane,), name=lane)
               for lane in cq.read_queue(root)["lanes"] if lane not in cq.DELIVERED]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
