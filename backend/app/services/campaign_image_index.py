"""Find each campaign item's picture in the retailers' own saved pages.

Run as its own low-priority process (campaign_images.py starts it), because it
reads several hundred saved pages. It only reads what Smako has already
collected: no network, no change to any source data. Input on stdin:
{"database", "raw_root", "grocery_root", "snapshots", "items": [{"id", "keys"}]};
output on stdout: {product_id: picture address}.

Identity is exact: a retailer's article number, an offer number or a barcode.
A name never gives an item a picture.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

RECENT_DAYS = 9
_BARCODE = re.compile(r"/(\d{14})_[A-Z]\d")
_FOLDERS = ("hemkop-municipal", "lidl-municipal", "citygross-municipal", "ica-structured")


def _load(path):
    try:
        raw = Path(path).read_bytes()
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        return json.loads(raw)
    except (OSError, ValueError, EOFError):
        return None


def _rows(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def pictures(page):
    """(key, address) for every item of one saved page, whatever the retailer."""
    if not isinstance(page, dict):
        return
    for row in _rows(page.get("results")):
        image = row.get("image")
        if row.get("code") and isinstance(image, dict) and image.get("url"):
            yield f"axfood:{row['code']}", image["url"]
            # Axfood's picture names start with the barcode.
            if barcode := _BARCODE.search(str(image["url"])):
                yield f"gtin:{barcode[1].lstrip('0')}", image["url"]
    for row in _rows(page.get("items")):
        data = ((row.get("gridbox") or {}).get("data") or {}) if isinstance(row.get("gridbox"), dict) else {}
        if data.get("image") and row.get("code"):
            yield f"lidl:{row['code']}", data["image"]
        if row.get("uniformResourceIdentifier") and row.get("gtin"):
            yield f"citygross:{str(row['gtin']).lstrip('0')}", row["uniformResourceIdentifier"]
    offers = page.get("offers")
    for row in _rows(offers.get("weeklyOffers")) if isinstance(offers, dict) else ():
        eans = [str(e.get("id") if isinstance(e, dict) else e) for e in row.get("eans") or ()]
        ean = next((e for e in eans if e.isdigit() and 8 <= len(e) <= 14), None)
        if row.get("id") and ean:
            yield f"ica:{row['id']}", ica_picture(ean)


def ica_picture(ean):
    return f"https://assets.icanet.se/t_product_large_v1,f_auto/{ean}.jpg"


def build(request):
    items = {row["id"]: list(row["keys"]) for row in request["items"]}
    files = []
    database = request.get("database")
    if database and Path(database).is_file():
        connection = sqlite3.connect(f"file:{Path(database).as_posix()}?mode=ro", uri=True, timeout=30)
        try:
            ids = list(items)
            for start in range(0, len(ids), 500):
                part = ids[start:start + 500]
                for identity, chain, article in connection.execute(
                        f"SELECT id, chain, external_product_id FROM products WHERE id IN ({','.join('?' * len(part))})", part):
                    if article and chain in {"willys", "hemkop"}:
                        items[identity].append(f"axfood:{article}")
            for snapshot in request["snapshots"]:
                files += [Path(request["raw_root"]) / row[0] for row in connection.execute(
                    "SELECT payload_location FROM raw_snapshots WHERE catalog_snapshot_id = ? "
                    "AND chain IN ('willys', 'hemkop', 'citygross')", (snapshot,))]
        finally:
            connection.close()
    wanted = {key for keys in items.values() for key in keys}
    oldest, recent = time.time() - RECENT_DAYS * 86400, []
    for folder in _FOLDERS:
        for directory, _, names in os.walk(Path(request["grocery_root"]) / folder):
            if "raw" not in directory:
                continue
            for name in names:
                path = Path(directory) / name
                if name.endswith((".json", ".json.gz")) and path.stat().st_mtime >= oldest:
                    recent.append((path.stat().st_mtime, str(path)))
    found = {}
    # The newest page wins.
    for path in [*files, *(p for _, p in sorted(recent))]:
        for key, address in pictures(_load(path)):
            if key in wanted and isinstance(address, str):
                found[key] = address.replace("http://", "https://", 1) if address.startswith("http://") else address
    return {identity: address for identity, keys in items.items()
            if (address := next((found[k] for k in keys if k in found), None))}


if __name__ == "__main__":
    if hasattr(os, "nice"):
        os.nice(10)
    sys.stdout.reconfigure(encoding="utf-8")
    json.dump(build(json.loads(sys.stdin.buffer.read().decode("utf-8"))), sys.stdout)
