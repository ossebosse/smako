"""Write the closed Primat cache with one shop's products in memory at a time.

A municipality's full ICA ranges are about 2 kB a row, near 1 GB for Stockholm.
Finished shops wait as compressed text until the oldest price is known, since
the file's first field carries its time.
"""

from __future__ import annotations

import json
import zlib
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from app.models import Product, Store
from app.services.primat_phase_c_export import FrozenExternalCacheBundle, _assert_sanitized

from grocery_data.app.services.closed_provider_cache import load_closed_provider_cache
from grocery_data.app.services.durable_files import atomic_write_chunks

_PIECE = 256 * 1024
SCHEMA_VERSION = FrozenExternalCacheBundle.model_fields["schema_version"].default


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class PackedStore:
    """One shop and its products, added in product-id order."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.products = 0
        self.raw_bytes = 0
        self._last: str | None = None
        self._packer = zlib.compressobj(6)
        self._pieces: list[bytes] = []
        self._finished = False

    def add(self, product: Product) -> None:
        if product.store_id != self.store.store_id:
            raise ValueError("Primat cache product falls outside its store")
        if self._last is not None and product.product_id <= self._last:
            raise ValueError("Primat cache contains duplicate or unsorted products")
        payload = product.model_dump(mode="json", by_alias=True)
        _assert_sanitized(payload, path="$.products")
        text = ((",\n" if self.products else "") + _json(payload)).encode()
        self._last = product.product_id
        self.products += 1
        self.raw_bytes += len(text)
        self._keep(self._packer.compress(text))

    def _keep(self, piece: bytes) -> None:
        if piece:
            self._pieces.append(piece)

    def text(self) -> Iterator[bytes]:
        if not self._finished:
            self._keep(self._packer.flush())
            self._finished = True
        unpacker = zlib.decompressobj()
        for piece in self._pieces:
            while piece:  # Bounded: a small piece may hold a lot of text.
                yield unpacker.decompress(piece, _PIECE)
                piece = unpacker.unconsumed_tail
        yield unpacker.flush()


def pack_bundle(bundle: FrozenExternalCacheBundle) -> PackedStore:
    """The one shop of a validated single-shop bundle."""

    [store] = bundle.stores
    packed = PackedStore(store)
    for product in bundle.products:
        packed.add(product)
    return packed


def write_closed_stores(
    path: Path, *, postal_code: str, stores: Sequence[PackedStore]
) -> dict[str, Any]:
    """Write the shops atomically and read the finished file back as a check."""

    ordered = sorted(stores, key=lambda row: row.store.store_id)
    if len({row.store.store_id for row in ordered}) != len(ordered):
        raise ValueError("Primat cache contains duplicate stores")
    if not ordered or any(not row.products for row in ordered):
        raise ValueError("Primat cache has no products for one store")
    # The envelope is validated by the same model as before, without its rows.
    envelope = FrozenExternalCacheBundle(
        postal_code=postal_code,
        captured_at=min(row.store.source_provenance.source_observed_at for row in ordered),
        stores=tuple(row.store for row in ordered),
        products=(),
    ).model_dump(mode="json", by_alias=True)
    _assert_sanitized(envelope)
    products = sum(row.products for row in ordered)

    def chunks() -> Iterator[bytes]:
        yield (f'{{"captured_at":{_json(envelope["captured_at"])},'
               f'"postal_code":{_json(envelope["postal_code"])},"products":[\n').encode()
        for index, row in enumerate(ordered):
            if index:
                yield b",\n"
            yield from row.text()
        yield (f'\n],"schema_version":{_json(envelope["schema_version"])},'
               f'"stores":{_json(envelope["stores"])}}}\n').encode()

    def check(candidate: Path) -> None:
        document, _size, _path = load_closed_provider_cache(candidate)
        if (document.product_count, len(document.stores)) != (products, len(ordered)):
            raise ValueError("written Primat cache lacks rows")

    size, digest = atomic_write_chunks(
        path,
        chunks(),
        expected_bytes=sum(row.raw_bytes for row in ordered),
        reserve_bytes=64 * 1024 * 1024,
        validator=check,
    )
    return {"bytes": size, "sha256": digest, "stores": len(ordered), "products": products,
            "schema_version": envelope["schema_version"]}


__all__ = ["PackedStore", "pack_bundle", "write_closed_stores"]
