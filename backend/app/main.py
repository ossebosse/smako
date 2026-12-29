from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from app.api.account import install_account
from app.api.beta_ops import router as beta_ops_router
from app.api.personal import install_handlers
from app.api.personal import router as personal_router
from app.api.plan import router as plan_router
from app.api.product_search import router as product_search_router
from app.config import Settings, get_settings
from app.services.beta_observability import BetaRequestMiddleware
from app.services.plan_jobs import PlanJobs
from app.services.plan_prewarm import prewarm_active_price_universe
from app.services.plan_store import PlanStore
from app.services.planner_admission import PlannerAdmissionController
from app.services.price_universe_runtime import (
    GLOBAL_PREPARED_PRICE_UNIVERSES,
    PreparedPriceUniverse,
    PreparedPriceUniverseManager,
)
from app.services.pricing_projection_prewarm import precompute_pricing_semantics
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from grocery_data.app.api.community_evidence import install_community_evidence_api
from grocery_data.app.config import GroceryDataSettings

STATIC_DIR = Path(__file__).resolve().parent / "static"
SCANNER_BUNDLE = (
    Path(__file__).resolve().parents[2]
    / "grocery_data"
    / "app"
    / "static"
    / "physical-barcode-scanner.js"
)


def api_documentation_config(settings: Settings) -> dict[str, str | None]:
    """Keep interactive API discovery outside the public production surface."""

    if settings.app_env == "production":
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {
        "docs_url": "/docs",
        "redoc_url": "/redoc",
        "openapi_url": "/openapi.json",
    }


def load_configured_price_universe(
    settings: Settings,
    *,
    manager: PreparedPriceUniverseManager = GLOBAL_PREPARED_PRICE_UNIVERSES,
) -> PreparedPriceUniverse | None:
    """Load the hash-verified active artifact once at process startup.

    Collection/refresh owns manifest activation.  This composition boundary
    only resolves that immutable pointer and delegates full schema validation
    to the runtime loader; it never constructs products or calls a provider.
    """

    if not settings.price_universe_required:
        return None
    from app.services.price_list_limits import artifact_store

    store = artifact_store(settings.price_universe_cache_root)
    artifact = store.resolve_active_artifact(settings.price_universe_city)
    if artifact is None:
        raise RuntimeError("required active PriceUniverse artifact is unavailable")
    prepared = manager.load_file_and_activate(artifact)
    import logging

    from app.services import lists_on_disk
    from app.services.municipal_runtime import configured_areas
    for area in configured_areas(settings):
        if area["city"].casefold() == settings.price_universe_city.casefold():
            continue
        try:
            # There can be fifty of these, some hundred MB each. The site does not wait for their checksums
            # (the file on disk is named after them) and never reads a whole one into memory at the start.
            many = area.get("collected_by") == "queue" and lists_on_disk.folder() is not None
            extra = store.resolve_active_artifact(area["city"], verify_hash=not many)
            if many and extra is not None and lists_on_disk.open_saved(extra) is None:
                manager.waiting["city:" + area["city"].casefold()] = extra
            elif extra is not None:
                manager.load_file_and_activate(extra)
        except (OSError, ValueError, RuntimeError) as exc:
            logging.getLogger(__name__).warning("municipal_load_failed city=%s error_type=%s", area["city"], type(exc).__name__)
    # Snapshots of artifacts or code versions no longer loaded are dropped.
    from app.services import price_universe_snapshot
    root = price_universe_snapshot.snapshot_root()
    if root is not None and root.is_dir() and (manager.loaded_snapshots or any(
            active.ahead is not None for active in manager.active_universes())):
        price_universe_snapshot.remove_others(root, set(manager.loaded_snapshots))
    return prepared


def _prepare_price_lists(application: FastAPI, settings: Settings) -> None:
    """Read the active price lists and start the background work for them.

    Not inside ``lifespan``: its local names live as long as the app, so the
    lists from the start (Lund's and Malmö's, up to 2 GB together) stayed in
    memory after they were replaced, whatever was collected (2026-12-28).
    """
    prepared = load_configured_price_universe(settings)

    def before_the_rest() -> None:
        # The selector-dependent but membership-independent semantic projection is
        # process-local. With it the first unseen user request only performs its
        # cheap eligibility projection. The site answered 35 s later when the
        # start waited for it (2026-12-28); a request that arrives first shares
        # or does the same work (PricingProjectionCache).
        if getattr(prepared, "ahead", None) is None:
            application.state.pricing_projection_prewarm = precompute_pricing_semantics(settings, prepared)

    # Then shared product facts for complete recipes. All of it in one background
    # thread that never holds the planner admission slot (see source_facts_prewarm).
    from app.services.source_facts_prewarm import schedule_source_facts_prewarm
    application.state.source_facts_prewarm = schedule_source_facts_prewarm(
        settings, GLOBAL_PREPARED_PRICE_UNIVERSES.active_universes(), first=before_the_rest)
    # This fills only process-local caches against the artifact activated
    # above.  It is disabled by default, makes no provider request and its
    # per-profile failure boundary never swaps or invalidates the universe.
    from app.services import campaign_recipes
    for active in GLOBAL_PREPARED_PRICE_UNIVERSES.active_universes():
        # Which recipes fit the campaigns on the store map.
        campaign_recipes.schedule(application, settings, active, GLOBAL_PREPARED_PRICE_UNIVERSES)
    # Lists that had no file on disk were read into memory: write their files and let them go.
    # Then lists that nobody has asked about for a while give back what they have read.
    from app.services import lists_on_disk
    lists_on_disk.schedule(GLOBAL_PREPARED_PRICE_UNIVERSES)
    if settings.price_universe_prewarm_enabled:
        from app.services.plan_prewarm import schedule_plan_prewarm
        for active in GLOBAL_PREPARED_PRICE_UNIVERSES.active_universes():
            schedule_plan_prewarm(application, settings, active)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    from app.services import loop_watchdog
    loop_watchdog.favour_event_loop()  # before the prewarm threads below start
    settings = get_settings()
    application.state.beta_settings = settings
    application.state.plan_store = PlanStore(settings.plan_store_path)
    application.state.planner_admission = PlannerAdmissionController(
        max_concurrent=settings.planner_max_concurrent_requests,
        max_queued=settings.planner_max_queued_requests,
    )
    application.state.plan_jobs = PlanJobs(
        max_pending=settings.planner_max_concurrent_requests + settings.planner_max_queued_requests,
    )
    _prepare_price_lists(application, settings)
    if not settings.price_universe_prewarm_enabled:
        application.state.plan_prewarm = await prewarm_active_price_universe(settings)
    loop_watchdog.start(application)
    try:
        yield
    finally:
        await loop_watchdog.stop(application)
        background = getattr(application.state, 'background_plan_prewarm', None)
        if background is not None:
            await background.close()
        from app.services import campaign_recipes
        await campaign_recipes.close(application)
        await application.state.plan_jobs.close()
        community_engine = getattr(application.state, "community_evidence_engine", None)
        if community_engine is not None:
            community_engine.dispose()


_BOOT_SETTINGS = get_settings()

app = FastAPI(
    title="Billigaste veckomenyn",
    version=_BOOT_SETTINGS.app_version,
    description=(
        "Prisdriven svensk middagsplanering med deterministisk förpacknings- och butiksoptimering."
    ),
    lifespan=lifespan,
    **api_documentation_config(_BOOT_SETTINGS),
)
app.add_middleware(BetaRequestMiddleware, settings_factory=get_settings)
app.include_router(plan_router)
app.include_router(product_search_router)
app.include_router(personal_router)
from app.api.member import router as member_router

app.include_router(member_router)
from app.api.store_map import router as store_map_router

app.include_router(store_map_router)
install_handlers(app)
install_account(app)
app.include_router(beta_ops_router)
install_community_evidence_api(
    app,
    settings=GroceryDataSettings.from_env(),
    # Production schema changes are owned by Alembic. Keeping module import
    # read-only also prevents test collection from creating a database file.
    create_tables=False,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/ready/preparation", include_in_schema=False)
def warm_preparation_status(request: Request) -> JSONResponse:
    from app.services.source_facts_prewarm import preparation_status

    snapshot = preparation_status(getattr(request.app.state, "source_facts_prewarm", None),
        (row.universe.universe_id for row in GLOBAL_PREPARED_PRICE_UNIVERSES.active_universes()))
    settings = getattr(request.app.state, "beta_settings", None) or get_settings()
    snapshot["build_id"] = settings.build_id
    return JSONResponse(snapshot, status_code=200 if snapshot["status"] == "ready" else 202,
                        headers={"Cache-Control": "no-store"})


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    """The start page is Alternativ D (owner decision 2026-12-26)."""

    return FileResponse(STATIC_DIR / "next" / "d.html", headers={"Cache-Control": "no-cache"})


@app.get("/personal", include_in_schema=False)
@app.get("/klassisk", include_in_schema=False)
async def earlier_pages() -> RedirectResponse:
    """The earlier pages are gone. Their bookmarks open Smako, and the browser keeps
    the part after #, which next/choice.js turns into the matching screen."""

    return RedirectResponse("/", status_code=302, headers={"Cache-Control": "no-cache"})


@app.get("/ui/{name}", include_in_schema=False)
async def trial_interface_page(name: str) -> FileResponse:
    """The interfaces chosen from /admin.
    C (owner request 2026-12-19) joins the map and the meal plan on its own page;
    D (owner request 2026-12-25) builds on C with one slot per meal and is the
    default since 2026-12-26, when A was removed. Bookmarks of A open D."""

    if name == "a":
        return RedirectResponse("/ui/d", status_code=302, headers={"Cache-Control": "no-cache"})
    if name not in {"b", "c", "d"}:
        raise HTTPException(status_code=404)
    return FileResponse(STATIC_DIR / "next" / f"{name}.html", headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest", include_in_schema=False)
async def web_app_manifest() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "manifest.webmanifest",
        media_type="application/manifest+json",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.get("/service-worker.js", include_in_schema=False)
async def service_worker() -> FileResponse:
    """Serve the worker at the origin root without caching the worker itself."""

    return FileResponse(
        STATIC_DIR / "service-worker.js",
        media_type="application/javascript",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Service-Worker-Allowed": "/",
        },
    )


@app.get("/scanner-assets/physical-barcode-scanner.js", include_in_schema=False)
async def physical_barcode_scanner() -> FileResponse:
    """Serve the existing local-only ZXing scanner bundle to the consumer UI."""

    return FileResponse(SCANNER_BUNDLE, media_type="application/javascript")
