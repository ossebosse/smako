"""Additional authored culinary constraints; never evidence of price or nutrition.

All ordinary product matching, amount, source and allergy gates still apply.
Unknown pack requirements fail closed. No recipe quantities are changed here.
"""
import re

PACK_KEYS = frozenset(["chicken_thigh", "chicken_breast", "cod", "salmon", "pork_mince", "tofu", "white_beans", "black_beans", "chickpeas", "tuna", "red_lentils", "rice", "pasta", "small_pasta", "couscous", "rice_noodles", "egg_noodles", "pita", "tortilla", "gnocchi", "flour", "potato", "carrot", "cabbage", "onion", "red_onion", "garlic", "ginger", "cucumber", "tomato", "pepper", "mushroom", "spinach", "peas", "corn", "broccoli", "cauliflower", "apple", "crushed_tomato", "tomato_paste", "olives", "yogurt", "creme_fraiche", "feta", "cottage_cheese", "hard_cheese", "milk", "egg", "coconut_milk", "lemon_juice", "lime_juice", "oil", "soy_sauce", "mustard", "peanut_butter", "peanuts", "sugar", "oregano", "basil", "dill", "parsley", "cumin", "paprika_powder", "smoked_paprika", "turmeric", "coriander_seed", "chili", "salt", "black_pepper"])

# Reviewed whole culinary identities; names are compared after the shared
# accent/whitespace normalization, never as a substring of a composite food.
# Raw produce remains pending edible-yield evidence in the intake review.
INTAKE_IDENTITIES = {
    # Owner request 2026-12-11: the chains' own butter names carry the fat
    # share, "stav" and the dairy ("Smör Normalsaltat 80%", "Smörstav
    # normalsaltat 82% från Arla"); only Smör Normalsaltat/Extra Saltat
    # matched, so Willys and Hemköp had no butter at all.
    "smör": ("as_sold", r"(?:svenskt )?smor(?:stav)?(?: normalsaltat| osaltat| extrasaltat| extra saltat| saltat| svenskt| 8[0-2]| fran arla| arla| garant| ica| coop| x?tra)*", "butter"),
    "timjan": ("dry", r"timjan", "herb"),
    "rosmarin": ("dry", r"rosmarin", "herb"),
    "majsstärkelse": ("dry", r"(?:majsstarkelse|maizena majsstarkelse)", "starch"),
    "kikärtsmjöl": ("dry", r"kikartsmjol", "flour"),
    "bakpulver": ("dry", r"bakpulver", "raising_agent"),
    "kokosflingor": ("dry", r"(?:kokosflingor|riven kokos|kokos riven)", "coconut"),
    "valnötter": ("as_sold", r"valnotter(?: naturell| naturella| skalade| karnor)*", "nuts"),
    "mandel": ("as_sold", r"(?:sotmandel|mandel)(?: sot| naturell| naturella| hel| hela| skalad| skalade)*", "nuts"),
    "pumpakärnor": ("as_sold", r"pumpakarnor(?: naturell| naturella| skalade)*", "seed"),
    "solroskärnor": ("as_sold", r"solroskarnor(?: naturell| naturella| skalade)*", "seed"),
    # Risenta's flour is "Rismjöl" at Coop and ICA and "Rismjöl Glutenfritt" at
    # Willys and Hemköp (2026-12-30). Rice has no gluten; it is the same bag.
    "rismjöl": ("dry", r"rismjol(?: glutenfritt)?", "flour"),
}
INTAKE_PACK_KEYS = {
    "intake_butter": "smör", "intake_thyme": "timjan", "intake_rosemary": "rosmarin",
    "intake_corn_starch": "majsstärkelse", "intake_chickpea_flour": "kikärtsmjöl",
    "intake_baking_powder": "bakpulver", "intake_coconut": "kokosflingor",
    "intake_walnuts": "valnötter", "intake_almonds": "mandel",
    "intake_pumpkin_kernels": "pumpakärnor", "intake_sunflower_kernels": "solroskärnor",
    "intake_rice_flour": "rismjöl",
}
PACK_KEYS = PACK_KEYS | INTAKE_PACK_KEYS.keys()
from app.services.intake_product_links import entries as intake_product_entries

PACK_KEYS = PACK_KEYS | intake_product_entries().keys()
PACK_KEYS = PACK_KEYS | {"beef_quick_cut", "beef_braising_cut", "lamb_quick_cut", "lamb_braising_cut"}
BEEF_SPECIFIC_CUTS = {
    "beef_inner_round_cut": r"innanlar",
    "beef_whole_tenderloin_cut": r"oxfile",
    "beef_roasting_cut": r"rostbiff|fransyska|notrulle",
    "beef_lean_strips_cut": r"innanlar|ytterlar|rostbiff|fransyska|flankstek",
}
PACK_KEYS = PACK_KEYS | BEEF_SPECIFIC_CUTS.keys() | {"rye_bread", "spaghetti", "stewing_macaroni"}


def intake_whole_identity(canonical, form, label, composition):
    from app.services.ingredient_normalizer import _search_text

    entry = INTAKE_IDENTITIES.get(canonical)
    if not entry or form != entry[0]:
        return False
    descriptors = r"(?:eko|ekologisk|ekologiskt|ekologiska|krav|burk|pase|torkad|torkade|blad|naturell|naturella)"
    if not re.fullmatch(rf"(?:{descriptors} )*{entry[1]}(?: {descriptors})*", _search_text(label)):
        return False
    declared = re.split(r"kan innehålla|may contain", composition)[0]
    if canonical == "smör":
        return not re.search(r"margarin|rapsolja|vegetabilisk|krydd|vitlök", declared)
    if canonical == "bakpulver":
        return True  # A raising-agent mixture is intrinsic to baking powder.
    return not re.search(r"\b(?:salt|socker|olja|smör|vitlök|lök|sirap|honung)\b", declared)


def declared_fat_g(fact):
    """Declared fat per 100 g as sold, or None when it cannot be trusted.

    Owner decision 2026-10-17: a nutrition-only conflict does not stop a
    product's identity, but its nutrition values are never used, including as a
    product-class fallback (thick yoghurt, cottage cheese, crème fraîche).
    """
    if not fact or fact.nutrition_unit != "g" or fact.nutrition_preparation != "as_sold":
        return None
    if any(c in {"nutrition_basis", "supplier_nutrition_conflict"} or c.startswith("nutrition.")
           for c in fact.conflicts):
        return None
    return fact.nutrition.get("fat_g")


_ROASTING_OIL = re.compile(r"(?:solros|raps|jordnöts|shea|kokos|palm)?\s*-?\s*/?\s*(?:solros|raps|jordnöts|shea|kokos|palm)?olj[ae]")


def _oil_roasted_peanuts(composition):
    """Unsalted peanuts declared as nothing but peanuts and roasting oil.

    "Jordnötter osaltade" at ICA and Willys declare "JORDNÖTTER (96%),
    solrosolja, shea-/kokosolja": peanuts are not sold raw in oil, so the oil is
    the roasting fat. Any other ingredient (salt, starch, spice) is another food.
    """
    declared = composition.split("kan innehålla")[0]
    parts = [p.strip(" .") for p in re.split(r",|\boch\b", declared) if p.strip(" .")]
    if not parts or not re.fullmatch(r"(?:ingredienser:?\s*)?jordnötter(?:\s*\(?\d+(?:[,.]\d+)?\s*%\)?)?", parts[0]):
        return False
    return len(parts) > 1 and all(_ROASTING_OIL.fullmatch(p) for p in parts[1:])


# Owner request 2027-01-01: Willys and Hemköp print no declaration for their
# tortillas. Santa Maria's and Garant's "Tortilla Original" are wheat-flour
# breads (72 % wheat flour on the same Santa Maria article at Coop; Garant's own
# declaration begins with wheat flour). Other brands need their declaration: City
# Gross sells a gluten-free bread as plain "Tortilla Medium" (Old El Paso, 216 g).
_WHEAT_TORTILLA_BRANDS = {"santa maria", "garant"}
_WHEAT_TORTILLA_LABEL = re.compile(r"tortilla original(?: (?:small|medium|large|s|m|l))?(?: \d+-?p(?:ack)?)?")


def _undeclared_wheat_tortilla(product, composition):
    """A missing declaration still proves nothing about allergens."""
    return (not composition.strip()
            and " ".join((getattr(product, "brand", None) or "").casefold().split()) in _WHEAT_TORTILLA_BRANDS
            and bool(_WHEAT_TORTILLA_LABEL.fullmatch(" ".join(product.name.casefold().split()))))


def compatible(keys, product, fact):
    from app.services.complete_recipes import _supplier_classification
    if not set(keys) <= PACK_KEYS:
        return False
    text = product.name.casefold()
    composition = " ".join(fact.ingredients).casefold() if fact else ""
    rules = {
        "chicken_thigh": r"kyckling\s*lårfilé", "chicken_breast": r"kyckling\s*(?:bröst)?filé|kycklingbröst",
        "cod": r"torsk(?:filé|rygg)?", "pork_mince": r"fläskfärs", "small_pasta": r"risoni|kritharaki|orzo",
        "pasta": r"penne|fusilli|makaroner|rigatoni|farfalle|orecchiette",
        "spaghetti": r"\b(?:spaghetti|spagetti)\b",
        "stewing_macaroni": r"\bgammaldags idealmakaroner\b|\bidealmakaroner gammaldags\b",
        "rice_noodles": r"risnudlar", "egg_noodles": r"äggnudlar", "pita": r"pitabröd",
        "tortilla": r"vete", "gnocchi": r"gnocchi", "peanuts": r"jordnötter",
    }
    for key in keys:
        # The whole marketed class is rye bread, not generic bread/pita.
        # A missing formula gives no allergen/nutrient or rye-share proof;
        # an actual formula must not contradict the named rye identity.
        if key == "rye_bread" and (not re.search(r"\brågbröd\b", text)
                or re.search(r"pita|wrap|tortilla|fylld|smörgås", text)
                or (composition and not re.search(r"\b(?:råg|rågmjöl|fullkornsråg|rågfullkorn|fullkornsrågmjöl)\b", composition))):
            return False
        if key in BEEF_SPECIFIC_CUTS:
            from app.services.ingredient_normalizer import _search_text

            if not re.search(BEEF_SPECIFIC_CUTS[key], _search_text(text)):
                return False
        if key in {"beef_quick_cut", "beef_braising_cut", "lamb_quick_cut", "lamb_braising_cut"}:
            from app.services.ingredient_normalizer import _search_text

            label = _search_text(text)
            pattern = {"beef_quick_cut": r"ryggbiff|entrecote|flankstek",
                       "beef_braising_cut": r"hogrev benfri",
                       "lamb_quick_cut": r"lammytterfile|lammrostbiff benfri",
                       "lamb_braising_cut": r"lammstek benfri"}[key]
            if not re.search(pattern, label):
                return False
        if key.startswith("intake_all_"):
            from app.services.intake_product_links import compatible as exact_intake_compatible

            if not exact_intake_compatible(key, product, fact):
                return False
        if key in INTAKE_PACK_KEYS:
            canonical = INTAKE_PACK_KEYS[key]
            if not intake_whole_identity(canonical, INTAKE_IDENTITIES[canonical][0], text, composition):
                return False
        if (key in rules and not re.search(rules[key], text + (" " + composition if key == "tortilla" else ""))
                and not (key == "tortilla" and _undeclared_wheat_tortilla(product, composition))):
            return False
        if key == "chicken_breast" and re.search(r"lår|inner", text):
            return False
        if key == "tuna" and ("vatten" not in text + composition or re.search(r"olja|tomat|chili", text + composition)):
            return False
        if key == "couscous" and re.search(r"pärl|israel", text):
            return False
        if key == "basil" and re.search(r"fryst|djupfryst", text + " " + (product.category or "")):
            return False
        if key == "mustard" and re.search(r"grov|skånsk|kornig", text):
            return False
        if key == "chili" and not re.search(r"\b(?:mild|medium|medel)\b", text + " " + composition):
            # Authored mild/medium flakes are not arbitrary hot chili. A name
            # synonym alone supplies neither heat nor a substitute quantity.
            return False
        if (key == "paprika_powder" and not re.search(r"\b(?:mild|milt|söt|sweet)\b", text + " " + composition)
                and not _supplier_classification(product, fact, "mild_spice")):
            return False
        if key == "black_pepper" and not re.search(r"\b(?:malen|finmalen|grovmalen|mellanmalen|mald|ground)\b", text + " " + composition):
            return False
        if key == "spinach" and not re.search(r"\b(?:hackad|finhackad|hackat|chopped)\b", text + " " + composition):
            return False
        if key == "peanuts" and ("osaltade" not in text or re.search(r"\bsalt\b", composition)
                                 or ("rostade" not in text + composition and not _oil_roasted_peanuts(composition))):
            return False
        if key == "gnocchi" and ("potatis" not in composition or re.search(r"fylld|spenat|ost|pesto|sås", text)):
            return False
        if key in {"cottage_cheese", "creme_fraiche"}:
            match = re.search(r"(\d+(?:[,.]\d+)?)\s*%", text)
            fat = float(match[1].replace(",", ".")) if match else (
                declared_fat_g(fact))
            low, high = (1, 4) if key == "cottage_cheese" else (12, 34)
            if fat is None or not low <= fat <= high:
                return False
    return True


def additional_whole_identity(canonical, form, label, composition):
    """Exact plain identities absent from the earlier complete-dinner library.

    The caller has stripped only the published brand and package amount. A
    culinary label alone never supplies a missing declaration or mass basis.
    """
    if canonical in INTAKE_IDENTITIES:
        return intake_whole_identity(canonical, form, label, composition)
    patterns = {
        "svartpeppar": ("dry", r"(?:malen )?svartpeppar(?: malen| finmalen| grovmalen| mellanmalen| burk| påse)*"),
        # Swedish shelves label the same single spice "Rökt Paprika",
        # "Paprika Rökt" or "Paprika Smoked"; the composition check below
        # still rejects salt/sugar/onion blends.
        "rökt paprikapulver": ("dry", r"(?:rökt paprikapulver|paprikapulver rökt|rökt paprika|paprika rökt|paprika smoked|smoked paprika)(?: pulver| milt| mild| söt| burk| eko| ekologisk)*"),
        "malen koriander": ("dry", r"(?:malen koriander|koriander malen)(?: burk)*"),
        "chiliflakes": ("dry", r"(?:chiliflakes|chili flakes|chiliflingor)(?: mild| medium| medel| burk| påse| eko)*"),
        "strösocker": ("dry", r"strösocker(?: ekologiskt| eko)*"),
        "äpple": ("raw_edible", r"(?:äpple|äpplen)(?: röda| gröna| svenska| ekologiska| klass [12])*"),
        "jordnötter": ("as_sold", r"(?:rostade )?jordnötter(?: rostade| osaltade)*"),
        "tonfisk": ("cooked_drained", r"tonfisk(?: i vatten| vatten| bitar| skipjack)*"),
        "gnocchi": ("as_sold", r"(?:potatisgnocchi|gnocchi)(?: di patate| potatis| naturell| original| classic| färsk pasta)*"),
    }
    entry = patterns.get(canonical)
    if entry is None or form != entry[0] or not re.fullmatch(entry[1], label):
        return False
    return not (canonical in {"svartpeppar", "rökt paprikapulver", "malen koriander", "chiliflakes"} and re.search(r"\b(?:salt|socker|lök|vitlök|senap|selleri|olja)\b", composition.split("kan innehålla")[0]))
