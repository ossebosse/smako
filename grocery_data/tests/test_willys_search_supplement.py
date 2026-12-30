"""Willys sells vinegar, cooking wine, semolina and dry lasagne in no readable category."""

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from grocery_data.app.connectors.http import RetryPolicy
from grocery_data.app.connectors.willys.client import WillysClient
from grocery_data.app.connectors.willys.models import SEARCH_SUPPLEMENT
from grocery_data.app.connectors.willys.parser import WillysParser
from grocery_data.app.connectors.willys.schema_review import _SEARCH_FIELDS
from grocery_data.app.domain import Chain, CoverageLevel, RawBatch, RawFetch, SourceStore
from grocery_data.app.monitoring import SchemaDiff
from grocery_data.app.monitoring.schema_fingerprint import SchemaTypeChange, fingerprint_json
from grocery_data.app.services import source_artifact as m
from grocery_data.app.services.collector import _review_schema_diff
from grocery_data.tests.test_source_artifact import NOW, SEARCHES, artifact

V6, V7 = "willys-parser-v6-picking-contract", "willys-parser-v7-search-supplement"
STORE = SourceStore(chain=Chain.WILLYS, external_id="2354", name="Willys Lund Nova",
                    coverage=CoverageLevel.FULL_CATALOG, raw_reference="raw:stores")


def folder(root, name):
    (root / name).mkdir()
    return root / name


def page(payload, kind, *, number=0):
    return RawFetch(chain=Chain.WILLYS, store_external_id="2354", kind=kind, method="GET",
                    url="https://public.example/x", fetched_at=datetime.now(UTC), http_status=200,
                    content_type="application/json", payload=json.dumps(payload).encode(),
                    connector_version="willys-v1", page_number=number)


def parse(*documents):
    result = WillysParser().parse_catalog(
        RawBatch(chain=Chain.WILLYS, documents=documents), [f"raw:{i}" for i in range(len(documents))], STORE)
    assert not result.failures
    return {p.external_product_id: p for p in result.products}


async def collect(*, limited=False, broken=None):
    asked = []

    def handler(request):
        path, params = request.url.path, request.url.params
        if path.endswith("/csrf-token"):
            return httpx.Response(200, json="secret")
        if path.endswith("/store/activate"):
            return httpx.Response(200, json={})
        if path.endswith("/store/active"):
            return httpx.Response(200, json={"storeId": "2354"})
        if path.endswith("/categorytree"):
            return httpx.Response(200, json={"id": "N00", "title": "Alla", "url": "",
                "children": [{"id": "N1", "title": "Pasta", "url": "/pasta"}]})
        asked.append((path.rsplit("/", 1)[-1], params.get("q"), params["page"], params["size"]))
        if path.endswith("/c/pasta"):
            return httpx.Response(200, json={"results": [{"code": "p1"}],
                                             "pagination": {"currentPage": 0, "numberOfPages": 1}})
        assert path.endswith("/axfood/rest/v1/search")
        if params["q"] == broken:
            return httpx.Response(500, json={})
        number = int(params["page"])
        pages = 2 if params["q"] == "vinäger" else 1
        return httpx.Response(200, json={"results": [{"code": f"{params['q']}-{number}"}, {"code": "p1"}],
                                         "pagination": {"currentPage": number, "numberOfPages": pages}})

    async with httpx.AsyncClient(base_url="https://public.example",
                                 transport=httpx.MockTransport(handler)) as http:
        client = WillysClient(base_url="https://public.example", requests_per_second=10000, page_size=100,
                              retry_policy=RetryPolicy(attempts=1), client=http,
                              max_categories=1 if limited else None)
        return asked, await client.fetch_catalog(STORE)


@pytest.mark.asyncio
async def test_every_word_and_every_page_is_read_after_the_categories():
    asked, batch = await collect()
    assert asked == [("pasta", None, "0", "100"), ("search", "vinäger", "0", "100"), ("search", "vinäger", "1", "100"),
                     *[("search", word, "0", "100") for word in SEARCH_SUPPLEMENT[1:]]]
    completion = batch.catalog_completion
    assert completion.is_full_traversal
    # Seven pages: one category and six search answers. The pasta counts once.
    assert (completion.pages_fetched, completion.products_observed) == (7, 7)
    assert completion.expected_categories == completion.completed_categories == 1


@pytest.mark.asyncio
async def test_a_limited_probe_asks_no_searches():
    asked, _ = await collect(limited=True)
    assert [word for _, word, *_ in asked] == [None]


@pytest.mark.asyncio
async def test_a_failed_search_is_an_incomplete_traversal():
    from grocery_data.app.connectors.base import ConnectorFetchError

    with pytest.raises(ConnectorFetchError) as failure:
        await collect(broken="mannagryn")
    assert not failure.value.partial_batch.catalog_completion.complete


def test_a_product_without_a_category_is_read_with_price_and_package():
    products = parse(*[page(answer, "search_page") for answer in SEARCHES.values()])
    vinegar = products["101708066_ST"]
    assert (vinegar.name, vinegar.brand, vinegar.category_path) == ("Rödvinsvinäger", "Garant", ())
    assert (str(vinegar.sale_price), vinegar.package_quantity, vinegar.package_unit) == ("15.99", 250, "ml")
    # What Willys suggests beside the answer is not part of it.
    assert SEARCHES["mannagryn"]["relatedResults"][0]["code"] == "101285711_ST"
    assert "101285711_ST" not in products


@pytest.mark.parametrize("search_first", [False, True])
def test_a_product_keeps_the_category_of_its_own_page(search_first):
    chips = deepcopy(next(r for r in SEARCHES["vinäger"]["results"] if r["code"] == "101385940_ST"))
    category = page({"results": [chips], "pagination": {"currentPage": 0, "numberOfPages": 1},
                     "superCategories": [{"code": "N10", "name": "Snacks"}],
                     "categoryInfo": {"code": "N1001", "name": "Chips"}}, "catalog_page")
    search = page(SEARCHES["vinäger"], "search_page")
    products = parse(*((search, category) if search_first else (category, search)))
    assert products["101385940_ST"].category_path == ("Snacks", "Chips")
    assert products["101708066_ST"].category_path == ()


def test_the_artifact_holds_all_searches_or_none(tmp_path):
    with_searches = m.verify_source_artifact(artifact(folder(tmp_path, "with"), searches=SEARCHES), now=NOW)
    completion = with_searches.completion["2354"]
    assert (completion.pages_fetched, completion.products_observed) == (4 + 5, 107)
    # The relay release in use before this one sends none.
    assert m.verify_source_artifact(artifact(folder(tmp_path, "none")), now=NOW).completion["2354"].pages_fetched == 4


@pytest.mark.parametrize("missing", SEARCH_SUPPLEMENT)
def test_a_missing_search_is_rejected(tmp_path, missing):
    with pytest.raises(m.SourceArtifactError, match="incomplete"):
        artifact(tmp_path, searches={k: v for k, v in SEARCHES.items() if k != missing})


def test_a_missing_search_page_is_rejected(tmp_path):
    searches = deepcopy(SEARCHES)
    searches["vinäger"]["pagination"]["numberOfPages"] = 2
    with pytest.raises(m.SourceArtifactError, match="incomplete"):
        artifact(tmp_path, searches=searches)


@pytest.mark.parametrize(("change", "reason"), [
    ({"query": {"q": "godis", "page": "0", "size": "30"}}, "unapproved search"),
    ({"query": {"q": "vinäger", "page": "0", "size": "500"}}, "request shape"),
    ({"query": {"q": "vinäger", "page": "0", "size": "30", "sort": "x"}}, "request shape"),
    ({"path": "c/search"}, "path mismatch"),
])
def test_another_search_request_is_rejected(tmp_path, change, reason):
    with pytest.raises(m.SourceArtifactError) as failure:
        m.verify_source_artifact(artifact(tmp_path, searches=SEARCHES, change={"vinäger": change}), now=NOW)
    assert reason in f"{failure.value} {failure.value.__cause__}"


def schemas(answers=None):
    return {"2354:search_page": fingerprint_json(list((answers or SEARCHES).values()))}


def added(current):
    return SchemaDiff(added=tuple(f"{group}:{path}" for group, s in current.items() for path in s.paths))


def test_the_first_searches_pass_the_schema_control_only_for_this_parser():
    current = schemas()
    assert set(_SEARCH_FIELDS) <= set(current["2354:search_page"].paths)
    assert _review_schema_diff(Chain.WILLYS, V7, added(current), schemas=current) is None
    assert _review_schema_diff(Chain.WILLYS, V6, added(current), schemas=current) == added(current)
    # An older relay release without searches is not a changed source.
    gone = SchemaDiff(removed=added(current).added)
    assert _review_schema_diff(Chain.WILLYS, V7, gone, schemas={}) is None


def test_promotions_may_come_and_go_among_the_few_rows():
    path = "2354:search_page:$[].results[].potentialPromotions[].price.value"
    for diff in (SchemaDiff(added=(path,)), SchemaDiff(removed=(path,)),
                 SchemaDiff(type_changed=(SchemaTypeChange(path=path, old_types=("number",), new_types=("null",)),))):
        assert _review_schema_diff(Chain.WILLYS, V7, diff, schemas=schemas()) is None


@pytest.mark.parametrize(("field", "value"), [("code", 7), ("name", None), ("priceValue", "15,99"), ("outOfStock", "no")])
def test_a_changed_field_that_the_parser_reads_still_stops(field, value):
    answers = deepcopy(SEARCHES)
    answers["vinäger"]["results"][0][field] = value
    current = schemas(answers)
    assert _review_schema_diff(Chain.WILLYS, V7, added(current), schemas=current) == added(current)
    path = f"2354:search_page:$[].results[].{field}"
    change = SchemaDiff(type_changed=(SchemaTypeChange(
        path=path, old_types=("string",), new_types=current["2354:search_page"].paths[path.split(":", 2)[2]]),))
    assert _review_schema_diff(Chain.WILLYS, V7, change, schemas=current) == change


def test_the_picking_and_price_reviews_of_the_previous_parser_still_apply():
    path = "2354:store_context:$[].hasPickingBaseStore"
    store = {"2354:store_context": {"paths": {"$[].hasPickingBaseStore": ["boolean"], "$[].storeId": ["string"]}}}
    assert _review_schema_diff(Chain.WILLYS, V7, SchemaDiff(added=(path,)), schemas=store) is None
    price = SchemaDiff(type_changed=(SchemaTypeChange(path="2354:catalog_page:$[].results[].priceValue",
                                                      old_types=("number",), new_types=("null", "number")),))
    assert _review_schema_diff(Chain.WILLYS, V7, price) is None
    changed = SchemaDiff(added=("2354:catalog_page:$[].relatedResults[]",))
    assert _review_schema_diff(Chain.WILLYS, V7, changed, schemas=schemas()) == changed


@pytest.mark.asyncio
async def test_a_store_that_gets_its_searches_is_promoted_over_the_previous_snapshot(tmp_path):
    from grocery_data.app.services.raw_storage import FilesystemRawSnapshotStore
    from grocery_data.app.services.snapshot_manager import SnapshotManager
    from grocery_data.app.storage import (
        create_database_engine,
        create_schema,
        create_session_factory,
    )

    engine = create_database_engine("sqlite+pysqlite:///:memory:")
    create_schema(engine)
    factory, raw = create_session_factory(engine), FilesystemRawSnapshotStore(tmp_path / "raw")
    manager = SnapshotManager(factory)
    before = await m.import_source_candidate(
        artifact(folder(tmp_path, "before"), observed=NOW - timedelta(minutes=9)), factory, raw)
    manager.promote(before["snapshot_id"])
    after = await m.import_source_candidate(
        artifact(folder(tmp_path, "after"), searches=SEARCHES), factory, raw)
    assert manager.promote(after["snapshot_id"]).is_active
    names = {p.name for p in manager.products(after["snapshot_id"])}
    assert {"Rödvinsvinäger", "Äppelcider Vinäger", "Matlagningsvin Vitt", "Mannagryn"} <= names
    engine.dispose()
