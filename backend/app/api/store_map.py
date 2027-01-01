"""The map of shops near a postcode, their campaigns and recipes for each item."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Literal

from app.config import get_settings
from app.models.personal import ExtraNeed, PrivateModel
from app.models.recipe import Recipe
from app.services import (
    campaign_images,
    campaign_prices,
    campaign_recipes,
    external_recipes,
    linked_recipe_costs,
    missing_prices,
    recipe_costs,
    store_map,
)
from app.services.price_universe_runtime import GLOBAL_PREPARED_PRICE_UNIVERSES
from app.services.staples import STAPLES
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import Field

router = APIRouter(prefix="/api/store-map", tags=["store map"])
_POSTCODE = r"^\d{3}\s?\d{2}$"
_SHARED_SECONDS = 60


class MapRequest(PrivateModel):
    postal_code: str = Field(pattern=_POSTCODE)
    choices: store_map.MapChoices = Field(default_factory=store_map.MapChoices)
    shopping: store_map.Shopping = Field(default_factory=store_map.Shopping)


class StoreRequest(MapRequest):
    store_id: str = Field(min_length=1, max_length=200)


class OfferRequest(StoreRequest):
    product_id: str = Field(min_length=1, max_length=200)
    servings: int = Field(default=2, ge=1, le=recipe_costs.LARGEST_SERVINGS)
    at_home: list[Literal[*STAPLES]] = Field(default_factory=list, max_length=len(STAPLES))
    sort: Literal["fit", "price"] = "fit"


def _prepared(postal_code):
    prepared = GLOBAL_PREPARED_PRICE_UNIVERSES.get_for_request(re.sub(r"\s", "", postal_code), {})
    if prepared is None:
        raise HTTPException(503, "Det finns inga priser för det området just nu. Försök igen om en stund.")
    return prepared


async def _location(postal_code):
    from app.api.plan import shopping_location

    found = await shopping_location(re.sub(r"\s", "", postal_code))
    if found["status"] != "eligible" or not found.get("contexts"):
        raise HTTPException(404, found.get("message") or "Vi har inga butiker med priser nära det postnumret än.")
    return found


async def _prepared_near(postal_code):
    """The prices of the area the postcode belongs to; 222 25 uses the same area as 223 50."""
    return _prepared((await _location(postal_code))["area_postal_code"])


def _private(response):
    response.headers["Cache-Control"] = "private, no-store"


class OverviewRequest(PrivateModel):
    choices: store_map.MapChoices = Field(default_factory=store_map.MapChoices)
    shopping: store_map.Shopping = Field(default_factory=store_map.Shopping)


@router.post("")
async def map_of_stores(payload: MapRequest, request: Request, response: Response):
    _private(response)
    return await _shops_near(await _location(payload.postal_code), payload, request)


@router.post("/all")
async def all_stores(payload: OverviewRequest, request: Request, response: Response):
    """Every shop Smako has prices for, for a map opened without a postcode (owner request 2026-12-19).

    Each shop carries its area's postcode, which the shop's own requests use.
    The person's position, when they share it, stays in the browser.
    """
    _private(response)
    if payload != OverviewRequest():
        return await _every_shop(payload, request)
    # Most visitors have not chosen anything and get the same answer, and the page asks twice at a
    # visit; it takes over a second with 35 municipalities (2026-12-29). Choices are never kept.
    state = request.app.state
    if not hasattr(state, "every_shop"):
        state.every_shop, state.every_shop_lock = (None, 0.0, None), asyncio.Lock()
    async with state.every_shop_lock:
        lists = (store_map.today(), tuple(p.universe.universe_id for p in GLOBAL_PREPARED_PRICE_UNIVERSES.active_universes()))
        shared, until, answer = state.every_shop
        if shared != lists or time.monotonic() >= until:
            answer = await _every_shop(payload, request)
            if answer["recipes_ready"]:
                state.every_shop = (lists, time.monotonic() + _SHARED_SECONDS, answer)
        return answer


async def _every_shop(payload, request):
    from app.api.plan import available_municipalities

    areas, stores, ready = [], [], True
    for area in (await available_municipalities())["municipalities"]:
        if not area["available"] or not area["postal_code"]:
            continue
        try:
            found = await _shops_near(await _location(area["postal_code"]), payload, request, store_map.overview)
        except HTTPException:
            continue  # An area without prices just now is left out; the others are shown.
        areas.append({key: found[key] for key in ("area_postal_code", "area_name", "latitude", "longitude")}
                     | {"stores": len(found["stores"])})
        # A shop near the border can be in two areas: it is shown once. The distance was from the
        # area's middle, not from the person, so it is left out.
        seen = {row["store_id"] for row in stores}
        stores += [row | {"postal_code": found["area_postal_code"], "distance_km": None}
                   for row in found["stores"] if row["store_id"] not in seen]
        ready = ready and found["recipes_ready"]
    return {"areas": areas, "stores": stores, "recipes_ready": ready}


async def _shops_near(place, payload, request, markers=store_map.shops):
    prepared = _prepared(place["area_postal_code"])
    if not getattr(request.app.state, "store_map_tasks", None):  # Otherwise it is already on its way.
        await asyncio.to_thread(campaign_recipes.prepare, prepared, get_settings())
    rows = await asyncio.to_thread(markers, prepared, place["contexts"], payload.choices, payload.shopping)
    distances = {c["context_id"]: c["distance_km"] for c in place["contexts"]}
    from app.services.municipal_runtime import distance_to_store

    for row in rows:
        row["distance_km"] = distances.get(row["store_id"])
        if row["distance_km"] is None and row["latitude"] is not None:
            from types import SimpleNamespace

            spot = SimpleNamespace(latitude=row["latitude"], longitude=row["longitude"], price_context_type="physical_store")
            row["distance_km"], _ = distance_to_store(spot, place["latitude"], place["longitude"])
    rows.sort(key=lambda r: (r["distance_km"] is None, r["distance_km"] or 0, r["name"]))
    return {
        "area_postal_code": place["area_postal_code"], "area_name": place["area_name"],
        "latitude": place["latitude"], "longitude": place["longitude"], "stores": rows,
        "recipes_ready": campaign_recipes.current(prepared) is not None,
    }


@router.post("/store")
async def store_offers(payload: StoreRequest, response: Response):
    _private(response)
    prepared = await _prepared_near(payload.postal_code)
    store = next((s for s in prepared.stores if s.store_id == payload.store_id), None)
    if store is None:
        raise HTTPException(404, "Butiken finns inte i listan längre. Ladda om kartan.")
    with_recipes, others = await asyncio.to_thread(store_map.offers_in, prepared, store.store_id, payload.choices, payload.shopping)
    return {"store_id": store.store_id, "name": store.name, "logo": store_map.logo_of(store),
            "offers": with_recipes, "others": others[:store_map.MAX_OTHER_OFFERS], "others_total": len(others),
            "recipes_ready": campaign_recipes.current(prepared) is not None}


@router.post("/recipes")
async def offer_recipes(payload: OfferRequest, response: Response):
    _private(response)
    prepared = await _prepared_near(payload.postal_code)
    found = await asyncio.to_thread(store_map.recipes_for, prepared, payload.store_id, payload.product_id,
                                    payload.choices, payload.servings, payload.shopping,
                                    at_home=payload.at_home, sort=payload.sort)
    if found is None:
        raise HTTPException(404, "Kampanjen gäller inte längre. Ladda om butiken.")
    found["external"] = external_recipes.links_for(found["ingredients"], payload.choices, on_date=store_map.today())
    return found


class ListRow(PrivateModel):
    name: str = Field(min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=8)
    quantity: float = Field(gt=0, le=1_000_000)


class PickedItem(PrivateModel):
    store_id: str = Field(min_length=1, max_length=200)
    product_key: str = Field(pattern=r"^[a-f0-9]{32}$")


class ListRequest(PrivateModel):
    """The shopping list of a week whose shops only have campaign prices in Smako."""

    postal_code: str = Field(pattern=_POSTCODE)
    choices: store_map.MapChoices = Field(default_factory=store_map.MapChoices)
    store_ids: list[str] = Field(min_length=1, max_length=200)
    rows: list[ListRow] = Field(max_length=400)
    recipe_ids: list[str] = Field(default_factory=list, max_length=21)
    recipes: list[Recipe] = Field(default_factory=list, max_length=21)  # The person's own.
    extras: list[ExtraNeed] = Field(default_factory=list, max_length=200)
    picks: list[PickedItem] = Field(default_factory=list, max_length=21)


@router.post("/campaign-prices")
async def campaign_prices_for_list(payload: ListRequest, request: Request, response: Response):
    """What the goods on the list that are on campaign in the person's shops cost; the others have no price."""
    _private(response)
    prepared = await _prepared_near(payload.postal_code)
    if not getattr(request.app.state, "store_map_tasks", None):
        await asyncio.to_thread(campaign_recipes.prepare, prepared, get_settings())
    return await asyncio.to_thread(
        campaign_prices.prices, prepared, get_settings(), payload.rows, recipe_ids=payload.recipe_ids, recipes=payload.recipes,
        extras=payload.extras, picks=payload.picks, store_ids=payload.store_ids, choices=payload.choices)


@router.post("/external-recipes")
async def recipes_on_other_sites(payload: OfferRequest, response: Response):
    """The recipes from other sites for an item, with ingredients and price where they are read ahead of time."""
    _private(response)
    prepared = await _prepared_near(payload.postal_code)

    def work():
        product = store_map.campaign_product(prepared, payload.store_id, payload.product_id)
        if product is None:
            return None
        return external_recipes.with_prices(
            prepared, get_settings(), product, store_map._best_offer(product, store_map.today()),
            store_map.foods_of(prepared, product, payload.choices), payload.choices, payload.servings,
            payload.shopping, at_home=payload.at_home, sort=payload.sort, on_date=store_map.today())

    found = await asyncio.to_thread(work)
    if found is None:
        raise HTTPException(404, "Kampanjen gäller inte längre. Ladda om butiken.")
    return found


class LinkedRequest(OfferRequest):
    url: str = Field(min_length=12, max_length=2000)


@router.post("/linked-recipe")
async def linked_recipe(payload: LinkedRequest, request: Request, response: Response):
    """Ingredients, portions, time and price of one recipe on another site, read because the person asked."""
    from app.api import personal

    _settings, _plans, owner = personal.context(request, response)
    if not external_recipes.listed(payload.url):
        raise HTTPException(404, "Receptet finns inte i listan längre. Ladda om varan.")
    prepared = await _prepared_near(payload.postal_code)
    product = store_map.campaign_product(prepared, payload.store_id, payload.product_id)
    if product is None:
        raise HTTPException(404, "Kampanjen gäller inte längre. Ladda om butiken.")

    def read():
        draft = personal.read_draft(payload.url, owner, lambda: prepared, payload.choices)
        # A dish that goes against the person's choices cannot be added, so it gets no price.
        price = None if draft["checks"]["contains"] else linked_recipe_costs.price(
            prepared, get_settings(), draft, product, store_map._best_offer(product, store_map.today()),
            payload.choices, payload.servings, payload.shopping, at_home=payload.at_home)
        if price is not None:
            missing_prices.count(get_settings(), draft, price["missing"])
        return external_recipes.read_card(draft, price, payload.servings)

    return await asyncio.to_thread(read)


@router.get("/image")
async def offer_image(store: str = Query(min_length=1, max_length=200), item: str = Query(min_length=1, max_length=200)):
    """The item's picture, fetched once from the retailer and then served from here."""
    for prepared in GLOBAL_PREPARED_PRICE_UNIVERSES.active_universes():
        product = await asyncio.to_thread(_campaign_product, prepared, store, item)
        address = campaign_images.address_for(prepared.universe.universe_id, product) if product is not None else None
        if address and (path := await campaign_images.fetch(address)) is not None:
            return FileResponse(path, headers={
                "Cache-Control": "public, max-age=604800", "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'"})
    return Response(status_code=404, headers={"Cache-Control": "public, max-age=600"})


def _campaign_product(prepared, store, item):
    # Every municipality is asked until one has the shop, so nothing but the item itself is read.
    position = prepared.position_of.get((store, item))
    product = prepared.universe.products[position] if position is not None else None
    return product if product is not None and campaign_recipes.has_campaign_ahead(product) else None
