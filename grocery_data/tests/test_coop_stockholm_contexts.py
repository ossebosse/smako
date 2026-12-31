"""Owner decisions 2026-12-21 and 2026-12-30: the Coop shops' webshops, and Stockholm's in parallel."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from grocery_data import __main__ as cli
from grocery_data.app.domain import coop_syd_base as table
from grocery_data.app.domain.enums import Chain
from grocery_data.app.services.coop_refresh_configuration import (
    COOP_STORE_WEBSHOP_CONTEXT_IDS,
    assess_coop_refresh_configuration,
)

STOCKHOLM = {"016041", "016170", "030500", "035000", "252700", "256600"}


SHOPS = table.read_table()["shops"]


def test_every_assignment_is_what_coop_itself_says_about_that_shop() -> None:
    """The shop's ledger account is the webshop's id, or the pickup search names the webshop at its address.

    One shop has the owner's word instead: Hus & Trädgård in Skellefteå, 100 metres from Sörböle.
    """
    assert [row["store_id"] for row in SHOPS if row.get("owner_decision")] == ["2477"]
    assert table.assignments("2482")["2477"] == ("231700", "231300")
    assert len(SHOPS) == len({row["store_id"] for row in SHOPS})
    skane = {row["municipality_code"] for row in SHOPS if row["pickup_store_id"] == table.SOURCE_CONTEXT_ID}
    assert skane == {"1280", "1281", "1283", "1290"} and not any(table.webshops(code) for code in skane)

    def plain(text):
        return re.sub(r"\W", "", text).casefold()

    for row in SHOPS:
        if row["ledger_account_number"] != row["pickup_store_id"] and not row.get("owner_decision"):
            assert plain(row["store_address"]) == plain(row["pickup_address"]), row["store_name"]
            assert row["store_name"].startswith(("Stora Coop", "Coop Forum")), "a small shop never borrows prices"
        if row["pickup_store_id"] != table.SOURCE_CONTEXT_ID:
            assert table.WEBSHOP_SEARCH[row["pickup_store_id"]] == row["search"]


def test_a_municipality_collects_each_of_its_webshops_once_and_none_of_skanes() -> None:
    assert table.webshops("2480") == ("231400", "232400")  # Tomtebo is served by Ersboda's.
    assert table.assignments("2480")["3516"] == ("235660", "231400")
    assert table.webshops("1283") == table.webshops("1281") == table.webshops("0140") == table.webshops(None) == ()
    assert table.assignments("1283")["3852"] == ("105710", "730400")
    assert table.policy_version("1290") == "stora-coop-syd-base-v1" and table.policy_version("2480") == "coop-own-webshop-base-v1"
    # Kristinedal's position is 10 m from a border inside Jönköping; it was looked up on 2026-12-31.
    assert table.assignments("0680")["1853"] == ("075600", "075600")
    assert cli._coop_online_contexts_for_city("Umeå") == ("231400", "232400")
    assert cli._coop_online_contexts_for_city("Helsingborg") == ()  # Lund and Malmö collect Coop Online Syd.
    assert cli._coop_online_discovery_city("252500", "Göteborg") == "Hisings Backa"


def test_the_reviewed_webshops_are_the_only_additions() -> None:
    assert STOCKHOLM < set(COOP_STORE_WEBSHOP_CONTEXT_IDS) and len(COOP_STORE_WEBSHOP_CONTEXT_IDS) == 63
    every = ",".join(["730400", *COOP_STORE_WEBSHOP_CONTEXT_IDS])
    ok = assess_coop_refresh_configuration(
        {"COOP_ALLOW_FULL_CRAWL": "true", "COOP_ONLINE_CONTEXT_IDS": every}
    )
    assert ok.valid and ok.context_id == "730400"
    for ids, code in [
        (every + ",016142", "coop_online_context_allowlist_too_broad"),
        ("016041", "coop_online_context_not_allowlisted"),
    ]:
        bad = assess_coop_refresh_configuration(
            {"COOP_ALLOW_FULL_CRAWL": "true", "COOP_ONLINE_CONTEXT_IDS": ids}
        )
        assert not bad.valid and bad.diagnostic_code == code


def test_stockholm_maps_to_six_contexts_and_lund_keeps_one() -> None:
    assert set(cli._coop_online_contexts_for_city("Stockholm")) == STOCKHOLM
    assert cli._coop_online_contexts_for_city("Lund") == ("730400",)
    assert cli._coop_online_context_for_city("Malmö") == "730400"
    with pytest.raises(ValueError, match="more than one"):
        cli._coop_online_context_for_city("Stockholm")
    assert cli._coop_online_discovery_city("030500", "Stockholm") == "Vällingby"
    assert cli._coop_online_discovery_city("016170", "Stockholm") == "Spånga"
    assert cli._coop_online_discovery_city("730400", "Lund") == "Lund"


@pytest.mark.parametrize(("value", "expected"), [("", 3), ("1", 1), ("7", 7)])
def test_parallel_contexts_is_bounded(monkeypatch, value, expected) -> None:
    monkeypatch.setenv("COOP_ONLINE_PARALLEL_CONTEXTS", value)
    assert cli._coop_online_parallel_contexts() == expected


@pytest.mark.parametrize("value", ["0", "8", "many"])
def test_parallel_contexts_rejects_out_of_bounds(monkeypatch, value) -> None:
    monkeypatch.setenv("COOP_ONLINE_PARALLEL_CONTEXTS", value)
    with pytest.raises(ValueError):
        cli._coop_online_parallel_contexts()


def test_plan_schedules_one_basket_target_per_city() -> None:
    targets, _ = cli._collect_all_plan(
        ["Stockholm", "Lund", "Malmö"], selected_chains=frozenset({Chain.COOP})
    )
    baskets = [(city, roles) for chain, city, roles in targets if roles == ("basket",)]
    assert baskets == [("Stockholm", ("basket",)), ("Lund", ("basket",))]


async def _run(monkeypatch, tmp_path: Path, *, parallel: str, requested: str | None = None,
               hemkop: tuple = ()):
    monkeypatch.setenv("COOP_ONLINE_PARALLEL_CONTEXTS", parallel)
    active = {"now": 0, "peak": 0}
    seen: list[tuple[str, str]] = []

    class Engine:
        def dispose(self) -> None:
            return None

    class Collector:
        def __init__(self, *_args) -> None:
            return None

        async def collect_area(self, connector, area, **kwargs):
            active["now"] += 1
            active["peak"] = max(active["peak"], active["now"])
            await asyncio.sleep(0.01)
            active["now"] -= 1
            seen.append((connector.context_id, area.city))
            metrics = SimpleNamespace(products_parsed=1, request_count=1,
                                      model_dump=lambda mode: {})
            return SimpleNamespace(snapshot_id="s", scope_key=kwargs["scope_key"],
                                   status=SimpleNamespace(value="healthy"), promoted=True,
                                   stores=[1], metrics=metrics, warnings=[],
                                   source_policy_audit=None)

    monkeypatch.setattr(cli, "_runtime", lambda: (
        SimpleNamespace(raw_snapshot_root=tmp_path / "raw"), Engine(), object()))
    monkeypatch.setattr(cli, "_collect_all_plan", lambda cities, *, selected_chains: (
        [(Chain.COOP, "Stockholm", ("basket",)), (Chain.COOP, "Lund", ("basket",))], []))
    monkeypatch.setattr(cli, "_hemkop_collect_all_contexts", lambda *_: (list(hemkop), [], 0))
    monkeypatch.setattr(cli.HemkopConnector, "for_exact_full_collection",
                        lambda ctx, policy: SimpleNamespace(context_id=ctx))
    monkeypatch.setattr(cli, "_review_target_skip", lambda *_a, **_k: None)
    monkeypatch.setattr(cli, "_exact_collection_connector",
                        lambda chain, context_id: SimpleNamespace(context_id=context_id))
    monkeypatch.setattr(cli, "collection_policy_audit",
                        lambda connector: SimpleNamespace(store_allowlist=(connector.context_id,)))
    monkeypatch.setattr(cli, "_last_known_good", lambda *_a: {})
    monkeypatch.setattr(cli, "GroceryCollector", Collector)
    args = SimpleNamespace(city=["Stockholm", "Lund"], chain=[Chain.COOP.value, Chain.HEMKOP.value],
                           context_store_id=requested, no_promote=False)
    report, code = await cli._run_collect_all(args)
    return report, code, seen, active["peak"]


async def test_stockholm_contexts_run_side_by_side_and_lund_once(monkeypatch, tmp_path) -> None:
    report, code, seen, peak = await _run(monkeypatch, tmp_path, parallel="3")
    assert code == 0
    assert sorted(ctx for ctx, _city in seen) == sorted([*STOCKHOLM, "730400"])
    assert ("030500", "Vällingby") in seen and ("730400", "Lund") in seen
    assert peak == 3
    rows = [r for r in report["results"] if r.get("context_store_id") in STOCKHOLM]
    assert {r["city"] for r in rows} == {"Stockholm"}
    assert {r["context_name"] for r in rows} >= {"Coop Hagastaden", "Stora Coop Spånga"}


async def test_one_at_a_time_when_configured(monkeypatch, tmp_path) -> None:
    *_, peak = await _run(monkeypatch, tmp_path, parallel="1")
    assert peak == 1


@pytest.mark.parametrize("context_id", [*sorted(STOCKHOLM), "231400"])
def test_promotion_needs_no_lund_pickup_evidence_for_reviewed_webshops(context_id) -> None:
    """The hook demanded 730400 evidence, so no Stockholm catalogue could be promoted."""
    from grocery_data.app.services.coop_online_context_activation import (
        activate_promoted_coop_online_context,
    )

    snapshot = SimpleNamespace(chain="coop", coverage="full_online_catalog",
                               scope_key=f"coop:online:{context_id}", id="s")
    assert activate_promoted_coop_online_context(None, snapshot) is None


@pytest.mark.parametrize("scope", ["coop:online:730400", "coop:online:999999", "stockholm"])
def test_every_other_coop_scope_still_requires_evidence(monkeypatch, scope) -> None:
    from grocery_data.app.services import coop_online_context_activation as module

    calls = []
    monkeypatch.setattr(module.CoopOnlineContextActivationService, "activate",
                        lambda self, snapshot_id: calls.append(snapshot_id))
    module.activate_promoted_coop_online_context(None, SimpleNamespace(
        chain="coop", coverage="full_online_catalog", scope_key=scope, id="s"))
    assert calls == ["s"]


async def test_hemkop_stores_do_not_wait_for_coop_but_run_one_at_a_time(monkeypatch, tmp_path) -> None:
    """Stockholm: Coop then Hemköp in sequence would pass the two-hour child limit."""
    targets = tuple(
        (SimpleNamespace(store_external_id=i, physical_store_id=i, grocery_context_id=i,
                         scope_key=f"stockholm:hemkop:{i}", roles=("basket",), city="Stockholm"), None)
        for i in ("4127", "4190"))
    report, code, seen, peak = await _run(monkeypatch, tmp_path, parallel="1", hemkop=targets)
    assert code == 0 and peak == 2  # one Coop and one Hemköp, never two Hemköp
    order = [ctx for ctx, _city in seen]
    assert order.index("4190") < len(order) - 1  # finished before the last Coop webshop
    assert {r["context_store_id"] for r in report["results"] if r["chain"] == "hemkop"} == {"4127", "4190"}
