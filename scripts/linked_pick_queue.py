"""Review queue: products people picked for rows of their own recipes.

Owner decision 2026-12-05 (link import, lever 7). When a person picks the
product for a row ("Välj vara"), the plan they save holds the row's name and
the picked product keys. This reads the latest revision of every saved plan in
a plan database, read-only, and counts how many different people picked the
same products for the same name. Only the counts are printed, and only for
pairs at least --min-people chose; no plan, person or recipe is named.

Nothing is approved here. A name that many people resolve the same way is a
candidate for the reviewed catalogue (scripts/review_linked_names.py); a
person still decides whether the products are the same food.

    python scripts/linked_pick_queue.py --plans path/to/plans.sqlite3 --min-people 3
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]


def _picked_rows(node):
    """Every ingredient row with picked products anywhere in a saved request."""
    if isinstance(node, dict):
        if isinstance(node.get("product_keys"), list) and isinstance(node.get("name"), str):
            yield node
        for value in node.values():
            yield from _picked_rows(value)
    elif isinstance(node, list):
        for value in node:
            yield from _picked_rows(value)


def pick_queue(connection: sqlite3.Connection, *, min_people: int) -> list[dict]:
    from app.services.ingredient_normalizer import canonicalize_ingredient_name

    people: dict[tuple, set] = defaultdict(set)
    labels: dict[tuple, str] = {}
    rows = connection.execute(
        """
        SELECT r.owner_actor_hash, r.request_json
        FROM consumer_plan_revisions r
        JOIN (SELECT plan_id, MAX(revision) AS revision FROM consumer_plan_revisions GROUP BY plan_id) latest
          ON latest.plan_id = r.plan_id AND latest.revision = r.revision
        WHERE r.owner_actor_hash IS NOT NULL
        """
    )
    for owner, request_json in rows:
        try:
            request = json.loads(request_json)
        except ValueError:
            continue
        for row in _picked_rows(request):
            try:
                name = canonicalize_ingredient_name(row["name"])
            except ValueError:
                continue
            key = (name, tuple(sorted(str(k) for k in row["product_keys"])))
            people[key].add(owner)
            labels.setdefault(key, str(row.get("product_label") or "")[:200])
    queue = [{"name": name, "product_keys": list(keys), "product_label": labels[(name, keys)],
              "people": len(owners)}
             for (name, keys), owners in people.items() if len(owners) >= min_people]
    return sorted(queue, key=lambda row: (-row["people"], row["name"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plans", type=Path, required=True, help="the plan database (read only)")
    parser.add_argument("--min-people", type=int, default=3)
    args = parser.parse_args()
    if args.min_people < 2:
        raise SystemExit("--min-people must be at least 2: a single person's choice is never listed.")
    connection = sqlite3.connect(f"file:{args.plans.as_posix()}?mode=ro", uri=True)
    try:
        print(json.dumps(pick_queue(connection, min_people=args.min_people), ensure_ascii=False, indent=1))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
