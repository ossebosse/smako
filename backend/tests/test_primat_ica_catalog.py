from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest
from app.services.primat_ica_catalog import (
    CatalogStore,
    QuotaExhausted,
    catalog_products,
    is_food_category,
    merge_row,
    next_store,
    run_catalog_step,
)

STORES = [
    {"chain": "ica", "store_id": "1088004", "name": "Maxi Gunnesbo", "city": "Lund", "tier": "full"},
    {"chain": "ica", "store_id": "1003569", "name": "Maxi Västra Hamnen", "city": "Malmö", "tier": "full"},
    {"chain": "ica", "store_id": "1000001", "name": "ICA Nära", "city": "Lund", "tier": "offers_only"},
    {"chain": "willys", "store_id": "2103", "name": "Willys", "city": "Lund", "tier": "full"},
    {"chain": "ica", "store_id": "1009999", "name": "Maxi Elsewhere", "city": "Ystad", "tier": "full"},
]


def _row(store: str, product: int, *, category: str = "Skafferi > Mjöl", price: float = 10.0,
         offer: float | None = None) -> dict:
    return {
        "chain": "ica", "store_id": store, "product_id": f"p{product}", "name": f"Vara {product}",
        "category": category, "price": price, "offer_price": offer,
        "changed_at": "2026-11-20T00:00:00+00:00",
    }


class FakePrimat:
    def __init__(self, catalog: list[dict], *, used: int = 0, per_day: int = 20000,
                 stores: list[dict] | None = None, fail_after: int | None = None) -> None:
        self.catalog = catalog
        self.used = used
        self.per_day = per_day
        self.stores = STORES if stores is None else stores
        self.calls: list[tuple[str, str, dict | None]] = []
        self.batch_ids: list[str] = []
        self.fail_after = fail_after

    async def __call__(self, method, path, *, params=None, json=None):
        self.calls.append((method, path, params))
        if self.fail_after is not None and len(self.calls) > self.fail_after:
            raise QuotaExhausted("429")
        if path == "/me":
            return {"plan": {"rows_per_day": self.per_day, "rows_returned_today": self.used,
                             "max_rows_per_call": 200}}
        if path == "/stores":
            return {"stores": self.stores}
        if path == "/prices":
            wanted = set(params["stores"].split(","))
            rows = [r for r in self.catalog if f"ica:{r['store_id']}" in wanted]
            if params.get("offers"):
                rows = [r for r in rows if r.get("offer_price")]
            start = int(params.get("cursor") or 0)
            page = rows[start:start + params["limit"]]
            self.used += len(page)
            nxt = start + params["limit"]
            return {"data": page, "next_cursor": str(nxt) if nxt < len(rows) else None}
        if path == "/batch":
            data = []
            for lookup in json["lookups"]:
                self.batch_ids.append(lookup["product_id"])
                data.append({"lookup": lookup, "count": 1, "results": [{
                    "chain": "ica", "store_id": lookup["store_id"], "product_id": lookup["product_id"],
                    "amount": 500, "unit": "g", "package": "500 g", "sold_by_weight": False,
                    "prices": {"regular": 20.0, "comparison": {"price": 40.0, "unit": "kg"}},
                }]})
            self.used += len(data)
            return {"data": data, "count": len(data)}
        raise AssertionError(path)


async def _no_sleep(_seconds: float) -> None:
    return None


def _step(store, fake, **kwargs):
    return asyncio.run(run_catalog_step(store, fake, cities=["Lund", "Malmö"],
                                        sleep=_no_sleep, **kwargs))


def test_only_full_ica_stores_in_the_cities_are_fetched(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    fake = FakePrimat([_row("1088004", 1)])
    report = _step(store, fake, max_rows=19000)
    assert report.stores == ["ica:1003569", "ica:1088004"]
    prices = [params for _m, path, params in fake.calls if path == "/prices"]
    assert {p["stores"] for p in prices if not p.get("offers")} == {"ica:1003569", "ica:1088004"}


def test_a_round_continues_across_days_within_the_budget(tmp_path):
    catalog = [_row(s, i) for i in range(500) for s in ("1088004", "1003569")]  # 1000 rows
    store = CatalogStore(tmp_path / "c.sqlite")
    asked = []

    def day():
        fake = FakePrimat(catalog)
        report = _step(store, fake, max_rows=500, reserve_rows=0, offers=False)
        asked.extend(fake.batch_ids)
        return report

    day1 = day()
    assert day1.budget_rows == 500
    assert day1.rows_used <= 500 and not day1.stores_completed
    assert store.rounds()["ica:1003569"]["cursor"] is not None
    assert store.rounds()["ica:1088004"]["started_at"] is None  # One store at a time.
    reports = [day1]
    for _ in range(10):
        reports.append(day())
        if not reports[-1].stores_never_completed:
            break
    assert not reports[-1].stores_never_completed
    assert store.counts()["rows_per_store"] == {"ica:1003569": 500, "ica:1088004": 500}
    assert all(r["completed_at"] and r["rows"] == 500 for r in store.rounds().values())
    # Package details trail the round and are asked once per product,
    # shared by both stores.
    for _ in range(5):
        day()
    assert store.counts()["meta_products"] == 500
    assert len(asked) == len(set(asked)) == 500


def test_budget_respects_rows_already_used_today_and_the_reserve(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    report = _step(store, FakePrimat([_row("1088004", 1)], used=19000), max_rows=19000,
                   reserve_rows=500)
    assert report.budget_rows == 500
    report = _step(store, FakePrimat([_row("1088004", 1)], used=19800), max_rows=19000,
                   reserve_rows=500)
    assert report.budget_rows == 0 and report.rows_used == 0


def test_a_larger_subscription_counts_from_the_next_run(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    for per_day, budget in ((20_000, 19_000), (100_000, 99_000)):
        assert _step(store, FakePrimat([_row("1088004", 1)], per_day=per_day), reserve_rows=1000).budget_rows == budget


def test_package_details_are_looked_up_only_for_food(tmp_path):
    catalog = [_row("1088004", 1), _row("1088004", 2, category="Skönhet > Hår"),
               _row("1088004", 3, category="Barn > Barnmat"), _row("1088004", 4, category="Barn > Blöjor")]
    store = CatalogStore(tmp_path / "c.sqlite")
    fake = FakePrimat(catalog)
    _step(store, fake, max_rows=19000)
    _step(store, fake, max_rows=19000)
    assert sorted(fake.batch_ids) == ["p1", "p3"]


def test_finished_round_removes_products_the_store_no_longer_sells(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    _step(store, FakePrimat([_row("1088004", 1), _row("1088004", 2)]), max_rows=19000)
    report = _step(store, FakePrimat([_row("1088004", 1)]), max_rows=19000)
    assert "ica:1088004" in report.stores_completed and report.rows_removed == 1
    assert store.counts()["rows_per_store"] == {"ica:1088004": 1}


def test_offers_are_read_once_a_day(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    catalog = [_row("1088004", 1, offer=8.0), _row("1088004", 2)]
    fake = FakePrimat(catalog)
    first = _step(store, fake, max_rows=19000)
    second = _step(store, fake, max_rows=19000)
    assert first.offer_rows == 1 and second.offer_rows == 0


def test_a_new_store_leaves_the_others_where_they_were(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    catalog = [_row(s, i) for i in range(400) for s in ("1088004", "1003569")]
    _step(store, FakePrimat(catalog, stores=[STORES[0]]), max_rows=300, reserve_rows=0, offers=False)
    begun = store.rounds()["ica:1088004"]
    assert begun["cursor"]
    report = _step(store, FakePrimat(catalog), max_rows=300, reserve_rows=0, offers=False)
    assert report.stores_completed == ["ica:1088004"]  # Finished before the new store begins.


def test_the_shared_round_is_taken_over_without_reading_anything_again(tmp_path):
    """Stockholm's stores were 40 % read with one cursor when the stores got their own (2026-12-26)."""
    path = tmp_path / "c.sqlite"
    store = CatalogStore(path)

    def day(n):
        return datetime(2026, 12, n, 6, tzinfo=UTC)

    store.upsert_rows([_row("1003569", 1)], day(19))
    store.upsert_rows([_row("1088004", i) for i in range(400)], day(23))
    store.put("round_completed_at", day(20).isoformat())
    store.put("round_started_at", day(22).isoformat())
    store.put("catalog_scope", "ica:1088004")
    store.put("catalog_cursor", "400")
    store.commit()
    store.close()
    store = CatalogStore(path)
    rounds = store.rounds()
    assert rounds["ica:1003569"]["completed_at"] == day(20).isoformat() and not rounds["ica:1003569"]["started_at"]
    assert rounds["ica:1088004"]["cursor"] == "400" and not rounds["ica:1088004"]["completed_at"]
    catalog = [_row("1088004", i) for i in range(500)]
    report = _step(store, FakePrimat(catalog, stores=[STORES[0]]), max_rows=350, reserve_rows=0, offers=False)
    assert report.catalog_rows == 100 and report.rows_removed == 0
    assert store.counts()["rows_per_store"]["ica:1088004"] == 500
    assert store.rounds()["ica:1088004"]["completed_at"]


def test_which_store_is_read_next():
    now = datetime(2026, 12, 27, tzinfo=UTC)
    selected = {"a": "0180", "b": "0180", "c": "1480", "d": "1280"}
    rounds = {"b": {"started_at": now.isoformat()}, "d": {"completed_at": (now - timedelta(days=7)).isoformat()}}

    def ask(first=(), skip=(), at=now):
        return next_store(selected, rounds, first=first, now=at, skip=skip)

    assert ask() == "b"  # Already begun.
    assert ask(first=["c", "0180"]) == "c" and ask(first=["c", "0180"], skip=["c"]) == "b"
    later = now + timedelta(days=24)
    assert ask(first=["0180"], at=later) == "b"  # Owner: Malmö and Lund wait for Stockholm.
    assert ask(at=later) == "d"  # Then prices in use come before new municipalities.
    assert ask(skip=["a", "b", "c"]) == "d" and ask(skip=list(selected)) is None


def test_a_store_that_suddenly_returns_little_keeps_what_it_had(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    lund = [STORES[0]]
    _step(store, FakePrimat([_row("1088004", i) for i in range(100)], stores=lund), max_rows=19000, offers=False)
    before = store.rounds()["ica:1088004"]["completed_at"]
    report = _step(store, FakePrimat([_row("1088004", 1)], stores=lund), max_rows=19000, offers=False)
    assert report.stores_with_too_few_rows == ["ica:1088004"] and report.rows_removed == 0
    assert store.counts()["rows_per_store"] == {"ica:1088004": 100}
    assert store.rounds()["ica:1088004"]["completed_at"] == before


def test_a_store_is_placed_by_its_position_and_not_its_postal_town(tmp_path):
    from grocery_data.app.services import ica_full_stores
    from grocery_data.app.services.municipality_geometry import SCB_URL

    def boundary(code, west, east):
        def part(a, b):
            return {"properties": {"kommunkod": code}, "geometry": {"type": "Polygon", "coordinates": [
                [[a, 59.0], [b, 59.0], [b, 60.0], [a, 60.0], [a, 59.0]]]}}
        payload = json.dumps({"numberMatched": 2, "numberReturned": 2, "crs": {"properties": {"name": "EPSG:4326"}},
                              "features": [part(west, west + .4), part(west + .4, east)]})
        return {"source_url": SCB_URL + "?x", "version": "RegSO_2025", "municipality_code": code, "payload": payload,
                "source_sha256": hashlib.sha256(payload.encode()).hexdigest()}

    asked = []

    async def fetch(code):
        asked.append(code)
        if code == "1480":
            raise OSError("no answer")
        return boundary(code, *{"0180": (17.0, 18.0), "0184": (18.0, 19.0)}[code])

    def load(codes):
        return asyncio.run(ica_full_stores.load_boundaries(codes, tmp_path / "b", fetch=fetch))

    boundaries, missing = load(["0180", "0184", "1480"])
    assert missing == ["1480"] and load(["0180", "0184"])[1] == [] and asked == ["0180", "0184", "1480"]
    rows = [{"chain": "ica", "store_id": s, "city": "Bromma", "coordinates": {"longitude": x, "latitude": 59.5}}
            for s, x in (("1", 18.5), ("2", 17.5), ("3", 18.00001), ("4", 12.0), ("5", None), ("6", 17.40001))]
    chosen, unknown = ica_full_stores.place(rows, boundaries)
    # ICA Aptiten (6) is beside a line inside Stockholm; store 3 is at the municipal boundary.
    assert chosen == {"ica:2": "0180", "ica:6": "0180", "ica:1": "0184"} and unknown == ["ica:3", "ica:5"]


def test_rate_limit_stops_the_day_and_keeps_progress(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    catalog = [_row("1088004", i) for i in range(1000)]
    report = _step(store, FakePrimat(catalog, fail_after=5), max_rows=19000, offers=False)
    assert report.stopped == "quota_exhausted"
    assert store.rounds()["ica:1088004"]["cursor"] is not None
    assert sum(store.counts()["rows_per_store"].values()) > 0


def test_merged_rows_carry_package_and_own_comparison_price(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    _step(store, FakePrimat([_row("1088004", 1, price=25.0), _row("1088004", 2, category="Kök")]),
          max_rows=19000)
    merged = catalog_products(store, store_ids=["ica:1088004"],
                              not_before=datetime.now(UTC) - timedelta(days=14))
    assert len(merged) == 1
    row, fetched_at = merged[0]
    assert row["amount"] == 500 and row["unit"] == "g"
    assert row["comparison"] == {"price": 50.0, "unit": "kg"}  # 25 kr for 500 g
    assert fetched_at.tzinfo is not None
    assert catalog_products(store, store_ids=["ica:1088004"],
                            not_before=datetime.now(UTC) + timedelta(minutes=1)) == []


def test_merged_rows_take_the_plain_shelf_name():
    row = {"name": "Kycklingfilé Fryst 1kg Kronfågel", "brand": "Kronfågel", "price": 95.9}
    meta = {"name": "Kycklingfilé Fryst", "amount": 1000, "unit": "g", "package": "1kg"}
    merged = merge_row(row, meta)
    assert merged["name"] == row["name"]  # the parser reads the size here
    assert merged["shelf_name"] == "Kycklingfilé Fryst"
    assert "shelf_name" not in merge_row(row, {"amount": 1000, "unit": "g"})


def test_food_categories():
    assert is_food_category("Mejeri & Ost > Yoghurt")
    assert not is_food_category("Skönhet > Hår")
    assert not is_food_category(None)
    assert merge_row({"price": 10}, {"amount": 1, "unit": "kg"})["amount"] == 1


def test_scheduler_adds_the_catalog_job_only_when_enabled(monkeypatch):
    from deploy.scripts.start_cron import scheduled_jobs

    monkeypatch.setenv("DEMAND_REFRESH_ENABLED", "true")
    monkeypatch.delenv("PRIMAT_ICA_CATALOG_ENABLED", raising=False)
    assert ("PRIMAT_ICA_CATALOG_CRON", "run_primat_ica_catalog.py") not in scheduled_jobs()
    monkeypatch.setenv("PRIMAT_ICA_CATALOG_ENABLED", "true")
    assert ("PRIMAT_ICA_CATALOG_CRON", "run_primat_ica_catalog.py") in scheduled_jobs()


@pytest.mark.parametrize("value", ["false", ""])
def test_job_does_nothing_when_disabled(monkeypatch, value, capsys):
    import deploy.scripts.run_primat_ica_catalog as job

    monkeypatch.setenv("PRIMAT_ICA_CATALOG_ENABLED", value)
    assert job.main() == 0
    assert "disabled" in capsys.readouterr().out


def test_an_offer_missing_from_the_latest_offer_pass_is_dropped(tmp_path, monkeypatch):

    store = CatalogStore(tmp_path / "c.sqlite")
    day = [datetime(2026, 11, 24, 6, tzinfo=UTC)]
    clock = lambda: day[0]
    on_offer = [_row("1088004", 1, offer=8.0), _row("1088004", 2, offer=5.0)]
    asyncio.run(run_catalog_step(store, FakePrimat(on_offer), cities=["Lund"], max_rows=19000,
                                 sleep=_no_sleep, now=clock))
    asyncio.run(run_catalog_step(store, FakePrimat(on_offer), cities=["Lund"], max_rows=19000,
                                 sleep=_no_sleep, now=clock))  # package details
    day[0] = datetime(2026, 11, 25, 6, tzinfo=UTC)
    still = [_row("1088004", 1, offer=8.0), _row("1088004", 2)]
    fake = FakePrimat(still)
    fake.catalog = still
    # Next day: only the offers pass runs (no budget left for the catalog).
    asyncio.run(run_catalog_step(store, fake, cities=["Lund"], max_rows=200, reserve_rows=0,
                                 sleep=_no_sleep, now=clock))
    merged = {row["product_id"]: row for row, _at in catalog_products(
        store, store_ids=["ica:1088004"], not_before=datetime(2026, 11, 1, tzinfo=UTC))}
    assert merged["p1"]["offer_price"] == 8.0
    assert merged["p2"]["offer_price"] is None


def test_catalog_is_ready_only_after_a_full_round_with_package_details(tmp_path):
    from app.services.primat_ica_catalog import catalog_ready

    store = CatalogStore(tmp_path / "c.sqlite")
    assert not catalog_ready(store, store_ids=["ica:1088004"], min_products=1)
    catalog = [_row("1088004", i) for i in range(3)]
    _step(store, FakePrimat(catalog), max_rows=19000)
    _step(store, FakePrimat(catalog), max_rows=19000)
    assert catalog_ready(store, store_ids=["ica:1088004"], min_products=3)
    assert not catalog_ready(store, store_ids=["ica:1088004"], min_products=4)


def test_catalog_lives_in_the_persistent_price_universe_root(monkeypatch, tmp_path):
    from app.services.primat_ica_catalog import default_catalog_path

    monkeypatch.delenv("PRIMAT_ICA_CATALOG_DB", raising=False)
    monkeypatch.setenv("PRICE_UNIVERSE_CACHE_ROOT", str(tmp_path / "price_universes"))
    assert default_catalog_path() == tmp_path / "price_universes" / "primat-ica-catalog" / "catalog.sqlite"


# Owner decision 2026-12-01: campaigns on Monday and Thursday, the rest to the catalog.
MON_THU = frozenset({0, 3})


def _offer_step(store, when, *, offer_days=MON_THU, max_rows=19000):
    catalog = [_row("1088004", 1, offer=8.0), _row("1088004", 2)]
    return asyncio.run(run_catalog_step(
        store, FakePrimat(catalog), cities=["Lund"], max_rows=max_rows, reserve_rows=0,
        offer_days=offer_days, sleep=_no_sleep, now=lambda: when))


def test_campaigns_are_read_only_on_the_campaign_days(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    days = {d: datetime(2026, 11, 30, 6, 37, tzinfo=UTC) + timedelta(days=d) for d in range(8)}
    read = {d: _offer_step(store, days[d]).offer_rows for d in range(8)}
    # Mon 30/11 and Thu 3/12, then Mon 7/12.
    assert [d for d, rows in read.items() if rows] == [0, 3, 7]


def test_a_missed_campaign_day_is_caught_up_the_next_day(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    monday = datetime(2026, 11, 30, 6, 37, tzinfo=UTC)
    assert _offer_step(store, monday).offer_rows == 1
    # Thursday's run never happened (as on 28/11); Friday reads the campaigns.
    assert _offer_step(store, monday + timedelta(days=4)).offer_rows == 1
    assert _offer_step(store, monday + timedelta(days=5)).offer_rows == 0


def test_the_first_run_reads_campaigns_whatever_the_day(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    tuesday = datetime(2026, 12, 1, 6, 37, tzinfo=UTC)
    assert _offer_step(store, tuesday).offer_rows == 1


def test_a_campaign_pass_cut_short_by_the_quota_continues_the_next_day(tmp_path):
    store = CatalogStore(tmp_path / "c.sqlite")
    catalog = [_row("1088004", i, offer=8.0) for i in range(300)]
    monday = datetime(2026, 11, 30, 6, 37, tzinfo=UTC)

    def step(when, max_rows):
        return asyncio.run(run_catalog_step(
            store, FakePrimat(catalog), cities=["Lund"], max_rows=max_rows, reserve_rows=0,
            offer_days=MON_THU, sleep=_no_sleep, now=lambda: when))

    assert step(monday, 200).offer_rows == 200
    assert store.get("offers_cursor") is not None
    assert step(monday + timedelta(days=1), 19000).offer_rows == 100
    assert store.get("offers_cursor") is None


def test_offer_days_setting():
    from app.services.primat_ica_catalog import parse_offer_days

    assert parse_offer_days("Mon,Thu") == MON_THU
    assert parse_offer_days("monday, thursday") == MON_THU
    assert parse_offer_days("daily") is None
    assert parse_offer_days("") is None
    assert parse_offer_days("Mon,Funday") is None  # unreadable: every day, as before


def test_a_failed_run_is_remembered_after_the_next_success(monkeypatch, tmp_path):
    import json as jsonlib

    from app.services.primat_ica_catalog import StepReport

    import deploy.scripts.run_primat_ica_catalog as job

    path = tmp_path / "pu" / "primat-ica-catalog" / "catalog.sqlite"
    monkeypatch.setenv("PRIMAT_ICA_CATALOG_ENABLED", "true")
    monkeypatch.setenv("PRIMAT_ICA_CATALOG_DB", str(path))
    monkeypatch.setenv("PRICE_UNIVERSE_CACHE_ROOT", str(tmp_path / "pu" / "universes"))
    status = tmp_path / "pu" / "reports" / "operations" / "primat-ica-catalog.json"

    def broken_client():
        raise RuntimeError("network down")

    monkeypatch.setattr(job, "_client", broken_client)
    assert job.main() == 1
    assert jsonlib.loads(status.read_text())["status"] == "failed"

    class Client:
        async def aclose(self):
            return None

    async def step(*_args, **kwargs):
        assert kwargs["offer_days"] == frozenset({0, 3})
        return StepReport(started_at="2026-11-29T06:37:00+00:00")

    monkeypatch.setattr(job, "_client", lambda: (Client(), None))
    monkeypatch.setattr(job, "run_catalog_step", step)
    assert job.main() == 0
    result = jsonlib.loads(status.read_text())
    assert result["status"] == "complete"
    assert result["last_failed_error"] == "RuntimeError" and result["last_failed_at"]
