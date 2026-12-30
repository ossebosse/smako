"""The closed database that a municipality's price list is built from.

The builder reads a database nobody else writes in. Until 2026-12-29 that was a copy of the
whole live database, checked page by page: 7 GB and most of the time of every build, and more
for each municipality that goes live. A municipality's own copy has the product rows of the
catalogues in use there and nobody else's. Every other table is whole.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from grocery_data.app.services import collection_queue as cq
from grocery_data.app.services import queue_handover as qh


def catalogues_in_use(database, code, *, environment=None) -> list[str]:
    """This municipality's approved catalogues, and those of chains that have one for the whole country."""
    from grocery_data.app.domain.coop_syd_base import assignments
    from grocery_data.app.domain.hemkop_nearby_base import borrowed
    from grocery_data.app.domain.municipality import municipality_name
    from grocery_data.app.services.area_membership import approved_municipal_stores

    inventory = cq.read_json(qh.live_folder("hemkop", code, environment) / "source-state.json", {}).get("inventory")
    hemkop = set(approved_municipal_stores(inventory)) if inventory else set()
    hemkop |= {nearby.shop for nearby in borrowed(hemkop).values()}
    own = {"hemkop": {f":hemkop:{shop}" for shop in hemkop},
           "coop": {f"coop:online:{shop}" for _ledger, shop in assignments(code).values()},
           "willys": {municipality_name(code).casefold()}}
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT id, chain, scope_key FROM catalog_snapshots WHERE is_active=1 AND state='promoted'").fetchall()
    return sorted(identity for identity, chain, scope in rows if chain not in own
                  or any(scope.endswith(suffix) if suffix.startswith(":") else scope == suffix for suffix in own[chain]))


def has_catalogue(database, code, *, environment=None) -> bool:
    """Whether any shop here has a whole catalogue. Campaigns alone never make a price list."""
    used = catalogues_in_use(database, code, environment=environment)
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        chains = {db.execute("SELECT chain FROM catalog_snapshots WHERE id=?", (row,)).fetchone()[0] for row in used}
    if chains & {"hemkop", "coop", "willys"}:
        return True
    return bool(cq.read_json(qh.live_folder("citygross", code, environment) / "source-state.json", {}).get("approved"))


def copy_for_build(source, destination, snapshots) -> None:
    """Rows keep their order, so the builder meets them as in the whole database."""
    with closing(sqlite3.connect(Path(destination).resolve().as_uri(), uri=True, isolation_level=None)) as db:
        os.chmod(destination, 0o600)
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA synchronous=OFF")
        db.execute("ATTACH DATABASE ? AS live", (Path(source).resolve().as_uri() + "?mode=ro",))
        db.execute("CREATE TEMP TABLE wanted(id TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO wanted VALUES (?)", [(row,) for row in snapshots])
        db.execute("BEGIN")  # One version of the live database, whoever writes in it meanwhile.
        things = db.execute("SELECT type, name, sql FROM live.sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY rowid").fetchall()
        # A table that is copied whole, for example ICA's observations, may point at rows of an old catalogue.
        pointed_at = {name: [] for name in qh.ROW_TABLES}
        for _kind, name, _sql in (row for row in things if row[0] == "table" and row[1] not in qh.ROW_TABLES):
            for key in db.execute(f'PRAGMA live.foreign_key_list("{name}")').fetchall():
                if key[2] in pointed_at:
                    pointed_at[key[2]].append(f' OR "{key[4]}" IN (SELECT "{key[3]}" FROM live."{name}")')
        for kind, name, sql in things:
            if kind == "table":
                db.execute(sql)
                only = " WHERE catalog_snapshot_id IN (SELECT id FROM temp.wanted)" + "".join(pointed_at[name]) if name in qh.ROW_TABLES else ""
                db.execute(f'INSERT INTO main."{name}" SELECT * FROM live."{name}"{only} ORDER BY rowid')
        for kind, _name, sql in things:
            if kind != "table":
                db.execute(sql)
        db.execute("COMMIT")
        db.execute("DETACH DATABASE live")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("the build's copy of the database is not whole")
