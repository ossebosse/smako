import json
import os
import tarfile
import time
from datetime import UTC, datetime, timedelta

import pytest

from backend.tests.test_storage_maintenance import old
from deploy.scripts import municipal_retention
from deploy.scripts.municipal_retention import PACKED, prune_scope

NOW = datetime(2026, 10, 20, tzinfo=UTC)


def attempt(root, number, *, flat=False):
    identity = f"202608{number:02d}T000000-" + ("abcdef12" if flat else "abcdef123456")
    path = root / identity if flat else root / "attempts" / identity
    path.mkdir(parents=True)
    (path / "report.json").write_text("test")
    old(path)
    return path


def test_attempts_keep_pointers_and_raw_dependencies_of_a_copied_database(tmp_path):
    paths = [attempt(tmp_path, i) for i in range(1, 7)]
    needed = paths[1] / "raw/willys/store/snapshot/body.json"
    needed.parent.mkdir(parents=True)
    needed.write_text("needed by the current copied database")
    old(paths[1])
    result = prune_scope(tmp_path, protected_tokens={paths[2].name},
                         required_raw={("willys", "store", "snapshot", "body.json")},
                         now=NOW, apply=True)
    assert set(result["removed"]) == {paths[0].name, paths[3].name}
    assert needed.exists() and paths[2].exists()
    assert all(p.exists() for p in paths[-2:])


def test_flat_attempt_database_raw_and_report_are_one_retention_group(tmp_path):
    paths = [attempt(tmp_path, i, flat=True) for i in range(1, 5)]
    database = paths[0].with_suffix(".sqlite")
    database.write_bytes(b"retired database")
    old(database)
    raw = paths[0].with_name(paths[0].name + "-raw")
    raw.mkdir()
    (raw / "body").write_text("retired raw")
    old(raw)
    protected = paths[1].with_suffix(".sqlite")
    protected.write_bytes(b"current database")
    old(protected)
    result = prune_scope(tmp_path, protected_tokens={paths[1].name},
                         required_raw=set(), now=NOW, apply=True)
    assert set(result["removed"]) == {paths[0].name, database.name, raw.name}
    assert protected.exists()


@pytest.mark.parametrize("shops", [1, 40_000])  # Göteborg's state passed 4 MB: nothing was cleaned.
def test_recent_unknown_and_partial_reference_groups_survive(tmp_path, monkeypatch, shops):
    base = tmp_path / "grocery/coop"
    scope = base / "1281"
    paths = [attempt(scope, i) for i in range(1, 5)]
    unknown = scope / "manual-candidate"
    unknown.mkdir()
    old(unknown)
    state = scope / "source-state.json"
    state.write_text(json.dumps({"partial_approved": {"store": [{"database": str(paths[0] / "partial.sqlite")}]},
                                 "outcomes": ["x" * 120] * shops}))
    monkeypatch.setenv("COOP_MUNICIPAL_OFFERS_ROOT", str(base))
    monkeypatch.setattr(municipal_retention, "SOURCE_ROOTS", {"COOP_MUNICIPAL_OFFERS_ROOT": "coop"})
    monkeypatch.setattr(municipal_retention, "recovery_roots", lambda: {"grocery": tmp_path / "grocery"})
    monkeypatch.setattr(municipal_retention, "current_files", lambda: {"state": state})
    result = municipal_retention.maintain(now=NOW, apply=True)
    assert len(result["removed"]) == 1 and paths[0].exists() and unknown.exists()


def test_an_old_attempt_with_needed_raw_files_keeps_them_but_not_its_database(tmp_path):
    paths = [attempt(tmp_path, i, flat=True) for i in range(1, 6)]
    databases = [path.with_suffix(".sqlite") for path in paths]
    for database in databases:
        database.write_bytes(b"a copy of the whole history")
        old(database)
    raw = paths[0].with_name(paths[0].name + "-raw")
    needed = raw / "ica/store/snapshot/body.json"
    needed.parent.mkdir(parents=True)
    needed.write_text("referred to by the current database")
    old(raw)
    result = prune_scope(tmp_path, protected_tokens={paths[2].name},
                         required_raw={("ica", "store", "snapshot", "body.json")},
                         now=NOW, apply=True)
    assert set(result["removed"]) == {databases[0].name, paths[1].name, databases[1].name}
    assert needed.exists() and paths[0].exists()
    # The current database and the two latest attempts are never touched.
    assert all(database.exists() for database in databases[2:])


def test_a_recent_attempt_keeps_its_database_even_when_only_raw_files_are_needed(tmp_path):
    paths = [attempt(tmp_path, i, flat=True) for i in range(1, 5)]
    database = paths[0].with_suffix(".sqlite")
    database.write_bytes(b"recent")
    needed = paths[0].with_name(paths[0].name + "-raw") / "ica/body.json"
    needed.parent.mkdir(parents=True)
    needed.write_text("recent")
    result = prune_scope(tmp_path, protected_tokens=set(), required_raw={("ica", "body.json")},
                         now=NOW, apply=True)
    assert database.exists() and database.name not in result["removed"]


def test_a_recent_attempt_loses_its_database_copy_after_three_days_but_keeps_the_rest(tmp_path):
    paths = [attempt(tmp_path, i, flat=True) for i in range(1, 7)]
    ages = {0: 6, 1: 4, 2: 5, 3: 2, 4: 5, 5: 5}  # days; 2 is current, 4 and 5 are the two newest
    databases = [path.with_suffix(".sqlite") for path in paths]
    for number, database in enumerate(databases):
        database.write_bytes(b"a copy of the whole history")
        when = (NOW - timedelta(days=ages[number])).timestamp()
        for path in (database, paths[number] / "report.json", paths[number]):
            os.utime(path, (when, when))
    result = prune_scope(tmp_path, protected_tokens={paths[2].name}, required_raw=set(), now=NOW, apply=True)
    assert set(result["removed"]) == {databases[0].name, databases[1].name}
    # The reports are kept: the used rounds as they are, the others packed.
    assert all((paths[number] / "report.json").exists() for number in (2, 4, 5))
    assert result["packed"] == [paths[number].name for number in (0, 1, 3)]
    assert all(database.exists() for database in databases[2:])


def rounds(root, *days):
    """Finished rounds of one shop, as City Gross leaves them: raw pages and a database in the folder."""
    paths = []
    for number, age in enumerate(days, 1):
        path = attempt(root, number)
        shop = path / "collection/7036"
        shop.mkdir(parents=True)
        (shop / "own.sqlite").write_bytes(b"rows " * 4000)
        (shop / f"{number}_page.json").write_text(json.dumps({"round": number, "items": ["mjölk"] * 2000}), encoding="utf-8")
        aged(path, age)
        paths.append(path)
    return paths


def aged(path, days):
    when = (NOW - timedelta(days=days)).timestamp()
    for item in (*path.rglob("*"), path):
        os.utime(item, (when, when))


def test_a_round_nothing_refers_to_is_packed_after_a_day_and_kept_as_long_as_before(tmp_path):
    paths = rounds(tmp_path, 9, 8, 7, 6, 0.5, 0.2, 0.1)
    needed = paths[2] / "collection/7036/3_page.json"
    before = {name: (paths[0] / name).read_bytes() for name in ("report.json", "collection/7036/own.sqlite", "collection/7036/1_page.json")}
    size = sum(len(body) for body in before.values())
    facts = {"protected_tokens": {paths[1].name}, "required_raw": {needed.relative_to(tmp_path).parts[-3:]}}

    trial = prune_scope(tmp_path, **facts, now=NOW)
    assert trial["packed"] == [paths[0].name, paths[3].name] and all(path.is_dir() for path in paths)

    result = prune_scope(tmp_path, **facts, now=NOW, apply=True)
    assert result["packed"] == [paths[0].name, paths[3].name] and result["removed"] == []
    # In use, needed by a current database, not a day old, or one of the two newest: left as they are.
    assert [path.is_dir() for path in paths] == [False, True, True, False, True, True, True]
    packed = paths[0].with_name(paths[0].name + PACKED)
    assert size > result["reclaimable_bytes"] / 2 > size / 2
    with tarfile.open(packed) as archive:
        assert {name: archive.extractfile(f"{paths[0].name}/{name}").read() for name in before} == before
    assert not list((tmp_path / "attempts").glob("*.incoming"))

    # Nothing more to do the next time, and gone the day the folder would have gone.
    assert prune_scope(tmp_path, **facts, now=NOW, apply=True)["packed"] == []
    later = prune_scope(tmp_path, **facts, now=NOW + timedelta(days=5, hours=1), apply=True)
    assert later["removed"] == [packed.name] and not packed.exists()


def test_a_folder_stays_when_the_packed_file_is_not_the_same(tmp_path, monkeypatch):
    paths = rounds(tmp_path, 5, 4, 3)
    monkeypatch.setattr(municipal_retention, "sha256", lambda path: "0" * 64)
    with pytest.raises(ValueError, match="differs"):
        prune_scope(tmp_path, protected_tokens=set(), required_raw=set(), now=NOW, apply=True)
    assert all(path.is_dir() for path in paths) and len(list((tmp_path / "attempts").iterdir())) == 3


def test_packing_stops_when_its_time_is_up_and_goes_on_the_next_time(tmp_path):
    paths = rounds(tmp_path, 6, 5, 4, 3)
    late = prune_scope(tmp_path, protected_tokens=set(), required_raw=set(), now=NOW, apply=True, until=time.monotonic() - 1)
    assert late["packed"] == [] and all(path.is_dir() for path in paths)
    assert prune_scope(tmp_path, protected_tokens=set(), required_raw=set(), now=NOW, apply=True)["packed"] == [p.name for p in paths[:2]]
