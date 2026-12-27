"""Price-free suggestions over the existing product index and curated generics."""
import json
import re
from pathlib import Path

from app.services.personal_policy import interpretation, is_nonfood
from app.services.product_search import search_text

GENERICS = json.loads((Path(__file__).parents[1] / "data/shopping_generics.json").read_text(encoding="utf8"))
_UNITS = {"kg": (1000, "g"), "hg": (100, "g"), "g": (1, "g"), "gram": (1, "g"), "ml": (1, "ml"), "cl": (10, "ml"),
          "dl": (100, "ml"), "l": (1000, "ml"), "liter": (1000, "ml"), "st": (1, "st"), "stycken": (1, "st")}
_PACKAGES = ("paket", "pkt", "förpackning", "förpackningar", "förp", "burk", "burkar", "påse", "påsar", "flaska",
             "flaskor", "tub", "tuber", "ask", "askar")
_NUMBER = r"(\d+(?:[.,]\d+)?)"
_UNIT = "(" + "|".join(sorted((*_UNITS, *_PACKAGES), key=len, reverse=True)) + ")"
AMOUNT = re.compile(rf"^(.*?)\s+{_NUMBER}\s*{_UNIT}\s*$", re.IGNORECASE)
# QA 2026-12-27: "2 kg ris" and "3 bananer" were read as names of goods.
_AMOUNT_FIRST = re.compile(rf"^{_NUMBER}\s*{_UNIT}\s+(\S.*)$", re.IGNORECASE)
_COUNT_FIRST = re.compile(r"^([1-9]\d?)\s+([^\W\d_]{3}.*)$")  # Not "7 up".


def typed_amount(query):
    """(name, amount, unit, whether it counts packages) of what somebody typed, the amount first or last."""
    text = query.strip()
    if match := AMOUNT.fullmatch(text):
        name, number, word = match[1], match[2], match[3].casefold()
    elif match := _AMOUNT_FIRST.fullmatch(text):
        number, word, name = match[1], match[2].casefold(), match[3]
    elif (match := _COUNT_FIRST.fullmatch(text)) and match[2].casefold() not in {*_UNITS, *_PACKAGES}:
        number, word, name = match[1], "st", match[2]
    else:
        return text, None, None, False
    factor, unit = _UNITS.get(word, (1, "st"))
    amount = float(number.replace(",", ".")) * factor
    if not 0 < amount <= 100000:
        raise ValueError("Ange en mängd större än noll, högst 100 000 g/ml/st.")
    return name, amount, unit, word in _PACKAGES


def parse_quantity(query):
    return typed_amount(query)[:3]


def generic_suggestions(query, indexed_words=None):
    """Curated generics whose name starts with or contains the typed text.

    When the typed text is itself a word in the area's products ("mjöl"),
    a generic must have it as a whole word: "mjöl" is not "Mjölk".
    """
    name, amount, unit = parse_quantity(query)
    needle = search_text(name)
    # A typed word that is a food of its own, or the end of compound names in
    # the area ("vetemjöl"), is matched as a whole word.
    whole = bool(needle) and " " not in needle and indexed_words is not None and (
        needle in indexed_words
        or (len(needle) >= 3 and any(len(word) - len(needle) >= 3 and word.endswith(needle) for word in indexed_words)))
    matches = [row for row in GENERICS if not needle or any(
        (needle in search_text(value).split()) if whole else (needle in search_text(value))
        for value in [row["name"], row["query"], *row.get("aliases", [])])]
    result = []
    for row in matches[:12]:
        if unit and unit != row["unit"]:
            continue  # No hidden mass/volume/count conversion.
        result.append({"name": row["name"], "query": row["query"], "kind": "generic",
                       "quantity": amount or row["quantity"], "unit": row["unit"],
                       "properties": list(dict.fromkeys(row["properties"] + interpretation(row["query"]))),
                       "food": not is_nonfood(row["query"])})
    # Explicit free text remains available in the existing reviewed-entry dialog.
    return result


def price_free_products(result):
    """Deduplicate display labels, NEVER infer product identity from a name.

    The existing index already groups verified GTIN/package identities. Identical
    labels without that evidence are a presentation group: the UI must ask for
    explicit consent for grouped matching product choices. Stores are selected
    later in the basket; every member retains its exact key.
    """
    groups = {}
    for raw in result["results"]:
        row = {key: raw.get(key) for key in (
            "product_key", "name", "brand", "package", "package_quantity", "package_unit", "identity_basis"
        )}
        row["purchase_units"] = bool(raw.get("prices")) and all(p.get("purchase_usage") == "sales_unit_only" for p in raw["prices"])
        row["campaign_choice"] = bool(raw.get("prices")) and all(p.get("purchase_usage") == "variant_selection_required" for p in raw["prices"])
        row["selectable"] = row["purchase_units"] or row["campaign_choice"] or bool(row["package_quantity"] and row["package_unit"] in {"g", "ml", "st"})
        row["package"] = "Köpförpackning – innehållsmängd okänd" if row["purchase_units"] else row["package"] or "Förpackningsstorlek saknas"
        brand = row["brand"] or ""
        row["display_name"] = (brand + " " + row["name"]) if brand.casefold() not in row["name"].casefold() else row["name"]
        label = (row["name"], brand, row["package_quantity"], row["package_unit"], row["package"], row["purchase_units"], row["campaign_choice"], row["product_key"] if row["campaign_choice"] or row["purchase_units"] else None)
        if label not in groups:
            groups[label] = {**row, "matches": []}
        group = groups[label]
        if row["product_key"] not in {member["product_key"] for member in group["matches"]}:
            group["matches"].append(row)
    return sorted(groups.values(), key=lambda row: not row["selectable"])


def generic_positions(prepared, query):
    """Products a generic query retrieves, as the planner retrieves them.

    Reuses the canonical index and the ingredient search; no name similarity
    is added, so a product only falls under a generic it could be bought for.
    The plain (not library-alias) search keeps add-time and plan-time checks equal.
    """
    from app.services.ingredient_normalizer import canonicalize_ingredient_name
    from app.services.meal_prepared_artifacts import ingredient_search_positions

    canonical = canonicalize_ingredient_name(query)
    positions = set(ingredient_search_positions(prepared, query, complete=False))
    for entry in prepared.universe.indexes.canonical:
        if entry.key == canonical:
            positions.update(entry.product_indexes)
    return positions


def falls_under(prepared, product_keys, generic):
    """Every exact identity has a product retrieved by the generic and matching its properties."""
    from app.services.personal_policy import properties_match

    members = generic_positions(prepared, generic["query"])
    products = prepared.universe.products
    return bool(product_keys) and all(
        any(i in members and properties_match(products[i], generic["properties"])
            for i in prepared.product_search_index.groups.get(key, ()))
        for key in product_keys
    )


def classify_products(prepared, query, product_keys):
    """The first curated, then the typed generic that all chosen products fall under."""
    name, _amount, _unit = parse_quantity(query)
    candidates = [{"name": row["name"], "query": row["query"], "properties": row["properties"]}
                  for row in generic_suggestions(name)]
    typed = name.strip()
    if typed and typed.casefold() not in {row["query"].casefold() for row in candidates}:
        candidates.append({"name": typed[:1].upper() + typed[1:], "query": typed,
                           "properties": interpretation(typed)})
    for candidate in candidates:
        if falls_under(prepared, product_keys, candidate):
            return candidate
    return None
