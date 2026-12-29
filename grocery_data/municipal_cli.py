"""Register a municipality for the ordinary shared refresh operation."""
import argparse
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

from grocery_data.app.services.municipal_rollout import add_municipality, refresh_scopes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add")
    add.add_argument("--municipality", required=True)
    add.add_argument("--postal-code", required=True, help="Unique five-digit build scope; municipality controls store membership")
    add.add_argument("--dry-run", action="store_true")
    add.add_argument("--collected-by", choices=["queue"], help="the collection queue goes on fetching its prices")
    add.add_argument("--capacity-evidence", type=Path, help="Measured complete pilot JSON, required for a new active municipality")
    capacity = commands.add_parser("capacity")
    capacity.add_argument("--municipality", required=True)
    capacity.add_argument("--postal-code", required=True)
    capacity.add_argument("--capacity-evidence", type=Path, required=True)
    capacity.add_argument("--collected-by", choices=["queue"])
    commands.add_parser("list")
    relay = commands.add_parser("relay-scopes")
    relay.add_argument("--queued", action="store_true", help="also those that are only in the collection queue")
    handover = commands.add_parser("handover", help="move what the collection queue has fetched to the live site, before 'add'")
    handover.add_argument("--municipality", required=True)
    handover.add_argument("--apply", action="store_true", help="without it nothing is changed, only shown")
    args = parser.parse_args(argv)
    if args.command == "handover":
        return _handover(args)
    if args.command in {"list", "relay-scopes"}:
        scopes = refresh_scopes()
        if args.command == "relay-scopes":
            scopes = [{"municipality_code": s["municipality_code"], "city": s["city"]}
                      for s in scopes if "willys" in s["sources"] and s.get("collected_by") != "queue"]
            if args.queued:
                from grocery_data.app.domain.municipality import municipality_name
                from grocery_data.app.services import collection_queue as cq
                from grocery_data.collection_queue_cli import live_codes

                # A round on the owner's computer takes up to three hours and ends with a delivery.
                if not cq.quiet_until(datetime.now(UTC), seconds=3 * 3600):
                    scopes += [{"municipality_code": code, "city": municipality_name(code), "queued": True}
                               for code in cq.awaited_deliveries(cq.queue_root(), "willys", live_codes())]
        print(json.dumps({"municipalities": scopes}, ensure_ascii=False))
        return 0
    if args.command == 'capacity':
        report = _capacity(args)
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report['status'] == 'PASS' else 2
    if args.dry_run:
        result = add_municipality(args.municipality, args.postal_code, collected_by=args.collected_by)
    else:
        from deploy.scripts.run_daily_refresh import _operations_lock
        with _operations_lock():
            from grocery_data.app.services.municipal_rollout import read_registry
            if args.municipality not in read_registry().get('refresh_scopes', {}):
                report = _capacity(args)
                if report['status'] != 'PASS':
                    print(json.dumps(report, ensure_ascii=False))
                    return 2
            result = add_municipality(args.municipality, args.postal_code, collected_by=args.collected_by, persist=True)
    print(json.dumps({"persisted": not args.dry_run, "registry": result,
                      "price_collection": "next_ordinary_refresh", "publication": "not_yet_verified"}, ensure_ascii=False))
    return 0


def _handover(args):
    from contextlib import ExitStack

    from grocery_data.app.services import collection_queue as cq
    from grocery_data.app.services import queue_handover
    from grocery_data.collection_queue_cli import live_codes

    root, code = cq.queue_root(), args.municipality
    if not args.apply:
        print(json.dumps({"applied": False, **queue_handover.survey(root, code)}, ensure_ascii=False))
        return 0
    from deploy.scripts.run_daily_refresh import _operations_lock
    from grocery_data.app.services.manual_refresh_operations import (
        RefreshAlreadyRunningError,
        RefreshRunLock,
    )

    with ExitStack() as locks:
        try:
            locks.enter_context(_operations_lock())
            for lane in cq.LANES:
                (root / lane).mkdir(parents=True, exist_ok=True)
                locks.enter_context(RefreshRunLock(root / lane / ("delivery.lock" if lane in cq.DELIVERED else "lane.lock")))
        except RefreshAlreadyRunningError:
            print(json.dumps({"applied": False, "reason": "a_collection_is_running", "what_to_do": "pause the queue's lanes and try again"}))
            return 2
        try:
            result = queue_handover.hand_over(root, code, live_codes=live_codes())
        except queue_handover.HandoverError as exc:
            print(json.dumps({"applied": False, "reason": str(exc)}, ensure_ascii=False))
            return 2
    print(json.dumps({"applied": True, **result, "next": "municipal_cli add"}, ensure_ascii=False))
    return 0


def _capacity(args):
    from grocery_data.app.services.municipal_capacity import capacity_report
    from grocery_data.app.services.municipal_rollout import SOURCES, registry_path

    evidence = json.loads(args.capacity_evidence.read_bytes()) if args.capacity_evidence else {}
    return capacity_report(evidence, municipality=args.municipality, postal_code=args.postal_code,
                           sources=SOURCES, collected_by=args.collected_by, free_bytes=shutil.disk_usage(registry_path().parent).free)


if __name__ == "__main__":
    raise SystemExit(main())
