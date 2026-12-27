"""The licensed ICA file is checked a product at a time (Stockholm: about 1 GB)."""
from __future__ import annotations

import json
import tracemalloc
from pathlib import Path

import pytest

from grocery_data.app.services.closed_provider_cache import load_closed_provider_cache


def _payload(count: int = 3) -> dict:
    return {
        "captured_at": "2026-12-20T04:00:00+00:00",
        "postal_code": "11122",
        "products": [
            {"product_id": f"p{n}", "name": f"Mjölk {n}", "note": "x" * 400,
             "source_provenance": {"source_snapshot_id": f"s{n % 2}"}} for n in range(count)],
        "schema_version": "lund-frozen-external-v1",
        "stores": [{"store_id": "ica:1"}],
    }


def _write(path: Path, payload: object) -> Path:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def test_every_row_passes_once_and_is_counted(tmp_path: Path) -> None:
    payload, rows = _payload(), []
    document, size, _ = load_closed_provider_cache(
        _write(tmp_path / "a.json", payload), on_product=rows.append)
    assert rows == payload["products"]
    assert (document.product_count, document.product_snapshot_ids) == (3, ("s0", "s1"))
    assert size == (tmp_path / "a.json").stat().st_size


@pytest.mark.parametrize("change", [
    lambda p: p.update(products=[]),
    lambda p: p.update(products={"a": 1}),
    lambda p: p.update(products=None),
    lambda p: p.pop("products"),
    lambda p: p["products"].append("text"),
    lambda p: p.update(product_count=3),
    lambda p: p.update(stores=[]),
    lambda p: p.update(surprise=1),
    lambda p: p["products"][2].update({"Set-Cookie": "x"}),
    lambda p: p["products"][2]["source_provenance"].update(session_id="x"),
    lambda p: p.update(authorization="x"),
])
def test_a_wrong_file_is_refused(tmp_path: Path, change) -> None:
    payload = _payload()
    change(payload)
    with pytest.raises(ValueError, match="frozen provider cache"):
        load_closed_provider_cache(_write(tmp_path / "a.json", payload))


@pytest.mark.parametrize("edit", [
    lambda text: text[:-2],
    lambda text: text + "{}",
    lambda text: text.replace("\n  ],", ",\n  ],", 1),
    lambda text: text[:-2] + ',"stores": [{"store_id": "ica:2"}]}',
    lambda text: text[:-2] + ",}",
])
def test_a_damaged_file_is_refused(tmp_path: Path, edit) -> None:
    path = _write(tmp_path / "a.json", _payload())
    path.write_text(edit(path.read_text(encoding="utf-8")), encoding="utf-8")
    with pytest.raises(ValueError, match="frozen provider cache"):
        load_closed_provider_cache(path)


def test_memory_does_not_follow_the_file(tmp_path: Path) -> None:
    path = _write(tmp_path / "a.json", _payload(6000))
    tracemalloc.start()
    try:
        load_closed_provider_cache(path)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert path.stat().st_size > 3_000_000
    assert peak < 1_000_000
