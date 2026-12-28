"""Coop's new campaign service (2026-12-09), from real public responses of 2026-12-17."""
import copy
import gzip
import json
from datetime import date
from pathlib import Path

import pytest

from grocery_data.app.connectors.coop import CoopParser, viingx_offers
from grocery_data.app.connectors.coop.browser import CoopBrowserOffersTransport
from grocery_data.app.connectors.coop.connector import CoopRowApprovedOfferConnector
from grocery_data.app.connectors.coop.structured_offers import (
    bind_captures,
    capture_public_response,
    confirmed_empty_response,
)
from grocery_data.app.domain import RawBatch, RawFetch, SourceStore
from grocery_data.app.services.offer_rows import qualify_rows

FIXTURE = json.loads(gzip.decompress(
    (Path(__file__).parent / "fixtures/coop-viingx-20261217.json.gz").read_bytes()))
STORES = ("2696", "3813", "3656")  # Stora Coop Lund, Mårtenstorget, Vildgåsen


class Response:
    def __init__(self, url, data, status=200):
        self.url, self.data, self.status = url + "?api-version=v1", data, status

    async def json(self):
        return self.data


async def captured(source, *, offers=None, store_info=None):
    store, captures = SourceStore.model_validate(source["store"]), []
    info = source["store_response"]
    answer = source["offers_response"]
    # The offers may arrive before the store response.
    await capture_public_response(Response(answer["url"], answer["data"] if offers is None else offers), store, captures)
    await capture_public_response(Response(info["url"], store_info or info["data"]), store, captures)
    return store, bind_captures(captures)


async def read(account, *, cards=None, **changes):
    source = FIXTURE[account]
    store, captures = await captured(source, **changes)
    payload = CoopBrowserOffersTransport._sanitized_payload(
        [{"ariaLabel": c["aria_label"], "href": c["href"]} for c in (source["cards"] if cards is None else cards)],
        declared_total=None, store=store, structured_responses=captures)
    document = RawFetch(chain="coop", store_external_id=account, kind="rendered_offers_page", method="GET",
                        url=source["page_url"], fetched_at=source["observed_at"], http_status=200,
                        content_type="application/json", payload=payload, connector_version="test")
    parsed = CoopParser().parse_catalog(RawBatch(chain="coop", documents=(document,)), ["raw:viingx"], store)
    approved, evidence = qualify_rows(parsed, store=store, observed_at=document.fetched_at)
    return parsed, approved, evidence


def offer_of(data, heading):
    return next(o for o in data["categories"][0]["offers"] if o["offerHeading"] == heading)


@pytest.mark.asyncio
@pytest.mark.parametrize("account", STORES)
async def test_real_response_gives_campaigns_for_large_and_small_shops(account):
    parsed, approved, evidence = await read(account)
    data = FIXTURE[account]["offers_response"]["data"]
    assert not parsed.failures and not evidence["shared_blockers"]
    assert len(parsed.products) == sum(len(o["articles"]) for o in data["categories"][0]["offers"])
    assert approved.products
    for product in approved.products:
        offer = product.offers[0]
        assert product.gtin is None and product.regular_price is None  # A material number is not a barcode.
        assert product.source_fields["source_variant_namespace"] == "coop:material-number"
        assert offer.price and offer.valid_from <= date(2026, 12, 17) <= offer.valid_to


@pytest.mark.asyncio
async def test_prices_limits_weights_and_members_are_the_printed_ones():
    _, approved, _ = await read("2696")
    by_name = {p.name: p for p in approved.products}
    chicken, salmon, mince = by_name["Kycklingbröstfilé"], by_name["Laxfilé"], by_name["Blandfärs"]
    assert (chicken.offers[0].price, chicken.offers[0].quantity, chicken.offers[0].max_quantity) == (79, 2, 2)
    assert chicken.offers[0].member_only and chicken.package_quantity == 450
    assert salmon.offers[0].price == 129 and salmon.sale_unit == "kg" and salmon.average_weight_kg == 1
    assert str(mince.offers[0].price) == "69.9" and not mince.offers[0].member_only


@pytest.mark.asyncio
async def test_loose_weight_is_sold_by_the_kilo_without_an_invented_package():
    _, approved, _ = await read("2696")
    onion = next(p for p in approved.products if p.name == "Gul Lök")
    assert onion.source_fields["purchase_terms"]["purchase_form"] == "loose_weight" and onion.sale_unit == "kg"


@pytest.mark.asyncio
async def test_percent_ladder_and_deposit_offers_never_become_a_price():
    parsed, approved, _ = await read("3813")
    approved_ids = {p.external_product_id for p in approved.products}
    percent = [p for p in parsed.products if p.offers[0].type.value == "percent_discount"]
    assert percent and all(p.offers[0].price is None and p.external_product_id not in approved_ids for p in percent)
    parsed, approved, _ = await read("2696")
    approved_ids = {p.external_product_id for p in approved.products}
    held = [p for p in parsed.products if {"tiered_price_steps_requires_review", "deposit_amount_unverified"}
            & set(p.source_fields["purchase_blockers"])]
    assert held and not approved_ids & {p.external_product_id for p in held}


@pytest.mark.asyncio
async def test_member_price_needs_the_role_and_the_printed_card_to_agree():
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    for category in data["categories"]:
        for offer in category["offers"]:
            if offer["offerHeading"] == "Färsk laxfilé":
                offer["dealRole"] = ["FS"]
    _, approved, evidence = await read("2696", offers=data)
    assert not evidence["shared_blockers"] and approved.products
    assert "Laxfilé" not in {p.name for p in approved.products}


@pytest.mark.asyncio
async def test_unreviewed_kind_of_offer_holds_back_only_itself():
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    for category in data["categories"]:
        for offer in category["offers"]:
            if offer["offerHeading"] == "Blandfärs":
                offer["termStyle"] = offer["priceTerm"]["termStyle"] = "futureStyle"
    _, approved, evidence = await read("2696", offers=data)
    assert not evidence["shared_blockers"] and approved.products
    assert "Blandfärs" not in {p.name for p in approved.products}


@pytest.mark.asyncio
async def test_three_for_two_is_kept_without_a_price_and_stops_nothing_else():
    """Stora Coop Stadion and Jägersro, 2026-12-17: one clothing offer emptied both shops."""
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    for category in data["categories"]:
        for offer in category["offers"]:
            if offer["offerHeading"] == "Blandfärs":
                offer.update(offerRulesText="", termStyle="buyXPayY", discountType="SET_DISCOUNT", priceTerm={
                    "termStyle": "buyXPayY", "discountType": "SET_DISCOUNT", "unitOfMeasure": "st",
                    "buyQuantityOfMeasure": 3, "payQuantityOfMeasure": 2, "claim": "Billigaste på köpet"})
    cards = [c for c in FIXTURE["2696"]["cards"] if "Blandfärs" not in c["aria_label"]]
    assert len(cards) == len(FIXTURE["2696"]["cards"]) - 1  # The page prints no price card for it.
    parsed, approved, evidence = await read("2696", offers=data, cards=cards)
    assert not evidence["shared_blockers"] and "Laxfilé" in {p.name for p in approved.products}
    held = [p for p in parsed.products if p.name == "Blandfärs"]
    assert held and all("buy_x_pay_y_variant_prices_unverified" in p.source_fields["purchase_blockers"]
                        and p.offers[0].price is None for p in held)
    assert "Blandfärs" not in {p.name for p in approved.products}


@pytest.mark.asyncio
async def test_a_written_rule_holds_back_only_its_own_offer():
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    for category in data["categories"]:
        for offer in category["offers"]:
            if offer["offerHeading"] == "Blandfärs":
                offer["offerRulesText"] = "Gäller vid köp för minst 300 kr."
    _, approved, evidence = await read("2696", offers=data)
    assert not evidence["shared_blockers"] and "Laxfilé" in {p.name for p in approved.products}
    assert "Blandfärs" not in {p.name for p in approved.products}


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"siteId": 1263}, {"id": 3813}, {"ledgerAccountNumber": "106430"}])
async def test_another_shops_site_number_stops_the_source(change):
    parsed, approved, evidence = await read(
        "2696", store_info={**FIXTURE["2696"]["store_response"]["data"], **change})
    assert not parsed.products and not approved.products and evidence["shared_blockers"]


@pytest.mark.asyncio
async def test_offers_from_another_site_or_a_missing_card_stop_the_source():
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    data["categories"][0]["offers"][3]["siteId"] = "1263"
    for changes in ({"offers": data}, {"cards": FIXTURE["2696"]["cards"][:-1]}):
        _, approved, evidence = await read("2696", **changes)
        assert not approved.products and evidence["shared_blockers"]


async def test_unknown_field_is_named_and_its_text_never_saved():
    """Owner decision 2026-12-22: codes are kept to review the field by, free text never is."""
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    offer_of(data, "Blandfärs").update(activationRequired="private text", newLabel="A1", newFlag=True)
    _, captures = await captured(FIXTURE["2696"], offers=data)
    assert "private text" not in str(captures)
    assert offer_of(captures[0]["data"], "Blandfärs")["unreviewedFields"] == [
        {"field": "offer.activationRequired", "value": "str[12]"}, {"field": "offer.newFlag", "value": True},
        {"field": "offer.newLabel", "value": "A1"}]


@pytest.mark.asyncio
async def test_a_shop_without_campaigns_is_confirmed_only_by_its_own_empty_answer():
    store, captures = await captured(FIXTURE["3656"], offers={"categories": []})
    assert confirmed_empty_response(captures, store)
    parsed, _, evidence = await read("3656", offers={"categories": []}, cards=[])
    assert not parsed.products and not parsed.failures and not evidence["shared_blockers"]
    wrong = [{**captures[0], "source_url": viingx_offers.offers_url(1681)}]
    assert not confirmed_empty_response(wrong, store)
    assert not confirmed_empty_response([{k: v for k, v in captures[0].items() if k != "site_evidence"}], store)


@pytest.mark.parametrize("label", ["1", ["1"]])  # The service sends a list of codes.
async def test_the_keyhole_label_does_not_hide_the_shops_campaigns(label):
    """2026-12-21: one labelled offer stopped every campaign in three Stora Coop shops."""
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    before, approved, _ = await read("2696")
    data["categories"][0]["offers"][0]["nutritionCode"] = label
    parsed, labelled, _ = await read("2696", offers=data)
    assert not parsed.failures and len(parsed.products) == len(before.products)
    assert len(labelled.products) == len(approved.products) > 0


@pytest.mark.parametrize("field,value", [
    ("nutritionCode", "2"), ("nutritionCode", 1), ("newCondition", "Handla för 500 kr"), ("newCondition", {"min": 500})])
async def test_an_unreviewed_field_holds_back_only_its_own_offer(field, value):
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    _, approved, _ = await read("2696")
    ids = {str(o.source_payload["source_offer_id"]).split("-")[1] for p in approved.products for o in p.offers}
    number = next(iter(ids))
    changed = [o for c in data["categories"] for o in c["offers"] if str(o["offerId"]) == number]
    for offer in changed:
        offer[field] = value
    parsed, left, evidence = await read("2696", offers=data)
    assert not parsed.failures
    held = {p.external_product_id for p in approved.products} - {p.external_product_id for p in left.products}
    assert held and all(f"-{number}-" in i for i in held) and left.products
    blockers = [b for d in evidence["decisions"] for b in d["blockers"]]
    assert "unreviewed_public_offer_field" in blockers
    record = next(o.source_payload["source_record"] for p in parsed.products for o in p.offers
                  if o.source_payload["source_record"].get("unreviewedFields"))
    assert record["unreviewedFields"] == [{"field": "offer." + field, "value": viingx_offers.shape(value)}]


async def test_an_offer_without_its_media_code_holds_back_only_itself():
    """2026-12-26: one cheese without the field stopped three Stora Coop shops in Göteborg."""
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    _, approved, _ = await read("2696")
    number = next(str(o.source_payload["source_offer_id"]).split("-")[1] for p in approved.products for o in p.offers)
    for offer in (o for c in data["categories"] for o in c["offers"] if str(o["offerId"]) == number):
        del offer["mediaCode"]
    parsed, left, _ = await read("2696", offers=data)
    held = {p.external_product_id for p in approved.products} - {p.external_product_id for p in left.products}
    assert not parsed.failures and left.products
    assert held and all(f"-{number}-" in i for i in held)


async def test_an_offer_that_names_no_goods_holds_back_only_itself():
    """2026-12-26: one coffee campaign without articles hid 86 others in each of the same three shops."""
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    _, approved, _ = await read("2696")
    number = next(str(o.source_payload["source_offer_id"]).split("-")[1] for p in approved.products for o in p.offers)
    for offer in (o for c in data["categories"] for o in c["offers"] if str(o["offerId"]) == number):
        offer["articles"] = []
    parsed, left, _ = await read("2696", offers=data)
    held = {p.external_product_id for p in approved.products} - {p.external_product_id for p in left.products}
    assert not parsed.failures and left.products
    assert held and all(f"-{number}-" in i for i in held)
    empty = [p for p in parsed.products if p.source_fields["source_variant_id"] is None]
    assert len(empty) == 1 and {"exact_variant_unverified", "unreviewed_public_offer_field"} <= set(
        empty[0].source_fields["purchase_blockers"])


@pytest.mark.parametrize("part,field", [
    ("article", "materialId"), ("article", "onlineName"), ("article", "unitOfMeasurement"),
    ("article", "valueOfMeasurement"), ("offer", "dealRole"), ("offer", "isPil"), ("offer", "offerHeading")])
@pytest.mark.parametrize("copies", [1, 2])
async def test_an_offer_without_a_usual_field_holds_back_only_itself(part, field, copies):
    """2026-12-28: loose sweets without an article number hid every campaign in three Stora Coop shops."""
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    _, approved, _ = await read("2696")
    single = {str(o["offerId"]) for o in data["categories"][0]["offers"] if len(o["articles"]) == 1}
    number = next(n for p in approved.products for o in p.offers
                  if (n := str(o.source_payload["source_offer_id"]).split("-")[1]) in single)
    for offer in (o for c in data["categories"] for o in c["offers"] if str(o["offerId"]) == number):
        if part == "offer":
            del offer[field]
        else:
            del offer["articles"][0][field]
            # Two unnumbered goods in one campaign are two goods, not the same one twice.
            offer["articles"] = [dict(offer["articles"][0]) for _ in range(copies if field == "materialId" else 1)]
    parsed, left, _ = await read("2696", offers=data)
    assert not parsed.failures
    held = {p.external_product_id for p in approved.products} - {p.external_product_id for p in left.products}
    assert len(held) == 1 and f"-{number}-" in next(iter(held))
    assert {p.external_product_id for p in left.products} < {p.external_product_id for p in approved.products}
    records = [o.source_payload["source_record"] for p in parsed.products for o in p.offers
               if o.source_payload["source_record"].get("unreviewedFields")]
    assert len(records) == (copies if field == "materialId" else 1)
    assert records[0]["unreviewedFields"] == [{"field": f"{part}.{field}", "value": "missing"}]


async def test_an_offer_without_dates_or_price_still_stops_the_shop():
    for field in ("validityStart", "priceTerm"):
        data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
        for offer in (c["offers"][0] for c in data["categories"][:1]):
            del offer[field]
        parsed, left, _ = await read("2696", offers=data)
        assert parsed.failures and not left.products


def test_a_changed_response_still_stops_the_shop():
    for change in ({"newPart": 1}, {"categories": [{"name": "Alla", "count": 0, "offers": [], "rule": "x"}]}):
        data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"]) | change
        with pytest.raises(ValueError, match="schema review"):
            viingx_offers.sanitized_response(data)
    data = copy.deepcopy(FIXTURE["2696"]["offers_response"]["data"])
    data["categories"][0]["offers"][0]["dealRole"] = "MF"
    with pytest.raises(ValueError, match="schema review"):
        viingx_offers.sanitized_response(data)


async def retained(account, *, external_id, ledger, offers=None, site_ledger=None):
    """The shop's own page as fetched, for a shop whose leaflet Coop has switched off."""
    source = copy.deepcopy(FIXTURE[account])
    source["store"].update(external_id=external_id, physical_store_external_id=external_id)
    source["store"]["source_fields"].update(ledger_account_number=ledger, disable_store_offers_flyer=True)
    info = source["store_response"]
    info["url"] = info["url"].rsplit("/", 1)[0] + "/" + ledger
    info["data"].update(id=external_id, ledgerAccountNumber=site_ledger or ledger)
    store, captures = await captured(source, offers=offers)
    document = RawFetch(chain="coop", store_external_id=external_id, kind="rendered_offers_page", method="GET",
                        url=source["page_url"], fetched_at=source["observed_at"], http_status=200,
                        content_type="application/json", connector_version="test",
                        payload=json.dumps({"structured_offers": captures[0] if captures else None}).encode())
    batch = RawBatch(chain="coop", documents=(document,))
    return CoopRowApprovedOfferConnector(store=store, locator=batch, offers=batch), store


@pytest.mark.parametrize("external_id,ledger", [("57", "016042"), ("3720", "036002"), ("3831", "106443")])
async def test_a_shop_with_a_switched_off_leaflet_gives_its_own_pages_campaigns(external_id, ledger):
    """Owner decision 2026-12-27, for every such shop: Minneberg, Liljegatan and Djupadal among them."""
    connector, store = await retained("3813", external_id=external_id, ledger=ledger)
    assert connector.catalog_eligible(store)


async def test_a_switched_off_leaflet_gives_no_prices_from_another_shops_answer():
    connector, store = await retained("3813", external_id="57", ledger="016042", site_ledger="016058")
    assert not connector.catalog_eligible(store)
