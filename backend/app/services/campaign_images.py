"""Pictures of campaign items for the store map.

The address always comes from the retailer's own saved data
(campaign_image_index.py), never from the browser. Smako fetches the picture
once, keeps a copy and serves it itself, so a visitor's browser never contacts
a retailer. Owner decision 2026-12-15: use the pictures for now; they can be
switched off with SMAKO_CAMPAIGN_IMAGES=0, and the map then shows plain icons.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import subprocess
import sys
import threading
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

HOSTS = frozenset({
    "assets.axfood.se", "assets.icanet.se", "www.lidl.se", "images-pagen.fmcgproducts.dk",
    "dabas.blob.core.windows.net", "images.arla.com", "powered-by.qbank.se",
    "gdsnprodwebstorage.blob.core.windows.net", "asset.productmarketingcloud.com",
})
TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/avif": "avif", "image/gif": "gif"}
MAX_BYTES = 2_500_000
MAX_FILES = 6000
MAX_PARALLEL = 6
BUILD_SECONDS = 600
# With room for six price lists, 34 municipalities pushed each other out: one visit to the map
# of every shop built 28 indexes at once, and the next visit built them again (2026-12-29).
MAX_INDEXES = 80  # In memory, half a megabyte each; the least used goes first.
MAX_STORED_INDEXES = 200
# A generic browser-like request; nothing about Smako or the visitor is sent.
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; image-cache/1.0)", "Accept": "image/avif,image/webp,image/*;q=0.8"}

_lock = threading.Lock()
_indexes: OrderedDict[str, dict[str, str]] = OrderedDict()
_building: set[str] = set()
_builds = threading.Semaphore(1)  # They leave what they have read to each other.
_gate: asyncio.Semaphore | None = None


def enabled():
    return os.getenv("SMAKO_CAMPAIGN_IMAGES", "1") != "0"


def cache_root():
    from app.services.price_universe_snapshot import snapshot_root

    root = snapshot_root()
    return root / "campaign-images" if root is not None else None


def keys_for(product):
    """Exact identities this item may be listed under in its retailer's pages."""
    chain, keys = str(product.chain or "").casefold(), []
    for offer in product.offers:
        evidence = offer.campaign_evidence
        offer_id = str(evidence.offer_id) if evidence and evidence.offer_id else ""
        if chain in {"hemkop", "willys"}:
            article = offer_id.rpartition(":")[2]
            if article and article != "group":
                keys.append(f"axfood:{article}")
            terms = offer.purchase_terms
            keys += [f"axfood:{v}" for v in (terms.eligible_variant_ids if terms else ())]
        elif chain in {"lidl", "ica"} and offer_id:
            keys.append(f"{chain}:{offer_id}")
    if chain == "citygross" and product.gtin:
        keys += [f"citygross:{product.gtin.lstrip('0')}", f"gtin:{product.gtin.lstrip('0')}"]
    return list(dict.fromkeys(keys))


def address_for(universe_id, product):
    with _lock:
        index = _indexes.get(universe_id)
        if index is not None:
            _indexes.move_to_end(universe_id)
            found = index.get(product.product_id)
        else:  # The list is new: the same item in the lists before it.
            found = next((i[product.product_id] for i in reversed(_indexes.values()) if product.product_id in i), None)
    if not (found and allowed(found)) and product.gtin:
        # ICA names its pictures by barcode, so this is the same item.
        from app.services.campaign_image_index import ica_picture

        found = ica_picture(product.gtin)
    return found if found and allowed(found) else None


def allowed(address):
    parts = urlsplit(address)
    return parts.scheme == "https" and parts.hostname in HOSTS and parts.port is None and not parts.username


def prepare(universe_id, products):
    """Build the index for one price universe in the background, once.

    ``products`` gives the products; it is only called when the index is missing.
    """
    root = cache_root()
    if not enabled() or root is None:
        return
    with _lock:
        if universe_id in _indexes:
            _indexes.move_to_end(universe_id)
            return
        if universe_id in _building:
            return
        _building.add(universe_id)
    threading.Thread(target=_build, args=(universe_id, products, root), name="smako-campaign-images",
                     daemon=True).start()


def _database_path():
    address = os.getenv("GROCERY_DATABASE_URL", "")
    return address.split("///", 1)[1].split("?")[0] if address.startswith("sqlite") and "///" in address else ""


def _build(universe_id, wanted, root):
    try:
        path = root / f"index-{hashlib.sha256(universe_id.encode()).hexdigest()[:32]}.json"
        if path.is_file():
            index = json.loads(path.read_text(encoding="utf-8"))
        else:
            database = _database_path()
            if not database:
                return
            with _builds:
                root.mkdir(parents=True, exist_ok=True)
                index = _find(tuple(wanted()), database, root / "known.json")
            _write(path, json.dumps(index).encode())
            _prune(root)
        with _lock:
            _indexes[universe_id] = index
            while len(_indexes) > MAX_INDEXES:
                _indexes.popitem(last=False)
        logger.info("campaign_images_ready pictures=%s", len(index))
    except Exception as exc:  # noqa: BLE001 -- pictures are optional; the map shows icons.
        logger.warning("campaign_images_failed error_type=%s", type(exc).__name__)
    finally:
        with _lock:
            _building.discard(universe_id)


def _find(products, database, known):
    """{product_id: picture address}, looked up in a process of its own."""
    request = {
        "database": database, "raw_root": os.getenv("GROCERY_RAW_SNAPSHOT_ROOT", ""),
        "grocery_root": str(Path(database).parent), "known": str(known),
        "snapshots": sorted({p.source_provenance.source_snapshot_id for p in products if p.source_provenance
                             and p.source_provenance.source_channel == "catalog"}),
        "items": [{"id": p.product_id, "keys": keys_for(p)} for p in products],
    }
    done = subprocess.run([sys.executable, str(Path(__file__).with_name("campaign_image_index.py"))],
                          input=json.dumps(request).encode(), capture_output=True,
                          timeout=BUILD_SECONDS, check=True)
    return json.loads(done.stdout)


def _prune(root):
    """Keep the newest indexes. Another index may be written or removed meanwhile."""
    ages = []
    for path in root.glob("index-*.json"):
        with contextlib.suppress(OSError):
            ages.append((path.stat().st_mtime, path))
    for _age, old in sorted(ages, reverse=True)[MAX_STORED_INDEXES:]:
        old.unlink(missing_ok=True)


def _write(path, content):
    temporary = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    temporary.write_bytes(content)
    temporary.replace(path)


def stored(address):
    root = cache_root()
    if root is None:
        return None
    name = hashlib.sha256(address.encode()).hexdigest()
    return next((p for p in (root / f"{name}.{kind}" for kind in TYPES.values()) if p.is_file()), None)


def _picture_type(content):
    if content[:3] == b"\xff\xd8\xff":
        return "jpg"
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "webp"
    if content[4:12] in {b"ftypavif", b"ftypavis"}:
        return "avif"
    return "gif" if content[:4] == b"GIF8" else None


async def fetch(address, *, transport=None):
    """The stored copy, fetched now if it is missing. None when there is no picture."""
    import httpx

    global _gate
    if not enabled() or not allowed(address) or (root := cache_root()) is None:
        return None
    if found := stored(address):
        return found
    if _gate is None:
        _gate = asyncio.Semaphore(MAX_PARALLEL)
    async with _gate:
        if found := stored(address):
            return found
        content = bytearray()
        try:
            async with httpx.AsyncClient(timeout=8, follow_redirects=False, transport=transport, headers=HEADERS) as client, \
                    client.stream("GET", address) as response:
                if response.status_code != 200:
                    return None
                async for chunk in response.aiter_bytes():
                    content += chunk
                    if len(content) > MAX_BYTES:
                        return None
        except httpx.HTTPError:
            return None
    kind = _picture_type(bytes(content))
    if kind is None:
        return None
    path = root / f"{hashlib.sha256(address.encode()).hexdigest()}.{kind}"

    def keep():
        root.mkdir(parents=True, exist_ok=True)
        files = [p for p in root.iterdir() if p.suffix[1:] in TYPES.values()]
        if len(files) >= MAX_FILES:
            for old in sorted(files, key=lambda p: p.stat().st_mtime)[:MAX_FILES // 10]:
                old.unlink(missing_ok=True)
        _write(path, bytes(content))

    try:
        await asyncio.to_thread(keep)
    except OSError:
        return None
    return path
