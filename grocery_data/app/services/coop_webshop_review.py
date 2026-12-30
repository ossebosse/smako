"""Which webshop Coop itself names for each Coop shop in a municipality.

A step in adding a municipality (owner decisions 2026-12-30). A Coop shop with a webshop of
its own has that webshop's ordinary prices. A Stora Coop without one has its area's. Coop's
public pickup search says which is which, and a person reads the proposal before it goes into
``fixtures/coop_webshops.json``. Nothing here collects a price or starts using a webshop.
"""
from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path

from grocery_data.app.domain.coop_syd_base import TABLE_PATH, read_table

# Every webshop with goods sells milk, and the number of hits follows its size. On 2026-12-30:
# 0 at Coop Gamlestaden (749 categories, no product), 172 at Coop Hagastaden (6,567 products),
# 242 at Stora Coop Spånga (11,488), 272 at Stora Coop Vinsta (14,285).
EVERYDAY_FOOD = "mjölk"


def plain(text) -> str:
    return re.sub(r"\W", "", str(text or "")).casefold()


def shops_in(inventory) -> dict[str, dict]:
    """The municipality's Coop shops from Coop's own store list. X:-tra has no webshops."""
    from grocery_data.app.services.area_membership import approved_municipal_stores

    return {identity: {"store_name": store.name, "store_address": store.address, "store_postal_code": store.postal_code,
                       "city": store.city, "ledger_account_number": store.source_fields["ledger_account_number"]}
            for identity, store in approved_municipal_stores(inventory, concepts=("Coop", "Stora Coop")).items()}


def store_list(code, *, environment=None) -> dict | None:
    """The queue's list, or the live site's when the municipality has never been in the queue."""
    from grocery_data.app.services import collection_queue as cq
    from grocery_data.app.services import queue_handover as qh

    env = os.environ if environment is None else environment
    for folder in (qh.queue_folder(cq.queue_root(env), "coop", code), qh.live_folder("coop", code, env)):
        inventory = cq.read_json(folder / "source-state.json", {}).get("inventory")
        if inventory:
            return inventory
    return None


def not_reviewed(code, *, environment=None) -> list[str] | None:
    """Coop shops here that nobody has looked up yet, for example in a new municipality. None: no store list."""
    inventory = store_list(code, environment=environment)
    if inventory is None:
        return None
    table = read_table()
    known = {row["store_id"] for row in table["shops"] if row["municipality_code"] == code} | set(table["without"].get(code, {}))
    return sorted(shop["store_name"] for identity, shop in shops_in(inventory).items() if identity not in known)


def large(shop) -> bool:
    return shop["store_name"].startswith(("Stora Coop", "Coop Forum"))


def match(code, shops, answers) -> dict:
    """``answers``: search -> pickup points. A shop's name alone never decides anything."""
    points = [{**point, "search": search} for search, found in answers.items() for point in found]
    result = {"shops": [], "without": {}, "look_at": []}
    for identity, shop in sorted(shops.items()):
        here = [p for p in points if plain(p["pickup_address"]) == plain(shop["store_address"])]
        own = [p for p in points if p["pickup_store_id"] == shop["ledger_account_number"]]
        area = {p["pickup_store_id"] for p in here}
        if not own and not (large(shop) and len(area) == 1):
            result["without"][identity] = "none" if not area else "area: " + ", ".join(sorted(area))
            if large(shop):
                result["look_at"].append({**shop, "store_id": identity, "same_address": sorted(area)})
            continue
        chosen = min(own or here, key=lambda p: (p not in here, plain(p["pickup_name"]) != plain(shop["store_name"]),
                                                 plain(p["search"]) != plain(shop["city"]), p["pickup_point"]))
        result["shops"].append({"municipality_code": code, "store_id": identity,
                                **{key: shop[key] for key in ("store_name", "store_address", "store_postal_code", "ledger_account_number")},
                                **chosen})
    return result


async def ask(searches, *, client=None) -> dict[str, list[dict]]:
    """Coop's pickup search, one question at a time in the catalogue's own pace. A refusal stops it."""
    from grocery_data.app.connectors.coop.online_catalog_client import CoopOnlineCatalogClient

    owned, answers = client is None, {}
    client = client or CoopOnlineCatalogClient(allow_full_crawl=False, requests_per_second=0.5)
    try:
        for search in searches:
            payload = (await client.fetch_point_of_services(search)).documents[0].json_payload()
            if ((payload.get("pagination") or {}).get("totalPages") or 1) > 1:
                raise ValueError(f"Coop has more pickup points for {search} than one answer holds")
            answers[search] = [{"pickup_point": row["name"], "pickup_name": row["displayName"].strip(),
                                "pickup_address": (row.get("address") or {}).get("line1"),
                                "pickup_postal_code": (row.get("address") or {}).get("postalCode"),
                                "pickup_store_id": row["storeId"]} for row in payload["stores"]]
    finally:
        if owned:
            await client.aclose()
    return answers


async def hits(webshops, *, client=None) -> dict[str, int]:
    """One product search in each webshop. Coop also lists pickup points whose webshop is empty."""
    from grocery_data.app.connectors.coop.online_catalog_client import CoopOnlineCatalogClient

    owned = client is None
    client = client or CoopOnlineCatalogClient(allow_full_crawl=False, allowed_context_ids=tuple(webshops), requests_per_second=0.5)
    try:
        return {webshop: (await client.fetch_search(webshop, EVERYDAY_FOOD)).documents[-1].json_payload()["results"]["count"]
                for webshop in webshops}
    finally:
        if owned:
            await client.aclose()


def leave_out_empty(part, found) -> dict:
    """A shop whose webshop has no goods has no webshop. A large one is looked at by a person."""
    empty = [row for row in part["shops"] if not found[row["pickup_store_id"]]]
    return {"shops": [row for row in part["shops"] if row not in empty],
            "without": part["without"] | {row["store_id"]: f"empty: {row['pickup_store_id']}" for row in empty},
            "look_at": part["look_at"] + [{**row, "same_address": [row["pickup_store_id"]]} for row in empty if large(row)]}


async def review(shops_by_code, *, client=None) -> dict:
    """The towns first, then a Stora Coop that no town listed by its own name. Last, whether the webshops have goods."""
    answers = await ask(sorted({shop["city"].strip() for shops in shops_by_code.values() for shop in shops.values()}), client=client)
    unclear = {row["store_name"] for code, shops in shops_by_code.items() for row in match(code, shops, answers)["look_at"]}
    answers |= await ask(sorted(unclear - set(answers)), client=client)
    found = {code: match(code, shops, answers) for code, shops in sorted(shops_by_code.items())}
    goods = await hits(sorted({row["pickup_store_id"] for part in found.values() for row in part["shops"]}), client=client)
    found = {code: leave_out_empty(part, goods) for code, part in found.items()}
    return {"captured_at": datetime.now(UTC).date().isoformat(), "requests": len(answers) + len(goods),
            "milk_hits": goods,
            "shops": [row for part in found.values() for row in part["shops"]],
            "without": {code: part["without"] for code, part in found.items()},
            "look_at": [row for part in found.values() for row in part["look_at"]]}


def accept(proposal, *, path: Path = TABLE_PATH) -> dict:
    """Put a proposal that a person has read into the table, municipality by municipality.

    A shop the owner has decided about keeps that until Coop itself names a webshop for it.
    """
    table = read_table(path)
    codes = set(proposal["without"])
    if not codes or any(row["municipality_code"] not in codes for row in proposal["shops"]):
        raise ValueError("not a proposal from 'coop-webshops'")
    named = {row["store_id"] for row in proposal["shops"]}
    decided = [row for row in table["shops"] if row["municipality_code"] in codes and row.get("owner_decision") and row["store_id"] not in named]
    without = {code: {identity: why for identity, why in shops.items() if identity not in {row["store_id"] for row in decided}}
               for code, shops in proposal["without"].items()}
    table["shops"] = sorted([row for row in table["shops"] if row["municipality_code"] not in codes] + decided
                            + [{**row, "captured_at": proposal["captured_at"]} for row in proposal["shops"]],
                            key=lambda row: (row["municipality_code"], row["ledger_account_number"]))
    table["without"] = dict(sorted({**table["without"], **without}.items()))
    path.write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return {"municipalities": sorted(codes), "shops": len(proposal["shops"]), "webshops_in_all": len({r["pickup_store_id"] for r in table["shops"]})}
