"""Choose what the collection queue fetches, and see how far it has come.

    python -m grocery_data.collection_queue_cli largest
    python -m grocery_data.collection_queue_cli enable --largest 40 --lane hemkop
    python -m grocery_data.collection_queue_cli enable --municipality 1480
    python -m grocery_data.collection_queue_cli pause --lane hemkop
    python -m grocery_data.collection_queue_cli status

Nothing is fetched by these commands. ``unit`` is the queue's own step (one shop or one
municipality's campaigns) and only runs inside a chain's folder.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime

from grocery_data.app.domain.municipality import municipality_name
from grocery_data.app.services import collection_queue as cq
from grocery_data.app.services.coop_webshop_review import not_reviewed

# Words the source jobs use when a shop's site has refused us.
REFUSED = ("access_stop", "accesschallenge", "access_challenge", "ratelimitstop", "blocked", "forbidden")
# Smako's own words for what it could not read or use: an X:-tra flyer that is missing or cannot
# be read, or rows it would not take. The row's own reason and error type still tell a real refusal.
NOT_REFUSED = {"blocked_publication", "blocked_or_incomplete_publications", "blocked_layout_or_shared_evidence",
               "blocked_import", "blocked_projection"}
GOOD = {"success", "approved", "partial_candidate", "confirmed_no_qualified_rows", "partial_text_candidate", "partial_offers_retained_full_lkg",
        "temporarily_closed", "leaflet_only"}


def live_codes() -> set[str]:
    """Municipalities the ordinary refresh collects itself; the queue leaves them alone."""
    from grocery_data.app.services.municipal_rollout import refresh_scopes

    return {scope["municipality_code"] for scope in refresh_scopes() if scope.get("collected_by") != "queue"}


def served_codes() -> set[str]:
    """Live municipalities that the queue goes on collecting (queue_served.py)."""
    from grocery_data.app.services.municipal_rollout import refresh_scopes

    return {scope["municipality_code"] for scope in refresh_scopes() if scope.get("collected_by") == "queue"}


def lists_not_built() -> dict[str, dict]:
    """Live municipalities whose latest price list did not pass, so an older one is still shown."""
    from grocery_data.app.services.municipal_rollout import refresh_scopes, scoped_environment

    rows = {}
    for scope in refresh_scopes():
        if scope.get("collected_by") != "queue":
            continue
        state = cq.read_json(scoped_environment(scope)["DEMAND_REFRESH_STATE_PATH"], {})
        if state.get("failures"):
            rows[scope["municipality_code"]] = {key: state.get(key) for key in ("failures", "retry_at", "last_success_at")}
    return rows


def refused(value) -> bool:
    """Looks at what the job said, not at the names of its fields."""
    if isinstance(value, dict):
        return any(refused(row) for row in value.values())
    if isinstance(value, list | tuple):
        return any(refused(row) for row in value)
    return isinstance(value, str) and value not in NOT_REFUSED and any(word in value.casefold() for word in REFUSED)


def judge(result: dict) -> dict:
    """ok when the store list was read and at least half the shops answered (or there are no shops).

    Otherwise the municipality is tried again soon; the source job then asks only the shops that failed.
    """
    status = str(result.get("status", ""))
    outcomes = result.get("outcomes") or {}
    rows = [str(row.get("status", "")) for row in outcomes.values() if isinstance(row, dict)]
    good = sum(row in GOOD for row in rows)
    bad = status == "disabled" or "failed" in status or good * 2 < len(rows)
    summary = {"job_status": status, "shops": len(rows), "shops_ok": good,
               "answers": {str(shop): row.get("status") in GOOD for shop, row in outcomes.items() if isinstance(row, dict)},
               "shop_errors": sorted({str(row.get("cause") or row.get("error_type") or row.get("reason") or row.get("status") or "")[:120] for row in outcomes.values()
                                      if isinstance(row, dict) and row.get("status") not in GOOD} - {""})}
    if "selected_shops" in result:
        summary["selected_shops"] = [str(shop) for shop in result["selected_shops"]]
    stopped = refused({k: v for k, v in result.items() if k in {"status", "outcomes", "error_type"}})
    return {"status": "blocked" if stopped else "failed" if bad else "ok", "facts": summary}


async def take_in(code: str, artifact) -> dict:
    """The same checks as a live delivery: the file is verified again from its own raw pages."""
    from pathlib import Path

    from sqlalchemy import func, select

    from grocery_data.app.services.raw_storage import FilesystemRawSnapshotStore
    from grocery_data.app.services.snapshot_manager import SnapshotManager
    from grocery_data.app.services.source_artifact import (
        import_source_candidate,
        verify_source_artifact,
    )
    from grocery_data.app.storage import create_database_engine, create_session_factory
    from grocery_data.app.storage.models import ProductModel

    manifest = verify_source_artifact(artifact).manifest
    area = manifest.source_scope.geographic_area
    if area.mode != "municipality" or area.municipality_code != code:
        raise ValueError("the delivery belongs to another municipality")
    engine = create_database_engine(os.environ["GROCERY_DATABASE_URL"])
    try:
        factory = create_session_factory(engine)
        result = await import_source_candidate(artifact, factory, FilesystemRawSnapshotStore(Path(os.environ["GROCERY_RAW_SNAPSHOT_ROOT"])))
        manager = SnapshotManager(factory)
        snapshot = manager.get(result["snapshot_id"])
        if snapshot.state != "promoted":
            manager.promote(snapshot.id)
        with factory() as session:
            rows = session.scalar(select(func.count()).select_from(ProductModel).where(ProductModel.catalog_snapshot_id == snapshot.id))
    finally:
        engine.dispose()
    return {"status": "ok", "facts": {"snapshot_id": result["snapshot_id"], "import": result.get("status", "imported"),
                                      "products": rows, "shops": len(manifest.context_ids), "observed_from": manifest.observed_from.isoformat()}}


async def run_unit(lane: str, code: str, shop: str | None, artifact: str | None = None) -> dict:
    """Runs with lane_environment() already set; see deploy/scripts/run_municipal_collection.py."""
    if os.environ.get("MUNICIPAL_QUEUE_LANE") != lane or os.environ.get("MUNICIPAL_REFRESH_SCOPE") != code:
        raise RuntimeError("a queue step only runs in its own chain's folder")
    from pathlib import Path

    from sqlalchemy.engine import make_url

    from grocery_data.app.storage import create_database_engine, create_schema
    from grocery_data.app.storage.database import enable_live_sqlite_readers

    url = os.environ["GROCERY_DATABASE_URL"]
    Path(make_url(url).database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_database_engine(url)
    create_schema(engine)
    engine.dispose()
    enable_live_sqlite_readers(Path(make_url(url).database))  # The live site may read a catalogue while the next is written.
    city = municipality_name(code)
    if (lane in cq.DELIVERED) != bool(artifact):
        raise RuntimeError("a delivered chain is taken in from its file, and no other is")
    if artifact:
        return await take_in(code, Path(artifact))
    if shop:
        from grocery_data.__main__ import _run_collect_all

        report, exit_code = await _run_collect_all(argparse.Namespace(
            city=[city], chain=[lane], context_store_id=shop, no_promote=False))
        rows = [row for row in report.get("results", []) if row.get("context_store_id") == shop]
        ok = exit_code == 0 and any(row.get("promoted") for row in rows)
        facts = {"products": max((row.get("products") or 0 for row in rows), default=0),
                 "requests": sum(row.get("requests") or 0 for row in rows),
                 "reasons": sorted({str(row.get("error_type") or row.get("reason") or row.get("status") or "")[:80] for row in rows})}
        if facts["reasons"] == ["HemkopNoOnlineCatalogFetchError"]:  # An answer, not a failure: asked again next round.
            return {"status": "ok", "facts": {**facts, "no_online_catalog": True}}
        return {"status": "ok" if ok else "blocked" if refused(rows) else "failed", "facts": facts}
    if lane == "hemkop":
        from grocery_data.app.services.hemkop_municipal_job import run_source_job
        return judge(await run_source_job(city=city))
    if lane == "coop":
        from grocery_data.app.services.coop_offer_job import run_offer_job
        return judge(await run_offer_job())
    if lane == "ica_offers":
        from grocery_data.app.services.ica_offer_job import run_structured_offer_job
        return judge(await run_structured_offer_job(city=city, root=Path(os.environ["ICA_STRUCTURED_OFFERS_ROOT"])))
    from importlib import import_module

    job = {"citygross": "citygross_municipal_job", "lidl": "lidl_municipal_job", "willys_flyer": "willys_flyer_job"}[lane]
    return judge(await import_module(f"grocery_data.app.services.{job}").run_source_job())


def tidy() -> dict:
    """The live site's own retention, inside one chain's folder: old rounds go, current prices stay."""
    if not os.environ.get("MUNICIPAL_QUEUE_LANE"):
        raise RuntimeError("tidy only runs in a chain's folder")
    from pathlib import Path

    from sqlalchemy.engine import make_url

    from deploy.scripts.municipal_retention import maintain as attempts
    from grocery_data.app.services.snapshot_retention import maintain as snapshots

    now, universe, rows = datetime.now(UTC), Path(os.environ["PRICE_UNIVERSE_CACHE_ROOT"]), {}
    universe.mkdir(parents=True, exist_ok=True)
    raw = Path(os.environ["GROCERY_RAW_SNAPSHOT_ROOT"])
    raw.mkdir(parents=True, exist_ok=True)
    for name, work in (("snapshots", lambda: snapshots(make_url(os.environ["GROCERY_DATABASE_URL"]).database, raw,
                                                       universe=universe, operations=universe.parent / "reports/operations", now=now, apply=True)),
                       ("attempts", lambda: attempts(now=now, apply=True))):
        try:
            rows[name] = work()["reclaimable_bytes"]
        except Exception as exc:  # noqa: BLE001 - nothing is removed when the references are unclear
            rows[name] = type(exc).__name__
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("largest")
    commands.add_parser("status")
    for name in ("enable", "pause"):
        change = commands.add_parser(name)
        change.add_argument("--largest", type=int, default=0, help="the N largest municipalities")
        change.add_argument("--municipality", action="append", default=[], help="four-digit SCB code")
        change.add_argument("--lane", action="append", default=[], choices=sorted(cq.LANES))
    commands.add_parser("tidy")
    step = commands.add_parser("unit")
    step.add_argument("--lane", required=True, choices=sorted(cq.LANES))
    step.add_argument("--municipality", required=True)
    step.add_argument("--shop")
    step.add_argument("--artifact", help="the file the owner's computer delivered")
    args = parser.parse_args(argv)
    if args.command == "largest":
        print(json.dumps(cq.largest_municipalities(), ensure_ascii=False))
        return 0
    if args.command == "tidy":
        print(json.dumps(tidy()))
        return 0
    if args.command == "unit":
        try:
            result = asyncio.run(run_unit(args.lane, args.municipality, args.shop, args.artifact))
        except Exception as exc:  # noqa: BLE001 - the queue records the class only and goes on
            result = {"status": "blocked" if refused(type(exc).__name__) else "failed", "facts": {"error_type": type(exc).__name__}}
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["status"] == "ok" else 2
    root = cq.queue_root()
    if args.command in {"enable", "pause"}:
        ranked = {row["municipality_code"]: row for row in cq.chosen_municipalities()}
        chosen = [*list(ranked)[:args.largest], *args.municipality]
        if not chosen and not args.lane:
            parser.error("choose --largest, --municipality or --lane")
        if unknown := [code for code in chosen if code not in ranked]:
            parser.error(f"not among the 40 largest or in Stockholms län: {', '.join(unknown)}")
        queue, on = cq.read_queue(root), args.command == "enable"
        for code in chosen:
            row = ranked[code]
            queue["municipalities"].setdefault(code, {"postal_code": row["postal_code"], "rank": row["rank"]})["enabled"] = on
        queue["lanes"] = sorted(set(queue["lanes"]) | set(args.lane) if on else set(queue["lanes"]) - set(args.lane))
        cq.write_json(root / "queue.json", queue)
        cq.read_queue(root)
    report = cq.status_report(root, live_codes(), now=datetime.now(UTC))
    # Also a shop that has opened since: nobody has looked up its webshop yet (municipal_cli coop-webshops).
    waiting = {code: names for code in sorted({*report["municipalities"], *report["live_elsewhere"]}) if (names := not_reviewed(code))}
    print(json.dumps({**report, "coop_shops_not_reviewed": waiting, "lists_not_built": lists_not_built()}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
