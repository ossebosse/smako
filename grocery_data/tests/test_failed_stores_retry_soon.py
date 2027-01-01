"""Owner decision 2026-12-22: a shop whose collection failed is tried again as soon as possible."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from deploy.scripts import run_daily_refresh as runner
from grocery_data import local_relay
from grocery_data.app.services.campaign_refresh_policy import (
    STOCKHOLM,
    base_fetch_due,
    daily_offer_times,
    failure_retry_at,
    read_again_for_the_new_week,
)

MON = {"PRICE_COLLECTION_CADENCE": "mon_thu", "PRICE_BASE_COLLECTION_DAYS": "Mon"}


def local(*args):
    return datetime(*args, tzinfo=STOCKHOLM).astimezone(UTC)


def test_five_quick_retries_then_once_a_night():
    now = local(2026, 12, 21, 8, 0)
    minutes = [(failure_retry_at(now, n) - now).total_seconds() / 60 for n in range(1, 6)]
    assert minutes == [15, 30, 60, 120, 240]
    assert failure_retry_at(now, 6) == local(2026, 12, 22, 3, 17)
    # A shop that refuses us is never tried again quickly.
    assert failure_retry_at(now, 1, blocked=True) == local(2026, 12, 22, 3, 17)


def test_a_missed_monday_is_caught_up_the_same_day_and_a_good_one_waits():
    monday_noon = local(2026, 12, 21, 12, 0)
    assert base_fetch_due(local(2026, 12, 17, 4, 0), now=monday_noon, environment=MON, catch_up=True) == monday_noon
    assert base_fetch_due(None, now=monday_noon, environment=MON, catch_up=True) == monday_noon
    collected = local(2026, 12, 21, 4, 0)
    assert base_fetch_due(collected, now=monday_noon, environment=MON, catch_up=True) == local(2026, 12, 28, 3, 17)
    # Without catch_up (Primat, inventories) the night still decides.
    assert base_fetch_due(None, now=monday_noon, environment=MON) == local(2026, 12, 28, 3, 17)


def test_failed_offers_are_tried_again_outside_the_morning_window():
    now = local(2026, 12, 21, 12, 0)

    def due(**row):
        rows = [{"last_success_at": local(2026, 12, 20, 5, 20).isoformat(), **row}]
        daily_offer_times(rows, now=now)
        return datetime.fromisoformat(rows[0]["next_fetch_at"])

    soon = now + timedelta(minutes=20)
    assert due(failed_attempts=2, next_fetch_at=soon.isoformat()) == soon
    assert due(failed_attempts=2, next_fetch_at=(now - timedelta(hours=1)).isoformat()) == now
    tomorrow = local(2026, 12, 22, 5, 17)
    assert due(failed_attempts=6, next_fetch_at=soon.isoformat()) == tomorrow
    assert due(failed_attempts=0) == tomorrow


@pytest.fixture
def demand(monkeypatch, tmp_path):
    """Two Hemköp shops: 4224 collected Monday night, 4123 failed and still from Thursday."""
    db = tmp_path / "source.sqlite"
    with sqlite3.connect(db) as c:
        c.executescript("CREATE TABLE catalog_snapshots(id,state,is_active,coverage,promoted_at);"
                        "CREATE TABLE source_products(catalog_snapshot_id,chain,store_external_id,fetched_at);"
                        "CREATE TABLE promotions(catalog_snapshot_id,valid_to);"
                        "CREATE TABLE collector_runs(chain,started_at,error_summary,scope);")
        for store, at in (("4224", local(2026, 12, 21, 4, 0)), ("4123", local(2026, 12, 17, 3, 20))):
            c.execute("INSERT INTO catalog_snapshots VALUES (?,'promoted',1,'full_catalog',?)", (store, at.isoformat()))
            c.execute("INSERT INTO source_products VALUES (?,'hemkop',?,?)", (store, store, at.isoformat()))
    artifact = tmp_path / "artifact.json"
    artifact.write_text(json.dumps({"stores": [{"store_id": "c:" + i, "chain": "hemkop", "source_provenance": {
        "source_provider": "own", "source_channel": "catalog", "provider_store_id": i}} for i in ("4123", "4224")]}))

    class Store:
        def __init__(self, *_): pass
        def read_active(self, *_): return SimpleNamespace(universe_id="u")
        def resolve_active_artifact(self, *_, **__): return artifact

    monkeypatch.setattr(runner, "PreparedUniverseArtifactStore", Store)
    monkeypatch.setattr("grocery_data.app.services.hemkop_municipal_job.catalog_stores", lambda *_, **__: {})
    env = MON | {"PRICE_UNIVERSE_CACHE_ROOT": str(tmp_path / "pu"), "MUNICIPAL_REFRESH_SCOPE": "1281",
                 "GROCERY_DATABASE_URL": "sqlite:///" + db.as_posix(), "DEMAND_REFRESH_STATE_PATH": str(tmp_path / "s.json")}
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    (tmp_path / "municipal-collection-scopes.json").write_text(json.dumps({
        "schema": "municipal-collection-scopes-v1", "cities": {"lund": "1281"}}))
    return env, db, tmp_path / "s.json"


def test_only_the_failed_store_is_fetched_again_after_its_wait(demand):
    env, _db, state = demand
    noon = local(2026, 12, 21, 12, 0)
    plan = runner.demand_refresh_plan(now=noon, environment=env)
    assert plan["sources"]["hemkop"]["due_store_ids"] == ["4123"] and plan["due_sources"] == ["hemkop"]
    saved = plan["state"]
    runner._record_context_retries(saved, "hemkop", plan["sources"]["hemkop"], plan["sources"]["hemkop"], noon, since=noon)
    assert saved["source_context_retries"]["hemkop"]["4123"]["retry_at"] == (noon + timedelta(minutes=15)).isoformat()
    state.write_text(json.dumps(saved))
    assert not runner.demand_refresh_plan(now=noon + timedelta(minutes=10), environment=env)["due_sources"]
    assert runner.demand_refresh_plan(now=noon + timedelta(minutes=16), environment=env)["due_sources"] == ["hemkop"]


def test_a_range_read_before_the_shop_changed_campaigns_is_read_again(demand):
    """2026-12-28: Lund's two Hemköp were read before the new week's campaigns were shown, and had none all week."""
    env, db, state = demand
    friday = local(2026, 12, 25, 15, 0)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE catalog_snapshots SET promoted_at=?", (local(2026, 12, 21, 3, 32).isoformat(),))
        c.execute("UPDATE source_products SET fetched_at=?", (local(2026, 12, 21, 3, 17).isoformat(),))
        c.executemany("INSERT INTO promotions VALUES (?,?)", [
            *[("4123", "2026-12-20")] * 176, *[("4123", "2027-01-17")] * 84, *[("4123", None)] * 785,
            *[("4224", "2026-12-27")] * 158, *[("4224", "2027-01-17")] * 110])
    early = runner.demand_refresh_plan(now=local(2026, 12, 21, 4, 0), environment=env)
    assert not early["due_sources"]  # Not at once: the shop needs time to change.
    plan = runner.demand_refresh_plan(now=friday, environment=env)
    assert plan["sources"]["hemkop"]["due_store_ids"] == ["4123"] and plan["due_sources"] == ["hemkop"]

    # A failed try waits as every other, and a new reading ends it, whatever it shows.
    saved = plan["state"]
    runner._record_context_retries(saved, "hemkop", plan["sources"]["hemkop"], plan["sources"]["hemkop"], friday, since=friday)
    state.write_text(json.dumps(saved))
    assert not runner.demand_refresh_plan(now=friday + timedelta(minutes=10), environment=env)["due_sources"]
    with sqlite3.connect(db) as c:
        c.execute("UPDATE source_products SET fetched_at=? WHERE store_external_id='4123'", (friday.isoformat(),))
    assert not runner.demand_refresh_plan(now=friday + timedelta(hours=2), environment=env)["due_sources"]


def test_only_a_reading_in_the_night_with_campaigns_already_over_is_done_again():
    night = local(2026, 12, 28, 3, 17)
    old, new = ["2026-12-27"] * 176 + ["2027-01-17"] * 84, ["2026-12-31"] * 15 + ["2027-01-03"] * 158
    assert read_again_for_the_new_week(night, old) == night + timedelta(hours=1)
    assert read_again_for_the_new_week(night, new) is None
    assert read_again_for_the_new_week(night, [*new, *["2026-12-27"] * 17]) is None  # A few left behind are no old week.
    assert read_again_for_the_new_week(night, []) is None
    assert read_again_for_the_new_week(local(2026, 12, 28, 6, 30), old) is None


def test_a_store_that_refused_us_waits_for_the_night(demand):
    env, db, _state = demand
    noon = local(2026, 12, 21, 12, 0)
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO collector_runs VALUES ('hemkop',?,'HemkopAccessChallengeFetchError','{\"store_allowlist\": [\"4123\"]}')",
                  (noon.isoformat(),))
    plan = runner.demand_refresh_plan(now=noon, environment=env)
    saved = plan["state"]
    runner._record_context_retries(saved, "hemkop", plan["sources"]["hemkop"], plan["sources"]["hemkop"], noon, since=noon)
    assert saved["source_context_retries"]["hemkop"]["4123"]["retry_at"] == local(2026, 12, 22, 3, 17).isoformat()


@pytest.mark.parametrize("result,again", [(1, True), (3, False)])
def test_the_relay_tries_a_failed_municipality_again_after_its_wait(monkeypatch, tmp_path, result, again):
    for key, value in MON.items():
        monkeypatch.setenv(key, value)
    clock = [local(2026, 12, 21, 12, 0)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None): return clock[0]

    monkeypatch.setattr(local_relay, "datetime", Clock)
    runs = []

    def start():
        local_relay.run_municipalities(tmp_path, SimpleNamespace(ssh_host="x"), scopes=[{"municipality_code": "1280"}],
                                       run_scope=lambda *_, **__: runs.append(clock[0]) or result)

    start()
    clock[0] += timedelta(minutes=10)
    start()
    assert len(runs) == 1
    clock[0] += timedelta(minutes=50)
    start()
    assert len(runs) == (2 if again else 1)
