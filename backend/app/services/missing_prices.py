"""Which ingredients of recipes on other sites had no price, counted on the server.

Owner decision 2026-12-16: the counts say which names and weights to review next.
Kept per ingredient: how many readings lacked its price, why, and the last day.
Never who asked, which recipe it was, where they live or what they chose. Only names
read from pages in Smako's own list are counted, never what a person types.
Read with ``python scripts/smako_ops.py missing-prices``.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from threading import Lock

from grocery_data.app.services.durable_files import atomic_write_bytes

LOGGER = logging.getLogger(__name__)
SCHEMA = "smako-missing-prices-v1"
MOST_NAMES, MOST_BYTES = 1500, 512_000
_LOCK = Lock()


def reasons(draft, missing):
    """{name: reason}: "name" unknown to Smako, "amount" not in its unit, "package" of unknown size, "shop" sells none."""
    lines = {}
    for line in draft["ingredients"]:
        if line["status"] not in ("heading", "not_bought", "pantry"):
            lines.setdefault((line["name"] or line["text"])[:120].casefold(), line)
    found = {}
    for name in missing:
        line = lines.get(name.casefold())
        status = line["status"] if line else None
        if line and len(line.get("choices") or ()) > 1:
            reason = "choice"
        else:
            reason = {"unknown": "name", "unit_differs": "amount", "needs_amount": "package", "no_amount": "package"}.get(status, "shop")
        found[name.casefold()[:60]] = reason
    return found


def count(settings, draft, missing, *, today=None):
    """Best effort: a failed write never takes the recipe from the person."""
    names = reasons(draft, missing)
    day = (today or datetime.now(UTC).date()).isoformat()
    try:
        path = settings.plan_store_path.resolve().parent / "missing-prices.json"
        with _LOCK:
            data = {"schema": SCHEMA, "since": day, "recipes": 0, "names": {}}
            if path.exists():
                if path.stat().st_size > MOST_BYTES:
                    raise ValueError("missing_prices_oversized")
                data = json.loads(path.read_bytes())
                if data.get("schema") != SCHEMA:
                    raise ValueError("missing_prices_schema")
            data["recipes"] += 1
            for name, reason in names.items():
                row = data["names"].setdefault(name, {"times": 0})
                row.update(times=row["times"] + 1, reason=reason, last=day)
            if len(data["names"]) > MOST_NAMES:
                kept = sorted(data["names"].items(), key=lambda x: (x[1]["last"] == day, x[1]["times"], x[1]["last"]), reverse=True)
                data["names"] = dict(kept[:MOST_NAMES])
            atomic_write_bytes(path, json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())
    except Exception as exc:  # noqa: BLE001 -- counting must not replace the answer
        LOGGER.error("missing_prices_write_failed type=%s", type(exc).__name__)
