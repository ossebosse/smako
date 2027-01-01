"""Collection for municipalities that are not live (owner request 2026-12-26)."""
import json
from datetime import UTC, datetime, timedelta

import pytest

from deploy.scripts import run_municipal_collection as worker
from grocery_data import collection_queue_cli as cli
from grocery_data.app.services import collection_queue as cq

NOON = datetime(2026, 12, 28, 11, 0, tzinfo=UTC)


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("GROCERY_DATABASE_URL", f"sqlite+pysqlite:///{(tmp_path / 'live/grocery_data.sqlite').as_posix()}")
    monkeypatch.setenv("PRICE_UNIVERSE_CACHE_ROOT", str(tmp_path / "live/universes"))
    monkeypatch.setenv("GROCERY_RAW_SNAPSHOT_ROOT", str(tmp_path / "live/raw"))
    for name in ("COOP_MUNICIPAL_OFFERS_ROOT", "HEMKOP_MUNICIPAL_ROOT", "ICA_STRUCTURED_OFFERS_ROOT", "LIDL_MUNICIPAL_ROOT", "WILLYS_FLYER_ROOT"):
        monkeypatch.setenv(name, str(tmp_path / "live" / name.lower()))
    monkeypatch.delenv("MUNICIPAL_COLLECTION_SCOPE_PATH", raising=False)
    return cq.queue_root()


def enable(root, *codes, lanes=("lidl",)):
    ranked = {row["municipality_code"]: row for row in cq.largest_municipalities()}
    cq.write_json(root / "queue.json", {"schema": cq.SCHEMA, "lanes": list(lanes), "municipalities": {
        code: {"postal_code": ranked[code]["postal_code"], "rank": ranked[code]["rank"], "enabled": True} for code in codes}})


def run(root, lane, step, *, now=NOON, live=(), free=500 * 1024**3):
    clock = iter(now + timedelta(minutes=n) for n in range(1000))
    return worker.run_lane(root, lane, set(live), step=step, tidy=lambda *_: None, clock=lambda: next(clock), free=lambda: free)


def test_the_forty_largest_municipalities_have_their_own_build_postcode():
    from app.services.postal_locations import lookup_postcode

    rows = cq.largest_municipalities()
    assert len(rows) == 40 and len({r["postal_code"] for r in rows}) == 40
    assert [r["population"] for r in rows] == sorted((r["population"] for r in rows), reverse=True)
    for row in rows:
        assert lookup_postcode(row["postal_code"])["municipality_code"] == row["municipality_code"], row["name"]


def test_every_path_of_a_lane_is_inside_its_own_folder(root):
    enable(root, "1480", lanes=cq.LANES)
    for lane in cq.LANES:
        env = cq.lane_environment(root, lane, "1480")
        base = (root / lane).resolve()
        for name in (*cq.SOURCE_ROOTS, "GROCERY_RAW_SNAPSHOT_ROOT", "PRICE_UNIVERSE_CACHE_ROOT", "MUNICIPAL_COLLECTION_SCOPE_PATH",
                     "REFRESH_REPORT_DIR", "DEMAND_REFRESH_STATE_PATH", "REFRESH_RUNNER_STATUS_PATH"):
            assert base in cq.Path(env[name]).resolve().parents, (lane, name)
        assert base.as_posix() in env["GROCERY_DATABASE_URL"]
        assert env["MUNICIPAL_REFRESH_SCOPE"] == "1480" and env["REFRESH_CITY"] == "Göteborg"


def test_no_live_path_is_left_in_what_a_step_gets(root, monkeypatch):
    enable(root, "1480", lanes=cq.LANES)
    live = root.parent
    monkeypatch.setenv("WILLYS_MUNICIPAL_CONFIG", str(live / "willys-config.json"))
    monkeypatch.setenv("LIDL_MUNICIPAL_OFFERS_ROOT", str(live / "lidl-municipal"))
    monkeypatch.setenv("SOMETHING_ADDED_LATER", str(live / "reports/operations/new.json"))
    for lane in cq.LANES:
        env = cq.lane_environment(root, lane, "1480")
        assert "WILLYS_MUNICIPAL_CONFIG" not in env and "SOMETHING_ADDED_LATER" not in env
        assert not [k for k, v in env.items() if live.as_posix() in v.replace("\\", "/") and "municipal-queue" not in v]


def answers(shops, good):
    return {"shops": shops, "shops_ok": good, "answers": {str(n): n < good for n in range(shops)}}


def test_missing_shops_of_a_collected_municipality_are_asked_again_soon():
    """2026-12-27: 53 of 60 Coop shops answered and the other seven would have waited a week."""
    unit, state, at = {"id": "0180", "kind": "offers"}, {}, NOON
    waits = []
    # The shops that failed are asked again, and fewer of them are missing each time.
    for shops, good, minutes in ((60, 53, 5), (60, 57, 1), (60, 59, 1), (60, 60, 1)):
        done = at + timedelta(minutes=minutes)
        cq.record(state, unit, status="ok", started=at, finished=done, facts=answers(shops, good))
        row = state["units"]["0180"]
        assert row["failures"] == 0 and row["seconds"] == 300 and row["last_success_at"] == done.isoformat()
        waits.append(row.get("next_attempt_at") and cq.datetime.fromisoformat(row["next_attempt_at"]) - done)
        at = done
    assert waits == [timedelta(minutes=15), timedelta(minutes=30), timedelta(minutes=60), None]
    assert cq.due_units([unit], state, now=at + timedelta(days=6)) == []
    for _ in range(9):
        cq.record(state, unit, status="ok", started=at, finished=at, facts=answers(2, 1))
    assert state["units"]["0180"]["next_attempt_at"] == (at + timedelta(days=1)).isoformat()


@pytest.mark.parametrize(("status", "good"), [("ok", 53), ("failed", 0)])
def test_nothing_due_yet_is_not_a_finished_round(status, good):
    """2026-12-27: the job's own retry time had not come, and seven missing Coop shops were forgotten."""
    unit, state = {"id": "0180", "kind": "offers"}, {}
    cq.record(state, unit, status=status, started=NOON, finished=NOON + timedelta(minutes=5), facts=answers(60, good))
    before, asked = dict(state["units"]["0180"]), NOON + timedelta(minutes=20)
    cq.record(state, unit, status="ok", started=asked, finished=asked, facts={"job_status": "not_due", "shops": 0, "shops_ok": 0})
    changed = {"last_attempt_at": asked.isoformat(), "next_attempt_at": (asked + timedelta(minutes=15)).isoformat()}
    assert state["units"]["0180"] == {**before, **changed}
    assert cq.due_units([unit], state, now=asked + timedelta(minutes=15)) == [unit]


@pytest.mark.parametrize("before,live,waits_for_morning", [
    ({}, True, True), ({"failures": 1}, True, False), ({"missing": ["1"], "missing_tries": 1}, True, False), ({}, False, False)])
def test_a_live_municipality_without_the_chain_is_asked_once_a_morning(before, live, waits_for_morning):
    yesterday = datetime(2026, 12, 29, 8, 11, tzinfo=UTC)
    at, morning = datetime(2026, 12, 30, 10, 0, tzinfo=UTC), datetime(2026, 12, 31, 4, 17, tzinfo=UTC)
    unit = {"id": "0115", "kind": "offers", "shop": None, "municipality_code": "0115", "live": live}
    state = {"units": {"0115": {"last_success_at": yesterday.isoformat(), **before}}}
    cq.record(state, unit, status="ok", started=at, finished=at, facts={"job_status": "not_due", "shops": 0, "shops_ok": 0})
    assert state["units"]["0115"]["next_attempt_at"] == (morning if waits_for_morning else at + timedelta(minutes=15)).isoformat()
    if waits_for_morning:
        assert cq.due_units([unit], state, now=morning - timedelta(minutes=1), live={"0115"}) == []
        assert cq.due_units([unit], state, now=morning, live={"0115"}) == [unit]


def test_an_answer_without_news_does_not_build_the_list_again(root, monkeypatch):
    """2026-12-30: a dozen lists were built every quarter of an hour, Stockholm's for 13 minutes each time."""
    enable(root, "0180")
    left, answers = [], []
    monkeypatch.setattr(worker, "leave_ready", lambda _root, _lane, code: left.append(code) or True)

    def visit(at, job_status, missing=("7",)):
        def step(*_):
            answers.append(job_status)
            asked = {} if job_status == "not_due" else {"6": True, **dict.fromkeys(missing, False)}
            return {"status": "ok", "facts": {"job_status": job_status, "answers": asked}}

        ticks = iter(at + timedelta(seconds=n) for n in range(100))
        worker.run_lane(root, "lidl", set(), step=step, tidy=lambda *_: None, clock=lambda: next(ticks),
                        free=lambda: 500 * 1024**3, served=lambda: {"0180"})
        return len(answers), len(left)

    morning = datetime(2026, 12, 30, 5, 6, tzinfo=UTC)  # After the quiet hour.
    assert visit(morning, "completed") == (1, 1)
    # One shop is missing, and the chain's own job says that its turn has not come.
    assert visit(morning + timedelta(minutes=16), "not_due") == (2, 1)
    assert visit(morning + timedelta(minutes=32), "not_due") == (3, 1)
    assert visit(morning + timedelta(minutes=48), "completed", missing=()) == (4, 2)  # The shop answered.
    # The next morning an earlier copy may have collected and stopped before it left anything.
    assert visit(morning + timedelta(days=1), "not_due") == (5, 3)


def test_a_shop_that_was_not_asked_is_still_missing(root):
    """2026-12-27: one of eight missing Coop shops was due, answered, and the other seven were forgotten."""
    unit, state = {"id": "0180", "kind": "offers"}, {}

    def step(minute, outcomes):
        at = NOON + timedelta(minutes=minute)
        result = cli.judge({"status": "completed", "outcomes": {k: {"status": v} for k, v in outcomes.items()}})
        cq.record(state, unit, status=result["status"], started=at, finished=at, facts=result["facts"])
        return state["units"]["0180"]

    assert step(0, {"1": "partial_candidate", "2": "partial_candidate", "57": "failed", "61": "failed"})["missing"] == ["57", "61"]
    row = step(15, {"57": "partial_candidate"})
    assert row["missing"] == ["61"] and row["next_attempt_at"] and "answers" not in row["facts"]
    assert step(45, {"61": "failed"})["missing"] == ["61"]
    row = step(60, {"61": "partial_candidate"})
    assert row["missing"] == [] and "next_attempt_at" not in row


def test_a_shop_the_municipality_no_longer_has_is_not_missing():
    """2026-12-30: Coop's café in Karlstad (3709) was asked for campaigns again and again."""
    unit, state = {"id": "1780", "kind": "offers"}, {}

    def step(minute, outcomes, **said):
        at = NOON + timedelta(minutes=minute)
        result = cli.judge({"status": "completed", "outcomes": {k: {"status": v} for k, v in outcomes.items()}, **said})
        cq.record(state, unit, status=result["status"], started=at, finished=at, facts=result["facts"])
        return state["units"]["1780"]

    good = {"1": "partial_candidate", "2": "partial_candidate"}
    assert step(0, {**good, "3": "failed", "3709": "failed"}, selected_shops=["1", "2", "3", "3709"])["missing"] == ["3", "3709"]
    # Shop 3 is still one of the municipality's: not asked is not the same as answered.
    row = step(15, good, selected_shops=["1", "2", "3"])
    assert row["missing"] == ["3"] and row["next_attempt_at"] and "selected_shops" not in row["facts"]
    row = step(45, {"3": "partial_candidate"}, selected_shops=["1", "2", "3"])
    assert row["missing"] == [] and "next_attempt_at" not in row


def test_campaigns_come_before_full_catalogues():
    """2026-12-26: five webshops of 26 minutes each came before two municipalities' campaigns."""
    rows = [{"id": "0180", "kind": "offers"}, {"id": "0180:1", "kind": "shop"}, {"id": "0180:2", "kind": "shop"}]
    long_ago = (NOON - timedelta(days=30)).isoformat()
    state = {"units": {"0180": {"last_success_at": long_ago}, "0180:2": {"last_success_at": long_ago}}}
    assert [r["id"] for r in cq.due_units(rows, state, now=NOON)] == ["0180", "0180:1", "0180:2"]
    state["units"]["0180"]["next_attempt_at"] = (NOON + timedelta(minutes=15)).isoformat()
    assert [r["id"] for r in cq.due_units(rows, state, now=NOON)] == ["0180:1", "0180:2"]


def test_a_new_coop_webshop_is_never_collected_before_it_is_approved(root):
    from grocery_data.app.domain.coop_syd_base import WEBSHOP_SEARCH

    enable(root, "0180", "1480", "1283", lanes=("coop",))
    assert set(cq.lane_environment(root, "coop", "1480")["COOP_ONLINE_CONTEXT_IDS"].split(",")) == {"730400", *WEBSHOP_SEARCH}
    assert cq.online_shops(root, "coop", "1480") == ["126350", "252500", "252600", "255500"] and len(cq.online_shops(root, "coop", "0180")) == 6
    # Nykvarn has no Coop with a webshop, and Helsingborg's shops have Coop Online Syd from Lund's collection.
    assert cq.online_shops(root, "coop", "0140") == cq.online_shops(root, "coop", "1283") == []


def test_live_municipalities_and_those_not_enabled_are_left_alone(root):
    enable(root, "1281", "1480", "0180")
    seen = []
    assert run(root, "lidl", lambda _r, _l, unit: seen.append(unit["id"]) or {"status": "ok"}, live={"1281"}) == 2
    assert seen == ["0180", "1480"]  # The largest first.
    # Once a week: nothing more is due the next day, all of it again after seven days.
    assert run(root, "lidl", lambda *_: {"status": "ok"}, live={"1281"}, now=NOON + timedelta(days=1)) == 0
    assert run(root, "lidl", lambda *_: {"status": "ok"}, live={"1281"}, now=NOON + timedelta(days=7, minutes=10)) == 2
    assert run(root, "hemkop", lambda *_: {"status": "ok"}) == 0


def test_a_failed_step_is_tried_again_soon_and_does_not_stop_the_others(root):
    enable(root, "1480", "0180")
    assert run(root, "lidl", lambda _r, _l, unit: {"status": "failed" if unit["id"] == "0180" else "ok"}) >= 2
    state = cq.read_json(root / "lidl/state.json", {})
    assert state["units"]["1480"]["last_success_at"] and state["units"]["0180"]["failures"] >= 1
    again = datetime.fromisoformat(state["units"]["0180"]["next_attempt_at"])
    assert again - datetime.fromisoformat(state["units"]["0180"]["last_attempt_at"]) >= timedelta(minutes=15)


def test_a_refusal_stops_the_chain_for_a_day(root):
    enable(root, "1480", "0180", "1280")
    assert run(root, "lidl", lambda *_: {"status": "blocked"}) == 1
    assert run(root, "lidl", lambda *_: {"status": "ok"}, now=NOON + timedelta(hours=20)) == 0
    assert cq.read_json(root / "lidl/state.json", {})["waiting"] == "refused_by_the_shop"
    assert run(root, "lidl", lambda *_: {"status": "ok"}, now=NOON + timedelta(hours=25)) == 3


@pytest.mark.parametrize(("clock", "steps"), [("2026-12-27T23:30:00+00:00", 1), ("2026-12-28T01:20:00+00:00", 0),
                                                ("2026-12-28T04:00:00+00:00", 0), ("2026-12-28T05:50:00+00:00", 1)])
def test_the_live_municipalities_have_the_night_to_themselves(root, clock, steps):
    enable(root, "1480")
    assert run(root, "lidl", lambda *_: {"status": "ok"}, now=datetime.fromisoformat(clock)) == steps


@pytest.mark.parametrize(("clock", "steps"), [("2026-12-29T01:20:00+00:00", 1), ("2026-12-29T03:55:00+00:00", 0),
                                                ("2026-12-29T04:30:00+00:00", 0), ("2026-12-29T05:05:00+00:00", 1)])
def test_other_nights_only_the_morning_campaigns_need_quiet(root, clock, steps):
    """Only the night to Monday collects every base price (owner decision 2026-12-27)."""
    enable(root, "1480")
    assert run(root, "lidl", lambda *_: {"status": "ok"}, now=datetime.fromisoformat(clock)) == steps


def test_the_queue_waits_when_the_disk_is_needed_by_the_live_site(root):
    enable(root, "1480")
    assert run(root, "lidl", lambda *_: {"status": "ok"}, free=59 * 1024**3) == 0
    assert cq.read_json(root / "lidl/state.json", {})["waiting"] == "disk_floor"


@pytest.mark.parametrize(("removes", "steps", "waiting"), [(True, 2, None), (False, 0, "chain_folder_full")])
def test_a_full_folder_is_tidied_before_the_chain_waits(root, monkeypatch, removes, steps, waiting):
    """2026-12-31: tidying followed a finished step only, so City Gross's full folder stayed full."""
    enable(root, "1480", "0380")
    monkeypatch.setattr(cq, "folder_bytes", lambda path: old.stat().st_size * 1024**3 if old.exists() else 0)
    old, tidied = root / "lidl" / "old-round", []
    old.parent.mkdir(parents=True)
    old.write_bytes(b"x" * 30)

    def tidy(_root, lane, code):
        tidied.append((lane, code))
        if removes:
            old.unlink(missing_ok=True)

    ticks = iter(NOON + timedelta(minutes=n) for n in range(1000))
    assert worker.run_lane(root, "lidl", set(), step=lambda *_: {"status": "ok"}, tidy=tidy, clock=lambda: next(ticks),
                           free=lambda: 500 * 1024**3) == steps
    assert cq.read_json(root / "lidl/state.json", {}).get("waiting") == waiting
    assert tidied[0] == ("lidl", "1480") and len(tidied) == (2 if removes else 1)  # And once more after the last step.


def test_hemkop_shops_come_from_the_official_store_list_one_at_a_time(root, monkeypatch):
    enable(root, "1480", lanes=("hemkop",))
    monkeypatch.setattr(cq, "online_shops", lambda _r, lane, code: ["4001", "4002"] if (root / "read").exists() else [])
    seen = []

    def step(_root, _lane, unit):
        (root / "read").touch()
        seen.append((unit["id"], cq.lane_environment(root, "hemkop", "1480", shop=unit["shop"])["MUNICIPAL_HEMKOP_DUE_STORE_IDS"]))
        return {"status": "ok"}

    assert run(root, "hemkop", step) == 3
    assert seen == [("1480", ""), ("1480:4001", "4001"), ("1480:4002", "4002")]


def test_the_result_of_a_job_is_judged_by_its_shops():
    assert cli.judge({"status": "completed", "outcomes": {}})["status"] == "ok"  # No shop of the chain there.
    assert cli.judge({"status": "completed", "outcomes": {"1": {"status": "success"}, "2": {"status": "failed", "error_type": "X"}}})["status"] == "ok"
    assert cli.judge({"status": "completed", "outcomes": {"1": {"status": "failed"}}})["status"] == "failed"
    assert cli.judge({"status": "inventory_failed"})["status"] == "failed"
    assert cli.judge({"status": "municipal_optional_source", "access_stop": None, "outcomes": {"1": {"status": "approved"}}})["status"] == "ok"
    assert cli.judge({"status": "x", "outcomes": {"1": {"status": "not_requested_after_access_stop"}}})["status"] == "blocked"


def test_a_missing_flyer_is_not_a_refusal_and_one_answer_is_not_a_municipality():
    """2026-12-26: Göteborg's Coop shops answered, but one X:-tra without a flyer paused the chain a day."""
    good = {str(n): {"status": "partial_candidate"} for n in range(3)}
    missing = {"status": "blocked_or_incomplete_publications", "editions": [
        {"status": "blocked_publication", "reason": "Redirect response '302 Found' to dr-saknas"}]}
    result = cli.judge({"status": "completed", "outcomes": {**good, "x": missing}})
    assert result["status"] == "ok" and result["facts"]["shops_ok"] == 3
    refused = {**missing, "editions": [{"status": "blocked_publication", "reason": "Client error '403 Forbidden'"}]}
    assert cli.judge({"status": "completed", "outcomes": {**good, "x": refused}})["status"] == "blocked"
    failed = {f"f{n}": {"status": "failed", "error_type": "ValueError"} for n in range(4)}
    assert cli.judge({"status": "completed", "outcomes": {**good, **failed}})["status"] == "failed"


@pytest.mark.parametrize("unread", [
    {"status": "blocked_or_incomplete_publications", "editions": [
        {"status": "text_ready", "import_status": "blocked_layout_or_shared_evidence",
         "blockers": ["unclassified_parser_or_shared_source_failure:explicit campaign period missing"]}]},
    {"status": "blocked_or_incomplete_publications", "editions": [
        {"status": "text_ready", "import_status": "blocked_import", "error_type": "ValueError", "reason": "bad page"}]},
    {"status": "blocked_projection"},
])
def test_what_smako_could_not_read_is_not_a_refusal(unread):
    """2026-12-28: a flyer over New Year could not be read, and all of Coop was paused for a day."""
    good = {str(n): {"status": "partial_candidate"} for n in range(3)}
    assert cli.judge({"status": "completed", "outcomes": {**good, "x": unread}})["status"] == "ok"
    assert cli.judge({"status": "completed", "outcomes": {"x": unread}})["status"] == "failed"
    refused = {**unread, "error_type": "AccessChallengeError"}
    assert cli.judge({"status": "completed", "outcomes": {**good, "x": refused}})["status"] == "blocked"


def test_enable_pause_and_status_fetch_nothing(root, capsys):
    assert cli.main(["enable", "--largest", "3", "--lane", "lidl"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["municipalities"] == ["0180", "1480", "1280"] and report["lanes"]["lidl"]["units"] == 3
    assert not report["lanes"]["coop"]["enabled"]
    cli.main(["pause", "--municipality", "1480", "--lane", "lidl"])
    report = json.loads(capsys.readouterr().out)
    assert report["municipalities"] == ["0180", "1280"] and not report["lanes"]["lidl"]["enabled"]
    with pytest.raises(SystemExit):
        cli.main(["enable", "--municipality", "0319"])


def test_the_queue_is_off_until_somebody_turns_it_on(root, monkeypatch):
    from deploy.scripts.start_cron import scheduled_jobs

    monkeypatch.delenv("MUNICIPAL_QUEUE_ENABLED", raising=False)
    assert "MUNICIPAL_QUEUE_CRON" not in dict(scheduled_jobs())
    assert worker.main() == 0 and not root.exists()
    monkeypatch.setenv("MUNICIPAL_QUEUE_ENABLED", "true")
    assert dict(scheduled_jobs())["MUNICIPAL_QUEUE_CRON"] == "run_municipal_collection.py"


def test_a_chain_at_work_does_not_hold_up_the_others(root, monkeypatch):
    """2026-12-28: Lidl's second try and four new municipalities waited hours for Hemköp's shops."""
    from grocery_data.app.services.manual_refresh_operations import RefreshRunLock

    enable(root, "1480", lanes=("hemkop", "lidl", "coop"))
    monkeypatch.setattr(cli, "live_codes", set)
    monkeypatch.setenv("MUNICIPAL_QUEUE_ENABLED", "true")
    asked = []

    def run_lane(root, lane, live, served):
        asked.append(lane)
        if lane == "coop":
            raise OSError("this chain stops, and lets go of its lock")

    monkeypatch.setattr(worker, "run_lane", run_lane)
    with RefreshRunLock(root / "hemkop/lane.lock"):
        assert worker.main() == 2 and sorted(asked) == ["coop", "lidl"]
    asked.clear()
    assert worker.main() == 2 and sorted(asked) == ["coop", "hemkop", "lidl"]


def test_a_step_refuses_to_run_outside_its_folder(monkeypatch):
    monkeypatch.delenv("MUNICIPAL_QUEUE_LANE", raising=False)
    with pytest.raises(RuntimeError, match="own chain"):
        cli.asyncio.run(cli.run_unit("lidl", "1480", None))


@pytest.mark.parametrize("error, status", [("HemkopNoOnlineCatalogFetchError", "ok"), ("ConnectorFetchError", "failed"),
                                           ("HemkopAccessChallengeFetchError", "blocked")])
def test_a_shop_without_products_online_has_answered(root, monkeypatch, error, status):
    """Hemköp Västerås C, 2026-12-28: on the list of online shops, with nothing in it."""
    from grocery_data import __main__ as collection

    enable(root, "1980", lanes=("hemkop",))
    _in_the_lane(root, monkeypatch, "1980", lane="hemkop")

    async def collect(args):
        return {"results": [{"context_store_id": "4265", "status": "failed", "error_type": error}]}, 1

    monkeypatch.setattr(collection, "_run_collect_all", collect)
    answer = cli.asyncio.run(cli.run_unit("hemkop", "1980", "4265"))
    assert answer["status"] == status and answer["facts"]["reasons"] == [error]
    assert answer["facts"].get("no_online_catalog", False) is (status == "ok")

    now = datetime(2026, 12, 28, 19, tzinfo=UTC)
    state = cq.record({}, {"id": "1980:4265", "kind": "shop"}, status=answer["status"], facts=answer["facts"], started=now, finished=now)
    monkeypatch.setattr(cq, "online_shops", lambda root, lane, code: ["4265"] if lane == "hemkop" else [])
    (root / "hemkop").mkdir(parents=True, exist_ok=True)
    (root / "hemkop/state.json").write_text(json.dumps(state), encoding="utf-8")
    lane = cq.status_report(root, set(), now=now)["lanes"]["hemkop"]
    assert lane["no_online_catalog"] == (["1980:4265"] if status == "ok" else [])
    assert lane["failing"] == ([] if status == "ok" else ["1980:4265"])


def test_willys_full_catalogue_is_awaited_from_the_owners_computer_and_never_fetched_here(root, monkeypatch, capsys):
    from grocery_data import municipal_cli

    enable(root, "1480", "0180", "1280", lanes=("lidl", "willys"))
    monkeypatch.setattr(cli, "live_codes", lambda: {"1280"})
    monkeypatch.setattr(municipal_cli, "refresh_scopes", lambda: [{"municipality_code": "1280", "city": "Malmö", "sources": ["willys"]}])
    asked = []
    monkeypatch.setattr(worker, "run_lane", lambda root, lane, live, served: asked.append(lane))
    monkeypatch.setenv("MUNICIPAL_QUEUE_ENABLED", "true")
    assert worker.main() == 0 and asked == ["lidl"]
    monkeypatch.undo()
    monkeypatch.setenv("GROCERY_DATABASE_URL", f"sqlite+pysqlite:///{(root.parent / 'grocery_data.sqlite').as_posix()}")
    with pytest.raises(ValueError, match="delivered"):
        run(root, "willys", None)

    monkeypatch.setattr(cli, "live_codes", lambda: {"1280"})
    monkeypatch.setattr(municipal_cli, "refresh_scopes", lambda: [{"municipality_code": "1280", "city": "Malmö", "sources": ["willys"]}])

    monkeypatch.setattr(cq, "quiet_until", lambda now, *, seconds: None)

    def scopes(*extra):
        assert municipal_cli.main(["relay-scopes", *extra]) == 0
        return json.loads(capsys.readouterr().out)["municipalities"]

    live = {"municipality_code": "1280", "city": "Malmö"}
    monkeypatch.setenv("MUNICIPAL_QUEUE_ENABLED", "false")
    assert scopes("--queued") == [live]
    monkeypatch.setenv("MUNICIPAL_QUEUE_ENABLED", "true")
    assert scopes() == [live]  # a relay from before 2026-12-28 would treat them as live
    assert scopes("--queued") == [live, {"municipality_code": "0180", "city": "Stockholm", "queued": True},
                                  {"municipality_code": "1480", "city": "Göteborg", "queued": True}]
    monkeypatch.setattr(cq, "quiet_until", lambda now, *, seconds: now if seconds == 3 * 3600 else None)
    assert scopes("--queued") == [live]  # the delivery would arrive while the live ones are collected
    monkeypatch.setattr(cq, "quiet_until", lambda now, *, seconds: None)
    enable(root, "1480", "0180", lanes=("lidl",))
    assert scopes("--queued") == [live]


def test_a_municipality_without_an_online_willys_is_not_asked_for(root, monkeypatch):
    """Solna, 2026-12-28: one Willys with a leaflet only, and the computer failed there at every start."""
    enable(root, "0184", "1480", "0180", lanes=("willys", "willys_flyer"))
    monkeypatch.setenv("MUNICIPAL_QUEUE_ENABLED", "true")
    now = datetime(2026, 12, 28, 21, tzinfo=UTC)

    def store_list(code, *online):
        cq.write_json(root / "willys_flyer/willys-flyer" / code / "source-state.json",
                      {"inventory": {"stores": [{"online_collection_selected": value} for value in online]}})

    def awaited():
        return set(cq.awaited_deliveries(root, "willys", set()))

    assert awaited() == {"0184", "1480", "0180"}  # no list yet: nobody knows
    store_list("0184", False, False)
    store_list("1480", False, True)
    store_list("0180")  # an empty list is no answer
    assert awaited() == {"1480", "0180"}
    lanes = cq.status_report(root, set(), now=now)["lanes"]
    assert (lanes["willys"]["units"], lanes["willys"]["no_online_catalog"]) == (2, ["0184"])
    assert (lanes["willys_flyer"]["units"], lanes["willys_flyer"]["no_online_catalog"]) == (3, [])  # its leaflet is still collected
    store_list("0184", False, True)  # it opened online: the next leaflet round shows it
    assert awaited() == {"0184", "1480", "0180"}


def _in_the_lane(root, monkeypatch, code, lane="willys"):
    from grocery_data.app.storage import create_database_engine, create_schema

    for name, value in cq.lane_environment(root, lane, code).items():
        monkeypatch.setenv(name, value)
    cq.write_lane_registry(root, lane, cq.read_queue(root), [code])
    engine = create_database_engine(cq.os.environ["GROCERY_DATABASE_URL"])
    create_schema(engine)
    engine.dispose()


@pytest.mark.asyncio
async def test_a_delivery_is_checked_and_kept_in_the_queues_own_folder(root, monkeypatch, tmp_path):
    import sqlite3

    from grocery_data.tests.test_willys_municipality import municipal_artifact

    enable(root, "1280", "1480", lanes=("willys",))
    artifact = municipal_artifact(tmp_path, monkeypatch, "1280")
    _in_the_lane(root, monkeypatch, "1280")
    first = await cli.run_unit("willys", "1280", None, str(artifact))
    assert first["status"] == "ok" and first["facts"]["shops"] == 4 and first["facts"]["products"] == 400
    again = await cli.run_unit("willys", "1280", None, str(artifact))
    assert again["facts"] == {**first["facts"], "import": "duplicate"}
    with sqlite3.connect(root / "willys/grocery_data.sqlite") as db:
        assert db.execute("SELECT chain, scope_key, state, is_active FROM catalog_snapshots").fetchall() == [("willys", "malmö", "promoted", 1)]
    assert not (root.parent / "grocery_data.sqlite").exists() and not (root.parent / "raw").exists()

    with pytest.raises(RuntimeError, match="from its file"):
        await cli.run_unit("willys", "1280", None)
    _in_the_lane(root, monkeypatch, "1480")
    with pytest.raises(ValueError, match="another municipality"):
        await cli.run_unit("willys", "1480", None, str(artifact))


def test_only_the_queues_own_inbox_goes_to_the_queue(root, monkeypatch, tmp_path):
    from types import SimpleNamespace

    from grocery_data import source_cli

    enable(root, "1480", lanes=("willys",))
    monkeypatch.setenv("MUNICIPAL_QUEUE_ENABLED", "true")
    monkeypatch.setattr(cli, "live_codes", lambda: {"1280"})
    area = SimpleNamespace(mode="municipality", municipality_code="1480")
    monkeypatch.setattr(source_cli, "verify_source_artifact", lambda path: SimpleNamespace(
        manifest=SimpleNamespace(source_scope=SimpleNamespace(geographic_area=area))))
    answer, tidied = {"status": "failed", "facts": {"error_type": "SourceArtifactError"}}, []
    monkeypatch.setattr(worker, "run_step", lambda root, lane, unit: {**answer, "facts": dict(answer["facts"])})
    monkeypatch.setattr(worker, "tidy_lane", lambda root, lane, code: tidied.append((lane, code)))
    monkeypatch.setenv("MUNICIPAL_QUEUE_MIN_FREE_GB", "0")
    ordinary, sent = (tmp_path / "source-inbox" / folder / "x.smako-source" for folder in ("willys", "queued"))
    for path in (ordinary, sent):
        path.parent.mkdir(parents=True)
        path.write_bytes(b"pages")
    assert source_cli.take_in_for_queue(ordinary) is None and ordinary.exists()

    with pytest.raises(source_cli.SourceArtifactError, match="did not take in"):
        source_cli.take_in_for_queue(sent)
    assert sent.exists() and not tidied

    monkeypatch.setenv("MUNICIPAL_QUEUE_MIN_FREE_GB", "10000000")
    with pytest.raises(source_cli.SourceArtifactError, match="disk_floor"):
        source_cli.take_in_for_queue(sent)
    assert tidied == [("willys", "1480")]  # Tidied first, but the disk is still needed.
    tidied.clear()
    monkeypatch.setenv("MUNICIPAL_QUEUE_MIN_FREE_GB", "0")

    area.municipality_code = "1280"  # went live after the file was sent
    with pytest.raises(source_cli.SourceArtifactError, match="does not wait"):
        source_cli.take_in_for_queue(sent)
    area.municipality_code = "1480"

    answer.update(status="ok", facts={"snapshot_id": "s1", "products": 5})
    assert source_cli.take_in_for_queue(sent) == {"snapshot_id": "s1", "products": 5, "activation": "collected_for_queue"}
    assert tidied == [("willys", "1480")] and not sent.exists()
    report = cq.status_report(root, {"1280"}, now=datetime.now(UTC))["lanes"]["willys"]
    assert (report["units"], report["collected_last_7_days"], report["failing"]) == (1, 1, [])
