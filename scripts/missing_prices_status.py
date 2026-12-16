"""Read-only: ingredients without a price in recipes from other sites, most common first.

Runs in the app container over the existing admin SSH stdin (smako_ops.py missing-prices).
"""
import argparse
import json
import os
from pathlib import Path


def read(plan_store, most=60):
    path = Path(plan_store).resolve().parent / "missing-prices.json"
    if not path.exists():
        return {"status": "observed", "recipes": 0, "names": []}
    if path.stat().st_size > 512_000:
        raise ValueError("missing_prices_oversized")
    data = json.loads(path.read_bytes())
    if data.get("schema") != "smako-missing-prices-v1":
        raise ValueError("missing_prices_schema")
    rows = sorted(data["names"].items(), key=lambda x: (-x[1]["times"], x[0]))
    return {"status": "observed", "since": data["since"], "recipes": data["recipes"], "names_total": len(rows),
            "names": [{"name": name, **row} for name, row in rows[:most]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--most", type=int, default=60)
    args = parser.parse_args()
    try:
        data = read(os.environ["PLAN_STORE_PATH"], args.most)
    except Exception as exc:  # noqa: BLE001 -- admin output must never expose raw exceptions
        data = {"status": "unknown", "reason": "missing_prices_read_failed", "error_type": type(exc).__name__}
    print(json.dumps(data))
    return int(data["status"] == "unknown")


if __name__ == "__main__":
    raise SystemExit(main())
