"""Check the library for the choices people use, before they ask (2026-12-04).

Owner decision 2026-12-04 ("Yes sounds good"): after a start or a new price
universe, warm the ordinary plan and a vegetarian one in each area, so the
first plan does not check all recipes from the beginning (61.5 s for the first
Malmö plan on the beta, alone, with the shared preparation ready).

What a person's first plan cannot reuse is the per-recipe qualification for
their stores, store cap, diet, allergies and other choices that decide whether
a recipe works (PersonalPlanner._qualification_context). The app chooses
stores near each person's own postcode, so there is no single "default"
request: this replays the choices people in the area actually used in their
plans over the last two weeks (the most used first), and a vegetarian variant
of the most used. Their shopping-list extras, pantry, recent and rated dinners
and variation seed are left out: the run plans with an empty state, keeps no
plan and writes nothing. Without history it plans the area's whole store set.

Each run is an ordinary plan in its own process (planner_processes), so it
uses the cores the way a person's plan does and never holds the web process's
interpreter lock. It starts only when the planner is idle, stops at once when
a person's plan is admitted, and its rows come back to the app process; warm
plan processes forked before it are then replaced, so later plans inherit
them.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import sqlite3
import threading
from datetime import UTC, datetime, timedelta

RECENT_DAYS = 14
RECENT_SHAPES = 3
WARM_SECONDS = 90.0
_YIELD_POLL_SECONDS = 0.25
# A request that yields to a person's plan, or finds the planner busy, is
# tried again after the delay this often (10 minutes at the default 20 s).
ATTEMPTS = 30

_EMPTY_FIELDS = {"extras": [], "pantry_revision": 0, "slots": None, "product_locks": {},
                 "variation_seed": None, "avoid_recipes": [], "liked_recipes": [], "disliked_recipes": [],
                 "store_picks": []}


def enabled() -> bool:
    return os.getenv("SMAKO_SHAPE_PREWARM", "1") != "0"


def _empty_state():
    return {"id": "shape-prewarm", "revision": 0, "profile": None, "items": [], "reservations": {}, "events": {}}


def _replayable(request):
    """The request without anything that belongs to one person's own state."""
    personal = request.personal
    profile = personal.profile.model_copy(update={"likes": [], "dislikes": []})
    meals = [m.model_copy(update={"profile": m.profile.model_copy(update={"likes": [], "dislikes": []})})
             for m in personal.meals]
    return request.model_copy(update={
        "personal": personal.model_copy(update={**_EMPTY_FIELDS, "profile": profile, "meals": meals})})


def shape_key(request) -> str:
    """Equal for requests whose per-recipe qualification is the same.

    A conservative stand-in for PersonalPlanner._qualification_context, which
    needs a whole planner: the same search-only fields are left out.
    """
    from app.services.personal_planner import (
        _SEARCH_ONLY_PERSONAL,
        _SEARCH_ONLY_PREFERENCE_FIELDS,
        _SEARCH_ONLY_REQUEST_FIELDS,
        _qualification_meal,
    )
    from app.services.planner_context import content_digest

    def defaults(model, names):
        return {name: type(model).model_fields[name].get_default(call_default_factory=True)
                for name in names if name in type(model).model_fields}

    request = _replayable(request)
    update = defaults(request, _SEARCH_ONLY_REQUEST_FIELDS)
    if request.recipe_preferences is not None:
        update["recipe_preferences"] = request.recipe_preferences.model_copy(
            update=defaults(request.recipe_preferences, _SEARCH_ONLY_PREFERENCE_FIELDS))
    update["personal"] = request.personal.model_copy(update={
        **_SEARCH_ONLY_PERSONAL, "meals": [_qualification_meal(m) for m in request.personal.meals if m.count]})
    update["allowed_store_ids"] = tuple(sorted(request.allowed_store_ids or ()))
    return content_digest(request.model_copy(update=update).model_dump(mode="json"))


def recent_requests(path, postal_codes, *, now=None, days=RECENT_DAYS, limit=RECENT_SHAPES):
    """The most used distinct choices of created plans in this area (newest wins a tie)."""
    from app.models import PlanRequest

    since = ((now or datetime.now(UTC)) - timedelta(days=days)).isoformat()
    codes = sorted(set(postal_codes))
    if not codes or not os.path.exists(path):
        return []
    marks = ",".join("?" * len(codes))
    with contextlib.closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)) as connection:
        rows = connection.execute(
            f"""SELECT created_at, request_json FROM consumer_plan_revisions
                WHERE operation = 'created' AND created_at >= ?
                  AND json_extract(request_json, '$.postal_code') IN ({marks})
                ORDER BY created_at DESC LIMIT 2000""", (since, *codes)).fetchall()
    counts, chosen, order = {}, {}, []
    for _created, raw in rows:
        try:
            request = PlanRequest.model_validate(json.loads(raw))
        except (ValueError, TypeError):
            continue  # an older request shape
        if request.personal is None or request.personal.slots is not None or not request.allowed_store_ids:
            continue  # the app always names its stores; others are API probes
        key = shape_key(request)
        if key not in counts:
            counts[key], chosen[key] = 0, _replayable(request)
            order.append(key)
        counts[key] += 1
    order.sort(key=lambda key: -counts[key])  # stable: newest first among equals
    return [chosen[key] for key in order[:limit]]


def vegetarian(request):
    meals = [m.model_copy(update={"diet": "vegetarian", "distribution": {}}) for m in request.personal.meals]
    update = {"personal": request.personal.model_copy(update={"meals": meals})}
    if request.diet_preference.value not in {"mixed", "meat_allowed"}:
        update["diet_preference"] = "vegetarian"
    return request.model_copy(update=update)


def fallback_request(prepared):
    """Without history: three dinners for two in the area's whole store set."""
    from app.services.nutrition_prewarm import plain_request

    request = plain_request(prepared)
    return request.model_copy(update={"personal": request.personal.model_copy(update={"popularity_floor": 3})})


def warm_requests(settings, prepared, *, now=None):
    recent = recent_requests(str(settings.plan_store_path), prepared.universe.key.postal_codes, now=now)
    requests = list(recent) or [fallback_request(prepared)]
    requests.insert(1, vegetarian(requests[0]))
    seen, result = set(), []
    for request in requests:
        key = shape_key(request)
        if key not in seen:
            seen.add(key)
            result.append(request)
    return result


def warm_one(settings, prepared, request, *, seconds=WARM_SECONDS):
    """Run in a worker thread: one plan in its own process. Returns a short status."""
    from app.services.personal_planner import PersonalPlanner
    from app.services.plan_jobs import PlanningDeadlineExceeded, planning_deadline
    from app.services.planner_processes import run_plan_in_process

    state = _empty_state()
    try:
        with planning_deadline(seconds):
            run_plan_in_process(lambda: PersonalPlanner(request, settings, prepared, state).create())
        return "complete"
    except PlanningDeadlineExceeded:
        return "deadline"
    except asyncio.CancelledError:
        return "yielded"  # A person's plan was admitted; tried again later.
    except Exception as exc:  # noqa: BLE001 -- optional warming; e.g. no week fits these choices.
        return f"stopped:{type(exc).__name__}"


async def warm_shapes(application, settings, prepared, manager, *, delay, attempts=ATTEMPTS):
    """Warm each request once, when the planner is idle. Returns the statuses."""
    from app.services.nutrition_prewarm import _after_source_preparation
    from app.services.planner_admission import PlannerAdmissionBusy
    from app.services.planner_processes import refresh_warm_processes, run_in_background_thread

    scope = prepared.universe.key.scope_id
    admission = application.state.planner_admission
    others = getattr(admission, "others_in_flight", None)
    requests = await asyncio.to_thread(warm_requests, settings, prepared)
    statuses, logger = [], logging.getLogger("uvicorn.error")

    async def work(key, request):
        if manager.get_active(scope) is not prepared:
            return "superseded"
        stop = threading.Event()
        future = asyncio.wrap_future(run_in_background_thread(
            lambda: warm_one(settings, prepared, request), name="smako-shape-prewarm", stop=stop))
        while not future.done():
            await asyncio.wait({future}, timeout=_YIELD_POLL_SECONDS)
            if others is not None and others(key):
                stop.set()
        return future.result()

    for number, request in enumerate(requests, start=1):
        status = "busy"
        for attempt in range(attempts):
            # A price refresh that started meanwhile goes first (refresh_activity).
            await _after_source_preparation(application, delay, after_shapes=False)
            if manager.get_active(scope) is not prepared:
                return [*statuses, "superseded"]
            key = f"prewarm-shape:{scope}:{prepared.universe.universe_id}:{number}:{attempt}"
            try:
                status = await admission.run(key, lambda key=key, request=request: work(key, request),
                                             only_if_idle=True)
            except PlannerAdmissionBusy:
                status = "busy"
            if status not in {"busy", "yielded"}:
                break
            await asyncio.sleep(delay)
        statuses.append(status)
        logger.info("shape_prewarm scope=%s universe=%s request=%s/%s status=%s",
                    scope, prepared.universe.universe_id, number, len(requests), status)
        if status not in {"busy", "yielded", "superseded"}:
            # Plan processes forked before this lack what it qualified.
            refresh_warm_processes()
    return statuses


async def _warm_after_preparation(application, settings, prepared, manager, *, delay):
    from app.services.nutrition_prewarm import _after_source_preparation

    try:
        await asyncio.sleep(delay)
        await _after_source_preparation(application, delay, after_shapes=False)
        return await warm_shapes(application, settings, prepared, manager, delay=delay)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 -- optional; only the type is logged.
        logging.getLogger("uvicorn.error").warning("shape_prewarm_failed error_type=%s", type(exc).__name__)
        return "failed"


def schedule_shape_prewarm(application, settings, prepared, manager=None, *, delay=20.0):
    if not enabled():
        return "disabled"
    if manager is None:
        from app.services.price_universe_runtime import GLOBAL_PREPARED_PRICE_UNIVERSES
        manager = GLOBAL_PREPARED_PRICE_UNIVERSES
    tasks = getattr(application.state, "shape_prewarm_tasks", None)
    if tasks is None:
        tasks = application.state.shape_prewarm_tasks = set()
    task = asyncio.get_running_loop().create_task(
        _warm_after_preparation(application, settings, prepared, manager, delay=delay))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return "scheduled"


def running(application) -> bool:
    return any(not task.done() for task in getattr(application.state, "shape_prewarm_tasks", ()))


async def close_shape_prewarm(application):
    for task in list(getattr(application.state, "shape_prewarm_tasks", ())):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):  # Shutting down optional work.
            await task
