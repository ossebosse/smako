"""Ordinary prices a Hemköp shop showed beside its campaigns (owner decision 2026-12-29).

Hemköp's campaign page states the shop's own ordinary price for the article it
shows. Compared 2026-12-29 with the 40 shops whose whole range is collected:
the same article had exactly the same shelf price in 98 % of 1,815 cases.

The prices live in a table of the municipality's own offers database, which
every collection copies from the previous one. They have no last day: a price
stays until the same shop shows another one. The campaign's name is often only
a group ("Läsk") or a short form ("Avokado" for frozen cubes), so what the
article is comes from Hemköp's own range, by the exact article number.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

TABLE = """CREATE TABLE IF NOT EXISTS shown_ordinary_prices (
    store_external_id TEXT NOT NULL, article TEXT NOT NULL, price TEXT NOT NULL,
    observed_at TEXT NOT NULL, seen_in TEXT NOT NULL, source_sha256 TEXT NOT NULL,
    facts TEXT, PRIMARY KEY (store_external_id, article))"""
FACTS = ("name", "brand", "category_path", "canonical_food", "product_role", "product_form",
         "semantic_confidence", "sale_model", "quantity_confidence", "package_quantity", "package_unit",
         "usable_quantity", "usable_unit", "sale_unit")
AMOUNT = re.compile(r"(\d{1,3}(?:[ \u00a0]\d{3})*|\d+)(?:,(\d{1,2}))?")


def _amount(text) -> Decimal | None:
    found = AMOUNT.fullmatch(str(text or "").replace("kr", "").strip(" \u00a0"))
    return Decimal(f"{re.sub(r'[^0-9]', '', found[1])}.{found[2] or 0}") if found else None


def shown_price(row: dict) -> tuple[str, Decimal] | None:
    """The article a campaign row shows and its ordinary price, when the row itself is clear about both."""
    promotions = row.get("potentialPromotions") or []
    if len(promotions) != 1 or row.get("priceUnit") != "kr/st" or (row.get("productBasketType") or {}).get("code") != "ST":
        return None
    article, count = promotions[0].get("mainProductCode"), promotions[0].get("qualifyingCount")
    price, campaign = _amount(row.get("priceNoUnit")), promotions[0].get("price")
    if (not article or article not in (promotions[0].get("productCodes") or ()) or price is None
            or price != _amount(row.get("price")) or not 0 < price < 100_000
            or not isinstance(campaign, int | float) or not isinstance(count, int) or count < 1
            or Decimal(str(campaign)) > price * count):  # A campaign above the ordinary price: one is misread.
        return None
    return article, price


def _utc(value) -> str:
    seen = datetime.fromisoformat(str(value))
    return (seen if seen.tzinfo else seen.replace(tzinfo=UTC)).astimezone(UTC).isoformat()


def _in_the_range(catalogue: Path, articles) -> dict[str, str]:
    """What Hemköp's collected ranges say each article is, by exact article number."""
    facts, marks = {}, ",".join("?" * len(articles))
    with closing(sqlite3.connect(Path(catalogue).resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
        ranges = db.execute("SELECT id FROM catalog_snapshots WHERE chain='hemkop' AND is_active=1 AND state='promoted' "
                            "AND coverage<>'offers_only' ORDER BY created_at").fetchall()
        for (snapshot,) in ranges:
            for article, *found in db.execute(
                    f"SELECT sp.external_product_id, {', '.join('p.' + name for name in FACTS)} FROM source_products sp "
                    "JOIN products p ON p.source_product_id=sp.id "
                    f"WHERE sp.catalog_snapshot_id=? AND sp.external_product_id IN ({marks})", (snapshot, *articles)):
                values = dict(zip(FACTS, found, strict=True))
                values["category_path"] = json.loads(values["category_path"] or "[]")
                facts[article] = json.dumps(values, ensure_ascii=False, sort_keys=True)
    return facts


def remember(database: Path, catalogue: Path) -> dict:
    """Add the prices of every approved collection still in ``database``; an older one never replaces a newer."""
    with closing(sqlite3.connect(database, timeout=30)) as db, db:
        db.execute(TABLE)
        for shop, payload, seen, snapshot, fields in db.execute("""
                SELECT sp.store_external_id, p.source_payload, sp.fetched_at, p.catalog_snapshot_id, sp.source_fields
                FROM promotions p JOIN source_products sp ON sp.id=p.source_product_id
                JOIN catalog_snapshots cs ON cs.id=p.catalog_snapshot_id
                WHERE cs.state='promoted' AND cs.chain='hemkop' AND cs.coverage='offers_only'
                  AND cs.scope_key LIKE '%:offer-rows'""").fetchall():
            found, fields = shown_price(json.loads(payload).get("source_row") or {}), json.loads(fields)
            if not found or fields.get("verified_store_scope") is not True or not fields.get("source_sha256"):
                continue
            db.execute("""INSERT INTO shown_ordinary_prices VALUES (?, ?, ?, ?, ?, ?, NULL)
                ON CONFLICT DO UPDATE SET price=excluded.price, observed_at=excluded.observed_at,
                    seen_in=excluded.seen_in, source_sha256=excluded.source_sha256
                WHERE excluded.observed_at > shown_ordinary_prices.observed_at""",
                (shop, found[0], str(found[1]), _utc(seen), snapshot, fields["source_sha256"]))
        articles = [row[0] for row in db.execute("SELECT DISTINCT article FROM shown_ordinary_prices")]
        # An article that has left the range keeps what was known about it.
        known = _in_the_range(catalogue, articles) if articles else {}
        db.executemany("UPDATE shown_ordinary_prices SET facts=? WHERE article=?", ((v, k) for k, v in known.items()))
        prices, unknown = db.execute("SELECT count(*), count(*)-count(facts) FROM shown_ordinary_prices").fetchone()
    return {"status": "saved", "prices": prices, "articles": len(articles), "of_unknown_articles": unknown}


def remembered(database: Path, shops) -> dict[str, list[dict]]:
    """Each shop's prices of articles Smako knows, for one fixed package of exact size."""
    result: dict[str, list[dict]] = {}
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='shown_ordinary_prices'").fetchone():
            return {}  # Collected before 2026-12-29.
        rows = db.execute("SELECT store_external_id, article, price, observed_at, seen_in, source_sha256, facts "
                          "FROM shown_ordinary_prices WHERE facts IS NOT NULL ORDER BY 1, 2").fetchall()
    for shop, article, price, seen, snapshot, sha, facts in rows:
        facts = json.loads(facts)
        if shop in shops and facts["sale_model"] == "fixed_package" and facts["quantity_confidence"] == "exact":
            result.setdefault(shop, []).append({
                **facts, "id": f"hemkop:{shop}:{article}", "article": article, "source_sha256": sha,
                "regular_price": float(price), "observed_at": datetime.fromisoformat(seen), "catalog_snapshot_id": snapshot})
    return result
