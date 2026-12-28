"""Daily local orchestration of the existing validated source relay contract."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

from grocery_data import source_cli
from grocery_data.app.services.durable_files import atomic_write_bytes
from grocery_data.app.services.freshness import price_max_age
from grocery_data.app.services.manual_refresh_operations import (
    RefreshAlreadyRunningError,
    RefreshRunLock,
)
from grocery_data.app.services.source_artifact import verify_source_artifact
from grocery_data.relay_config import RelayTransport, load_transport

# A full municipal import plus managed publication can exceed thirty minutes.
# Reserve the same bound before collection within the existing task window.
ACTIVATION_TIMEOUT_SECONDS = 45 * 60


def _receiver_command(command, *, check, **kwargs):
    try:
        return subprocess.run(command, check=check, **kwargs)
    except subprocess.CalledProcessError as exc:
        # The receiver CLI emits a structured, parameter-free diagnostic chain.
        # Keep it through the SSH boundary; never log arbitrary stderr/stdout.
        try:
            result = json.loads((exc.stdout or "").strip().splitlines()[-1])
            if result.get("status") == "failed" and isinstance(result.get("causes"), list):
                exc.receiver_causes = result["causes"]
        except (ValueError, IndexError, AttributeError):
            pass
        raise


def remote_activate(digest: str, transport: RelayTransport | None = None):
    transport = transport or RelayTransport()
    import re
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid artifact digest")
    result = _receiver_command(
        [
            "ssh",
            "-oBatchMode=yes",
            "-oConnectTimeout=15",
            "-oServerAliveInterval=30",
            "-oServerAliveCountMax=3",
            transport.ssh_host,
            "docker",
            "exec",
            "--user",
            "10001:10001",
            transport.container,
            "python",
            "-m",
            "grocery_data.source_cli",
            "import",
            f"{transport.inbox}/{digest}.smako-source",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=ACTIVATION_TIMEOUT_SECONDS,
    )
    value = json.loads(result.stdout.strip().splitlines()[-1])
    if value.get("activation") not in {"normal_managed_refresh", "already_active", "collected_for_queue"}:
        raise ValueError("server did not confirm active source")
    return {k: value[k] for k in ("activation", "snapshot_id", "universe_id") if k in value}


def transient_retry(action, log, *, delay=sleep):
    for attempt in range(3):
        try:
            return action()
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
            transient = isinstance(exc, subprocess.TimeoutExpired) or exc.returncode == 255
            log(
                "transport_failure",
                attempt=attempt + 1,
                error_type=type(exc).__name__,
                exit_code=exc.returncode
                if isinstance(exc, subprocess.CalledProcessError)
                else None,
                transient=transient,
            )
            if not transient or attempt == 2:
                raise
            delay((30, 120)[attempt])


def run(
    workspace: Path,
    *,
    collect=source_cli.collect,
    push=source_cli.push,
    activate=remote_activate,
    now=None,
    delay=sleep,
    capacity_check=None,
    collection_seconds=7200,
):
    from grocery_data.app.services.campaign_refresh_policy import base_fetch_due, twice_weekly

    now = now or datetime.now(UTC)
    workspace = workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    logs = workspace / "logs"
    logs.mkdir(exist_ok=True)
    log_path = logs / f"{now:%Y%m%dT%H%M%SZ}-{uuid4().hex}.jsonl"
    started = monotonic()

    def log(event, **fields):
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {"at": datetime.now(UTC).isoformat(), "event": event, **fields}, default=str
                )
                + "\n"
            )

    log(
        "task_start",
        expected_daily_time=None if ((workspace / "demand-refresh-enabled").exists() or (workspace / "source-scope.json").exists()) else "01:30",
        schedule_policy="mon_thu" if twice_weekly() else "base_35h" if ((workspace / "demand-refresh-enabled").exists() or (workspace / "source-scope.json").exists()) else "daily",
        schedule_timezone="Europe/Stockholm",
        invocation_kind="scheduled_or_manual_not_inferred",
    )
    try:
        with RefreshRunLock(workspace / "local-workflow.lock"):
            from grocery_data.app.services.willys_municipal_scope import (
                matches_relay_scope,
                relay_municipality,
            )
            municipality = relay_municipality(workspace)
            for old in sorted(logs.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[
                29:
            ]:
                if old != log_path and old.is_file() and not old.is_symlink():
                    old.unlink()
            receipt_path = workspace / "last-success.json"
            receipt = json.loads(receipt_path.read_bytes()) if receipt_path.exists() else {}
            day = now.astimezone(ZoneInfo("Europe/Stockholm")).date().isoformat()
            demand_policy = workspace / "demand-refresh-enabled"
            if receipt.get("municipality_code") != municipality:
                receipt = {}  # Never reuse another scope's success/timer.
            demand_enabled = demand_policy.exists() or municipality is not None
            if twice_weekly():
                stamp = receipt.get('observed_from')
                due = base_fetch_due(datetime.fromisoformat(stamp) if stamp else None, now=now, catch_up=True)
                if due > now:
                    log('not_due', next_fetch_at=due.isoformat(), external_price_requests=0)
                    return 0
            elif demand_enabled and receipt.get("observed_from"):
                observed = datetime.fromisoformat(receipt["observed_from"])
                if now < observed + timedelta(hours=35):
                    log("not_due", next_fetch_at=(observed + timedelta(hours=35)).isoformat(),
                        external_price_requests=0)
                    return 0
            if not demand_enabled and receipt.get("collection_day") == day:
                log("already_delivered", sha256_prefix=receipt["sha256"][:12])
                return 0
            if capacity_check is not None:
                log("receiver_storage_preflight", **capacity_check())
            candidate = None
            # Resume complete unpublished runs; never restamp old observations.
            for path in sorted(
                (workspace / "completed").glob("*.smako-source"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            ):
                try:
                    verified = verify_source_artifact(path, now=now)
                except (ValueError, OSError):
                    log("pending_validation_rejected", artifact_file=path.name)
                    continue
                if not matches_relay_scope(verified.manifest, municipality):
                    continue
                observed = verified.manifest.observed_from
                if verified.artifact_sha256 != receipt.get("sha256") and now - observed < timedelta(
                    hours=24
                ):
                    candidate = path
                    break
            if candidate is None:
                from grocery_data.relay_storage import collection_capacity
                log("storage_preflight", **collection_capacity(workspace))
                log("collection_start")
                result = asyncio.run(collect(SimpleNamespace(workspace=workspace, municipality=municipality,
                                                             collection_seconds=collection_seconds)))
                if result["status"] == "deferred":
                    log("collection_deferred", **result)
                    return 2
                if result["status"] != "complete":
                    raise ValueError("collection did not complete")
                candidate = Path(result["artifact"])
                log(
                    "collection_complete",
                    requests=result["requests"],
                    rows=result["rows"],
                    runtime_seconds=result.get("runtime_seconds"),
                )
            verified = verify_source_artifact(candidate)
            if not matches_relay_scope(verified.manifest, municipality):
                raise ValueError("collected artifact has wrong municipality")
            digest = verified.artifact_sha256
            atomic_write_bytes(workspace / "last-qualified-source.json", json.dumps({
                "sha256": digest, "artifact": str(candidate), "municipality_code": municipality,
                "observed_from": verified.manifest.observed_from.isoformat(),
                "qualified_at": datetime.now(UTC).isoformat(), "publication": "see_last_success_receipt"}).encode())
            log(
                "validation_pass",
                sha256_prefix=digest[:12],
                artifact_file=candidate.name,
                observed_from=verified.manifest.observed_from,
                bytes=candidate.stat().st_size,
            )
            transfer_start = monotonic()
            if capacity_check is not None:
                log("receiver_storage_preflight_before_delivery", **capacity_check())
            transient_retry(
                lambda: push(SimpleNamespace(artifact=candidate, host="smako")), log, delay=delay
            )
            log("upload_pass", seconds=round(monotonic() - transfer_start, 3))
            import_start = monotonic()
            log("server_import_start")
            if capacity_check is not None:
                log("receiver_storage_preflight_before_import", **capacity_check())
            server = transient_retry(lambda: activate(digest), log, delay=delay)
            log("server_activation_pass", seconds=round(monotonic() - import_start, 3), **server)
            observed = verified.manifest.observed_from
            receipt = {
                "sha256": digest,
                "municipality_code": municipality,
                "next_fetch_at": base_fetch_due(observed, now=now).isoformat(),
                "artifact": str(candidate),
                "collection_day": observed.astimezone(ZoneInfo("Europe/Stockholm"))
                .date()
                .isoformat(),
                "observed_from": observed.isoformat(),
                "completed_at": datetime.now(UTC).isoformat(),
                "server": server,
            }
            atomic_write_bytes(
                receipt_path,
                json.dumps(receipt).encode(),
                validator=lambda p: json.loads(p.read_bytes()),
            )
            log("task_success", sha256_prefix=digest[:12])
            return 0
    except RefreshAlreadyRunningError:
        log("already_running")
        return 0
    except Exception as exc:  # noqa: BLE001 - redact at the operator boundary
        from grocery_data.app.services.failure_diagnostics import failure_details
        log("task_failed", error_type=type(exc).__name__, causes=failure_details(exc),
            storage=getattr(exc, "storage_status", None) or
                (exc.status() if hasattr(exc, "preflight") else None))
        return REFUSED if _refused(exc) else 1
    finally:
        log("task_end", seconds=round(monotonic() - started, 3))


REFUSED = 3  # The shop answered with 401, 403 or 429: no quick retry.


def _refused(exc):
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if getattr(getattr(exc, "raw", None), "http_status", None) in {401, 403, 429} or "challenge" in str(exc).casefold():
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--municipalities", action="store_true", help="Run registered municipal scopes sequentially; workspace is their shared parent")
    args = parser.parse_args()
    transport = load_transport(args.config)
    from grocery_data.relay_storage import configure_storage, receiver_capacity
    configure_storage(args.workspace)
    if args.municipalities:
        return run_municipalities(args.workspace, transport)
    return run(args.workspace,
        push=lambda a: source_cli.push(SimpleNamespace(
            artifact=a.artifact, host=transport.ssh_host, transport=transport)),
        activate=lambda digest: remote_activate(digest, transport),
        capacity_check=lambda: receiver_capacity(transport, args.workspace))


def queue_transport(transport):
    """Deliveries for the queue have their own folder: the nightly job imports whatever is in the ordinary one."""
    return replace(transport, inbox=transport.inbox.rpartition("/")[0] + "/queued")


def registered_scopes(transport):
    """The live municipalities, and those the server's collection queue waits for."""
    command = ["ssh", "-oBatchMode=yes", "-oConnectTimeout=15", transport.ssh_host,
               "docker", "exec", "--user", "10001:10001", transport.container,
               "python", "-m", "grocery_data.municipal_cli", "relay-scopes"]
    try:
        proc = _receiver_command([*command, "--queued"], capture_output=True, text=True, check=True, timeout=30)
    except subprocess.CalledProcessError as exc:
        if exc.returncode != 2:  # 2: a server from before the queue took deliveries.
            raise
        proc = _receiver_command(command, capture_output=True, text=True, check=True, timeout=30)
    return json.loads(proc.stdout.strip().splitlines()[-1])["municipalities"]


def run_municipalities(workspace, transport, *, scopes=None, run_scope=run, budget_seconds=10200):
    """Use the server's one registry; each municipality keeps its own receipts."""
    from grocery_data.app.domain.municipality import municipality_name
    from grocery_data.app.services.campaign_refresh_policy import (
        base_fetch_due,
        failure_retry_at,
        twice_weekly,
    )
    from grocery_data.app.services.willys_municipal_scope import relay_municipality
    from grocery_data.relay_storage import receiver_capacity

    if scopes is None:
        scopes = registered_scopes(transport)
    codes = [scope["municipality_code"] for scope in scopes]
    queued = {scope["municipality_code"] for scope in scopes if scope.get("queued")}
    if not codes or len(set(codes)) != len(codes):
        raise ValueError("no unique enabled municipal relay scopes")
    for code in codes:
        municipality_name(code)
    workspace = Path(workspace).resolve()
    outcomes = []
    with RefreshRunLock(workspace / "municipal-relay.lock"):
        from grocery_data.app.services.municipal_scheduling import (
            mark_squeezed,
            order_work,
            read_state,
            record_attempt,
            save_state,
        )
        journal = workspace / "municipal-schedule.json"
        state = read_state(journal)
        started = monotonic()
        items, live_again_soon = [], False
        now = datetime.now(UTC)
        for code in codes:
            receipt = read_state(workspace / ("municipality-" + code) / "last-success.json")
            observed = receipt.get("observed_from") if receipt.get("municipality_code") == code else None
            stamp = datetime.fromisoformat(observed) if observed else None
            retry = state.get("jobs", {}).get(code, {}).get("retry_at")
            waiting = bool(twice_weekly() and retry and datetime.fromisoformat(retry) > now)
            live_again_soon |= waiting and code not in queued and datetime.fromisoformat(retry) < now + timedelta(hours=2)
            items.append({"municipality_code": code,
                "work_due": not waiting and base_fetch_due(stamp, now=now, catch_up=True) <= now if twice_weekly() else not stamp or now >= stamp + timedelta(hours=35),
                "deadline": (stamp + price_max_age()).isoformat() if stamp else None})
        ordered = order_work(items, state, now=now)
        # The municipalities people use come first, whatever waited the longest.
        ordered.sort(key=lambda item: item["municipality_code"] in queued)
        paused = state.get("queue_paused_until")
        paused = bool(paused and datetime.fromisoformat(paused) > now)
        save_state(journal, state)
        for item in ordered:
            code = item["municipality_code"]
            if code in queued and (paused or live_again_soon):  # Never risk or delay the live ones' next try.
                outcomes.append({**item, "exit_code": 0, "status": "refused_by_the_shop" if paused else "live_municipality_retries_soon"})
                continue
            remaining = budget_seconds - (monotonic() - started)
            if not item["work_due"]:
                outcomes.append({**item, "exit_code": 0, "status": "not_due"})
                continue
            if remaining < ACTIVATION_TIMEOUT_SECONDS + 600:
                outcomes.append({**item, "exit_code": 0 if code in queued else 2, "status": "deferred", "reason": "run_window"})
                mark_squeezed(state, code, True)
                save_state(journal, state)
                continue
            ran_first = not any(row.get("status") != "not_due" for row in outcomes)
            scope_root = workspace / ("municipality-" + code)
            scope_root.mkdir(parents=True, exist_ok=True)
            if scope_root.is_symlink() or not scope_root.resolve().is_relative_to(workspace):
                raise ValueError("relay municipal workspace escaped its data root")
            relay_municipality(scope_root, code)
            attempt, began = datetime.now(UTC), monotonic()
            record_attempt(state, code, started=attempt, seconds=0, result=None)
            save_state(journal, state)  # A killed task must still yield the next fair turn.
            # Reserve transport/import time within the existing three-hour task.
            to = queue_transport(transport) if code in queued else transport
            result = run_scope(scope_root, collection_seconds=min(7200, remaining - ACTIVATION_TIMEOUT_SECONDS),
                push=lambda a, to=to: source_cli.push(SimpleNamespace(artifact=a.artifact, host=to.ssh_host, transport=to)),
                activate=lambda digest, to=to: remote_activate(digest, to),
                capacity_check=lambda root=scope_root: receiver_capacity(transport, root))
            outcomes.append({"municipality_code": code, "exit_code": result})
            record_attempt(state, code, started=attempt, seconds=monotonic() - began, result=result)
            # Collection deferred for time (2) after a peer used the window:
            # the scope was starved, not served, so it goes first next run.
            mark_squeezed(state, code, result == 2 and not ran_first)
            job = state["jobs"][code]
            if result in {0, 2}:  # Deferred work has its pages saved and goes on at the next start.
                job.pop("failures", None)
                job.pop("retry_at", None)
            else:
                job["failures"] = job.get("failures", 0) + 1
                job["retry_at"] = failure_retry_at(datetime.now(UTC), job["failures"], blocked=result == REFUSED).isoformat()
                if result == REFUSED:  # The shop has said no to this computer, not to one municipality.
                    paused, state["queue_paused_until"] = True, job["retry_at"]
            save_state(journal, state)
        atomic_write_bytes(workspace / "municipal-relay-status.json", json.dumps({
            "checked_at": datetime.now(UTC).isoformat(), "municipalities": outcomes}).encode())
    return int(any(row["exit_code"] for row in outcomes))


if __name__ == "__main__":
    raise SystemExit(main())
