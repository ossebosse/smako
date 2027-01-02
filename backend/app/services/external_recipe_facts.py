"""Ingredient lines, portions and time of recipes on other sites, read ahead of time.

Owner decision 2027-01-01: the recipes "Från andra sidor" on the map are read in
advance, so that they are shown like Smako's own. Only the facts in
``recipe_link_import.facts_from_page`` are kept, never the method, a picture or a
rating, and every recipe links to its own page. ``scripts/read_external_recipes.py``
reads them. The file is not in Git; without it, a page is read when a person asks.

Only the sites in READ_AHEAD are used. Tasteline's terms of use (section 4, read
2027-01-01) allow private, non-commercial use only, so its recipes are not read in
advance. Felix and Abba (owner decision 2027-01-02) belong to Orkla, whose terms let
the content be copied and stored when the source is stated. Taking a site out of
READ_AHEAD stops its saved recipes at once.
"""

from __future__ import annotations

import json
import logging
import os
from collections import OrderedDict
from pathlib import Path
from threading import Lock

LOGGER = logging.getLogger(__name__)
SCHEMA = "smako-external-recipes-v1"
READ_AHEAD = frozenset({"Abba", "Arla", "Felix", "Recepten.se", "Zeta"})
MOST_BYTES = 12_000_000
KEPT_DRAFTS = 600
_LOCK = Lock()
_file: tuple[object, dict] = (None, {})
_drafts: OrderedDict[tuple, dict] = OrderedDict()


def facts_path() -> Path:
    from app.config import plan_store_path

    return Path(os.getenv("SMAKO_EXTERNAL_RECIPES") or plan_store_path().resolve().parent / "external-recipes.json")


def read(path: Path) -> dict:
    """{address: facts}; raises ValueError when the file is not one of ours."""
    if path.stat().st_size > MOST_BYTES:
        raise ValueError("external_recipes_oversized")
    data = json.loads(path.read_bytes())
    if data.get("schema") != SCHEMA:
        raise ValueError("external_recipes_schema")
    return data["recipes"]


def saved() -> dict:
    """The recipes that may be used now, read again when the file is replaced. Empty without a file."""
    global _file
    path = facts_path()
    try:
        stat = path.stat()
    except OSError:
        return {}
    version = (str(path), stat.st_mtime_ns, stat.st_size)
    with _LOCK:
        if _file[0] != version:
            try:
                found = {url: row for url, row in read(path).items() if row["site"] in READ_AHEAD}
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                LOGGER.error("external_recipes_unreadable type=%s", type(exc).__name__)
                found = {}
            _file = (version, found)
            _drafts.clear()
        return _file[1]


def draft(url: str) -> dict | None:
    """The recipe as the link reader gives it, or None when it is not saved. Nobody may change it."""
    from app.services.recipe_link_import import draft_from_facts

    facts = saved().get(url)
    if facts is None:
        return None
    key = (url, facts["read_on"])
    with _LOCK:
        if key in _drafts:
            _drafts.move_to_end(key)
            return _drafts[key]
    found = draft_from_facts(facts, today=facts["read_on"])
    with _LOCK:
        _drafts[key] = found
        while len(_drafts) > KEPT_DRAFTS:
            _drafts.popitem(last=False)
    return found
