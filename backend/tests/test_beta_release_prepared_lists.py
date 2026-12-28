"""A release saves the new version's price lists before the site goes down."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

WORKERS = Path(__file__).resolve().parents[2] / "scripts" / "beta_release_workers"
_spec = importlib.util.spec_from_file_location("prepared_lists", WORKERS / "prepared_lists.py")
lists = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lists)

FOLDER = "/srv/app/var/prepared_snapshots"
APP = {
    "Name": "/smako-app-1",
    "Config": {"Env": ["PATH=/bin", "BUILD_ID=app-old", "SECRET_KEY=hemlig=text",
                       f"SMAKO_PREPARED_SNAPSHOT_ROOT={FOLDER}"]},
    "Mounts": [{"Destination": FOLDER, "Source": "/srv/smako/data/prepared_snapshots"}],
}
ENOUGH = "MemTotal: 16000000 kB\nMemAvailable:    9000000 kB\n"


def _prepare(app=APP, meminfo=ENOUGH, execute=None):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0)

    return lists.prepare_lists(app, "sha256:new", "app-new", meminfo=meminfo,
                               execute=execute or run), calls


def test_the_new_image_writes_only_the_saved_lists() -> None:
    stage, [(command, kwargs)] = _prepare()
    assert stage == "lists_prepared"
    text = " ".join(command)
    assert "--network none --read-only" in text
    assert "--volumes-from smako-app-1:ro" in text
    assert f"-v /srv/smako/data/prepared_snapshots:{FOLDER}:rw" in text
    assert command[command.index("--entrypoint") + 2] == "sha256:new"
    assert "hemlig" not in text and "-e SECRET_KEY" in text  # never on the command line
    assert kwargs["env"]["SECRET_KEY"] == "hemlig=text"
    assert kwargs["env"]["BUILD_ID"] == "app-new"
    assert "-e PATH" not in text


@pytest.mark.parametrize(("app", "meminfo", "stage"), [
    ({**APP, "Mounts": []}, ENOUGH, "lists_not_prepared_no_folder"),
    (APP, "MemAvailable: 3000000 kB\n", "lists_not_prepared_low_memory"),
    (APP, "", "lists_not_prepared_low_memory"),
])
def test_nothing_runs_without_a_folder_or_memory(app, meminfo, stage) -> None:
    assert _prepare(app, meminfo) == (stage, [])


def test_a_failure_never_stops_the_release() -> None:
    def late(command, **_kwargs):
        raise subprocess.TimeoutExpired(command, 900)

    failed = lambda *_a, **_k: SimpleNamespace(returncode=1)
    assert _prepare(execute=late)[0] == "lists_not_prepared_failed"
    assert _prepare(execute=failed)[0] == "lists_not_prepared_failed"


def test_the_recipe_library_leaves_the_memory_before_the_lists_are_written(monkeypatch) -> None:
    """2026-12-28: it stayed, 1.8 GB of the container's 5, and the lists were never begun."""
    from app import main
    from app.services import lists_on_disk, price_universe_snapshot, recipe_library_saved

    steps = []
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(price_universe_snapshot, "remove_others", None)
    monkeypatch.setattr(main, "get_settings", lambda: "settings")
    monkeypatch.setattr(main, "load_configured_price_universe", lambda _s: steps.append("whole lists"))
    monkeypatch.setattr(recipe_library_saved, "write_if_missing", lambda: steps.append("library in this process"))
    monkeypatch.setattr(lists_on_disk, "write_before_release", lambda _s: steps.append("lists") or True)
    monkeypatch.setattr(subprocess, "run", lambda command, **_k: steps.append(command))
    exec(compile(lists._CODE, "prepare", "exec"), {})  # noqa: S102 - our own code, with its steps replaced
    assert steps == [[sys.executable, "-c", lists._LIBRARY], "lists"]


def test_the_code_uses_what_the_app_offers() -> None:
    from app import main
    from app.services import price_universe_snapshot

    assert callable(main.load_configured_price_universe) and callable(main.get_settings)
    assert callable(price_universe_snapshot.remove_others)
    compile(lists._CODE, "prepare", "exec")
    from app.services import recipe_library_saved
    assert callable(recipe_library_saved.write_if_missing)
    assert "recipe_library_saved import write_if_missing" in lists._LIBRARY
    compile(lists._LIBRARY, "library", "exec")
    worker = (WORKERS / "activate.py").read_text(encoding="utf8")
    assert worker.index("operation_lock_acquired") < worker.index("prepare_lists(") < worker.index("app_replaced")
