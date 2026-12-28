"""The recipe library as the app uses it, kept as a file between starts.

Reading 329 MB of recipe packs, checking them and working out one to four
portions took about 90 s of every start; reading the finished recipes back
takes 3 s and gives equal values (measured on the server 2026-12-28).

The file is a binary snapshot like the saved price lists
(price_universe_snapshot): written atomically, checked against its digest and
bound to one library version and one digest of all code and data files. Any
difference means the packs are read and checked as before. Without
``SMAKO_PREPARED_SNAPSHOT_ROOT`` nothing is saved.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from app.services import price_universe_snapshot as snapshot

KIND = "library"
PORTIONS = (1, 2, 3, 4)
logger = logging.getLogger("uvicorn.error")


def _file() -> tuple[Path, str] | None:
    from app.services.recipe_library import library_version

    root = snapshot.snapshot_root()
    if root is None:
        return None
    source = hashlib.sha256(library_version().encode()).hexdigest()
    return snapshot.snapshot_path(root, source, kind=KIND), source


def read() -> tuple[dict, tuple, dict] | None:
    """``(packs, current recipes, recipes per number of portions)``, sharing one set of objects."""
    found = _file()
    if found is None or not found[0].is_file():
        return None
    try:
        return snapshot.read(found[0], source_sha256=found[1])
    except Exception:  # The packs are the source; a file that cannot be used only costs time.
        logger.exception("saved_recipe_library_unreadable")
        return None


def write_if_missing() -> bool:
    """Save the library of this code version. True when a file was written."""
    from app.services import meal_library_content, recipe_library

    found = _file()
    if found is None or found[0].is_file():
        return False
    registered = recipe_library._registered()
    portions = {servings: recipe_library._registered_portions(servings) for servings in PORTIONS}
    # The packs too: older versions are read from them, and must be the same objects.
    packs = meal_library_content.current_packs()
    snapshot.write((packs, registered, portions), found[0], source_sha256=found[1])
    snapshot.keep_newest(found[0].parent, KIND, 2)  # the version that answers now, and this one
    return True
