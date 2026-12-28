import json
import threading
from types import SimpleNamespace

import pytest
from app.services.source_facts_prewarm import schedule_source_facts_prewarm


def _settings(complete=True, enabled=True, policy="smako-current-library-v2"):
    return SimpleNamespace(complete_recipes_enabled=complete, source_facts_prewarm_enabled=enabled,
                           library_search_policy=policy)


def _universe(name):
    return SimpleNamespace(universe=SimpleNamespace(universe_id=name))


def _prepare(prepared, facts, *, portions):
    assert portions == (1, 2, 3, 4)
    return {"ready": True, "persistence_failures": 0, "content_variants": 2462,
            "portion_views": {str(n): 2462 for n in portions}}


@pytest.mark.parametrize("policy, historical", [
    ("smako-current-library-v2", False), ("smako-verified-reference-v1", True), ("legacy", True),
])
def test_policy_prepares_required_indexes_without_eager_history(monkeypatch, policy, historical):
    from app.services import recipe_library

    calls = []
    for name in ("_registered", "_registered_history", "_current_issued_index",
                 "_issued_index", "_registered_portions"):
        monkeypatch.setattr(recipe_library, name,
                            lambda *args, name=name: calls.append((name, args)))
    result = schedule_source_facts_prewarm(_settings(policy=policy), [_universe("u")],
        loader=lambda p: {}, preparer=_prepare, start=False)
    assert result["status"] == "ready"
    assert (("_registered_history", ()) in calls) is historical
    index = "_issued_index" if historical else "_current_issued_index"
    other = "_current_issued_index" if historical else "_issued_index"
    assert [(name, args) for name, args in calls if name == index] == [
        (index, (n,)) for n in (1, 2, 3, 4)]
    assert not any(name == other for name, _ in calls)


def test_loads_each_active_universe_with_the_shared_loader():
    seen = []
    report = schedule_source_facts_prewarm(
        _settings(), [_universe("lund"), _universe("malmo")],
        loader=lambda prepared: seen.append(prepared.universe.universe_id) or {"k": 1}, start=False,
        library_warmer=lambda: seen.append("library"), preparer=_prepare)

    assert seen == ["library", "lund", "malmo"]
    assert report["status"] == "ready"
    assert [r["fact_rows"] for r in report["universes"]] == [1, 1]
    assert all(r["shared_preparation"]["portion_views"] ==
               {str(n): 2462 for n in (1, 2, 3, 4)} for r in report["universes"])


def test_failure_is_recorded_and_never_raised():
    def broken(prepared):
        raise OSError("missing raw snapshot")

    report = schedule_source_facts_prewarm(_settings(), [_universe("lund")], loader=broken, start=False,
                                           library_warmer=lambda: None)

    assert report["status"] == "partial"
    assert report["universes"][0] == {"universe_id": "lund", "status": "failed",
                                      "error_type": "OSError", "seconds": report["universes"][0]["seconds"]}


def test_not_run_without_complete_recipes_or_when_disabled():
    def loader(prepared):
        raise AssertionError("must not load")

    assert schedule_source_facts_prewarm(_settings(complete=False), [_universe("x")], loader=loader)["status"] == "not_run"
    assert schedule_source_facts_prewarm(_settings(enabled=False), [_universe("x")], loader=loader)["status"] == "not_run"


def test_runs_in_a_background_thread_without_blocking_startup():
    release, done = threading.Event(), threading.Event()

    def slow(prepared):
        release.wait(5)
        done.set()
        return {}

    report = schedule_source_facts_prewarm(_settings(), [_universe("lund")], loader=slow,
                                           library_warmer=lambda: None, preparer=_prepare)
    assert report["status"] in {"scheduled", "running"}
    release.set()
    assert done.wait(5)


def test_library_warm_failure_is_recorded_and_facts_still_load():
    def broken_library():
        raise RuntimeError("manifest")

    report = schedule_source_facts_prewarm(_settings(), [_universe("lund")], loader=lambda p: {},
                                           start=False, library_warmer=broken_library, preparer=_prepare)

    assert report["library"]["status"] == "failed"
    assert report["universes"][0]["status"] == "ready"
    assert report["status"] == "partial"


def test_prepares_the_same_universe_and_facts_without_changing_them(monkeypatch):
    from app.services import meal_prepared_artifacts

    prepared = _universe("new-price-generation")
    facts = {("store", "product"): object()}
    seen = []

    def prepare(actual, loaded, *, portions):
        assert actual is prepared and loaded is facts
        seen.append((actual.universe.universe_id, portions))
        return _prepare(actual, loaded, portions=portions)

    monkeypatch.setattr(meal_prepared_artifacts, "prepare_current_sources", prepare)
    report = schedule_source_facts_prewarm(_settings(), [prepared], loader=lambda p: facts,
                                          library_warmer=lambda: None, start=False)

    assert seen == [("new-price-generation", (1, 2, 3, 4))]
    assert report["status"] == "ready" and len(facts) == 1


def test_partial_persistence_is_reported_without_rejecting_the_universe(caplog):
    import logging
    prepared = _universe("retained-valid-prices")
    # Another test can stop uvicorn's logger from reaching the root logger;
    # listen on the logger itself so the check does not depend on test order.
    server_log = logging.getLogger("uvicorn.error")
    server_log.addHandler(caplog.handler)
    try:
        with caplog.at_level(logging.INFO, logger="uvicorn.error"):
            report = schedule_source_facts_prewarm(_settings(), [prepared], loader=lambda p: {},
                library_warmer=lambda: None, start=False,
                preparer=lambda *args, **kwargs: {"ready": False, "persistence_failures": 1})
    finally:
        server_log.removeHandler(caplog.handler)

    assert report["status"] == "partial"
    assert report["universes"][0]["error_type"] == "RuntimeError"
    # The server log names the reason (2026-12-04: a failure without one).
    assert any("status=failed" in r.getMessage() and "error_type=RuntimeError" in r.getMessage()
               and "persistence_failures=1" in r.getMessage() for r in caplog.records)
    assert prepared.universe.universe_id == "retained-valid-prices"


def test_legacy_keeps_the_existing_fact_load_without_current_library_preparation():
    seen = []
    def forbidden(*args, **kwargs):
        raise AssertionError("legacy must not prepare the current library")
    report = schedule_source_facts_prewarm(_settings(policy="legacy"), [_universe("legacy")],
        loader=lambda p: seen.append(p) or {}, library_warmer=lambda: None,
        start=False, preparer=forbidden)
    assert len(seen) == 1 and report["status"] == "ready"
    assert "shared_preparation" not in report["universes"][0]


def test_only_one_heavy_preparation_runs_at_a_time():
    entered, release, second_entered = threading.Event(), threading.Event(), threading.Event()

    def first(prepared, facts, *, portions):
        entered.set()
        assert release.wait(5)
        return _prepare(prepared, facts, portions=portions)

    def second(prepared, facts, *, portions):
        second_entered.set()
        return _prepare(prepared, facts, portions=portions)

    schedule_source_facts_prewarm(_settings(), [_universe("first")], loader=lambda p: {},
                                 library_warmer=lambda: None, preparer=first)
    assert entered.wait(5)
    try:
        schedule_source_facts_prewarm(_settings(), [_universe("second")], loader=lambda p: {},
                                     library_warmer=lambda: None, preparer=second)
        assert not second_entered.wait(0.1)
    finally:
        release.set()
    assert second_entered.wait(5)


def test_what_is_prepared_is_set_aside_so_no_collection_stops_the_site_for_it(monkeypatch):
    from contextlib import contextmanager

    from app.services import source_facts_prewarm

    steps = []

    @contextmanager
    def building():
        steps.append("start")
        yield
        steps.append("aside")

    monkeypatch.setattr(source_facts_prewarm, "building_what_stays", building)
    schedule_source_facts_prewarm(
        _settings(), [_universe("lund")], start=False, preparer=_prepare,
        loader=lambda prepared: steps.append(prepared.universe.universe_id) or {},
        library_warmer=lambda: steps.append("library"))
    assert steps == ["start", "library", "lund", "aside"]


@pytest.mark.parametrize("sort_keys", [False, True])
@pytest.mark.parametrize("count", [0, 1, 499, 500, 501, 1203])
def test_large_lists_are_written_some_rows_at_a_time_with_the_same_text(monkeypatch, count, sort_keys):
    """One json.dumps of a city's facts held the interpreter for 3.5 s and the whole site waited."""
    from app.services import meal_prepared_artifacts as artifacts

    rows = [{"vara": f"Ägg [{i}], \"stora\"", "b": [i, None, 1.5], "a": {"ö": "å", "c": []}} for i in range(count)]
    whole = json.dumps(rows, ensure_ascii=False, sort_keys=sort_keys, separators=(",", ":"))
    largest = []
    dumps = json.dumps
    monkeypatch.setattr(artifacts.json, "dumps", lambda value, **how: largest.append(len(value)) or dumps(value, **how))
    assert b"".join(artifacts.rows_in_pieces(rows, sort_keys=sort_keys)) == whole.encode()
    assert max(largest, default=0) <= artifacts.ROWS_AT_A_TIME
    if sort_keys:
        assert artifacts.payload_bytes(rows) == whole.encode()


def test_what_the_start_no_longer_waits_for_runs_first_and_never_stops_the_rest():
    steps = []

    def first():
        steps.append("first")
        raise RuntimeError("no projection")

    report = schedule_source_facts_prewarm(
        _settings(), [_universe("lund")], start=False, preparer=_prepare, first=first,
        loader=lambda prepared: steps.append(prepared.universe.universe_id) or {},
        library_warmer=lambda: steps.append("library"))
    assert steps == ["first", "library", "lund"] and report["status"] == "ready"


def test_it_also_runs_when_the_rest_is_switched_off():
    steps = []
    settings = _settings()
    settings.source_facts_prewarm_enabled = False
    report = schedule_source_facts_prewarm(settings, [_universe("lund")], start=False, first=lambda: steps.append(1))
    assert steps == [1] and report["status"] == "not_run"
