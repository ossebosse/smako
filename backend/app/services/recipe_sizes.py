"""The sizes of a dish: the same dish with few ingredients, some more, or everything.

Owner decision 2026-12-31. "Flygande Jacob" has 8, 11 or 14 ingredients. Smako chose the middle
one that could be bought, so more shops could give a dearer dish under the same name. Now every
size that can be bought is shown with its price, and the person chooses. The names people see
are in static/next/core.js (SIZES).

A variant ID is ``simple``, ``standard``, ``extended``, ``base`` or ``protein``, some with another
filling before it (``6e8c5a64-simple``). Fillings are different dishes and never each other's sizes.
"""

from __future__ import annotations

import re

ORDER = ("simple", "standard", "extended", "base", "protein")
_ID = re.compile(rf"(?:(?P<filling>.+)-)?(?P<size>{'|'.join(ORDER)})")
_known = (None, {})  # The library the table was made from, and the table.


def split(variant_id: str) -> tuple[str, str]:
    """(filling, size) of a variant ID."""
    found = _ID.fullmatch(variant_id)
    return (found["filling"] or "", found["size"]) if found else (variant_id, "base")


def of_library(library) -> dict[tuple[str, str], dict[str, int]]:
    """{(dish, filling): {size: its place in the library}}, the sizes in order; only dishes with several."""
    global _known
    if _known[0] is not library:
        table: dict[tuple[str, str], dict[str, int]] = {}
        for index, recipe in enumerate(library):
            filling, size = split(recipe.design.variant_id)
            table.setdefault((recipe.design.base_id, filling), {})[size] = index
        _known = library, {key: {s: sizes[s] for s in ORDER if s in sizes} for key, sizes in table.items() if len(sizes) > 1}
    return _known[1]


def size_of(recipe, library) -> str | None:
    """The size of a recipe, or None when the dish has only one."""
    filling, size = split(recipe.design.variant_id)
    return size if (recipe.design.base_id, filling) in of_library(library) else None


def siblings(recipe, library) -> dict[str, int]:
    """{size: place in the library} for every size of the recipe's dish; empty when it has only one."""
    return of_library(library).get((recipe.design.base_id, split(recipe.design.variant_id)[0]), {})
