"""Ordinary prices an ICA shop showed beside its campaigns, as stored in the offers database.

Used by the price build (``app.providers.ica_ordinary_prices``, owner decision
2026-12-17) and by the nightly copy of that database (``ica_offer_copy``), which
must keep exactly the rows the build can use.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

# Checked 2026-12-17 against the two collected ICA catalogues: prices from ended
# campaigns were still right for most packaged goods two months later, while
# nearly every large miss was fresh fruit or vegetables.
MAX_AGE = timedelta(days=60)
MAX_AGE_FRESH = timedelta(days=14)
FRESH_CATEGORY = "Frukt & Grönt"
PARSERS = ("ica-parser-v7", "ica-parser-v8", "ica-parser-v9")


def _observed(value) -> datetime:
    result = datetime.fromisoformat(str(value))
    return result if result.tzinfo else result.replace(tzinfo=UTC)


def shown_prices(db: sqlite3.Connection, accounts=None, *, now: datetime) -> Iterator[dict]:
    """Every usable row, oldest first: promoted observations of one barcode in a fixed package.

    ``accounts`` limits the shops (all without it). Whether a row is still young
    enough at ``now`` is ``young_enough``; only the oldest limit is applied here.
    """
    marks = lambda values: ",".join("?" for _ in values)
    accounts = None if accounts is None else sorted(accounts)
    shops = "" if accounts is None else f"AND p.store_external_id IN ({marks(accounts)})"
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    rows = cursor.execute(f"""
        SELECT p.id, p.store_external_id, p.gtin, p.name, p.brand, p.category_path, p.canonical_food,
               p.product_role, p.product_form, p.semantic_confidence, p.sale_model, p.quantity_confidence,
               p.package_quantity, p.package_unit, p.usable_quantity, p.usable_unit, p.sale_unit,
               p.observed_at, p.catalog_snapshot_id, sp.source_fields
        FROM products p JOIN source_products sp ON sp.id=p.source_product_id
        JOIN catalog_snapshots cs ON cs.id=p.catalog_snapshot_id
        WHERE cs.state='promoted' AND cs.chain='ica' AND cs.coverage='offers_only'
          AND cs.parser_version IN ({marks(PARSERS)}) AND cs.scope_key LIKE '%:offer-rows'
          {shops} AND p.gtin IS NOT NULL
          AND p.sale_model='fixed_package' AND p.quantity_confidence='exact'
          AND substr(p.observed_at, 1, 10) >= ?
        ORDER BY p.observed_at, p.id""",
        (*PARSERS, *(accounts or ()), (now - MAX_AGE).date().isoformat()))
    for raw in rows:
        fields = json.loads(raw["source_fields"] or "{}")
        evidence, terms = fields.get("price_evidence") or {}, fields.get("purchase_terms") or {}
        if (fields.get("variant_count") != 1 or fields.get("verified_store_scope") is not True
                or evidence.get("reference_label") != "stores.regularPrice"
                or terms.get("critical_blockers") or terms.get("identity_scope") not in {None, "product"}
                or terms.get("deposit_status") not in {None, "not_applicable"}):
            continue
        try:
            price, observed = float(evidence.get("reference_regular") or 0), _observed(raw["observed_at"])
        except ValueError:
            continue
        if not 0 < price < 100_000:
            continue
        row = dict(raw)
        row.pop("source_fields")
        yield {**row, "category_path": json.loads(raw["category_path"] or "[]"),
               "regular_price": price, "observed_at": observed}


def is_fresh(row: dict) -> bool:
    return FRESH_CATEGORY in row["category_path"]


def young_enough(row: dict, *, now: datetime) -> bool:
    limit = MAX_AGE_FRESH if is_fresh(row) else MAX_AGE
    return now - limit <= row["observed_at"] <= now + timedelta(hours=1)


def rows_still_needed(db: sqlite3.Connection, *, now: datetime) -> set[str]:
    """Products to keep so that every later build finds the same prices as with the whole history.

    The build takes the newest row per shop and barcode that is young enough.
    Fresh food expires earlier, so the newest row of each kind is kept. A row
    that is too old now stays too old.
    """
    newest = {}
    for row in shown_prices(db, now=now):
        if young_enough(row, now=now):
            newest[row["store_external_id"], row["gtin"], is_fresh(row)] = row["id"]
    return set(newest.values())
