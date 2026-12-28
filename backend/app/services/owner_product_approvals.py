"""Products the owner (or Claude on the owner's mandate) approved by hand.

Owner decision 2026-11-30: ICA's own brands publish no ingredient list, so the
recipe identity and form checks could never pass them. An approval binds one
exact product (GTIN, name, brand and package; loose produce by chain and name)
to one recipe ingredient and form. It replaces only the identity/form proof:
allergy, diet, organic and nutrition gates still read the product's own facts.

Owner decision 2026-11-30: a recipe that needs lemon juice may buy whole
lemons. The approval then carries a reviewed juice estimate per gram of fruit,
and the planned quantity is marked as estimated.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

from app.services.universe_retirement import on_retire

PATH =Path(__file__).parents[1] / "data/ingredients/owner-approved-products-20261130.json"
# Owner decision 2026-12-05: the commonest names in linked recipes, each bound to
# reviewed products (recipe_link_import reads the same file for the names).
LINKED_RECIPE_PATH = PATH.with_name("owner-approved-products-20261205.json")
PATHS = (PATH, LINKED_RECIPE_PATH)


def _text(value):
    return " ".join(re.sub(r"[®™]", "", value or "").casefold().split())


def _chain(product):
    chain = getattr(product, "chain", None)
    if chain:
        return str(chain)
    parts = (getattr(product, "store_id", None) or "").split(":")
    return parts[1] if len(parts) > 2 else None


@lru_cache(maxsize=1)
def approvals():
    by_gtin, by_loose = {}, {}
    approvals_in = []
    for path in PATHS:
        document = json.loads(path.read_bytes())
        assert document["schema_version"] == "owner-approved-products-v1"
        approvals_in.extend(document["approvals"])
    for approval in approvals_in:
        assert approval["ingredient"] and approval["forms"] and approval["rationale"]
        conversion = approval.get("conversion")
        if conversion:
            assert conversion["method"] == "whole_fruit_juice_estimate_v1"
            assert 0 < conversion["ml_per_g"] < 1
        for product in approval["products"]:
            entry = (approval, product)
            if product.get("gtin"):
                by_gtin.setdefault(product["gtin"], []).append(entry)
            else:
                by_loose.setdefault((product["chain"], _text(product["name"])), []).append(entry)
    return by_gtin, by_loose


def _matches(product, entry):
    if _text(product.name) != _text(entry["name"]):
        return False
    gtin = entry.get("gtin")
    if gtin and str(getattr(product, "gtin", None) or "") != gtin:
        return False
    # A GTIN entry always names the brand. A loose entry may (empty for unbranded
    # produce): the same chain sells fresh "Timjan" and a dried spice "Timjan".
    if (gtin or "brand" in entry) and _text(getattr(product, "brand", None)) != _text(entry.get("brand")):
        return False
    if entry.get("package_quantity") is not None and (
            product.package_quantity != entry["package_quantity"] or product.package_unit != entry["package_unit"]):
        return False
    return bool(gtin) or _chain(product) == entry["chain"]


def approval_for(canonical, product, form=None):
    """The approval binding this exact product to the ingredient, or None."""
    by_gtin, by_loose = approvals()
    gtin = str(getattr(product, "gtin", None) or "")
    entries = by_gtin.get(gtin, []) if gtin else []
    entries = entries + by_loose.get((_chain(product), _text(product.name)), [])
    for approval, entry in entries:
        if approval["ingredient"] != canonical or (form is not None and form not in approval["forms"]):
            continue
        if getattr(product, "purchase_terms", None) is not None and product.purchase_terms.identity_scope == "campaign_group":
            continue
        if _matches(product, entry):
            return approval
    return None


def ingredients_with_approvals():
    by_gtin, by_loose = approvals()
    return {a["ingredient"] for rows in (*by_gtin.values(), *by_loose.values()) for a, _ in rows}


_POSITIONS = {}


def search_positions(prepared, canonical):
    """Positions of approved products for this ingredient (retrieval only)."""
    if canonical not in ingredients_with_approvals():
        return set()
    if (ahead := getattr(prepared, "ahead", None)) is not None:
        return set(ahead.found["approved"].get(canonical, ()))
    return set(all_positions(prepared).get(canonical, ()))


def all_positions(prepared):
    """{ingredient: positions of its approved products}; goes through every product once."""
    products = prepared.universe.products
    cached = _POSITIONS.get(id(products))
    if cached is None or cached[0] is not products:
        index = {}
        by_gtin, by_loose = approvals()
        for i, p in enumerate(products):
            gtin = str(getattr(p, "gtin", None) or "")
            if (gtin and gtin in by_gtin) or (_chain(p), _text(p.name)) in by_loose:
                for name in {a["ingredient"] for a, _ in by_gtin.get(gtin, []) + by_loose.get((_chain(p), _text(p.name)), [])}:
                    if approval_for(name, p) is not None:
                        index.setdefault(name, set()).add(i)
        if len(_POSITIONS) > 4:
            _POSITIONS.clear()
        cached = _POSITIONS[id(products)] = (products, index)
    return cached[1]


@on_retire
def _drop_replaced_positions(prepared):
    """The entry keeps the whole product list alive (universe_retirement)."""
    products = prepared.universe.products
    for key, (held, _) in list(_POSITIONS.items()):
        if held is products:
            _POSITIONS.pop(key, None)


def project_quantity(canonical, product, unit):
    """A whole fruit approved as juice: package grams -> estimated millilitres."""
    approval = approval_for(canonical, product)
    conversion = approval and approval.get("conversion")
    if not conversion or unit != "ml" or product.usable_unit != "g" or not product.usable_quantity:
        return product
    return product.model_copy(update={
        "usable_quantity": round(product.usable_quantity * conversion["ml_per_g"], 3),
        "usable_unit": "ml",
        "quantity_confidence": "estimated",
    })


def juice_nutrition_reference(canonical, product):
    approval = approval_for(canonical, product)
    conversion = approval and approval.get("conversion")
    return conversion.get("nutrition_reference") if conversion else None
