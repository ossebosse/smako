"""Review sheet for names in linked recipes that Smako has no product for.

candidates  Offline. Lists the products in the frozen coverage reference whose
            shelf name contains every word of a recipe name (accents and plural
            endings tolerated), one row per chain, product and package, with
            the declared ingredients. Nothing is approved: the sheet is for a
            person to read.
apply       Reads the sheet back. Only rows marked "ja" in the column `godkänn`
            become approvals, grouped by recipe name, in the 2026-11-30 format
            (owner_product_approvals). A name needs a unit and a rationale.

    python scripts/review_linked_names.py candidates --names "dijonsenap,sesamolja" \
        --universe .local/coverage-inputs/universe.json --facts .local/coverage-inputs/facts.json \
        --output .local/link-recipes/review.csv
    python scripts/review_linked_names.py apply --sheet .local/link-recipes/review.csv \
        --approvals backend/app/data/ingredients/owner-approved-products-20261205.json

A name alone never attaches a product: the sheet only gathers candidates, and a
person decides which are the same food (docs/recipes/LINK-IMPORT.md).
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

COLUMNS = ["namn", "godkänn", "enhet", "motivering", "kedja", "vara", "märke", "förpackning", "enhet_förp",
           "säljsätt", "kategori", "butiker", "ingredienser"]


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").casefold())
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in text if not unicodedata.combining(c))).strip()


def _word_pattern(word: str) -> str:
    """A recipe word and its usual Swedish endings: tomat, tomater, tomaterna."""
    stem = re.sub(r"(?:arna|orna|erna|ar|or|er|na|n|a|e)$", "", word) if len(word) > 5 else word
    return rf"\b{re.escape(stem)}\w*"


def matches(name: str, product_name: str) -> bool:
    words = _plain(name).split()
    text = _plain(product_name)
    return bool(words) and all(re.search(_word_pattern(w), text) for w in words)


def candidates(args):
    from app.services.price_universe_runtime import PreparedPriceUniverseArtifact

    names = [n.strip() for n in args.names.split(",") if n.strip()]
    prepared = PreparedPriceUniverseArtifact.from_file(args.universe).restore()
    raw = json.loads(args.facts.read_bytes())
    facts = {tuple(k): v for k, v in raw["facts"]}
    del raw
    rows: dict[tuple, dict] = {}
    for product in prepared.universe.products:
        for name in names:
            if not matches(name, product.name):
                continue
            key = (name, str(product.chain), product.name, product.brand, product.package_quantity,
                   product.package_unit)
            fact = facts.get((product.store_id, product.product_id)) or {}
            ingredients = fact.get("ingredients") or []
            row = rows.setdefault(key, {
                "namn": name, "godkänn": "", "enhet": "", "motivering": "", "kedja": str(product.chain),
                "vara": product.name, "märke": product.brand or "", "förpackning": product.package_quantity or "",
                "enhet_förp": product.package_unit or "",
                "säljsätt": str(getattr(product.sale_model, "value", product.sale_model)),
                "kategori": product.category or "", "butiker": 0,
                "ingredienser": " ".join(ingredients)[:200] if isinstance(ingredients, list) else str(ingredients)[:200]})
            row["butiker"] += 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, delimiter=";")
        writer.writeheader()
        for name in names:
            found = sorted((r for r in rows.values() if r["namn"] == name), key=lambda r: (r["vara"].casefold(), r["kedja"]))
            if not found:
                writer.writerow({"namn": name, "vara": "(ingen vara i referensen)"})
            writer.writerows(found)
    print(json.dumps({name: sum(1 for r in rows.values() if r["namn"] == name) for name in names}, ensure_ascii=False))


def approvals_from_sheet(rows) -> list[dict]:
    """Approved rows grouped per name. Raises ValueError on an incomplete name."""

    grouped: dict[str, dict] = {}
    for row in rows:
        if (row.get("godkänn") or "").strip().casefold() not in ("ja", "j", "yes"):
            continue
        name = row["namn"].strip().casefold()
        entry = grouped.setdefault(name, {"ingredient": name, "unit": "", "forms": ["as_sold"],
                                          "recipe_names": [name], "rationale": "", "products": []})
        unit = (row.get("enhet") or "").strip() or entry["unit"]
        if unit not in ("g", "ml", "st"):
            raise ValueError(f"{name}: enheten måste vara g, ml eller st")
        if entry["unit"] and unit != entry["unit"]:
            raise ValueError(f"{name}: olika enheter i bladet")
        entry["unit"] = unit
        entry["rationale"] = entry["rationale"] or (row.get("motivering") or "").strip()
        product = {"chain": row["kedja"].strip(), "name": row["vara"].strip()}
        if product not in entry["products"]:
            entry["products"].append(product)
    for name, entry in grouped.items():
        if not entry["rationale"]:
            raise ValueError(f"{name}: skriv en motivering på minst en godkänd rad")
    return list(grouped.values())


def apply(args):
    with args.sheet.open(encoding="utf-8-sig", newline="") as handle:
        new = approvals_from_sheet(csv.DictReader(handle, delimiter=";"))
    document = json.loads(args.approvals.read_text(encoding="utf-8"))
    present = {a["ingredient"] for a in document["approvals"]}
    if clash := sorted(present & {a["ingredient"] for a in new}):
        raise SystemExit(f"Redan godkända namn: {', '.join(clash)}. Ändra dem i filen för hand.")
    document["approvals"].extend(new)
    args.approvals.write_text(json.dumps(document, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(len(new), "namn,", sum(len(a["products"]) for a in new), "varor ->", args.approvals)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("candidates")
    c.add_argument("--names", required=True)
    c.add_argument("--universe", type=Path, required=True)
    c.add_argument("--facts", type=Path, required=True)
    c.add_argument("--output", type=Path, required=True)
    a = sub.add_parser("apply")
    a.add_argument("--sheet", type=Path, required=True)
    a.add_argument("--approvals", type=Path, required=True)
    args = parser.parse_args()
    {"candidates": candidates, "apply": apply}[args.command](args)


if __name__ == "__main__":
    main()
