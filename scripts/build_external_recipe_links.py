"""Build backend/app/data/store_map/external-recipe-links.json from public recipe sitemaps.

Only the recipe's address and the name its address spells out are kept: no
ingredients, no text and no pictures. Run by hand with files already saved:

    python -X utf8 scripts/build_external_recipe_links.py --sitemaps DIR [--words FILE ...]

``--words`` are text files with correctly spelled Swedish words (for example
product names) that help turn "flaskfile" back into "fläskfilé". A name with a
word that cannot be restored with certainty is left out rather than guessed.

    python -X utf8 scripts/build_external_recipe_links.py --add FACTS --sites Felix Abba --read-on DATE

puts the recipes of new sites in the list as it stands, with the names their pages
give (FACTS is the file read_external_recipes.py --addresses writes). Nothing that is
in the list is taken out.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

SITES = {"www.arla.se": "Arla", "www.tasteline.com": "Tasteline", "www.recepten.se": "Recepten.se", "www.zeta.nu": "Zeta"}
PER_INGREDIENT = 60
ADDED_PER_SITE = 15
WORDS = ["i", "på", "med", "och", "av", "till", "för", "från", "från", "utan", "eller", "en", "ett", "den", "det", "de", "som", "à", "la", "al", "alla", "in", "vår", "min", "mitt", "din", "ditt", "sin", "vårt", "fem", "tre", "två", "fyra", "sex", "sju", "åtta", "tio", "på", "över", "under", "bakad", "bakade", "bakat", "stekt", "stekta", "kokt", "kokta", "grillad", "grillade", "grillat", "ugnsbakad", "ugnsbakade", "ugnsstekt", "ugnsstekta", "ugnsrostad", "ugnsrostade", "rostad", "rostade", "rostat", "fylld", "fyllda", "fyllt", "krämig", "krämiga", "krämigt", "enkel", "enkla", "enkelt", "snabb", "snabba", "snabbt", "god", "goda", "gott", "klassisk", "klassiska", "klassiskt", "lätt", "lätta", "kryddig", "kryddiga", "kryddigt", "kall", "kalla", "kallt", "varm", "varma", "varmt", "färsk", "färska", "färskt", "het", "heta", "hett", "mild", "syrlig", "syrliga", "söt", "söta", "sött", "helstekt", "helstekta", "halstrad", "halstrade", "panerad", "panerade", "gratinerad", "gratinerade", "marinerad", "marinerade", "inbakad", "gryta", "gratäng", "soppa", "sallad", "paj", "paté", "lasagne", "wok", "biff", "biffar", "bullar", "järpar", "kaka", "tårta", "limpa", "bröd", "bröder", "röra", "sås", "sylt", "dressing", "pesto", "risotto", "pasta", "pizza", "burgare", "hamburgare", "tacos", "taco", "burrito", "quesadilla", "omelett", "pannkakor", "våfflor", "gröt", "smoothie", "stuvning", "stuvad", "stuvade", "pytt", "panna", "låda", "spett", "sufflé", "fräs", "fräst", "fräst", "mos", "puré", "klyftor", "kräm", "mousse", "tapas", "mormors", "farmors", "svärmors", "gammaldags", "festlig", "festliga", "vegetarisk", "vegetariska", "vegetariskt", "vegansk", "veganska", "nyttig", "nyttiga", "sommar", "höst", "vinter", "vår", "jul", "påsk", "midsommar", "vardag", "fredag", "söndag", "barnens", "husets", "italiensk", "italienska", "italienskt", "grekisk", "grekiska", "grekiskt", "mexikansk", "mexikanska", "indisk", "indiska", "thailändsk", "thailändska", "asiatisk", "asiatiska", "asiatiskt", "fransk", "franska", "svensk", "svenska", "spansk", "spanska", "marockansk", "marockanska", "turkisk", "turkiska", "kinesisk", "kinesiska", "japansk", "japanska", "skånsk", "skånska"]

# Words in a recipe's name that mean the dish is made with the library ingredient.
TERMS = {
    "kyckling": ("kyckling", "kycklingfilé", "kycklinggryta", "kycklinglår"), "nötfärs": ("köttfärs", "nötfärs", "köttfärssås", "hamburgare"),
    "blandfärs": ("köttfärs", "blandfärs", "köttbullar", "köttfärslimpa"), "fläskfärs": ("fläskfärs", "köttfärs"),
    "lammfärs": ("lammfärs",), "kalvfärs": ("kalvfärs",), "fisk": ("fisk", "torsk", "sej", "fiskgryta"), "lax": ("lax", "laxfilé"),
    "rökt lax": ("rökt lax", "gravad lax"), "varmrökt lax": ("varmrökt lax",), "räkor": ("räkor", "räksallad"),
    "råa räkor": ("räkor", "scampi"), "råa skalade vannameiräkor": ("räkor", "scampi"), "tonfisk": ("tonfisk",),
    "fläskkött": ("fläskkött", "fläskfilé", "kotlett", "kotletter"), "fläskkarré": ("fläskkarré", "karré"),
    "rimmat fläsk": ("fläsk", "raggmunk"), "nötkött": ("nötkött", "kalops", "köttgryta"), "högrev": ("högrev", "kalops"),
    "nötstek": ("stek", "rostbiff"), "nötinnanlår": ("rostbiff", "innanlår"), "nötkött för snabbstekning": ("lövbiff", "biff"),
    "lammkött": ("lammgryta", "lammkött", "lamm"), "benfri lammstek": ("lammstek", "lamm"), "falukorv": ("falukorv", "korv stroganoff", "korvstroganoff"),
    "färsk chorizokorv": ("chorizo",), "färsk salsicciakorv": ("salsiccia",), "kokt skinka": ("skinka",), "lufttorkad skinka": ("lufttorkad skinka", "parmaskinka"),
    "blodpudding": ("blodpudding",), "kycklinglever": ("kycklinglever",), "ungnötslever": ("lever",), "matjessill": ("matjessill", "sill"),
    "ägg": ("ägg", "omelett", "äggröra"), "kokta ägg": ("ägg",), "potatis": ("potatis", "potatisgratäng"), "sötpotatis": ("sötpotatis",),
    "morot": ("morot", "morötter", "morotssoppa"), "gul lök": ("lök", "löksoppa"), "rödlök": ("rödlök",), "purjolök": ("purjolök",),
    "salladslök": ("salladslök",), "vitlök": ("vitlök",), "vitkål": ("vitkål", "kålpudding", "kåldolmar"), "grönkål": ("grönkål",), "surkål": ("surkål",),
    "blomkål": ("blomkål",), "broccoli": ("broccoli",), "spenat": ("spenat",), "champinjoner": ("champinjoner", "svamp"),
    "paprika": ("paprika",), "tomat": ("tomat", "tomater", "tomatsallad"), "krossade tomater": ("tomatsås", "tomatsoppa"), "gurka": ("gurka", "tzatziki"),
    "zucchini": ("zucchini",), "aubergine": ("aubergine", "auberginer"), "pumpa": ("pumpa",), "rödbeta": ("rödbeta", "rödbetor"), "selleri": ("selleri",),
    "rotselleri": ("rotselleri",), "palsternacka": ("palsternacka", "palsternackor"), "kålrot": ("kålrot", "rotmos"), "fänkål": ("fänkål",), "sparris": ("sparris",),
    "avokado": ("avokado", "guacamole"), "haricots verts": ("haricots verts",), "ärtor": ("ärtor", "ärtsoppa"), "majs": ("majs",), "sallad": ("sallad",),
    "bönor": ("bönor", "bönsallad"), "svarta bönor": ("svarta bönor",), "kidneybönor": ("kidneybönor", "chili con carne"), "kikärtor": ("kikärtor", "hummus", "falafel"),
    "linser": ("linser", "linssoppa"), "gröna linser": ("linser",), "tofu": ("tofu",), "halloumi": ("halloumi",), "fetaost": ("fetaost", "feta"),
    "mozzarella": ("mozzarella",), "ricotta": ("ricotta",), "ost": ("ostpaj", "ostgratinerad", "ostsås"), "getost": ("getost",), "ädelost": ("ädelost",), "parmesan": ("parmesan",),
    "pasta": ("pasta", "spaghetti", "pastasallad"), "lasagneplattor": ("lasagne",), "ris": ("ris", "risgrynsgröt"), "risottoris": ("risotto",), "nudlar": ("nudlar", "nudelwok"),
    "breda risnudlar": ("nudlar", "pad thai"), "bulgur": ("bulgur",), "couscous": ("couscous",), "matvete": ("matvete",), "havregryn": ("havregryn", "havregrynsgröt"),
    "tortillas": ("tortilla", "tacos", "burrito", "quesadilla"), "majstortillas": ("tacos", "tortilla"), "bröd": ("smörgås", "toast"), "smördeg": ("smördeg",), "filodeg": ("filodeg",),
    "gnocchi": ("gnocchi",), "kvarg": ("kvarg",), "keso": ("keso", "cottage cheese"), "yoghurt naturell": ("yoghurt",), "crème fraiche": ("crème fraiche",), "grädde": ("gräddsås",),
    "kokosmjölk": ("kokosmjölk",), "äpple": ("äpple", "äpplen", "äppelpaj"), "päron": ("päron",), "banan": ("banan", "bananer"), "blåbär": ("blåbär", "blåbärspaj"), "hallon": ("hallon",),
    "jordgubbar": ("jordgubbar",), "lingon": ("lingon",), "mango": ("mango",), "ananas": ("ananas",), "apelsin": ("apelsin", "apelsiner"), "oliver": ("oliver",), "kapris": ("kapris",),
    "mörk choklad": ("chokladkaka", "kladdkaka"), "vetemjöl": ("pannkakor", "våfflor"), "dill": ("dill",), "persilja": ("persilja",), "basilika": ("basilika",), "citronjuice": ("citron",),
}


def fold(text):
    text = text.casefold().replace("æ", "ä").replace("ø", "ö")
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def words(text):
    return re.findall(r"[^\W\d_]+", text.casefold())


def vocabulary(files):
    from app.services.campaign_recipes import library

    count = Counter()
    for recipe in library():
        count.update(set(words(recipe.name)))
        for item in recipe.ingredients:
            count.update(set(words(item.name)))
    for path in files:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            count.update(set(words(line)))
    for terms in TERMS.values():
        for term in terms:
            count.update(dict.fromkeys(words(term), 50))
    count.update(dict.fromkeys(WORDS, 200))
    known = defaultdict(Counter)
    for word, number in count.items():
        # Names without Swedish letters in some sources would teach the wrong spelling.
        known[fold(word)][word] += number
    certain = {}
    for key, options in known.items():
        (best, most), *rest = options.most_common(2)
        if most >= 2 and (not rest or most >= 4 * rest[0][1]):
            certain[key] = best
    return certain


def restored(word, certain):
    if word in certain:
        return certain[word]
    # A compound of two words that are each certain: "nudelwok", "kycklinggratang".
    for cut in range(len(word) - 4, 3, -1):
        left, right = word[:cut], word[cut:]
        if right in certain:
            if left in certain:
                return certain[left] + certain[right]
            if left.endswith("s") and len(left) > 4 and left[:-1] in certain:
                return certain[left[:-1]] + "s" + certain[right]
    return None


def name_from(address, certain):
    parts = urlsplit(address)
    match = re.fullmatch(r"/recept/([a-z0-9_-]+?)(?:\.html|/)?", parts.path)
    if parts.hostname not in SITES or not match:
        return None
    slug = re.sub(r"[-_]\d+$", "", match[1])
    if parts.hostname == "www.recepten.se":
        # recepten.se writes å, ä and ö as aa, ae and oe.
        slug = slug.replace("aa", "a").replace("ae", "a").replace("oe", "o")
    tokens = [t for t in re.split(r"[-_]+", slug) if t]
    if not 1 <= len(tokens) <= 9 or any(t.isdigit() for t in tokens):
        return None
    found = [restored(t, certain) for t in tokens]
    if None in found:
        return None
    name = " ".join(found)
    return name[0].upper() + name[1:] if len(name) >= 6 else None


def in_turn(by_site):
    """One recipe from each site at a time, so that no site fills the first places."""
    left = {site: list(rows) for site, rows in sorted(by_site.items()) if rows}
    while left:
        for site in list(left):
            yield left[site].pop(0)
            if not left[site]:
                del left[site]


def add_sites(data, facts, sites, *, per_site=ADDED_PER_SITE):
    """The list with the recipes of ``sites`` from ``facts``; those already in it keep their place among their own."""
    from app.services.personal_policy import mentions
    from app.services.recipe_link_import import shown_name

    recipes = [list(row) for row in data["recipes"]]
    known, names = {row[2] for row in recipes}, {row[1].casefold() for row in recipes}
    new = []
    for url, row in sorted(facts.items()):
        name = shown_name(row["name"])
        if row["site"] in sites and url not in known and name.casefold() not in names and 4 <= len(name) < 120 and row["lines"]:
            names.add(name.casefold())
            new.append([row["site"], name, url])
    numbers, ingredients = {}, {}
    for ingredient, terms in TERMS.items():
        by_site = defaultdict(list)
        for n in data["ingredients"].get(ingredient, ()):
            by_site[recipes[n][0]].append(n)
        for site in sites:
            rows = sorted((next(i for i, t in enumerate(terms) if mentions(t, name)), len(name), name, url)
                          for s, name, url in new if s == site and any(mentions(t, name) for t in terms))
            by_site[site] += [numbers.setdefault((site, *row[2:]), len(recipes) + len(numbers)) for row in rows[:per_site]]
        if any(by_site.values()):
            ingredients[ingredient] = list(in_turn(by_site))
    return {**data, "recipes": recipes + [list(row) for row in numbers], "ingredients": ingredients}


def add(args):
    from app.services.external_recipe_facts import read

    data = json.loads(args.output.read_text(encoding="utf-8"))
    found = add_sites(data, read(args.add), args.sites)
    found["added"] = {**data.get("added", {}), **dict.fromkeys(args.sites, args.read_on)}
    args.output.write_text(json.dumps(found, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(Counter(row[0] for row in found["recipes"][len(data["recipes"]):]), len(found["recipes"]), "recipes")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sitemaps", type=Path)
    parser.add_argument("--add", type=Path)
    parser.add_argument("--sites", nargs="*", default=[])
    parser.add_argument("--words", nargs="*", default=[])
    parser.add_argument("--read-on", required=True, help="the date the sitemaps were saved")
    parser.add_argument("--output", type=Path, default=ROOT / "backend/app/data/store_map/external-recipe-links.json")
    args = parser.parse_args()
    if args.add:
        return add(args)
    if not args.sitemaps:
        parser.error("--sitemaps or --add")
    from app.services.personal_policy import mentions

    certain, by_site, seen, read = vocabulary(args.words), defaultdict(list), set(), 0
    for path in sorted(args.sitemaps.glob("*.xml")):
        for address in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", path.read_text(encoding="utf-8", errors="replace")):
            read += 1
            name = name_from(address, certain)
            if name and name.casefold() not in seen:
                seen.add(name.casefold())
                by_site[SITES[urlsplit(address).hostname]].append((name, address))
    recipes, numbers, ingredients = [], {}, {}
    for ingredient, terms in TERMS.items():
        found = {}
        for site, rows in by_site.items():
            rows = [(next(i for i, t in enumerate(terms) if mentions(t, name)), len(name), name, address)
                    for name, address in rows if any(mentions(t, name) for t in terms)]
            found[site] = sorted(rows)
        chosen = []
        while len(chosen) < PER_INGREDIENT and any(found.values()):
            for site in sorted(found):
                if found[site] and len(chosen) < PER_INGREDIENT:
                    chosen.append((site, *found[site].pop(0)[2:]))
        ingredients[ingredient] = [numbers.setdefault(row, len(numbers)) for row in chosen]
    recipes = [list(row) for row in numbers]
    args.output.write_text(json.dumps({
        "read_on": args.read_on, "note": "Names and addresses from the sites' public sitemaps. Nothing else is copied.",
        "recipes": recipes, "ingredients": {k: v for k, v in ingredients.items() if v},
    }, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{read} addresses, {len(seen)} restored names, {len(recipes)} kept for {sum(bool(v) for v in ingredients.values())} ingredients")
    print({site: len(rows) for site, rows in by_site.items()})


if __name__ == "__main__":
    main()
