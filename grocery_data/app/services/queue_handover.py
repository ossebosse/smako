"""Give the live site what the collection queue has already fetched for one municipality.

The queue keeps every chain in a folder of its own (see collection_queue.py). Until now a
municipality that went live was collected again from nothing: for Stockholm six Coop
webshops, every Hemköp and the Willys catalogue from the owner's computer. This moves the
queue's approved catalogues and campaign folders into the live site's own places:

* Only a municipality that is not live yet. The live municipalities' rows are never changed.
* Only approved catalogues. Every row is compared after the copy, every raw file is checked
  against its recorded hash, and the ordinary approval is run again before one is used.
* The times are the original ones. A price does not get newer by being moved.
* Nothing is fetched, no price list is built, and the queue's own copy is left as it is.

The caller holds the operation lock and the chains' locks (grocery_data/municipal_cli.py).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import make_url

from grocery_data.app.domain.municipality import municipality_name
from grocery_data.app.services import collection_queue as cq

# lane -> the setting that points out the live folder, and the job's own default.
LIVE_FOLDERS = {"coop": ("COOP_MUNICIPAL_OFFERS_ROOT", "coop-municipal-offers"),
                "ica_offers": ("ICA_STRUCTURED_OFFERS_ROOT", "ica-structured-offers"),
                "hemkop": ("HEMKOP_MUNICIPAL_ROOT", "hemkop-municipal"),
                "lidl": ("LIDL_MUNICIPAL_ROOT", "lidl-municipal"),
                "citygross": ("CITYGROSS_MUNICIPAL_ROOT", "citygross-municipal"),
                "willys_flyer": ("WILLYS_FLYER_ROOT", "willys-flyer")}
# The files the jobs read to know what they have. Everything else in a folder is evidence.
STATE_FILES = ("source-state.json", "structured-source.json")
CATALOGUES = ("hemkop", "coop", "willys")
ROW_TABLES = ("raw_snapshots", "source_products", "products", "price_observations", "promotions", "parser_failures")


class HandoverError(RuntimeError):
    """What was found does not allow a move; nothing half-finished is used by the live site."""


def live_database(environment=None) -> Path:
    env = os.environ if environment is None else environment
    return Path(make_url(env["GROCERY_DATABASE_URL"]).database)


def live_folder(lane, code, environment=None) -> Path:
    env = os.environ if environment is None else environment
    setting, default = LIVE_FOLDERS[lane]
    return Path(env.get(setting) or live_database(env).parent / default) / code


def queue_folder(root, lane, code) -> Path:
    return Path(root) / lane / cq.SOURCE_ROOTS[LIVE_FOLDERS[lane][0]] / code


def _read_only(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=60)


def expected_catalogues(root, code) -> list[dict]:
    """Every full catalogue the queue should have here, from the chains' official store lists."""
    rows = []
    for lane in ("hemkop", "coop"):
        units = cq.read_json(Path(root) / lane / "state.json", {}).get("units", {})
        rows += [{"lane": lane, "shop": shop, "suffix": f"coop:online:{shop}" if lane == "coop" else f":hemkop:{shop}"}
                 for shop in cq.online_shops(root, lane, code)
                 if not units.get(f"{code}:{shop}", {}).get("facts", {}).get("no_online_catalog")]
    if not cq.nothing_to_deliver(root, "willys", code):
        rows.append({"lane": "willys", "shop": None, "suffix": municipality_name(code).casefold()})
    return rows


def _approved(db, chain, suffix):
    """(snapshot id, scope, when it was approved) of the catalogue in use, or None"""
    rows = [row for row in db.execute(
        "SELECT id, scope_key, promoted_at FROM catalog_snapshots WHERE chain=? AND is_active=1 AND state='promoted'", (chain,))
        if (row[1].endswith(suffix) if suffix.startswith(":") else row[1] == suffix)]
    if len(rows) > 1:
        raise HandoverError(f"more than one approved catalogue for {suffix.strip(':')}")
    return rows[0] if rows else None


def _last_read(db, identity) -> str:
    return db.execute("SELECT max(fetched_at) FROM source_products WHERE catalog_snapshot_id=?", (identity,)).fetchone()[0] or ""


def _active(db, chain, suffix):
    """(snapshot id, scope, products, shops, first and last time a price was read)"""
    found = _approved(db, chain, suffix)
    if found is None:
        return None
    facts = db.execute("SELECT count(*), count(DISTINCT store_external_id), min(fetched_at), max(fetched_at) "
                       "FROM source_products WHERE catalog_snapshot_id=?", (found[0],)).fetchone()
    return (*found[:2], *facts)


def survey(root, code, *, environment=None) -> dict:
    """What would be moved, and what the first ordinary collection has to fetch itself. Reads only."""
    root, live, found, missing, folders = Path(root), live_database(environment), [], [], {}
    for lane in LIVE_FOLDERS:
        source, target = queue_folder(root, lane, code), live_folder(lane, code, environment)
        if any((source / name).is_file() for name in STATE_FILES):
            folders[lane] = {"from": str(source), "to": str(target), "bytes": cq.folder_bytes(source), "already_there": target.exists()}
        else:
            missing.append(f"{lane}: campaigns")
    with closing(_read_only(live)) as site:
        for row in expected_catalogues(root, code):
            name, path = f"{row['lane']}: {row['shop'] or municipality_name(code)}", root / row["lane"] / "grocery_data.sqlite"
            if not path.is_file():
                missing.append(name)
                continue
            with closing(_read_only(path)) as db:
                active = _active(db, row["lane"], row["suffix"])
                raw = db.execute("SELECT coalesce(sum(payload_size), 0) FROM raw_snapshots WHERE catalog_snapshot_id=?",
                                 (active[0] if active else None,)).fetchone()[0]
            if active is None:
                missing.append(name)
                continue
            identity, scope, products, shops, first, last = active
            here = _active(site, row["lane"], scope)
            found.append({"lane": row["lane"], "snapshot_id": identity, "scope_key": scope, "products": products, "shops": shops,
                          "read_from": first, "read_to": last, "raw_bytes": raw,
                          "live": None if here is None else "same" if here[0] == identity else "newer" if here[5] >= last else "older"})
    return {"municipality_code": code, "city": municipality_name(code), "folders": folders, "catalogues": found, "missing": sorted(missing),
            "coop_shops_not_allowed": coop_shops_not_allowed(code, environment=environment)}


def coop_shops_not_allowed(code, *, environment=None) -> list[str]:
    """Coop web shops the live site may not ask yet: without them in the setting, their prices are never renewed."""
    from grocery_data.app.domain.coop_syd_base import assignments

    env = os.environ if environment is None else environment
    allowed = {shop.strip() for shop in env.get("COOP_ONLINE_CONTEXT_IDS", "").split(",")}
    return sorted({shop for _ledger, shop in assignments(code).values()} - allowed)


def _rebind(value, old, new):
    if isinstance(value, dict):
        return {key: _rebind(row, old, new) for key, row in value.items()}
    if isinstance(value, list):
        return [_rebind(row, old, new) for row in value]
    if isinstance(value, str):
        for prefix in old:
            if value.startswith(prefix):
                return new + value[len(prefix):]
    return value


def _files(folder) -> dict[str, int]:
    rows = {}
    for path in Path(folder).rglob("*"):
        if path.is_symlink():
            raise HandoverError("a collected folder never holds links")
        if path.is_file() and path.suffix != ".lock":
            rows[path.relative_to(folder).as_posix()] = path.stat().st_size
    return rows


def stage_folder(source, staged, *, final, queue, copy=shutil.copy2) -> dict[str, int]:
    """A complete copy of a chain's campaign folder, whose state already names the files in their final place."""
    before = _files(source)
    staged.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, staged, ignore=shutil.ignore_patterns("*.lock"), copy_function=copy)
    if _files(staged) != before:
        raise HandoverError(f"the copy of {source.name} is not complete")
    prefixes = sorted({str(source), str(source.resolve()), source.as_posix(), source.resolve().as_posix()}, key=len, reverse=True)
    for name in STATE_FILES:
        if (staged / name).is_file():
            state = _rebind(json.loads((staged / name).read_bytes()), prefixes, str(final.resolve()))
            text = json.dumps(state, ensure_ascii=False)
            if any(json.dumps(str(p), ensure_ascii=False)[1:-1] in text for p in {Path(queue), Path(queue).resolve()}):
                raise HandoverError(f"{name} still points into the queue's folder")
            cq.write_json(staged / name, state)
    return before


def put_in_place(staged, target) -> None:
    """Two renames: whoever reads the folder sees the old one or the new one, never a mix."""
    previous = target.with_name(target.name + ".previous")
    if previous.exists():
        if not target.exists():
            os.replace(previous, target)  # An earlier move was interrupted between the two renames.
        else:
            shutil.rmtree(previous)
    if target.exists():
        os.replace(target, previous)
    os.replace(staged, target)
    if previous.exists():
        shutil.rmtree(previous)


def move_folder(source, target, *, queue) -> dict:
    """Copy a chain's campaign folder next to its live place, check it, then put it there in one step."""
    source, target = Path(source), Path(target)
    staged, previous = (target.with_name(target.name + suffix) for suffix in (".incoming", ".previous"))
    if previous.exists() and not target.exists():
        os.replace(previous, target)
    if staged.exists():
        shutil.rmtree(staged)
    before = stage_folder(source, staged, final=target, queue=queue)
    put_in_place(staged, target)
    return {"files": len(before), "bytes": sum(before.values())}


def _columns(db, schema, table) -> list[str]:
    return [row[1] for row in db.execute(f"PRAGMA {schema}.table_info({table})")]


def bring_raw_files(source_db, source_root, target_root, snapshot_id) -> int:
    """The shops' own answers, each checked against its recorded hash. Linked when both are on one disk."""
    source_root, target_root = Path(source_root).resolve(), Path(target_root).resolve()
    with closing(_read_only(source_db)) as db:
        rows = db.execute("SELECT payload_location, payload_hash FROM raw_snapshots WHERE catalog_snapshot_id=?", (snapshot_id,)).fetchall()
    for location, digest in rows:
        source, target = (source_root / location).resolve(), (target_root / location).resolve()
        if source_root not in source.parents or target_root not in target.parents:
            raise HandoverError("a raw file outside its folder")
        if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
            raise HandoverError("a raw file does not match its recorded hash")
        if target.exists():
            if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                raise HandoverError("the live site has another raw file in the same place")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(source, target)
        except OSError:
            shutil.copy2(source, target)
    return len(rows)


def bring_rows(live_db, source_db, snapshot_id, *, lane) -> str:
    """Copy one approved catalogue as a candidate that nobody reads yet, all of it or nothing."""
    with closing(sqlite3.connect(Path(live_db).resolve().as_uri() + "?mode=rw", uri=True, timeout=120, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        # The container's /tmp is 128 MB; Stockholm's Willys (52,000 products) needed more on 2026-12-29.
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("ATTACH DATABASE ? AS queue", (Path(source_db).resolve().as_uri() + "?mode=ro",))
        here = db.execute("SELECT state FROM main.catalog_snapshots WHERE id=?", (snapshot_id,)).fetchone()
        if here:
            if here[0] not in {"health_checked", "promoted"}:
                raise HandoverError(f"the live site has this catalogue as {here[0]}")
            return here[0]
        columns = {}
        for table in ("stores", "collector_runs", "catalog_snapshots", *ROW_TABLES):
            columns[table] = _columns(db, "main", table)
            if set(columns[table]) != set(_columns(db, "queue", table)):
                raise HandoverError(f"the queue's {table} has other columns than the live site's")
        db.execute("CREATE TEMP TABLE shop_ids(queue_id TEXT PRIMARY KEY, live_id TEXT NOT NULL)")
        db.execute("BEGIN IMMEDIATE")
        try:
            def insert(table, where, values, replace=()):
                replace = dict(replace)
                names = ", ".join(columns[table])
                chosen = ", ".join(replace.get(name, name) for name in columns[table])
                db.execute(f"INSERT INTO main.{table} ({names}) SELECT {chosen} FROM queue.{table} WHERE {where}", values)

            used = " UNION ".join(f"SELECT store_id FROM queue.{table} WHERE catalog_snapshot_id=:id AND store_id IS NOT NULL"
                                  for table in ROW_TABLES if "store_id" in columns[table])
            for (identity,) in db.execute(used, {"id": snapshot_id}).fetchall():
                known = db.execute("SELECT m.id FROM main.stores m JOIN queue.stores q ON m.chain=q.chain AND m.external_id=q.external_id "
                                   "WHERE q.id=?", (identity,)).fetchone()
                if not known:
                    insert("stores", "id=?", (identity,))
                db.execute("INSERT INTO shop_ids VALUES (?, ?)", (identity, known[0] if known else identity))
            runs = " UNION ".join(["SELECT collector_run_id FROM queue.catalog_snapshots WHERE id=:id",
                                   *(f"SELECT collector_run_id FROM queue.{table} WHERE catalog_snapshot_id=:id"
                                     for table in ROW_TABLES if "collector_run_id" in columns[table])])
            insert("collector_runs", f"id IN ({runs}) AND id NOT IN (SELECT id FROM main.collector_runs)", {"id": snapshot_id})
            insert("catalog_snapshots", "id=:id", {"id": snapshot_id, "place": f"municipal-queue/{lane}"}, {
                "state": "'health_checked'", "is_active": "0", "previous_active_snapshot_id": "NULL", "promoted_at": "NULL",
                "metrics": "json_set(metrics, '$.handed_over_from', :place)"})
            shop = {"store_id": "(SELECT live_id FROM shop_ids WHERE queue_id=store_id)"}
            for table in ROW_TABLES:
                insert(table, "catalog_snapshot_id=:id", {"id": snapshot_id}, shop if "store_id" in columns[table] else ())
                differs = " OR ".join(f"m.{name} IS NOT q.{name}" for name in columns[table] if name != "store_id")
                counts = [db.execute(f"SELECT count(*) FROM {schema}.{table} WHERE catalog_snapshot_id=?", (snapshot_id,)).fetchone()[0]
                          for schema in ("queue", "main")]
                changed = db.execute(f"SELECT count(*) FROM queue.{table} q LEFT JOIN main.{table} m ON m.id=q.id "
                                     f"WHERE q.catalog_snapshot_id=:id AND ({differs})", {"id": snapshot_id}).fetchone()[0]
                if counts[0] != counts[1] or changed:
                    raise HandoverError(f"{table} was not copied exactly")
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
    return "health_checked"


def approve(live_db, snapshot_id, *, promoted_at, minimum_products=100) -> None:
    """The ordinary approval once more, on the live site's own rows, with the original time.

    The chain's connector health is left alone: it tells when the live site last asked the
    shops, and nobody has been asked now.
    """
    from sqlalchemy import select

    from grocery_data.app.domain import Chain
    from grocery_data.app.services.coop_online_context_activation import (
        activate_promoted_coop_online_context,
    )
    from grocery_data.app.services.hemkop_context_collection import (
        activate_promoted_hemkop_online_context,
    )
    from grocery_data.app.services.snapshot_manager import _assess_persisted_snapshot
    from grocery_data.app.storage import (
        SnapshotRepository,
        StoreRepository,
        create_database_engine,
        create_session_factory,
        session_scope,
    )
    from grocery_data.app.storage.models import ProductModel, StoreModel

    engine = create_database_engine("sqlite:///" + Path(live_db).resolve().as_posix() + "?timeout=120")
    try:
        with session_scope(create_session_factory(engine)) as session:
            snapshots = SnapshotRepository(session)
            row = snapshots.get(snapshot_id)
            _assess_persisted_snapshot(session, row, full_catalog_min_products=minimum_products)
            row = snapshots.promote(snapshot_id, at=promoted_at)
            shops = set(session.scalars(select(StoreModel.external_id).join(ProductModel, ProductModel.store_id == StoreModel.id)
                                        .where(ProductModel.catalog_snapshot_id == snapshot_id)))
            StoreRepository(session).reconcile_scope(Chain(row.chain), city=row.scope_key, seen_external_ids=shops, deactivate_unseen=False)
            activate_promoted_coop_online_context(session, row)
            activate_promoted_hemkop_online_context(session, row)
    finally:
        engine.dispose()


def hand_over(root, code, *, environment=None, live_codes=(), free_bytes=None, minimum_products=100) -> dict:
    """Move everything ``survey`` found. Run again after an interruption, it goes on where it stopped."""
    env = os.environ if environment is None else environment
    if code in live_codes:
        raise HandoverError("this municipality is already live and collects its own prices")
    root, live, plan = Path(root), live_database(env), survey(root, code, environment=env)
    if not plan["folders"] and not plan["catalogues"]:
        raise HandoverError("the queue has nothing for this municipality yet")
    floor = int(env.get("MUNICIPAL_QUEUE_MIN_FREE_GB", "60")) * 1024**3
    free = shutil.disk_usage(live.parent).free if free_bytes is None else free_bytes
    needed = sum(row["bytes"] for row in plan["folders"].values()) + sum(row["raw_bytes"] for row in plan["catalogues"])
    if free - needed < floor:
        raise HandoverError("too little free disk for a second copy")
    for row in plan["folders"].values():
        row.update(move_folder(row["from"], row["to"], queue=root))
    if "hemkop" in plan["folders"]:
        link_official_hemkop_shops(code, environment=env)
    wanted = [row for row in plan["catalogues"] if row["live"] not in {"same", "newer"}]
    bring_catalogues(root, wanted, environment=env, minimum_products=minimum_products)
    for row in plan["catalogues"]:
        row.setdefault("result", "kept_live")
    return plan


def link_official_hemkop_shops(code, *, environment=None) -> None:
    """The approval links each Hemköp catalogue to its official shop, from the municipality's store list."""
    from grocery_data.app.services.hemkop_municipal_job import persist_official_inventory

    state = cq.read_json(live_folder("hemkop", code, environment) / "source-state.json", {})
    persist_official_inventory(state["inventory"], live_database(environment))


def bring_catalogues(root, rows, *, environment=None, minimum_products=100) -> None:
    env = os.environ if environment is None else environment
    root, live, raw = Path(root), live_database(env), Path(env["GROCERY_RAW_SNAPSHOT_ROOT"])
    for row in rows:
        source, identity = root / row["lane"] / "grocery_data.sqlite", row["snapshot_id"]
        with closing(_read_only(source)) as db:
            approved = db.execute("SELECT promoted_at FROM catalog_snapshots WHERE id=?", (identity,)).fetchone()[0]
        row["raw_files"] = bring_raw_files(source, root / row["lane"] / "raw_snapshots", raw, identity)
        if bring_rows(live, source, identity, lane=row["lane"]) == "health_checked":
            approve(live, identity, promoted_at=datetime.fromisoformat(approved), minimum_products=minimum_products)
        row["result"] = "moved"


def newer_catalogues(root, code, *, environment=None) -> list[dict]:
    """Approved catalogues the live site does not have, or has with older prices. Quick: for every pass."""
    root, live, rows = Path(root), live_database(environment), []
    with closing(_read_only(live)) as site:
        for wanted in expected_catalogues(root, code):
            path = root / wanted["lane"] / "grocery_data.sqlite"
            if not path.is_file():
                continue
            with closing(_read_only(path)) as db:
                found = _approved(db, wanted["lane"], wanted["suffix"])
                if found is None or site.execute("SELECT 1 FROM catalog_snapshots WHERE id=? AND state='promoted'", (found[0],)).fetchone():
                    continue
                here = _approved(site, wanted["lane"], found[1])
                if here is not None and _last_read(site, here[0]) >= _last_read(db, found[0]):
                    continue
            rows.append({"lane": wanted["lane"], "snapshot_id": found[0], "scope_key": found[1], "approved_at": found[2]})
    return rows


def shops_without_catalogue(code, *, environment=None) -> dict[str, list[str]] | None:
    """What the first ordinary collection of a municipality still has to fetch, chain by chain.

    None when nothing was handed over: then everything is collected, as before.
    """
    folder = live_folder("hemkop", code, environment)
    database = live_database(environment)
    if not (folder / "source-state.json").is_file() or not database.is_file():
        return None
    from grocery_data.app.domain.coop_syd_base import assignments
    from grocery_data.app.services.area_membership import approved_municipal_stores

    inventory = cq.read_json(folder / "source-state.json", {}).get("inventory")
    if not inventory:
        return None
    wanted = {"hemkop": {shop: f":hemkop:{shop}" for shop, store in approved_municipal_stores(inventory).items() if store.online_shopping is True},
              "coop": {shop: f"coop:online:{shop}" for _ledger, shop in assignments(code).values()}}
    with closing(_read_only(database)) as db:
        return {chain: sorted(shop for shop, suffix in shops.items() if _active(db, chain, suffix) is None) for chain, shops in wanted.items()}
