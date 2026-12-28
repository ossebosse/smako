"""A list built and checked shop by shop is the whole-list build's own file."""
from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from functools import partial

import pytest
from app.models.product import (
    OfferKind,
    OfferMetadata,
    Product,
    QuantityConfidence,
    SaleModel,
    SemanticConfidence,
)
from app.models.provenance import SourceProvenance
from app.models.store import Store
from app.providers.base import GroceryPriceProvider
from app.services import price_universe_by_store as by_store
from app.services.economic_ingredient_selector import EconomicIngredientSelector
from app.services.price_universe import PriceUniverseError
from app.services.price_universe_runtime import (
    PreparedPriceUniverseArtifact,
    PreparedPriceUniverseManager,
)

SEEN = datetime(2026, 12, 27, 5, 0, tzinfo=UTC)
FOODS = (("Tofu Naturell", "tofu", 270, "g"), ("Gul lök", "yellow_onion", 1000, "g"),
         ("Standardmjölk", "milk", 1000, "ml"), ("Pasta Penne", "pasta", 500, "g"),
         ("Krossade tomater", "crushed_tomatoes", 400, "g"), ("Diskmedel", "diskmedel", 500, "ml"))


def _source(store_id: str, hours: int) -> SourceProvenance:
    return SourceProvenance(
        source_provider="own", source_channel="catalog", source_snapshot_id=f"s-{hours}",
        source_observed_at=SEEN - timedelta(hours=hours), store_id=store_id, chain="hemkop")


def _shops(count: int = 7) -> tuple[list[Store], list[Product]]:
    stores, products = [], []
    for number in range(count):
        store_id = f"own:hemkop:{number}"
        campaign_only = number % 3 == 1
        source = _source(store_id, number)
        stores.append(Store(
            store_id=store_id, name=f"Butik {number}", chain="hemkop", city="Lund", source_provenance=source,
            coverage="offers_only" if campaign_only else "full_online_catalog"))
        for row in range(24):
            name, food, amount, unit = FOODS[row % len(FOODS)]
            price = 10 + (row * 7 + number * 3) % 23
            campaign = campaign_only or row % 5 == 0
            products.append(Product(
                product_id=f"{row:02d}", name=f"{name} {row // 12}", canonical_name=food,
                canonical_food=food, category="Mat", store_id=store_id, store_name=f"Butik {number}",
                brand="Märke", chain="hemkop", gtin=f"73100000{row:06d}",
                price=None if campaign_only else price,
                effective_price=price - 1 if campaign else price,
                sale_price=price - 1 if campaign else price,
                sale_model=SaleModel.FIXED_PACKAGE, package_quantity=amount * (1 + row % 2),
                package_unit=unit, semantic_confidence=SemanticConfidence.HIGH,
                quantity_confidence=QuantityConfidence.EXACT,
                coverage="offers_only" if campaign_only else "full_online_catalog",
                offers=[OfferMetadata(kind=OfferKind.CAMPAIGN, price=price - 1, description="Veckans",
                                      valid_from=date(2026, 12, 21), valid_to=date(2099, 1, 3))]
                if campaign else [], source_provenance=source))
    # Sources answer in any order.
    return stores[::-1], products[::-1]


class _Provider(GroceryPriceProvider):
    source_name = "own"

    def __init__(self, stores, products):
        super().__init__()
        self.stores, self.products, self.asked = stores, products, []

    async def find_stores(self, postal_code):
        return list(self.stores)

    async def search_products(self, query, store_ids):
        self.asked.append(tuple(store_ids))
        return [p.model_copy(deep=True) for p in self.products if p.store_id in store_ids]

    async def get_store_products(self, store_id):
        return [p.model_copy(deep=True) for p in self.products if p.store_id == store_id]

    async def get_offers(self, store_id):
        return []


ARGUMENTS = {"city": "Lund", "postal_codes": ("22350",), "memberships": {}, "built_at": SEEN}


def _without_duration(payload: bytes) -> bytes:
    document = json.loads(payload)
    milliseconds = document["universe"]["stats"]["build_time_ms"]
    field = f'"build_time_ms":{json.dumps(milliseconds)}'.encode()
    assert payload.count(field) == 1
    return payload.replace(field, b'"build_time_ms":0')


async def _whole(tmp_path, stores, products):
    prepared = await PreparedPriceUniverseManager().build_and_activate(
        provider=_Provider(stores, products), selector=EconomicIngredientSelector(), **ARGUMENTS)
    path = tmp_path / "whole.json"
    PreparedPriceUniverseManager.write_unread_artifact(prepared, path)
    return prepared, path


@pytest.mark.asyncio
async def test_the_file_is_the_same_byte_for_byte(tmp_path, monkeypatch):
    stores, products = _shops()
    whole, whole_path = await _whole(tmp_path, stores, products)
    assert whole.universe.stats.dominance_pruned + whole.universe.stats.per_context_top_k_pruned
    for small in (1, 25):
        monkeypatch.setattr(by_store, "MAX_SMALL_STORES", small)
        path = tmp_path / f"{small}.json"
        released = []
        outline = await by_store.build_list_by_store(
            path, provider=_Provider(stores, products), selector=EconomicIngredientSelector(),
            release=partial(released.append, 1), **ARGUMENTS)
        assert _without_duration(path.read_bytes()) == _without_duration(whole_path.read_bytes())
        assert len(released) > 1
        checked = by_store.check_list_by_store(path)
        for summary in (outline, checked):
            assert summary.universe.products == ()
            assert summary.status(now=SEEN) == whole.status(now=SEEN)
            assert summary.stores == whole.stores
            assert summary.economic_pool == whole.economic_pool
            assert summary.universe.indexes == whole.universe.indexes
        assert not list(tmp_path.glob("*.rows"))


@pytest.mark.asyncio
async def test_only_campaign_shops_are_read_together(tmp_path):
    stores, products = _shops()
    provider = _Provider(stores, products)
    await by_store.build_list_by_store(
        tmp_path / "list.json", provider=provider, selector=EconomicIngredientSelector(), **ARGUMENTS)
    offers_only = {s.store_id for s in stores if s.coverage == "offers_only"}
    assert all(len(ids) == 1 or set(ids) <= offers_only for ids in provider.asked)
    small = [Store(store_id=f"{n:02d}", name="B", chain="ica", city="Lund", coverage="offers_only")
             for n in range(27)]
    assert [len(group) for group in by_store.store_groups(small)] == [25, 2]


@pytest.mark.asyncio
async def test_a_changed_file_is_refused_like_a_whole_load_refuses_it(tmp_path):
    from app.services.price_universe_runtime import PreparedPriceUniverseArtifact

    stores, products = _shops(4)
    _prepared, path = await _whole(tmp_path, stores, products)
    good = json.loads(path.read_bytes())

    def changed(change):
        document = json.loads(json.dumps(good))
        change(document)
        target = tmp_path / "changed.json"
        target.write_text(json.dumps(document), encoding="utf8")
        return target

    def first(document):
        return document["universe"]["products"][0]

    def drop(document):
        document["universe"]["products"].pop()

    cases = {
        "a price": lambda d: first(d).update(name="Annan vara"),
        "a row less": drop,
        "a position outside": lambda d: d["universe"]["indexes"]["gtin"][0].update(
            product_indexes=[10_000]),
        "another list's name": lambda d: d["universe"].update(universe_id="annan"),
        "an unknown shop": lambda d: d["stores"][0].update(store_id="annan"),
        "a wrong candidate": lambda d: d["canonical_candidates"][0]["candidates"][0].update(
            store_id="annan"),
        "no products": lambda d: d["universe"].pop("products"),
        "no list": lambda d: d.pop("universe"),
    }
    by_store.check_list_by_store(changed(lambda d: None))
    for name, change in cases.items():
        target = changed(change)
        with pytest.raises(ValueError):
            PreparedPriceUniverseArtifact.from_file(target)
        with pytest.raises(ValueError):
            by_store.check_list_by_store(target)
            pytest.fail(name)


@pytest.mark.asyncio
async def test_the_same_bytes_are_read_through_once(tmp_path, monkeypatch):
    stores, products = _shops(3)
    _prepared, path = await _whole(tmp_path, stores, products)
    read, check = [], by_store._check_list
    monkeypatch.setattr(by_store, "_check_list", lambda path, rule: read.append(rule) or check(path, rule))
    by_store.forget_checked_list()

    def rule(_key):
        return None

    plain = by_store.check_list_by_store(path)
    assert by_store.check_list_by_store(path) is plain and read == [None]
    strict = by_store.check_list_by_store(path, check_key=rule)  # A rule for keys that nobody has applied yet.
    assert strict is not plain and read == [None, rule]
    copy = tmp_path / "published.json"
    copy.write_bytes(path.read_bytes())
    assert by_store.check_list_by_store(copy) is by_store.check_list_by_store(copy, check_key=rule) is strict
    assert len(read) == 2

    document = json.loads(path.read_bytes())
    document["universe"]["products"].pop()
    copy.write_text(json.dumps(document), encoding="utf8")
    with pytest.raises(ValueError):
        by_store.check_list_by_store(copy)
    assert len(read) == 3 and by_store._last_checked is None
    by_store.check_list_by_store(path)
    by_store.forget_checked_list()
    by_store.check_list_by_store(path)
    assert len(read) == 5

    def changing(path, _rule):
        path.write_bytes(path.read_bytes() + b" ")
        return strict

    monkeypatch.setattr(by_store, "_check_list", changing)
    by_store.forget_checked_list()
    with pytest.raises(ValueError, match="changed while"):
        by_store.check_list_by_store(path)
    assert by_store._last_checked is None


@pytest.mark.asyncio
async def test_a_failed_build_leaves_no_file(tmp_path):
    stores, products = _shops(3)
    provider = _Provider(stores, products)
    broken = products[0].model_copy(update={"source_provenance": None})
    provider.products = [broken, *products[1:]]
    with pytest.raises(PriceUniverseError, match="missing source provenance"):
        await by_store.build_list_by_store(
            tmp_path / "list.json", provider=provider, selector=EconomicIngredientSelector(),
            **ARGUMENTS)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_publication_reads_the_file_shop_by_shop_with_the_same_result(tmp_path, monkeypatch):
    from app.services import price_universe_runtime

    from grocery_data.app.services import prepared_universe_activation as activation

    stores, products = _shops()
    _prepared, path = await _whole(tmp_path, stores, products)
    monkeypatch.setattr(price_universe_runtime, "PRECOMPUTED_CANONICAL_REQUIREMENTS", tuple(
        need for need in price_universe_runtime.PRECOMPUTED_CANONICAL_REQUIREMENTS
        if need.canonical_name in {"milk", "pasta", "yellow_onion"}))
    by_file = activation.validate_backend_prepared_universe_file(path, "Lund")
    assert by_file == activation.validate_backend_prepared_universe_artifact(
        json.loads(path.read_bytes()), "Lund")

    store = activation.PreparedUniverseArtifactStore(tmp_path / "root")
    monkeypatch.setattr(activation, "_read_candidate", None)  # never the whole file
    result = store.activate(path, city="Lund", activated_at=SEEN,
                            file_validator=activation.validate_backend_prepared_universe_file)
    published = store.resolve_active_artifact("Lund")
    assert result.universe_id == by_file.universe_id
    assert published.read_bytes() == path.read_bytes()
    before = store.active_manifest_bytes("Lund")

    document = json.loads(path.read_bytes())
    document["universe"]["products"][3]["Set-Cookie"] = "x"
    secret = tmp_path / "secret.json"
    secret.write_text(json.dumps(document), encoding="utf8")
    with pytest.raises(ValueError, match="forbidden transport material"):
        store.activate(secret, city="Lund",
                       file_validator=activation.validate_backend_prepared_universe_file)

    def changes_the_file(candidate, city):
        metadata = activation.validate_backend_prepared_universe_file(candidate, city)
        candidate.write_bytes(candidate.read_bytes() + b" ")
        return metadata

    other = tmp_path / "other.json"
    other.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(OSError, match="hash verification failed"):
        store.activate(other, city="Lund", file_validator=changes_the_file)
    with pytest.raises(TypeError, match="exactly one"):
        store.activate(path, city="Lund")
    assert store.active_manifest_bytes("Lund") == before
    assert len(list((tmp_path / "root" / "artifacts").iterdir())) == 1


@pytest.mark.asyncio
async def test_a_large_list_is_packed_and_read_like_any_other(tmp_path, monkeypatch):
    """Whole Stockholm would be over the 500 MB a published list may be (2026-12-28)."""
    import gzip

    from app.services import price_universe_runtime

    from grocery_data.app.services import packed_json
    from grocery_data.app.services import prepared_universe_activation as activation

    stores, products = _shops()
    whole, plain = await _whole(tmp_path, stores, products)
    files = []
    for name, limit in (("small", 300_000_000), ("large", 1000), ("again", 1000)):
        monkeypatch.setattr(packed_json, "PACK_ABOVE_BYTES", limit)
        files.append(tmp_path / f"{name}.json")
        await by_store.build_list_by_store(files[-1], provider=_Provider(stores, products),
                                           selector=EconomicIngredientSelector(), **ARGUMENTS)
    small, large, _again = files
    assert _without_duration(small.read_bytes()) == _without_duration(plain.read_bytes())  # as before: a rollback reads it
    assert _without_duration(gzip.decompress(large.read_bytes())) == _without_duration(plain.read_bytes())
    assert large.stat().st_size < small.stat().st_size / 5

    by_store.forget_checked_list()
    assert by_store.check_list_by_store(large).economic_pool == whole.economic_pool
    assert PreparedPriceUniverseArtifact.from_file(large).universe.products == whole.universe.products
    assert packed_json.list_stores(large) == packed_json.list_stores(small) == json.loads(plain.read_bytes())["stores"]

    monkeypatch.setattr(price_universe_runtime, "PRECOMPUTED_CANONICAL_REQUIREMENTS", tuple(
        need for need in price_universe_runtime.PRECOMPUTED_CANONICAL_REQUIREMENTS
        if need.canonical_name in {"milk", "pasta", "yellow_onion"}))
    store = activation.PreparedUniverseArtifactStore(tmp_path / "root", max_artifact_bytes=small.stat().st_size // 2)
    validator = activation.validate_backend_prepared_universe_file
    with pytest.raises(ValueError, match="bounded size"):
        store.activate(small, city="Lund", activated_at=SEEN, file_validator=validator)
    store.activate(large, city="Lund", activated_at=SEEN, file_validator=validator)
    assert store.resolve_active_artifact("Lund").read_bytes() == large.read_bytes()

    damaged = tmp_path / "damaged.json"
    damaged.write_bytes(large.read_bytes()[:-2000])
    for read in (by_store.check_list_by_store, packed_json.list_stores, PreparedPriceUniverseArtifact.from_file):
        with pytest.raises(ValueError, match="damaged"):
            read(damaged)


def test_packing_the_same_content_gives_the_same_bytes(tmp_path):
    from grocery_data.app.services import packed_json

    packed = []
    for name in ("a", "b"):
        with (tmp_path / name).open("wb") as file, packed_json.packed_into(file) as out:
            out.write(b"goods" * 1000)
        packed.append((tmp_path / name).read_bytes())
    assert packed[0] == packed[1] and len(packed[0]) < 200
    with packed_json.open_text(tmp_path / "a") as source:
        assert source.read() == "goods" * 1000
