"""A smaller shop is accepted in the queue after two whole traversals of the same size."""
from datetime import UTC, datetime, timedelta

import pytest

from grocery_data.app.services.measured_catalog_minimum import measured_minimum
from grocery_data.app.storage import (
    create_database_engine,
    create_schema,
    create_session_factory,
    session_scope,
)
from grocery_data.app.storage.models import CatalogSnapshotModel, CollectorRunModel

SCOPE = "göteborg:hemkop:4222"


def whole(size, **change):
    return {"complete": True, "limited": False, "expected_categories": 20, "completed_categories": 20, "pages_fetched": 69,
            "expected_pages": 69, "products_observed": size, "expected_products": size, "raw_rows": size, "unique_products": size,
            "duplicate_products": 0, **change}


def minimum(tmp_path, *found, scope=SCOPE, default=8_000):
    engine = create_database_engine("sqlite:///" + (tmp_path / "g.sqlite").as_posix())
    create_schema(engine)
    factory, start = create_session_factory(engine), datetime(2026, 12, 26, tzinfo=UTC)
    with session_scope(factory) as session:
        for n, evidence in enumerate(found):
            at = start + timedelta(minutes=30 * n)
            session.add(CollectorRunModel(id=f"r{n}", chain="hemkop", scope=SCOPE, status="failed", connector_version="1",
                                          parser_version="1", normalizer_version="1", started_at=at, successful=False, metrics={}))
            session.flush()
            session.add(CatalogSnapshotModel(id=f"s{n}", chain="hemkop", scope_key=SCOPE, coverage="full_online_catalog", state="rejected",
                                             is_active=False, collector_run_id=f"r{n}", connector_version="1", parser_version="1",
                                             normalizer_version="1", created_at=at,
                                             metrics={"catalog_completion": {"4222": evidence} if evidence else {}}))
    try:
        return measured_minimum(factory, chain="hemkop", scope_key=scope, store_id="4222", default=default)
    finally:
        engine.dispose()


@pytest.mark.parametrize("found, expected", [
    ([], 8_000),
    ([whole(5_097)], 8_000),  # Once can be a collapsed list.
    ([whole(5_097), whole(5_110)], 4_587),
    ([whole(5_097), None, whole(5_110)], 4_587),  # A broken fetch in between says nothing about the size.
    ([whole(7_300), whole(5_100)], 8_000),  # It shrank: not the same shop size.
    ([whole(5_097), whole(5_097, complete=False)], 8_000),
    ([whole(2_000), whole(2_000)], 8_000),  # Never a whole shop.
    ([whole(9_500), whole(9_500)], 8_000),  # Never raised above the chain's own minimum.
])
def test_two_whole_traversals_of_the_same_size_give_the_shops_own_minimum(tmp_path, found, expected):
    assert minimum(tmp_path, *found) == expected


def test_another_shops_size_is_never_used(tmp_path):
    assert minimum(tmp_path, whole(5_097), whole(5_097), scope="göteborg:hemkop:4219") == 8_000
