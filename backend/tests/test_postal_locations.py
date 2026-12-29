"""Geographic eligibility over retained shared artifacts, without network I/O."""
from dataclasses import replace
from math import degrees

import pytest
from app.api import plan
from app.config import Settings
from app.services.postal_locations import lookup_postcode, postal_data
from app.services.price_universe_runtime import PreparedPriceUniverseManager
from fastapi import HTTPException

from backend.tests.test_municipal_runtime import build
from backend.tests.test_price_universe_runtime import NON_FRESHNESS_TEST_MAX_AGE_HOURS
from grocery_data.app.domain.municipality import municipality_name


def test_postal_reference_data_and_unknown_are_explicit():
    lund = lookup_postcode("223 50")
    assert lund["municipality_code"] == "1281"
    assert lund["distance_basis"] == "postcode_reference_point"
    assert lookup_postcode("21120")["municipality_name"] == "Malmö"
    assert lookup_postcode("99999")["status"] == "unknown_postcode"
    with pytest.raises(ValueError, match="fem siffror"):
        lookup_postcode("ab22350")
    for rows in postal_data()["postcodes"].values():
        for lat, lon, code in rows:
            assert 54 < lat < 70 and 10 < lon < 25
            assert municipality_name(code)


@pytest.mark.asyncio
@pytest.mark.parametrize(("distance", "expected"), [(9.999, "eligible"), (10.001, "outside_coverage")])
async def test_ten_km_gate_does_not_round_outside_store_inside(monkeypatch, distance, expected):
    manager = PreparedPriceUniverseManager()
    prepared = await build(manager, "Lund", "22350", ["own:hemkop:test"])
    location = lookup_postcode("22350")
    store = prepared.stores[0].model_copy(update={
        "latitude": location["latitude"] + degrees(distance / 6371.0088),
        "longitude": location["longitude"],
    })
    manager.activate(replace(prepared, stores=(store,)))
    monkeypatch.setattr(plan, "GLOBAL_PREPARED_PRICE_UNIVERSES", manager)
    monkeypatch.setattr(plan, "get_settings", lambda: Settings(max_price_age_hours=NON_FRESHNESS_TEST_MAX_AGE_HOURS))

    async def areas():
        return {"municipalities": [{"municipality_code": "1281", "name": "Lund", "postal_code": "22350", "available": True}]}

    monkeypatch.setattr(plan, "available_municipalities", areas)
    result = await plan.shopping_location("223 50")
    assert result["status"] == expected
    assert result["nearest_distance_km"] == pytest.approx(distance)
    if expected == "eligible":
        assert result["area_postal_code"] == "22350"
        assert result["contexts"][0]["distance_km"] == pytest.approx(distance)
    # Online fulfillment's warehouse must never make this postcode eligible.
    warehouse = store.model_copy(update={"latitude": location["latitude"], "price_context_type": "online_fulfillment", "pickup_options": ()})
    manager.activate(replace(prepared, stores=(warehouse,)))
    assert (await plan.shopping_location("22350"))["status"] == "unavailable"


@pytest.mark.asyncio
async def test_a_municipality_without_a_list_yet_is_served_by_the_shops_nearby(monkeypatch):
    """Solna is in operation before any shop there has a whole catalogue; Stockholm's shops are around the corner."""
    from app.services import municipal_runtime, price_universe_runtime

    manager = PreparedPriceUniverseManager()
    prepared = await build(manager, "Lund", "22350", ["own:hemkop:test"])
    location = lookup_postcode("22350")
    manager.activate(replace(prepared, stores=(prepared.stores[0].model_copy(update={
        "latitude": location["latitude"], "longitude": location["longitude"]}),)))
    monkeypatch.setattr(plan, "GLOBAL_PREPARED_PRICE_UNIVERSES", manager)
    monkeypatch.setattr(price_universe_runtime, "GLOBAL_PREPARED_PRICE_UNIVERSES", manager)
    monkeypatch.setattr(plan, "get_settings", lambda: Settings(max_price_age_hours=NON_FRESHNESS_TEST_MAX_AGE_HOURS))
    monkeypatch.setattr(municipal_runtime, "refresh_scopes", lambda: [
        {"city": "Solna", "municipality_code": location["municipality_code"], "postal_code": "16900"},
        {"city": "Lund", "municipality_code": "0000", "postal_code": "22350"}])
    result = await plan.shopping_location("22350")
    assert (result["status"], result["area_name"], result["municipality_available"]) == ("eligible", "Lund", False)
    # Only towns with prices are named.
    assert municipal_runtime.no_shops_near(plan.get_settings()).endswith("Just nu finns Smako i Lund.")


@pytest.mark.asyncio
async def test_postal_endpoint_does_not_fallback_for_unknown_or_invalid():
    assert (await plan.shopping_location("99999"))["status"] == "unknown_postcode"
    with pytest.raises(HTTPException) as error:
        await plan.shopping_location("22!350")
    assert error.value.status_code == 422


@pytest.mark.asyncio
async def test_a_person_outside_the_towns_is_told_which_towns_there_are(monkeypatch):
    """The texts named Lund and Malmö by hand, and would have been wrong the day Stockholm opened."""
    from app.api import store_map
    from app.services import municipal_runtime, store_operations

    def towns(*names):
        monkeypatch.setattr(municipal_runtime, "refresh_scopes", lambda: [{"city": name, "municipality_code": "0000"} for name in names])

    said = "Vi har inga butiker med priser nära det postnumret än. Just nu finns Smako i {}."
    for names, words in ((["Lund"], "Lund"), (["Lund", "Malmö"], "Lund och Malmö"), (["Lund", "Malmö", "Stockholm"], "Lund, Malmö och Stockholm"),
                         ([str(n) for n in range(7)], "7 kommuner")):
        towns(*names)
        assert municipal_runtime.no_shops_near(plan.get_settings()) == said.format(words)
        assert store_operations.municipalities(plan.get_settings()) == tuple(names)
    towns("Lund", "Malmö", "Stockholm")
    assert (await plan.shopping_location("99999"))["message"] == said.format("Lund, Malmö och Stockholm")
    with pytest.raises(HTTPException) as error:
        await store_map._location("99999")
    assert error.value.detail == said.format("Lund, Malmö och Stockholm")


def test_no_page_names_the_towns_by_hand():
    from pathlib import Path

    static = Path(plan.__file__).resolve().parents[1] / "static"
    for name in ("next/core.js", "next/map.js", "admin.js"):
        text = (static / name).read_text(encoding="utf-8")
        assert "Lund och Malmö" not in text and "Lund eller Malmö" not in text, name
