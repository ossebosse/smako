"""Run the existing managed refresh once, then hot-swap the serving runtime.

This file is orchestration only.  Collection, candidate validation, content-
addressed storage and atomic/LKG activation remain owned by ``daily-refresh``.
The serving process is asked to load the already activated, hash-verified
manifest only after the CLI returned a usable result (exit 0 or degraded 2).
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

from sqlalchemy.engine import make_url

from grocery_data.app.services.coop_refresh_configuration import (
    assess_coop_refresh_configuration,
)
from grocery_data.app.services.durable_files import atomic_write_bytes
from grocery_data.app.services.freshness import price_max_age, price_max_age_hours
from grocery_data.app.services.manual_refresh_operations import (
    REFRESH_PARENT_LOCK_NONCE_ENV,
    RefreshAlreadyRunningError,
    RefreshRunLock,
    production_refresh_lock_path,
)
from grocery_data.app.services.prepared_universe_activation import (
    PreparedUniverseArtifactStore,
)


class RuntimeReloadUnavailable(RuntimeError):
    """The serving process could not be reached after disk activation."""


class RuntimeReloadRejected(RuntimeError):
    """The serving process reached the endpoint but rejected the candidate."""


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"required production setting is missing: {name}")
    return value


def build_refresh_command() -> list[str]:
    city = os.getenv("REFRESH_CITY", "Lund").strip() or "Lund"
    postal_code = os.getenv("REFRESH_POSTAL_CODE", "22350").strip()
    if len(postal_code) != 5 or not postal_code.isdigit():
        raise ValueError("REFRESH_POSTAL_CODE must contain five digits")
    report_dir = os.getenv(
        "REFRESH_REPORT_DIR",
        "/srv/app/var/reports/refresh",
    ).strip()
    universe_root = _required("PRICE_UNIVERSE_CACHE_ROOT")
    return [
        sys.executable,
        "-m",
        "grocery_data",
        "daily-refresh",
        "--city",
        city,
        "--postal-code",
        f"{city}={postal_code}",
        "--price-universe-cache-root",
        universe_root,
        "--report-dir",
        report_dir,
        "--format",
        "json",
    ]


def _confirm_loaded_runtime(expected_universe_id: str | None) -> dict[str, Any] | None:
    """Recover a lost reload response using exact scoped serving evidence.

    Optional menu prewarming can outlast the POST timeout after atomic activation.
    A matching ready response proves loading; a disk manifest alone never does.
    """
    if not expected_universe_id:
        return None
    try:
        base_url = _required("INTERNAL_APP_BASE_URL").rstrip("/")
        postal = _required("REFRESH_POSTAL_CODE")
        url = base_url + "/ready?" + urllib.parse.urlencode({"postal_code": postal})
        with urllib.request.urlopen(url, timeout=5) as response:
            if response.status != 200:
                return None
            payload = json.loads(response.read())
        universe = payload.get("price_universe", {})
        if (payload.get("status") != "ready" or universe.get("active") is not True
                or universe.get("price_universe_id") != expected_universe_id):
            return None
    except (OSError, RuntimeError, ValueError, AttributeError, TypeError):
        return None
    return {"status": "confirmed_loaded_after_timeout", "new_price_universe_id": expected_universe_id,
            "confirmation": "scoped_readiness", "postal_code": postal}


# The app answers when a process of its own has worked the new list out and written it
# (app/services/lists_on_disk.py), which takes some minutes. The operation lock is held
# meanwhile, so the next build does not need the same memory. An app that is down refuses
# the connection at once.
RELOAD_SECONDS = 1_500


def _reload_runtime() -> dict[str, Any]:
    return _reload_request()()


def _reload_request() -> Callable[[], dict[str, Any]]:
    """What asks the app to load the municipality's list. Reads the settings now, so that it can
    be sent from a thread while the settings are another municipality's."""
    try:
        base_url = _required("INTERNAL_APP_BASE_URL").rstrip("/")
        token = _required("BETA_ADMIN_TOKEN")
    except RuntimeError as exc:
        raise RuntimeReloadUnavailable("RuntimeReloadConfigurationMissing") from exc
    suffix = ("?city=" + urllib.parse.quote(os.environ["REFRESH_CITY"])) if os.getenv("MUNICIPAL_REFRESH_SCOPE") else ""
    request = urllib.request.Request(
        f"{base_url}/api/admin/reload-price-universe{suffix}",
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Request-ID": f"scheduled-refresh-{uuid4().hex}",
        },
    )
    return lambda: _ask_to_load(request)


def _ask_to_load(request) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(request, timeout=RELOAD_SECONDS) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeReloadRejected(type(exc).__name__) from None
    except (OSError, urllib.error.URLError) as exc:
        raise RuntimeReloadUnavailable(type(exc).__name__) from None
    except (UnicodeError, ValueError) as exc:
        raise RuntimeReloadRejected(type(exc).__name__) from None
    if not isinstance(payload, dict):
        raise RuntimeReloadRejected("NonObjectResponse")
    required = {"old_price_universe_id", "new_price_universe_id", "changed"}
    if not required.issubset(payload):
        raise RuntimeReloadRejected("IncompleteResponse")
    return {
        key: payload.get(key)
        for key in (
            "status",
            "old_price_universe_id",
            "new_price_universe_id",
            "changed",
            "pricing_projection",
            "plan_prewarm",
        )
        if key in payload
    }


def _write_status(payload: dict[str, Any]) -> None:
    # The caller owns the ordinary operation lease except the explicit busy
    # response. Diagnostics must never steal it or change a successful job into
    # a false green: index failures are visible in the existing protected status.
    lease_busy = payload.get('reason') == 'operation_lock_held' or payload.get('runtime_reload', {}).get('reason') == 'operation_lock_held'
    if not lease_busy and os.getenv('GROCERY_DATABASE_URL') and os.getenv('GROCERY_RAW_SNAPSHOT_ROOT'):
        import sqlite3

        from grocery_data.app.services.operations_diagnostics import (
            record_incidents,
            record_indicators,
        )

        try:
            record_incidents()
            payload['drift_indicators'] = record_indicators()
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
            payload['incident_index_error'] = type(exc).__name__
    destination = Path(
        os.getenv(
            "REFRESH_RUNNER_STATUS_PATH",
            "/srv/app/var/reports/operations/refresh-runner-status.json",
        )
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    atomic_write_bytes(
        destination,
        encoded,
        validator=lambda candidate: json.loads(candidate.read_bytes()),
    )


def _artifact_store() -> PreparedUniverseArtifactStore:
    return PreparedUniverseArtifactStore(Path(_required("PRICE_UNIVERSE_CACHE_ROOT")))


def _operations_lock() -> RefreshRunLock:
    database_url = make_url(_required("GROCERY_DATABASE_URL"))
    if database_url.get_backend_name() != "sqlite" or not database_url.database:
        raise RuntimeError("production refresh serialization requires file-backed SQLite")
    database = Path(database_url.database).expanduser().resolve(strict=True)
    universe_root = Path(_required("PRICE_UNIVERSE_CACHE_ROOT"))
    return RefreshRunLock(production_refresh_lock_path(database, universe_root))


def _active_disk_universe_id(
    store: PreparedUniverseArtifactStore,
    *,
    city: str,
) -> str | None:
    """Return only the validated active manifest identity when available."""

    reader = getattr(store, "read_active", None)
    if not callable(reader):
        return None
    try:
        manifest = reader(city)
    except (OSError, ValueError):
        return None
    value = getattr(manifest, "universe_id", None)
    return value if isinstance(value, str) and value else None


def _restore_restart_lkg(
    store: PreparedUniverseArtifactStore,
    *,
    city: str,
    previous: bytes | None,
    promoted: bytes | None,
) -> dict[str, Any]:
    """Restore the pre-refresh restart pointer, leaving candidate bytes intact."""

    if previous is not None:
        from grocery_data.app.services.prepared_universe_activation import (
            ActivePreparedUniverseManifest,
        )
        old = ActivePreparedUniverseManifest.model_validate_json(previous)
        observed = old.oldest_base_observed_at or old.oldest_observed_at
        if (datetime.now(UTC) - observed).total_seconds() >= price_max_age().total_seconds():
            return {"status": "not_restored", "reason": "previous_base_prices_expired",
                    "candidate_artifact_retained": True}
    store.restore_active_manifest(
        city,
        previous,
        expected_current=promoted,
    )
    return {
        "status": "restored_previous" if previous is not None else "removed_first_candidate",
        "candidate_artifact_retained": True,
    }


def _stop_before_the_app() -> None:
    """In the refresh process: the kernel stops it, not the app, if memory ends.

    A stopped refresh leaves yesterday's prices active and is tried again; a
    stopped app answers nobody (2026-12-17). Plan processes use 800 and go first.
    """
    try:
        with open("/proc/self/oom_score_adj", "w") as adjustment:
            adjustment.write("500")
    except OSError:
        pass


def _load_list(status, reload, artifact_store, *, city, exit_code, previous, promoted) -> int:
    """Ask the app to load the list on disk and write down what it answers. Returns the exit code."""
    try:
        status["runtime_reload"] = reload()
    except RuntimeReloadUnavailable as exc:
        # Disk activation is valid and may be the only way a crash-looping
        # app can recover on restart. Do not restore the older pointer.
        status["runtime_reload"] = {
            "status": "deferred",
            "reason": "app_unavailable",
            "error_type": type(exc).__name__,
        }
        disk_universe_id = _active_disk_universe_id(artifact_store, city=city)
        if disk_universe_id is not None:
            status["runtime_reload"]["disk_price_universe_id"] = disk_universe_id
        confirmed = _confirm_loaded_runtime(disk_universe_id)
        status["disk_manifest_rollback"] = {
            "status": "not_attempted",
            "reason": "candidate_retained_for_restart",
        }
        if confirmed is None:
            return 2
        status["runtime_reload"] = confirmed
    except RuntimeReloadRejected as exc:
        status["runtime_reload"] = {
            "status": "failed",
            "error_type": type(exc).__name__,
        }
        try:
            status["disk_manifest_rollback"] = _restore_restart_lkg(
                artifact_store,
                city=city,
                previous=previous,
                promoted=promoted,
            )
        except Exception as rollback_exc:  # noqa: BLE001 - report class only
            status["disk_manifest_rollback"] = {
                "status": "failed",
                "error_type": type(rollback_exc).__name__,
            }
        return 1
    return exit_code


def _run_locked(
    operations_lock: RefreshRunLock,
    *,
    started_at: datetime,
    command: list[str] | None = None,
    run_kind: str = "daily_refresh",
    status_writer: Callable[[dict[str, Any]], None] | None = None,
    load_beside: dict[str, Any] | None = None,
) -> int:
    """Build, publish and have the app load the list.

    With ``load_beside`` the app is not asked here. The caller gets what ``_load_list`` needs in it
    and asks while it builds the next municipality's list.
    """
    command = command or build_refresh_command()
    timeout_seconds = int(os.getenv("REFRESH_TIMEOUT_SECONDS", "7200"))
    if not 300 <= timeout_seconds <= 7200:
        raise ValueError("REFRESH_TIMEOUT_SECONDS must be between 300 and 7200")
    city = command[command.index("--city") + 1]
    artifact_store = _artifact_store()
    previous_manifest = artifact_store.active_manifest_bytes(city)
    previous_manifest_state = "missing"
    if previous_manifest is not None:
        # A corrupt pointer is not an LKG, but it must not block refresh from
        # repairing first boot. Never restore it after a later reload rejection.
        try:
            artifact_store.resolve_active_artifact(city, verify_hash=True)
            previous_manifest_state = "verified"
        except (OSError, ValueError):
            previous_manifest = None
            previous_manifest_state = "invalid"
    status: dict[str, Any] = {
        "schema_version": (
            "source-retry-runner-v1"
            if run_kind == "coop_source_retry"
            else "production-refresh-runner-v1"
        ),
        "started_at": started_at.isoformat(),
        "city": city,
        "run_kind": run_kind,
        "coop_source_configuration": assess_coop_refresh_configuration(
            os.environ
        ).sanitized_report(),
        "previous_restart_manifest": previous_manifest_state,
    }
    try:
        if operations_lock.info is None:
            raise RuntimeError("outer refresh operation lock is not held")
        if run_kind == "daily_refresh" and os.getenv("WILLYS_COLLECTION_LOCATION") == "LOCAL_RELAY":
            from grocery_data.app.config import GroceryDataSettings
            from grocery_data.app.services.raw_storage import FilesystemRawSnapshotStore
            from grocery_data.app.services.source_artifact import import_source_inbox
            from grocery_data.app.storage import create_database_engine, create_session_factory

            relay_settings = GroceryDataSettings.from_env()
            relay_engine = create_database_engine(relay_settings.database_url)
            try:
                status["source_relay_imports"] = asyncio.run(
                    import_source_inbox(
                        create_session_factory(relay_engine),
                        FilesystemRawSnapshotStore(relay_settings.raw_snapshot_root),
                        Path(
                            os.getenv(
                                "SOURCE_RELAY_INBOX",
                                "/srv/app/var/raw_snapshots/source-inbox/willys",
                            )
                        ),
                    )
                )
            except Exception as exc:  # noqa: BLE001 - isolate asynchronous source arrivals
                status["source_relay_imports"] = [
                    {"status": "failed", "error_type": type(exc).__name__}
                ]
            finally:
                relay_engine.dispose()
        child_environment = dict(os.environ)
        child_environment[REFRESH_PARENT_LOCK_NONCE_ENV] = operations_lock.info.owner_nonce
        completed = subprocess.run(
            command,
            check=False,
            timeout=timeout_seconds,
            env=child_environment,
            preexec_fn=_stop_before_the_app if sys.platform == "linux" else None,
        )
        status["refresh_exit_code"] = completed.returncode
        exit_code = completed.returncode
        if completed.returncode in {0, 2}:
            promoted_manifest = artifact_store.active_manifest_bytes(city)
            # Nothing new on disk: do not make the app load the same file again.
            loaded = (
                _confirm_loaded_runtime(_active_disk_universe_id(artifact_store, city=city))
                if previous_manifest is not None and promoted_manifest == previous_manifest
                else None
            )
            if load_beside is not None and loaded is None:
                status["runtime_reload"] = {"status": "deferred", "reason": "loaded_beside_the_next_list"}
                load_beside.update(status=status, exit_code=completed.returncode, previous=previous_manifest,
                                   promoted=promoted_manifest)
                exit_code = 2
            else:
                exit_code = _load_list(status, (lambda: loaded) if loaded else _reload_runtime, artifact_store, city=city,
                                       exit_code=completed.returncode, previous=previous_manifest, promoted=promoted_manifest)
        else:
            status["runtime_reload"] = {
                "status": "not_attempted",
                "reason": "refresh_not_usable",
            }
    except Exception as exc:  # noqa: BLE001 - outer operational boundary
        # Preserve the server's in-memory LKG and publish only an allowlisted
        # error class. No exception text is retained.
        exit_code = 1
        status.update(
            {
                "refresh_exit_code": None,
                "runtime_reload": {"status": "not_attempted"},
                "error_type": type(exc).__name__,
            }
        )
    return _close_run(status, exit_code, artifact_store, city=city, status_writer=status_writer)


def _close_run(status, exit_code, artifact_store, *, city, status_writer=None) -> int:
    """The chains' receipts for the list and the app's answer, and the run's status."""
    status["completed_at"] = datetime.now(UTC).isoformat()
    status["exit_code"] = exit_code
    status["status"] = "complete" if exit_code == 0 else "degraded" if exit_code == 2 else "failed"
    from grocery_data.app.services.coop_offer_job import record_publication
    try:
        record_publication(status=status, disk_universe_id=_active_disk_universe_id(artifact_store, city=city))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        status["coop_publication_state_error"] = type(exc).__name__
        if exit_code == 0:
            exit_code = 2
            status.update(exit_code=2, status="degraded")
    from grocery_data.app.services.citygross_municipal_job import (
        record_publication as record_citygross,
    )
    try:
        record_citygross(status=status, disk_universe_id=_active_disk_universe_id(artifact_store, city=city))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        status["citygross_publication_state_error"] = type(exc).__name__
        if exit_code == 0:
            exit_code = 2
            status.update(exit_code=2, status="degraded")
    from grocery_data.app.services.lidl_municipal_job import (
        record_publication as record_lidl,
    )
    try:
        record_lidl(status=status, disk_universe_id=_active_disk_universe_id(artifact_store, city=city))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        status["lidl_publication_state_error"] = type(exc).__name__
    from grocery_data.app.services.willys_flyer_job import record_publication as record_willys_flyer
    try:
        record_willys_flyer(status=status, disk_universe_id=_active_disk_universe_id(artifact_store, city=city))
    except (OSError, ValueError, KeyError) as exc:
        status["willys_flyer_publication_state_error"] = type(exc).__name__
        if exit_code == 0:
            exit_code = 2
            status.update(exit_code=2, status="degraded")
    (status_writer or _write_status)(status)
    return exit_code


def demand_refresh_plan(*, now: datetime, environment=None) -> dict:
    """Local due-time inspection only; durable state is shared with this runner.

    Base scope is derived from the serving artifact's required contexts, never
    from a second hand-maintained retailer list. No retailer calls happen here.
    """
    import hashlib
    import sqlite3

    from grocery_data.app.services.campaign_refresh_policy import (
        base_fetch_due,
        read_again_for_the_new_week,
        scheduled_source_times,
        twice_weekly,
    )

    env = os.environ if environment is None else environment
    city = env.get("REFRESH_CITY", "Lund")
    root = Path(env["PRICE_UNIVERSE_CACHE_ROOT"])
    database = Path(make_url(env["GROCERY_DATABASE_URL"]).database)
    state_path = Path(env.get("DEMAND_REFRESH_STATE_PATH", str(root.parent / "reports/operations/demand-refresh.json")))
    state = json.loads(state_path.read_bytes()) if state_path.exists() else {}
    store = PreparedUniverseArtifactStore(root)
    manifest = store.read_active(city)
    if manifest is None:
        retry = state.get("retry_at")
        state_path.parent.mkdir(parents=True, exist_ok=True)
        return {"bootstrap": True, "city": city, "work_due": (not retry or datetime.fromisoformat(retry) <= now)
                and (base_fetch_due(None, now=now, environment=env) <= now or _everything_handed_over(env)),
                "reason": "municipality_needs_first_manifest", "state": state,
                "state_path": str(state_path), "due_sources": [], "external_price_requests": 0}
    required = set(filter(None, env.get("PRICE_UNIVERSE_REQUIRED_CONTEXT_IDS", "").split(",")))
    if not state.get("base_scope") or state.get("scope_universe_id") != manifest.universe_id:
        from grocery_data.app.services.packed_json import list_stores

        state["base_scope"] = [s for s in list_stores(store.resolve_active_artifact(city, verify_hash=True))
            if (not required or s['store_id'] in required)
            and s.get('source_provenance', {}).get('source_channel') == 'catalog']
        if not state["base_scope"]:
            raise ValueError('no verified base scope for demand refresh')
        state["scope_universe_id"] = manifest.universe_id
    # A first usable artifact can precede successful catalogs for every verified
    # municipal store. Keep those missing sources in refresh planning, without
    # inventing priced contexts in the serving artifact or persisted base_scope.
    refresh_scope = list(state['base_scope'])
    pending_catalog_contexts = []
    if env.get('MUNICIPAL_REFRESH_SCOPE'):
        from grocery_data.app.services.hemkop_municipal_job import catalog_stores

        municipal_stores = catalog_stores(city, environment=env)
        represented = {(s['chain'], s['source_provenance']['provider_store_id']) for s in refresh_scope}
        for identity in sorted(municipal_stores or {}):
            if ('hemkop', identity) not in represented:
                pending_catalog_contexts.append('own:hemkop:' + identity)
                refresh_scope.append({'chain': 'hemkop', 'source_provenance': {
                    'source_provider': 'own', 'source_channel': 'catalog', 'provider_store_id': identity}})
    offer_root = Path(env.get('ICA_STRUCTURED_OFFERS_ROOT', str(database.parent / 'ica-structured-offers')))
    from grocery_data.app.services.ica_offer_job import source_location
    _area, offer_location = source_location(city, offer_root, environment=env)
    pointer = offer_location / 'structured-source.json'
    offers = json.loads(pointer.read_bytes()) if pointer.exists() else {}
    ica_inventory_fetch = scheduled_source_times(offers.get('store_schedule', {}).values(),
                                                state=offers, now=now, environment=env)
    from grocery_data.app.services.hemkop_municipal_job import source_plan as hemkop_source_plan
    hemkop_plan = hemkop_source_plan(city=city, environment=env, now=now)
    offer_enabled = env.get('ICA_STRUCTURED_OFFERS_ENABLED', 'false').casefold() == 'true'
    campaign_times = [datetime.fromisoformat(v['next_fetch_at']) for v in offers.get('store_schedule', {}).values()]
    from grocery_data.app.services.coop_offer_job import source_plan
    coop_plan = source_plan(environment=env, now=now)
    from grocery_data.app.services.citygross_municipal_job import (
        source_plan as citygross_source_plan,
    )
    citygross_plan = citygross_source_plan(environment=env, now=now)
    from grocery_data.app.services.lidl_municipal_job import source_plan as lidl_source_plan
    lidl_plan = lidl_source_plan(environment=env, now=now)
    from grocery_data.app.services.willys_flyer_job import source_plan as willys_flyer_source_plan
    willys_flyer_plan = willys_flyer_source_plan(environment=env, now=now)
    willys_flyer_times = [datetime.fromisoformat(r["next_fetch_at"]) for r in willys_flyer_plan["stores"] if r.get("next_fetch_at")]
    lidl_times = [datetime.fromisoformat(r["next_fetch_at"]) for r in lidl_plan["stores"] if r.get("next_fetch_at")]
    coop_times = [datetime.fromisoformat(r["next_fetch_at"]) for r in coop_plan["stores"] if r.get("next_fetch_at")]
    citygross_times = [datetime.fromisoformat(r["next_fetch_at"]) for r in citygross_plan["stores"] if r.get("next_fetch_at")]
    hemkop_times = [datetime.fromisoformat(r['next_fetch_at']) for r in hemkop_plan['store_schedule'].values()]
    campaign_at = min([*(campaign_times if offer_enabled else []), *coop_times, *citygross_times, *lidl_times, *willys_flyer_times, *hemkop_times], default=None)
    sources = {}
    with sqlite3.connect(f'file:{database.as_posix()}?mode=ro', uri=True) as db:
        for physical in refresh_scope:
            prov = physical['source_provenance']
            if (physical['chain'] == 'citygross' and citygross_plan['enabled']) or (physical['chain'] == 'lidl' and lidl_plan['enabled']):
                continue
            if prov['source_provider'] != 'own':
                continue
            row = db.execute("""SELECT cs.id, min(sp.fetched_at) FROM source_products sp
                JOIN catalog_snapshots cs ON cs.id=sp.catalog_snapshot_id
                WHERE cs.is_active=1 AND cs.state='promoted' AND cs.coverage != 'offers_only'
                  AND sp.chain=? AND sp.store_external_id=?
                GROUP BY cs.id ORDER BY cs.promoted_at DESC LIMIT 1""",
                (physical['chain'], prov['provider_store_id'])).fetchone()
            key = physical['chain']
            item = sources.setdefault(key, {'observations': [], 'snapshots': []})
            if key == 'hemkop' and env.get('MUNICIPAL_REFRESH_SCOPE'):
                item.setdefault('contexts', {})[prov['provider_store_id']] = {
                    'snapshots': [row[0]] if row and row[1] else [],
                    'observed_at': row[1] if row and row[1] else None}
                if row and row[1]:
                    again = read_again_for_the_new_week(datetime.fromisoformat(row[1]), [end for (end,) in db.execute(
                        'SELECT valid_to FROM promotions WHERE catalog_snapshot_id=? AND valid_to IS NOT NULL', (row[0],))])
                    if again:
                        item['contexts'][prov['provider_store_id']]['read_again_at'] = again.isoformat()
            if row and row[1]:
                item['observations'].append(row[1]); item['snapshots'].append(row[0])
            else:
                item['missing'] = True
    primat_enabled = env.get('ICA_PRIMAT_BASE_ENABLED', 'false').casefold() == 'true'
    if primat_enabled:
        from app.services.production_primat_refresh import plan_city_primat_refresh
        primat_enabled = bool(plan_city_primat_refresh(database, city, price_max_age_hours())['contexts'])
    if primat_enabled or any(s['source_provenance']['source_provider'] == 'primat' for s in state['base_scope']):
        from grocery_data.app.services.closed_provider_cache_store import (
            ClosedProviderCacheArtifactStore,
        )
        from grocery_data.app.services.freshness import FreshnessPolicy
        resolved = ClosedProviderCacheArtifactStore(root / 'external-provider-cache').resolve_active(city, policy=FreshnessPolicy())
        if resolved:
            # Manifest captured_at is the verified conservative original source observation.
            ext_manifest = json.loads((root / 'external-provider-cache/active' / ('city-' + city.casefold() + '.json')).read_bytes())
            sources['primat'] = {'observations': [ext_manifest['captured_at']], 'snapshots': ext_manifest['snapshot_ids']}
        else:
            sources['primat'] = {'observations': [], 'snapshots': [], 'missing': True}
    due_sources = []
    for key, source in sources.items():
        observed = min((datetime.fromisoformat(x) for x in source['observations']), default=None)
        # The relay owns its durable observation and registered trigger. A
        # campaign tick cannot advance that independent collection schedule.
        relay_source = key == 'willys' and env.get('WILLYS_COLLECTION_LOCATION') == 'LOCAL_RELAY'
        # Primat has a daily row quota that the ICA catalogue job uses; it keeps its nights.
        due = base_fetch_due(None if source.get('missing') else observed,
            now=now, campaign_at=None if relay_source else campaign_at, environment=env, catch_up=key != 'primat')
        retry = state.get('source_retries', {}).get(key)
        if source.get('contexts'):
            context_times = []
            source['due_store_ids'] = []
            for identity, context in source['contexts'].items():
                stamp = context['observed_at']
                context_due = base_fetch_due(datetime.fromisoformat(stamp), now=now,
                    campaign_at=campaign_at, environment=env, catch_up=True) if stamp else base_fetch_due(
                        None, now=now, environment=env, catch_up=True)
                if context.get('read_again_at'):
                    context_due = min(context_due, max(now, datetime.fromisoformat(context['read_again_at'])))
                context_retry = state.get('source_context_retries', {}).get(key, {}).get(identity)
                if context_retry and context_retry['snapshots'] == context['snapshots']:
                    context_due = max(context_due, datetime.fromisoformat(context_retry['retry_at']))
                context['next_fetch_at'] = context_due.isoformat()
                context_times.append(context_due)
                if context_due <= now:
                    source['due_store_ids'].append(identity)
            due = min(context_times)
        elif retry and retry['snapshots'] == source['snapshots']:
            due = max(due, datetime.fromisoformat(retry['retry_at']))
        source.update(next_fetch_at=due.isoformat(), reason='local_relay_35h_deadline' if relay_source else 'base_35h_deadline_or_campaign_coalescing',
                      observed_at=observed.isoformat() if observed else None,
                      hard_stop_at=(observed + price_max_age()).isoformat() if observed else None)
        if twice_weekly(env):
            source['reason'] = 'mon_thu_collection'
        if due <= now:
            due_sources.append(key)
    transitions = [datetime.fromisoformat(v['next_transition_at']) for v in offers.get('store_schedule', {}).values() if v.get('next_transition_at')]
    last = datetime.fromisoformat(state.get('last_success_at', '1970-01-01T00:00:00+00:00'))
    local_transition = any(last < t <= now for t in transitions)
    offer_due = offer_enabled and (not offers or any(t <= now for t in campaign_times)
        or datetime.fromisoformat(offers['next_inventory_at']) <= now)
    if ica_inventory_fetch is not None:
        offer_due = offer_enabled and (ica_inventory_fetch <= now or any(t <= now for t in campaign_times))
    fingerprint = hashlib.sha256(json.dumps({'base': {k:v['snapshots'] for k,v in sources.items()},
        'offers': offers.get('database') if offer_enabled else None, 'hemkop_municipal': hemkop_plan['fingerprint'], 'coop': coop_plan['fingerprint'], 'citygross': citygross_plan['fingerprint'], 'lidl': lidl_plan['fingerprint'], 'willys_flyer': willys_flyer_plan['fingerprint']}, sort_keys=True).encode()).hexdigest()
    changed = fingerprint != state.get('published_sources')
    reasons = (["source_promotion_pending_publication"] if changed else []) + (["campaign_transition"] if local_transition else []) + (["ica_source_due"] if offer_due else [])
    if coop_plan["work_due"]:
        reasons.append("coop_municipal_work_due")
    if hemkop_plan['work_due']:
        reasons.append('hemkop_municipal_work_due')
    if willys_flyer_plan["work_due"]:
        reasons.append("willys_flyer_work_due")
    if lidl_plan["work_due"]:
        reasons.append("lidl_municipal_work_due")
    if citygross_plan["work_due"]:
        reasons.append("citygross_municipal_work_due")
    remote_due = [k for k in due_sources if k != 'willys' or env.get('WILLYS_COLLECTION_LOCATION') != 'LOCAL_RELAY']
    from grocery_data.app.services.operations_diagnostics import schema_holds

    held = schema_holds(root.parent / 'reports/operations' if env.get('MUNICIPAL_REFRESH_SCOPE') else state_path.parent)
    # Holds apply to the exact online collection context, never to a separate
    # physical-offer feed or every other store belonging to the same chain.
    bindings = {'hemkop': 'HEMKOP_STORE_EXTERNAL_IDS', 'coop': 'COOP_ONLINE_CONTEXT_IDS'}
    scoped_overrides = {}
    for chain, blocked_stores in held.items():
        variable = bindings.get(chain)
        if not variable or chain not in remote_due:
            continue
        configured = env.get(variable, '').split(',')
        if env.get('MUNICIPAL_REFRESH_SCOPE') and chain == 'hemkop':
            configured = [s['source_provenance']['provider_store_id'] for s in refresh_scope if s['chain'] == chain]
        allowed = [s for s in configured if s and s not in blocked_stores]
        if allowed:
            scoped_overrides[variable] = ','.join(allowed)
        else:
            remote_due.remove(chain)
    if env.get('MUNICIPAL_REFRESH_SCOPE') and 'hemkop' in remote_due:
        allowed = sorted(set(sources['hemkop']['due_store_ids']) - set(held.get('hemkop', [])))
        sources['hemkop']['due_store_ids'] = allowed
        if allowed:
            scoped_overrides['MUNICIPAL_HEMKOP_DUE_STORE_IDS'] = ','.join(allowed)
        else:
            remote_due.remove('hemkop')
    work = bool(remote_due or reasons)
    if state.get('retry_at') and datetime.fromisoformat(state['retry_at']) > now:
        work = False
    state_path.parent.mkdir(parents=True, exist_ok=True)
    return {'work_due': work, 'reasons': reasons, 'sources': sources, 'due_sources': remote_due,
        'pending_catalog_contexts': pending_catalog_contexts,
        'sources_held_for_schema_review': held,
        'source_context_overrides': scoped_overrides,
        'hemkop_municipal': hemkop_plan, 'coop_municipal': coop_plan, 'citygross_municipal': citygross_plan, 'lidl_municipal': lidl_plan, 'willys_flyer': willys_flyer_plan, 'relay_due': 'willys' in due_sources, 'ica_store_schedule': offers.get('store_schedule', {}),
        'source_fingerprint': fingerprint, 'state': state, 'state_path': str(state_path),
        'checked_at': now.isoformat(), 'external_price_requests': 0}


PUBLISHED_FINGERPRINT_ENV = 'PUBLISHED_SOURCE_FINGERPRINT'


def _publication_basis(now):
    """What besides the sources decides a price list: the code and the Swedish date."""
    from grocery_data.app.services.campaign_refresh_policy import STOCKHOLM

    return [os.getenv('BUILD_ID', ''), now.astimezone(STOCKHOLM).date().isoformat()]


def _reusable_fingerprint(plan, state, now):
    """The published fingerprint, when a fetch without news may keep the price list.

    A failed shop is retried several times a day; each retry rebuilt the same list
    (Malmö 66 minutes on 2026-12-25). Only campaign fetches qualify: a due base
    source, a campaign changing state, a new day or new code always builds.
    """
    basis = _publication_basis(now)
    if (plan.get('bootstrap') or plan.get('due_sources') or state.get('pending_runtime') or not basis[0]
            or {'source_promotion_pending_publication', 'campaign_transition'} & set(plan.get('reasons', []))
            or state.get('published_basis') != basis
            or not state.get('published_sources')
            or state['published_sources'] != plan.get('source_fingerprint')):
        return None
    return state['published_sources']


def sources_unchanged_since_publication(*, now=None):
    """Asked by the refresh process after its fetches, just before it would build."""
    published = os.getenv(PUBLISHED_FINGERPRINT_ENV)
    if not published:
        return False
    return demand_refresh_plan(now=now or datetime.now(UTC))['source_fingerprint'] == published


def _runtime_publication_only(plan):
    """Separate a lost municipal receipt from actual collection/build work."""
    reasons = {
        'coop_municipal_work_due': 'coop_municipal',
        'citygross_municipal_work_due': 'citygross_municipal',
        'lidl_municipal_work_due': 'lidl_municipal',
        'willys_flyer_work_due': 'willys_flyer',
    }
    for reason in plan.get('reasons', []):
        if reason not in reasons:
            return False
        source = plan.get(reasons[reason], {})
        if (not source.get('publication_due') or source.get('due_store_ids')
                or source.get('inventory_due')):
            return False
    return True


def _acknowledge_municipal_runtime(plan, status, universe_id):
    from grocery_data.app.services import (
        citygross_municipal_job,
        coop_offer_job,
        lidl_municipal_job,
        willys_flyer_job,
    )
    success = True
    for key, module in (
        ('coop_municipal', coop_offer_job), ('citygross_municipal', citygross_municipal_job),
        ('lidl_municipal', lidl_municipal_job), ('willys_flyer', willys_flyer_job),
    ):
        if not plan.get(key, {}).get('enabled'):
            continue
        try:
            module.record_publication(status=status, disk_universe_id=universe_id)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            status[key + '_publication_state_error'] = type(exc).__name__
            success = False
    return success


def _everything_handed_over(environment) -> bool:
    """Whether a municipality's first list needs no collection, and so need not wait for the collection night."""
    from grocery_data.app.services.queue_handover import shops_without_catalogue

    code = environment.get('MUNICIPAL_REFRESH_SCOPE')
    left = shops_without_catalogue(code, environment=environment) if code else None
    return left is not None and not any(left.values())


def _first_collection():
    """(chains to ask, Hemköp shops to ask) for a municipality without a price list.

    What the collection queue handed over is not fetched again (see queue_handover.py). No
    chains named means all of them, as for a municipality that was never in the queue.
    """
    code = os.getenv('MUNICIPAL_REFRESH_SCOPE')
    if not code:
        return [], ''
    from grocery_data.app.services.queue_handover import shops_without_catalogue

    left = shops_without_catalogue(code)
    if left is None:
        return [], ''
    # City Gross' own municipal job does its work; naming it is the existing local-only rebuild path.
    return [chain for chain, shops in left.items() if shops] or ['citygross'], ','.join(left['hemkop'])


def _run_demand_locked(lock, *, started_at):
    from datetime import timedelta
    plan = demand_refresh_plan(now=started_at)
    state, path = plan.pop('state'), Path(plan.pop('state_path'))
    # A valid disk publication whose reload response was lost is already built.
    # Retry loading only while exact inputs and time-dependent offers agree.
    pending = state.get('pending_runtime')
    if (pending and not plan.get('bootstrap') and not plan.get('due_sources')
            and _runtime_publication_only(plan)
            and pending['fingerprint'] == plan['source_fingerprint']):
        manifest = _artifact_store().read_active(os.environ['REFRESH_CITY'])
        if manifest and manifest.universe_id == pending['universe_id']:
            from grocery_data.app.services.freshness import FreshnessPolicy, assess_freshness
            if not assess_freshness(manifest.oldest_base_observed_at or manifest.oldest_observed_at,
                                    policy=FreshnessPolicy(), now=started_at).retained_observation_usable:
                raise ValueError('pending runtime source observation invalid')
            _artifact_store().resolve_active_artifact(os.environ['REFRESH_CITY'], verify_hash=True)
            loaded = _confirm_loaded_runtime(manifest.universe_id)
            if not loaded:
                try:
                    loaded = _reload_runtime()
                except (RuntimeReloadUnavailable, RuntimeReloadRejected):
                    loaded = _confirm_loaded_runtime(manifest.universe_id)
            success = bool(loaded and loaded.get('new_price_universe_id') == manifest.universe_id)
            receipt_status = {'city': os.environ['REFRESH_CITY'], 'refresh_exit_code': 0,
                              'runtime_reload': loaded or {'status': 'deferred'}}
            if success:
                success = _acknowledge_municipal_runtime(plan, receipt_status, manifest.universe_id)
            if success:
                state.pop('pending_runtime', None)
            state['last_runtime_retry_at'] = started_at.isoformat()
            atomic_write_bytes(path, json.dumps(state).encode())
            _write_status({**receipt_status,
                           'status': 'complete' if success else 'degraded', 'build_reused': True,
                           'exit_code': 0 if success else 2})
            return 0 if success else 2
    if not plan['work_due']:
        state['last_check'] = plan
        atomic_write_bytes(path, json.dumps(state, ensure_ascii=False).encode())
        _write_status({'status': 'not_due', **plan})
        return 0
    command = build_refresh_command()
    if plan.get("bootstrap"):
        if os.getenv("OWN_SOURCES_ONLY", "false").casefold() == "true":
            command.append("--no-external-refresh")
        chains, due_shops = _first_collection()
        for chain in chains:
            command.extend(["--chain", chain])
        previous = os.environ.get("MUNICIPAL_HEMKOP_DUE_STORE_IDS")
        try:
            if due_shops:
                os.environ["MUNICIPAL_HEMKOP_DUE_STORE_IDS"] = due_shops
            code = _run_locked(lock, started_at=started_at, command=command)
        finally:
            if due_shops:
                os.environ.pop("MUNICIPAL_HEMKOP_DUE_STORE_IDS")
                if previous is not None:
                    os.environ["MUNICIPAL_HEMKOP_DUE_STORE_IDS"] = previous
        ended = datetime.now(UTC)
        state["last_check"] = {**plan, "exit_code": code}
        if _artifact_store().read_active(plan["city"]) is None:
            failures = state.get("failures", 0) + 1
            state.update(failures=failures,
                         retry_at=(ended + timedelta(minutes=min(360, 15 * 2 ** min(failures - 1, 5)))).isoformat())
        else:
            state.pop("retry_at", None)
            state["failures"] = 0
        atomic_write_bytes(path, json.dumps(state, ensure_ascii=False).encode())
        return code
    chains = [k for k in plan['due_sources'] if k != 'primat']
    for chain in chains or ['citygross']:  # existing local-only rebuild path
        command.extend(['--chain', chain])
    if 'primat' not in plan['due_sources']:
        command.append('--no-external-refresh')
    overrides = plan.get('source_context_overrides', {})
    if os.getenv('ICA_PRIMAT_BASE_ENABLED', 'false').casefold() == 'true' and 'primat' in plan['sources']:
        # Other municipalities keep OWN-only. Closed-cache validation still
        # gates every exact context before publication.
        overrides['OWN_SOURCES_ONLY'] = 'false'
    if os.getenv('MUNICIPAL_REFRESH_SCOPE') and 'hemkop' in plan['due_sources']:
        # Completed stores are already separately promoted. A turn takes every
        # due store, oldest first: with one store per turn, Malmö's four stores
        # were each refreshed only every ~14 days and fell past the price cap
        # (Elinegård, 2026-11-24). Collection nights have room for all of them.
        source = plan['sources']['hemkop']
        selected = sorted(source['due_store_ids'], key=lambda identity:
            (source['contexts'][identity].get('observed_at') or '', identity))
        source['due_store_ids'] = selected
        overrides['MUNICIPAL_HEMKOP_DUE_STORE_IDS'] = ','.join(selected)
    # Always set, so a value left in the environment can never skip a build.
    overrides[PUBLISHED_FINGERPRINT_ENV] = _reusable_fingerprint(plan, state, started_at) or ''
    previous = {key: os.environ.get(key) for key in overrides}
    run_status = {}
    def capture_status(value):
        run_status.update(value)
        _write_status(value)
    try:
        os.environ.update(overrides)
        code = _run_locked(lock, started_at=started_at, command=command, status_writer=capture_status)
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    ended = datetime.now(UTC)
    after = demand_refresh_plan(now=ended)
    state.update(after['state'])
    state['last_check'] = {k:v for k,v in after.items() if k not in {'state', 'state_path'}}
    retries = state.setdefault('source_retries', {})
    for key in plan['due_sources']:
        old, new = plan['sources'][key], after['sources'][key]
        if old.get('contexts'):
            _record_context_retries(state, key, old, new, ended, since=started_at)
            retries.pop(key, None)
            continue
        if old['snapshots'] == new['snapshots']:
            failures = retries.get(key, {}).get('failures', 0) + 1
            retries[key] = {'snapshots': new['snapshots'], 'failures': failures,
                'retry_at': _source_retry_at(ended, failures, _refused(key, started_at)).isoformat()}
        else:
            retries.pop(key, None)
    if code in {0, 2}:
        # The day the run began: a list built across midnight is rebuilt for the new day.
        state.update(last_success_at=ended.isoformat(), published_sources=after['source_fingerprint'], failures=0,
                     published_basis=_publication_basis(started_at))
        state.pop('retry_at', None)
        active = _artifact_store().read_active(os.environ['REFRESH_CITY'])
        loaded = run_status.get('runtime_reload', {}).get('new_price_universe_id')
        if active and loaded != active.universe_id:
            state['pending_runtime'] = {'universe_id': active.universe_id,
                                        'fingerprint': after['source_fingerprint']}
        else:
            state.pop('pending_runtime', None)
    else:
        failures = state.get('failures', 0) + 1
        state.update(failures=failures, retry_at=(ended + timedelta(minutes=min(360, 15 * 2 ** min(failures-1,5)))).isoformat())
    atomic_write_bytes(path, json.dumps(state, ensure_ascii=False).encode())
    return code


def _has_catalogue() -> bool:
    from grocery_data.app.services.build_input import has_catalogue

    return has_catalogue(Path(make_url(os.environ['GROCERY_DATABASE_URL']).database), os.environ['MUNICIPAL_REFRESH_SCOPE'])


def _close_finished_ica(plan, state, now) -> str | None:
    """ICA shops whose whole range is read since the last list become the municipality's ICA base prices.

    Returns the new cache's file. A failure is written down and never stops the other chains' list.
    """
    from grocery_data.app.services import queue_served
    from grocery_data.app.services.ica_offer_job import stores_in_municipality

    offers = os.getenv('ICA_STRUCTURED_OFFERS_ROOT')
    official = stores_in_municipality(city=plan['city'], root=Path(offers) if offers else Path(
        make_url(os.environ['GROCERY_DATABASE_URL']).database).parent / 'ica-structured-offers')
    # ICA Kvantum Liljeholmen was read on 2026-12-29, before ICA's own register of Stockholm was
    # there, and would have been left out until it was read again a month later.
    known_now = any(why == 'not_in_icas_own_register' and shop.removeprefix('ica:') in official
                    for shop, why in state.get('ica_left_out', {}).items())
    if not plan['ica_ready'] and not known_now:
        return None

    sys.path[:0] = [p for p in [str(Path(__file__).resolve().parents[2] / 'backend')] if p not in sys.path]
    database_url = os.environ['GROCERY_DATABASE_URL']
    try:
        from app.services.ica_catalogue_base import close_for_build

        closed = close_for_build(
            catalogue=queue_served.ica_catalogue(os.environ), database_url=database_url, city=plan['city'],
            postal_code=os.environ['REFRESH_POSTAL_CODE'], shops=list(plan['ica_finished']),
            official=official,
            output=Path(os.environ['PRICE_UNIVERSE_CACHE_ROOT']) / 'refresh-candidates' / f"ica-{plan['municipality_code']}.json",
            max_age_hours=price_max_age_hours(),
            minimum_products=int(os.getenv('PRIMAT_ICA_CATALOG_MIN_PRODUCTS', '1000')))
    except Exception as exc:  # noqa: BLE001 - the list is built with the ICA prices it had
        state['ica_failed'] = {'at': now.isoformat(), 'error_type': type(exc).__name__, 'reason': str(exc)[:200]}
        return None
    state.pop('ica_failed', None)
    # Also the shops left out: they are looked at again when they are read again.
    state['ica_base'] = plan['ica_finished']
    state['ica_shops'], state['ica_left_out'] = closed.shops, closed.left_out
    return str(closed.path) if closed.path else None


def _run_queue_served(lock, *, started_at, load_beside=None) -> int:
    """Build and publish a municipality from what the collection queue has fetched. No shop is asked.

    ``load_beside``: see ``_run_locked``. A list the app has not loaded yet is ``pending_runtime``, so
    the next pass sees to it if this one is interrupted.
    """

    from grocery_data.app.services import queue_served

    path = Path(os.environ['DEMAND_REFRESH_STATE_PATH'])
    plan = queue_served.plan(now=started_at)
    state = plan.pop('state')
    if not plan['work_due']:
        return 0

    def save():
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(path, json.dumps(state, ensure_ascii=False).encode())

    began, run_status, command = monotonic(), {}, build_refresh_command()
    before = _artifact_store().active_manifest_bytes(plan['city'])
    if plan['build']:
        state['taken_in_at'] = state.get('taken_in_at') or plan['arrived_at'] or started_at.isoformat()
        save()  # What is taken in is no longer waiting in the queue; only this remembers that a list is due.
        plan['taken_in'] = queue_served.take_in(skip=plan['not_taken'])
        state['not_taken'] = {**{k: v for k, v in state.get('not_taken', {}).items() if k in plan['not_taken']},
                              **plan['taken_in']['not_taken']}
        # Two lists in a row that failed with ICA's prices: the next one is built without them.
        without_ica = bool(state.get('ica_shops')) and state.get('failures', 0) >= 2
        if without_ica:
            state['ica_failed'] = {'at': started_at.isoformat(), 'error_type': 'BuildFailed', 'reason': 'two_failed_lists'}
        else:
            ica_cache = _close_finished_ica(plan, state, started_at)
        with_ica = not without_ica and bool(state.get('ica_shops'))
        if _artifact_store().read_active(plan['city']) is None and not with_ica and not _has_catalogue():
            # The gate would refuse a list of campaigns only, as for Solna 2026-12-29. What comes next is tried.
            state.update(waits_for_catalogue=True, failures=0)
            for key in ('taken_in_at', 'retry_at'):
                state.pop(key, None)
            state['last_check'] = {**plan, 'exit_code': 0, 'reasons': ['waiting_for_a_catalogue']}
            save()
            return 0
        state.pop('waits_for_catalogue', None)
        # City Gross' own municipal job does its work; naming it is the existing local-only rebuild path.
        command += ['--no-external-refresh', '--chain', 'citygross']
        if with_ica and ica_cache:
            command += ['--external-cache', f"{plan['city']}={ica_cache}"]

        def capture_status(value):
            run_status.update(value)
            _write_status(value)

        own_only = os.environ.get('OWN_SOURCES_ONLY')
        try:
            if with_ica:  # As for Malmö: the closed cache's own checks decide about every shop.
                os.environ['OWN_SOURCES_ONLY'] = 'false'
            code = _run_locked(lock, started_at=started_at, command=command, status_writer=capture_status,
                               load_beside=load_beside)
        finally:
            if with_ica:
                os.environ.pop('OWN_SOURCES_ONLY') if own_only is None else os.environ.update(OWN_SOURCES_ONLY=own_only)
        if with_ica and ica_cache:
            Path(ica_cache).unlink(missing_ok=True)  # The refresh has its own copy.
    else:  # The list is on disk, and only the app's answer was lost.
        manifest = _artifact_store().read_active(plan['city'])
        loaded = _confirm_loaded_runtime(manifest.universe_id if manifest else None)
        if not loaded:
            try:
                loaded = _reload_runtime()
            except (RuntimeReloadUnavailable, RuntimeReloadRejected):
                loaded = _confirm_loaded_runtime(manifest.universe_id if manifest else None)
        run_status, code = {'runtime_reload': loaded or {'status': 'deferred'}}, 0 if loaded else 2
        _write_status({'status': 'complete' if loaded else 'degraded', 'city': plan['city'], 'build_reused': True,
                       'exit_code': code, **run_status})
    ended = datetime.now(UTC)
    active = _artifact_store().read_active(plan['city'])
    # A list that did not pass leaves the previous one in use, and the refresh then answers 2 as when only
    # the app was away. Every published list writes its manifest anew; 0 is also said when nothing had changed.
    published = (not plan['build'] or 0 in {code, run_status.get('refresh_exit_code')}
                 or _artifact_store().active_manifest_bytes(plan['city']) != before)
    if code in {0, 2} and active and published:
        if load_beside:
            load_beside.update(universe_id=active.universe_id, state=json.loads(json.dumps(state)))
        state.pop('retry_at', None)
        if plan['build']:
            state.pop('taken_in_at', None)
            state.update(failures=0, last_success_at=ended.isoformat(), build_seconds=round(monotonic() - began),
                         published_basis=_publication_basis(started_at))
        if (run_status.get('runtime_reload') or {}).get('new_price_universe_id') == active.universe_id:
            state.pop('pending_runtime', None)
        else:
            state['pending_runtime'] = {'universe_id': active.universe_id}
    else:
        if load_beside:
            load_beside.clear()  # Nothing new to load.
        _try_again_later(state, ended)
    state['last_check'] = {**plan, 'exit_code': code}
    save()
    return code


def _try_again_later(state, ended) -> None:
    from datetime import timedelta

    failures = state.get('failures', 0) + 1
    state.update(failures=failures,
                 retry_at=(ended + timedelta(minutes=min(360, 15 * 2 ** min(failures - 1, 5)))).isoformat())


def _loaded_beside(built, answer) -> int:
    """Write down what the app answered about a list it loaded while the next one was built.

    ``answer`` waits for it and gives (the answer, seconds), or raises as ``_reload_runtime`` does.
    In the municipality's own settings. A list the app refuses is taken back as in ``_run_locked``,
    and the municipality is where it was before the list was built.
    """
    path, city, store = Path(os.environ['DEMAND_REFRESH_STATE_PATH']), os.environ['REFRESH_CITY'], _artifact_store()
    status, seconds = built['status'], 0

    def reload():
        nonlocal seconds
        loaded, seconds = answer()
        return loaded

    code = _load_list(status, reload, store, city=city, exit_code=built['exit_code'], previous=built['previous'],
                      promoted=built['promoted'])
    code = _close_run(status, code, store, city=city)
    state = json.loads(path.read_text(encoding='utf-8'))
    last_check = {**state.get('last_check', {}), 'exit_code': code}
    if status['runtime_reload'].get('status') == 'failed':
        state = built['state']
        _try_again_later(state, datetime.now(UTC))
    elif status['runtime_reload'].get('new_price_universe_id') == built['universe_id']:
        state.pop('pending_runtime', None)
        # The quiet hours are kept by how long a municipality takes in all.
        state['build_seconds'] = state.get('build_seconds', 0) + seconds
    state['last_check'] = last_check
    atomic_write_bytes(path, json.dumps(state, ensure_ascii=False).encode())
    return code


# The operation lock is given back between passes, so a new try for Lund or Malmö, a delivery
# or the backup never waits for every municipality in the queue.
QUEUE_SERVED_PASS_SECONDS = 1_800
# When lists are left the next pass follows at once. On 2027-01-01 it waited for cron's next
# quarter, which had often just gone by: 13-14 minutes of nothing after every half hour.
BETWEEN_PASSES_SECONDS = 20
# The app's process may need 4.5 GB (lists_on_disk.NEEDED_BYTES) and a build beside it 0.5-1 GB.
ROOM_FOR_BOTH_KB = 6 << 20


def _room_for_both() -> bool:
    """Whether the next list can be built while the app loads the last one."""
    try:
        lines = Path('/proc/meminfo').read_text(encoding='ascii').splitlines()
    except OSError:
        return True
    return next((int(line.split()[1]) for line in lines if line.startswith('MemAvailable:')), ROOM_FOR_BOTH_KB) >= ROOM_FOR_BOTH_KB


def _refresh_queue_served(lock, scopes, *, clock=monotonic) -> list[dict]:
    """After the municipalities that collect their own prices, and never into their nights.

    The app works a new list out in a process of its own, which takes about as long as building
    it. On 2026-12-31 every build waited for that, and a round of 51 municipalities took over
    five hours with most of the server idle. Now the next list is built meanwhile. It is still
    one build and one loading at a time, and the lock is held until the last list is loaded.
    """
    from concurrent.futures import ThreadPoolExecutor

    from grocery_data.app.services import collection_queue, queue_served
    from grocery_data.app.services.municipal_rollout import (
        municipal_environment,
        scoped_environment,
    )

    began, waiting, outcomes = clock(), [], []
    for scope in scopes:
        row = {'municipality_code': scope['municipality_code'], 'city': scope['city']}
        try:
            plan = queue_served.plan(now=datetime.now(UTC), environment=scoped_environment(scope))
        except Exception as exc:  # noqa: BLE001 - one municipality never stops the others
            outcomes.append({**row, 'exit_code': 1, 'error_type': type(exc).__name__})
            continue
        if plan['work_due']:
            waiting.append((plan['arrived_at'] or '', plan['state'].get('build_seconds') or 900, row, scope))
    loading = None

    def finish_loading() -> None:
        nonlocal loading
        if loading is None:
            return
        (row, scope, built, answer), loading = loading, None
        try:
            with municipal_environment(scope):
                row['exit_code'] = _loaded_beside(built, answer.result)
        except Exception as exc:  # noqa: BLE001 - the list is on disk, and the next pass has it loaded
            row.update(exit_code=1, error_type=type(exc).__name__)

    def timed(ask):
        asked = monotonic()
        return ask(), round(monotonic() - asked)

    with ThreadPoolExecutor(1, thread_name_prefix='load-list') as beside:
        for _arrived, seconds, row, scope in sorted(waiting, key=lambda item: item[0]):
            outcomes.append(row)
            if clock() - began > QUEUE_SERVED_PASS_SECONDS:
                row.update(exit_code=0, status='next_pass')
                continue
            if collection_queue.quiet_until(datetime.now(UTC), seconds=seconds * 1.25):
                row.update(exit_code=0, status='after_the_live_night')
                continue
            if loading and not _room_for_both():
                finish_loading()
            built = {}
            try:
                with municipal_environment(scope):
                    row['exit_code'] = _run_queue_served(lock, started_at=datetime.now(UTC), load_beside=built)
                    ask = _reload_request() if built else None
            except Exception as exc:  # noqa: BLE001 - the municipality keeps its last list
                row.update(exit_code=1, error_type=type(exc).__name__)
                continue
            if ask:
                finish_loading()  # The app is asked for one list at a time.
                loading = row, scope, built, beside.submit(timed, ask)
        finish_loading()
    return outcomes


def _source_retry_at(ended, failures, refused):
    from datetime import timedelta

    from grocery_data.app.services.campaign_refresh_policy import failure_retry_at, twice_weekly

    if twice_weekly():
        return failure_retry_at(ended, failures, blocked=refused)
    return ended + timedelta(minutes=min(360, 15 * 2 ** min(failures - 1, 5)))


def _refused(chain, since, store_id=None):
    """Whether the source answered with an access challenge or a rate limit in this run."""
    import sqlite3

    if since is None or not os.getenv('GROCERY_DATABASE_URL'):
        return False
    database = Path(make_url(os.environ['GROCERY_DATABASE_URL']).database)
    try:
        with sqlite3.connect(f'file:{database.as_posix()}?mode=ro', uri=True) as db:
            rows = db.execute("""SELECT scope FROM collector_runs WHERE chain=? AND started_at>=?
                AND (error_summary LIKE '%AccessChallenge%' OR error_summary LIKE '%RateLimit%')""",
                (chain, since.isoformat())).fetchall()
    except sqlite3.Error:
        return False
    return any(store_id is None or f'"{store_id}"' in str(scope) for (scope,) in rows)


def _record_context_retries(state, chain, before, after, ended, *, since=None):
    """A successful peer must not reset another store's durable failure backoff."""
    retries = state.setdefault('source_context_retries', {}).setdefault(chain, {})
    for identity in before['due_store_ids']:
        old = before['contexts'][identity]
        new = after.get('contexts', {}).get(identity)
        if new is None or old['snapshots'] != new['snapshots']:
            retries.pop(identity, None)
            continue
        failures = retries.get(identity, {}).get('failures', 0) + 1
        retries[identity] = {'snapshots': new['snapshots'], 'failures': failures,
            'retry_at': _source_retry_at(ended, failures, _refused(chain, since, identity)).isoformat()}


def main() -> int:
    code, more = _one_pass()
    while more:
        sleep(BETWEEN_PASSES_SECONDS)  # Whoever else wants the lock takes it here.
        following, more = _one_pass(follows=True)
        if following is not None:
            code = following if code != 1 else code  # A failure is not forgotten.
    return code


def _tidy() -> None:
    """Remove and pack what nobody needs, when it is time. It may hold the lock for over ten minutes.

    On 2027-01-01 it began at 09:32 and eighteen municipalities waited for it with the day's lists.
    """
    from deploy.scripts.storage_maintenance import run_due_locked

    try:
        run_due_locked()
    except Exception as exc:  # noqa: BLE001 - it is tried again at the next pass
        print(json.dumps({'storage_maintenance': 'failed', 'error_type': type(exc).__name__}), flush=True)


def _one_pass(*, follows: bool = False) -> tuple[int | None, bool]:
    """Take the lock, do what is due and give it back. Returns the exit code and whether lists are left.

    A pass that ``follows`` another and finds the lock taken has nothing to say: whoever has it, or
    the next quarter, goes on.
    """
    left: list[dict[str, Any]] = []
    code = _refresh_under_lock(left, follows=follows)
    return code, bool(left)


def _refresh_under_lock(left: list[dict[str, Any]], *, follows: bool) -> int | None:
    if os.getenv("SMAKO_RECOVERY_READ_ONLY", "").lower() == "true":
        print(json.dumps({"status": "unavailable", "code": "recovery_read_only"}))
        return 3
    started_at = datetime.now(UTC)
    city = os.getenv("REFRESH_CITY", "Lund").strip() or "Lund"
    operations_lock = _operations_lock()
    try:
        operations_lock.acquire()
    except RefreshAlreadyRunningError:
        if follows:
            return None
        completed_at = datetime.now(UTC)
        _write_status(
            {
                "schema_version": "production-refresh-runner-v1",
                "started_at": started_at.isoformat(),
                "completed_at": completed_at.isoformat(),
                "city": city,
                "refresh_exit_code": None,
                "runtime_reload": {
                    "status": "not_attempted",
                    "reason": "operation_lock_held",
                },
                "status": "degraded",
                "exit_code": 2,
            }
        )
        return 2
    demand = os.getenv('DEMAND_REFRESH_ENABLED', 'false').casefold() == 'true'
    try:
        # A lock collision at the daily backup time must not lose a whole day.
        # The existing worker retries under this same lease before source work.
        if demand:
            from deploy.scripts.backup_schedule import run_due_locked
            backup = run_due_locked(now=started_at)
            if backup is not None:
                print(json.dumps({'daily_backup': backup}), flush=True)
        from grocery_data.app.services.municipal_rollout import (
            municipal_environment,
            refresh_scopes,
        )
        scopes = refresh_scopes()
        served = [scope for scope in scopes if scope.get('collected_by') == 'queue']
        scopes = [scope for scope in scopes if scope not in served]
        if scopes or served:
            from grocery_data.app.services.municipal_scheduling import (
                estimate_seconds,
                order_work,
                plan_deadline,
                read_state,
                record_attempt,
                save_state,
            )
            schedule_path = Path(os.environ['PRICE_UNIVERSE_CACHE_ROOT']).parent / 'reports/operations/municipal-schedule.json'
            schedule = read_state(schedule_path)
            planning = []
            for scope in scopes:
                try:
                    with municipal_environment(scope):
                        plan = demand_refresh_plan(now=started_at)
                    planning.append({**scope, 'work_due': plan['work_due'] or bool(plan.get('state', {}).get('pending_runtime')),
                                     'deadline': plan_deadline(plan)})
                except Exception as exc:  # noqa: BLE001 - preserve unknown planning evidence
                    planning.append({**scope, 'work_due': True, 'planning_error': type(exc).__name__})
            scopes = order_work(planning, schedule, now=started_at)
            save_state(schedule_path, schedule)
            window_started = monotonic()
            window = int(os.getenv('MUNICIPAL_REFRESH_WINDOW_SECONDS', '10800'))
            if not 300 <= window <= 10800:
                raise ValueError('municipal run window must be between 300 and 10800 seconds')
            outcomes = []
            for scope in scopes:
                remaining = window - (monotonic() - window_started)
                estimate = estimate_seconds(schedule['jobs'][scope['municipality_code']])
                if remaining < max(300, estimate):
                    outcomes.append({'municipality_code': scope['municipality_code'], 'exit_code': 2,
                                     'status': 'deferred', 'reason': 'run_window', 'estimated_seconds': estimate})
                    continue
                attempt, began = datetime.now(UTC), monotonic()
                if scope['work_due']:
                    record_attempt(schedule, scope['municipality_code'], started=attempt, seconds=0, result=None)
                    save_state(schedule_path, schedule)
                try:
                    with municipal_environment(scope):
                        os.environ['REFRESH_TIMEOUT_SECONDS'] = str(min(7200, int(remaining)))
                        if os.getenv("DEMAND_REFRESH_ENABLED", "false").casefold() == "true":
                            code = _run_demand_locked(operations_lock, started_at=datetime.now(UTC))
                        else:
                            code = _run_locked(operations_lock, started_at=datetime.now(UTC))
                    outcomes.append({"municipality_code": scope["municipality_code"], "city": scope["city"], "exit_code": code})
                except Exception as exc:  # noqa: BLE001 - independent municipal LKG, report only the class
                    outcomes.append({"municipality_code": scope["municipality_code"], "city": scope["city"],
                                     "exit_code": 1, "error_type": type(exc).__name__})
                if scope['work_due']:
                    record_attempt(schedule, scope['municipality_code'], started=attempt,
                        seconds=monotonic() - began, result=outcomes[-1]['exit_code'])
                save_state(schedule_path, schedule)
            outcomes += _refresh_queue_served(operations_lock, served)
            left += [row for row in outcomes if row.get('status') == 'next_pass']
            failed = any(row["exit_code"] not in {0, 2} for row in outcomes)
            code = 1 if failed else 2 if any(row["exit_code"] == 2 for row in outcomes) else 0
            _write_status({"schema_version": "production-refresh-runner-v1",
                           "started_at": started_at.isoformat(), "completed_at": datetime.now(UTC).isoformat(),
                           "status": "failed" if failed else "degraded" if code else "complete",
                           "exit_code": code, "municipalities": outcomes})
            return code
        if os.getenv("DEMAND_REFRESH_ENABLED", "false").casefold() == "true":
            return _run_demand_locked(operations_lock, started_at=started_at)
        return _run_locked(operations_lock, started_at=started_at)
    finally:
        try:
            if demand and not left:
                _tidy()
        finally:
            operations_lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
