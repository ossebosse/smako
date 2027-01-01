"""Collect prices for municipalities that are not published yet, one queue per chain.

Owner request 2026-12-26: make it possible to start collecting for the 40 largest
municipalities. The ordinary refresh collects, builds a price list and loads it in the
app, one municipality at a time under one lock; the server has memory for the price
lists of a few municipalities only. This queue does the first step alone:

* Every chain has its own folder with its own database, raw files, registry and locks.
  Nothing here reads or writes the live municipalities' data, and no price list is
  built, so neither the app's memory nor the nightly refresh is affected.
* Chains run side by side. Within a chain one shop is fetched at a time by the same
  connectors, with their request rates, robots rules and quality limits.
* A shop is collected once every seven days, spread over the week.
* A municipality can be live and still be collected here (queue_served.py): then its
  campaigns are fetched every morning and its full catalogues from the night to Monday.

The queue is off until ``MUNICIPAL_QUEUE_ENABLED=true`` and somebody has enabled both a
chain and a municipality in ``queue.json`` (see grocery_data/collection_queue_cli.py).
"""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy.engine import make_url

from grocery_data.app.domain.municipality import municipality_name
from grocery_data.app.services.area_membership import _key
from grocery_data.app.services.durable_files import atomic_write_bytes

SCHEMA = "municipal-collection-queue-v1"
STOCKHOLM = ZoneInfo("Europe/Stockholm")
# lane -> sources in municipal_rollout. ICA's full catalogue comes from Primat; here ICA
# contributes its campaigns.
LANES = {"hemkop": ("hemkop",), "coop": ("coop", "xtra"), "citygross": ("citygross",),
         "lidl": ("lidl",), "willys_flyer": ("willys",), "ica_offers": ("ica",), "willys": ("willys",)}
# Willys' full catalogue is fetched on the owner's computer (grocery_data/local_relay.py) and
# delivered here, a whole municipality at a time. The server never asks Willys for it.
DELIVERED = frozenset({"willys"})
SOURCE_ROOTS = {"COOP_MUNICIPAL_OFFERS_ROOT": "coop-municipal", "ICA_STRUCTURED_OFFERS_ROOT": "ica-structured",
                "HEMKOP_MUNICIPAL_ROOT": "hemkop-municipal", "LIDL_MUNICIPAL_ROOT": "lidl-municipal",
                "CITYGROSS_MUNICIPAL_ROOT": "citygross-municipal", "WILLYS_FLYER_ROOT": "willys-flyer"}
ROUND = timedelta(days=7)
# The live municipalities have the shops to themselves. The night to Monday they collect
# every base price (03:17). Other nights only their campaigns, from 05:17: on 2026-12-27 the
# shops were asked until about 05:55 and the rest of the morning was price building, which
# runs beside the queue. Owner decision 2026-12-27: a short pause is enough those nights.
QUIET_MONDAY, QUIET_OTHER_DAYS = (time(2, 30), time(6, 45)), (time(5, 0), time(6, 0))
UNIT_SECONDS = {"stores": 600, "offers": 1800, "shop": 2400}
UNIT_TIMEOUT_SECONDS = 3 * 3600


@lru_cache(maxsize=1)
def _ranked() -> dict:
    return json.loads((Path(__file__).parent / "fixtures/largest_municipalities_2026.json").read_text(encoding="utf-8"))


def largest_municipalities() -> tuple[dict, ...]:
    return tuple(_ranked()["municipalities"])


def chosen_municipalities() -> tuple[dict, ...]:
    """The 40 largest, then the rest of Stockholms län (owner decision 2026-12-29)."""
    return (*_ranked()["municipalities"], *_ranked()["rest_of_stockholms_lan"])


def queue_root(environment=None) -> Path:
    env = os.environ if environment is None else environment
    if env.get("MUNICIPAL_QUEUE_ROOT"):
        return Path(env["MUNICIPAL_QUEUE_ROOT"])
    return Path(make_url(env["GROCERY_DATABASE_URL"]).database).parent / "municipal-queue"


def read_json(path, default):
    path = Path(path)
    return json.loads(path.read_bytes()) if path.exists() else default


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, json.dumps(value, ensure_ascii=False, sort_keys=True).encode())


def read_queue(root) -> dict:
    queue = read_json(Path(root) / "queue.json", {"schema": SCHEMA, "lanes": [], "municipalities": {}})
    if queue.get("schema") != SCHEMA or set(queue["lanes"]) - set(LANES):
        raise ValueError("unsupported municipal collection queue")
    postals = set()
    for code, row in queue["municipalities"].items():
        municipality_name(code)
        postal = row.get("postal_code")
        if not isinstance(postal, str) or len(postal) != 5 or not postal.isdigit() or postal in postals:
            raise ValueError("queued municipality needs its own five-digit postal code")
        if not isinstance(row.get("enabled"), bool):
            raise TypeError("queued municipality enabled must be boolean")
        postals.add(postal)
    return queue


def queued_municipalities(queue, live_codes) -> list[str]:
    """In the order they were ranked; a live municipality is collected by the ordinary refresh."""
    rows = queue["municipalities"]
    return [code for code in sorted(rows, key=lambda c: (rows[c].get("rank", 10_000), c))
            if rows[code]["enabled"] and code not in live_codes]


def write_lane_registry(root, lane, queue, codes) -> Path:
    """The chain's own registry: the ordinary jobs read their municipality from it."""
    path = Path(root) / lane / "municipal-collection-scopes.json"
    write_json(path, {"schema": "municipal-collection-scopes-v1",
                      "cities": {_key(municipality_name(code)): code for code in codes},
                      "refresh_scopes": {code: {"postal_code": queue["municipalities"][code]["postal_code"], "enabled": True,
                                                "sources": list(LANES[lane]), "required_context_ids": []} for code in codes}})
    return path


def without_live_paths(env) -> dict[str, str]:
    """Drop every setting that points into the live site's data, also ones added later."""
    database = Path(make_url(env["GROCERY_DATABASE_URL"]).database)
    live = {database.parent, *(Path(env[name]) for name in ("GROCERY_RAW_SNAPSHOT_ROOT", "PRICE_UNIVERSE_CACHE_ROOT") if env.get(name))}
    if env.get("PRICE_UNIVERSE_CACHE_ROOT"):
        live.add(Path(env["PRICE_UNIVERSE_CACHE_ROOT"]).parent / "reports")
    texts = {path.as_posix().casefold() for path in live}
    return {name: value for name, value in env.items()
            if not any(text in value.replace("\\", "/").casefold() for text in texts)}


def lane_environment(root, lane, code, *, environment=None, shop=None, live=False) -> dict[str, str]:
    """Every path a job can write to is inside the chain's own folder."""
    from grocery_data.app.services.coop_refresh_configuration import (
        COOP_VERIFIED_ONLINE_CONTEXT_IDS,
    )
    from grocery_data.app.services.municipal_rollout import scoped_environment

    base = Path(root).resolve() / lane
    env = without_live_paths(dict(os.environ if environment is None else environment))
    for name in ("REFRESH_PARENT_LOCK_NONCE", "COOP_MUNICIPAL_INVENTORY", "HEMKOP_STORE_EXTERNAL_IDS"):
        env.pop(name, None)
    env.update({name: str(base / folder) for name, folder in SOURCE_ROOTS.items()})
    env.update(
        GROCERY_DATABASE_URL="sqlite+pysqlite:///" + (base / "grocery_data.sqlite").as_posix() + "?timeout=30",
        GROCERY_RAW_SNAPSHOT_ROOT=str(base / "raw_snapshots"),
        PRICE_UNIVERSE_CACHE_ROOT=str(base / "price_universes"),
        REFRESH_REPORT_DIR=str(base / "reports/refresh"),
        MUNICIPAL_COLLECTION_SCOPE_PATH=str(base / "municipal-collection-scopes.json"),
        # The queue decides when. For a municipality that is live the jobs count mornings, as the
        # ordinary refresh does, but the queue has the whole day to come round to each.
        PRICE_COLLECTION_CADENCE="mon_thu" if live else "legacy",
        COLLECTION_WINDOW_HOURS="24" if live else "3",
        # Only webshops the owner has approved one by one are ever in this set.
        COOP_ONLINE_CONTEXT_IDS=",".join(sorted(COOP_VERIFIED_ONLINE_CONTEXT_IDS)),
        MUNICIPAL_QUEUE_LANE=lane,
    )
    scope = {"municipality_code": code, "city": municipality_name(code), "postal_code": read_queue(root)["municipalities"][code]["postal_code"],
             "sources": list(LANES[lane]), "required_context_ids": []}
    env = scoped_environment(scope, env)
    env["WILLYS_FLYER_ENABLED"] = str(lane == "willys_flyer").lower()
    if lane == "hemkop":  # One shop at a time; empty means none.
        env["MUNICIPAL_HEMKOP_DUE_STORE_IDS"] = shop or ""
    return env


def online_shops(root, lane, code) -> list[str]:
    """Shops with a full catalogue of their own, from the chain's official store list."""
    if lane == "hemkop":
        from grocery_data.app.services.area_membership import approved_municipal_stores

        state = read_json(Path(root) / lane / "hemkop-municipal" / code / "source-state.json", {})
        if not state.get("inventory"):
            return []
        return sorted(identity for identity, store in approved_municipal_stores(state["inventory"]).items()
                      if store.online_shopping is True)
    if lane == "coop":
        from grocery_data.app.domain.coop_syd_base import webshops

        return list(webshops(code))
    return []


def nothing_to_deliver(root, lane, code) -> bool:
    """The chain's official store list has no shop with a catalogue online in this municipality.

    Solna, 2026-12-28: its only Willys has a leaflet and no online shop, so the owner's
    computer failed there at every start. The leaflet round keeps the list up to date. No
    list yet means that nobody knows, and then the computer asks.
    """
    if lane != "willys":
        return False
    state = read_json(Path(root) / "willys_flyer" / SOURCE_ROOTS["WILLYS_FLYER_ROOT"] / code / "source-state.json", {})
    stores = state.get("inventory", {}).get("stores")
    return bool(stores) and not any(row.get("online_collection_selected", True) for row in stores)


def awaited_deliveries(root, lane, live_codes) -> list[str]:
    """Municipalities whose catalogue the owner's computer should fetch for the queue."""
    queue = read_queue(root)
    if os.getenv("MUNICIPAL_QUEUE_ENABLED", "false").casefold() != "true" or lane not in DELIVERED or lane not in queue["lanes"]:
        return []
    return [code for code in queued_municipalities(queue, live_codes) if not nothing_to_deliver(root, lane, code)]


def units(root, lane, codes) -> list[dict]:
    """What a round consists of: the store list and campaigns first, then each full catalogue."""
    if lane in DELIVERED:
        return [{"id": code, "municipality_code": code, "kind": "delivery", "shop": None} for code in codes
                if not nothing_to_deliver(root, lane, code)]
    first = "stores" if lane == "hemkop" else "offers"
    rows = [{"id": code, "municipality_code": code, "kind": first, "shop": None} for code in codes]
    return rows + [{"id": f"{code}:{shop}", "municipality_code": code, "kind": "shop", "shop": shop}
                   for code in codes for shop in online_shops(root, lane, code)]


def rounds(kind, now) -> tuple[datetime, datetime]:
    """When the last and the next round of a live municipality begin, at the ordinary refresh's own times."""
    from grocery_data.app.services.campaign_refresh_policy import (
        collection_slots,
        daily_offer_slots,
    )

    return collection_slots(now, frozenset({0})) if kind == "shop" else daily_offer_slots(now)


def due_units(rows, state, *, now, live=frozenset()) -> list[dict]:
    """Store lists and campaigns before full catalogues: they are short and change daily.

    Within each: never collected first, in the municipalities' order; then the oldest.
    Failures wait their turn. ``live``: municipalities with a round every morning.
    """
    done = state.get("units", {})

    def due_at(row):
        unit = done.get(row["id"], {})
        again = datetime.fromisoformat(unit["next_attempt_at"]) if unit.get("next_attempt_at") else None
        if not unit.get("last_success_at") or (again and unit.get("failures")):
            return again or datetime.min.replace(tzinfo=UTC)
        success = datetime.fromisoformat(unit["last_success_at"])
        following = rounds(row["kind"], success)[1] if row.get("municipality_code") in live else success + ROUND
        if again and unit.get("last_attempt_at") and datetime.fromisoformat(unit["last_attempt_at"]) < following:
            return min(again, following)  # Shops that did not answer yesterday do not delay the next morning.
        return again or following

    waiting = [(row["kind"] == "shop", due_at(row), order, row) for order, row in enumerate(rows) if due_at(row) <= now]
    return [row for *_, row in sorted(waiting, key=lambda item: item[:3])]


def quiet_until(now, *, seconds=0) -> datetime | None:
    """When a unit of this length may start if it would meet the live nights, else None."""
    local = now.astimezone(STOCKHOLM)
    for day in (0, 1):
        date = local.date() + timedelta(days=day)
        quiet = QUIET_MONDAY if date.weekday() == 0 else QUIET_OTHER_DAYS
        start, end = (datetime.combine(date, clock, STOCKHOLM) for clock in quiet)
        if local < end and local + timedelta(seconds=seconds) > start:
            return end.astimezone(UTC)
    return None


def expected_seconds(unit, state) -> int:
    measured = state.get("units", {}).get(unit["id"], {}).get("seconds")
    if measured:
        return max(60, int(measured * 1.25))
    same = [row["seconds"] for row in state.get("units", {}).values() if row.get("kind") == unit["kind"] and row.get("seconds")]
    return int(max(same) * 1.25) if same else UNIT_SECONDS[unit["kind"]]


def record(state, unit, *, status, started, finished, facts=None) -> dict:
    """``status``: ok, failed or blocked. A refusal stops the whole chain for a day.

    A municipality can be ok with some shops missing. Those are asked again as soon as a
    failed municipality would be, not at the next round (owner rule: failed shops are tried
    again as soon as possible). On 2026-12-27 ten Coop shops would have waited seven days.

    A chain's job keeps its own retry times and can answer that nothing is due yet. Then no
    shop was asked: what is known stays, and the job is asked again after the same wait. On
    2026-12-27 that answer was taken for a full round and seven missing shops were forgotten.
    It also asks only the shops whose time has come, so ``missing`` names the shops: one that
    was not asked is still missing, whatever the others answered. A job that says which shops
    the municipality has (``selected_shops``) ends that for a shop that is no longer one of them.
    """
    from grocery_data.app.services.campaign_refresh_policy import QUICK_RETRIES

    def wait(tries):
        return timedelta(minutes=15 * 2 ** (tries - 1)) if tries <= QUICK_RETRIES else timedelta(days=1)

    facts = dict(facts or {})
    row = state.setdefault("units", {}).setdefault(unit["id"], {})
    if status == "ok" and facts.get("job_status") == "not_due":
        tries = max(1, row.get("missing_tries", 0), row.get("failures", 0))
        again = finished + wait(tries)
        if unit.get("live") and unit["kind"] != "shop" and not row.get("failures") and not row.get("missing"):
            again = rounds(unit["kind"], finished)[1]  # The chain has no shop there, or all have answered since this morning.
        row.update(kind=unit["kind"], last_attempt_at=started.isoformat(), next_attempt_at=again.isoformat())
        return state
    asked = facts.pop("answers", {})
    selected = facts.pop("selected_shops", None)
    missing = sorted(shop for shop in {shop for shop in row.get("missing", ()) if shop not in asked} | {shop for shop, good in asked.items() if not good}
                     if selected is None or shop in selected)
    row.update(kind=unit["kind"], last_attempt_at=started.isoformat(), last_status=status, facts=facts, missing=missing)
    if status == "ok":
        seconds, asked_again = round((finished - started).total_seconds()), row.get("missing_tries", 0)
        # Asking a few shops again says nothing about how long the whole round takes.
        row.update(last_success_at=finished.isoformat(), failures=0,
                   seconds=max(seconds, row.get("seconds") or 0) if asked_again else seconds)
        for key in ("next_attempt_at", "missing_tries"):
            row.pop(key, None)
        if missing:
            row.update(missing_tries=asked_again + 1, next_attempt_at=(finished + wait(asked_again + 1)).isoformat())
        return state
    row["failures"] = failures = row.get("failures", 0) + 1
    row["next_attempt_at"] = (finished + (timedelta(days=1) if status == "blocked" else wait(failures))).isoformat()
    if status == "blocked":
        state["paused_until"] = (finished + timedelta(days=1)).isoformat()
    return state


def folder_bytes(path) -> int:
    """What the folder takes on the disk. A file with several names there is counted once."""
    files = (p.stat() for p in Path(path).rglob("*") if p.is_file() and not p.is_symlink())
    return sum({(f.st_dev, f.st_ino): f.st_size for f in files}.values())


def room_to_collect(root, lane, *, free_bytes, environment=None) -> str | None:
    """Why the chain must wait for disk, or None. The live site's space always comes first."""
    env = os.environ if environment is None else environment
    floor, cap = (int(env.get(name, default)) * 1024**3 for name, default in
                  (("MUNICIPAL_QUEUE_MIN_FREE_GB", "60"), ("MUNICIPAL_QUEUE_MAX_CHAIN_GB", "30")))
    if free_bytes < floor:
        return "disk_floor"
    return "chain_folder_full" if folder_bytes(Path(root) / lane) >= cap else None


def status_report(root, live_codes, *, now) -> dict:
    queue = read_queue(root)
    codes = queued_municipalities(queue, live_codes)
    lanes = {}
    for lane in LANES:
        state = read_json(Path(root) / lane / "state.json", {})
        rows, done = units(root, lane, codes), state.get("units", {})
        good = [r for r in rows if done.get(r["id"], {}).get("last_success_at")
                and datetime.fromisoformat(done[r["id"]]["last_success_at"]) > now - ROUND]
        lanes[lane] = {"enabled": lane in queue["lanes"], "units": len(rows), "collected_last_7_days": len(good),
                       "failing": sorted(r["id"] for r in rows if done.get(r["id"], {}).get("failures")),
                       "shops_missing": {r["id"]: missing for r in rows if (missing := done.get(r["id"], {}).get("missing"))},
                       "no_online_catalog": sorted([*(r["id"] for r in good if done[r["id"]].get("facts", {}).get("no_online_catalog")),
                                                    *(code for code in codes if nothing_to_deliver(root, lane, code))]),
                       "seconds_per_round": sum(done[r["id"]].get("seconds", 0) for r in good),
                       "paused_until": state.get("paused_until"), "waiting": state.get("waiting"),
                       "bytes": folder_bytes(Path(root) / lane)}
    return {"checked_at": now.isoformat(), "municipalities": codes, "live_elsewhere": sorted(set(live_codes)), "lanes": lanes}
