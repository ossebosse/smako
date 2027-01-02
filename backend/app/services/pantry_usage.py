"""How the recipe library asks for an ingredient, as advice for the pantry.

Pantry goods are taken as uncooked (complete_recipes.pantry_form_compatible).
This module reads which unit the current recipes use for a name, and in how
many recipe uses a row typed with that name would be accepted, so an
interface can say when a chosen product is needed. Nothing here states a fact
about the goods at home, and nothing is matched or priced.
"""

from __future__ import annotations

import os
from collections import Counter, defaultdict
from functools import lru_cache

from app.services.ingredient_normalizer import canonicalize_ingredient_name, normalize_quantity


@lru_cache(maxsize=2)
def _usage(generation: int):
    from app.services.recipe_library import current_recipes

    forms, units, rows = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    for recipe in current_recipes(generation):
        for ingredient in recipe.ingredients:
            name = canonicalize_ingredient_name(ingredient.canonical_name or ingredient.name)
            if ingredient.form:
                forms[name][ingredient.form] += 1
                rows[name][(ingredient.name, ingredient.form, tuple(ingredient.product_requirements or ()))] += 1
            try:
                units[name][normalize_quantity(ingredient.quantity, ingredient.unit)[1]] += 1
            except (TypeError, ValueError):
                continue
    return ({name: counts.most_common(1)[0][0] for name, counts in forms.items()},
            {name: counts.most_common(1)[0][0] for name, counts in units.items()}, dict(rows))


_counted: tuple[object, int] = (None, 0)


def _generation() -> int:
    """How many packs the library has; counted again when its manifest's file has changed.

    Reading one linked recipe asks about 45 times, and reading the whole manifest each time
    was most of the 25 milliseconds a recipe took (2027-01-02).
    """
    global _counted
    from app.services import meal_library_content as content

    path = f"{content.ROOT}/{content.MANIFEST.name}"
    stat, read = os.stat(path), content.manifest_entries
    version = (path, stat.st_mtime_ns, stat.st_size, read)
    if _counted[0] != version:
        _counted = (version, len(read()["current"]))
    return _counted[1]


COOKED_OR_DRAINED = frozenset({"cooked_drained", "preserved_drained"})


def library_identity(name: str) -> tuple[str, tuple[str, ...]] | None:
    """The library's reviewed product identity for this name, for a person's own recipe.

    Owner decision 2026-12-08: an own recipe (typed or from a link) finds the
    same reviewed products as Smako's recipes with that name ("muskot" finds
    "Muskotnöt Malen" through its reviewed intake links). Returns the form most
    library uses give the name and every reviewed intake requirement of that
    form, or None. Only reviewed intake links are lent: they add retrieval and
    identity evidence. An own recipe has no authored design, so its form
    boundaries are not applied (complete_recipes.product_form_compatible) and
    nothing the plain name already finds is taken away. Cooked or drained forms
    are not lent: they change how a package's quantity is counted.
    """
    rows = _usage(_generation())[2].get(canonicalize_ingredient_name(name), {})
    uses = Counter()
    for (_name, form, requirements), count in rows.items():
        if any(r.startswith("pack:intake_all_") for r in requirements):
            uses[form] += count
    if not uses:
        return None
    form = uses.most_common(1)[0][0]
    if form in COOKED_OR_DRAINED:
        return None
    lent = sorted({r for (_name, f, requirements) in rows if f == form
                   for r in requirements if r.startswith("pack:intake_all_")})
    return form, tuple(lent)


def library_form(name: str) -> str | None:
    """The form most of the library's rows with this name ask for, or None.

    Used to check an own recipe's products as the library checks its own
    (owner request 2026-12-09); cooked or drained forms are not returned.
    """
    form = _usage(_generation())[0].get(canonicalize_ingredient_name(name))
    return None if form in COOKED_OR_DRAINED else form


def _usable(typed: str, unit: str | None, rows) -> list[int]:
    """In how many recipe uses a row typed like this is accepted, and of how many.

    Uses the planner's own rule (pantry_form_compatible) for an uncooked row.
    Many recipes ask for a particular kind (which rice, which cut), and only a
    chosen product can show that; such uses count as not accepted, exactly as
    when planning. So do recipes that want the food cooked or drained.
    """
    from app.services.complete_recipes import pantry_form_compatible

    fits = total = drained = 0
    for (name, form, requirements), uses in rows.items():
        drained += uses if form in COOKED_OR_DRAINED else 0
        try:
            accepted = pantry_form_compatible({"name": typed, "unit": unit},
                                              {"name": name, "input_form": form, "product_requirements": requirements})
        except (AttributeError, KeyError, TypeError, ValueError):
            accepted = False
        fits += uses if accepted else 0
        total += uses
    # [covered, all uses, uses that want the food cooked or drained]
    return [fits, total, drained]


# Kinds a person can name for a broad word, when recipes need to know the kind
# (step 5, 2026-11-15). Offered only when the kind itself is enough for the
# recipes; exact-product requirements still need a chosen product.
KINDS = {
    "ris": ("långkornigt ris", "jasminris", "basmatiris"),
    "gul lök": ("gul lök", "rödlök"),
}


def usual_recipe_use(name: str) -> dict:
    """The unit recipes most often use for this name, and how many uses an uncooked row covers.

    Also, for a broad name, the kinds that recipes can use as typed, and for
    eggs the standard edible weight per egg by size, so eggs can be counted.
    The answer is shared: nobody may change it.
    """
    return _usual_recipe_use(_generation(), name)


@lru_cache(maxsize=8_192)
def _usual_recipe_use(generation: int, name: str) -> dict:
    from app.services.official_product_facts import EGG_STANDARD_EDIBLE_G

    forms, units, rows = _usage(generation)
    canonical = canonicalize_ingredient_name(name)
    usable = _usable(name, units.get(canonical), rows.get(canonical, {}))
    kinds = []
    if usable[1] and usable[0] < usable[1] / 2:
        for kind in dict.fromkeys([*KINDS.get(canonical, ()), *([canonical] if canonical != name.casefold().strip() else [])]):
            own = canonicalize_ingredient_name(kind)
            fits, uses, _ = _usable(kind, units.get(own), rows.get(own, {}))
            if kind.casefold() != name.casefold().strip() and uses and fits >= uses / 2:
                kinds.append({"name": kind, "usable": [fits, uses]})
    eggs = ({size.upper(): grams for size, grams in EGG_STANDARD_EDIBLE_G.items() if size != "xl"}
            if canonical == "ägg" and units.get(canonical) == "g" else None)
    return {"form": forms.get(canonical), "unit": units.get(canonical), "used_in_recipes": canonical in units,
            "usable": usable, "kinds": kinds, "egg_grams": eggs}


def drained_from_package(name: str, product, fact) -> bool:
    """Recipes want this name drained and the product declares no drained mass.

    The planner then counts the package weight (owner decision 2026-11-13),
    and the interface says the drained weight can be lower.
    """
    from app.services.complete_recipes import declared_drained

    canonical = canonicalize_ingredient_name(name)
    drained = [(n, form, requirements) for (n, form, requirements) in
               _usage(_generation())[2].get(canonical, {}) if form in COOKED_OR_DRAINED]
    return bool(drained) and not any(
        declared_drained(canonicalize_ingredient_name(n), form, requirements, product, fact)
        for n, form, requirements in drained)
