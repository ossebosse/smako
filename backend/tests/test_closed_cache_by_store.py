"""The ICA file is written a shop at a time and says what the whole bundle said."""
from __future__ import annotations

import json
import tracemalloc
from pathlib import Path

import pytest
from app.services import production_primat_refresh as refresh
from app.services.closed_cache_by_store import PackedStore, write_closed_stores
from app.services.primat_phase_c_export import FrozenExternalCacheBundle
from tests.test_production_primat_refresh import _product, _resolution


def _rows(store, count: int):
    return [_product(store).model_copy(update={"product_id": f"p{n:05}", "name": f"Mjölk {n}"})
            for n in range(count)]


def _packed(store, products):
    packed = PackedStore(store)
    for product in products:
        packed.add(product)
    return packed


def test_the_file_holds_the_same_document_as_the_whole_bundle(tmp_path: Path) -> None:
    resolution = _resolution()
    stores = sorted(resolution.stores, key=lambda store: store.store_id)
    rows = {store.store_id: _rows(store, 3) for store in stores}
    whole = FrozenExternalCacheBundle(
        postal_code="22350",
        captured_at=min(s.source_provenance.source_observed_at for s in stores),
        stores=tuple(stores),
        products=tuple(row for store in stores for row in rows[store.store_id]),
    )
    path = tmp_path / "ica.json"
    # The order the shops are given in does not matter.
    written = write_closed_stores(path, postal_code="22350", stores=[
        _packed(store, rows[store.store_id]) for store in reversed(stores)])
    assert json.loads(path.read_bytes()) == whole.model_dump(mode="json", by_alias=True)
    assert (written["products"], written["bytes"]) == (len(whole.products), path.stat().st_size)


def test_a_wrong_shop_never_replaces_the_file(tmp_path: Path) -> None:
    store, other = _resolution().stores[:2]
    path = tmp_path / "ica.json"
    path.write_text("förra", encoding="utf-8")
    first, second = _rows(store, 2)
    with pytest.raises(ValueError, match="duplicate or unsorted"):
        _packed(store, [first, first])
    with pytest.raises(ValueError, match="duplicate or unsorted"):
        _packed(store, [second, first])
    with pytest.raises(ValueError, match="outside its store"):
        _packed(other, [first])
    for stores in ([], [PackedStore(store)], [_packed(store, [first]), _packed(store, [first])]):
        with pytest.raises(ValueError, match="Primat cache"):
            write_closed_stores(path, postal_code="22350", stores=stores)
    assert path.read_text(encoding="utf-8") == "förra"
    assert [row.name for row in tmp_path.iterdir()] == ["ica.json"]


def test_a_finished_shop_takes_little_memory(tmp_path: Path) -> None:
    store = _resolution().stores[0]
    template = _product(store)
    packed = PackedStore(store)
    tracemalloc.start()
    try:
        for n in range(6000):
            packed.add(template.model_copy(update={"product_id": f"p{n:05}"}))
        written = write_closed_stores(tmp_path / "ica.json", postal_code="22350", stores=[packed])
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert written["bytes"] > 7_000_000
    assert peak < 3_000_000  # mostly the 1 MB blocks the file is hashed in


def test_lookups_follow_the_number_of_shops_within_a_bound() -> None:
    assert [refresh._extra_resolve_limit(n) for n in (1, 4, 24, 200)] == [3, 4, 24, 40]
