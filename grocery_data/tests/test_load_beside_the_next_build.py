"""The app loads one municipality's list while the next one is built (2026-12-31)."""
import os
import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from deploy.scripts import run_daily_refresh as runner
from grocery_data.app.services import collection_queue as cq
from grocery_data.app.services import queue_served as qs
from grocery_data.app.services.municipal_rollout import scoped_environment
from grocery_data.app.services.prepared_universe_activation import (
    ActivePreparedUniverseManifest,
)

SCOPES = [{"municipality_code": code, "city": city, "postal_code": postal, "sources": ["lidl"], "collected_by": "queue"}
          for code, city, postal in (("0680", "Jönköping", "55002"), ("0484", "Eskilstuna", "63104"), ("0581", "Norrköping", "60002"))]
CITIES = [scope["city"] for scope in SCOPES]
LOCK = SimpleNamespace(info=SimpleNamespace(owner_nonce="nonce"))


def manifest(city, universe):
    now = datetime.now(UTC)
    return ActivePreparedUniverseManifest(
        city=city, scope_id=f"city:{city.casefold()}", universe_id=universe, built_at=now, activated_at=now, oldest_observed_at=now,
        snapshot_ids=("s",), product_count=1, canonical_index_count=1, artifact_file="artifacts/" + "a" * 64 + ".json",
        artifact_sha256="a" * 64, artifact_bytes=100).model_dump_json().encode()


class Store:
    def __init__(self):
        self.active = {city: manifest(city, f"{city}-old") for city in CITIES}

    def active_manifest_bytes(self, city):
        return self.active[city]

    def resolve_active_artifact(self, city, *, verify_hash):
        return f"{city}.json"

    def read_active(self, city):
        return ActivePreparedUniverseManifest.model_validate_json(self.active[city])

    def restore_active_manifest(self, city, previous, *, expected_current):
        assert self.active[city] == expected_current
        self.active[city] = previous


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Three municipalities whose campaigns are in. Everything but the build itself and the app is the real thing."""
    (tmp_path / "grocery_data.sqlite").touch()
    monkeypatch.setenv("GROCERY_DATABASE_URL", f"sqlite+pysqlite:///{(tmp_path / 'grocery_data.sqlite').as_posix()}")
    monkeypatch.setenv("PRICE_UNIVERSE_CACHE_ROOT", str(tmp_path / "price_universes"))
    monkeypatch.setenv("REFRESH_CITY", "Lund")
    monkeypatch.setenv("REFRESH_POSTAL_CODE", "22350")
    found = SimpleNamespace(store=Store(), events=[], answers={}, tmp=tmp_path)
    monkeypatch.setattr(runner, "_artifact_store", lambda: found.store)
    monkeypatch.setattr(runner, "_has_catalogue", lambda: True)
    monkeypatch.setattr(runner, "_room_for_both", lambda: True)
    monkeypatch.setattr(runner, "_write_status", lambda status: found.events.append(("status", os.environ["REFRESH_CITY"], status["runtime_reload"].get("status"))))
    monkeypatch.setattr(runner, "_confirm_loaded_runtime", lambda universe: None)
    monkeypatch.setattr(cq, "quiet_until", lambda *a, **k: None)
    monkeypatch.setattr(qs, "take_in", lambda **k: {"campaigns": ["lidl"], "catalogues": [], "not_taken": {}})

    def plan(*, now, environment=None):
        env = os.environ if environment is None else environment
        state = cq.read_json(env["DEMAND_REFRESH_STATE_PATH"], {})
        city, pending = env["REFRESH_CITY"], bool(state.get("pending_runtime"))
        build = not state.get("last_success_at") and not state.get("retry_at")
        return {"city": city, "municipality_code": env["MUNICIPAL_REFRESH_SCOPE"], "arrived_at": f"2026-12-31T0{CITIES.index(city)}:00:00+00:00",
                "not_taken": [], "ica_ready": [], "ica_finished": {}, "build": build, "work_due": build or pending, "state": state}

    monkeypatch.setattr(qs, "plan", plan)

    def build(command, **_known):
        city = command[command.index("--city") + 1]
        found.events.append(("build", city))
        found.store.active[city] = manifest(city, f"{city}-new")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(runner.subprocess, "run", build)

    def request():
        city = os.environ["REFRESH_CITY"]

        def ask():
            found.events.append(("asked", city))
            answer = found.answers.get(city)
            if answer:
                answer()
            found.events.append(("loaded", city))
            return {"new_price_universe_id": f"{city}-new", "old_price_universe_id": f"{city}-old", "changed": True}

        return ask

    monkeypatch.setattr(runner, "_reload_request", request)
    found.state = lambda city: cq.read_json(scoped_environment(next(s for s in SCOPES if s["city"] == city))["DEMAND_REFRESH_STATE_PATH"], {})
    return found


def test_the_next_list_is_built_while_the_app_loads_the_last_one(world, monkeypatch):
    building = threading.Event()
    build = runner.subprocess.run

    def second_is_built(command, **known):
        if "Eskilstuna" in command:
            building.set()
        return build(command, **known)

    monkeypatch.setattr(runner.subprocess, "run", second_is_built)
    world.answers["Jönköping"] = lambda: building.wait(20) or pytest.fail("the next build waited for the app")
    before = dict(os.environ)
    outcomes = runner._refresh_queue_served(LOCK, SCOPES)
    assert [(row["city"], row["exit_code"]) for row in outcomes] == [(city, 0) for city in CITIES] and dict(os.environ) == before

    # One loading at a time, and none is left when the lock is given back.
    asked = [event for event in world.events if event[0] in {"asked", "loaded"}]
    assert asked == [(what, city) for city in CITIES for what in ("asked", "loaded")]
    for city in CITIES:
        state = world.state(city)
        assert "pending_runtime" not in state and state["failures"] == 0 and state["last_success_at"] and state["last_check"]["exit_code"] == 0
    assert runner._refresh_queue_served(LOCK, SCOPES) == []


def test_without_memory_for_both_the_next_build_waits_for_the_app(world, monkeypatch):
    monkeypatch.setattr(runner, "_room_for_both", lambda: False)
    assert [row["exit_code"] for row in runner._refresh_queue_served(LOCK, SCOPES)] == [0, 0, 0]
    assert [event for event in world.events if event[0] != "status"] == [
        (what, city) for city in CITIES for what in ("build", "asked", "loaded")]


def test_a_list_the_app_refuses_is_taken_back_and_built_again_later(world):
    def refuse():
        raise runner.RuntimeReloadRejected("HTTPError")

    world.answers["Jönköping"] = refuse
    old = world.store.active["Jönköping"]
    outcomes = runner._refresh_queue_served(LOCK, SCOPES)
    assert [row["exit_code"] for row in outcomes] == [1, 0, 0]
    assert world.store.active["Jönköping"] == old and world.store.read_active("Eskilstuna").universe_id == "Eskilstuna-new"
    state = world.state("Jönköping")
    assert state["failures"] == 1 and state["retry_at"] and state["taken_in_at"]
    assert "last_success_at" not in state and "pending_runtime" not in state


def test_a_list_the_app_did_not_answer_about_is_loaded_at_the_next_pass_without_a_new_build(world, monkeypatch):
    def down():
        raise runner.RuntimeReloadUnavailable("URLError")

    world.answers["Norrköping"] = down
    outcomes = runner._refresh_queue_served(LOCK, SCOPES)
    assert [row["exit_code"] for row in outcomes] == [0, 0, 2]
    state = world.state("Norrköping")
    assert state["pending_runtime"] == {"universe_id": "Norrköping-new"} and state["failures"] == 0
    assert world.store.read_active("Norrköping").universe_id == "Norrköping-new"

    world.answers.clear()
    world.events.clear()
    assert [row["exit_code"] for row in runner._refresh_queue_served(LOCK, SCOPES)] == [0]
    assert ("loaded", "Norrköping") in world.events and not [event for event in world.events if event[0] == "build"]
    assert "pending_runtime" not in world.state("Norrköping")


def test_a_build_that_fails_leaves_the_app_and_the_others_alone(world, monkeypatch):
    build = runner.subprocess.run
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda command, **known: SimpleNamespace(returncode=1) if "Eskilstuna" in command else build(command, **known))
    outcomes = runner._refresh_queue_served(LOCK, SCOPES)
    assert [row["exit_code"] for row in outcomes] == [0, 1, 0]
    assert ("asked", "Eskilstuna") not in world.events and world.state("Eskilstuna")["failures"] == 1
    assert "pending_runtime" not in world.state("Jönköping")


def test_the_quiet_hours_count_both_the_build_and_the_loading(world, monkeypatch):
    ticks = iter(range(0, 100_000, 100))
    monkeypatch.setattr(runner, "monotonic", lambda: next(ticks))
    runner._refresh_queue_served(LOCK, SCOPES[:1], clock=lambda: 0)
    assert world.state("Jönköping")["build_seconds"] == 200  # A hundred for each.
