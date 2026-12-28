from __future__ import annotations

import asyncio
import gc
import threading
import weakref
from pathlib import Path
from types import SimpleNamespace

import app.main as main_module
import pytest
from app.config import Settings


class _Manager:
    def __init__(self) -> None:
        self.loaded: list[Path] = []

    def load_file_and_activate(self, path: Path) -> object:
        self.loaded.append(path)
        return object()


def test_startup_skips_artifact_resolution_in_compatibility_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = _Manager()

    class UnexpectedStore:
        def __init__(self, _root: Path) -> None:
            raise AssertionError("compatibility startup must not touch artifact storage")

    monkeypatch.setattr(
        "grocery_data.app.services.prepared_universe_activation.PreparedUniverseArtifactStore",
        UnexpectedStore,
    )

    result = main_module.load_configured_price_universe(
        Settings(price_universe_required=False),
        manager=manager,  # type: ignore[arg-type]
    )

    assert result is None
    assert manager.loaded == []


def test_strict_startup_resolves_hash_verified_active_artifact(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    artifact = tmp_path / "prepared.json"
    artifact.touch()
    manager = _Manager()
    calls: list[tuple[Path, str]] = []

    class Store:
        def __init__(self, root: Path, *, max_artifact_bytes: int = 0) -> None:
            assert max_artifact_bytes == 500_000_000
            self.root = root

        def resolve_active_artifact(self, city: str) -> Path:
            calls.append((self.root, city))
            return artifact

    monkeypatch.setattr(
        "grocery_data.app.services.prepared_universe_activation.PreparedUniverseArtifactStore",
        Store,
    )

    result = main_module.load_configured_price_universe(
        Settings(
            price_universe_required=True,
            price_universe_cache_root=tmp_path / "cache",
            price_universe_city="Lund",
        ),
        manager=manager,  # type: ignore[arg-type]
    )

    assert result is not None
    assert calls == [((tmp_path / "cache"), "Lund")]
    assert manager.loaded == [artifact]


def test_strict_startup_fails_closed_when_no_active_artifact(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class EmptyStore:
        def __init__(self, _root: Path, *, max_artifact_bytes: int = 0) -> None:
            pass

        def resolve_active_artifact(self, _city: str) -> None:
            return None

    monkeypatch.setattr(
        "grocery_data.app.services.prepared_universe_activation.PreparedUniverseArtifactStore",
        EmptyStore,
    )

    with pytest.raises(RuntimeError, match="required active PriceUniverse"):
        main_module.load_configured_price_universe(
            Settings(
                price_universe_required=True,
                price_universe_cache_root=tmp_path,
            ),
            manager=_Manager(),  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_lifespan_loads_before_optional_process_local_prewarm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    settings = Settings(price_universe_prewarm_enabled=False)

    def load(received: Settings) -> object:
        assert received is settings
        events.append("load")
        return object()

    async def prewarm(received: Settings) -> object:
        assert received is settings
        events.append("prewarm")
        return SimpleNamespace(status="disabled")

    def pricing_projection(received: Settings, prepared: object) -> object:
        assert received is settings
        assert prepared is loaded
        assert answering.wait(5)
        events.append("pricing_projection")
        return SimpleNamespace(status="miss_filled")

    loaded = object()
    answering = threading.Event()

    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(
        main_module,
        "load_configured_price_universe",
        lambda received: (load(received), loaded)[1],
    )
    monkeypatch.setattr(main_module, "precompute_pricing_semantics", pricing_projection)
    monkeypatch.setattr(main_module, "prewarm_active_price_universe", prewarm)
    application = SimpleNamespace(state=SimpleNamespace())

    async with main_module.lifespan(application):  # type: ignore[arg-type]
        # The site answers now; the projection was not waited for.
        assert events == ["load", "prewarm"]
        assert not hasattr(application.state, "pricing_projection_prewarm")
        assert application.state.plan_prewarm.status == "disabled"
        answering.set()
        for _ in range(200):
            if hasattr(application.state, "pricing_projection_prewarm"):
                break
            await asyncio.sleep(0.01)
        assert events == ["load", "prewarm", "pricing_projection"]
        assert application.state.pricing_projection_prewarm.status == "miss_filled"


@pytest.mark.asyncio
async def test_the_list_from_the_start_is_freed_when_new_prices_are_read(monkeypatch, tmp_path):
    """The start's own names live as long as the app: Lund's and Malmö's first
    lists stayed in memory after every price reload (2026-12-28)."""
    from app.services import beta_observability

    from backend.tests.test_price_universe_runtime import _build_prepared
    from backend.tests.test_price_universe_snapshot import _artifact

    paths = {}
    for name in ("first", "second"):
        _, prepared, _, _ = await _build_prepared(snapshot_id=f"snapshot-{name}")
        (tmp_path / name).mkdir()
        paths[name] = _artifact(prepared, tmp_path / name)
    del prepared
    lists = main_module.GLOBAL_PREPARED_PRICE_UNIVERSES
    settings = Settings(price_universe_prewarm_enabled=False, source_facts_prewarm_enabled=False)
    monkeypatch.setenv("SMAKO_STORE_MAP_PREWARM", "0")
    monkeypatch.setattr(lists, "_active", {})
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(main_module, "load_configured_price_universe",
                        lambda _settings: lists.load_file_and_activate(paths["first"]))
    application = SimpleNamespace(state=SimpleNamespace())
    async with main_module.lifespan(application):  # type: ignore[arg-type]
        (first,) = [weakref.ref(row) for row in lists.active_universes()]
        report = await beta_observability.reload_active_price_universe(
            application, settings,
            artifact_store_factory=lambda _root: SimpleNamespace(resolve_active_artifact=lambda _city: paths["second"]))
        assert report["changed"] is True and len(lists.active_universes()) == 1
        for _ in range(500):  # The start's own background work still reads its list.
            gc.collect()
            if first() is None:
                break
            await asyncio.sleep(0.01)
        assert first() is None
