"""A person's shopping list reads only the shops the person has chosen.

Owner decision 2026-12-27: forty municipalities are to fit and a list still be quick.
Once a price list's product facts and campaign dishes are worked out, the app saves
the list one shop at a time (price_list_saved). A plan process then reads the chosen
shops and leaves the whole list alone, so it neither copies the app's memory nor works
out things about shops nobody asked for. A process keeps the shops it has read for its
next plans (planner_processes, warm processes).

Only plan processes do this: reading a shop holds Python's interpreter lock, which in
the app itself would make every page wait. Whatever is missing (the list is not saved
yet, a file is damaged, the facts have changed since) means the whole list, as before.
The answers are the same either way (price_list_part).

``SMAKO_SAVED_SHOP_AREAS`` names the areas ("city:lund,city:malmö" or "all"). Nobody is
on it yet: with the whole list in the app's memory anyway, reading the shops only adds
2-4 s to a person's first list (measured 2026-12-28). It is for the municipalities whose
whole lists do not fit.
"""
from __future__ import annotations

import gc
import hashlib
import logging
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path

from app.services import price_list_saved
from app.services.universe_retirement import on_retire

logger = logging.getLogger("uvicorn.error")
# The copy that saves a list goes through all of it; not while the server is short of memory.
_NEEDED_BYTES = 2 << 30
_WAIT_SECONDS, _WAITS = 60, 180
_SAVE_SECONDS = 900
_LISTS_OPEN = 4  # Lists one plan process keeps open: a few areas, each with its latest list.

_lock = threading.Lock()
_one_at_a_time = threading.Lock()
_saved: dict[int, tuple[str, str, object]] = {}  # id(list) -> (folder, source, what its facts were read from)
_open: OrderedDict[str, price_list_saved.SavedList] = OrderedDict()


def used_for(prepared) -> bool:
    areas = {area.strip().casefold() for area in os.environ.get("SMAKO_SAVED_SHOP_AREAS", "").split(",")}
    return "all" in areas or prepared.universe.key.scope_id.casefold() in areas


def save(prepared) -> None:
    """Save the shops of a list in use. In a background thread; the work itself is done in a copy of the app."""
    from app.services import campaign_recipes, planner_processes
    from app.services.personal_source_facts import _source_fingerprint, cached_retained_facts
    from app.services.price_universe_snapshot import snapshot_root

    root = snapshot_root()
    if root is None or not used_for(prepared):
        return
    with _one_at_a_time:
        try:
            links = campaign_recipes.current(prepared)
            if links is None:
                return
            read_from = _source_fingerprint()
            facts = cached_retained_facts(prepared)
            universe = prepared.universe
            source = hashlib.sha256(f"{universe.universe_id}:{universe.products_digest}".encode()).hexdigest()
            started, waits = time.monotonic(), 0
            while not planner_processes.memory_for(_NEEDED_BYTES):
                waits += 1
                if waits > _WAITS:
                    logger.warning("chosen_shops_not_saved scope=%s reason=memory", universe.key.scope_id)
                    return
                time.sleep(_WAIT_SECONDS)
            folder, copied = planner_processes.run_aside(
                lambda: (str(price_list_saved.save(root, prepared, facts=facts, links=links, source_sha256=source)),
                         planner_processes.copied_bytes()),
                timeout=_SAVE_SECONDS) or (None, None)
        except Exception as exc:  # noqa: BLE001 - people's plans read the whole list, as before.
            logger.warning("chosen_shops_failed error_type=%s", type(exc).__name__)
            return
        if folder is None:
            logger.warning("chosen_shops_not_saved scope=%s reason=stopped", universe.key.scope_id)
            return
        with _lock:
            _saved[id(prepared)] = (folder, source, read_from)
        price_list_saved.remove_siblings(Path(folder))
        logger.info("chosen_shops_saved scope=%s shops=%s seconds=%.1f memory_mb=%s", universe.key.scope_id,
                    len(prepared.stores), time.monotonic() - started, (copied or 0) >> 20)


def saved_for(prepared) -> tuple[str, str] | None:
    """Where the list's shops are saved, for a plan process; None: use the whole list."""
    from app.services.personal_source_facts import _source_fingerprint

    with _lock:
        found = _saved.get(id(prepared))
    return found[:2] if found is not None and found[2] == _source_fingerprint() else None


def of_request(prepared, request, saved: tuple[str, str] | None):
    """The chosen shops of ``prepared`` in a plan process, otherwise ``prepared`` itself."""
    from app.services.planner_processes import in_plan_process

    if saved is None or not request.allowed_store_ids or not in_plan_process():
        return prepared
    folder, source = saved
    try:
        shops = _open.get(folder)
        if shops is None:
            shops = _open[folder] = price_list_saved.SavedList(Path(folder), source)
            while len(_open) > _LISTS_OPEN:
                _open.popitem(last=False)
        _open.move_to_end(folder)
        joined = shops.joined
        part = shops.part(request.allowed_store_ids)
        if shops.joined != joined:
            gc.freeze()  # Or each collection during the plan goes through all of it (0.6 s, twice a plan).
        return part
    except (price_list_saved.SavedListDamaged, ValueError) as exc:
        logger.warning("chosen_shops_not_read error_type=%s", type(exc).__name__)
        return prepared


@on_retire
def _drop(prepared) -> None:
    with _lock:
        _saved.pop(id(prepared), None)
