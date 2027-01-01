"""Live municipalities whose prices the collection queue goes on fetching.

Owner decision 2026-12-29: the 40 largest municipalities and Stockholms län go live. The
ordinary refresh asks the shops for one municipality at a time under one lock, and every
other municipality waits. This way each part does what it is good at:

* The queue fetches, one worker per chain side by side: campaigns every morning, full
  catalogues from the night to Monday, as for Lund and Malmö. When a municipality's
  campaigns are in, the chain's worker leaves a copy in ``ready`` (``leave_ready``).
* The ordinary refresh takes over what is ready (``take_in``), builds the price list and
  publishes it (deploy/scripts/run_daily_refresh.py). It asks no shop.

A municipality is served this way when its scope says ``"collected_by": "queue"``.
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

from grocery_data.app.services import collection_queue as cq
from grocery_data.app.services import queue_handover as qh

# A morning's chains are ready at different times. One list with all of them is built,
# but nobody waits longer than this for a slow chain.
WAIT_FOR_THE_REST = timedelta(hours=3)
# A catalogue that did not pass the live site's checks is looked at again after this, not at every pass.
TRY_AGAIN = timedelta(hours=6)
# A round's own database. ICA's job writes a new one every morning and never changes an older one.
ROUND_DATABASE = re.compile(r"\d{8}T\d{6}-[0-9a-f]{8}(?:[0-9a-f]{4})?\.sqlite")


def ready_folder(root, lane, code) -> Path:
    return Path(root) / lane / "ready" / code


def _finished(path, in_use) -> bool:
    """An earlier round's database, which is only read from now on: no state names it and no journal is beside it."""
    return (ROUND_DATABASE.fullmatch(path.name) is not None and path.name not in in_use
            and not any(path.with_name(path.name + end).exists() for end in ("-wal", "-shm", "-journal")))


def _link(source, target, *, in_use=""):
    """The same file under a second name. A database in use is copied: SQLite must know it by one name only.

    Earlier rounds' databases are linked. On 2027-01-01 every municipality had four of ICA's,
    copied here and once more at the live site, and the chain's folder was full before the
    morning was over.
    """
    if Path(source).suffix.startswith(".sqlite") and not _finished(Path(source), in_use):
        return shutil.copy2(source, target)
    try:
        os.link(source, target)
    except OSError:
        return shutil.copy2(source, target)
    return target


def leave_ready(root, lane, code, *, environment=None) -> bool:
    """By the chain's worker, which is the only one that writes in the chain's folder."""
    source, ready = qh.queue_folder(root, lane, code), ready_folder(root, lane, code)
    if not any((source / name).is_file() for name in qh.STATE_FILES):
        return False
    staged, old = (ready.with_name(ready.name + suffix) for suffix in (".incoming", ".old"))
    for leftover in (staged, old):
        if leftover.exists():
            shutil.rmtree(leftover)
    in_use = "".join((source / name).read_text(encoding="utf-8") for name in qh.STATE_FILES if (source / name).is_file())
    qh.stage_folder(source, staged, final=qh.live_folder(lane, code, environment), queue=root, copy=partial(_link, in_use=in_use))
    if ready.exists():
        os.replace(ready, old)  # The refresh may take it at any moment, and gets a whole one.
    os.replace(staged, ready)
    shutil.rmtree(old, ignore_errors=True)
    return True


def ready_lanes(root, code) -> dict[str, datetime]:
    """lane -> when its campaigns were left."""
    rows = {}
    for lane in qh.LIVE_FOLDERS:
        for name in qh.STATE_FILES:
            try:
                rows[lane] = datetime.fromtimestamp((ready_folder(root, lane, code) / name).stat().st_mtime, UTC)
            except FileNotFoundError:
                continue
    return rows


def still_collecting(root, code, *, now) -> list[str]:
    """What the queue has not asked for yet in the round that is going on."""
    queue = cq.read_queue(root)
    if not queue["municipalities"].get(code, {}).get("enabled"):
        return []
    left = []
    for lane in queue["lanes"]:
        if lane in cq.DELIVERED:
            continue  # The owner's computer may be off for days.
        done = cq.read_json(Path(root) / lane / "state.json", {}).get("units", {})
        for unit in cq.units(root, lane, [code]):
            asked = done.get(unit["id"], {}).get("last_attempt_at")
            if not asked or datetime.fromisoformat(asked) < cq.rounds(unit["kind"], now)[0]:
                left.append(f"{lane}: {unit['id']}")
    return left


def plan(*, now, environment=None) -> dict:
    """Whether this municipality's list should be built now. Reads local files only."""
    from grocery_data.app.services.prepared_universe_activation import (
        PreparedUniverseArtifactStore,
    )

    env = os.environ if environment is None else environment
    root, code, city = cq.queue_root(env), env["MUNICIPAL_REFRESH_SCOPE"], env["REFRESH_CITY"]
    state = cq.read_json(env["DEMAND_REFRESH_STATE_PATH"], {})
    manifest = PreparedUniverseArtifactStore(Path(env["PRICE_UNIVERSE_CACHE_ROOT"])).read_active(city)
    refused = {row for row, at in state.get("not_taken", {}).items() if now - datetime.fromisoformat(at["at"]) < TRY_AGAIN}
    folders = ready_lanes(root, code)
    catalogues = [row for row in qh.newer_catalogues(root, code, environment=env) if row["snapshot_id"] not in refused]
    ica, failed = finished_ica(code, environment=env), state.get("ica_failed", {}).get("at")
    new_ica = {} if failed and now - datetime.fromisoformat(failed) < TRY_AGAIN else {
        shop: at for shop, at in ica.items() if state.get("ica_base", {}).get(shop) != at}
    arrived = [*folders.values(), *(datetime.fromisoformat(row["approved_at"]) for row in catalogues),
               *map(datetime.fromisoformat, new_ica.values())]
    if state.get("taken_in_at"):  # Taken in, but the list was not built.
        arrived.append(datetime.fromisoformat(state["taken_in_at"]))
    arrived = [at if at.tzinfo else at.replace(tzinfo=UTC) for at in arrived]
    left = still_collecting(root, code, now=now) if arrived and manifest else []
    waits = bool(left) and now - min(arrived) < WAIT_FOR_THE_REST
    retry = state.get("retry_at")
    held = bool(retry) and datetime.fromisoformat(retry) > now
    first = (manifest is None and not state.get("waits_for_catalogue")
             and any(qh.live_folder(lane, code, env).exists() for lane in qh.LIVE_FOLDERS))
    build = (first or bool(arrived)) and not waits and not held
    return {"city": city, "municipality_code": code, "collected_by": "queue", "first_list": first,
            "arrived_at": min(arrived).isoformat() if arrived else None, "campaigns_ready": sorted(folders),
            "catalogues_ready": [row["scope_key"] for row in catalogues], "ica_ready": sorted(new_ica), "ica_finished": ica, "not_taken": sorted(refused), "still_collecting": left,
            "build": build, "load": not build and not held and bool(state.get("pending_runtime")),
            "work_due": not held and (build or bool(state.get("pending_runtime"))),
            "reasons": ["queue_has_news"] if build else ["waiting_for_the_rest"] if waits else [],
            "state": state, "external_price_requests": 0, "checked_at": now.isoformat()}


def finished_ica(code, *, environment=None) -> dict[str, str]:
    """ICA shops here whose whole range Primat's daily job has read, and when. Quick: for every pass."""
    env = os.environ if environment is None else environment
    if env.get("ICA_PRIMAT_BASE_ENABLED", "false").casefold() != "true" or env.get("ICA_STRUCTURED_OFFERS_ENABLED", "false").casefold() != "true":
        return {}
    path = ica_catalogue(env)
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
        if "store_json" not in {row[1] for row in db.execute("PRAGMA table_info(stores)")}:
            return {}  # The job has not run since the shops' own facts began to be saved.
        return dict(db.execute(
            "SELECT r.store_id, r.completed_at FROM store_rounds r JOIN stores s ON s.store_id=r.store_id "
            "WHERE r.municipality_code=? AND r.completed_at IS NOT NULL AND s.store_json IS NOT NULL ORDER BY 1", (code,)))


def ica_catalogue(environment) -> Path:
    """The same place as primat_ica_catalog.default_catalog_path."""
    return Path(environment.get("PRIMAT_ICA_CATALOG_DB")
                or Path(environment["PRICE_UNIVERSE_CACHE_ROOT"]) / "primat-ica-catalog" / "catalog.sqlite")


def take_in(*, skip=(), environment=None, minimum_products=100) -> dict:
    """Under the operation lock: the live site's own places get what is ready.

    A catalogue that does not pass is reported in ``not_taken`` and the previous one stays in use.
    """
    env = os.environ if environment is None else environment
    root, code, taken, moved, not_taken = cq.queue_root(env), env["MUNICIPAL_REFRESH_SCOPE"], [], [], {}
    for lane in ready_lanes(root, code):
        ready, target = ready_folder(root, lane, code), qh.live_folder(lane, code, env)
        target.parent.mkdir(parents=True, exist_ok=True)
        qh.put_in_place(ready, target)
        taken.append(lane)
    if "hemkop" in taken:
        qh.link_official_hemkop_shops(code, environment=env)
    for row in qh.newer_catalogues(root, code, environment=env):
        if row["snapshot_id"] in skip:
            continue
        try:
            qh.bring_catalogues(root, [row], environment=env, minimum_products=minimum_products)
            moved.append(row["scope_key"])
        except Exception as exc:  # noqa: BLE001 - one shop's catalogue never stops the municipality
            not_taken[row["snapshot_id"]] = {"at": datetime.now(UTC).isoformat(), "scope_key": row["scope_key"],
                                             "error_type": type(exc).__name__, "reason": str(exc)[:200]}
    return {"campaigns": sorted(taken), "catalogues": moved, "not_taken": not_taken}
