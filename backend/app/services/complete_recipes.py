"""Request translation and hard authored-recipe boundaries, using PersonalPlanner.

There is no second price engine. Public dinners become private meal slots before
admission and persistence so the exact same policies survive later revisions.
"""
from __future__ import annotations

import re

from app.models.personal import MealSettings, PersonalPlanning, PortionLimits
from app.services.personal_policy import PolicyConflict


def enabled(request):
    return bool((request.recipe_preferences and request.recipe_preferences.mode == "complete")
                or (request.personal and any(m.recipe_choices is not None for m in request.personal.meals)))


def prepare_request(request, settings, *, pantry_revision=0):
    if not enabled(request):
        return request
    if not settings.complete_recipes_enabled:
        raise PolicyConflict("Genomarbetade middagar är inte aktiverade i denna miljö. Välj befintligt receptläge.", code="FEATURE_DISABLED")
    if request.recipe_preferences is None:
        from app.models.recipe_preferences import RecipePreferences
        request = request.model_copy(update={"recipe_preferences":RecipePreferences(mode="complete")})
    prefs = request.recipe_preferences
    if request.personal is None:
        spec = PersonalPlanning(
            meals=[MealSettings(count=request.recipes, servings=request.servings,
                                diet=request.diet_preference.value if request.diet_preference.value in {"pescetarian", "vegetarian", "vegan"} else "mixed")],
            pantry_revision=pantry_revision,
            allow_nutrition_estimates=request.allow_nutrition_estimates,
            use_pantry=request.use_pantry,
        )
    else:
        spec = request.personal.model_copy(deep=True)
    for meal in spec.meals:
        if meal.meal_type != "dinner" or not meal.count:
            continue
        if request.diet_preference.value in {"pescetarian", "vegetarian", "vegan"} and meal.diet != request.diet_preference.value:
            raise PolicyConflict("Måltidens kostval strider mot planens kostval. Använd samma kostinriktning i båda valen.", code="RECIPE_CHOICES_CONFLICT")
        if not prefs.allow_fish and meal.distribution.get("fish", 0):
            raise PolicyConflict("Fisk är avstängd men ingår i vald fördelning. Ta bort fiskmåltiderna eller tillåt fisk.", code="RECIPE_CHOICES_CONFLICT")
        if prefs.min_protein_g is not None:
            limits = meal.limits.model_dump()
            limits["min_protein_g"] = max(prefs.min_protein_g, meal.limits.min_protein_g or 0)
            if limits["max_protein_g"] is not None and limits["max_protein_g"] < limits["min_protein_g"]:
                raise PolicyConflict("Proteinmålet överstiger måltidens maxgräns. Ändra en av proteingränserna.", code="RECIPE_CHOICES_CONFLICT")
            meal.limits = PortionLimits.model_validate(limits)
    from app.models.diversity import DiversityPolicyOverrides
    overrides = request.recipe_diversity_overrides
    if overrides is None:
        # Persist explicit choices once. model_fields_set is not preserved by
        # ordinary JSON reload; otherwise omitted legacy defaults reappear as
        # user overrides when a complete plan is explicitly recalculated.
        values = {key: getattr(request, key) for key in DiversityPolicyOverrides.model_fields
                  if key in request.model_fields_set}
        if "max_pairwise_recipe_similarity" in request.model_fields_set and "max_pairwise_culinary_similarity" not in values:
            values["max_pairwise_culinary_similarity"] = request.max_pairwise_recipe_similarity
        if getattr(settings, 'library_search_policy', 'legacy') == 'smako-current-library-v2' and request.variation_intent:
            for key, origin in request.variation_intent.field_origins.items():
                if origin == 'default':
                    values.pop('max_pairwise_culinary_similarity' if key == 'max_pairwise_recipe_similarity' else key, None)
        overrides = DiversityPolicyOverrides.model_validate(values).model_dump(exclude_unset=True)
    return request.model_copy(update={"personal": spec, "strategy": "optimized", "recipe_diversity_overrides": overrides})


def diversity_policy(request, policy):
    """Keep price goals and explicit limits; judge authored dinners together.

    Repeated rice or a saucepan alone does not make two complete meals copies.
    Family/main/dish limits and multi-factor near-duplicate rejection remain;
    Varied still needs real changes versus Balanced within its price ceiling.
    """
    if not enabled(request):
        return policy
    overrides = request.recipe_diversity_overrides
    return policy.model_copy(update={
        "policy_version": "authored-meal-multifactor-v1", "min_cooking_methods": 0,
        "max_same_cooking_method_meals": None, "max_same_carbohydrate_meals": None,
        **(overrides or {}),
    })


def identity(recipe):
    d = recipe.design
    return f"{d.base_id}:{d.version}:{d.variant_id}" if d else None


def matches_preferences(recipe, preferences):
    from app.services.recipe_library import ingredient_count, validate_recipe_design

    validate_recipe_design(recipe)
    d = recipe.design
    if not d or preferences.cuisines and not set(preferences.cuisines) & set(d.cuisines):
        return False
    if not preferences.allows_ingredient_count(ingredient_count(recipe)):
        return False
    if preferences.max_minutes is not None and d.estimated_minutes > preferences.max_minutes:
        return False
    from app.services.diet_policy import recipe_contains_fish
    if not preferences.allow_fish and recipe_contains_fish(recipe):
        return False
    return not (preferences.adaptation == "products" and (d.scaled_from or d.variant_id) != "base")


def validate_content_capacity(preferences, meal, profile, candidates):
    """Prove only an authored-content shortage, before source qualification.

    Variants cannot supply additional distinct dinners. The library filter and
    existing hard dietary/exclusion rules are exhaustive for this content check;
    sufficient content never promises source coverage or a feasible weekly buy.
    """
    from app.services.diet_policy import recipe_respects_diet
    from app.services.recipe_library import candidates as library_candidates

    def eligible(recipes):
        return [recipe for recipe in recipes if recipe_respects_diet(
            recipe, preference=meal.diet,
            avoid_ingredients=profile.exclusions + profile.allergies)]

    available = eligible(candidates)
    count = len({recipe.design.base_id for recipe in available})
    if count >= meal.count:
        return
    if meal.recipe_choices is not None:
        raise PolicyConflict(
            f"Biblioteket innehåller {count} grundrätter för middag med dina måltidsvisa val; "
            f"du har valt {meal.count} middagar. Dina krav har inte ändrats.",
            code="RECIPE_CHOICES_CONFLICT",stage="policy_taste")
    suggestions = []
    if preferences.max_minutes is not None:
        without_time = eligible(library_candidates(
            preferences.model_copy(update={"max_minutes": None}), meal.servings))
        earliest = {}
        for recipe in without_time:
            key = recipe.design.base_id
            earliest[key] = min(earliest.get(key, float("inf")), recipe.design.estimated_minutes)
        if len(earliest) >= meal.count:
            minimum = sorted(earliest.values())[meal.count - 1]
            suggestions.append(f"Höj högsta tillagningstid till minst {minimum:g} minuter")
    if count:
        suggestions.append(f"välj högst {count} middagar")
    if not suggestions:
        suggestions.append("Utöka matkök eller ingrediensintervall, eller ändra kostval och uteslutningar uttryckligen")
    raise PolicyConflict(
        f"Biblioteket innehåller {count} distinkta grundrätter för {meal.servings} personer "
        f"med dina val av matkök, ingrediensantal, tid, anpassningar och kost; du har valt {meal.count} middagar. "
        + ", eller ".join(suggestions) + ". "
        "Det är bara en första kontroll av recepten. Fler recept betyder inte säkert att det går att handla till en meny. Dina krav har inte ändrats.",
        code="RECIPE_CHOICES_CONFLICT", stage="policy_taste")


def completed_search_outcome(diagnostics):
    """A valid checkout and a reached sub-search limit can both be true.

    These counters describe the recorded planner search. Omitted diagnostic
    details cannot establish that no nutrition search reached its limit.
    Equivalence pruning does not spend the beam budget on different menus.
    """
    nutrition = diagnostics.get("nutrition_searches", [])
    omitted = diagnostics.get("omitted_nutrition_searches", 0)
    exhausted = sum(bool(row.get("budget_exhausted")) for row in nutrition)
    status = "REACHED" if exhausted else "UNKNOWN" if omitted else "NOT_REACHED"
    pruned = sum(max(0, row.get("beam_pruned", 0) - row.get("equivalent_pruned", 0))
                 for row in diagnostics.get("search", []))
    complete_rows = [row for row in diagnostics.get('search', [])
                     if row.get('library_phase') == 'complete_first' and row.get('depth')
                     and 'full_candidates' in row]
    if exhausted:
        message = (f"Vi hittade en meny som uppfyller dina val. Sökningen avbröts i förtid i {exhausted} "
                   "näringsberäkningar, så det kan finnas andra kombinationer.")
    elif omitted:
        message = "Vi hittade en meny som uppfyller dina val. Vi har inte testat alla kombinationer."
    else:
        message = "Vi hittade en meny som uppfyller dina val. Vi har inte testat alla kombinationer."
    if any(row.get('stop_reason') == 'reserved_current_checkout_audit_save_time' for row in complete_rows):
        message += " Vi slutade leta efter bättre alternativ för att hinna kontrollera och spara planen."
    elif any(row.get('stop_reason') == 'no_improvement_for_stall_seconds' for row in complete_rows):
        message += " Vi slutade leta när vi en stund inte hittat något billigare."
    return {
        "status": "VALID_SOLUTION", "global_optimum_proven": False,
        "label": "Lägsta hittade inköpskostnad inom dina val",
        "search_budget": {
            "scope": "current_planner_search_diagnostics",
            "nutrition_status": status,
            "nutrition_searches_recorded": len(nutrition),
            "nutrition_searches_omitted": omitted,
            "nutrition_budget_exhausted_recorded": exhausted,
            "week_search_method": ("complete_menu_proposals_and_bounded_improvement" if complete_rows
                else "verified_reference_and_bounded_improvement"
                if any(row.get("search_track") for row in diagnostics.get("search", []))
                else "bounded_search_with_exhaustive_prefixes"
                if any(row.get("library_phase") == "exhaustive" for row in diagnostics.get("search", []))
                and any(row.get("library_phase") != "exhaustive" for row in diagnostics.get("search", []))
                else "exhaustive_week_combinations"
                if any(row.get("library_phase") == "exhaustive" for row in diagnostics.get("search", []))
                else "bounded_beam_then_library_substitutions"
                if any(row.get("library_phase") in {"substitution", "refinement", "paired_refinement", "joint_refinement"}
                       for row in diagnostics.get("search", []))
                else "bounded_beam"),
            "distinct_week_proposals_pruned": pruned,
            **({'complete_menu_search': [{k: row[k] for k in (
                'first_valid_search_seconds', 'first_valid_request_seconds', 'first_valid_cost',
                'best_search_cost', 'full_candidates', 'improvements', 'finalization_reserve_seconds',
                'stop_reason', 'anchors_total', 'anchors_considered', 'anchors_deferred',
                'candidate_options_total', 'candidate_options_considered', 'candidate_options_deferred',
                'safely_excluded_options', 'max_full_evaluation_seconds', 'compact_seen_bytes',
                'compact_seen_entries', 'full_results_retained_limit', 'improvement_search_seconds',
                'search_seconds', 'stall_seconds') if k in row} for row in complete_rows]}
               if complete_rows else {}),
            "week_search_phases": [{k: row[k] for k in (
                "search_track", "library_phase", "library_generation", "library_prefix_recipes",
                "state_space", "evaluations_executed") if k in row}
                for row in diagnostics.get("search", [])],
            "joint_refinement": [{key: row[key] for key in (
                "proposal_limit", "evaluation_limit", "proposals", "evaluations_executed",
                "constraints_rejected", "evaluation_rejected", "duplicate_proposals", "improvements")}
                for row in diagnostics.get("search", []) if row.get("library_phase") == "joint_refinement"],
        },
        "budget_message": message + " Globalt lägsta pris är inte bevisat.",
    }


NUTRITION_ONLY_CONFLICTS = frozenset({"nutrition_basis", "supplier_nutrition_conflict"})


def identity_conflicts(fact):
    """Fact conflicts that make the product's identity or composition unsafe.

    Disagreeing nutrition declarations do not change what a product is or how
    much it weighs; nutrition consumers still treat such facts as missing
    nutrition (``nutrition_reference``, ``recipe_ingredient_references`` and the
    planner's nutrition qualification all keep rejecting any conflict).
    """
    return [c for c in fact.conflicts
            if c not in NUTRITION_ONLY_CONFLICTS and not c.startswith("nutrition.")]


def product_form_compatible(recipe, name, product, fact):
    """Apply raw/dry/drained boundaries even without a nutrition target.

    Existing semantic matching remains authoritative; this only tightens it for
    the explicit input form in an immutable authored recipe.
    """
    if not getattr(recipe, "design", None):
        return True
    from app.services.ingredient_normalizer import canonicalize_ingredient_name

    canonical = canonicalize_ingredient_name(name)
    form = recipe.preparation.input_forms.get(canonical)
    if not form or (product.purchase_terms and product.purchase_terms.identity_scope == "campaign_group"):
        return False
    text = product.name.casefold()
    composition = " ".join(fact.ingredients).casefold() if fact else ""
    if fact and identity_conflicts(fact):
        return False
    from app.services.owner_product_approvals import approval_for
    if approval_for(canonical, product, form) is not None:
        # Owner decision 2026-11-30: an exact hand-approved product proves
        # identity and form; allergy, diet and nutrition gates stay separate.
        return True
    if canonical == "grön chili":
        from app.services.intake_product_links import fresh_produce_usable, frozen_chili_recipe

        if fresh_produce_usable(product, fact) and frozen_chili_recipe(recipe):
            return False
    ingredient = next((i for i in getattr(recipe, "ingredients", ()) if canonicalize_ingredient_name(i.name) == canonical), None)
    requirements = getattr(ingredient, "product_requirements", None) or ()
    if not _whole_food_identity(canonical, form, product, fact, requirements):
        return False
    if not _requirements_compatible(canonical, requirements, product, fact):
        return False
    if form == "raw_edible" and re.search(r"torkad|pulver|granulat|kokt|grillad|stekt|panerad|nugget|rökt|gravad|rimmad|marinerad", text):
        return False
    if form == "dry":
        if re.search(r"kokt|färdig|konserv|avrun", text):
            return False
        if "vatten" in composition:
            from app.services.intake_product_links import ingredient_product

            # Dry formed noodles may declare manufacturing water. Only an
            # exact reviewed dry-form relation can override this heuristic;
            # a matching name, net grams or generic classification cannot.
            if not ingredient_product(canonical, form, requirements, product, fact, reviewed_only=True):
                return False
    if form in {"cooked_drained", "preserved_drained"}:
        return declared_drained(canonical, form, requirements, product, fact) or package_weight_drained(product, fact)
    return True


def declared_drained(canonical, form, requirements, product, fact, *, package_weight=True):
    """The product's usable quantity is a declared or owner-approved drained mass.

    ``package_weight=False`` asks whether the mass is really declared: an
    owner-approved package-mass identity still gets the shopping-list notice
    that the drained weight can be lower (owner decision 2026-11-13)."""
    from app.services.intake_product_links import (
        package_weight_product,
        reviewed_drained_quantity,
    )

    if package_weight and package_weight_product(canonical, form, requirements, product, fact):
        return True
    # A source's own drained mass (City Gross "400/240 g", checked against the
    # comparison price) is stored by normalization as the usable quantity with
    # DERIVED confidence. Request projections from facts are bound to their
    # proofs below and never use DERIVED for grams.
    if (getattr(product, "sale_model", None) == "fixed_package" and product.purchase_terms is None
            and product.package_unit == product.usable_unit == "g"
            and product.usable_quantity and product.package_quantity
            and 0 < product.usable_quantity < product.package_quantity
            and str(getattr(product.quantity_confidence, "value", product.quantity_confidence)).lower() == "derived"):
        return True
    return reviewed_drained_quantity(canonical, form, requirements, product, fact) or bool(fact and any(e.get("basis") == "drained" and e.get("unit") == "g"
                            and e.get("quantity") == product.usable_quantity and e.get("source")
                            for e in fact.field_sources.get("usable_quantity", ())))


# Owner decision 2026-11-13: when a preserved or cooked food has no declared
# drained mass, plan with the package weight and tell the user that the drained
# weight can be lower. Only a fixed package sold in grams, kept in liquid
# (water, brine, oil) and not dried, flavoured or in a sauce qualifies; the
# recipe's own identity and requirement checks above have already passed.
_NOT_PLAIN_PRESERVE = re.compile(
    r"tork|\btorr|mjöl|pulver|flingor|chips|snack|rostad|kanderad|choklad|fryst|frys|"
    r"sås|salsa|soppa|gryta|röra|hummus|dipp|curry|chili con|bbq|tomat|pasta|nudlar|burgare|biff|falafel|bönpasta"
)
_IN_LIQUID = re.compile(r"\bvatten\b|\blake\b|saltlake|\bspad\b|\bolja\b|olivolja|rapsolja|solrosolja|ättika|vinäger")


def package_weight_drained(product, fact):
    if (getattr(product, "sale_model", None) != "fixed_package" or product.purchase_terms is not None
            or product.package_unit != "g" or not product.package_quantity
            or (product.usable_quantity not in (None, product.package_quantity))
            or (product.usable_unit not in (None, "g"))):
        return False
    if _NOT_PLAIN_PRESERVE.search(product.name.casefold()):
        return False
    composition = " ".join(fact.ingredients).casefold().split("kan innehålla")[0] if fact and fact.ingredients else ""
    category = (getattr(product, "category", None) or "").casefold()
    if composition:
        return bool(_IN_LIQUID.search(composition)) and not _NOT_PLAIN_PRESERVE.search(composition)
    # Without a declaration the shelf or label must say it is preserved.
    return bool(re.search(r"konserv", category) or re.search(r"i vatten|i lake|i olja|naturell|konserv|tetra|burk", product.name.casefold()))


def _requirements_compatible(canonical, requirements, product, fact):
    from app.services.content_pack_requirements import compatible
    pack = [r.removeprefix("pack:") for r in requirements if r.startswith("pack:")]
    if pack and not compatible(pack, product, fact):
        return False
    requirements = tuple(r for r in requirements if not r.startswith("pack:"))
    text = product.name.casefold()
    composition = " ".join(fact.ingredients).casefold() if fact else ""
    if set(requirements) - {"plain", "ground", "firm", "thick", "pure_juice", "frozen", "red_split", "white_rice", "white_beans", "dried_leaf", "pitted"}:
        return False
    if "pitted" in requirements:
        declaration = text + " " + composition
        if (not re.search(r"\b(?:urkärnade?|utan kärnor|pitted)\b", declaration)
                or re.search(r"\b(?:med kärnor|ej urkärnade?|inte urkärnade?|unpitted)\b", declaration)):
            return False
    if "white_beans" in requirements and not re.search(r"\bvita\b", text + " " + composition):
        return False
    if "ground" in requirements:
        if re.search(r"\bhel(?:a)?\b|stång|stänger", text):
            return False
        if not (re.search(r"malen|pulver", text + " " + composition) or canonical in {"paprikapulver", "chilipulver", "gurkmeja", "cayennepeppar"}):
            return False
    # Owner decision 2026-12-13: plain tofu ("Tofu Naturell") is firm tofu;
    # silken, smoked, fried and marinated tofu are not.
    if "firm" in requirements and not (re.search(r"\bfast\b|\bfirm\b", text) or (
            canonical == "tofu" and re.fullmatch(r"(?:tofu naturell|naturell tofu)(?: eko| ekologisk| krav| \d+ ?g)*", text))):
        return False
    if "thick" in requirements:
        fat_label = re.search(r"(\d+(?:[,.]\d+)?)\s*%", text)
        fat = float(fat_label.group(1).replace(",", ".")) if fat_label else None
        if fat is None:
            from app.services.content_pack_requirements import declared_fat_g
            fat = declared_fat_g(fact)
        if not re.search(r"grekisk|turkisk|avrunnen|strained", text) or fat is None or not 5 <= fat <= 10:
            return False
    if "pure_juice" in requirements and not plain_juice_composition(canonical, composition):
        from app.services.intake_product_links import squeezed_citrus

        # Juice squeezed from the fresh fruit is pure juice.
        if not squeezed_citrus(canonical, product, fact):
            return False
    if ("plain" in requirements and canonical == "jordnötssmör"
            and not plain_peanut_composition(composition)):
        return False
    if ("frozen" in requirements
            and not re.search(r"fryst|frysta|djupfryst", text + " " + (getattr(product, "category", None) or "").casefold())
            and not _retained_classification(product, fact, "frozen")):
        return False
    if "red_split" in requirements:
        if not re.search(r"röd", text + " " + composition) or re.search(r"gröna|svarta|hela", text + " " + composition):
            return False
        # Red lentils are often split but whole red lentils also exist. An
        # explicit split/peeled source description is required for this method.
        if not (re.search(r"delade|split|skalade", text + " " + composition)
                or _supplier_classification(product, fact, "red_split")):
            return False
    if "white_rice" in requirements:
        if re.search(r"fullkorn|råris|brunt|svart|rött|vildris", text + " " + composition):
            return False
        if not re.search(r"vitt|white|jasmin|basmati|parboiled|långkorn", text + " " + composition):
            return False
    return True


def _supplier_classification(product, fact, value):
    """A culinary declaration must be bound to this source product and pack."""
    if not fact or value not in getattr(fact, "product_classification", ()):
        return False
    provenance = getattr(product, "source_provenance", None)
    if provenance is None:
        return False
    for source in fact.field_sources.get("product_classification", ()):
        if source.get('kind') == 'manufacturer_culinary_declaration':
            from grocery_data.app.services.product_declarations import identity_text
            if (value not in source.get('declared_forms', ())
                    or identity_text(source.get('declared_name', '')) != identity_text(product.name)
                    or identity_text(source.get('declared_brand', '')) != identity_text(product.brand or '')):
                continue
        if (source.get("identity_method") in {
                "exact_checksum_gtin_brand_fixed_package",
                "unique_exact_complete_brand_variant_fixed_pack"}
                and source.get("bound_product_id") == product.product_id
                and source.get("bound_store_id") == product.store_id
                and source.get("bound_snapshot_id") == provenance.source_snapshot_id
                and source.get("source_package_quantity") == product.package_quantity
                and source.get("source_package_unit") == product.package_unit
                and (source.get("source") or source.get("url"))
                and (source.get("sha256") or source.get("document_sha256"))):
            return True
    return False


def _retained_classification(product, fact, value, *, raw_fields=None):
    if not fact or value not in getattr(fact, "product_classification", ()):
        return False
    provenance = getattr(product, "source_provenance", None)
    if provenance is None:
        return False
    return any(source.get("identity_method") == "hash_verified_retained_product_fields"
               and source.get("value") == value
               and source.get("product_id") == product.product_id
               and source.get("snapshot_id") == provenance.source_snapshot_id
               and source.get("source") == fact.source
               and source.get("raw_fields")
               and (raw_fields is None or all(source["raw_fields"].get(k) == v
                                              for k, v in raw_fields.items()))
               for source in fact.field_sources.get("product_classification", ()))


def project_retained_frozen_form(product, fact):
    """Correct a name-inferred form only with this exact retained source label."""
    if (product.product_form in (None, "fresh")
            and _retained_classification(product, fact, "frozen")):
        return product.model_copy(update={"product_form": "frozen"})
    return product


# 2026-12-30: most shelf names say both the shape and "pasta" ("Fusilli Pasta",
# "Pasta Penne Rigate", "Farfalle Nr 78 Pasta"), and only the bare shape was
# accepted, so a store's plain and often cheapest pasta was left out.
_NAMED_PASTA = re.compile(
    r"(?:(?:durum|form|snabb|fullkorns)?pasta )?(?:mezzi )?"
    r"(?:spaghetti|spagetti|penne(?: ziti)?|fusilli|(?:snabb|ideal)?makaroner|tagliatelle|rigatoni|farfalle|linguine|orecchiette)"
    r"(?: rigate| rigati| klassiska| klippt| al bronzo| fullkorn| eko| ekologisk| ekologiska| krav| nr ?\d+| no ?\d+)*"
    r"(?: (?:durum|snabb|fullkorns|fullkorn)?pasta)?(?: eko| ekologisk| fullkorn| krav)*")
_PASTA_FORMULA = re.compile(
    r"(?:ingredienser|pasta|av|och|mjöl|fullkornsmjöl|semolina|semolinamjöl|durumvete|durumvetemjöl|vete|vetemjöl"
    r"|italienskt|italien|eu|sverige|råvaruursprung|ursprung|krav|ekologisk|ekologiska|ekologiskt|ingrediens|märkningen"
    r"|verifierar|hög|standard|för|hållbar|jordbruk|\d+)")


def _named_dry_wheat_pasta(label, category, declared):
    """Shape and "pasta" on the dry shelf, and nothing but wheat when declared.

    Fresh, frozen, filled and ready-made pasta, and pasta of eggs, beans, lentils
    or maize, are other foods: their words are not in the name pattern, and a
    declaration that says anything but wheat refuses the product.
    """
    if not _NAMED_PASTA.fullmatch(label) or re.search(r"färsk|fryst|frys|kyl|färdig|portion|barn|månader|kött|vegetarisk", category):
        return False
    words = re.findall(r"[^\W_]+", re.split(r"\bfår\b|\bdurumvetets\b", declared)[0])
    return not words or ("vete" in " ".join(words) and all(_PASTA_FORMULA.fullmatch(w) for w in words))


def _whole_food_identity(canonical, form, product, fact, requirements=()):
    """Whole-product label and declared form, never a substring suggestion.

    This is an additional culinary filter after source identity retrieval. The
    shared matcher, exact quantity checks, allergy checks and pricing gates still
    run afterwards. Unknown variants are not promoted by this filter.
    """
    if any(r.startswith("pack:intake_all_") for r in requirements):
        from app.services.intake_product_links import ingredient_product

        return ingredient_product(canonical, form, requirements, product, fact)
    if canonical in {"limejuice", "citronjuice"} and form == "as_sold":
        from app.services.intake_product_links import squeezed_citrus

        # Fresh fruit squeezed at home (owner decision 2026-12-13).
        if squeezed_citrus(canonical, product, fact):
            return True
    if canonical == "ägg":
        # Every pack of whole shell eggs, judged on the full shelf name and the
        # published brand (owner decision 2026-10-22).
        from app.services.official_product_facts import is_plain_shell_egg
        return form == "raw_edible" and is_plain_shell_egg(
            product.name, getattr(product, "brand", None), fact.ingredients if fact else ())
    label = " ".join(product.name.casefold().split())
    category = (getattr(product, "category", None) or "").casefold()
    # Strip only a published brand and package amount, never flavour or method.
    brand = " ".join((getattr(product, "brand", None) or "").casefold().split())
    if brand and brand != canonical and label.startswith(brand + " "):
        label = label[len(brand) + 1:]
    # ICA's shelf names (Primat) end with the brand or the chain's own label:
    # "Kycklinglår färsk ICA Gott Liv", "Paprika Mix Ekologisk Klass 1 ICA I".
    if brand and brand != canonical and label.endswith(" " + brand):
        label = label[: -len(brand) - 1]
    label = re.sub(r"\s+ica(?: i love eco| i love| i| basic| selection| gott liv| asia)?$", "", label)
    label = re.sub(r"\b\d+(?:[,.]\d+)?\s*(?:kg|g|ml|cl|l)\b", "", label)
    # Shelf spellings of the same word: "Ryggfilè", "Babyplommon- tomater".
    label = re.sub(r"(\w)- (\w)", r"\1\2", label.replace("è", "é"))
    label = " ".join(label.split())
    composition = " ".join(fact.ingredients).casefold() if fact else ""
    declared = re.split(r"kan innehålla|kan indeholde|may contain", composition)[0]
    if re.search(r"chips|kex|dipp|buljong|kryddblandning|mariner|smaksatt|nugget|färdigrätt|färdigmat|torrfoder", label):
        return False
    fresh = any(k in category for k in ("frukt", "grönt", "grönsak", "kryddväxt")) or bool(re.search(r"klass [12]|färsk|kruka|knippe", label))
    frozen = bool(re.search(r"fryst|frysta|djupfryst", label + " " + category)) or _retained_classification(product, fact, "frozen")
    herbs = {"dill": r"dill", "persilja": r"(?:persilja|bladpersilja)", "basilika": r"basilika", "koriander": r"koriander", "grönmynta": r"grönmynta"}
    common = r"(?:eko|ekologisk|ekologiskt|ekologiska|svensk|svenska|sverige|nordisk|nordiska|skånsk|skånska|klass [12]|krav|färsk|färska|fryst|frysta|djupfryst|djupfrysta|finhackad|hackad|i ask|i påse|påse|kruka|i kruka|knippe|i knippe|blad|krus|hel|hela|skivad|skivade|ca|finmald|finmalen|grovmald|nyskördad|nyskördade|tvättad|tvättade|\d+-p|\d+-pack)"
    # ICA's shelf names add approximate-size, grind and pack words other
    # chains leave out: "Nötfärs Färsk Finmald 12% ca", "Laxfilé Fryst 4-p".
    def simple(pattern, extra=""):
        descriptor = f"(?:{common}|{extra})" if extra else common
        return bool(re.fullmatch(rf"(?:{descriptor} )*{pattern}(?: {descriptor})*", label))
    if canonical in herbs:
        return (form == "raw_edible" and simple(herbs[canonical]) and (fresh or frozen)
                and not re.search(r"\b(?:salt|socker|olja|smör|grädde|vitlök)\b", declared))
    if canonical == "oregano":
        return (form == "dry" and simple("oregano", "torkad|burk") and not fresh and not frozen
                and ("krydd" in category or re.search(r"torkad|burk|påse", label)))
    spices = {"paprikapulver": r"paprikapulver", "spiskummin": r"spiskummin", "chilipulver": r"chilipulver", "cayennepeppar": r"cayennepeppar", "gurkmeja": r"gurkmeja", "kanel": r"(?:kanel|kanel cassia)"}
    if canonical in spices:
        if not (form == "dry" and simple(spices[canonical], "malen|milt|mild|söt|stark|burk") and not fresh):
            return False
        if canonical == "chilipulver":
            # Swedish 'chilipulver' frequently denotes a cumin/salt mixture.
            # Plain powdered chili requires a complete single-ingredient label.
            return bool(fact and fact.ingredients_complete and re.fullmatch(r"(?:ingredienser[: ]*)?(?:chili|chilipeppar)(?:pulver)?[ .%\d,]*", composition))
        return not (composition and re.search(r"\b(?:salt|socker|vitlök|lök|selleri|senap|soja|mjölk)\b", composition.split("kan innehålla")[0]))
    if canonical == 'äpple':
        from app.services.recipe_ingredient_references import reviewed_reference

        # Reuse the reviewed plain fresh apple identity. The existing package
        # and edible-quantity checks still apply independently of this identity.
        if form != 'raw_edible':
            return False
        from app.services.intake_product_links import fresh_produce_usable

        # A named variety on a fresh-produce shelf ("Äpple Granny Smith ca Klass 1")
        # counts by its edible weight (owner decision 2026-12-12).
        produce = fresh_produce_usable(product, fact)
        return reviewed_reference(product, canonical, fact) == 588 or bool(produce and produce[0] == 'äpple')
    produce = {
        "potatis": r"(?:potatis|färskpotatis|delikatesspotatis|mandelpotatis|minipotatis|bakpotatis|gourmetpotatis)(?: mandel| amandine| fina| gourmet| lösvikt| i lösvikt)*",
        "tomat": r"(?:tomat|tomater|körsbärstomat|körsbärstomater|kvisttomat|kvisttomater|plommontomat|plommontomater|cocktailtomat|cocktailtomater|pärltomater|babyplommontomater)(?: runda(?: import)?| san marzano| babyplommon| cocktail| kumato| cockt| kvist| import)*",
        "vitlök": r"vitlök", "gul lök": r"(?:gul lök|lök gul)(?: i säck| säck| i nät| nät)?", "rödlök": r"(?:rödlök|röd lök|lök röd)",
        "gurka": r"gurka", "morot": r"(?:morot|morötter)", "zucchini": r"(?:zucchini|squash)",
        # Sweet bell-pepper packs sold by gram ("Paprika Mix Klass 1" 400 g,
        # "Paprika Spets Mix", "Paprika Ramiro", "Paprika Snacks Mix"). Hot
        # varieties (Stark, Sivri, Carli) remain excluded.
        "aubergine": r"aubergine", "paprika": r"paprika(?: (?:mix|spets|spets mix|ramiro|snacks|snacks mix))?", "vitkål": r"vitkål", "broccoli": r"broccoli",
        "blomkål": r"blomkål", "champinjoner": r"champinjoner", "selleri": r"(?:selleri|stjälkselleri|blekselleri|bladselleri)",
        "haricots verts": r"haricots verts", "pepparrot": r"pepparrot", "ingefära": r"ingefära",
        "spenat": r"(?:spenat|babyspenat)",
        "rödbeta": r"(?:rödbeta|rödbetor)", "sötpotatis": r"sötpotatis",
    }
    if canonical in produce:
        # A brand can itself describe a composite food (Crème Bonjour Vitlök).
        # Removing that brand must never turn dairy/spreads into raw produce.
        if re.search(r"mejeri|färskost|mjukost|bredbar|pålägg|ost &", category):
            return False
        if (brand and product.name.casefold().startswith(brand + ' ')
                and not (fresh or frozen)):
            return False
        # "Strimlad" is plain raw produce cut by the supplier (Vitkål Strimlad
        # 400 g); the composition check below still rejects salt/oil/dressing.
        if not simple(produce[canonical], "fast|mjölig|tvättad|kok|stor|smått&gott|små|delikatess|libanesisk|grön|röd|gul|orange|lila|buketter|blad|ofilmad|i kapsel|skivor|strimlad|strimlade"):
            return False
        if re.search(r"\b(?:salt|socker|olja|smör|grädde|ättika|lag)\b", composition.split("kan innehålla")[0]):
            return False
        # Pantry shelves hold spice bags such as "Paprika Påse" (Santa Maria,
        # category "Skafferi"); without fresh produce evidence they are not
        # raw vegetables.
        # "Grönsakskonserver" contains "grönsak" but is never fresh produce.
        return not re.search(r"konserv|tork|krydd|skafferi", category) or (fresh and "konserv" not in category)
    proteins = {
        "kyckling": r"(?:kycklingfilé|kycklingbröstfilé|kycklingbröst|kyckling lårfilé|kycklinglårfilé|kyckling innerfilé|kycklinginnerfilé|kyckling bröstfilé|kyckling filé|bröstfilé majskyckling|bröstfilé kyckling|majskyckling bröstfilé|majskycklingfilé|innerfilé av (?:svensk )?kyckling|bröstfilé av (?:svensk )?kyckling)",
        "nötfärs": r"nötfärs", "fläskfärs": r"fläskfärs", "blandfärs": r"blandfärs", "fläskkött": r"(?:fläskfilé|fläskytterfilé|fläskkarré benfri|benfri fläskkarré)",
        "lax": r"(?:laxfilé|laxfile|lax filé|lax|laxloin)", "fisk": r"(?:torsk|torskfilé|sejfilé|koljafilé|alaska pollock|alaska pollockfilé|torskrygg|ryggfilé kolja|kolja ryggfilé|koljaryggfilé|sej ryggfilé|sej ryggfile|sejryggfilé|torsk ryggfilé|torskryggfilé)",
    }
    if canonical in proteins:
        return (form == "raw_edible" and simple(proteins[canonical], r"benfri|skinnfri|utan skinn|utan ben|utan skinn (?:och |o |& )?ben|skinn (?:och |o |& )?benfri|portionsbitar|bitar|i bit|bit|grytbitar|c-trim|back loin|mid loin|loin|hel sida|sida|\d+/\d+|naturell|strimlad|finstrimlad|tärnad|storpack|import|irland|danmark|tyskland|polen|fetthalt lägre än \d+%|\d+(?:[,.]\d+)?\s*%|\d+-\d+\s*%|naturbeteskött")
                and not re.search(r"\b(?:salt|socker|marinad|kryddor|vatten)\b", composition.split("kan innehålla")[0]))
    if canonical in {"yoghurt", "yoghurt naturell"}:
        return bool(re.fullmatch(r"(?:(?:mild|lätt|grekisk|turkisk|laktosfri|ekologisk|eko|naturell) )*yoghurt(?: (?:mild|lätt|naturell|laktosfri|ekologisk|eko|\d+(?:[,.]\d+)?\s*%))*", label)
                    and "naturell" in label and not re.search(r"socker|sirap|vanilj|jordgubb|banan|kokos", declared))
    if canonical == "tofu":
        return bool(re.fullmatch(r"(?:(?:naturell|fast|extra fast|ekologisk|eko) )*tofu(?: (?:naturell|fast|extra fast|firm|ekologisk|eko|vegansk|vegan))*", label.replace("/", " ")) and "naturell" in label and not re.search(r"rök|vitlök|ingefära|chili|marinad|socker", declared))
    if canonical == "keso":
        return bool(re.fullmatch(r"(?:keso|keso cottage cheese|cottage cheese)(?: (?:mini|supermini|laktosfri|naturell|ekologisk|eko|\d+(?:[,.]\d+)?\s*%))*", label))
    if canonical == "kvarg":
        # Reuse the already qualified cold-meal identity/composition rule for
        # authored content, without restricting it to named legacy recipes.
        from app.services.reviewed_cold_meals import plain_quark
        return form == "as_sold" and plain_quark(product, fact)
    if canonical == "sojasås":
        return bool(re.fullmatch(r"(?:(?:glutenfri|japansk|tamari) )*sojasås(?: (?:japansk|tamari|glutenfri|vegan))*", label))
    if canonical == "jordnötssmör":
        return bool(re.fullmatch(r"(?:(?:peanut butter|crunchy|smooth|creamy) )*jordnötssmör(?: (?:crunchy|crunch|smooth|creamy|super chunk|eko|ekologiskt))*", label))
    # Established semantic rules already distinguish the remaining canonical
    # staples. Add complete-label boundaries for compound branded alternatives.
    staples = {
        "fetaost": r"(?:grekisk )?(?:feta|fetaost)(?: block| original| laktosfri| eko| ekologisk| traditionell smak| klassisk| grekisk| i bit| bit| krav| \d+%)*",
        "ost": r"(?:ost|hårdost|hushållsost|prästost|herrgårdsost|grevé|parmesan|parmigiano reggiano)(?: lagrad| mild| mellanlagrad| riven| skivad| eko| ekologisk| \d+%)*",
        "crème fraiche": r"(?:(?:lätt|laktosfri|naturell) )*cr[èée]me fra[iî]che(?: lätt| naturell| laktosfri| eko| ekologisk| kokbar| eko/kokbar| lätt/kokbar| \d+(?:[,.]\d+)?\s*%)*",
        "rapsolja": r"rapsolja(?: kallpressad| eko| ekologisk| d-vitaminberikad)*",
        "citronjuice": r"citronjuice(?: eko| ekologisk| från koncentrat)*",
        "limejuice": r"limejuice(?: eko| ekologisk| från koncentrat)*",
        "krossade tomater": r"(?:krossade tomater|tomater krossade)(?: eko| ekologiska| finkrossade)*",
        "tomatpuré": r"tomatpuré(?: dubbelkoncentrerad| eko| ekologisk)*",
        "kokosmjölk": r"kokosmjölk(?: eko| ekologisk| original| \d+(?:[,.]\d+)?(?:-\d+(?:[,.]\d+)?)?%)*",
        "sesamfrön": r"sesamfrön(?: vita| skalade| oskalade| eko| ekologiska| burk)*",
        "senap": r"(?:dijon )?senap(?: dijon| stark| mild| grov| skånsk| sötstark| finmalen)*",
        "kapris": r"kapris(?: små| fina| fin| medelstora| medelstor| non pareilles| i lag)*", "oliver": r"(?:(?:gröna|svarta|kalamata|halkidiki) )?oliver(?: utan kärnor| urkärnade| kalamata| halkidiki| gröna| svarta| eko| ekologiska)*",
        "salt": r"(?:fint )?(?:salt|hushållssalt|finkornigt salt)(?: med jod| utan jod| fint| finkornigt)*",
        "mjölk": r"(?:standardmjölk|mellanmjölk|lättmjölk|mjölk)(?: laktosfri| ekologisk| eko| \d+(?:[,.]\d+)?\s*%)*",
    }
    if canonical in staples:
        # A certification or origin word does not change the food:
        # "Krossade Tomater KRAV" (KRAV is organic, owner 2026-11-30).
        plain = " ".join(re.sub(r"\b(?:krav|eko|ekologisk|ekologiska|ekologiskt|svensk|svenska|sverige|italien|italienska)\b", " ", label).split())
        return bool(re.fullmatch(staples[canonical], label) or re.fullmatch(staples[canonical], plain))
    grains = {
        "ris": r"(?:ris|jasminris|basmatiris|långkornigt ris|parboiled ris)",
        "pasta": r"(?:pasta|spaghetti|spagetti|penne|fusilli|makaroner|tagliatelle|rigatoni|farfalle|linguine|orecchiette)",
        "nudlar": r"(?:äggnudlar|nudlar|risnudlar)", "couscous": r"couscous",
        "linser": r"(?:röda linser|linser röda|linser)", "vetemjöl": r"(?:vetemjöl|kärnvetemjöl)",
        "havregryn": r"(?:havregryn|fina havregryn)", "ströbröd": r"(?:ströbröd|panko|panko ströbröd)",
    }
    if canonical in grains:
        if canonical == "pasta" and "pack:small_pasta" in requirements:
            return form == "dry" and simple(r"(?:risoni|kritharaki|orzo)(?: pasta)?", "original|durumvete|durum")
        if canonical == "pasta" and "pack:stewing_macaroni" in requirements:
            return form == "dry" and simple(r"(?:gammaldags idealmakaroner|idealmakaroner gammaldags)")
        if canonical == "pasta" and form == "dry" and _named_dry_wheat_pasta(label, category, declared):
            return True
        return form == "dry" and simple(grains[canonical], "fullkorn|fullkorns|glutenfri|glutenfritt|snabb|original|durumvete|durum|malet|fint|finmalet|special|siktat|torkade|delade|skalade|split")
    legumes = {"kikärtor": "kikärtor|kikärter", "kidneybönor": "kidneybönor|röda kidneybönor", "svarta bönor": "svarta bönor", "bönor": "bönor|vita bönor|stora vita bönor|vita bönor stora", "majs": "majs|majskorn|sockermajs", "ärtor": "ärtor|ärter|gröna ärtor|gröna ärter"}
    if canonical in legumes:
        if canonical == "majs" and frozen and declared:
            # Whole kernel metadata cannot override an actual declaration of
            # butter, mixed vegetables or added water. Missing declarations
            # still supply no positive allergy/nutrition/organic evidence.
            # Preserve the retained source's explicit origin notation. Never
            # discard arbitrary parentheses: they can contain real additives.
            formula = re.sub(r"\b(majskorn|majs|sockermajs)\s*\(\s*ungern\s*\)", r"\1", declared)
            # A stated country of origin closes the declaration, and frozen
            # kernels are blanched: "Förvällda majskorn* *Ekologisk råvara.
            # Ursprung: Ungern, Spanien" (Hemköp, Willys; owner request 2026-12-12).
            formula = re.sub(r"\bursprung\b.*$", "", formula)
            words, _ = _culinary_words(formula)
            corn = {"majs", "majskorn", "sockermajs"}
            allowed = corn | {"ingredienser", "ekologisk", "ekologiska", "ekologiskt", "råvara", "råvaror", "förvällda"}
            if not words.intersection(corn) or not words <= allowed:
                return False
        return simple(f"(?:{legumes[canonical]})", "kokta|avrunna|naturell|naturella|i vatten|sweet corn|extra fina|små fina|små|söta|2-p|3-pack|utan tillsatt socker")
    if canonical == "tortillas":
        # Shelf names count the breads: "Tortilla Original Medium 8-pack",
        # "Soft tortillas Large 6-p", "Tortilla Original L 6-p" (owner request 2026-12-12).
        return bool(re.fullmatch(r"(?:(?:street|corn|soft|glutenfria|glutenfri) )*(?:tortilla|tortillas|vetetortilla|vetetortillas|tortillabröd)(?: original| medium| large| small| l| m| s| fullkorn| fiber| flour| vete| majs| soft| mini| wraps| glutenfri| glutenfria| ekologiska| ekologiskt| eko| \d+-?p| \d+-?pack)*", label))
    if canonical == "bröd":
        if (form != "as_sold" or _retained_classification(product, fact, "not_ready_plain_bread")
                or _retained_classification(product, fact, "frozen")
                or (composition and not plain_bread_composition(composition))):
            return False
        if re.fullmatch(r"(?:bröd|fullkornsbröd|surdegsbröd|rågbröd|formbröd|rostbröd|lantbröd|pitabröd)(?: fullkorn| grovt| ljust| mörkt| skivat| skivor| original| vete| råg| ekologiskt| eko)*", label):
            return True
        if composition and soft_bread_shelf(category, label) and plain_bread_composition(composition):
            # Any plain soft bread from the bread shelf, whatever its name
            # ("Fiberfrisk", "Surdegsbröd Lantgoda"); owner decision 2026-12-13.
            return True
        return bool(fact and len(fact.ingredients) == 1 and plain_bread_composition(composition)
                    and _retained_classification(product, fact, "ready_baked_bread", raw_fields={
                        "name": product.name, "listOfIngredients": fact.ingredients[0]}))
    from app.services.content_pack_requirements import INTAKE_IDENTITIES, additional_whole_identity
    if canonical in INTAKE_IDENTITIES and form == "dry":
        if fresh or frozen:
            return False
        if canonical in {"timjan", "rosmarin"} and not (
                re.search(r"krydd|skaffer", category) or re.search(r"torkad|burk|påse", label)):
            return False
    return additional_whole_identity(canonical, form, label, composition)


def _culinary_words(composition):
    # This parses a stated culinary formula. It does not assert that retailer
    # source coverage is complete enough to prove allergen absence. Preserve
    # the original declaration and its separate ingredients_complete flag.
    declared = re.split(r"kan innehålla|kan indeholde|may contain|förvaras|förvaring", composition.casefold())[0]
    return set(re.findall(r"[^\W\d_]+", declared)), declared


def plain_juice_composition(canonical, composition):
    # Origin and certification are not extra ingredients. Remove only these
    # explicit metadata shapes, preserving every token of the actual formula.
    fruit = {"citronjuice": "citron", "limejuice": "lime"}.get(canonical)
    if fruit is None:
        return False
    source = composition.casefold()
    source = re.sub(rf"\b{fruit} juice\b", canonical, source)
    source = re.sub(rf"\({fruit}: (?:eu \()?[^()]+\)?\)", "", source)
    source = re.split(r"\*+krav-ekologisk ingrediens\.", source)[0]
    # The fruit's own peel oil in a >=99% juice is a declared citrus component.
    # Remove only this exact phrase; generic oils/flavours remain disallowed.
    peel_oil = f"eterisk olja (från {fruit}skal)"
    if peel_oil in source:
        fraction = re.search(r"juice\s*\(?\s*(\d+(?:[,.]\d+)?)\s*%", source)
        if fraction is None or float(fraction[1].replace(',', '.')) < 99:
            return False
        source = source.replace(peel_oil, "")
    words, declared = _culinary_words(source)
    allowed = {canonical, "ingredienser", "juice", "från", "koncentrat", "framställd", "framställt", "av", "vatten",
               "antioxidationsmedel", "konserveringsmedel", "kaliummetabisulfit", "kaliumdisulfit", "svaveldioxid",
               "natriumbensoat", "e", "citronsyra", "sulfit", "ekologisk", "pastöriserad", "inte"}
    if not words or canonical not in words or not words <= allowed:
        return False
    if "vatten" in words and "från koncentrat" not in declared:
        return False
    fraction = re.search(r"juice\s*\(?\s*(\d+(?:[,.]\d+)?)\s*%", declared)
    return fraction is None or float(fraction.group(1).replace(",", ".")) >= 99


def plain_peanut_composition(composition):
    source = re.sub(r"\*ekologisk ingrediens\.?", "", composition.casefold())
    words, _ = _culinary_words(source)
    allowed = {"ingredienser", "jordnötter", "jordnöt", "jordnötssmör", "rostade", "malda", "och", "ekologiska",
               "ekologisk", "salt", "havssalt", "kina", "argentina", "ursprung", "eu", "icke"}
    return bool(words & {"jordnötter", "jordnöt"}) and words <= allowed


# Owner decision 2026-12-13: "bröd" in a recipe is any plain soft bread from
# the store's own bread shelf. Hard, flat, fast-food, sweet, gluten-free,
# frozen and bake-at-home shelves are not; neither are spiced or fruit breads.
_SOFT_BREAD_SHELF = re.compile(
    r"bröd > (?:matbröd|ljust bröd|butiksbakat bröd|rostbröd|baguetter & lösbröd)\b"
    r"|matbröd > (?:ljust bröd|mörkt & grovt bröd|surdegsbröd)\b"
    r"|eget bageri > eget matbröd|bröd & kakor > bageribröd$|surdegsbröd, eb"
    r"|^(?:ljust bröd|mörkt & grovt bröd|butiksbakat bröd|bröd)$")
_NOT_SOFT_BREAD = re.compile(
    r"glutenfri|fryst|grädda hemma|knäck|tunnbröd|korvbröd|hamburgerbröd|tortilla|pita|kex|skorp"
    r"|bulle|kaka|kakor|längd|söt|vört|jul|saffran|kanel|kardemumma|kavring|russin|frukt|choklad|\bost"
    r"|lingon|tranbär|blåbär|nypon|aprikos|fikon|dadel|müsli|keso")


_NOT_SOFT_BREAD_ANYWHERE = re.compile(r"glutenfri|fryst|grädda hemma|\bjul")


def soft_bread_shelf(category, label):
    """The store's own shelf for plain soft bread, and no other kind by name.

    A department above the shelf may name other goods ("Bröd & Kakor >
    Matbröd"); only the shelf's own sub-shelves and the name can exclude.
    """
    category = " ".join((category or "").casefold().split())
    shelf = _SOFT_BREAD_SHELF.search(category)
    return bool(shelf and not _NOT_SOFT_BREAD_ANYWHERE.search(category)
                and not _NOT_SOFT_BREAD.search(category[shelf.end():])
                and not _NOT_SOFT_BREAD.search(label))


# Superscript and star footnote markers on declared ingredients ("vetemjöl¹").
_FOOTNOTE = re.compile(r"[¹²³⁴⁵⁶⁷⁸⁹⁰*†]")


_BREAD_NOTE = re.compile(
    r"\s*[\d°]*\s*(?:andel|andelen|ande len|brödet|bröden|ursprung|fullkornsingrediens|ekologisk|"
    r"innehåller naturligt|bra att veta|bäst före|förvaring|förvaras|produkten|källsortering|"
    r"tillverkad|bakad|se separat|för bästa|skurna|fullkornshalt)")


def plain_bread_composition(composition):
    """A reviewed plain cereal formula; this does not prove allergen absence.

    Owner decision 2026-12-13: seeds, kernels, flakes, bran, scalded flour,
    malt, enzymes and emulsifiers belong in a plain bread; milk, egg, cheese,
    fruit, spices, palm or other fat, and baking mixes do not.
    """
    # "vegetabilisk olja (raps)" names rapeseed oil; other vegetable fats stay out.
    source = re.sub(r"vegetabilisk(?:a|t)? olj(?:a|or) \((?:raps|solros)(?:, ?(?:raps|solros))*\)", "rapsolja",
                    _FOOTNOTE.sub("", composition.casefold()))
    # Only these E numbers, by their own names; any other stays unknown.
    source = re.sub(r"\be ?300\b", "askorbinsyra", source)
    source = re.sub(r"\be ?47[12](?: ?[a-f])?\b", "emulgeringsmedel", source)
    source = re.sub(r"antioxidationsmedel ?\(askorbinsyra\)", "askorbinsyra", source)
    # Sentences after the list that only describe the bread ("Andelen fullkorn
    # är 32%", "Ursprung: Sverige", "Bäst före"); every other sentence stays.
    sentences = re.split(r"\.(?=\s|$)", source)
    source = ". ".join(s for s in sentences if not _BREAD_NOTE.match(s))
    words, declared = _culinary_words(source)
    flours = {"vetemjöl", "rågmjöl", "fullkornsvetemjöl", "fullkornsrågmjöl", "havremjöl",
              "kornmjöl", "dinkelmjöl", "durumvetemjöl", "fullkornsmjöl", "grahamsmjöl",
              "fullkornsdinkelmjöl", "rågsikt", "vetesikt", "mjöl"}
    allowed = flours | {"ingredienser", "vatten", "jäst", "surdeg", "surdegspulver", "vete", "råg",
        "korn", "havre", "dinkel", "malt", "vetemalt", "rågmalt", "kornmalt", "maltmjöl",
        "rågkärnor", "vetekärnor", "havregryn", "vetegluten", "gluten", "fullkorn", "fullkorns",
        "socker", "sirap", "rapsolja", "solrosolja", "olivolja", "salt", "havssalt",
        "mjölbehandlingsmedel", "askorbinsyra", "enzym", "enzymer", "av", "och",
        "grovt", "grova", "klippta", "krossade", "fermenterat", "siktat", "torkad", "torkat",
        "ekologisk", "ekologiskt", "ekologiska",
        # Plain grains, seeds and their processing (owner decision 2026-12-13).
        "fullkornsråg", "fullkornsvete", "fullkornsdinkel", "durumvete", "dinkelvete", "vetekorn", "rågkorn",
        "kärnor", "fullkornskärnor", "rågkross", "vetekross", "krossat", "krossad", "klippt",
        "sammalet", "sammalt", "groddade", "groddat", "groddad", "mältat", "mältad", "mältade", "vört",
        "skållat", "skållad", "skållning", "rågskållning", "veteskållning", "rågsurdeg", "vetesurdeg",
        "linfrö", "linfrön", "solrosfrön", "solroskärnor", "pumpakärnor", "pumpafrön", "sesamfrö",
        "sesamfrön", "chiafrö", "chiafrön", "vallmofrö", "vallmofrön", "hampafrön", "hirs", "quinoa",
        "havreflingor", "rågflingor", "veteflingor", "kornflingor", "dinkelflingor",
        "vetekli", "rågkli", "havrekli", "havrefiber", "rågfiber", "vetefiber",
        "olja", "raps", "solros", "jod", "jodberikat", "jodberikad", "med", "på", "från", "ingrediens",
        "emulgeringsmedel", "mono", "diglycerider", "fettsyror", "amylas", "xylanas", "lipas",
        "glukosoxidas", "honung", "melass", "druvsocker", "dextros", "glukossirap",
        "solrosfrö", "hampafrö", "frön", "valsade", "malda", "korngryn", "råggryn", "vetegryn",
        "fullkornshavremjöl", "fullkornsdurumvete", "fullkornsdurumvetemjöl", "vetemaltmjöl", "maltextrakt",
        "ölmalt", "fermenterad", "inaktiv", "inaktiverad", "syrningskultur", "startkultur", "jästnäring",
        "veteprotein", "vetegroddar", "vetegrodda", "pumpafrö", "kruskakli", "bagerisikt", "siktatrågmjöl",
        "fullkornsmjölmix", "vörtextrakt", "kornmaltextrakt", "kallpressad", "medelhavssalt", "innehåller", "består", "som",
        # A bakery's flour premix, whose declared contents are each checked here.
        "brödmix", "bakmix", "rågbas", "rågmjölmix", "multiseed", "fryspulver", "bakhjälpmedel", "gourmetbas",
        "rapslecitin", "mjölbehandlings", "medel", "rågmaltsmjöl", "rågmaltmjöl", "kornmaltsextrakt",
        "extrakt", "vetegrits", "endast", "gula", "bruna",
        # Norwegian and Danish words on Nordic labels, and origin.
        "gjær", "gær", "gjaer", "vann", "vand", "hvedemel", "hvetemel", "rug", "rugmel", "bygg",
        "eu", "sverige", "svensk", "svenskt", "ursprung", "råvara", "råvaror"}
    first = re.sub(r"^\s*ingredienser\s*:?\s*", "", declared)
    first = re.sub(r"^ekologisk(?:t|a)?\s+", "", first)
    first_word = re.match(r"[^\W\d_]+", first)
    return bool(words <= allowed and words & flours and "vatten" in words
                and words & {"jäst", "surdeg", "surdegspulver"}
                and first_word and first_word[0] in flours | {"vatten", "surdeg", "brödmix", "bakmix", "rågmjölmix"})


# Owner decision 2026-11-13: what a user puts in the pantry is uncooked. A
# generic row without a stated form therefore serves a recipe that wants the
# food raw, dry or as sold, never one that wants it cooked or drained (the
# weights differ). A form the user did state still has to match exactly.
UNCOOKED_FORMS = frozenset({"raw_edible", "dry", "as_sold"})


def pantry_form_compatible(item, row):
    """Generic stock is uncooked unless its form says otherwise; exact stock uses resolved keys."""
    form = item.get("form")
    if form is None and not item.get("nutrition_reference") and row.get("input_form") in UNCOOKED_FORMS:
        form = row["input_form"]
    if form is None and item.get("nutrition_reference"):
        from app.services.nutrition_reference import MAPPINGS, validate_pantry_reference
        try:
            identity = validate_pantry_reference(item["name"], item["unit"], item["nutrition_reference"])
            reference_form = MAPPINGS[identity][1]
            form = ("raw_edible" if reference_form.startswith("raw") else
                    "cooked_drained" if reference_form == "drained" else
                    "preserved_drained" if reference_form == "preserved_drained" else
                    "dry" if reference_form == "dry" else
                    "as_sold" if reference_form in {"ready", "canned_with_liquid", "frozen"} else None)
        except (ValueError, KeyError):
            return False
    if form != row.get("input_form"):
        return False
    requirements = row.get("product_requirements", ()) or ()
    if any(r.removeprefix("pack:").startswith("intake_all_") for r in requirements):
        # A reviewed exact-product requirement is met only by a product whose
        # identity (store, article, snapshot) was checked. A typed name has
        # none, so only a chosen product can meet it (owner decision 2026-11-13).
        return False
    from types import SimpleNamespace
    category = "frukt och grönsaker" if form == "raw_edible" else "kryddor" if form == "dry" else ""
    if not _whole_food_identity(row["name"], form, SimpleNamespace(name=item["name"], category=category), None):
        return False
    return _requirements_compatible(row["name"], row.get("product_requirements", ()),
        SimpleNamespace(name=item["name"], category=category), None)
