"""Which municipality each of Primat's ICA stores is in, by the official boundary.

Primat's ``city`` is the postal town: a store in Bromma is in Stockholm. The
position decides instead, against the same SCB boundary as the other chains.
A store within 10 m of another municipality stays unknown and is reported.
"""
from __future__ import annotations

import json
import math
from collections.abc import Awaitable, Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

from grocery_data.app.services import municipality_geometry as geometry
from grocery_data.app.services.durable_files import atomic_write_bytes


async def load_boundaries(
    codes: Iterable[str], folder: Path, *, fetch: Callable[[str], Awaitable[dict]] = geometry.fetch_boundary,
) -> tuple[dict[str, dict], list[str]]:
    """Each boundary is read once and kept. Returns also the municipalities that could not be read."""
    found, missing = {}, []
    for code in codes:
        path = Path(folder) / f"{code}.json"
        try:
            found[code] = json.loads(path.read_bytes())
            geometry.validate_boundary(found[code])
            continue
        except (OSError, ValueError, KeyError):
            pass
        try:
            found[code] = await fetch(code)
        except Exception:  # noqa: BLE001 - one municipality never stops the others
            found.pop(code, None)
            missing.append(code)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(path, json.dumps(found[code]).encode())
    return found, missing


def _surrounded(x: float, y: float, boundary: dict) -> bool:
    """The lines also divide a municipality inside; 15 m in every direction must be the same one."""
    def inside(px, py):
        for feature in geometry.validate_boundary(boundary):
            shape = feature["geometry"]
            for rings in [shape["coordinates"]] if shape["type"] == "Polygon" else shape["coordinates"]:
                found = [geometry._ring(px, py, ring)[0] for ring in rings]
                if found[0] and not any(found[1:]):
                    return True
        return False

    north, east = 15 / 111320, 15 / (111320 * math.cos(math.radians(y)))
    return all(inside(x + east * math.sin(turn), y + north * math.cos(turn))
               for turn in (n * math.pi / 8 for n in range(16)))


def place(rows: Sequence[dict[str, Any]], boundaries: dict[str, dict]) -> tuple[dict[str, str], list[str]]:
    """``{"ica:<id>": municipality}`` in the municipalities' order, and the stores nobody can place."""
    chosen, unknown = {}, []
    for code, boundary in boundaries.items():
        west, south, east, north = geometry._bounds(boundary["payload"])
        for row in rows:
            key, at = f"{row['chain']}:{row['store_id']}", row.get("coordinates") or {}
            x, y = at.get("longitude"), at.get("latitude")
            if key in chosen or x is None or y is None or not (
                    west - .001 <= float(x) <= east + .001 and south - .001 <= float(y) <= north + .001):
                continue
            status, _ = geometry.position_membership(x, y, boundary)
            if status == "inside" or status == "unknown" and _surrounded(float(x), float(y), boundary):
                chosen[key] = code
            elif status == "unknown":
                unknown.append(key)
    without = [f"{row['chain']}:{row['store_id']}" for row in rows
               if (row.get("coordinates") or {}).get("longitude") is None]
    return chosen, sorted({*unknown, *without} - set(chosen))
