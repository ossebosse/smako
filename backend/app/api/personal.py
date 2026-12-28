"""Owned guest workspace, bound to the existing HttpOnly capability."""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Literal

from app.api.beta_ops import _require_same_origin
from app.api.plan import (
    _pending_plan_job,
    _plan_actor_hash,
    _plan_jobs,
    _planner_admission_key,
    _run_personal_thread,
    _run_personal_work,
    _store,
    _with_current_deadline,
    _with_release,
    warm_personal,
)
from app.config import get_settings
from app.models.personal import (
    FoodChoices,
    FoodChoicesWrite,
    PantryItem,
    PantryWrite,
    PersonalMutation,
    PersonalPlanning,
    PortionLimits,
    ProductGenericQuery,
    ProfileWrite,
    Protein,
    ShoppingWrite,
    Staple,
    TasteProfile,
    VariationWrite,
)
from app.models.recipe import Recipe
from app.services.personal_planner import PersonalPlanner
from app.services.personal_policy import (
    PolicyConflict,
    interpret_profile,
    interpretation,
    is_nonfood,
    pantry_checks,
)
from app.services.personal_store import PersonalConflict, PersonalStore, available_items
from app.services.plan_store import PlanNotFoundError, PlanOwnerMismatchError, PlanReadOnlyError
from app.services.price_universe_runtime import GLOBAL_PREPARED_PRICE_UNIVERSES
from app.services.store_map import MapChoices, Shopping
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

router = APIRouter(prefix="/api/personal", tags=["private planning"])
# core.js recognises exactly this text and says more when it knows why.
LOST_PLAN = "Den här matplanen går inte att ändra just nu."


@router.get("/nutrition-references")
def nutrition_references():
    from app.services.nutrition_reference import reference_data, reference_options

    data = reference_data()
    return {
        "version": data["content_version"],
        "options": reference_options(),
        "source": data["source"],
        "license": data["license"],
    }


class TextInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=2000)


def context(request, response):
    settings = get_settings()
    _require_same_origin(request, settings)
    response.headers["Cache-Control"] = "private, no-store"
    store = _store(request)
    return settings, store, _plan_actor_hash(request, settings)


def public_state(state, request=None, profile=None):
    from app.api.account import status
    from app.services.plan_variation import variation_settings

    return {
        "revision": state["revision"],
        "profile": state["profile"],
        "food_choices": state.get("food_choices"),
        "items": available_items(state),
        "reservations": state["reservations"],
        "events": state["events"],
        "ledger": state.get("ledger", []),
        "shopping_items": state.get("shopping_items", []),
        "shopping_common": state.get("shopping_common", []),
        "shopping_initialized": "shopping_items" in state,
        "account": status(request),
        "variation": variation_settings(state).model_dump(),
        "pantry_checks": pantry_checks(
            state["items"], profile or TasteProfile.model_validate(state["profile"] or {})
        ),
    }


@router.get("/state")
def state(request: Request, response: Response, plan_id: str | None = Query(default=None, min_length=1, max_length=64)):
    """``plan_known`` tells a page that keeps ``plan_id`` whether this person can still change it."""
    _settings, plans, owner = context(request, response)
    found = public_state(PersonalStore(plans).read(owner), request)
    if plan_id is not None:
        try:
            plans.get_owned(plan_id, owner_actor_hash=owner)
            found["plan_known"] = True
        except (PlanNotFoundError, PlanOwnerMismatchError, PlanReadOnlyError):
            found["plan_known"] = False
    return found


@router.post("/interpret-profile")
def profile_interpret(payload: TextInput, request: Request, response: Response):
    context(request, response)
    return interpret_profile(payload.text)


@router.put("/shopping-list")
def shopping_update(payload: ShoppingWrite, request: Request, response: Response):
    _settings, plans, owner = context(request, response)
    return public_state(PersonalStore(plans).update_shopping(owner, payload.revision, payload.items), request)


@router.get("/shopping-suggestions")
def shopping_suggestions(request: Request, response: Response, q: str = "", postal_code: str = "22350"):
    from app.services.product_search import ProductSearchRequest
    from app.services.shopping_list import generic_suggestions, price_free_products, typed_amount

    settings, _plans, _owner = context(request, response)
    if len(q) > 120:
        raise HTTPException(422, "Sökningen får vara högst 120 tecken.")
    try:
        search = ProductSearchRequest(query=q or "mjölk", postal_code=postal_code, limit=20)
        prepared = GLOBAL_PREPARED_PRICE_UNIVERSES.get_for_request(search.postal_code, {})
        generic = generic_suggestions(q, prepared.product_search_index.postings if prepared is not None else None)
    except ValueError as exc:
        raise HTTPException(422, "Kontrollera varunamn, mängd och postnummer.") from exc
    if prepared is None:
        return {"generics": generic, "products": [], "status": "no_area_data"}
    products = []
    usual = counted = None
    if len(q.strip()) >= 2:
        # The package size most goods with this name are sold in, so a typed
        # name without an amount can still be added with one tap.
        from app.services.generic_items import counted_amount, curated_name, usual_amount
        typed, amount, unit, packages = typed_amount(q)
        if unit == "st":
            # Pieces and packages in the unit the shops sell the goods in.
            counted = counted_amount(prepared, typed, amount, packages=packages)
            if counted:
                counted = {"query": typed.strip(), "count": amount, "packages": packages, **counted}
        if amount is None and typed.strip():
            usual = usual_amount(prepared, typed)
            if usual:
                usual = {"query": typed.strip(), **usual}
        # The first curated generic is the closest meaning of a broad query.
        # Rank its existing exact matches first, then retain the original matches.
        # This changes suggestions only, never basket candidate eligibility.
        searches = []
        if generic:
            preferred = generic[0]["query"]
            if amount is not None:
                preferred += f" {amount:g} {unit}"
            if preferred.casefold() != q.strip().casefold():
                searches.append(search.model_copy(update={"query": preferred}))
        searches.append(search)
        now = datetime.now(UTC)

        def found(searches):
            return [row for one in searches for row in prepared.product_search_index.search(
                one, now=now, stale_hours=settings.max_price_age_hours,
                warning_hours=settings.price_age_warning_hours)["results"]]

        rows = found(searches)
        if not rows and len(typed.strip()) >= 2:
            # No package holds just that amount, or the shops write "Gurka" and not gurkor.
            names = dict.fromkeys([curated_name(typed) or typed.strip(), typed.strip()])
            rows = found([search.model_copy(update={"query": name}) for name in names])
        products = price_free_products({"results": rows})
    return {"generics": generic, "products": products, "usual": usual, "counted": counted, "status": "available",
            "identity_rule": "verified_gtin_and_package; otherwise separate source identity"}


@router.post("/product-generic")
def product_generic(payload: ProductGenericQuery, request: Request, response: Response):
    """The generic an exact choice falls under, checked as the planner checks it."""
    from app.services.product_search import ProductSearchRequest
    from app.services.shopping_list import classify_products, falls_under

    context(request, response)
    try:
        search = ProductSearchRequest(query=payload.query, postal_code=payload.postal_code)
    except ValueError as exc:
        raise HTTPException(422, "Kontrollera varunamn och postnummer.") from exc
    prepared = GLOBAL_PREPARED_PRICE_UNIVERSES.get_for_request(search.postal_code, {})
    if prepared is None:
        raise HTTPException(409, "Vi har inga varor för det här postnumret än.")
    if payload.generic is not None:
        generic = payload.generic.model_dump()
        if not falls_under(prepared, payload.product_keys, generic):
            raise HTTPException(422, f"Produkten hör inte till {generic['query']}. Lägg till den som en egen rad.")
        return {"generic": generic}
    generic = classify_products(prepared, payload.query, payload.product_keys)
    if generic is None:
        raise HTTPException(422, "Produkten kunde inte placeras under en generisk vara. "
                                 "Sök med ett bredare varunamn eller lägg till en generisk vara.")
    return {"generic": {"query": generic["query"], "properties": generic["properties"]},
            "name": generic["name"]}


@router.post("/same-product")
def same_product(payload: ProductGenericQuery, request: Request, response: Response):
    """The same product sold under another identity in other chains, for the user to confirm."""
    from app.services.generic_items import same_product_index
    from app.services.product_search import _CHAIN_LABELS, ProductSearchRequest
    from app.services.shopping_list import falls_under

    context(request, response)
    try:
        search = ProductSearchRequest(query=payload.query, postal_code=payload.postal_code)
    except ValueError as exc:
        raise HTTPException(422, "Kontrollera varunamn och postnummer.") from exc
    prepared = GLOBAL_PREPARED_PRICE_UNIVERSES.get_for_request(search.postal_code, {})
    if prepared is None:
        raise HTTPException(409, "Vi har inga varor för det här postnumret än.")
    index = prepared.product_search_index
    stores = {store.store_id: store for store in prepared.stores}
    generic = payload.generic.model_dump() if payload.generic is not None else None
    rows = []
    for key in same_product_index(prepared).others(payload.product_keys)[:7]:
        if generic is not None and not falls_under(prepared, [key], generic):
            continue
        product = prepared.universe.products[index.groups[key][0]]
        chains = sorted({_CHAIN_LABELS.get(stores[p.store_id].chain, stores[p.store_id].chain)
                         for p in (prepared.universe.products[i] for i in index.groups[key]) if p.store_id in stores})
        brand = product.brand or ""
        name = product.name if brand.casefold() in product.name.casefold() else f"{brand} {product.name}".strip()
        rows.append({"product_key": key, "display_name": name[:200], "chains": chains})
    return {"products": rows}


@router.post("/interpret-extra")
def extra_interpret(payload: TextInput, request: Request, response: Response):
    context(request, response)
    from app.services.shopping_list import parse_quantity
    try:
        query, quantity, unit = parse_quantity(payload.text)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {
        "query": query,
        **({"quantity": quantity, "unit": unit} if quantity is not None else {}),
        "properties": interpretation(query),
        "food": not is_nonfood(query),
        "confirmed": False,
    }


class LinkInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(max_length=2000)
    # The person's area: "1 burk" is counted from the packages sold there.
    postal_code: str | None = Field(default=None, pattern=r"^\d{3}\s?\d{2}$")
    # Mina matval: the answer says which lines go against them and which are unclear.
    choices: FoodChoices | None = None


_LINK_WINDOW_SECONDS = 600
_LINK_LIMIT = 20
_link_reads: dict[str, list[float]] = {}


def _throttle_link_reads(owner: str) -> None:
    """At most a few page reads per person; each one fetches another site."""
    import time

    now = time.monotonic()
    recent = [t for t in _link_reads.get(owner, []) if now - t < _LINK_WINDOW_SECONDS]
    if len(recent) >= _LINK_LIMIT:
        raise HTTPException(429, "Du har hämtat många recept på kort tid. Försök igen om en stund.",
                            headers={"Retry-After": str(_LINK_WINDOW_SECONDS)})
    recent.append(now)
    _link_reads[owner] = recent
    if len(_link_reads) > 10000:
        for key in [k for k, times in _link_reads.items() if not times or now - times[-1] >= _LINK_WINDOW_SECONDS]:
            _link_reads.pop(key, None)


def read_draft(url, owner, area, choices=None):
    """Read one recipe page for ``owner``; ``area()`` gives the prices "1 burk" is counted from, or None."""
    import logging

    from app.services import recipe_link_import

    try:
        recipe_link_import.checked_url(url)
    except recipe_link_import.LinkImportError as exc:
        raise HTTPException(422, str(exc)) from exc
    _throttle_link_reads(owner)
    try:
        draft = recipe_link_import.draft_from_link(url)
    except recipe_link_import.LinkImportError as exc:
        raise HTTPException(422, str(exc)) from exc
    prepared = area()
    if prepared is not None:
        from app.services.generic_items import one_package

        recipe_link_import.fill_packs(draft, lambda name, smallest: one_package(prepared, name, smallest=smallest))
    if choices is not None:
        from app.services.external_recipes import check_draft

        draft["checks"] = check_draft(draft, choices)
    # Pilot measurement without the link or the person: site and line counts only.
    logging.getLogger(__name__).info(
        "recipe link draft site=%s lines=%d prefilled=%d counts=%s",
        draft["source"]["site"], draft["lines"], draft["prefilled"], json.dumps(draft["counts"], sort_keys=True),
    )
    return draft


@router.post("/recipe-from-link")
def recipe_from_link(payload: LinkInput, request: Request, response: Response):
    """A draft of a recipe on a recipe site: ingredients and portions, never the method."""
    _settings, _plans, owner = context(request, response)

    def area():
        if not payload.postal_code:
            return None
        try:
            return GLOBAL_PREPARED_PRICE_UNIVERSES.get_for_request(payload.postal_code.replace(" ", ""), {})
        except ValueError:
            return None

    choices = None
    if payload.choices is not None:
        from app.services.store_map import MapChoices

        choices = MapChoices(**payload.choices.model_dump(exclude={"cooking"}))
    return read_draft(payload.url, owner, area, choices)


class SuggestionQuery(BaseModel):
    """What the person has chosen so far: a saved plan, or recipes not planned yet."""

    model_config = ConfigDict(extra="forbid")
    postal_code: str = Field(pattern=r"^\d{3}\s?\d{2}$")
    choices: MapChoices = Field(default_factory=MapChoices)
    shopping: Shopping = Field(default_factory=Shopping)
    plan_id: str | None = Field(default=None, min_length=1, max_length=64)
    recipe_ids: list[str] = Field(default_factory=list, max_length=21)
    recipes: list[Recipe] = Field(default_factory=list, max_length=21)
    servings: int = Field(default=2, ge=1, le=8)
    meal_type: Literal["dinner", "breakfast", "snack"] = "dinner"
    at_home: list[Staple] = Field(default_factory=list, max_length=14)
    skip: list[str] = Field(default_factory=list, max_length=200)
    count: int = Field(default=6, ge=1, le=12)
    mixed: bool = True
    # Dishes for ``count`` empty meals, by the week's own rules, instead of a list to choose from.
    fill: bool = False
    distribution: dict[Protein, Annotated[int, Field(ge=0, le=7)]] = Field(default_factory=dict)
    # Only dishes of this kind, for a meal the person has said what it should be (Alternativ D).
    protein: Protein | None = None
    # A meal of the plan that is to be swapped: the suggestions fit the others.
    swap_slot: str | None = Field(default=None, min_length=1, max_length=64)
    likes: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(default_factory=list, max_length=30)
    limits: PortionLimits = Field(default_factory=PortionLimits)
    organic_percent: float = Field(default=0, ge=0, le=100)
    use_pantry: bool = True
    popularity_floor: int | None = Field(default=None, ge=1, le=5)
    varied: bool = False


@router.post("/suggestions")
async def suggestions(payload: SuggestionQuery, request: Request, response: Response):
    """Dishes that fit beside the chosen ones, with what each costs to add (owner decision 2026-12-22)."""
    from app.api.store_map import _prepared_near
    from app.services import campaign_recipes, recipe_costs
    from app.services.meal_suggestions import Week, suggest
    from app.services.member_rewards import member_choices

    settings, plans, owner = context(request, response)
    prepared = await _prepared_near(payload.postal_code)
    await asyncio.to_thread(campaign_recipes.prepare, prepared, settings)

    def work():
        state = PersonalStore(plans).read(owner)
        recipes, dinners, stores, skip = list(payload.recipes), list(payload.recipes), (), list(payload.skip)
        if payload.plan_id:
            try:
                plan = plans.get_owned(payload.plan_id, owner_actor_hash=owner).plan
            except (PlanNotFoundError, PlanOwnerMismatchError, PlanReadOnlyError) as exc:
                raise HTTPException(404, LOST_PLAN) from exc
            for slot in plan.personal.slots if plan.personal else ():
                if slot.recipe and slot.id == payload.swap_slot:
                    skip += [slot.recipe.design.base_id] if slot.recipe.design else []
                elif slot.recipe:
                    recipes.append(slot.recipe)
                    dinners += [slot.recipe] if slot.meal_type == "dinner" else []
            stores = tuple(s.store_id for s in plan.optimized_basket.stores) if plan.optimized_basket else ()
        if payload.recipe_ids:
            known = recipe_costs.by_identity(payload.servings)
            if missing := [i for i in payload.recipe_ids if i not in known]:
                raise HTTPException(422, f"{len(missing)} av recepten finns inte längre. Ladda om sidan.")
            recipes += [known[i] for i in payload.recipe_ids]
            dinners += [known[i] for i in payload.recipe_ids if "dinner" in known[i].design.meal_types]
        # What other plans have reserved is not free; this plan's own part is counted by the suggestions.
        pantry = [PantryItem.model_validate({**{k: v for k, v in item.items() if k not in {"reserved", "available"}},
                                             "quantity": item["available"]})
                  for item in available_items(state, plan_id=payload.plan_id)] if payload.use_pantry else []
        return suggest(prepared, payload.choices, week=Week(tuple(recipes), tuple(dinners), stores), servings=payload.servings,
                       shopping=payload.shopping, pantry=pantry, at_home=payload.at_home, meal_type=payload.meal_type,
                       disliked=member_choices(plans, owner)[1], skip=skip, count=payload.count, mixed=payload.mixed,
                       fill=payload.fill, protein=payload.protein, distribution=payload.distribution, likes=payload.likes, limits=payload.limits,
                       organic_percent=payload.organic_percent, varied=payload.varied,
                       popularity_floor=payload.popularity_floor, settings=settings)

    return await asyncio.to_thread(work)


@router.get("/pantry-use")
def pantry_use(request: Request, response: Response, name: str = ""):
    """Which unit recipes use for a name, and whether a row typed with it is enough for them."""
    context(request, response)
    if not name.strip() or len(name) > 120:
        raise HTTPException(422, "Skriv varans namn, högst 120 tecken.")
    from app.services.pantry_usage import usual_recipe_use

    return {**usual_recipe_use(name), "food": not is_nonfood(name)}


@router.get("/pantry-product")
def pantry_product(request: Request, response: Response, product_key: str = "", postal_code: str = "22350", name: str = ""):
    """How much of a chosen product the recipes can use, as the planner counts it.

    The pantry keeps usable quantity, as a registered purchase does: a can of
    chickpeas is kept as its drained weight. Uses the planner's projection
    (project_usable_quantity) on the same product facts; estimates are allowed
    as in the default estimated planning mode and are reported as such.
    """
    import re

    context(request, response)
    if not re.fullmatch(r"[a-f0-9]{32}", product_key):
        raise HTTPException(422, "Välj en vara i listan.")
    prepared = GLOBAL_PREPARED_PRICE_UNIVERSES.get_for_request(postal_code if re.fullmatch(r"\d{5}", postal_code) else "22350", {})
    positions = prepared.product_search_index.groups.get(product_key, ()) if prepared else ()
    if not positions:
        raise HTTPException(404, "Vi hittar inte varan längre. Sök på den igen.")
    from app.services.official_product_facts import project_usable_quantity
    from app.services.pantry_usage import drained_from_package
    from app.services.personal_source_facts import load_retained_facts

    product = prepared.universe.products[positions[0]]
    facts = load_retained_facts(prepared)
    unit = product.usable_unit or product.package_unit
    projected = project_usable_quantity(product, facts.get((product.store_id, product.product_id)),
                                        allow_estimates=True, required_unit=unit if unit in {"g", "ml", "st"} else None)
    quantity, unit = (projected.usable_quantity, projected.usable_unit) if projected.usable_quantity else (product.package_quantity, product.package_unit)
    confidence = str(getattr(projected.quantity_confidence, "value", projected.quantity_confidence) or "").lower()
    less_than_package = bool(quantity and product.package_quantity and unit == product.package_unit and quantity < product.package_quantity)
    return {
        "name": product.name,
        "package_quantity": product.package_quantity,
        "package_unit": product.package_unit,
        "usable_quantity": quantity,
        "usable_unit": unit if unit in {"g", "ml", "st"} else None,
        "less_than_package": less_than_package,
        "estimated": confidence == "estimated",
        "food": not is_nonfood(product.name),
        # Recipes want the food drained and the product gives no drained
        # weight: the package weight counts, and the drained weight can be lower.
        "drained_from_package": not less_than_package and bool(name.strip()) and len(name) <= 120
        and drained_from_package(name, product, facts.get((product.store_id, product.product_id))),
    }


@router.put("/pantry")
def pantry_update(payload: PantryWrite, request: Request, response: Response):
    _settings, plans, owner = context(request, response)
    if any(item.product_key for item in payload.items):
        prepared = GLOBAL_PREPARED_PRICE_UNIVERSES.get_for_request("22350", {})
        if prepared is None:
            raise PolicyConflict(
                "Vi har inga produktuppgifter för ditt område, så du kan inte välja en exakt produkt till skafferiet.", code="DATA_BLOCKED"
            )
        for item in payload.items:
            if not item.product_key:
                continue
            positions = prepared.product_search_index.groups.get(item.product_key, ())
            if not positions:
                raise PolicyConflict(
                    "Vi hittar inte produkten längre. Behåll det du har registrerat eller lägg till varan utan märke.",
                    code="DATA_BLOCKED",
                )
            product = prepared.universe.products[positions[0]]
            if product.usable_unit and item.unit != product.usable_unit:
                from app.services.official_product_facts import (
                    is_plain_shell_egg,
                    project_usable_quantity,
                )
                if is_plain_shell_egg(product.name, product.brand) and item.unit == "g":
                    from app.services.personal_source_facts import load_retained_facts
                    facts = load_retained_facts(prepared)
                    product = project_usable_quantity(product, facts.get((product.store_id, product.product_id)),
                        allow_estimates=True, required_unit=item.unit)
            if product.usable_unit and item.unit != product.usable_unit:
                raise PolicyConflict(
                    f"{product.name}: verifierad lagerenhet är {product.usable_unit}; ingen omräkning till {item.unit} finns."
                )
            item.name = product.name
    return public_state(
        PersonalStore(plans).update_pantry(owner, payload.revision, payload.items),
        request,
        payload.profile,
    )


@router.put("/profile")
def profile_update(payload: ProfileWrite, request: Request, response: Response):
    _settings, plans, owner = context(request, response)
    return public_state(
        PersonalStore(plans).update_profile(owner, payload.revision, payload.profile), request
    )


@router.put("/food-choices")
def food_choices_update(payload: FoodChoicesWrite, request: Request, response: Response):
    _settings, plans, owner = context(request, response)
    return public_state(PersonalStore(plans).update_food_choices(owner, payload.revision, payload.choices), request)


@router.put("/variation")
def variation_update(payload: VariationWrite, request: Request, response: Response):
    """A member's settings for how much new plans vary (owner decision 2026-11-21)."""
    from app.api.account import verified_owner

    _settings, plans, owner = context(request, response)
    if not verified_owner(request):
        raise HTTPException(403, "Logga in för att ändra inställningarna.")
    return public_state(PersonalStore(plans).update_variation(owner, payload.revision, payload.variation), request)


@router.post("/plans/{plan_id}/change")
async def change_plan(
    plan_id: str, payload: PersonalMutation, request: Request, response: Response
):
    return await _with_current_deadline(get_settings(), lambda: _dispatch_change_plan(plan_id, payload, request, response))


async def _dispatch_change_plan(plan_id, payload, request, response):
    if "respond-async" in {value.strip() for value in request.headers.get("Prefer", "").lower().split(",")}:
        settings, plans, owner = context(request, response)
        try:
            saved = plans.get_owned(plan_id, owner_actor_hash=owner)
        except (PlanNotFoundError, PlanOwnerMismatchError, PlanReadOnlyError) as exc:
            raise HTTPException(404, LOST_PLAN) from exc
        _check_membership_change(saved, payload, request, plans, owner)
        from app.services.plan_jobs import PlanJobsFull
        key = hashlib.sha256(json.dumps([plan_id, payload.model_dump(mode="json"),
            _planner_admission_key(saved.request, settings)], sort_keys=True).encode()).hexdigest()
        try:
            job = _plan_jobs(request, settings).start(owner, key, request.state.request_id,
                lambda: _change_plan(plan_id, payload, request, response))
        except PlanJobsFull as exc:
            raise HTTPException(503, "Det är många som skapar menyer just nu.", headers={"Retry-After": "10"}) from exc
        return _pending_plan_job(job)
    return await _change_plan(plan_id, payload, request, response)


def _check_membership_change(saved, payload, request, plans, owner):
    from app.services.membership import require_membership_limits

    if payload.action in {"purchase", "consume", "release", "remove"}:
        return
    spec = saved.request.personal
    if spec is None:
        require_membership_limits(saved.request, request)
        return
    spec = spec.model_copy(deep=True)
    spec.slots = [s.model_copy(deep=True) for s in saved.plan.personal.slots]
    if payload.action == "restore_revision" and payload.restore_revision is not None:
        try:
            historic = plans.get_owned(saved.plan_id, owner_actor_hash=owner,
                                       revision=payload.restore_revision)
        except PlanNotFoundError:
            return  # The normal revision validation reports this error.
        require_membership_limits(historic.request, request)
    if payload.recipe is not None:
        # Also check supplied portion counts before work is admitted.
        require_membership_limits(saved.request.model_copy(update={
            "personal": None, "recipes": 1, "servings": payload.recipe.servings,
        }), request)
    if payload.action == "add_recipe":
        # Counts are aggregate across breakfast, dinner and snacks.
        require_membership_limits(saved.request.model_copy(update={
            "personal": None, "recipes": sum(m.count for m in spec.meals) + 1,
            "servings": payload.recipe.servings if payload.recipe else 1,
        }), request)
    if payload.added:
        require_membership_limits(saved.request.model_copy(update={
            "personal": None, "recipes": sum(m.count for m in spec.meals) + len(payload.added),
            "servings": max(a.recipe.servings for a in payload.added),
        }), request)
    require_membership_limits(saved.request.model_copy(update={"personal": spec}), request)


async def _change_plan(plan_id, payload, request, response):
    try:
        return await _with_current_deadline(get_settings(), lambda: _change_plan_body(plan_id, payload, request, response))
    except PolicyConflict as exc:
        if exc.code == "SEARCH_INCOMPLETE":
            # A commit that finishes just after the deadline remains a complete
            # owned revision. Expose its recoverable status; identical retries
            # use the existing transactional mutation receipt, never append twice.
            _settings, plans, owner = context(request, response)
            prior = PersonalStore(plans).read(owner).get("mutations", {}).get(_mutation_key(plan_id, payload))
            if prior:
                plans.get_owned(plan_id, owner_actor_hash=owner, revision=prior)
                exc.diagnostics = {**(exc.diagnostics or {}), "operation_status":"committed",
                    "committed_revision":prior, "recovery":"Owned GET or identical retry returns the committed revision."}
        raise


def _mutation_key(plan_id, payload):
    return hashlib.sha256(json.dumps([plan_id, payload.model_dump(mode="json")], sort_keys=True).encode()).hexdigest()


async def _change_plan_body(plan_id, payload, request, response):
    settings, plans, owner = context(request, response)
    private = PersonalStore(plans)
    try:
        saved = plans.get_owned(plan_id, owner_actor_hash=owner)
    except (PlanNotFoundError, PlanOwnerMismatchError, PlanReadOnlyError) as exc:
        raise HTTPException(404, LOST_PLAN) from exc
    if saved.plan.personal is None:
        raise HTTPException(422, "Öppna den äldre planen i dess befintliga redigeringsflöde.")
    _check_membership_change(saved, payload, request, plans, owner)
    state = private.read(owner)
    mutation_key = _mutation_key(plan_id, payload)
    prior = state.get("mutations", {}).get(mutation_key)
    if prior:
        return {
            "saved": plans.get_owned(plan_id, owner_actor_hash=owner, revision=prior),
            "state": public_state(state, request),
        }
    if payload.action in {"purchase", "prepare", "consume", "release"}:
        try:
            target = plans.get_owned(plan_id, owner_actor_hash=owner, revision=payload.revision)
        except PlanNotFoundError as exc:
            raise PersonalConflict("Den versionen av planen finns inte. Ladda om sidan.") from exc
        state = private.inventory_action(
            owner,
            target,
            payload.action,
            payload.pantry_revision,
            operation_id=payload.operation_id,
            consume_fraction=payload.consume_fraction,
            measured_purchase_quantities=payload.measured_purchase_quantities,
            preparation=payload.preparation,
        )
        return {"saved": saved, "state": public_state(state, request)}
    if saved.revision != payload.revision:
        raise PersonalConflict("Planen ändrades. Senaste fungerande resultat är bevarat.")
    if payload.pantry_revision != state["revision"]:
        raise PersonalConflict("Skafferiet ändrades. Läs om innan ändring.")
    if saved.request.variation_intent and settings.library_search_policy != 'smako-current-library-v2':
        raise PolicyConflict("Denna miljö stöder inte planens nya variationsregler. Den befintliga planen är bevarad.", code='SEARCH_POLICY_UNAVAILABLE')
    state = private.prepare_revision(owner, saved)
    prepared = GLOBAL_PREPARED_PRICE_UNIVERSES.get_for_request(saved.request.postal_code, {})
    if prepared is None:
        raise HTTPException(503, "Lokalt prisunderlag saknas.")
    spec = saved.request.personal.model_copy(deep=True)
    spec.slots = [s.model_copy(deep=True) for s in saved.plan.personal.slots]
    spec.pantry_revision = state["revision"]
    replace_slot = None
    from app.services.store_picks import allow_pick_stores, without_slots
    if payload.recipe_ids:
        # Several chosen recipes at once, e.g. the week without a like that the
        # plan already priced. No search: the basket is computed for them.
        from app.services.complete_recipes import enabled, identity
        from app.services.recipe_library import meal_candidates
        if not enabled(saved.request):
            raise HTTPException(422, "Recept-ID kräver genomarbetat receptläge.")
        for slot_id, recipe_id in payload.recipe_ids.items():
            slot = next((s for s in spec.slots if s.id == slot_id), None)
            if slot is None:
                raise HTTPException(422, "Måltiden finns inte längre.")
            meal = next(m for m in spec.meals if m.meal_type == slot.meal_type)
            selected = next((r for r in meal_candidates(meal, saved.request.recipe_preferences)
                             if identity(r) == recipe_id), None)
            if selected is None:
                raise HTTPException(422, "Receptet uppfyller inte dina val. Välj ett annat alternativ.")
            slot.recipe = selected
        without_slots(spec, set(payload.recipe_ids))
    elif payload.action in {"edit", "replace", "remove"}:
        slot = next((s for s in spec.slots if s.id == payload.slot_id), None)
        if slot is None:
            raise HTTPException(422, "Måltiden finns inte längre.")
        without_slots(spec, {slot.id})
        if payload.action == "edit":
            if payload.recipe is None:
                raise HTTPException(422, "Ett strukturerat recept krävs.")
            slot.recipe = payload.recipe
            if payload.store_pick is not None:
                # A recipe from the map takes this meal's place, with its campaign item.
                spec.store_picks = [*spec.store_picks, payload.store_pick.model_copy(update={"slot_id": slot.id})]
        elif payload.action == "remove":
            if slot.recipe is not None:
                from app.services.personal_planner import removed_recipe_key
                key = removed_recipe_key(slot.recipe)
                slot.removed_recipes = [*(k for k in slot.removed_recipes if k != key), key][-20:]
            slot.recipe = None
        else:
            if payload.recipe_id:
                from app.services.complete_recipes import enabled, identity
                from app.services.recipe_library import meal_candidates
                if not enabled(saved.request):
                    raise HTTPException(422, "Recept-ID kräver genomarbetat receptläge.")
                meal = next(m for m in spec.meals if m.meal_type == slot.meal_type)
                selected = next((r for r in meal_candidates(meal,saved.request.recipe_preferences)
                                 if identity(r) == payload.recipe_id), None)
                if selected is None:
                    raise HTTPException(422, "Receptet uppfyller inte dina val. Välj ett annat alternativ.")
                slot.recipe = selected
            else:
                replace_slot = slot.id
                if payload.preview_without_like is not None:
                    # Owner decision 2026-11-15: the cheapest other recipe for this
                    # place without the like, and never the current recipe.
                    term = payload.preview_without_like.casefold()
                    for profile in (spec.profile, *(m.profile for m in spec.meals)):
                        profile.likes = [like for like in profile.likes if like.casefold() != term]
                    if slot.recipe is not None:
                        from app.services.personal_planner import removed_recipe_key
                        key = removed_recipe_key(slot.recipe)
                        slot.removed_recipes = [*(k for k in slot.removed_recipes if k != key), key][-20:]
    elif payload.action == "restore_revision":
        if payload.restore_revision is None:
            raise HTTPException(422, "Välj en tidigare version av planen.")
        try:
            historic = plans.get_owned(
                plan_id, owner_actor_hash=owner, revision=payload.restore_revision
            )
        except PlanNotFoundError as exc:
            raise PersonalConflict("Den historiska revisionen finns inte.") from exc
        if historic.plan.personal is None:
            raise HTTPException(422, "Revisionen saknar personligt planunderlag.")
        # Restore recipe content only; current confirmed policies/extras remain binding.
        spec.slots = [s.model_copy(deep=True) for s in historic.plan.personal.slots]
        spec.store_picks = list(historic.request.personal.store_picks) if historic.request.personal else []
    elif payload.action == "product":
        if not payload.product_key or not payload.ingredient:
            raise HTTPException(422, "Välj en identifierad produkt och inköpsrad.")
        if payload.ingredient not in {n["key"] for n in saved.plan.personal.needs}:
            raise HTTPException(422, "Inköpsraden finns inte i planen.")
        spec.product_locks[payload.ingredient] = payload.product_key
    elif payload.action == "extras":
        if payload.extras is None:
            raise HTTPException(422, "Extravaror saknas.")
        spec.extras = payload.extras
    elif payload.action in {"add_recipe", "add_recipes"}:
        from uuid import uuid4

        from app.models.personal import AddedRecipe, MealSettings, MealSlot

        if payload.recipe is None and not payload.added:
            raise HTTPException(422, "Välj ett recept till den nya måltiden.")
        for new in payload.added or [AddedRecipe(recipe=payload.recipe, meal_type=payload.meal_type or "dinner",
                                                 store_pick=payload.store_pick)]:
            kind = new.meal_type
            meal = next((m for m in spec.meals if m.meal_type == kind), None)
            if meal is None:
                # A new kind of meal follows the diet of the plan, also when its recipe is replaced later.
                diet = spec.meals[0].diet if spec.meals else "mixed"
                meal = MealSettings(meal_type=kind, count=0, servings=new.recipe.servings, diet="mixed" if diet == "meat" else diet)
                spec.meals.append(meal)
            if meal.count >= 7:
                many = {"dinner": "middagar", "breakfast": "frukostar", "snack": "mellanmål"}[kind]
                raise HTTPException(
                    422, f"Planen har redan sju {many}. Byt ut ett av recepten i stället."
                )
            meal.count += 1
            slot = MealSlot(id=uuid4().hex, day=meal.count, meal_type=kind, recipe=new.recipe)
            spec.slots.append(slot)
            if new.store_pick is not None:
                spec.store_picks = [*spec.store_picks, new.store_pick.model_copy(update={"slot_id": slot.id})]
    if payload.allow_nutrition_estimates is not None:
        spec.allow_nutrition_estimates = payload.allow_nutrition_estimates
    try:
        spec = PersonalPlanning.model_validate(spec.model_dump())
    except ValidationError as exc:
        raise HTTPException(
            422, "Ändringen stämmer inte med antalet måltider eller din fördelning."
        ) from exc
    # Owner decision 2026-11-25: estimated weight is always allowed (also for older plans).
    updates = {"personal": spec, "membership_price_policy": "all_advertised", "purchase_planning_mode": "estimated"}
    if payload.max_stores == "all":
        if not saved.request.allowed_store_ids:
            raise HTTPException(422, "Välj vilka butiker du handlar i först.")
        updates |= {"max_stores": len(saved.request.allowed_store_ids), "store_cap": "all_selected"}
    elif payload.max_stores is not None:
        updates |= {"max_stores": payload.max_stores, "store_cap": "count"}
    plan_request = allow_pick_stores(saved.request.model_copy(update=updates), prepared)
    from app.services.membership import require_membership_limits
    require_membership_limits(plan_request, request)
    from app.services import chosen_shops
    chosen = chosen_shops.saved_for(prepared)
    plan = _with_release(
        await _run_personal_work(
            plan_request,
            request,
            settings,
            state["revision"],
            lambda: _run_personal_thread(
                lambda: PersonalPlanner(
                    plan_request, settings, chosen_shops.of_request(prepared, plan_request, chosen), state,
                    plan_id=plan_id
                ).create(replace_slot=replace_slot),
                warm=warm_personal(plan_request, settings, prepared, state, chosen,
                                   plan_id=plan_id, replace_slot=replace_slot),
            ),
            operation=f"{plan_id}:{saved.revision}:{payload.action}:{replace_slot}",
        ),
        settings,
    )
    from app.services.plan_jobs import check_cancelled
    check_cancelled()
    if payload.preview_without_like is not None:
        return {"preview": _like_preview(saved, plan, payload)}
    saved = plans.append(
        plan_id=plan_id,
        request=plan_request,
        response=plan,
        operation="product_replaced" if payload.action == "product" else "recipe_replaced",
        expected_parent=payload.revision,
        owner_actor_hash=owner,
        mutation_key=mutation_key,
    )
    return {"saved": saved, "state": public_state(private.read(owner), request)}


def _like_preview(saved, plan, payload):
    """The cheapest other recipe for one place, and what the week then costs. Not saved."""
    from app.services.complete_recipes import identity

    slot = next((s for s in plan.personal.slots if s.id == payload.slot_id), None)
    recipe = slot.recipe if slot is not None else None
    if recipe is None:
        raise PolicyConflict("Vi hittade inget annat recept som passar dina val.", code="RECIPE_CHOICES_CONFLICT")
    return {
        "plan_id": saved.plan_id, "revision": saved.revision, "slot_id": payload.slot_id,
        "like": payload.preview_without_like, "recipe_id": identity(recipe),
        "recipe": recipe.model_dump(mode="json"),
        "total": plan.optimized_basket.total, "current_total": saved.plan.optimized_basket.total,
        "saving": round(saved.plan.optimized_basket.total - plan.optimized_basket.total, 2),
    }


@router.get("/plans/{plan_id}/surplus-suggestions")
async def surplus_suggestions(plan_id: str, request: Request, response: Response):
    settings, plans, owner = context(request, response)
    try:
        saved = plans.get_owned(plan_id, owner_actor_hash=owner)
    except (PlanNotFoundError, PlanOwnerMismatchError, PlanReadOnlyError) as exc:
        raise HTTPException(404, LOST_PLAN) from exc
    if not saved.plan.personal:
        raise HTTPException(422, "Planen saknar personligt skafferiunderlag.")
    state = PersonalStore(plans).read(owner)
    spec = saved.request.personal.model_copy(update={"pantry_revision": state["revision"]})
    prepared = GLOBAL_PREPARED_PRICE_UNIVERSES.get_for_request(saved.request.postal_code, {})
    if prepared is None:
        raise HTTPException(503, "Lokalt prisunderlag saknas.")
    plan_request = saved.request.model_copy(update={"personal": spec})
    return {
        "suggestions": await _run_personal_work(
            plan_request,
            request,
            settings,
            state["revision"],
            lambda: _run_personal_thread(
                lambda: PersonalPlanner(
                    plan_request, settings, prepared, state, plan_id=plan_id
                ).surplus_suggestions(saved.plan)
            ),
            operation=f"suggestions:{plan_id}:{saved.revision}",
        )
    }


def personal_conflict_response(exc):
    """The same domain error contract for direct calls and retained jobs."""
    from fastapi.responses import JSONResponse
    if isinstance(exc, PersonalConflict):
        return JSONResponse(status_code=409,
            content={"detail":str(exc),"code":"REVISION_CONFLICT"},
            headers={"Cache-Control":"private, no-store"})
    if isinstance(exc, PolicyConflict):
        return JSONResponse(status_code=422,content={"detail":str(exc),"code":exc.code,
            "conflicts":exc.conflicts,"planning_diagnostics":exc.diagnostics},
            headers={"Cache-Control":"private, no-store"})
    raise TypeError("Unknown personal domain conflict")


def install_handlers(app):
    from app.services.basket_calculator import GroupPricingError
    from fastapi.responses import JSONResponse

    @app.exception_handler(GroupPricingError)
    async def blocked_group(_request, _exc):
        return JSONResponse(
            status_code=422,
            content={
                "detail": "Vi kunde inte räkna ut kampanjpriset för den kombinationen. Din senaste plan finns kvar. Välj andra varor eller gå tillbaka.",
                "code": "DATA_BLOCKED",
            },
            headers={"Cache-Control": "private, no-store"},
        )

    @app.exception_handler(PersonalConflict)
    async def stale_personal(_request, exc):
        return personal_conflict_response(exc)

    @app.exception_handler(PolicyConflict)
    async def blocked_personal(_request, exc):
        return personal_conflict_response(exc)
