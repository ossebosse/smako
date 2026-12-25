"""Canonical ingredient names and deterministic unit conversion."""

from __future__ import annotations

import re
import unicodedata
from collections import OrderedDict
from collections.abc import Iterable
from decimal import Decimal

from app.models.ingredient import NormalizedIngredient
from app.models.recipe import Recipe
from app.services.pure_memo import pure_memo

from grocery_data.app.domain.recipe import RECIPE_RELEVANT_INGREDIENTS

# Aliases are intentionally conservative.  In particular, ingredients which
# are not always interchangeable (nötfärs/blandfärs, smör/margarin) remain
# distinct canonical ingredients.
CANONICAL_ALIASES: dict[str, tuple[str, ...]] = {
    # Same dry whole coconut commodity; full-label/form/composition gates still
    # reject sweetened flakes, desserts, coconut flour, milk and oil.
    "kokosflingor": ("kokosflingor", "riven kokos", "kokos riven"),
    "chiliflakes": ("chiliflakes", "chili flakes", "chiliflingor"),
    "rökt paprikapulver": ("rökt paprikapulver", "paprikapulver rökt", "rökt paprika", "paprika rökt",
                           "paprika smoked", "smoked paprika"),
    # Real Coop source: parent "Vetemjöl", exact child "Kärnvetemjöl".
    # Do not collapse the ambiguous generic "mjöl" or other flour identities.
    "vetemjöl": ("vetemjöl", "kärnvetemjöl"),
    # Organ ingredients are distinct recipe requirements.  They deliberately
    # precede the backwards-compatible generic ``kyckling`` identity so a
    # chicken-heart recipe can match heart while ordinary chicken never does.
    "kycklinghjärta": (
        "kycklinghjärta",
        "kycklinghjärtan",
        "kycklinghjarta",
        "kycklinghjartan",
        "kyckling hjärta",
        "kyckling hjärtan",
        "kyckling hjarta",
        "kyckling hjartan",
        "chicken heart",
        "chicken hearts",
        "chicken_heart",
    ),
    "kycklinglever": (
        "kycklinglever",
        "kyckling lever",
        "chicken liver",
        "chicken_liver",
    ),
    "kycklingkrås": (
        "kycklingkrås",
        "kycklingkras",
        "kyckling krås",
        "kyckling kras",
    ),
    "kycklingmage": (
        "kycklingmage",
        "kycklingmagar",
        "kyckling mage",
        "kyckling magar",
        "chicken gizzard",
        "chicken gizzards",
        "chicken_gizzard",
    ),
    "kycklinginälvor": (
        "kycklinginälvor",
        "kycklinginalvor",
        "kyckling inälvor",
        "kyckling inalvor",
        "chicken offal",
        "chicken_offal",
    ),
    # Keep the long-standing Swedish recipe normalization below (filé is
    # aggregated with generic chicken).  This explicit internal canonical is
    # available when a caller deliberately asks for a breast-only semantic
    # requirement rather than when ordinary recipe text happens to say filé.
    "chicken_breast": ("chicken breast",),
    "kyckling": (
        "kyckling",
        "kycklingfilé",
        "kycklingfile",
        "kyckling filé",
        "kyckling file",
        "kycklingbröst",
        "kycklingbrost",
        "bröstfilé",
        "brostfile",
        "kycklinglårfilé",
        "kycklinglarfile",
        "kycklinglår",
    ),
    "nötfärs": ("nötfärs", "notfars"),
    "blandfärs": ("blandfärs", "blandfars"),
    "köttfärs": ("köttfärs", "kottfars"),
    "fläskkött": ("fläsk", "fläskkött", "flask", "flaskkott"),
    "falukorv": ("falukorv",),
    "korv": ("korv",),
    "fisk": ("fisk", "vit fisk", "vitfisk", "torsk", "sej", "kolja"),
    "tonfisk": ("tonfisk", "tuna"),
    "lax": ("lax", "laxfilé", "laxfile"),
    "ägg": ("ägg", "agg", "äggula", "aggula"),
    "bönor": ("bönor", "bonor", "vita bönor", "vita bonor"),
    "kidneybönor": ("kidneybönor", "kidneybonor"),
    "svarta bönor": ("svarta bönor", "svarta bonor"),
    "kokta linser": (
        "kokta linser",
        "färdigkokta linser",
        "fardigkokta linser",
        "linser på burk",
        "linser pa burk",
        "cooked lentils",
        "canned lentils",
    ),
    "torra linser": (
        "torra linser",
        "torkade linser",
        "okokta linser",
        "dry lentils",
        "dried lentils",
    ),
    "linser": ("lins", "linser", "röda linser", "roda linser"),
    "kikärtor": ("kikärta", "kikärtor", "kikärter", "kikarta", "kikartor"),
    "pasta": ("pasta", "spaghetti", "spagetti", "makaroner", "idealmakaroner", "penne"),
    "ris": ("ris", "matris", "basmatiris", "jasminris"),
    "potatis": ("potatis", "potatisar"),
    "couscous": ("couscous",),
    "nudlar": ("nudel", "nudlar", "äggnudlar", "aggnudlar"),
    "gul lök": ("gul lök", "gul lok", "matlök", "matlok", "lök", "lok"),
    "rödlök": ("rödlök", "rodlok", "röd lök", "rod lok", "lök röd", "lok rod"),
    "morot": ("morot", "morötter", "morotter"),
    "tomat": ("tomat", "tomater", "färska tomater", "farska tomater"),
    "paprika": ("paprika", "paprikor"),
    "broccoli": ("broccoli",),
    "purjolök": ("purjolök", "purjolok"),
    "ärtor": ("gröna ärtor", "grön ärta", "ärtor", "ärter"),
    "selleri": ("selleri", "bladselleri", "blekselleri", "stjälkselleri"),
    "vitkål": ("vitkål", "vitkal", "kål", "kal"),
    "frysta grönsaker": (
        "frysta grönsaker",
        "frysta gronsaker",
        "grönsaksblandning",
        "gronsaksblandning",
        "wokgrönsaker",
        "wokgronsaker",
        "wok mix",
        "wokmix",
    ),
    "mjölk": ("mjölk", "mjolk", "standardmjölk", "standardmjolk"),
    # Owner decision 2026-12-19: a written vispgrädde is grädde whose own
    # recipe row requires whipping cream (PersonalPlanner._library_whole_identity).
    "grädde": ("grädde", "gradde", "matlagningsgrädde", "matlagningsgradde", "vispgrädde", "vispgradde"),
    "crème fraiche": (
        "crème fraiche",
        "creme fraiche",
        "crème fraîche",
        "lätt crème fraiche",
        "latt creme fraiche",
    ),
    "ost": ("ost", "riven ost", "hårdost", "hardost"),
    "smör": ("smör", "smor"),
    "krossade tomater": (
        "krossade tomater",
        "tomatkross",
        "krossad tomat",
    ),
    "kokosmjölk": ("kokosmjölk", "kokosmjolk"),
    "tortillas": ("tortilla", "tortillas", "tortillabröd", "tortillabrod"),
    "vitlök": ("vitlök", "vitlok", "vitlöksklyfta", "vitloksklyfta"),
    "majs": ("majs", "majskorn", "sockermajs"),
    "oliver": ("oliv", "oliver", "olive", "olives"),
    # A stock of a named kind is its own ingredient (2026-12-05): chicken stock
    # is not beef or fish stock. Only a recipe that says plain "buljong" may
    # take any stock. See _PRECISE_NAMES for the named kinds.
    "buljong": ("buljong",),
    "tomatpuré": ("tomatpuré", "tomatpure"),
}


# Shelf spellings used only to find products. Unlike an alias they never rename
# an ingredient, so "kokta rödbetor" in a person's recipe stays cooked beetroot.
SEARCH_SPELLINGS = {"rödbeta": ("rödbetor",), "fetaost": ("feta",),
                    # The fresh fruit is squeezed (owner decision 2026-12-13).
                    "limejuice": ("lime",), "citronjuice": ("citron",)}


def _search_text(value: str) -> str:
    """Return a comparison form without accents or punctuation."""

    # Pure Unicode/text operation, independent of products, prices, policy and
    # user state. Exact input keys; bounded entry count AND retained string size.
    if len(value) <= 4096:
        return _cached_search_text(value)
    return _uncached_search_text(value)


@pure_memo(65536)  # above a municipality's distinct product names
def _cached_search_text(value: str) -> str:
    return _uncached_search_text(value)


def _uncached_search_text(value: str) -> str:

    decomposed = unicodedata.normalize("NFKD", value.casefold())
    unaccented = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", unaccented).strip()


_ALIAS_TO_CANONICAL: dict[str, str] = {
    _search_text(alias): canonical
    for canonical, aliases in CANONICAL_ALIASES.items()
    for alias in (canonical, *aliases)
}
_SORTED_ALIASES = sorted(_ALIAS_TO_CANONICAL, key=lambda value: (-len(value), value))

# Exact authored forms must be resolved before generic substring aliases.
# A yolk is not a whole shell egg; green lentils are not red split lentils.
# This adds no product, quantity conversion or culinary substitution.
_PRECISE_NAMES = {
    _search_text(name): name for name in (
        "gröna linser", "svarta linser", "gula ärtor", "klibbigt ris",
        "rimmat fläsk", "rökt lax", "varmrökt lax", "äggula", "kokta ägg",
        "kondenserad mjölk", "puffat ris",
        "bruna bönor", "evaporerad mjölk", "svartögda bönor", "färska majskorn",
        "grönsaksbuljong", "hel kyckling",
    )
}
_PRECISE_NAMES.update({"farsk koriander": "koriander", "radisor": "rädisa"})
# Named stocks keep their kind; "kyckling buljong" would otherwise reach the
# generic "buljong" through its last word (owner decision 2026-12-05).
_PRECISE_NAMES.update({
    _search_text(spelling): name
    for name, spellings in {
        "kycklingbuljong": ("kycklingbuljong", "kyckling buljong", "chicken broth", "chicken stock"),
        "hönsbuljong": ("hönsbuljong", "höns buljong"),
        "grönsaksbuljong": ("grönsaksbuljong", "grönsaks buljong", "grönsak buljong", "vegetable broth",
                            "vegetable stock"),
        "köttbuljong": ("köttbuljong", "kött buljong", "beef broth", "beef stock"),
        "oxbuljong": ("oxbuljong", "ox buljong"),
        "kalvbuljong": ("kalvbuljong", "kalv buljong"),
        "fiskbuljong": ("fiskbuljong", "fisk buljong", "fish stock"),
        "svampbuljong": ("svampbuljong", "svamp buljong"),
    }.items()
    for spelling in spellings
})
# A processed or prepared form is another food than the plain one: passerade
# or soltorkade tomater are not fresh tomat, gravad lax is not raw lax, rostad
# lök is not gul lök. A name with such a word does not reach a plain name
# through one of its words; an alias that itself names the form still applies.
# (Owner decision 2026-12-05; accents are already removed by _search_text.)
_PROCESSED_WORDS = re.compile(
    r"\b(?:passerade?|soltorkade?|torkade?|torkat|rostade?|rostat|rokta?|kallrokta?|varmrokta?|gravade?|"
    r"inlagda?|inlagt|marinerade?|grillade?|stekta?|smorstekta?|friterade?|panerade?|konserverade?|"
    r"picklade?|syltade?|rimmade?|rimmat|lattsaltade?|halstrade?)\b")
# Smako's own form of these is dried (library form "dry"): "torkad timjan" is
# timjan, "torkade kikärtor" kikärtor.
_DRIED = {"torkad", "torkade", "torkat"}
_DRY_IN_SMAKO = frozenset({
    "timjan", "oregano", "rosmarin", "mejram", "salvia", "lagerblad", "chiliflakes", "enbär", "kikärtor",
    "linser", "gröna linser", "bruna bönor", "gula ärtor", "kokosflingor", "nudlar", "pasta", "ris",
    "svartpeppar", "kryddpeppar",
})
# Whole names that would otherwise reach another food or another form.
# Smako's "fisk" is white fish of any kind (sej, torsk, kolja); a person who
# writes the kind means that kind. Cod is sold as fillet (reviewed
# "torskfilé"); sej and kolja keep their names, so the person picks the
# product. Green beans are Smako's haricots verts, not cooked white beans, and
# canned whole tomatoes are not fresh tomatoes.
_PRECISE_NAMES.update({
    _search_text(spelling): name
    for name, spellings in {
        "torskfilé": ("torsk", "torskfilé", "torskfiléer"),
        "sej": ("sej",),
        "sejfilé": ("sejfilé", "sejfiléer"),
        "kolja": ("kolja",),
        "haricots verts": ("gröna bönor", "haricots verts"),
        "hela tomater": ("hela tomater", "hela skalade tomater", "skalade tomater", "tomater på burk",
                         "konserverade tomater"),
    }.items()
    for spelling in spellings
})


def _presented_canonical_from_query(query: str) -> str:
    """Resolve one authoritative recipe alias into the matcher vocabulary."""

    cleaned = _search_text(query)
    return _ALIAS_TO_CANONICAL.get(cleaned) or re.sub(r"\s+", " ", query.casefold().strip())


# The collector owns the recipe-relevant product identity vocabulary, while
# the meal backend has a backwards-compatible Swedish matcher vocabulary.
# Keep the boundary explicit and derive it from the one authoritative recipe
# set instead of maintaining a second query dictionary in this service.
RECIPE_CANONICAL_TO_MATCHER_CANONICAL: dict[str, str] = {
    ingredient.canonical: _presented_canonical_from_query(ingredient.queries[0])
    for ingredient in RECIPE_RELEVANT_INGREDIENTS
}
_RECIPE_ID_TO_MATCHER_CANONICAL = {
    _search_text(source): matcher
    for source, matcher in RECIPE_CANONICAL_TO_MATCHER_CANONICAL.items()
}

_recipe_sources_by_exact_term: dict[str, list[str]] = {}
_recipe_ingredient_by_canonical = {
    ingredient.canonical: ingredient for ingredient in RECIPE_RELEVANT_INGREDIENTS
}
for _ingredient in RECIPE_RELEVANT_INGREDIENTS:
    for _term in (_ingredient.canonical, *_ingredient.queries):
        sources = _recipe_sources_by_exact_term.setdefault(_search_text(_term), [])
        if _ingredient.canonical not in sources:
            sources.append(_ingredient.canonical)
_RECIPE_SOURCES_BY_EXACT_TERM = {
    term: tuple(sources) for term, sources in _recipe_sources_by_exact_term.items()
}
_UNAMBIGUOUS_RECIPE_SOURCE_BY_EXACT_TERM = {
    term: sources[0] for term, sources in _RECIPE_SOURCES_BY_EXACT_TERM.items() if len(sources) == 1
}
_MAX_LITERAL_RECIPE_ALIASES = 6


def recipe_source_canonical_foods(name: str) -> tuple[str, ...]:
    """Return every structured recipe identity addressed by an exact term.

    Some deliberately shared discovery terms, currently ``röda linser``,
    address both a generic and a more specific collector identity. Returning
    that small authoritative set lets snapshot-backed providers query exact
    indexes without guessing one identity or using fuzzy text matching.
    """

    if not isinstance(name, str) or not name.strip():
        return ()
    return _RECIPE_SOURCES_BY_EXACT_TERM.get(_search_text(name), ())


def recipe_source_query_aliases(name: str) -> tuple[str, ...]:
    """Return a bounded set of exact public aliases for legacy snapshots.

    For one unambiguous recipe identity all of its curated aliases are safe.
    When a term addresses multiple identities, retain only aliases containing
    the same tokens (including reversed word order). This prevents a request
    for red lentils from broadening into the distinct ``gröna linser`` alias.
    """

    sources = recipe_source_canonical_foods(name)
    if not sources:
        return ()
    requested_tokens = sorted(_search_text(name).split())
    aliases: list[str] = []
    seen_aliases: set[str] = set()
    for source in sources:
        ingredient = _recipe_ingredient_by_canonical[source]
        for alias in ingredient.queries:
            normalized_alias = _search_text(alias)
            if len(sources) > 1 and sorted(normalized_alias.split()) != requested_tokens:
                continue
            if normalized_alias not in seen_aliases:
                aliases.append(alias)
                seen_aliases.add(normalized_alias)
    return tuple(aliases[:_MAX_LITERAL_RECIPE_ALIASES])


def recipe_source_canonical_food(name: str) -> str | None:
    """Return an exact recipe product identity for a canonical ID/query alias.

    Ambiguous aliases intentionally return ``None``.  Callers may use this to
    address a structured ``canonical_food`` index, but never as fuzzy product
    identity or as a replacement for the semantic matcher.
    """

    if not isinstance(name, str) or not name.strip():
        return None
    return _UNAMBIGUOUS_RECIPE_SOURCE_BY_EXACT_TERM.get(_search_text(name))


def canonicalize_ingredient_name(name: str) -> str:
    """Map a Swedish ingredient expression to a conservative canonical name."""

    if not isinstance(name, str) or not name.strip():
        raise ValueError("Ingredient name must be a non-empty string")

    return _canonicalize_name(name) if len(name) <= 4096 else _canonicalize_name.__wrapped__(name)


# The kinds a person may name that are, for diet and exclusion checks, part of
# a wider food: cod is fish whatever Smako buys for it.
_DIET_FAMILY = {"torskfilé": "fisk", "sej": "fisk", "sejfilé": "fisk", "kolja": "fisk"}


def diet_ingredient_names(name: str) -> frozenset[str]:
    """Every name a diet or "Ät inte" check must test for this ingredient.

    Wider than ``canonicalize_ingredient_name`` on purpose (fails closed):
    "grillad kyckling" is bought as grilled chicken but is still chicken for a
    vegetarian, and "torsk" is still fish for someone who avoids fish. Never
    used to choose products.
    """

    canonical = canonicalize_ingredient_name(name)
    names = {canonical}
    if canonical in _DIET_FAMILY:
        names.add(_DIET_FAMILY[canonical])
    padded = f" {_search_text(name)} "
    for alias in _SORTED_ALIASES:
        if f" {alias} " in padded:
            names.add(_ALIAS_TO_CANONICAL[alias])
            break
    return frozenset(names)


@pure_memo(4096)
def _canonicalize_name(name: str) -> str:
    # The alias tables are constructed once at module import from versioned
    # source. No prices, product facts or private request state enter this pure
    # text operation. A new runtime imports its own tables and empty cache.
    cleaned = _search_text(name)
    if cleaned in _PRECISE_NAMES:
        return _PRECISE_NAMES[cleaned]
    recipe_canonical = _RECIPE_ID_TO_MATCHER_CANONICAL.get(cleaned)
    if recipe_canonical:
        return recipe_canonical
    direct = _ALIAS_TO_CANONICAL.get(cleaned)
    if direct:
        return direct

    padded = f" {cleaned} "
    for alias in _SORTED_ALIASES:
        if f" {alias} " in padded:
            canonical = _ALIAS_TO_CANONICAL[alias]
            if any(word not in alias.split() and not (word in _DRIED and canonical in _DRY_IN_SMAKO)
                   for word in _PROCESSED_WORDS.findall(cleaned)):
                # "passerade tomater", "gravad lax", "grillad kyckling": a
                # processed form is another food than the plain one.
                break
            return canonical

    # Unknown ingredients are still stable and matchable.  Keep Swedish
    # letters in the presented canonical name while normalising whitespace.
    return re.sub(r"\s+", " ", name.casefold().strip())


_UNIT_CONVERSIONS: dict[str, tuple[str, Decimal]] = {
    "g": ("g", Decimal(1)),
    "gram": ("g", Decimal(1)),
    "kg": ("g", Decimal(1000)),
    "kilogram": ("g", Decimal(1000)),
    "ml": ("ml", Decimal(1)),
    "milliliter": ("ml", Decimal(1)),
    "l": ("ml", Decimal(1000)),
    "liter": ("ml", Decimal(1000)),
    "dl": ("ml", Decimal(100)),
    "deciliter": ("ml", Decimal(100)),
    "cl": ("ml", Decimal(10)),
    "centiliter": ("ml", Decimal(10)),
    "msk": ("ml", Decimal(15)),
    "matsked": ("ml", Decimal(15)),
    "tsk": ("ml", Decimal(5)),
    "tesked": ("ml", Decimal(5)),
    "krm": ("ml", Decimal(1)),
    "kryddmatt": ("ml", Decimal(1)),
    "st": ("st", Decimal(1)),
    "stuck": ("st", Decimal(1)),
    "styck": ("st", Decimal(1)),
    "pcs": ("st", Decimal(1)),
    "pc": ("st", Decimal(1)),
}


def normalize_quantity(quantity: float, unit: str) -> tuple[float, str]:
    """Convert a quantity to grams, millilitres or pieces.

    Decimal is used for the multiplication so common decimal recipe amounts do
    not gain binary floating point noise.
    """

    if not isinstance(unit, str):
        raise TypeError("Unit must be a string")
    try:
        numeric = Decimal(str(quantity))
    except Exception as exc:  # Decimal raises several input-specific errors
        raise ValueError("Quantity must be numeric") from exc
    if not numeric.is_finite() or numeric <= 0:
        raise ValueError("Quantity must be a finite number greater than zero")

    unit_key = _search_text(unit.rstrip("."))
    conversion = _UNIT_CONVERSIONS.get(unit_key)
    if conversion is None:
        raise ValueError(f"Unsupported ingredient unit: {unit}")
    base_unit, factor = conversion
    converted = numeric * factor
    return float(converted), base_unit


class IngredientNormalizer:
    """Aggregate ingredients across recipes without making price assumptions."""

    @staticmethod
    def normalize_quantity(quantity: float, unit: str) -> tuple[float, str]:
        return normalize_quantity(quantity, unit)

    @staticmethod
    def canonicalize_name(name: str) -> str:
        return canonicalize_ingredient_name(name)

    def normalize_and_aggregate(self, recipes: Iterable[Recipe]) -> list[NormalizedIngredient]:
        # The base unit is part of the key.  Converting pieces to grams would
        # require an invented average weight, so dimensionally different recipe
        # declarations are deliberately kept separate.
        aggregated: OrderedDict[tuple[str, str], dict[str, object]] = OrderedDict()
        for recipe in recipes:
            for ingredient in recipe.ingredients:
                canonical = canonicalize_ingredient_name(
                    ingredient.canonical_name or ingredient.name
                )
                quantity, base_unit = normalize_quantity(ingredient.quantity, ingredient.unit)
                key = (canonical, base_unit)
                if key not in aggregated:
                    aggregated[key] = {
                        "canonical_name": canonical,
                        "required_quantity": Decimal(0),
                        "unit": base_unit,
                        "display_name": ingredient.name,
                        "source_recipes": [],
                    }
                row = aggregated[key]
                row["required_quantity"] = row["required_quantity"] + Decimal(str(quantity))
                sources = row["source_recipes"]
                if recipe.name not in sources:
                    sources.append(recipe.name)

        return [
            NormalizedIngredient(
                canonical_name=str(row["canonical_name"]),
                required_quantity=float(row["required_quantity"]),
                unit=str(row["unit"]),
                display_name=str(row["display_name"]),
                source_recipes=list(row["source_recipes"]),
            )
            for row in aggregated.values()
        ]


def normalize_and_aggregate(recipes: Iterable[Recipe]) -> list[NormalizedIngredient]:
    """Functional wrapper useful from small scripts and tests."""

    return IngredientNormalizer().normalize_and_aggregate(recipes)


__all__ = [
    "CANONICAL_ALIASES",
    "IngredientNormalizer",
    "canonicalize_ingredient_name",
    "diet_ingredient_names",
    "normalize_and_aggregate",
    "normalize_quantity",
    "recipe_source_canonical_food",
    "recipe_source_canonical_foods",
    "recipe_source_query_aliases",
]
