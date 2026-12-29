"""Ordinary prices remembered from a Hemköp shop's campaigns (owner decision 2026-12-29). Synthetic rows."""
import pytest
from app.models import Store
from app.providers.hemkop_ordinary_prices import HemkopOrdinaryPriceProvider

from backend.tests.test_ica_ordinary_prices import Campaigns
from grocery_data.app.domain.campaign_validity import is_remembered_price, remembered_price_label
from grocery_data.app.services.hemkop_shown_prices import remember
from grocery_data.tests.test_hemkop_shown_prices import CREAM, offers, row, the_range


def shop(identity="4138", **changes):
    return Store(**{"store_id": f"context:hemkop:{identity}", "name": "Hemköp Test", "chain": "hemkop", "city": "Solna",
                    "physical_store_external_id": identity, "price_context_type": "physical_store",
                    "coverage": "offers_only", **changes})


@pytest.fixture
def database(tmp_path):
    path = offers(tmp_path / "offers.sqlite", ("4138", "2026-03-01", [row()]), ("4190", "2026-03-01", [row()]))
    remember(path, the_range(tmp_path / "range.sqlite", **{CREAM: {}}))
    return path


async def test_the_price_is_the_shops_own_and_says_when_it_was_seen(database):
    provider = HemkopOrdinaryPriceProvider(Campaigns(shop()), database=database)
    assert [s.store_id for s in await provider.find_stores("17145")] == ["context:hemkop:4138"]
    (cream,) = await provider.get_store_products("context:hemkop:4138")
    assert (cream.name, cream.price, cream.effective_price, cream.offers) == ("Vispgrädde 36%", 16.98, 16.98, [])
    assert (cream.package_quantity, str(cream.sale_model), cream.chain) == (500, "fixed_package", "hemkop")
    assert is_remembered_price(cream) and remembered_price_label(cream) == "Ordinarie pris, sett 1/3"
    evidence = cream.source_provenance
    assert (evidence.provider_store_id, evidence.source_snapshot_id) == ("4138", "4138-2026-03-01")
    assert (evidence.retailer_product_id, evidence.retailer_id_namespace) == (CREAM, "hemkop:public-product")


async def test_a_shop_with_its_own_range_keeps_that(database):
    web = shop("4190", store_id="own:hemkop:4190", source_store_id="4190", price_context_type="online_fulfillment",
               coverage="full_online_catalog")
    provider = HemkopOrdinaryPriceProvider(Campaigns(shop("4190"), shop(), listed=[web]), database=database)
    assert {s.store_id for s in await provider.find_stores("17145")} == {"own:hemkop:4190", "context:hemkop:4138"}
    assert not await provider.get_store_products("context:hemkop:4190")
