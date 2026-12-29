"""Find each campaign item's picture in the retailers' own saved pages.

Run as its own low-priority process (campaign_images.py starts it), because it
reads many saved pages. It only reads what Smako has already
collected: no network, no change to any source data. Input on stdin:
{"database", "raw_root", "grocery_root", "known", "snapshots", "items": [{"id", "keys"}]};
"known" is a file where a run leaves what it has read to the next one. Output on stdout: {product_id: picture address}.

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
KNOWN_DAYS = 120  # Shops keep their campaign items' pictures at the same address.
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


def _known(path):
    """Every picture address seen so far, and which pages and snapshots it came from."""
    data = _load(path) if path else None
    if not isinstance(data, dict) or data.get("version") != 1:
        return {"version": 1, "pages": [], "snapshots": [], "found": {}}
    return data


def _keep(path, known):
    temporary = Path(f"{path}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(known), encoding="utf-8")
    temporary.replace(path)


def build(request):
    """Only pages that no earlier run has read are read.

    Every municipality's pages lie in the same folders: with 34 of them each price list read
    16 000 pages, 5 GB, for more than a minute (2026-12-29).
    """
    items = {row["id"]: list(row["keys"]) for row in request["items"]}
    known, catalogs = _known(request.get("known")), {}
    found, unread = known["found"], set(request["snapshots"]) - set(known["snapshots"])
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
            if unread:
                for snapshot, place in connection.execute(
                        "SELECT catalog_snapshot_id, payload_location FROM raw_snapshots "
                        "WHERE chain IN ('willys', 'hemkop', 'citygross')"):
                    if snapshot in unread:
                        catalogs.setdefault(snapshot, []).append(Path(request["raw_root"]) / place)
        finally:
            connection.close()
    now = time.time()

    def read(path, written):
        """Take a page's addresses; the newest page that has an item wins."""
        page = _load(path)
        for key, address in pictures(page):
            if isinstance(address, str) and written >= found.get(key, ("", 0))[1]:
                found[key] = (address.replace("http://", "https://", 1) if address.startswith("http://") else address,
                              round(written))
        return page is not None

    for snapshot, places in catalogs.items():
        # A snapshot whose pages cannot be read yet is tried again.
        loaded = [read(place, place.stat().st_mtime) for place in places if place.is_file()]
        if any(loaded):
            known["snapshots"].append(snapshot)
    before, pages = set(known["pages"]), []
    for folder in _FOLDERS:
        for directory, _, names in os.walk(Path(request["grocery_root"]) / folder):
            if "raw" not in directory:
                continue
            for name in names:
                path = Path(directory) / name
                if not name.endswith((".json", ".json.gz")) or (written := path.stat().st_mtime) < now - RECENT_DAYS * 86400:
                    continue
                if str(path) in before or read(path, written):
                    pages.append(str(path))
    if request.get("known"):
        known["pages"] = pages
        known["found"] = {key: row for key, row in found.items() if row[1] >= now - KNOWN_DAYS * 86400}
        _keep(request["known"], known)
    return {identity: address for identity, keys in items.items()
            if (address := next((found[k][0] for k in keys if k in found), None))}


if __name__ == "__main__":
    if hasattr(os, "nice"):
        os.nice(10)
    sys.stdout.reconfigure(encoding="utf-8")
    json.dump(build(json.loads(sys.stdin.buffer.read().decode("utf-8"))), sys.stdout)
