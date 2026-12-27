"""Deterministic dietary filtering before recipe candidate generation.

Prices and products stay source-owned.  This module only narrows the canonical
economic ingredient universe and validates the resulting recipes; it never
asks a provider for alternate products and never infers prices.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.models.plan import DietPreference
from app.models.recipe import Recipe
from app.services.economic_ingredient_selector import EconomicIngredientPool
from app.services.ingredient_normalizer import (
    _search_text,
    canonicalize_ingredient_name,
    diet_ingredient_names,
)
from app.services.product_semantics import semantic_requirement

_MEAT_OR_FISH = frozenset(
    {
        "kyckling",
        "kycklingfilé",
        "kycklinglever",
        "fläskkött",
        "fläskfärs",
        "fläskkotlett",
        "falukorv",
        "korv",
        "nötfärs",
        "nötkött",
        "oxkött",
        "blandfärs",
        "lamm",
        "lammkött",
        "lammfärs",
        "fläsklever",
        "fläsksida med svål",
        "kalvlägg med ben",
        "lufttorkad skinka",
        "kokt skinka",
        "blodpudding",
        "fjälster",
        "gelatinblad",
        "gelatin",
        "kalkon",
        "bacon",
        "skinka",
        "fisk",
        "lax",
        "torsk",
        "tonfisk",
        "sej",
        "räkor",
        "skaldjur",
        "råa räkor",
        "råa skalade vannameiräkor", "blåmusselkött utan skal",
        "musslor",
        "bläckfisk",
        "makrill",
        "rökt makrill",
        "sardiner",
        "matjessill",
        "stenbitsrom",
        "rimmat fläsk",
        "rökt lax",
        "varmrökt lax",
        "fläskkarré", "kalvfärs", "guanciale", "fisksås", "sardeller",
        "hel kyckling", "nötinnanlår", "högrev", "nötstek", "getkött", "ungnötslever",
        "nöthjärta", "oxtunga", "nötblod", "räkpasta", "torkade räkor",
        "svensk ansjovis", "svensk ansjovis med spad", "isterband", "ister",
        "nötkött för snabbstekning", "ostronsås", "worcestershiresås",
        "oxsvans med ben", "rimmat fläsklägg", "ätklar inläggningssill", "corned beef på burk", "färsk chorizokorv", "benfri lammstek", "färsk salsicciakorv",
    }
)
_MEAT_OR_FISH_FAMILIES = frozenset(
    {"meat", "poultry", "fish", "seafood", "shellfish", "organ"}
)
# Culinary categories for request filtering, never aliases or product matches.
FINFISH_INGREDIENTS = frozenset({"fisk", "lax", "torsk", "tonfisk", "makrill", "rökt makrill",
    "sardiner", "matjessill", "stenbitsrom", "rökt lax", "varmrökt lax", "svensk ansjovis",
    "svensk ansjovis med spad", "ätklar inläggningssill"})
FISH_FLAVOURINGS = frozenset({"sardeller", "fisksås", "ostronsås", "worcestershiresås"})
FISH_SEASONINGS = FISH_FLAVOURINGS | frozenset({"räkpasta", "torkade räkor"})
SHELLFISH_INGREDIENTS = frozenset({"räkor", "råa räkor", "skaldjur", "musslor", "bläckfisk",
    "råa skalade vannameiräkor", "blåmusselkött utan skal"})
POULTRY_INGREDIENTS = frozenset({"kyckling", "hel kyckling", "kalkon"})
# This reviewed sausage is explicitly pork + beef. This only narrows user
# exclusions; it never aliases product identity or supplies nutrition facts.
_REVIEWED_MEAT_COMPONENTS = {"färsk chorizokorv": frozenset({"fläskkött", "nötkött"}),
                             "färsk salsicciakorv": frozenset({"fläskkött"}),
                             "benfri lammstek": frozenset({"lamm", "lammkött"})}
# Owner report 2026-11-19: "Ät inte fläsk" with Kött gave a recipe with
# blodpudding. Some foods are made of an animal without naming it. A term the
# person avoids also avoids these foods (whole word, start or end of a word).
# Fails closed: sausage and blandfärs are avoided even when some brands use
# other meat. Only narrows; it never aliases product identity.
_PORK = ("fläsk", "gris", "griskött", "svin", "svinkött", "fläskkött")
_PORK_FOODS = ("blodpudding", "blodkorv", "bacon", "skinka", "korv", "isterband", "ister",
               "guanciale", "pancetta", "prosciutto", "salami", "chorizo", "chorizokorv", "salsiccia",
               "salsicciakorv", "kassler", "sidfläsk", "blandfärs", "pepperoni", "leverpastej", "pastej",
               "fjälster", "svål", "grisblod", "svinblod", "grisfett", "svinfett", "lardo", "sylta",
               "pressylta", "kotlett", "karré", "revbensspjäll", "spjäll", "julskinka", "serranoskinka",
               "parmaskinka", "fläskkarré", "fläsklägg", "fläsklever", "fläskfilé")
_BEEF = ("nöt", "nötkött", "oxe", "oxkött")
_BEEF_FOODS = ("oxfilé", "högrev", "entrecôte", "entrecote", "blandfärs", "corned beef", "kalv", "kalvkött",
               "kalvfärs", "oxbringa", "bringa", "rostbiff", "fransyska", "innanlår", "nötstek", "oxsvans",
               "oxtunga", "ungnöt", "nötblod", "biff", "bresaola", "pastrami")
IMPLIED_BY_EXCLUSION = {
    **{term: _PORK_FOODS for term in _PORK},
    **{term: _BEEF_FOODS for term in _BEEF},
    "lamm": ("får", "fårkött", "lammfärs", "lammstek", "lammkotlett"),
    "kyckling": ("höns", "hönsfilé", "kycklingkorv"),
}


def implied_by_exclusion(term: str) -> tuple[str, ...]:
    """The term itself and the foods made of it that do not name it."""
    key = " ".join(str(term).casefold().split())
    return (key, *IMPLIED_BY_EXCLUSION.get(key, ()))


def names_food(food: str, text: str) -> bool:
    """A whole word, or the end of a compound ("falukorv" is a korv, "korvbröd" is bread)."""
    words = " ".join(str(text).casefold().split())
    if " " in food:
        return f" {food} " in f" {words} "
    for word in words.split():
        if word == food or (len(food) >= 4 and len(word) - len(food) >= 3 and word.endswith(food)):
            return True
    return False


# Pescetarian keeps fish and seafood, including fish-based flavourings.
_SEAFOOD = FINFISH_INGREDIENTS | FISH_SEASONINGS | SHELLFISH_INGREDIENTS
_MEAT = _MEAT_OR_FISH - _SEAFOOD
_MEAT_FAMILIES = frozenset({"meat", "poultry", "organ"})
_OTHER_ANIMAL = frozenset(
    {
        "ägg",
        "mjölk",
        "grädde",
        "crème fraiche",
        "ost",
        "smör",
        "yoghurt",
        "yoghurt naturell",
        "kvarg",
        "keso",
        "fetaost",
        "halloumi",
        "grillost",
        "mozzarella",
        "honung",
        "äggvita",
        "äggula",
        "kokta ägg",
        "kondenserad mjölk",
        "ricotta",
        "paneer",
        "getost",
        "mascarpone",
        "ädelost",
        "färskost",
        "kefir",
        "filmjölk",
        "parmesan", "pecorino romano", "lagrad pecorino", "gruyère", "ghee", "mjölkpulver", "evaporerad mjölk",
    }
)
_OTHER_ANIMAL_FAMILIES = frozenset({"dairy", "egg"})


def _excluded_by_diet(name: str, preference: DietPreference) -> bool:
    # Every reading of the name (diet_ingredient_names): "grillad kyckling" is
    # bought as grilled chicken but is still chicken for a vegetarian.
    return any(_excluded_canonical_by_diet(canonical, preference) for canonical in diet_ingredient_names(name))


def _excluded_canonical_by_diet(canonical: str, preference: DietPreference) -> bool:
    family = semantic_requirement(canonical).food_family
    if preference is DietPreference.PESCETARIAN:
        return canonical in _MEAT or family in _MEAT_FAMILIES
    if preference is DietPreference.VEGETARIAN:
        return canonical in _MEAT_OR_FISH or family in _MEAT_OR_FISH_FAMILIES
    if preference is DietPreference.VEGAN:
        return (
            canonical in _MEAT_OR_FISH
            or canonical in _OTHER_ANIMAL
            or family in _MEAT_OR_FISH_FAMILIES
            or family in _OTHER_ANIMAL_FAMILIES
        )
    return False


def recipe_contains_fish(recipe: Recipe) -> bool:
    """Preserve sealed legacy flags and also check explicit culinary identities."""
    return bool(recipe.design and recipe.design.fish) or any(
        diet_ingredient_names(i.canonical_name or i.name) & (FINFISH_INGREDIENTS | FISH_FLAVOURINGS)
        for i in recipe.ingredients)


def ingredient_is_excluded(name: str, exclusions: Iterable[str]) -> bool:
    """Explicit fish excludes the existing fish family, not only the generic name."""
    exclusions = tuple(exclusions)
    return any(_canonical_is_excluded(canonical, exclusions) for canonical in diet_ingredient_names(name))


def _canonical_is_excluded(canonical: str, exclusions: tuple) -> bool:
    excluded = {canonicalize_ingredient_name(v) for v in exclusions if str(v).strip()}
    return canonical in excluded or bool(_REVIEWED_MEAT_COMPONENTS.get(canonical, frozenset()) & excluded) or any(
        names_food(food, canonical) for term in excluded for food in IMPLIED_BY_EXCLUSION.get(term, ())) or (
        any(v.casefold().strip() == "fisk" for v in exclusions)
        and (canonical in FINFISH_INGREDIENTS | FISH_FLAVOURINGS
             # A lone "/" or "ø" in a name or declaration has no food text and names no food. It
             # stopped the store map with an error on 2026-12-27.
             or bool(_search_text(canonical)) and semantic_requirement(canonical).food_family == "fish")
    )


def excluded_ingredients(
    preference: DietPreference | str,
    avoid_ingredients: Iterable[str] = (),
) -> frozenset[str]:
    """Return canonical ingredients excluded by one consumer request."""

    preference = DietPreference(preference)
    excluded = {
        canonicalize_ingredient_name(value)
        for value in avoid_ingredients
        if str(value).strip()
    }
    if preference is DietPreference.PESCETARIAN:
        excluded.update(_MEAT)
    elif preference is DietPreference.VEGETARIAN:
        excluded.update(_MEAT_OR_FISH)
    elif preference is DietPreference.VEGAN:
        excluded.update(_MEAT_OR_FISH)
        excluded.update(_OTHER_ANIMAL)
    return frozenset(excluded)


def filter_economic_pool(
    pool: EconomicIngredientPool,
    *,
    preference: DietPreference | str,
    avoid_ingredients: Iterable[str] = (),
) -> EconomicIngredientPool:
    """Narrow an already local pool without any source/provider request."""

    preference = DietPreference(preference)
    avoid_ingredients = tuple(avoid_ingredients)
    explicitly_excluded = {
        canonicalize_ingredient_name(value)
        for value in avoid_ingredients
        if str(value).strip()
    }
    if preference is DietPreference.MIXED and not explicitly_excluded:
        return pool

    def allowed(name: str) -> bool:
        canonical = canonicalize_ingredient_name(name)
        return not ingredient_is_excluded(canonical, avoid_ingredients) and not _excluded_by_diet(
            canonical, preference
        )

    def candidates(rows: dict[str, list]) -> dict[str, list]:
        return {
            name: values
            for name, values in rows.items()
            if allowed(name)
        }

    return EconomicIngredientPool(
        ingredients=[
            signal
            for signal in pool.ingredients
            if allowed(signal.canonical)
        ],
        candidates_by_name=candidates(pool.candidates_by_name),
        semantic_candidates_by_name=candidates(pool.semantic_candidates_by_name),
        matched_candidates_by_name=candidates(pool.matched_candidates_by_name),
        search_queries_executed=pool.search_queries_executed,
        products_considered=pool.products_considered,
    )


# A meal type's own choice "meat": every dish is built on meat or poultry
# (beef, pork, chicken, lamb, game, sausage ...). It only narrows which recipes
# are chosen; it is not one of the plan-wide DietPreference values.
MEAT_DISHES = "meat"
# Animal by-products that make a dish non-vegetarian without making it a meat dish.
_NOT_A_MEAT_PORTION = frozenset({"gelatin", "gelatinblad", "fjälster", "ister", "nötblod"})


def is_meat_dish(recipe: Recipe) -> bool:
    """True when the dish's main protein is meat or poultry, not fish or shellfish."""
    from app.services.personal_policy import protein_category

    if protein_category(recipe) not in {"meat", "chicken"}:
        return False
    for ingredient in recipe.ingredients:
        canonical = canonicalize_ingredient_name(ingredient.canonical_name or ingredient.name)
        if canonical in _NOT_A_MEAT_PORTION:
            continue
        if canonical in _MEAT or semantic_requirement(canonical).food_family in _MEAT_FAMILIES:
            return True
    return False


def recipe_respects_diet(
    recipe: Recipe,
    *,
    preference: DietPreference | str,
    avoid_ingredients: Iterable[str] = (),
) -> bool:
    if preference == MEAT_DISHES:
        return is_meat_dish(recipe) and recipe_respects_diet(
            recipe, preference=DietPreference.MIXED, avoid_ingredients=avoid_ingredients)
    preference = DietPreference(preference)
    avoid_ingredients = tuple(avoid_ingredients)
    return not any(
        (
            ingredient_is_excluded(ingredient.canonical_name or ingredient.name, avoid_ingredients)
            or _excluded_by_diet(
                ingredient.canonical_name or ingredient.name,
                preference,
            )
        )
        for ingredient in recipe.ingredients
    )


__all__ = [
    "IMPLIED_BY_EXCLUSION",
    "MEAT_DISHES",
    "excluded_ingredients",
    "filter_economic_pool",
    "implied_by_exclusion",
    "is_meat_dish",
    "names_food",
    "recipe_respects_diet",
]
