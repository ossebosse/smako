"""A shop that says it is temporarily closed is an answer, not a failed fetch (Norrtull, Gamlestaden 2026-12)."""
import html
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from grocery_data.app.connectors.coop.client import CoopClient
from grocery_data.app.connectors.coop.municipality_inventory import (
    offers_only_in_leaflet,
    temporarily_closed,
)
from grocery_data.app.services import coop_offer_job as job
from grocery_data.collection_queue_cli import judge
from grocery_data.tests.test_coop_municipality import inventory
from grocery_data.tests.test_coop_offer_job import closed_source

NOW = datetime(2026, 12, 27, 10, tzinfo=UTC)


def page(*headings, notices=None, **fields):
    """A shop's page as Coop sends it: the notices, the page's own data and the site's settings."""
    notices = json.dumps({"alerts": [{"heading": h, "details": "<p>På grund av en brand</p>"} for h in headings]}
                         if notices is None else notices)
    shop = {"storeID": 2801, "name": "Coop Norrtull", "ledgerAccountNumber": 16021, "apiKey": "must-not-survive", **fields}
    return (f'<div aria-label="Varningar" data-react-component="HeaderAlerts" data-react-props="{html.escape(notices)}"></div>'
            f'<script class="js-serverData initial-query-data" type="application/json">'
            f'{json.dumps({"model": {"currentPage": shop}})}</script>')


async def fetched(text):
    """What the collection gets to read: the client keeps only the facts it needs from the page."""
    def answer(_request):
        return httpx.Response(200, text=text, headers={"content-type": "text/html"})

    async with httpx.AsyncClient(base_url="https://www.coop.se", transport=httpx.MockTransport(answer)) as http:
        payload = (await CoopClient(client=http)._get("/butiker-erbjudanden/coop/coop-norrtull/", kind="store_page")).payload
    assert b"must-not-survive" not in payload and b"brand" not in payload
    return payload


async def test_only_the_shops_own_notice_closes_it():
    for closed in (page("Coop Norrtull är tillfälligt stängd"),
                   page("Ändrade öppettider", "Coop  Norrtull är tillfälligt stängd")):
        assert temporarily_closed(await fetched(closed), "Coop Norrtull")
    for other in (page("Coop Odenplan är tillfälligt stängd"), page("Coop Norrtull har ändrade öppettider"), page(),
                  page(notices=[1]), page(notices={"alerts": [{"heading": None}, 3]})):
        assert not temporarily_closed(await fetched(other), "Coop Norrtull")


async def test_only_the_shops_own_page_says_that_its_campaigns_are_in_the_leaflet():
    assert offers_only_in_leaflet(await fetched(page(disableStoreOfferListing=True)), "016021")
    for other in (page(disableStoreOfferListing=False), page(), page(disableStoreOfferListing=True, ledgerAccountNumber=16020)):
        assert not offers_only_in_leaflet(await fetched(other), "016021")
    assert not offers_only_in_leaflet(await fetched(page(disableStoreOfferListing=True)), None)


@pytest.mark.parametrize("concept", ["Coop", "Stora Coop"])
async def test_a_closed_shop_loses_its_prices_until_it_opens(tmp_path, monkeypatch, concept):
    from grocery_data.scripts import collect_coop_physical_offers as collector

    inv = inventory("1281", "Lund")
    inv["stores"] = [r for r in inv["stores"] if r["store"]["external_id"] == "3839"]
    inv["stores"][0]["store"]["source_fields"]["concept"] = concept
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps(inv), encoding="utf8")
    env = {"COOP_MUNICIPAL_OFFERS_ROOT": str(tmp_path / "durable"), "COOP_MUNICIPAL_OFFERS_ENABLED": "true",
           "COOP_MUNICIPALITY_CODE": "1281", "COOP_MUNICIPAL_INVENTORY": str(seed), "REFRESH_CITY": "Lund"}
    answer, clock = "partial_candidate", NOW

    async def collect(inv, selected, output):
        output.mkdir()
        (output / "sources").mkdir()
        row = {"store_id": "3839", "status": answer, "observed_at": clock.isoformat(), "qualification": {"shared_blockers": []}}
        if answer == "partial_candidate":
            closed_source(output / "own.sqlite", "3839")
            job.write(output / "sources/3839-extracted.json", {"failures": [], "products": [
                {"offers": [{"valid_from": "2026-12-21", "valid_to": "2027-01-31"}]}]})
        elif answer == "failed":
            row = {"store_id": "3839", "status": "failed", "error_type": "TimeoutError"}
        else:
            row.pop("qualification")
        return {"stores": [row]}

    monkeypatch.setattr(collector, "collect", collect)

    async def run(now):
        nonlocal clock
        clock = now
        result = await job.run_offer_job(environment=env, now=now)
        assert result["status"] == "completed"
        state = job.read(job.location(*job.configuration(env)))
        inputs = job.source_inputs(city="Lund", environment=env)
        return (result, state["selection"]["stores"][0], len(inputs["coop_offer_sources"]),
                [r["store"]["external_id"] for r in inputs["coop_syd_base_inventory"]["stores"]])

    _, row, offers, base = await run(NOW)
    assert (offers, base) == (1, ["3839"]) and "closed" not in row
    before = job.source_plan(environment=env, now=NOW)["fingerprint"]

    answer = "temporarily_closed"
    later = NOW + timedelta(days=4)
    result, row, offers, base = await run(later)
    assert (offers, base) == (0, []) and row["failed_attempts"] == 0 and not row.get("problem")
    assert judge(result)["status"] == "ok" and judge(result)["facts"]["answers"] == {"3839": True}
    assert job.source_plan(environment=env, now=later)["fingerprint"] != before
    # It is asked again on the ordinary mornings, not every few minutes.
    assert datetime.fromisoformat(row["next_fetch_at"]) > later + timedelta(hours=1)

    answer = "failed"
    _, row, offers, base = await run(later + timedelta(days=4))
    assert (offers, base) == (0, []) and row["failed_attempts"] == 1

    answer = "partial_candidate"
    _, row, offers, base = await run(later + timedelta(days=8))
    assert (offers, base) == (1, ["3839"]) and "closed" not in row

    # Its campaigns are in the PDF leaflet only: answered, not failed, and what was read before keeps its own dates.
    answer = "leaflet_only"
    result, row, offers, base = await run(later + timedelta(days=12))
    assert (offers, base) == (1, ["3839"]) and row["failed_attempts"] == 0 and not row.get("problem")
    assert judge(result)["status"] == "ok" and judge(result)["facts"]["answers"] == {"3839": True}
