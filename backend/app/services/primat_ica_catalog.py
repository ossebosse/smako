"""Full ICA store catalogs from Primat, fetched a slice per day.

Owner decision 2026-11-23: every ICA store that Primat carries with its full
catalog in Smako's cities, fetched within the free plan (20 000 rows a day,
200 rows a call, 60 calls a minute) by spreading one full round over several
days.

Each daily step:

1. reads the remaining quota from ``/me`` and the stores from ``/stores``
   (neither counts against rows),
2. on the campaign days (Monday and Thursday by default), reads the stores'
   current campaigns (``/prices?offers=1``),
3. continues the full catalog (``/prices``) one store at a time, saving the
   store's cursor after every page so the next day continues where this one
   stopped (see ``next_store``); a store added later disturbs no other,
4. looks up package size once per food product (``/batch``), because catalog
   rows carry no amount or unit.

Rows are kept in a local SQLite file with the time each row was fetched.
A finished store loses the rows its round no longer returned.  Nothing here
touches the grocery database, the price universes or the planner.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

PAGE_ROWS = 200
BATCH_LOOKUPS = 100
SECONDS_BETWEEN_CALLS = 1.1
MAX_STORES_PER_CALL = 15
# Owner decision 2026-12-01: campaigns twice a week instead of daily, so the
# quota goes to the catalog.  ICA's campaign week runs Monday-Sunday; a pass is
# also made on any day when the last finished one is older than this.
OFFER_PASS_MAX_AGE = timedelta(hours=84)
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_STOCKHOLM = ZoneInfo("Europe/Stockholm")


def parse_offer_days(value: str | None) -> frozenset[int] | None:
    """``"Mon,Thu"`` -> weekday numbers; empty, ``daily`` or invalid -> every day."""

    text = (value or "").strip().casefold()
    if not text or text == "daily":
        return None
    days: set[int] = set()
    for part in text.split(","):
        name = part.strip()[:3]
        if name not in _WEEKDAYS:
            return None
        days.add(_WEEKDAYS.index(name))
    return frozenset(days)


def offers_due(store: CatalogStore, started: datetime, offer_days: frozenset[int] | None) -> bool:
    """Whether today's step reads the campaigns."""

    local = started.astimezone(_STOCKHOLM)
    if store.get("offers_day") == local.date().isoformat():
        return False
    if store.get("offers_cursor"):
        return True  # finish a pass that the quota cut short
    if offer_days is None or local.weekday() in offer_days:
        return True
    last = store.get("offers_pass_completed_from")
    if last is None:
        return True
    return started - datetime.fromisoformat(last) >= OFFER_PASS_MAX_AGE

# Top-level ICA categories (the chain's own names) whose products are food.
FOOD_CATEGORIES = frozenset(
    {
        "Skafferi",
        "Mejeri & Ost",
        "Glass, Godis & Snacks",
        "Dryck",
        "Kött, Chark & Fågel",
        "Bröd & Kakor",
        "Färdigmat & Såser",
        "Fryst",
        "Frukt & Grönt",
        "Fisk & Skaldjur",
        "Vegetariskt",
        "Jul",
        "Butikens egna varor",
    }
)


def default_catalog_path() -> Path:
    """``PRIMAT_ICA_CATALOG_DB`` or ``<price universes>/primat-ica-catalog/catalog.sqlite``.

    The price-universe root is a persistent mount in the scheduler; storage
    maintenance there removes only unreferenced ``artifacts/`` blobs.
    """

    configured = os.getenv("PRIMAT_ICA_CATALOG_DB", "").strip()
    if configured:
        return Path(configured)
    return Path(os.environ["PRICE_UNIVERSE_CACHE_ROOT"]) / "primat-ica-catalog" / "catalog.sqlite"


def is_food_category(category: str | None) -> bool:
    parts = [part.strip() for part in (category or "").split(" > ")]
    if not parts or not parts[0]:
        return False
    if parts[0] in FOOD_CATEGORIES:
        return True
    # Baby food sits under "Barn"; nappies and clothes do not.
    return parts[0] == "Barn" and any("mat" in part.casefold() for part in parts[1:])


def _now() -> datetime:
    return datetime.now(tz=UTC)


class QuotaExhausted(RuntimeError):
    """Primat refused further rows today (HTTP 429)."""


class CatalogStore:
    """Small SQLite store owned by the catalog job alone."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS stores(
                store_id TEXT PRIMARY KEY, name TEXT, city TEXT, tier TEXT, seen_at TEXT);
            CREATE TABLE IF NOT EXISTS rows(
                store_id TEXT NOT NULL, product_id TEXT NOT NULL, category TEXT,
                row_json TEXT NOT NULL, changed_at TEXT, fetched_at TEXT NOT NULL,
                PRIMARY KEY(store_id, product_id));
            CREATE TABLE IF NOT EXISTS meta(
                chain TEXT NOT NULL, product_id TEXT NOT NULL,
                product_json TEXT, fetched_at TEXT NOT NULL,
                PRIMARY KEY(chain, product_id));
            CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS runs(
                started_at TEXT, finished_at TEXT, rows_used INTEGER, report_json TEXT);
            CREATE TABLE IF NOT EXISTS store_rounds(
                store_id TEXT PRIMARY KEY, municipality_code TEXT, cursor TEXT,
                started_at TEXT, completed_at TEXT, rows INTEGER);
            """
        )
        if "store_json" not in {row[1] for row in self.db.execute("PRAGMA table_info(stores)")}:
            self.db.execute("ALTER TABLE stores ADD COLUMN store_json TEXT")
        self._take_over_the_shared_round()
        self.db.commit()

    def _take_over_the_shared_round(self) -> None:
        """Until 2026-12-26 all stores shared one cursor. It is valid for each store alone."""

        if self.db.execute("SELECT 1 FROM store_rounds LIMIT 1").fetchone():
            return
        done, started = self.get("round_completed_at"), self.get("round_started_at")
        running = set((self.get("catalog_scope") or "").split(",")) if started else set()
        for store_id, oldest in self.db.execute(
            "SELECT store_id, min(fetched_at) FROM rows GROUP BY store_id"
        ).fetchall():
            earlier = done if done and oldest <= done else None
            if store_id in running:
                self.save_round(store_id, cursor=self.get("catalog_cursor"), started_at=started,
                                completed_at=earlier)
            elif earlier:
                self.save_round(store_id, completed_at=earlier)
        for key in ("catalog_scope", "catalog_cursor", "round_started_at"):
            self.put(key, None)

    def rounds(self) -> dict[str, dict[str, Any]]:
        names = ("municipality_code", "cursor", "started_at", "completed_at", "rows")
        return {row[0]: dict(zip(names, row[1:], strict=True)) for row in self.db.execute(
            f"SELECT store_id, {', '.join(names)} FROM store_rounds")}

    def save_round(self, store_id: str, **values: Any) -> None:
        self.db.execute("INSERT OR IGNORE INTO store_rounds(store_id) VALUES(?)", (store_id,))
        for name, value in values.items():
            self.db.execute(f"UPDATE store_rounds SET {name}=? WHERE store_id=?", (value, store_id))

    def close(self) -> None:
        self.db.close()

    def get(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def put(self, key: str, value: str | None) -> None:
        if value is None:
            self.db.execute("DELETE FROM state WHERE key=?", (key,))
        else:
            self.db.execute(
                "INSERT INTO state(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def save_stores(self, stores: Sequence[dict[str, Any]], seen_at: datetime) -> None:
        for store in stores:
            self.db.execute(
                "INSERT INTO stores(store_id, name, city, tier, seen_at, store_json) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(store_id) DO UPDATE SET name=excluded.name, city=excluded.city, "
                "tier=excluded.tier, seen_at=excluded.seen_at, store_json=excluded.store_json",
                (
                    store_key(store),
                    store.get("name"),
                    store.get("city"),
                    store.get("tier"),
                    seen_at.isoformat(),
                    json.dumps(store, ensure_ascii=False, sort_keys=True),
                ),
            )

    def upsert_rows(self, rows: Iterable[dict[str, Any]], fetched_at: datetime) -> int:
        count = 0
        for row in rows:
            key = (f"{row.get('chain')}:{row.get('store_id')}", str(row.get("product_id") or ""))
            if not row.get("chain") or not row.get("store_id") or not key[1]:
                continue
            self.db.execute(
                "INSERT INTO rows(store_id, product_id, category, row_json, changed_at, fetched_at) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(store_id, product_id) DO UPDATE SET "
                "category=excluded.category, row_json=excluded.row_json, "
                "changed_at=excluded.changed_at, fetched_at=excluded.fetched_at",
                (
                    key[0],
                    key[1],
                    row.get("category"),
                    json.dumps(row, ensure_ascii=False, sort_keys=True),
                    row.get("changed_at"),
                    fetched_at.isoformat(),
                ),
            )
            count += 1
        return count

    def drop_rows_not_seen_since(self, store_ids: Sequence[str], since: datetime) -> int:
        marks = ",".join("?" for _ in store_ids)
        cursor = self.db.execute(
            f"DELETE FROM rows WHERE store_id IN ({marks}) AND fetched_at < ?",
            (*store_ids, since.isoformat()),
        )
        return cursor.rowcount

    def products_lacking_meta(self, limit: int) -> list[tuple[str, str, str]]:
        """Food products without package details: (chain, native store id, product id)."""

        found: list[tuple[str, str, str]] = []
        seen: set[tuple[str, str]] = set()
        query = self.db.execute(
            "SELECT r.store_id, r.product_id, r.category FROM rows r "
            "LEFT JOIN meta m ON m.chain = substr(r.store_id, 1, instr(r.store_id, ':') - 1) "
            "AND m.product_id = r.product_id WHERE m.product_id IS NULL "
            "ORDER BY r.product_id, r.store_id"
        )
        for store_id, product_id, category in query:
            chain, native = store_id.split(":", 1)
            if (chain, product_id) in seen or not is_food_category(category):
                continue
            seen.add((chain, product_id))
            found.append((chain, native, product_id))
            if len(found) >= limit:
                break
        return found

    def save_meta(
        self, chain: str, product_id: str, product: dict[str, Any] | None, fetched_at: datetime
    ) -> None:
        self.db.execute(
            "INSERT INTO meta(chain, product_id, product_json, fetched_at) VALUES(?,?,?,?) "
            "ON CONFLICT(chain, product_id) DO UPDATE SET product_json=excluded.product_json, "
            "fetched_at=excluded.fetched_at",
            (
                chain,
                product_id,
                None if product is None else json.dumps(product, ensure_ascii=False, sort_keys=True),
                fetched_at.isoformat(),
            ),
        )

    def commit(self) -> None:
        self.db.commit()

    def counts(self) -> dict[str, Any]:
        per_store = dict(self.db.execute("SELECT store_id, count(*) FROM rows GROUP BY store_id"))
        meta = self.db.execute(
            "SELECT count(*), sum(product_json IS NOT NULL) FROM meta"
        ).fetchone()
        return {
            "rows_per_store": per_store,
            "meta_products": int(meta[0] or 0),
            "meta_with_package": int(meta[1] or 0),
        }


def store_key(store: dict[str, Any]) -> str:
    return f"{store.get('chain')}:{store.get('store_id')}"


Fetch = Callable[..., Awaitable[dict[str, Any]]]

# A finished store older than this goes before stores that have never been read. The 148
# stores of 2026-12-29 take about 25 days with 100,000 rows a day: with 14 days the first
# half would be read again and again, and the rest never.
REFRESH_AFTER = timedelta(days=30)
# A round that returns less than this share of what the store had removes nothing.
MIN_SHARE_TO_REMOVE = 0.5


def next_store(
    selected: dict[str, str], rounds: dict[str, dict[str, Any]], *, first: Sequence[str], now: datetime,
    skip: Iterable[str] = (),
) -> str | None:
    """The store to read next; ``selected`` is store id -> municipality.

    1. ``first``: stores or whole municipalities to finish before anything else.
    2. Finished stores older than ``REFRESH_AFTER``: prices in use come before new ones.
    3. Stores never finished, one already begun before the others, in the given order.
    4. The finished store that is oldest.
    """

    skipped = set(skip)
    order = [s for s in selected if s not in skipped]

    def value(store_id: str, name: str) -> Any:
        return rounds.get(store_id, {}).get(name)

    new = sorted((s for s in order if not value(s, "completed_at")), key=lambda s: value(s, "started_at") is None)
    for wanted in first:
        match = next((s for s in new if wanted in (s, selected[s])), None)
        if match:
            return match
    done = sorted((s for s in order if value(s, "completed_at")), key=lambda s: value(s, "completed_at"))
    if done and now - datetime.fromisoformat(value(done[0], "completed_at")) >= REFRESH_AFTER:
        return done[0]
    return new[0] if new else done[0] if done else None


@dataclass
class StepReport:
    started_at: str
    stores: list[str] = field(default_factory=list)
    quota_rows_per_day: int | None = None
    quota_used_before: int | None = None
    budget_rows: int = 0
    rows_used: int = 0
    offer_rows: int = 0
    offers_skipped: str | None = None
    catalog_rows: int = 0
    catalog_pages: int = 0
    meta_lookups: int = 0
    meta_found: int = 0
    stores_completed: list[str] = field(default_factory=list)
    stores_never_completed: int = 0
    stores_with_too_few_rows: list[str] = field(default_factory=list)
    rows_removed: int = 0
    stopped: str = "budget"
    calls: int = 0

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


async def run_catalog_step(
    store: CatalogStore,
    fetch: Fetch,
    *,
    cities: Sequence[str] = (),
    place: Callable[[list[dict[str, Any]]], dict[str, str]] | None = None,
    first: Sequence[str] = (),
    max_rows: int | None = None,
    reserve_rows: int = 500,
    offers: bool = True,
    offer_days: frozenset[int] | None = None,
    now: Callable[[], datetime] = _now,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> StepReport:
    """Fetch one day's slice. ``fetch(method, path, params=None, json=None)``.

    ``place`` gives each wanted store's municipality, in the order to read them.
    Without it the stores are chosen by the city name Primat gives.
    Without ``max_rows`` the plan's own rows a day are the limit.
    """

    started = now()
    report = StepReport(started_at=started.isoformat())
    calls = 0

    async def call(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        nonlocal calls
        if calls:
            await sleep(SECONDS_BETWEEN_CALLS)  # Primat: 60 calls a minute
        calls += 1
        report.calls = calls
        return await fetch(method, path, **kwargs)

    me = await call("GET", "/me")
    plan = me.get("plan") or {}
    per_day = int(plan.get("rows_per_day") or 0)
    used = int(plan.get("rows_returned_today") or 0)
    report.quota_rows_per_day, report.quota_used_before = per_day, used
    budget = max(0, min(per_day if max_rows is None else max_rows, per_day - used - reserve_rows))
    report.budget_rows = budget
    page_rows = min(PAGE_ROWS, int(plan.get("max_rows_per_call") or PAGE_ROWS))

    listing = await call("GET", "/stores")
    rows = listing if isinstance(listing, list) else listing.get("stores") or listing.get("data") or []
    full = sorted(
        (row for row in rows if isinstance(row, dict) and row.get("chain") == "ica" and row.get("tier") == "full"),
        key=store_key,
    )
    if place is not None:
        chosen = place(full)
    else:
        wanted = {city.casefold() for city in cities}
        chosen = {store_key(row): str(row["city"]) for row in full
                  if str(row.get("city") or "").casefold() in wanted}
    report.stores = list(chosen)
    store.save_stores([row for row in full if store_key(row) in chosen], started)
    for store_id, municipality in chosen.items():
        store.save_round(store_id, municipality_code=municipality)
    store.commit()
    if not chosen:
        report.stopped = "no_full_ica_stores"
        return report

    def remaining() -> int:
        return budget - report.rows_used

    try:
        # 1. Campaigns on the campaign days: they change more often than a
        # round takes.  Expired ones drop by their own end date in the parser.
        today = started.astimezone(_STOCKHOLM).date().isoformat()
        native = ",".join(sorted(report.stores))
        if offers and len(report.stores) > MAX_STORES_PER_CALL:
            report.offers_skipped = "too_many_stores_for_one_call"
        elif offers and offers_due(store, started, offer_days):
            cursor = store.get("offers_cursor")
            if cursor is None:
                store.put("offers_pass_started_at", now().isoformat())
            while remaining() >= page_rows:
                params: dict[str, Any] = {"stores": native, "limit": page_rows, "offers": 1}
                if cursor:
                    params["cursor"] = cursor
                page = await call("GET", "/prices", params=params)
                data = [row for row in page.get("data") or [] if isinstance(row, dict)]
                report.rows_used += len(data)
                report.offer_rows += store.upsert_rows(data, now())
                cursor = page.get("next_cursor") or None
                store.put("offers_cursor", cursor)
                if cursor is None:
                    store.put("offers_day", today)
                    # Rows with an offer that this pass did not return have
                    # lost it; catalog_products drops such stale offers.
                    store.put("offers_pass_completed_from", store.get("offers_pass_started_at"))
                store.commit()
                if cursor is None:
                    break

        # 2. Package details for food first found earlier, then 3. the catalog.
        while remaining() > 0:
            wanted_meta = store.products_lacking_meta(min(BATCH_LOOKUPS, remaining()))
            if wanted_meta:
                answer = await call(
                    "POST",
                    "/batch",
                    json={
                        "lookups": [
                            {"chain": chain, "store_id": native_id, "product_id": product_id}
                            for chain, native_id, product_id in wanted_meta
                        ]
                    },
                )
                found: dict[tuple[str, str], dict[str, Any]] = {}
                returned = 0
                for item in answer.get("data") or []:
                    for product in (item or {}).get("results") or []:
                        returned += 1
                        if isinstance(product, dict) and product.get("product_id"):
                            found.setdefault(
                                (str(product.get("chain")), str(product.get("product_id"))),
                                product,
                            )
                report.rows_used += max(returned, 1)
                fetched = now()
                for chain, _native_id, product_id in wanted_meta:
                    store.save_meta(chain, product_id, found.get((chain, product_id)), fetched)
                report.meta_lookups += len(wanted_meta)
                report.meta_found += sum(
                    (chain, product_id) in found for chain, _native_id, product_id in wanted_meta
                )
                store.commit()
            if remaining() < page_rows:
                break

            store_id = next_store(chosen, store.rounds(), first=first, now=started, skip=report.stores_completed)
            if store_id is None:
                report.stopped = "all_stores_read"
                break
            current = store.rounds()[store_id]
            if current["started_at"] is None:
                current["started_at"] = now().isoformat()
                store.save_round(store_id, started_at=current["started_at"], cursor=None)
            params = {"stores": store_id, "limit": page_rows}
            if current["cursor"]:
                params["cursor"] = current["cursor"]
            page = await call("GET", "/prices", params=params)
            data = [row for row in page.get("data") or [] if isinstance(row, dict)]
            report.rows_used += len(data)
            report.catalog_rows += store.upsert_rows(data, now())
            report.catalog_pages += 1
            cursor = page.get("next_cursor") or None
            store.save_round(store_id, cursor=cursor)
            if cursor is None:
                _finish(store, store_id, current["started_at"], now(), report)
            store.commit()
    except QuotaExhausted:
        report.stopped = "quota_exhausted"
        store.commit()
    rounds = store.rounds()
    report.stores_never_completed = sum(not rounds[s]["completed_at"] for s in chosen)
    return report


def _finish(store: CatalogStore, store_id: str, started_at: str, finished: datetime, report: StepReport) -> None:
    """Close the store's round. Too few rows keep what the store had and count as no round."""

    seen, held = store.db.execute(
        "SELECT sum(fetched_at >= ?), count(*) FROM rows WHERE store_id=?", (started_at, store_id)
    ).fetchone()
    report.stores_completed.append(store_id)
    if not seen or seen < held * MIN_SHARE_TO_REMOVE:
        report.stores_with_too_few_rows.append(store_id)
        store.save_round(store_id, cursor=None, started_at=None)
        return
    report.rows_removed += store.drop_rows_not_seen_since([store_id], datetime.fromisoformat(started_at))
    store.save_round(store_id, cursor=None, started_at=None, completed_at=finished.isoformat(), rows=seen)


def catalog_products(
    store: CatalogStore,
    *,
    store_ids: Sequence[str],
    not_before: datetime,
) -> list[tuple[dict[str, Any], datetime]]:
    """Merged rows ready for the Primat product parser, with their fetch time.

    Only food rows with known package details and fetched at or after
    ``not_before`` are returned.  The comparison price is scaled to this
    store's own price, since package details may come from another store.
    """

    marks = ",".join("?" for _ in store_ids)
    query = store.db.execute(
        f"SELECT r.row_json, r.fetched_at, m.product_json FROM rows r "
        f"JOIN meta m ON m.chain = substr(r.store_id, 1, instr(r.store_id, ':') - 1) "
        f"AND m.product_id = r.product_id "
        f"WHERE r.store_id IN ({marks}) AND m.product_json IS NOT NULL AND r.fetched_at >= ? "
        f"ORDER BY r.store_id, r.product_id",
        (*store_ids, not_before.isoformat()),
    )
    offers_from = store.get("offers_pass_completed_from")
    merged: list[tuple[dict[str, Any], datetime]] = []
    for row_json, fetched_at, product_json in query:
        row = json.loads(row_json)
        if not is_food_category(row.get("category")):
            continue
        if row.get("offer_price") is not None and offers_from and fetched_at < offers_from:
            # The latest complete offer pass no longer listed this campaign.
            for key in _OFFER_FIELDS:
                row[key] = None
        meta = json.loads(product_json)
        merged.append((merge_row(row, meta), datetime.fromisoformat(fetched_at)))
    return merged


_OFFER_FIELDS = ("offer_price", "offer_label", "offer_valid_until")


def catalog_ready(
    store: CatalogStore, *, store_ids: Sequence[str], min_products: int, require_round: bool = True
) -> bool:
    """True once every store has finished a round (unless not required) and has usable food rows."""

    rounds = store.rounds()
    if require_round and not all(rounds.get(s, {}).get("completed_at") for s in store_ids):
        return False
    for store_id in store_ids:
        count = store.db.execute(
            "SELECT count(*) FROM rows r JOIN meta m ON m.chain = "
            "substr(r.store_id, 1, instr(r.store_id, ':') - 1) AND m.product_id = r.product_id "
            "WHERE r.store_id = ? AND m.product_json IS NOT NULL",
            (store_id,),
        ).fetchone()[0]
        if count < min_products:
            return False
    return True


def merge_row(row: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    """A catalog price row with the product's package details added."""

    out = dict(row)
    for key in ("amount", "unit", "package", "sold_by_weight"):
        if meta.get(key) is not None:
            out[key] = meta[key]
    # The catalog's display name carries size and brand ("Kycklingfilé Fryst
    # 1kg Kronfågel"). The parser reads the size there as package evidence;
    # recipe matching reads the plain shelf name the lookup has, as the
    # searches and other chains give ("Kycklingfilé Fryst").
    if isinstance(meta.get("name"), str) and meta["name"].strip():
        out["shelf_name"] = meta["name"].strip()
    if out.get("brand") is None and meta.get("brand") is not None:
        out["brand"] = meta["brand"]
    prices = meta.get("prices") if isinstance(meta.get("prices"), dict) else {}
    comparison = prices.get("comparison") if isinstance(prices.get("comparison"), dict) else {}
    try:
        ratio = float(comparison["price"]) / float(prices["regular"])
        own = float(row["price"])
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        ratio = own = None  # type: ignore[assignment]
    if ratio and own and comparison.get("unit"):
        out["comparison"] = {"price": round(own * ratio, 2), "unit": comparison["unit"]}
    return out


__all__ = [
    "FOOD_CATEGORIES",
    "CatalogStore",
    "QuotaExhausted",
    "StepReport",
    "catalog_products",
    "catalog_ready",
    "default_catalog_path",
    "is_food_category",
    "merge_row",
    "next_store",
    "offers_due",
    "parse_offer_days",
    "run_catalog_step",
]
