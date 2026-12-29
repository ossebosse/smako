"""Project already collected, hash-verified catalog declarations for V2 policy.

No source requests, price changes, user data or guessed joins. This adapter only
fills the proven gap between retained source payloads and personal constraints.
Allergen absence and cooked yield remain unknown: catalog labels cannot prove them.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import threading
import unicodedata
from collections import defaultdict
from copy import deepcopy
from dataclasses import fields, is_dataclass, replace
from functools import lru_cache
from pathlib import Path
from threading import Lock, RLock
from time import monotonic

from app.services.personal_policy import ProductFacts
from app.services.universe_retirement import on_retire

from grocery_data.app.services.coop_refresh_configuration import COOP_VERIFIED_ONLINE_CONTEXT_IDS

FACTS_VERSION = "retained-catalog-facts-v14-store-allergens"
_CACHE = {}
_LOCK = RLock()
_KEY_LOCKS = {}
if hasattr(os, "register_at_fork"):  # In a plan process nobody would release one that is held.
    os.register_at_fork(after_in_child=_KEY_LOCKS.clear)


@lru_cache(maxsize=1)
def _supplier_image_gtins():
    from grocery_data.app.services.product_declarations import declarations

    return frozenset(row["gtin"].zfill(14) for row in declarations()
        if row.get("parser") in {"supplier-validoo-exact-gtin-v1",
                                              "garant-explicit-gs1-declaration-v1",
                                              "dabas-consumer-quantity-v1", "dabas-base-quantity-v2"}
                     and row.get("gtin"))


def _coop_bread_form_fields(raw):
    """Positive ready-to-eat Matbröd evidence, never a marketing-name guess."""
    description = raw.get("description")
    ingredients = raw.get("listOfIngredients")
    if not isinstance(description, str) or not isinstance(ingredients, str) or not ingredients.strip():
        return None
    category_fields = raw.get("navCategories")
    if not isinstance(category_fields, list):
        return None
    pending = list(category_fields)
    categories = []
    for _ in range(100):
        if not pending:
            break
        node = pending.pop()
        if isinstance(node, dict):
            categories.append(str(node.get("name", "")).casefold().strip())
            parents = node.get("superCategories")
            if isinstance(parents, list):
                pending.extend(parents)
    if "matbröd" not in categories or pending:
        return None
    consumer = raw.get("consumerInformationText", ())
    consumer = [v for v in consumer if isinstance(v, str)] if isinstance(consumer, list) else []
    claims = raw.get("claimReportingInformations")
    claims = claims.get("description", []) if isinstance(claims, dict) else []
    claims = claims if isinstance(claims, list) else []
    claim_text = [r["value"] for r in claims if isinstance(r, dict)
                  and r.get("languageCode") == "sv" and isinstance(r.get("value"), str)]
    context = " ".join([str(raw.get("name", "")), description, *categories, *consumer, *claim_text]).casefold()
    fields = {"name": raw.get("name"), "navCategories": deepcopy(raw.get("navCategories", [])),
              "description": description, "listOfIngredients": ingredients,
              "consumerInformationText": consumer,
              "claimReportingInformations.description": deepcopy(claims)}
    # A ready-to-eat statement conditional on baking/thawing is not proof of
    # the as-sold form. Negative preparation information wins over a positive.
    if re.search(r"\b(?:baka|bakas|grädda|gräddas|gräddning|ugn|halvgrädd\w*|förgrädd\w*|"
                 r"bake[ -]?off|deg|brödmix|brödblandning|fylld\w*|fyllt|fyllning|"
                 r"kaffebröd|brioche|kaka|kakor|muffin\w*|fryst\w*|djupfryst\w*|tina|tinas|upptining|"
                 r"uppvärmning|värmas|tillagas|tillagning|måste)\b", context) or re.search(
                     r"\b(?:inte|ej|aldrig)\b.{0,60}\b(?:äta|ätas|servera|serveras|avnjuta|avnjutas)\b|"
                     r"\b(?:äta|ätas|serveras)\b.{0,15}\b(?:inte|ej)\b", context):
        return "not_ready_plain_bread", fields
    if not re.search(r"\b(?:äta|ätas|servera|serveras|avnjuta|avnjutas)\s+(?:precis\s+)?som\s+(?:den|det|de)\s+är\b", description.casefold()):
        return None
    return "ready_baked_bread", fields


def _coop_energy_evidence(raw, *, basis_quantity, basis_unit):
    """Veto gross declaration contradictions; never correct or derive energy.

    EU 1169/2011 Annex XIV uses separately rounded kJ/kcal nutrient factors
    (e.g. 37/9 for fat and 8/2 for fibre). Exact conversion is inappropriate:
    https://eur-lex.europa.eu/eli/reg/2011/1169/oj
    Our conservative integrity screen permits max(8 kJ, 8% of the larger
    energy) on the ORIGINAL declared basis. This is neither a legal tolerance
    nor proof of equivalence. The separate >1000 kcal/100g veto exceeds the
    dietary-fat factor with margin; no mass ceiling applies to ml without
    density. Thresholds remain unknown, and macros are not used to infer kcal.
    """
    entries = [deepcopy(row) for row in raw.get("nutrientLinks", ())
               if isinstance(row, dict) and row.get("description") == "Energi"
               and row.get("unit") in {"Kilokalori", "Kilojoule"}]
    if not entries:
        return None
    reasons, values = [], {}
    for source_unit, key in (("Kilokalori", "kcal"), ("Kilojoule", "kj")):
        rows = [row for row in entries if row["unit"] == source_unit]
        if len(rows) > 1:
            reasons.append(f"{key}_duplicate")
            continue
        if not rows:
            continue
        row = rows[0]
        amounts = row.get("amount")
        if not isinstance(amounts, list) or len(amounts) != 1:
            reasons.append(f"{key}_invalid_amount")
            continue
        accuracy = row.get("amountAccuracy", {})
        if not isinstance(accuracy, dict):
            reasons.append(f"{key}_invalid_accuracy")
            continue
        if accuracy.get("code") not in (None, "EXACT"):
            continue  # A declared bound is not a point value or a pair member.
        try:
            value = float(amounts[0])
        except (TypeError, ValueError, OverflowError):
            reasons.append(f"{key}_invalid_amount")
            continue
        if isinstance(amounts[0], bool) or not math.isfinite(value) or value < 0:
            reasons.append(f"{key}_invalid_amount")
        else:
            values[key] = value
    pair = None
    if "kcal" in values and "kj" in values:
        converted = values["kcal"] * 4.184
        difference = abs(values["kj"] - converted)
        tolerance = max(8.0, 0.08 * max(values["kj"], converted))
        if not math.isfinite(converted) or difference > tolerance:
            reasons.append("energy_pair_mismatch")
        # Preserve only finite calculated diagnostics in serializable evidence.
        pair = {"reference_kj_per_kcal": 4.184,
                "absolute_tolerance_kj": 8.0, "relative_tolerance": 0.08}
    if basis_unit == "g" and basis_quantity and "kcal" in values:
        per_100g = values["kcal"] / basis_quantity * 100
        if not math.isfinite(per_100g) or per_100g > 1000:
            reasons.append("kcal_above_conservative_mass_ceiling")
    return {
        "policy": "coop-explicit-energy-integrity-v1",
        "status": "conflict" if reasons else "no_conflict_detected",
        "reasons": reasons,
        "raw_fields": {"nutrientLinks": entries,
                       "nutrientInformation": deepcopy(raw.get("nutrientInformation", []))},
        "basis_quantity": basis_quantity, "basis_unit": basis_unit,
        "pair_check": pair,
    }


_AXFOOD_NUTRIENTS = {
    ("energi", "kilokalori"): "kcal",
    ("protein", "gram"): "protein_g",
    ("kolhydrat", "gram"): "carbs_g",
    ("fett", "gram"): "fat_g",
}
# GS1 precision on Axfood declarations. "CA" (approximately) is the ordinary
# declared average value, as on the package (owner decision 2026-10-22); a
# threshold such as "less than" is never an exact amount.
_AXFOOD_DECLARED_PRECISION = {None, "", "CA", "APPROXIMATELY", "EXACT"}


def _axfood_nutrition(raw):
    """Per-100 g/ml values from one unprepared Axfood nutrient header."""
    headers = raw.get("nutrientHeaders")
    conflicts, limits, nutrition = [], [], {}
    headers = [h for h in headers if isinstance(h, dict)] if isinstance(headers, list) else []
    # Packages often add a per-serving declaration beside the per-100 g/ml
    # one. Use the single by-measure header on a 100 basis, else the single
    # by-measure header; anything else is ambiguous.
    measured = [h for h in headers if h.get("nutrientBasisQuantityTypeCode") == "BY_MEASURE"]
    per_hundred = [h for h in measured if str(h.get("nutrientBasisQuantity")).strip() in {"100", "100.0"}]
    chosen = per_hundred if len(per_hundred) == 1 else measured if len(measured) == 1 and not per_hundred else []
    if len(chosen) != 1:
        return None, None, None, ["nutrition_basis"], limits, nutrition
    header = chosen[0]
    unit = {"gram": "g", "milliliter": "ml", "millilitre": "ml"}.get(
        str(header.get("nutrientBasisQuantityMeasurementUnitCode") or "").casefold())
    try:
        amount = float(str(header.get("nutrientBasisQuantity")).replace(",", "."))
    except (TypeError, ValueError):
        amount = math.nan
    if (unit is None or header.get("nutrientBasisQuantityTypeCode") != "BY_MEASURE"
            or header.get("preparationStateCode") not in (None, "", "UNPREPARED")
            or not math.isfinite(amount) or amount <= 0):
        return None, None, None, ["nutrition_basis"], limits, nutrition
    values, energy_kj = defaultdict(list), []
    for row in header.get("nutrientDetails") or ():
        if not isinstance(row, dict):
            continue
        kind = (str(row.get("nutrientTypeCode") or "").casefold(),
                str(row.get("measurementUnitCode") or "").casefold())
        key = _AXFOOD_NUTRIENTS.get(kind)
        if key is None and kind != ("energi", "kilojoule"):
            continue
        try:
            value = float(str(row.get("quantityContained")).replace(",", "."))
        except (TypeError, ValueError):
            conflicts.append(f"nutrition.{key or 'energy'}")
            continue
        precision = row.get("measurementPrecisionCode")
        if precision is not None and not isinstance(precision, str):
            conflicts.append(f"nutrition.{key or 'energy'}")
            continue
        if precision not in _AXFOOD_DECLARED_PRECISION:
            if key:
                limits.append({"field": key, "amount": [row.get("quantityContained")], "accuracy": precision,
                               "basis_quantity": amount, "basis_unit": unit})
            continue
        if not math.isfinite(value) or value < 0:
            conflicts.append(f"nutrition.{key or 'energy'}")
        elif key:
            values[key].append(value * 100 / amount)
        else:
            energy_kj.append(value * 100 / amount)
    nutrition = {k: rows[0] for k, rows in values.items() if len(rows) == 1 and f"nutrition.{k}" not in conflicts}
    conflicts.extend(f"nutrition.{k}" for k, rows in values.items() if len(rows) != 1)
    # Both energy units are declared; they must agree within the same
    # integrity screen as Coop: max(8 kJ, 8 % of the larger energy) on the
    # declared basis (1 kcal = 4.184 kJ).
    declared_kj = energy_kj[0] * amount / 100 if len(energy_kj) == 1 else None
    declared_kcal_kj = nutrition["kcal"] * amount / 100 * 4.184 if "kcal" in nutrition else None
    if declared_kj is not None and declared_kcal_kj is not None and abs(declared_kj - declared_kcal_kj) > max(
            8.0, 0.08 * max(declared_kj, declared_kcal_kj)):
        nutrition.pop("kcal")
        conflicts.extend(("nutrition.kcal", "nutrition.energy"))
    basis = f"Produktdeklaration per {amount:g} {unit}; omräknad till 100 {unit}"
    return unit, basis, amount, conflicts, limits, nutrition


_CITYGROSS_NUTRIENTS = {
    ("ener-", "kilokalori"): "kcal",
    ("pro-", "gram"): "protein_g",
    ("choavl", "gram"): "carbs_g",
    ("fat", "gram"): "fat_g",
}
# City Gross serialises GS1 codes as integers. Retained rows show 0 on
# ordinary point values and 1 on a "<0,5 g" sugar line; preparation state 0
# is the as-sold declaration (dry pasta: 359 kcal/100 g). Anything else is
# kept as an undeclared limit or rejected, never guessed.
_CITYGROSS_POINT_PRECISION = 0
_CITYGROSS_UNPREPARED = 0


def _citygross_extension(raw):
    extension = raw.get("foodAndBeverageExtension")
    return extension if isinstance(extension, dict) else {}


def _citygross_nutrition(raw):
    """Per-100 g/ml values from one as-sold City Gross GS1 declaration.

    Catalogue rows (``/api/v1/Loop54/products``) carry the supplier's GS1
    nutrient information. A per-serving declaration often sits beside the
    per-100 one; use the single as-sold 100 basis, else the single as-sold
    measured basis. Anything else is ambiguous and stays unknown.
    """
    rows = _citygross_extension(raw).get("nutrientInformations")
    # Non-food rows carry an empty placeholder (basis 0, nutrients null).
    rows = [r for r in rows if isinstance(r, dict) and r.get("nutrients")] if isinstance(rows, list) else []
    conflicts, limits, nutrition = [], [], {}
    as_sold = [r for r in rows if r.get("preparationState") == _CITYGROSS_UNPREPARED
               and not isinstance(r.get("preparationState"), bool)]
    per_hundred = [r for r in as_sold if r.get("nutrientBasisQuantity") in (100, 100.0)]
    chosen = per_hundred if len(per_hundred) == 1 else as_sold if len(as_sold) == 1 and not per_hundred else []
    if len(chosen) != 1:
        return None, None, None, ["nutrition_basis"] if rows else [], limits, nutrition
    header = chosen[0]
    unit = {"gram": "g", "milliliter": "ml", "millilitre": "ml"}.get(
        str(header.get("nutrientBasisQuantityUnit") or "").casefold())
    amount = header.get("nutrientBasisQuantity")
    if (unit is None or isinstance(amount, bool) or not isinstance(amount, (int, float))
            or not math.isfinite(amount) or amount <= 0):
        return None, None, None, ["nutrition_basis"], limits, nutrition
    values, energy_kj = defaultdict(list), []
    for row in header.get("nutrients") or ():
        if not isinstance(row, dict):
            continue
        kind = (str(row.get("typeCode") or "").casefold(), str(row.get("unitOfMeasure") or "").casefold())
        key = _CITYGROSS_NUTRIENTS.get(kind)
        if key is None and kind != ("ener-", "kilojoule"):
            continue
        value = row.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            conflicts.append(f"nutrition.{key or 'energy'}")
            continue
        precision = row.get("measurementPrecision")
        if precision != _CITYGROSS_POINT_PRECISION or isinstance(precision, bool):
            if key:
                limits.append({"field": key, "amount": [value], "accuracy": precision,
                               "basis_quantity": amount, "basis_unit": unit})
            continue
        if not math.isfinite(value) or value < 0:
            conflicts.append(f"nutrition.{key or 'energy'}")
        elif key:
            values[key].append(value * 100 / amount)
        else:
            energy_kj.append(value * 100 / amount)
    nutrition = {k: found[0] for k, found in values.items() if len(found) == 1 and f"nutrition.{k}" not in conflicts}
    conflicts.extend(f"nutrition.{k}" for k, found in values.items() if len(found) != 1)
    # Same integrity screen as Coop and Axfood: max(8 kJ, 8 %) on the
    # declared basis, and no more than 1000 kcal per 100 g.
    declared_kj = energy_kj[0] * amount / 100 if len(energy_kj) == 1 else None
    declared_kcal_kj = nutrition["kcal"] * amount / 100 * 4.184 if "kcal" in nutrition else None
    if "kcal" in nutrition and (
        (declared_kj is not None and abs(declared_kj - declared_kcal_kj) > max(
            8.0, 0.08 * max(declared_kj, declared_kcal_kj)))
        or (unit == "g" and nutrition["kcal"] > 1000)
    ):
        nutrition.pop("kcal")
        conflicts.extend(("nutrition.kcal", "nutrition.energy"))
    basis = f"Produktdeklaration per {amount:g} {unit}; omräknad till 100 {unit}"
    return unit, basis, amount, conflicts, limits, nutrition


# "200G/5L", "180ML/4L", "8P/4L": a concentrate sold to make a volume. Its
# single declaration may be for the made-up product; preparationState does not
# say (bouillon rows carry 6 and 318 kcal/100, both state 0).
_RECONSTITUTED = re.compile(r"/\s*\d+(?:[.,]\d+)?\s*(?:l|dl|cl|ml|liter)\b", re.IGNORECASE)
# A dry staple declared below this share of its SLV dry reference is a cooked
# basis printed as the only declaration (seen: jasmine rice 136 kcal/100 g).
_DRY_REFERENCE_MIN_SHARE = 0.6


def _drop_nutrition(fact, reason):
    sources = {k: v for k, v in fact.field_sources.items()
               if not k.startswith("nutrition") or k == "nutrition_limits"}
    return replace(fact, nutrition={}, nutrition_unit=None, nutrition_basis=None, field_sources=sources,
                   conflicts=tuple(dict.fromkeys((*fact.conflicts, reason))))


@lru_cache(maxsize=1)
def _dry_reference_kcal():
    from app.services.nutrition_reference import MAPPINGS, macro_values, reference_data

    foods = reference_data()["foods"]
    return {name: macro_values(foods[str(identity)]["nutrients"])["kcal"]
            for identity, (name, preparation) in MAPPINGS.items() if preparation == "dry"}


def citygross_basis_checked(product, fact):
    """City Gross declarations carry no reliable preparation state.

    Keep one only when its basis is the product's own sale unit and, for a
    dry staple with an SLV dry reference, it is plausibly the dry food.
    """
    if not fact.nutrition:
        return fact
    if product.package_unit in {"g", "ml"} and fact.nutrition_unit != product.package_unit:
        return _drop_nutrition(fact, "nutrition_basis_unit")
    reference = _dry_reference_kcal().get(product.canonical_food or "")
    if (reference and "kcal" in fact.nutrition and fact.nutrition_unit == "g"
            and fact.nutrition["kcal"] < _DRY_REFERENCE_MIN_SHARE * reference):
        return _drop_nutrition(fact, "nutrition_prepared_basis_suspected")
    return fact


def _gs1_marking_codes(raw, chain):
    """Exact GS1 T3777 marking codes (Coop accreditedTags, City Gross markings)."""
    field = {"coop": "accreditedTags", "citygross": "markings"}.get(chain)
    values = raw.get(field) if field else None
    return {t.get("code") for t in values if isinstance(t, dict)} if isinstance(values, list) else set()


def project_raw_facts(raw, *, chain, product_id, snapshot_id, source_reference, observed_at=None):
    """Known explicit retailer fields only; no name/brand/image inference."""
    if chain == "coop":
        ingredients = raw.get("listOfIngredients")
    elif chain in {"hemkop", "willys"}:
        # Product-detail documents (/axfood/rest/p/{code}); catalogue rows
        # carry no ingredient field.
        ingredients = raw.get("ingredients")
    elif chain == "citygross":
        # The catalogue row itself carries the GS1 ingredient statement.
        ingredients = _citygross_extension(raw).get("ingredientStatement")
    else:
        ingredients = None
    organic = None
    if chain in {"coop", "citygross"}:
        tags = _gs1_marking_codes(raw, chain)
        if tags & {"EU_ORGANIC_FARMING", "KRAV_MARK"}:
            organic = True
    elif chain in {"hemkop", "willys"}:
        tags = set(raw.get("labels", []))
        positive = bool(tags & {"eu_ecological", "krav"})
        negative = raw.get("nonEkoProduct") is True
        # Contradictory boolean/marking must not become a positive assertion.
        organic = (
            None if positive and negative else True if positive else False if negative else None
        )
    nutrition, unit, basis = {}, None, None
    energy_quantity, energy_evidence = None, None
    conflicts = []
    limits = []
    if chain == "coop":
        declarations = raw.get("nutrientInformation", [])
        if len(declarations) == 1:
            header = declarations[0].get("header", {})
            code = header.get("nutrientBasisQuantityUnit", {}).get("code")
            amount = header.get("nutrientBasisQuantity")
            if (
                code in {"GRM", "MLT"}
                and header.get("preparationState", {}).get("code") in {None, "UNPREPARED"}
                and header.get("nutrientBasisQuantityType") == "BY_MEASURE"
                and isinstance(amount, (float, int))
                and not isinstance(amount, bool)
                and math.isfinite(amount)
                and amount > 0
            ):
                unit = {"GRM": "g", "MLT": "ml"}[code]
                energy_quantity = amount
                fields = {
                    ("Energi", "Kilokalori"): "kcal",
                    ("Protein", "Gram"): "protein_g",
                    ("Kolhydrat", "Gram"): "carbs_g",
                    ("Fett", "Gram"): "fat_g",
                }
                values = defaultdict(list)
                for nutrient in raw.get("nutrientLinks", []):
                    if not isinstance(nutrient, dict):
                        continue
                    key = fields.get((nutrient.get("description"), nutrient.get("unit")))
                    raw_values = nutrient.get("amount", [])
                    raw_accuracy = nutrient.get("amountAccuracy", {})
                    accuracy = raw_accuracy.get("code") if isinstance(raw_accuracy, dict) else "UNKNOWN"
                    if key and accuracy not in (None, "EXACT"):
                        limits.append({"field": key, "amount": raw_values,
                                       "accuracy": accuracy, "basis_quantity": amount,
                                       "basis_unit": unit})
                        continue  # A threshold is not an exact declared value.
                    if key and (not isinstance(raw_values, list) or len(raw_values) != 1):
                        conflicts.append("nutrition." + key)
                    if key and isinstance(raw_values, list) and len(raw_values) == 1:
                        try:
                            value = float(raw_values[0])
                        except (TypeError, ValueError, OverflowError):
                            conflicts.append("nutrition." + key)
                            continue
                        if math.isfinite(value) and value >= 0:
                            values[key].append(value * 100 / amount)
                        else:
                            conflicts.append("nutrition." + key)
                nutrition = {
                    key: rows[0]
                    for key, rows in values.items()
                    if len(rows) == 1
                    and math.isfinite(rows[0])
                    and "nutrition." + key not in conflicts
                }
                conflicts.extend(
                    f"nutrition.{key}" for key, rows in values.items() if len(rows) != 1
                )
                basis = f"Produktdeklaration per {amount:g} {unit}; omräknad till 100 {unit}"
        elif declarations:
            conflicts.append("nutrition_basis")
    elif chain in {"hemkop", "willys"} and raw.get("nutrientHeaders"):
        unit, basis, energy_quantity, axfood_conflicts, axfood_limits, nutrition = _axfood_nutrition(raw)
        conflicts.extend(axfood_conflicts)
        limits.extend(axfood_limits)
    elif chain == "citygross":
        unit, basis, energy_quantity, gs1_conflicts, gs1_limits, nutrition = _citygross_nutrition(raw)
        conflicts.extend(gs1_conflicts)
        limits.extend(gs1_limits)
        if nutrition and _RECONSTITUTED.search(str(raw.get("descriptiveSize") or "")):
            unit, basis, nutrition = None, None, {}
            conflicts.append("nutrition_preparation")
    if chain == "coop" and raw.get("nutrientInformation") and basis is None:
        conflicts.append("nutrition_basis")
    if chain == "coop":
        energy_evidence = _coop_energy_evidence(raw, basis_quantity=energy_quantity, basis_unit=unit)
        if energy_evidence and energy_evidence["status"] == "conflict":
            nutrition.pop("kcal", None)
            conflicts.extend(("nutrition.kcal", "nutrition.energy"))
    tags = _gs1_marking_codes(raw, chain)
    vegan = bool(
        tags & {"EUROPEAN_V_LABEL_VEGAN", "VEGAN_SOCIETY_VEGAN_LOGO", "100_PERCENT_VEGANSKT"}
    )
    animal_positive = bool(tags & {"KOTT_FRAN_SVERIGE", "SVENSK_FAGEL", "MJOLK_FRAN_SVERIGE"})
    animal_positive |= bool(
        set(raw.get("labels", [])) & {"meat_from_sweden", "swedish_bird", "milk_from_sweden"}
    )
    # Only positive ingredient evidence. Absence of these words proves nothing.
    if isinstance(ingredients, str):
        composition = re.split(
            r"kan innehålla|spår av|may contain", ingredients, flags=re.IGNORECASE
        )[0]
        animal_positive |= bool(
            re.search(
                r"\b(mjölk|komjölk|getmjölk|grädde|ägg|äggula|äggvita|kycklingkött|nötkött|fläskkött)\b",
                composition,
                re.IGNORECASE,
            )
        )
    animal = (
        None if vegan and animal_positive else False if vegan else True if animal_positive else None
    )
    if vegan and animal_positive:
        conflicts.append("animal")
    if chain in {"willys", "hemkop"} and positive and negative:
        conflicts.append("organic")
    frozen_fields = {}
    classifications = {}
    if chain == "coop":
        # Exact positive retailer declarations, not an inferred flattened
        # category or a storage temperature shared by unrelated foods.
        consumer = raw.get("consumerInformationText", ())
        if isinstance(consumer, list) and any(isinstance(v, str) and v.strip().casefold() in {"fryst", "frysta", "djupfryst", "djupfrysta"} for v in consumer):
            frozen_fields["consumerInformationText"] = consumer
        claims = raw.get("claimReportingInformations", {})
        descriptions = claims.get("description", ()) if isinstance(claims, dict) else ()
        if isinstance(descriptions, list) and any(isinstance(v, dict) and v.get("languageCode") == "sv"
                and str(v.get("value", "")).strip().casefold() in {"fryst", "frysta", "djupfryst", "djupfrysta"} for v in descriptions):
            frozen_fields["claimReportingInformations.description"] = descriptions
        if frozen_fields:
            classifications["frozen"] = frozen_fields
        bread_form = _coop_bread_form_fields(raw)
        if bread_form and (bread_form[0] != "ready_baked_bread" or not frozen_fields):
            classifications[bread_form[0]] = bread_form[1]
    elif chain in {"willys", "hemkop"}:
        labels = raw.get("labels")
        if isinstance(labels, list) and "frozen" in labels:
            classifications["frozen"] = {"labels": deepcopy(labels)}
    # Owner decision 2026-11-17: the store's own declaration is the allergen
    # information. Its ingredient list is complete for allergy and Ät inte checks.
    from app.services.store_allergens import declared_allergens

    structured = None
    if chain == "citygross":
        allergy = _citygross_extension(raw).get("allergenInformation")
        structured = allergy.get("allergens") if isinstance(allergy, dict) else None
    allergens = declared_allergens(ingredients, structured)
    fact = ProductFacts(
        source=source_reference,
        source_product_id=product_id,
        source_snapshot_id=snapshot_id,
        retailer_product_id=str(raw.get("id") if chain in {"coop", "citygross"} else raw.get("code") or ""),
        product_classification=tuple(classifications),
        ingredients_complete=allergens is not None,
        ingredient_evidence_kind="store_declaration" if allergens is not None else None,
        allergens_checked=allergens[0] if allergens else (),
        allergens_present=allergens[1] if allergens else (),
        allergens_trace=allergens[2] if allergens else (),
        ingredients=(ingredients,) if isinstance(ingredients, str) and ingredients.strip() else (),
        organic=organic,
        nutrition=nutrition,
        nutrition_unit=unit,
        nutrition_basis=basis,
        nutrition_preparation="draining_unknown"
        if (
            isinstance(ingredients, str)
            and re.search(r"\b(lake|avrunnen|avrunnet|avrunna)\b", ingredients, re.IGNORECASE)
            or re.search(
                r"\b(mozzarella|feta|salladsost)\b", str(raw.get("name", "")), re.IGNORECASE
            )
        )
        else "as_sold",
        animal=animal,
        observed_at=observed_at,
        conflicts=tuple(dict.fromkeys(conflicts)),
    )
    evidence = {
        "source": source_reference,
        "product_id": product_id,
        "source_product_id": str(raw.get("id") or raw.get("code") or product_id),
        "snapshot_id": snapshot_id,
        "observed_at": observed_at,
        "market": "SE",
    }
    fields = {
        "organic": organic,
        "animal": animal,
        "ingredients": fact.ingredients or None,
        "nutrition_basis": basis,
        "nutrition_unit": unit,
        **{f"nutrition.{k}": v for k, v in nutrition.items()},
    }
    image_identity = None
    if chain in {"willys", "hemkop"}:
        # Axfood's exact product image key can carry a checksum-valid EAN even
        # when the catalogue row omits its GTIN. It is identity evidence only:
        # neither a nutrient declaration nor an offer is inferred from it.
        from grocery_data.app.domain.identifiers import InvalidGtinError, normalize_gtin

        image = raw.get("image")
        url = image.get("url") if isinstance(image, dict) else None
        match = re.fullmatch(
            r"https://assets\.axfood\.se/image/upload/[^?#]+/([0-9]{13,14})_[A-Za-z0-9]+_s[0-9]+",
            url or "",
        )
        if match and _supplier_image_gtins():
            try:
                gtin = normalize_gtin(match.group(1)).normalized_gtin
                if gtin.zfill(14) in _supplier_image_gtins():
                    image_identity = {
                        **evidence, "gtin": gtin,
                        "image_url": url, "method": "checksum_valid_exact_retained_product_image_key",
                        "raw_fields": {key: raw.get(key) for key in
                                       ("name", "manufacturer", "displayVolume")},
                    }
            except InvalidGtinError:
                pass
    return replace(
        fact, field_sources={**{k: (dict(evidence),) for k, v in fields.items() if v is not None},
                            **({"retailer_image_gtin": (image_identity,)} if image_identity else {}),
                            **({"nutrition.energy": ({**evidence, **energy_evidence},),
                                **({"nutrition.kcal": ({**evidence, **energy_evidence},)}
                                   if energy_evidence["status"] == "conflict" or "kcal" in nutrition else {})}
                               if energy_evidence else {}),
                            **({"product_classification": tuple({**evidence, "value": value, "raw_fields": fields,
                                "identity_method": "hash_verified_retained_product_fields"}
                                for value, fields in classifications.items())} if classifications else {}),
                            **({"nutrition_limits": tuple({**evidence, **r} for r in limits)}
                               if limits else {})}
    )


def _fact_json(value):
    # JSON walks the nested values itself. asdict would first deep-copy every
    # source document, even though hashing never mutates or retains that tree.
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: getattr(value, field.name) for field in fields(value)}
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def facts_version(facts):
    """Hash the exact previous canonical bytes without a second whole fact tree.

    No value is memoized: changed fields, negatives and newly added products
    always participate. Streaming the outer list bounds temporary memory while
    retaining the existing fact version, including its whitespace/Unicode rules.
    """
    digest = hashlib.sha256()
    digest.update(b"[")
    from app.services.plan_jobs import check_cancelled
    for position, (key, fact) in enumerate(sorted(facts.items())):
        if position % 256 == 0:
            check_cancelled()
        if position:
            digest.update(b",")
        digest.update(json.dumps([list(key), fact], default=_fact_json,
                                 sort_keys=True, ensure_ascii=False,
                                 separators=(",", ":")).encode())
    digest.update(b"]")
    return FACTS_VERSION + ":" + digest.hexdigest()


def identity_variant_conflicts(products):
    """Veto fact propagation, never invalidate independently observed facts.

    A canonical value equal to the displayed name is a fallback label, not an
    independently established food classification. GTIN and exact package are
    checked by the caller. Names never establish identity or transfer prices.
    """
    def text(value):
        return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())

    reasons = []
    for field in ("product_form", "canonical_food"):
        values = set()
        for product in products:
            value = text(getattr(product, field))
            if field == "canonical_food" and value == text(product.name):
                continue
            if value:
                values.add(value)
        if len(values) > 1:
            reasons.append(field)
    # Brands: chains spell one GTIN's brand differently (Primat "Svenskt
    # smör", Coop "Arla" for Arla's butter whose ICA name ends "82% Arla").
    # A brand named in the other product's name is the same maker; any other
    # difference still vetoes (Milda vs Milda Culinesse, 2026-09-16).
    def brand_agrees(a, b):
        brand_a, brand_b = text(a.brand), text(b.brand)
        if not brand_a or not brand_b or brand_a == brand_b:
            return True
        return bool(re.search(rf"(?<!\w){re.escape(brand_a)}(?!\w)", text(b.name))
                    or re.search(rf"(?<!\w){re.escape(brand_b)}(?!\w)", text(a.name)))
    if any(not brand_agrees(a, b) for i, a in enumerate(products) for b in products[i + 1:]):
        reasons.append("brand")
    percentages = {
        tuple(sorted(float(x.replace(",", "."))
                     for x in re.findall(r"(\d+(?:[.,]\d+)?)\s*%", p.name)))
        for p in products
    } - {()}
    if len(percentages) > 1:
        reasons.append("percentage_variant")
    if len({(p.package_quantity, p.package_unit) for p in products}) > 1:
        reasons.append("package")
    return tuple(reasons)


class FactsCollection(dict):
    """Public, immutable-by-convention projection with a content version."""

    def __init__(self, values, *, source_manifests=(), version=None):
        """``version`` only when it already says exactly what ``values`` hold."""
        super().__init__(values)
        self.source_manifests = tuple(source_manifests)
        self.version = version or facts_version(self)


def complete_identity_facts(prepared, original):
    """Facts only, using the existing checked GTIN + exact package identity.

    Swedish observations of the same GTIN and package may fill absent fields,
    however far apart in time (owner decision 2026-11-30: content, not prices).
    Conflicting variants, declarations or bases never supply convenient values.
    Product objects, price observations and their timestamps are never mutated.
    """
    from grocery_data.app.domain.identifiers import InvalidGtinError, normalize_gtin

    result = dict(original)
    for positions in prepared.product_search_index.groups.values():
        products = [prepared.universe.products[i] for i in positions]
        if len(products) < 2 or any(not p.gtin or not p.package_quantity for p in products):
            continue
        if any(p.chain not in {"coop", "hemkop", "willys", "ica", "citygross"} for p in products):
            continue
        try:
            if len({normalize_gtin(p.gtin).normalized_gtin for p in products}) != 1:
                continue
        except InvalidGtinError:
            continue

        # Declarations describe the product, not today's price: no age limit
        # between the joined observations (owner decision 2026-11-30).
        if any(p.source_provenance is None for p in products):
            continue
        if identity_variant_conflicts(products):
            # Quarantine this cross-source join. An optional ambiguous listing
            # cannot taint the original store's independently retained facts.
            continue
        entries = [
            original[(p.store_id, p.product_id)]
            for p in products
            if (p.store_id, p.product_id) in original
            and original[(p.store_id, p.product_id)].source_product_id == p.product_id
            and original[(p.store_id, p.product_id)].source_snapshot_id
            == p.source_provenance.source_snapshot_id
        ]
        if not entries:
            continue
        markets = {
            e.get("market")
            for f in entries
            for values in f.field_sources.values()
            for e in values
            if e.get("market")
        }
        if markets - {"SE"}:
            continue
        changes, sources = {}, {}
        conflicts = set().union(*(set(f.conflicts) for f in entries))
        for field in ("organic", "animal", "ingredients"):
            known = [
                (getattr(f, field), f)
                for f in entries
                if getattr(f, field) is not None and getattr(f, field) != ()
            ]
            distinct = {json.dumps(v, ensure_ascii=False, sort_keys=True) for v, _ in known}
            if len(distinct) > 1 or field in conflicts:
                conflicts.add(field)
                changes[field] = () if field == "ingredients" else None
            elif known:
                changes[field] = known[0][0]
            if known:
                sources[field] = tuple(
                    e
                    for _, f in known
                    for e in f.field_sources.get(
                        field,
                        (
                            {
                                "source": f.source,
                                "product_id": f.source_product_id,
                                "snapshot_id": f.source_snapshot_id,
                                "observed_at": f.observed_at,
                            },
                        ),
                    )
                )
        nutritional = [f for f in entries if f.nutrition]
        # Reference basis must agree exactly; do not mix raw/prepared or g/ml.
        bases = {
            (f.nutrition_unit, f.nutrition_basis, f.nutrition_preparation) for f in nutritional
        }
        nutrition = {}
        if len(bases) > 1 or "nutrition_basis" in conflicts:
            conflicts.add("nutrition_basis")
        elif nutritional:
            (
                changes["nutrition_unit"],
                changes["nutrition_basis"],
                changes["nutrition_preparation"],
            ) = next(iter(bases))
            for key in set().union(*(f.nutrition.keys() for f in nutritional)):
                field = "nutrition." + key
                known = [(f.nutrition[key], f) for f in nutritional if key in f.nutrition]
                if len({v for v, _ in known}) == 1 and field not in conflicts:
                    nutrition[key] = known[0][0]
                else:
                    conflicts.add(field)
                sources[field] = tuple(
                    e
                    for _, f in known
                    for e in f.field_sources.get(
                        field,
                        (
                            {
                                "source": f.source,
                                "product_id": f.source_product_id,
                                "snapshot_id": f.source_snapshot_id,
                                "observed_at": f.observed_at,
                            },
                        ),
                    )
                )
        if nutritional:
            changes["nutrition"] = nutrition
            if len(bases) > 1 or "nutrition_basis" in conflicts:
                changes.update(nutrition_unit=None, nutrition_basis=None)
        if "nutrition.energy" in conflicts:
            # Rejected kcal is intentionally absent from nutrition above, but
            # its original pair must accompany the conflict across exact joins.
            for field in ("nutrition.energy", "nutrition.kcal"):
                sources[field] = tuple(e for f in entries for e in f.field_sources.get(field, ()))
        for p in products:
            key = (p.store_id, p.product_id)
            current = original.get(key) or ProductFacts(
                source="verified-gtin-facts",
                source_product_id=p.product_id,
                source_snapshot_id=p.source_provenance.source_snapshot_id,
            )
            result[key] = replace(
                current,
                **changes,
                field_sources={**current.field_sources, **sources},
                conflicts=tuple(sorted(conflicts)),
            )
    from app.services.reviewed_ingredients import enrich_ingredients

    return FactsCollection(enrich_ingredients(prepared, complete_coop_retailer_facts(prepared, result)))



def complete_coop_retailer_facts(prepared, original):
    """Reuse verified catalog facts, never catalog prices, via opaque retailer ID.

    A DKE externalId is NOT declared to be a GTIN. It must match an existing
    Coop catalog id with explicit EAN, exact display variant/brand/package and
    concurrent source observations. Unknown or conflicting matches stay unknown.
    """
    from grocery_data.app.domain.identifiers import InvalidGtinError, normalize_gtin

    def label(value):
        return " ".join(unicodedata.normalize("NFKC", value or "").casefold()
                        .replace("®", "").replace("™", "").split())

    donors = defaultdict(list)
    for p in prepared.universe.products:
        provenance = p.source_provenance
        fact = original.get((p.store_id, p.product_id))
        if not (p.chain == "coop" and provenance and provenance.source_provider == "own"
                and provenance.source_channel == "catalog" and p.gtin and fact
                and fact.source_product_id == p.product_id
                and fact.source_snapshot_id == provenance.source_snapshot_id
                and fact.retailer_product_id == p.gtin and not fact.conflicts):
            continue
        try:
            normalize_gtin(p.gtin)
        except InvalidGtinError:
            continue
        donors[fact.retailer_product_id].append((p, fact))
    result = dict(original)
    for p in prepared.universe.products:
        provenance = p.source_provenance
        key = (p.store_id, p.product_id)
        if (key in original or p.chain != "coop" or not provenance
                or provenance.source_provider != "own" or provenance.source_channel != "offers"
                or p.price_context_type != "physical_store" or p.coverage != "offers_only"
                or provenance.retailer_id_namespace != "coop:public-product"
                or not provenance.retailer_identity_source_sha256
                or not provenance.retailer_product_id or not p.brand or not p.package_quantity):
            continue
        matches = donors.get(provenance.retailer_product_id, [])
        if not matches:
            continue
        def compatible(donor, p=p, provenance=provenance):
            dp = donor.source_provenance
            return (label(p.name) == label(donor.name)
                    and label(p.brand) == label(donor.brand)
                    and p.package_quantity == donor.package_quantity
                    and p.package_unit == donor.package_unit
                    and p.sale_model == donor.sale_model
                    and p.usable_quantity == donor.usable_quantity
                    and p.usable_unit == donor.usable_unit
                    and dp is not None)
        if not all(compatible(donor) for donor, _ in matches):
            continue  # A collision cannot be settled by picking the first row.
        fields = ('nutrition', 'nutrition_unit', 'nutrition_basis', 'nutrition_preparation',
                  'ingredients', 'organic', 'animal', 'conflicts')
        signatures = {json.dumps({**{k: getattr(f, k) for k in fields},
            'limits': [{k: e.get(k) for k in ('field', 'amount', 'accuracy', 'basis_quantity', 'basis_unit')}
                       for e in f.field_sources.get('nutrition_limits', ())]}, sort_keys=True)
                      for _, f in matches}
        if len(signatures) != 1:
            continue
        fact = matches[0][1]  # All relevant values explicitly agreed above.
        evidence = {'namespace': 'coop:public-product',
                    'retailer_product_id': provenance.retailer_product_id,
                    'offer_source_sha256': provenance.retailer_identity_source_sha256,
                    'offer_snapshot_id': provenance.source_snapshot_id,
                    'catalog_ean': matches[0][0].gtin,
                    'method': 'exact_retailer_id_name_brand_package_concurrent_catalog',
                    'catalog_sources': [dict(source) for _, f in matches
                        for sources in f.field_sources.values() for source in sources]}
        result[key] = replace(fact, source='verified-coop-retailer-facts',
            source_product_id=p.product_id, source_snapshot_id=provenance.source_snapshot_id,
            field_sources={**fact.field_sources, 'retailer_identity': (evidence,)})
    return result


def raw_product(document, reference):
    value = document
    pointer = reference.split("#", 1)[1]
    for token in re.findall(r"[^.\[\]/]+", pointer):
        value = value[int(token)] if isinstance(value, list) else value[token]
    if not isinstance(value, dict):
        raise TypeError("Source product pointer is not an object")
    return value


def _catalog_source_id(product, stores):
    """Resolve only the exact, owner-assigned Coop online product namespace."""
    provenance = product.source_provenance
    if provenance.source_role != "owner_assigned_base_price":
        return product.product_id
    store = stores.get(product.store_id)
    match = re.fullmatch(r"([0-9a-f]{32}):stora-syd:([0-9]+)", product.product_id)
    if (product.chain != "coop" or provenance.source_channel != "catalog"
            or provenance.provider_store_id not in COOP_VERIFIED_ONLINE_CONTEXT_IDS
            or provenance.price_context != "online_fulfillment"
            or product.price_context_type != "physical_store"
            or not store or store.chain != "coop"
            or store.price_context_type != "physical_store"
            or not match or match[2] != store.physical_store_external_id):
        return None
    return match[1]


def _citygross_source_rows(grocery_root, by_source_id, snapshots):
    """Rows of the municipal City Gross sources the universe was built from.

    Each approved store source is its own OWN database with its raw catalogue
    pages beside it (``collection/<store>/own.sqlite`` and ``raw/``). The
    municipality state names them; only those inside the City Gross root and
    holding one of the universe's snapshots are read. Payload hashes are
    checked like any other retained source.
    """
    root = (Path(grocery_root) / "citygross-municipal").resolve()
    wanted = {p.source_provenance.source_snapshot_id for products in by_source_id.values()
              for p in products if p.chain == "citygross"}
    if not wanted or not root.is_dir():
        return []
    databases = set()
    for state_path in sorted(root.glob("*/source-state.json")):
        try:
            state = json.loads(state_path.read_bytes())
        except (OSError, ValueError):
            continue
        for group in ("approved", "partial_approved"):
            for refs in (state.get(group) or {}).values():
                for ref in refs if isinstance(refs, list) else ():
                    if isinstance(ref, dict) and set(ref.get("snapshots") or ()) & wanted & snapshots:
                        candidate = (root / str(ref.get("database"))).resolve()
                        if candidate.is_relative_to(root) and candidate.name == "own.sqlite":
                            databases.add(candidate)
    rows_out = []
    for database in sorted(databases):
        raw_root = (database.parent / "raw").resolve()
        try:
            with sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True) as db:
                db.row_factory = sqlite3.Row
                for snapshot in sorted(wanted & snapshots):
                    for row in db.execute(
                        """SELECT p.id, p.chain, p.external_product_id,
                        p.store_external_id, p.raw_reference, r.payload_hash, r.payload_location
                        FROM products p JOIN raw_snapshots r ON r.id=p.raw_snapshot_id
                        WHERE p.chain='citygross' AND p.catalog_snapshot_id=? AND r.catalog_snapshot_id=?
                        ORDER BY r.payload_location, p.id""", (snapshot, snapshot)):
                        path = (raw_root / row["payload_location"]).resolve()
                        if not path.is_relative_to(raw_root):
                            continue
                        for product in by_source_id.get(row["id"], ()):
                            if (product.chain == "citygross"
                                    and product.source_provenance.source_snapshot_id == snapshot
                                    and product.source_provenance.provider_store_id == row["store_external_id"]):
                                rows_out.append((snapshot, row, product, path))
            db.close()
        except sqlite3.Error:
            continue  # An unreadable optional source leaves its facts unknown.
    return rows_out


def _load_retained_catalog_facts(prepared, *, database=None, raw_root=None):
    from sqlalchemy.engine import make_url

    from grocery_data.app.config import GroceryDataSettings as GrocerySettings

    settings = GrocerySettings.from_env()
    if database is None:
        url = make_url(settings.database_url)
        if url.get_backend_name() != "sqlite" or not url.database:
            return {}
        database = url.database
    raw_root = Path(raw_root or settings.raw_snapshot_root).resolve()
    if not Path(database).is_file():
        return {}
    targets = [
        p
        for p in prepared.universe.products
        if p.chain in {"coop", "hemkop", "willys", "citygross"}
        and p.source_provenance
        and p.source_provenance.source_provider == "own"
    ]
    stores = {s.store_id: s for s in prepared.stores}
    by_source_id = defaultdict(list)
    for product in targets:
        source_id = _catalog_source_id(product, stores)
        if source_id is not None:
            by_source_id[source_id].append(product)
    snapshots = {p.source_provenance.source_snapshot_id for p in targets}
    result = {}
    if not snapshots:
        return result
    with sqlite3.connect(f"file:{Path(database).as_posix()}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='products'").fetchone():
            return {}
        db.execute("BEGIN")
        source_rows = []
        resolved_paths = {}
        for snapshot in sorted(snapshots):
            rows = db.execute(
                """SELECT p.id, p.chain, p.external_product_id,
                p.store_external_id, p.raw_reference, r.payload_hash, r.payload_location
                FROM products p JOIN raw_snapshots r ON r.id=p.raw_snapshot_id
                WHERE p.catalog_snapshot_id=? AND r.catalog_snapshot_id=? ORDER BY r.payload_location, p.id""",
                (snapshot, snapshot),
            )
            for row in rows:
                location = row["payload_location"]
                if location not in resolved_paths:
                    candidate = (raw_root / location).resolve()
                    resolved_paths[location] = (
                        candidate if candidate.is_relative_to(raw_root) else None
                    )
                path = resolved_paths[location]
                if path is None:
                    continue
                for product in by_source_id.get(row["id"], ()):
                    if (product.source_provenance.source_snapshot_id == snapshot
                            and product.chain == row["chain"]
                            and product.source_provenance.provider_store_id == row["store_external_id"]):
                        source_rows.append((snapshot, row, product, path))
    source_rows.extend(_citygross_source_rows(Path(database).parent, by_source_id, snapshots))

    # A telemetry/profile write in this same SQLite database changes its
    # mtime, but cannot change these public source facts. Key the actual
    # relevant join rows, not the entire database's write activity.
    from app.services.meal_prepared_artifacts import rows_in_pieces
    fact_targets = [
        (p.store_id, p.product_id, p.name, p.brand, p.gtin, p.chain,
         p.package_quantity, p.package_unit, p.usable_quantity, p.usable_unit,
         str(p.sale_model), p.coverage, p.price_context_type,
         p.source_provenance.model_dump(mode="json"))
        for p in targets]
    evidence = hashlib.sha256(b'{"source_rows":')
    for piece in rows_in_pieces([(snapshot, tuple(row)) for snapshot, row, _, _ in source_rows]):
        evidence.update(piece)
    evidence.update(b',"fact_targets":')
    for piece in rows_in_pieces(fact_targets):
        evidence.update(piece)
    evidence.update(b"}")
    revision = evidence.hexdigest()
    key = (
        str(Path(database).resolve()),
        str(raw_root),
        prepared.universe.universe_id,
        FACTS_VERSION,
        revision,
    )
    # Validate every distinct source payload even on a cache hit. Neither
    # unchanged snapshot identity nor preserved file timestamps can bless
    # a missing/corrupt/replaced source. Streaming keeps scratch memory small.
    hashes = {}
    for _, _, _, path in source_rows:
        if path not in hashes:
            try:
                with path.open("rb") as stream:
                    hashes[path] = hashlib.file_digest(stream, "sha256").hexdigest()
            except OSError:
                hashes[path] = None
    cacheable = all(hashes[path] == row["payload_hash"] for _, row, _, path in source_rows)
    # Hashing the evidence above runs without any lock. Only one projection
    # per key runs at a time; a request for an already cached key, or for
    # another key, never waits behind it.
    with _LOCK:
        if cacheable and key in _CACHE:
            return _CACHE[key]
        key_lock = _KEY_LOCKS.setdefault(key, Lock())
    try:
        with key_lock:
            with _LOCK:
                if cacheable and key in _CACHE:
                    return _CACHE[key]
            return _project_facts(key, cacheable, hashes, source_rows, prepared, result)
    finally:
        with _LOCK:
            if _KEY_LOCKS.get(key) is key_lock and not key_lock.locked():
                _KEY_LOCKS.pop(key, None)


def _project_facts(key, cacheable, hashes, source_rows, prepared, result):
    nonlocal_cacheable = [cacheable]
    def project():
        last_path, document = None, None
        for snapshot, row, product, path in source_rows:
            if hashes[path] != row["payload_hash"]:
                continue
            try:
                if path != last_path:
                    data = path.read_bytes()
                    if hashlib.sha256(data).hexdigest() != row["payload_hash"]:
                        nonlocal_cacheable[0] = False
                        continue
                    document = json.loads(data)
                    last_path = path
                raw = raw_product(document, row["raw_reference"])
                identity = raw.get("id") if row["chain"] in {"coop", "citygross"} else raw.get("code")
                if str(identity) != row["external_product_id"]:
                    continue
                fact = project_raw_facts(
                    raw,
                    chain=row["chain"],
                    product_id=product.product_id,
                    snapshot_id=snapshot,
                    source_reference=f"{row['chain']}:{row['raw_reference']}:{row['payload_hash']}",
                    observed_at=product.source_provenance.source_observed_at.isoformat(),
                )
                if row["chain"] == "citygross":
                    fact = citygross_basis_checked(product, fact)
                result[(product.store_id, product.product_id)] = fact
            except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
                nonlocal_cacheable[0] = False
                continue  # Missing or conflicting evidence remains unknown.
        return complete_identity_facts(prepared, result)
    from app.services.price_universe_snapshot import snapshot_root
    # With snapshots on, _facts_from_snapshot_or_sources saves the finished facts. This copy was
    # still made for a whole city, 2 GB of JSON for Stockholm, and then thrown away for being
    # larger than the cache takes (nothing had been saved on the beta since 11 October 2026).
    if cacheable and snapshot_root() is None:
        from app.services.meal_prepared_artifacts import prepared as read_prepared
        computed = None

        def compute_projection():
            nonlocal computed
            computed = project()
            # The artifact writer only serializes these values. Avoid deep-copying
            # every source tree and then rebuilding the facts we just computed.
            return [{"store_id":store,"product_id":product,"facts":_fact_json(fact)}
                    for (store,product),fact in computed.items()]
        def restore_projection(rows):
            projected = {}
            for row in rows:
                values = row["facts"]
                for field in ("product_classification","ingredients","allergens_checked","allergens_present","allergens_trace","conflicts"):
                    values[field] = tuple(values[field])
                values["field_sources"] = {field:tuple(sources) for field,sources in values["field_sources"].items()}
                projected[(row["store_id"],row["product_id"])] = ProductFacts(**values)
            return FactsCollection(projected)
        try:
            # Only a projection whose every read and second hash succeeded may
            # be persisted. The identity marker retires disk artefacts written
            # before this rule, which could hold partial projections.
            rows = read_prepared(
                "source_facts", [*key, "complete-projection-v2"], compute_projection,
                storable=lambda: nonlocal_cacheable[0])
            projected = computed if computed is not None else restore_projection(rows)
        except (ValueError,KeyError,TypeError):
            projected = project()
    else:
        projected = project()
    cacheable = nonlocal_cacheable[0]
    if cacheable:
        with _LOCK:
            if len(_CACHE) >= 4:
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[key] = projected
    return projected


_RETAINED_CACHE: dict = {}
_RETAINED_LOCK = threading.Lock()


def _retained_ttl() -> float:
    # The key holds the universe and the source files, so a long life is safe;
    # 10 minutes made the first plan after a quiet spell load facts again.
    return float(os.environ.get("SMAKO_RETAINED_FACTS_TTL", "21600"))


def _source_fingerprint():
    """Size and change time of the fact sources that can change under one universe.

    The grocery database is deliberately not part of this: request metrics and
    other telemetry are written to the same file all the time, which made the
    cache miss on almost every plan (16 s of product facts on beta). The rows
    the facts are read from belong to the promoted snapshots of the activated
    universe, which is already part of the cache key, and the cache lives at
    most SMAKO_RETAINED_FACTS_TTL seconds.
    """
    from app.services.axfood_product_details import configured_root

    from grocery_data.app.config import GroceryDataSettings

    settings = GroceryDataSettings.from_env()
    stamp = []
    for path in (settings.raw_snapshot_root, configured_root()):
        try:
            info = Path(path).stat() if path else None
        except OSError:
            info = None
        stamp.append((str(path), info.st_mtime_ns, info.st_size) if info else (str(path), None, None))
    return tuple(stamp)


def cached_retained_facts(prepared):
    """load_retained_facts, shared between requests for the same universe (step 6).

    Loading and hashing the facts took 7–11 s per plan on beta. The result is
    the same object for the same activated universe and unchanged sources, at
    most SMAKO_RETAINED_FACTS_TTL seconds (default 600; 0 turns it off). The
    planner never changes the facts it is given.
    """
    ttl = _retained_ttl()
    if ttl <= 0 or getattr(prepared, "ahead", None) is not None:
        return load_retained_facts(prepared)
    key = (id(prepared), getattr(prepared.universe, "universe_id", None), _source_fingerprint())
    now = monotonic()
    with _RETAINED_LOCK:
        hit = _RETAINED_CACHE.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]
    facts = _facts_from_snapshot_or_sources(prepared)
    with _RETAINED_LOCK:
        for old in [k for k, (expires, _) in _RETAINED_CACHE.items() if expires <= now]:
            del _RETAINED_CACHE[old]
        while len(_RETAINED_CACHE) >= 4:
            del _RETAINED_CACHE[min(_RETAINED_CACHE, key=lambda k: _RETAINED_CACHE[k][0])]
        _RETAINED_CACHE[key] = (now + ttl, facts)
    return facts


@on_retire
def _drop_replaced_facts(prepared) -> None:
    """Facts of a replaced universe are not kept for the rest of the TTL (universe_retirement)."""
    universe_id = getattr(prepared.universe, "universe_id", None)
    with _RETAINED_LOCK:
        for key in [k for k in _RETAINED_CACHE if k[0] == id(prepared) and k[1] == universe_id]:
            del _RETAINED_CACHE[key]
    with _LOCK:
        for key in [k for k in _CACHE if len(k) > 2 and k[2] == universe_id]:
            del _CACHE[key]


def _facts_from_snapshot_or_sources(prepared):
    """The facts from their binary snapshot when one matches, else from the sources.

    Loading them from the sources took 70 s for Malmö at every start. A
    snapshot (price_universe_snapshot) belongs to the universe's products
    digest, the source fingerprint above and the code version.
    """
    import hashlib
    import json
    import logging
    import pickle

    from app.services import price_universe_snapshot as snapshots

    root = snapshots.snapshot_root()
    digest = getattr(prepared.universe, "products_digest", None)
    if root is None or not digest:
        return load_retained_facts(prepared)
    identity = hashlib.sha256(json.dumps([digest, repr(_source_fingerprint())]).encode()).hexdigest()
    path = snapshots.snapshot_path(root, identity, kind="facts")
    facts = snapshots.read(path, source_sha256=identity)
    if facts is not None:
        try:
            os.utime(path)  # newest first when old ones are dropped
        except OSError:  # a read-only copy (a measurement container) still reads it
            pass
        return facts
    facts = load_retained_facts(prepared)
    try:
        snapshots.write(facts, path, source_sha256=identity)
        snapshots.keep_newest(root, "facts")
    except (OSError, TypeError, AttributeError, pickle.PicklingError) as exc:
        # Only the next start's speed depends on it.
        logging.getLogger(__name__).warning("facts_snapshot_not_written error_type=%s", type(exc).__name__)
    return facts


def load_retained_facts(prepared, *, database=None, raw_root=None):
    if (ahead := getattr(prepared, "ahead", None)) is not None:
        return ahead.facts  # Read when the list was written; lists_on_disk renews both together.
    from app.services.lidl_product_facts import reviewed_facts
    from app.services.offer_catalog_facts import complete, eligible
    from app.services.official_product_facts import declared_facts

    def merge_fact(prior, fact):
        if prior and "nutrition.energy" in prior.conflicts:
            # A declaration with only invalid energy has no usable nutrition
            # left. Another source must not erase that unresolved conflict or
            # the raw pair needed to investigate it.
            sources = dict(fact.field_sources)
            for field in ("nutrition.energy", "nutrition.kcal"):
                sources[field] = (*prior.field_sources.get(field, ()),
                                  *sources.get(field, ()))
            return replace(fact, field_sources=sources,
                           conflicts=tuple(dict.fromkeys((*fact.conflicts, *prior.conflicts))))
        # Missing fields are not contradictory values; differing overlapping
        # authoritative values/units must never disappear behind precedence.
        if prior and prior.nutrition and fact.nutrition and (
            prior.nutrition_unit != fact.nutrition_unit
            or any(prior.nutrition[k] != fact.nutrition[k]
                   for k in prior.nutrition.keys() & fact.nutrition.keys())
            or prior.conflicts
        ):
            return replace(fact, conflicts=(*fact.conflicts, 'official_declaration_conflict'))
        return fact

    catalog = _load_retained_catalog_facts(prepared, database=database, raw_root=raw_root)
    from app.services.axfood_product_details import configured_root, merge_axfood_details
    if configured_root() is not None:
        # Copy: the retained catalogue facts are a shared, hash-verified cache.
        # Only the completed projection needs a version. Hashing this private
        # intermediate before/after details repeats full-library work whose
        # versions are discarded by the remaining enrichment below.
        catalog = dict(catalog)
        merge_axfood_details(prepared.universe.products, catalog)
    if any(eligible(p) for p in prepared.universe.products):
        from sqlalchemy.engine import make_url

        from grocery_data.app.config import GroceryDataSettings

        settings = GroceryDataSettings.from_env()
        url = make_url(settings.database_url)
        retained_db = database or (url.database if url.get_backend_name() == 'sqlite' else None)
        if retained_db:
            for key, fact in complete(prepared.universe.products, retained_db,
                                      raw_root or settings.raw_snapshot_root).items():
                catalog[key] = merge_fact(catalog.get(key), fact)
    reviewed = {key: merge_fact(catalog.get(key), fact)
                for key, fact in reviewed_facts(prepared.universe.products).items()}
    for key, fact in declared_facts(prepared.universe.products).items():
        reviewed[key] = merge_fact(reviewed.get(key) or catalog.get(key), fact)
    result = dict(catalog)
    result.update(reviewed)
    from app.services.official_product_facts import supplement_catalog_facts
    supplemented = supplement_catalog_facts(prepared.universe.products, result)
    from app.services.reviewed_ingredients import enrich_issued_compositions
    supplemented = enrich_issued_compositions(prepared, supplemented)
    if not reviewed and supplemented == catalog and isinstance(catalog, FactsCollection):
        return catalog  # Preserve the hash-verified retained-source cache.
    return FactsCollection(supplemented)
