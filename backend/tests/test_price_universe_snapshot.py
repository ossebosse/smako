"""A price universe from its binary snapshot is the one from its JSON artifact."""
from __future__ import annotations

import gc
import hashlib
import weakref
from contextlib import nullcontext
from pathlib import Path

import pytest
from app.services import planner_memory
from app.services import price_universe_snapshot as snapshots
from app.services.price_universe_runtime import PreparedPriceUniverseManager

from backend.tests.test_price_universe_runtime import POSTAL_CODE, _build_prepared


def _artifact(prepared, folder: Path) -> Path:
    draft = folder / "draft.json"
    PreparedPriceUniverseManager.write_artifact(prepared, draft)
    named = folder / f"{hashlib.sha256(draft.read_bytes()).hexdigest()}.json"
    draft.rename(named)  # content-addressed, as the artifact store names them
    return named


@pytest.mark.asyncio
async def test_snapshot_load_equals_json_load_with_empty_caches(tmp_path, monkeypatch):
    _, prepared, _, _ = await _build_prepared()
    artifact = _artifact(prepared, tmp_path)
    monkeypatch.setenv("SMAKO_PREPARED_SNAPSHOT_ROOT", str(tmp_path / "snapshots"))

    first = PreparedPriceUniverseManager()
    from_json = first.load_file_and_activate(artifact)
    written = list((tmp_path / "snapshots").glob("*.pickle"))
    assert len(written) == 1 and written[0] in first.loaded_snapshots
    from_json.package_cache._cache.get_or_compute("warm", lambda: 1)  # must not travel

    second = PreparedPriceUniverseManager()
    from_snapshot = second.load_file_and_activate(artifact)
    assert from_snapshot is not from_json
    assert from_snapshot.universe == from_json.universe
    assert from_snapshot.economic_pool == from_json.economic_pool
    assert from_snapshot.stores == from_json.stores
    assert from_snapshot._context_oldest_observed_at == from_json._context_oldest_observed_at
    assert from_snapshot._base_context_ids == from_json._base_context_ids
    index, original = from_snapshot.product_search_index, from_json.product_search_index
    assert index.prepared is from_snapshot
    assert dict(index.postings) == dict(original.postings) and dict(index.groups) == dict(original.groups)
    assert from_snapshot.universe.indexes.positions("canonical", next(iter(
        from_json.universe.indexes._lookups["canonical"]))) is not None
    assert from_snapshot.package_cache.stats.entries == 0
    assert second.get_for_request(POSTAL_CODE, {}) is from_snapshot


@pytest.mark.asyncio
async def test_another_code_version_or_a_damaged_snapshot_loads_the_json(tmp_path, monkeypatch):
    _, prepared, _, _ = await _build_prepared()
    artifact = _artifact(prepared, tmp_path)
    monkeypatch.setenv("SMAKO_PREPARED_SNAPSHOT_ROOT", str(tmp_path / "snapshots"))
    PreparedPriceUniverseManager().load_file_and_activate(artifact)
    path = next((tmp_path / "snapshots").glob("*.pickle"))

    data = bytearray(path.read_bytes())
    data[-10] ^= 0xFF
    path.write_bytes(bytes(data))
    assert snapshots.read(path, source_sha256=artifact.stem) is None  # digest rejects it
    again = PreparedPriceUniverseManager()
    assert again.load_file_and_activate(artifact).universe == prepared.universe  # JSON, then rewritten
    assert snapshots.read(path, source_sha256=artifact.stem) is not None

    monkeypatch.setattr(snapshots, "_fingerprint", "another-code-version")
    assert snapshots.read(path, source_sha256=artifact.stem) is None
    assert snapshots.read(path, source_sha256="0" * 64) is None


@pytest.mark.asyncio
async def test_without_a_snapshot_folder_nothing_is_written(tmp_path, monkeypatch):
    _, prepared, _, _ = await _build_prepared()
    artifact = _artifact(prepared, tmp_path)
    monkeypatch.delenv("SMAKO_PREPARED_SNAPSHOT_ROOT", raising=False)
    manager = PreparedPriceUniverseManager()
    manager.load_file_and_activate(artifact)
    assert not manager.loaded_snapshots and not list(tmp_path.rglob("*.pickle"))


def test_facts_come_from_their_snapshot_until_the_sources_change(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.services import personal_source_facts as module

    monkeypatch.setenv("SMAKO_PREPARED_SNAPSHOT_ROOT", str(tmp_path))
    loads = []
    monkeypatch.setattr(module, "load_retained_facts", lambda prepared: loads.append(1) or {"k": ("fact", 1)})
    stamp = [("raw", 1, 2)]
    monkeypatch.setattr(module, "_source_fingerprint", lambda: tuple(stamp))
    prepared = SimpleNamespace(universe=SimpleNamespace(products_digest="a" * 64))

    assert module._facts_from_snapshot_or_sources(prepared) == {"k": ("fact", 1)} and loads == [1]
    assert module._facts_from_snapshot_or_sources(prepared) == {"k": ("fact", 1)} and loads == [1]
    stamp[0] = ("raw", 2, 2)  # a source folder changed: loaded again
    module._facts_from_snapshot_or_sources(prepared)
    assert loads == [1, 1] and len(list(tmp_path.glob("facts-*.pickle"))) == 2
    other = SimpleNamespace(universe=SimpleNamespace(products_digest="b" * 64))
    module._facts_from_snapshot_or_sources(other)
    assert loads == [1, 1, 1]



@pytest.mark.asyncio
async def test_snapshot_shares_equal_text_and_pooled_metadata_without_exposing_it(tmp_path):
    """2026-12-03: equal values are written once; pooled field metadata stays pooled."""
    from app.models.compact import _FrozenSupplied

    _, prepared, _, _ = await _build_prepared()
    template = prepared.universe.products[0]
    live = [template.model_copy(update={"product_id": f"{template.product_id}-{n}"}) for n in range(3)]
    native = template.model_copy(update={"product_id": "native"})
    _ = native.model_fields_set  # observed: keeps its own native set
    assert all(type(p.__pydantic_fields_set__) is _FrozenSupplied for p in live)
    path = tmp_path / "s.pickle"
    snapshots.write((*live, native), path, source_sha256="a" * 64)
    assert all(type(p.__pydantic_fields_set__) is _FrozenSupplied for p in live)  # writing exposed nothing

    *loaded, loaded_native = snapshots.read(path, source_sha256="a" * 64)
    assert loaded == live and loaded_native == native
    assert [p.model_dump_json(exclude_unset=True) for p in loaded] == [
        p.model_dump_json(exclude_unset=True) for p in live]
    assert all(type(p.__pydantic_fields_set__) is _FrozenSupplied for p in loaded)
    assert loaded[0].__pydantic_fields_set__ is loaded[1].__pydantic_fields_set__
    assert type(loaded_native.__pydantic_fields_set__) is set
    before = loaded[0].model_dump(exclude_unset=True)
    owned = loaded[0].model_fields_set  # a public read still gets its own set
    owned.clear()
    assert loaded[0].model_dump(exclude_unset=True) != before
    assert loaded[1].model_dump(exclude_unset=True) == live[1].model_dump(exclude_unset=True)
    assert type(loaded[1].__pydantic_fields_set__) is _FrozenSupplied
    assert loaded[0].store_name is loaded[1].store_name is loaded[2].store_name
    assert loaded[0].source_provenance.source_observed_at is loaded[1].source_provenance.source_observed_at


def test_snapshot_shares_equal_evidence_inside_product_facts(tmp_path):
    """2026-12-03: facts hold their evidence as dicts in tuples, written once each."""
    from app.services.personal_policy import ProductFacts
    from app.services.personal_source_facts import FactsCollection

    def fact(n, *, order=("url", "kind")):
        source = {name: {"url": "https://example.test/p", "kind": "declaration"}[name] for name in order}
        return ProductFacts(source="s", source_product_id=f"p{n}", source_snapshot_id="snap",
                            nutrition={"kcal": 100.0, "fat_g": -0.0 if n == 2 else 0.0},
                            field_sources={"nutrition.kcal": (dict(source),), "nutrition.fat_g": (dict(source),)},
                            conflicts=("a", "b"))

    facts = FactsCollection({("store", f"p{n}"): fact(n) for n in range(3)})
    facts[("store", "other")] = fact(3, order=("kind", "url"))
    path = tmp_path / "facts.pickle"
    snapshots.write(facts, path, source_sha256="b" * 64)
    loaded = snapshots.read(path, source_sha256="b" * 64)

    assert type(loaded) is FactsCollection and loaded == facts and loaded.version == facts.version
    assert [vars(f) for f in loaded.values()] == [vars(f) for f in facts.values()]
    first, second, minus_zero, reordered = loaded.values()
    assert first.field_sources["nutrition.kcal"] is second.field_sources["nutrition.fat_g"]
    assert first.conflicts is second.conflicts and first.nutrition is not minus_zero.nutrition
    assert str(minus_zero.nutrition["fat_g"]) == "-0.0"
    # Equal but in another key order: kept apart, so its JSON stays as it was.
    assert list(reordered.field_sources["nutrition.kcal"][0]) == ["kind", "url"]
    assert reordered.field_sources["nutrition.kcal"] is not first.field_sources["nutrition.kcal"]


@pytest.mark.asyncio
@pytest.mark.parametrize("saved", [False, True])
async def test_a_replaced_list_is_freed_at_once_and_loading_looks_through_nothing(tmp_path, monkeypatch, saved):
    """A full collection stops the whole site (4.3 s at a price reload on the server 2026-12-28)."""
    _, prepared, _, _ = await _build_prepared()
    artifact = _artifact(prepared, tmp_path)
    del prepared
    monkeypatch.setenv("SMAKO_PREPARED_SNAPSHOT_ROOT", str(tmp_path / "snapshots"))
    if saved:
        PreparedPriceUniverseManager().load_file_and_activate(artifact)
    monkeypatch.setattr(planner_memory, "reclaim_and_freeze", lambda: pytest.fail("a full collection"))
    aside = []
    monkeypatch.setattr(planner_memory, "building_what_stays", lambda: aside.append(1) or nullcontext())
    manager = PreparedPriceUniverseManager()
    replaced = manager.load_file_and_activate(artifact)
    search = replaced.product_search_index
    assert search.prepared is replaced and search.universe is replaced.universe
    gone = [weakref.ref(replaced), weakref.ref(replaced.universe)]
    enabled = gc.isenabled()
    gc.disable()
    try:
        candidate = PreparedPriceUniverseManager().load_file_and_activate(artifact)
        assert len(aside) == 2
        assert manager.activate(candidate) is replaced
        del replaced, search
        assert [ref() for ref in gone] == [None, None]
    finally:
        if enabled:
            gc.enable()
