"""Prepare shared recipe inputs after startup and price replacement.

The first complete-recipe plan otherwise loads and projects every retained
product fact inside the user's job (about 21 s in the 2026-10-16 beta sample).
Facts are user-independent and versioned by the active universe, so this runs
the exact same ``load_retained_facts`` call and fills its existing process
cache. It never takes the planner admission slot: a user who arrives meanwhile
is not queued behind it and, at worst, repeats the same deterministic load.
The existing versioned recipe preparation also covers standard servings 1–4;
it does not select meals or authorize purchases. Heavy warm-ups are serialized.
No price, scope, qualification or freshness rule is changed here.
"""

from __future__ import annotations

import logging
import threading
from time import perf_counter
from typing import Any

from app.services.planner_memory import building_what_stays

_PREPARATION_LOCK = threading.RLock()


def preparation_status(report, active_universe_ids):
    """Public, bounded evidence for a warm probe; HTTP health is separate.

    An old/partial preparation or a report for only one replaced municipality
    cannot certify all currently active universes. Never expose exception text.
    """
    report = report if isinstance(report, dict) else {}
    statuses = {"not_run", "scheduled", "running", "ready", "partial", "failed"}
    status = report.get("status")
    status = status if status in statuses else "unknown"
    library = report.get("library") or {}
    library_status = library.get("status", "unknown")
    library_status = library_status if library_status in statuses else "unknown"
    rows = {row.get("universe_id"): row.get("status") for row in report.get("universes", ())}
    universes = [{"universe_id": identifier,
                  "status": rows.get(identifier) if rows.get(identifier) in statuses else "unknown"}
                 for identifier in sorted(set(active_universe_ids))]
    ready = (bool(universes) and status == "ready" and library_status == "ready"
             and all(row["status"] == "ready" for row in universes))
    return {"status": "ready" if ready else "not_ready", "preparation_status": status,
            "library_status": library_status, "universes": universes}


def warm_recipe_library(servings=(1, 2, 3, 4), *, current_only=False) -> None:
    """Prepare exact issued values for the selected planning policy.

    Current-library planning does not need historical portion trees at startup.
    Saved older recipes still use validate_recipe_design's historical fallback
    on demand. Legacy/reference planning retains its full preparation.
    """
    from app.services import recipe_library

    recipe_library._registered()
    if not current_only:
        recipe_library._registered_history()
    for count in servings:
        if current_only:
            recipe_library._current_issued_index(count)
        else:
            recipe_library._issued_index(count)
        recipe_library._registered_portions(count)


def schedule_source_facts_prewarm(settings, universes, *, loader=None, start=True,
                                  library_warmer=None, preparer=None, first=None) -> dict[str, Any]:
    """``first`` runs before the rest in the same thread, also when the rest is switched off."""
    report: dict[str, Any] = {"status": "not_run", "universes": [], "library": None}
    wanted = settings.complete_recipes_enabled and settings.source_facts_prewarm_enabled
    targets = list(universes) if wanted else []
    if not targets and first is None:
        return report
    if loader is None:
        # The planner reads cached_retained_facts; warming load_retained_facts
        # directly left the first plan after a start to load facts again.
        from app.services.personal_source_facts import cached_retained_facts as loader
    prepare_sources = getattr(settings, "library_search_policy", "legacy") == "smako-current-library-v2"
    if prepare_sources and preparer is None:
        from app.services.meal_prepared_artifacts import prepare_current_sources as preparer

    def prepare() -> None:
        report["status"] = "running"
        started = perf_counter()
        try:
            if library_warmer is not None:
                library_warmer()
            else:
                warm_recipe_library(current_only=prepare_sources)
            report["library"] = {"status": "ready"}
        except Exception as exc:  # noqa: BLE001 - a failed warm-up must never affect serving.
            report["library"] = {"status": "failed", "error_type": type(exc).__name__}
        report["library"]["seconds"] = round(perf_counter() - started, 3)
        for prepared in targets:
            row = {"universe_id": prepared.universe.universe_id}
            started = perf_counter()
            try:
                facts = loader(prepared)
                if prepare_sources:
                    shared = preparer(prepared, facts if facts is not None else {}, portions=(1, 2, 3, 4))
                    row["shared_preparation"] = {name: shared.get(name) for name in
                        ("ready", "content_variants", "portion_views", "persistence_failures")}
                    if not shared["ready"] or shared["persistence_failures"]:
                        raise RuntimeError("Shared recipe preparation did not complete")
                row.update(status="ready", fact_rows=len(facts or {}))
            except Exception as exc:  # noqa: BLE001 - a failed warm-up must never affect serving.
                row.update(status="failed", error_type=type(exc).__name__)
            row["seconds"] = round(perf_counter() - started, 3)
            report["universes"].append(row)
            # Server log only (the public status omits error details): on the
            # beta 2026-12-04 Lund's preparation failed with no recorded reason.
            shared = row.get("shared_preparation") or {}
            logging.getLogger("uvicorn.error").info(
                "source_facts_prewarm universe=%s status=%s seconds=%s error_type=%s persistence_failures=%s",
                row["universe_id"], row["status"], row["seconds"], row.get("error_type"),
                shared.get("persistence_failures"))
        report["status"] = ("ready" if report["library"]["status"] == "ready"
                            and all(r["status"] == "ready" for r in report["universes"]) else "partial")
        if prepare_sources and report["library"]["status"] == "ready":
            # Last, when nobody waits for it: normally the release has saved it already.
            from app.services.recipe_library_saved import write_if_missing
            try:
                write_if_missing()
            except Exception:  # The next start reads the packs again.
                logging.getLogger("uvicorn.error").exception("saved_recipe_library_not_written")

    def run() -> None:
        # Startup and municipal reloads share this worker boundary. No planner
        # admission slot or user profile is involved, and warm-ups cannot race
        # each other through the full current library.
        with _PREPARATION_LOCK, building_what_stays():
            if first is not None:
                try:
                    first()
                except Exception:  # Whoever asks first works it out instead.
                    logging.getLogger("uvicorn.error").exception("first_preparation_failed")
            if targets:
                prepare()

    if targets:
        report["status"] = "scheduled"
    if start:
        threading.Thread(target=run, name="source-facts-prewarm", daemon=True).start()
    else:
        run()
    return report
