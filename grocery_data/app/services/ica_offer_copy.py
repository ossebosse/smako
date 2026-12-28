"""The new attempt's copy of ICA's offers database, without the history nobody reads.

Every collection starts from a copy of the previous database, so a failed one
never harms it. The copies held every campaign row since September: 1.5 GB for
Lund and 2.8 GB for Malmö each night (2026-12-28), of which the price build
reads the active campaigns and the newest ordinary price per shop and barcode.
The ordinary clean-up (snapshot_retention) never took anything, since ICA's own
log of seen products refers to every collection ever made.

Kept in full: active collections, the one each replaced, the two newest per
shop, every collection a published price list or an open incident refers to,
published ones for a week and others for three days. Of older ones only the
rows whose ordinary price the build can still use. All collections, raw pages
and collector runs keep their own rows with their original times.

The result is checked against the source before it is used. If anything
differs, or cannot be read, the whole database is copied as before.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from tempfile import mkdtemp

from grocery_data.app.services.ica_shown_prices import rows_still_needed
from grocery_data.app.services.snapshot_retention import (
    PAYLOAD_TABLES,
    TOMBSTONE,
    protected_snapshots,
)

PUBLISHED = timedelta(days=7)
OTHER = timedelta(days=3)
WORK = ".ica-copy-"
LOGS = ("ica_discovery_events", "ica_store_product_observations")
logger = logging.getLogger(__name__)


class CopyDiffers(ValueError):
    """The copy without history does not hold what the price build needs."""


def _whole(source: Path, target: Path) -> None:
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src, \
            closing(sqlite3.connect(target)) as dst:
        src.backup(dst)


def _snapshots_kept(db, *, universe, operations, now) -> set[str]:
    kept = protected_snapshots(db, universe=universe, operations=operations, snapshot_ids=())
    known = {row[0] for row in db.execute("SELECT id FROM catalog_snapshots")}
    for identity, previous in db.execute(
            "SELECT id,previous_active_snapshot_id FROM ("
            "SELECT id,previous_active_snapshot_id,is_active,"
            "row_number() OVER (PARTITION BY chain,scope_key ORDER BY created_at DESC,id DESC) AS n "
            "FROM catalog_snapshots) WHERE is_active=1 OR n<=2"):
        kept.update({identity, previous} - {None})
    kept.update(row[0] for row in db.execute(
        "SELECT s.id FROM catalog_snapshots s LEFT JOIN collector_runs r ON r.id=s.collector_run_id "
        "WHERE r.finished_at IS NULL OR s.state NOT IN ('promoted','rejected','health_checked') "
        "OR julianday(s.created_at)>=julianday(CASE s.state WHEN 'promoted' THEN ? ELSE ? END)",
        ((now - PUBLISHED).isoformat(), (now - OTHER).isoformat())))
    return kept & known


def _contents(db, snapshots) -> dict:
    """How many rows of each kind every snapshot in ``snapshots`` has."""
    return {(table, identity): count for table in PAYLOAD_TABLES for identity, count in db.execute(
        f"SELECT catalog_snapshot_id,count(*) FROM {table} GROUP BY 1") if identity in snapshots}


def _trim(db, *, kept, rows, now) -> None:
    db.execute("CREATE TEMP TABLE kept_snapshot (id TEXT PRIMARY KEY)")
    db.execute("CREATE TEMP TABLE kept_row (id TEXT PRIMARY KEY, source_id TEXT)")
    db.execute("CREATE TEMP TABLE kept_source (id TEXT PRIMARY KEY)")
    db.executemany("INSERT INTO kept_snapshot VALUES (?)", ((identity,) for identity in kept))
    db.executemany("INSERT INTO kept_row SELECT id,source_product_id FROM products WHERE id=?",
                   ((identity,) for identity in rows))
    db.execute("INSERT OR IGNORE INTO kept_source SELECT source_id FROM kept_row")
    old = "catalog_snapshot_id NOT IN (SELECT id FROM temp.kept_snapshot)"
    for table in PAYLOAD_TABLES:
        needed = {"products": " AND id NOT IN (SELECT id FROM temp.kept_row)",
                  "source_products": " AND id NOT IN (SELECT id FROM temp.kept_source)"}.get(table, "")
        db.execute(f"DELETE FROM {table} WHERE {old}{needed}")
    present = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table in LOGS:
        if table in present:
            db.execute(f"DELETE FROM {table} WHERE julianday(observed_at)<julianday(?)",
                       ((now - PUBLISHED).isoformat(),))
    # Raw pages of a collection without any row left may go with the ordinary
    # clean-up of attempts. One that still gives a price keeps its own.
    db.execute("UPDATE catalog_snapshots SET metrics=json_set(metrics,?,?) "
               "WHERE id NOT IN (SELECT id FROM temp.kept_snapshot) "
               "AND id NOT IN (SELECT catalog_snapshot_id FROM products) "
               "AND json_extract(metrics,?) IS NULL",
               ("$." + TOMBSTONE, now.isoformat(), "$." + TOMBSTONE))
    db.commit()


def _without_history(source, target, work, *, universe, operations, now) -> dict:
    _whole(source, work)
    # The work file is thrown away: no journal, no waiting for the disk.
    with closing(sqlite3.connect(work)) as db:
        for pragma in ("journal_mode=OFF", "synchronous=OFF", "foreign_keys=OFF", "cache_size=-262144",
                       "temp_store=MEMORY"):
            db.execute("PRAGMA " + pragma)
        kept = _snapshots_kept(db, universe=universe, operations=operations, now=now)
        rows = rows_still_needed(db, now=now)
        before = _contents(db, kept)
        _trim(db, kept=kept, rows=rows, now=now)
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise CopyDiffers("another table refers to a removed row")
        db.execute("VACUUM INTO ?", (str(target),))
    with target.open("r+b") as written:
        os.fsync(written.fileno())
    with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise CopyDiffers("the copy is damaged")
        if _contents(db, kept) != before or rows_still_needed(db, now=now) != rows:
            raise CopyDiffers("the copy lacks rows the price build reads")
    return {"history": "trimmed", "shown_prices_kept": len(rows), "snapshots_kept_in_full": len(kept)}


def copy_offers(source: Path, target: Path, *, now) -> dict:
    """Copy ``source`` to the new file ``target``. ``source`` is only read."""
    source, target = Path(source).resolve(strict=True), Path(target).resolve()
    if target.exists():
        raise ValueError("a new attempt needs a new database file")
    universe = Path(os.getenv("PRICE_UNIVERSE_CACHE_ROOT", "var/price_universes"))
    for left in target.parent.glob(WORK + "*"):  # From a run that was stopped; the lock is held.
        shutil.rmtree(left, ignore_errors=True)
    folder = Path(mkdtemp(prefix=WORK, dir=target.parent))
    try:
        result = _without_history(source, target, folder / "work.sqlite", now=now, universe=universe,
                                  operations=universe.parent / "reports/operations")
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, json.JSONDecodeError) as exc:
        logger.warning("ica_copy_kept_whole reason=%s", type(exc).__name__)
        target.unlink(missing_ok=True)
        _whole(source, target)
        result = {"history": "kept", "reason": type(exc).__name__}
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return {**result, "source_bytes": source.stat().st_size, "bytes": target.stat().st_size}
