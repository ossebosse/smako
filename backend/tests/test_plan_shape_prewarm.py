"""The warm-up of the choices people use (owner decision 2026-12-04)."""
import asyncio
import json
import sqlite3
import threading
from datetime import UTC, datetime
from types import SimpleNamespace

from app.config import Settings
from app.models import PlanRequest
from app.services import plan_shape_prewarm
from app.services.plan_jobs import check_cancelled
from app.services.planner_admission import PlannerAdmissionController

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


def request_json(stores=("s1", "s2"), postal="22350", dinners=3, **personal):
    body = {"postal_code": postal, "max_stores": 2, "recipes": dinners, "servings": 2,
            "purchase_planning_mode": "estimated", "recipe_preferences": {"mode": "complete"},
            "personal": {"allow_nutrition_estimates": True, "staples_at_home": ["salt"],
                         "meals": [{"meal_type": "dinner", "count": dinners, "servings": 2, "diet": "mixed"}],
                         **personal}}
    if stores is not None:
        body["allowed_store_ids"] = list(stores)
    return body


def plan_store(tmp_path, rows):
    path = tmp_path / "plans.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE consumer_plan_revisions (created_at TEXT, operation TEXT, request_json TEXT)")
        connection.executemany("INSERT INTO consumer_plan_revisions VALUES (?, ?, ?)",
                               [(created, operation, json.dumps(body)) for created, operation, body in rows])
    return path


def history(tmp_path):
    return plan_store(tmp_path, [
        ("2026-12-01T10:00:00+00:00", "created", request_json(variation_seed=5, profile={"likes": ["kyckling"]})),
        # Another seed and number of dinners: the same per-recipe work.
        ("2026-12-02T10:00:00+00:00", "created", request_json(dinners=5, variation_seed=9,
                                                              avoid_recipes=["base:x"])),
        ("2026-12-03T10:00:00+00:00", "created", request_json(stores=("s1",))),
        ("2026-12-03T11:00:00+00:00", "recipe_replaced", request_json(stores=("s3",))),
        ("2026-12-03T12:00:00+00:00", "created", request_json(stores=None)),  # an API probe
        ("2026-11-01T10:00:00+00:00", "created", request_json(stores=("old",))),
        ("2026-12-03T13:00:00+00:00", "created", request_json(stores=("m1",), postal="21120")),
    ])


def test_the_most_used_choices_of_the_area_come_first_without_anything_personal(tmp_path):
    found = plan_shape_prewarm.recent_requests(str(history(tmp_path)), ("22350",), now=NOW)

    assert [r.allowed_store_ids for r in found] == [("s1", "s2"), ("s1",)]
    first = found[0].personal
    assert first.variation_seed is None and first.avoid_recipes == [] and first.profile.likes == []
    assert first.extras == [] and first.pantry_revision == 0


def test_a_vegetarian_variant_of_the_most_used_choice_is_warmed_second(tmp_path):
    settings = Settings(plan_store_path=history(tmp_path))
    prepared = SimpleNamespace(universe=SimpleNamespace(key=SimpleNamespace(postal_codes=("22350",))))

    requests = plan_shape_prewarm.warm_requests(settings, prepared, now=NOW)

    assert [(r.allowed_store_ids, r.personal.meals[0].diet) for r in requests] == [
        (("s1", "s2"), "mixed"), (("s1", "s2"), "vegetarian"), (("s1",), "mixed")]


def test_search_only_choices_share_a_shape_and_stores_do_not():
    key = lambda body: plan_shape_prewarm.shape_key(PlanRequest.model_validate(body))

    assert key(request_json()) == key(request_json(dinners=5, variation_seed=3, liked_recipes=["base:a"]))
    assert key(request_json()) == key(request_json(stores=("s2", "s1")))
    breakfast_off = request_json()
    breakfast_off["personal"]["meals"].append({"meal_type": "breakfast", "count": 0, "servings": 1, "diet": "mixed"})
    assert key(request_json()) == key({**breakfast_off, "recipe_diversity_overrides": {"max_same_recipe_family": 3}})
    assert key(request_json()) != key(request_json(stores=("s1",)))


def run_warm_up(monkeypatch, requests, warm, person=None):
    monkeypatch.setenv("SMAKO_SHAPE_PREWARM", "1")
    monkeypatch.setattr(plan_shape_prewarm, "_YIELD_POLL_SECONDS", 0.01)
    monkeypatch.setattr(plan_shape_prewarm, "warm_requests", lambda settings, prepared: requests)
    monkeypatch.setattr(plan_shape_prewarm, "warm_one", warm)
    refreshed = []
    monkeypatch.setattr("app.services.planner_processes.refresh_warm_processes", lambda: refreshed.append(1))
    universe = SimpleNamespace(universe=SimpleNamespace(universe_id="u1", key=SimpleNamespace(scope_id="city:lund")))
    manager = SimpleNamespace(get_active=lambda scope: universe)

    async def scenario():
        admission = PlannerAdmissionController(max_concurrent=2, max_queued=2)
        app = SimpleNamespace(state=SimpleNamespace(planner_admission=admission))
        assert plan_shape_prewarm.schedule_shape_prewarm(app, Settings(), universe, manager, delay=0.01) == "scheduled"
        (task,) = app.state.shape_prewarm_tasks
        assert plan_shape_prewarm.running(app)
        if person is not None:
            await person(admission)
        return await asyncio.wait_for(task, 10)

    return asyncio.run(scenario()), refreshed


def test_each_choice_is_planned_once_and_later_plan_processes_inherit_it(monkeypatch):
    planned = []
    statuses, refreshed = run_warm_up(
        monkeypatch, ["a", "b"], lambda settings, prepared, request: planned.append(request) or "complete")

    assert statuses == ["complete", "complete"] and planned == ["a", "b"]
    assert len(refreshed) == 2


def test_the_warm_up_yields_to_a_persons_plan_and_plans_that_choice_again(monkeypatch):
    started, planned = threading.Event(), []

    def warm(settings, prepared, request):
        planned.append(request)
        if len(planned) == 1:
            started.set()
            try:
                while True:  # Until stopped, like a long plan.
                    check_cancelled()
            except asyncio.CancelledError:
                return "yielded"
        return "complete"

    async def person(admission):
        await asyncio.to_thread(started.wait, 10)

        async def plan():
            await asyncio.sleep(0.05)
            return "plan"

        assert await admission.run("a person's plan", plan) == "plan"

    statuses, refreshed = run_warm_up(monkeypatch, ["a"], warm, person)

    assert statuses == ["complete"] and planned == ["a", "a"] and len(refreshed) == 1


def test_the_nutrition_warm_up_waits_for_the_choices_warm_up(monkeypatch):
    from app.services import nutrition_prewarm

    async def scenario():
        gate = asyncio.Event()
        app = SimpleNamespace(state=SimpleNamespace(shape_prewarm_tasks={asyncio.create_task(gate.wait())}))
        waiting = asyncio.create_task(nutrition_prewarm._after_source_preparation(app, 0.01))
        await asyncio.sleep(0.1)
        before = waiting.done()
        gate.set()
        await asyncio.wait_for(waiting, 5)
        return before

    assert asyncio.run(scenario()) is False
