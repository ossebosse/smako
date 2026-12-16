"""Import reviewed volume and piece weights for recipes read from links.

Usage: python scripts/import_link_amount_conversions.py --output path.json

Owner decision 2026-12-05: a linked recipe's amount in dl, msk, tsk, krm or
pieces may be converted to the grams Smako's recipes count, using a reviewed
food-specific weight. The person sees the converted amount and can change it.
Source: Matvaretabellen's published household portions (weight of 1 dl, 1 msk,
1 tsk, one piece, one garlic clove, one stalk of celery, one cm of ginger root and, for rice, pasta and
couscous, one uncooked portion). The mapping below names exactly the
same food on both sides; it was reviewed by hand against Smako's library names
(their canonical name, form and unit). Never used for nutrition or for
Smako's own recipes. Retains food IDs, portions, URL, retrieval time and the
raw response hash.

Owner decision 2026-12-16: where Matvaretabellen has no weight, USDA's published
household portions (SR Legacy) and a weight stated on a package are used too, and
a weight without a source only when the owner has approved the number.
"""

import argparse
import csv
import hashlib
import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import httpx

URL = "https://www.matvaretabellen.no/api/nb/foods.json"
# Smako canonical name -> Matvaretabellen food. Same food, raw or as sold,
# matching the form Smako's recipes use (dry herbs for timjan/oregano/rosmarin).
FOODS = {
    "salt": "12.022",            # Salt, bordsalt
    "svartpeppar": "12.111",     # Pepper, sort (malen)
    "gul lök": "06.042",         # Løk, gul, rå
    "vitlök": "06.038",          # Hvitløk, rå (stk = whole head, fedd = clove)
    "tomatpuré": "06.080",       # Tomatpuré
    "vetemjöl": "05.010",        # Hvetemel, siktet
    "strösocker": "09.002",      # Sukker, hvitt
    "smör": "08.005",            # Smør
    "gurka": "06.010",           # Agurk, rå
    "paprikapulver": "06.164",   # Paprikapulver
    "crème fraiche": "01.089",   # Crème fraîche
    "tomat": "06.754",           # Tomat, uspesifisert, rå
    "morot": "06.036",           # Gulrot, rå
    "paprika": "06.048",         # Paprika, rød, rå
    "ost": "01.219",             # Pizzaost, revet (volume of grated cheese)
    "honung": "09.003",          # Honning
    "majsstärkelse": "05.015",   # Maisstivelse
    "salladslök": "06.113",      # Vårløk, rå
    "fänkål": "06.112",          # Fennikel, rå
    "bakpulver": "12.018",       # Bakepulver
    "malen ingefära": "06.155",  # Ingefær, malt
    "oregano": "06.163",         # Oregano, tørket
    "timjan": "06.172",          # Timian, tørket
    "rosmarin": "06.169",        # Rosmarin, tørket
    "kokosolja": "08.001",       # Kokosfett
    "kvarg": "01.226",           # Kvarg
    "yoghurt naturell": "01.011",  # Yoghurt, naturell
    "senap": "12.008",           # Sennep
    "purjolök": "06.284",        # Purreløk, rå
    "parmesan": "01.200",        # Parmesan, Parmigiano Reggiano (volume of grated cheese)
    "basilika": "06.111",        # Basilikum, rå (fresh, like Smako's basilika)
    "koriander": "06.121",       # Koriander, rå (fresh leaves)
    "gräslök": "06.034",         # Gressløk, rå
    "persilja": "06.050",        # Persille, rå
    "ingefära": "06.108",        # Ingefærrot, rå (fresh, like Smako's ingefära)
    "ris": "05.212",             # Ris, polert, langkornet, tørr
    "risottoris": "05.384",      # Ris, arborio, risottoris, tørr
    "pasta": "05.016",           # Pasta, naturell, tørr
    "rismjöl": "05.223",         # Rismel
    "krossade tomater": "06.070",  # Tomat, hermetisk (volume only; a can is never guessed)
    # Names in Smako's reviewed catalogue for linked recipes (owner decision 2026-12-05).
    "torkad basilika": "06.151",   # Basilikum, tørket
    "citron": "06.550",            # Sitron, rå
    "lime": "06.603",              # Lime, rå
    "röd chili": "06.115",         # Chili, rød, rå
    "farinsocker": "09.001",       # Sukker, brunt
    "isbergssallad": "06.059",     # Isbergsalat, rå
    "sockerärtor": "06.031",       # Sukkererter, rå
    "matlagningsyoghurt": "01.335",  # Yoghurt, naturell, 10 % fett, gresk/tyrkisk
    # Third batch (2026-12-05): names from the larger link sample with an exact
    # published counterpart. Ground spices where Smako's recipes use them ground.
    "vitpeppar": "06.166",         # Pepper, hvit
    "cayennepeppar": "06.165",     # Pepper, cayenne, rød
    "kanel": "06.156",             # Kanel, malt
    "kardemumma": "06.157",        # Kardemomme, malt
    "muskot": "06.161",            # Muskat, malt
    "gurkmeja": "06.153",          # Gurkemeie, malt
    "sesamfrön": "05.147",         # Sesamfrø, uten skall
    "kakao": "09.011",             # Kakaopulver
    "havregryn": "05.003",         # Havregryn
    "russin": "06.549",            # Rosiner
    "kapris": "06.129",            # Kapers, hermetisk
    "pinjenötter": "06.614",       # Pinjekjerner
    "cashewnötter": "06.582",      # Cashewnøtter
    "jordnötter": "06.557",        # Peanøtter
    "bulgur": "05.233",            # Bulgurgryn, tørr
    "couscous": "05.225",          # Couscous, tørr
    "tahini": "06.702",            # Sesampostei/-pasta, tahini
    "dill": "06.120",              # Dill, rå
    "schalottenlök": "06.124",     # Sjalottløk, rå (the published small piece)
    "nori": "06.139",              # Nori, tørket tang (one sheet)
    "ketchup": "06.079",           # Ketchup, tomatketchup
    "apelsin": "06.520",           # Appelsin, rå
    "banan": "06.525",             # Banan, rå
    "zucchini": "06.085",          # Squash, zucchini, rå
    "palsternacka": "06.049",      # Pastinakk, rå
    "äggula": "02.003",            # Eggeplomme, rå
    "äggvita": "02.002",           # Eggehvite, rå
    "spiskummin": "06.266",        # Spisskummen, malt
    "valnötter": "06.560",         # Valnøtter
    "florsocker": "09.004",        # Melis
    "potatismjöl": "05.020",       # Potetmel, potetstivelse
    "bikarbonat": "10.133",        # Natron
    "selleri": "06.280",           # Stangselleri, rå (one stalk)
    "sötpotatis": "06.136",        # Søtpotet, rå
    "mango": "06.542",             # Mango, rå
    "äpple": "06.758",             # Eple, uspesifisert, rå (the published medium apple)
    "rotselleri": "06.060",        # Sellerirot, rå
    "dijonsenap": "12.008",        # Sennep (Matvaretabellen has one mustard; same paste, same weight per spoon)
    "majonnäs": "08.009",          # Majones, ekte
    "gula senapsfrön": "06.170",   # Sennepsfrø
    # Fourth batch (2026-12-05): fresh herbs kept apart from Smako's dried ones, and passata,
    # which is sieved canned tomato (the volume of canned tomato; a pack is never guessed).
    "färsk timjan": "06.171",      # Timian, rå
    "färsk rosmarin": "06.168",    # Rosmarin, rå
    "passerade tomater": "06.070",  # Tomat, hermetisk
    # Fifth batch (2026-12-05). Pears and avocados publish only a large and a small
    # piece, so no piece weight is chosen for them.
    "torkade aprikoser": "06.523",  # Aprikos, tørket
    "torkade fikon": "06.535",     # Fiken, tørket
    "kålrot": "06.041",            # Kålrot, kålrabi, norsk, rå
    "rucola": "06.100",            # Ruccolasalat, rå
    "inlagda rödbetor": "06.077",  # Rødbeter, syltede
    "böngroddar": "06.145",        # Mungbønnespirer, rå
    "sötmandel": "06.107",         # Mandler
    # Sixth batch (2026-12-06). Mustard seed is published without a colour; one seed weighs
    # the same, so the spoon weight serves both. Allspice, fresh oregano and carnaroli have none.
    "senapsfrön": "06.170",        # Sennepsfrø
    "bruna senapsfrön": "06.170",  # Sennepsfrø
    "saltade jordnötter": "06.558",  # Peanøtter, saltet
    "saltade cashewnötter": "06.618",  # Cashewnøtter, saltet
    "pesto": "06.144",             # Pesto, grønn, kjøpt
    "grötris": "05.307",           # Ris, grøtris, 5-25 min koketid, tørr
    "färsk spenat": "06.064",      # Spinat, rå
    # Seventh batch (2026-12-06). Roasting a seed does not change what a spoonful weighs, so
    # roasted sesame uses the published sesame portions. The Swedish and Norwegian vanilla sugar
    # are the same product. Cloves, chili flakes and coconut are left out: the published food is
    # ground or desiccated, not the form the recipes name.
    "pistagenötter": "06.668",     # Pistasjnøtter
    "rostade sesamfrön": "05.147",  # Sesamfrø, uten skall
    "vaniljsocker": "09.108",      # Vaniljesukker
    "grön chili": "06.146",        # Chili, grønn, rå
    # Eighth batch (2026-12-06). Greek yoghurt 10 % and 2 % both publish 1 dl as 100 g.
    # Smoked paprika is ground paprika, smoked: the same powder, so the same spoon weight.
    "grekisk yoghurt": "01.335",   # Yoghurt, naturell, 10 % fett, gresk/tyrkisk
    "rökt paprikapulver": "06.164",  # Paprikapulver
    # Ninth batch (2026-12-16), the owner approved the list.
    "aubergine": "06.015",         # Aubergine, rå
    "broccoli": "06.018",          # Brokkoli, norsk, rå
    "körsbärstomater": "06.752",   # Cherrytomat, importert, rå
    "cocktailtomater": "06.752",   # Cherrytomat, importert, rå
    "rädisa": "06.054",            # Reddik, norsk, rå
    "potatis": "06.003",           # Potet, høstpotet, rå (the large piece, as boiled; one portion)
    "lingon": "06.515",            # Tyttebær, rå
    "kantareller": "06.116",       # Kantarell, rå
    "trattkantareller": "06.199",  # Traktkantarell, rå
    "grahamsmjöl": "05.006",       # Hvetemel, sammalt, fint/grovt
    "idealmjöl": "05.010",         # Hvetemel, siktet (idealmjöl is wheat flour)
    "röda linser": "06.184",       # Linser, røde, tørre (never boiled or canned lentils)
    "oliver": "06.556",            # Oliven, grønne, pickles (black olives publish the same)
    "kalamataoliver": "06.611",    # Oliven, sorte, i olje, hermetisk
    "halkidikioliver": "06.556",   # Oliven, grønne, pickles
    "kokosflingor": "06.554",      # Kokosmasse, usøtet
    "ljus sirap": "09.015",        # Sirup
    "svartvinbärsgelé": "06.792",  # Aprikossyltetøy (jam and jelly weigh the same per dl)
    "aprikosmarmelad": "06.792",   # Aprikossyltetøy
    "filmjölk": "01.084",          # Syrnet melk, Kefir
    "röd currypasta": "10.131",    # Karripasta, curry paste
    "vitlökspulver": "06.154",     # Hvitløkspulver
    "kummin": "06.159",            # Karve, kummin, hel
    "chilipulver": "06.152",       # Chilipulver
    "pitabröd": "05.188",          # Pitabrød, fint, kjøpt
}
USDA_URL = "https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip"
# Smako name -> (SR Legacy food, its household measure, ml or None for one piece).
CUP, TBSP, TSP = 236.588, 14.787, 4.929
USDA = {
    "avokado": ("171705", "avocado, NS as to Florida or California", None),
    "päron": ("169118", "medium", None),
    "ströbröd": ("174928", "cup", CUP),
    "soltorkade tomater": ("169384", "cup", CUP),       # packed in oil, drained
    "hasselnötter": ("170581", "cup, whole", CUP),
    "grana padano": ("171247", "cup", CUP),             # grated parmesan: the same kind of hard cheese
    "pecorino": ("171247", "cup", CUP),
    "västerbottensost": ("171247", "cup", CUP),
    "sambal oelek": ("171604", "tbsp", TBSP),           # chili sauce
    "chilisås": ("171595", "cup", CUP),                 # tomato chili sauce, bottled
    "ostronsås": ("174529", "tbsp", TBSP),
    "hoisinsås": ("172886", "tbsp", TBSP),
    "curry": ("170924", "tsp", TSP),
    "garam masala": ("170924", "tsp", TSP),             # curry powder: the nearest ground mix
    "chiliflakes": ("170932", "tsp", TSP),              # red pepper
    "fänkålsfrön": ("171323", "tsp, whole", TSP),
    "malen koriander": ("170922", "tsp", TSP),
    "kryddpeppar": ("171315", "tsp", TSP),
    "kryddnejlika": ("171321", "tsp", TSP),
    "dragon": ("170937", "tsp, leaves", TSP),
}
# Weights a package or a shop states: Smako name -> (field, grams, basis, what the person reads).
STATED = {
    "bakpotatis": ("piece_g", 375.0, "Shop label 2026-10-23: one Bakpotatis Klass 1 is 375 g (City Gross, Hemköp, Willys).",
                   "enligt butikernas vikt för en bakpotatis"),
    "tunnbröd": ("piece_g", 47.0, "Package: Garant Tunnbröd, 8 breads, 375 g.", "enligt en förpackning med 8 bröd"),
    "panko": ("g_per_ml", 0.2536, "Kikkoman Panko label: 1/2 cup (118.3 ml) is 30 g. https://kikkomanusa.com/?p=10739",
              "enligt en förpackning panko"),
    "kycklingfilé": ("piece_g", 150.0, "Approved by the owner 2026-12-16; recipes usually state 'à ca 150 g'.",
                     "på 150 g per filé"),
}
# Foods a recipe counts in pieces; other piece portions (a sugar cube) are not used.
PIECES = {"gul lök", "vitlök", "gurka", "tomat", "morot", "paprika", "salladslök", "fänkål", "purjolök",
          "citron", "lime", "röd chili", "isbergssallad", "sockerärtor", "schalottenlök", "nori",
          "kapris", "apelsin", "banan", "zucchini", "palsternacka", "äggula", "äggvita", "sötpotatis", "mango",
          "äpple", "rotselleri", "torkade aprikoser", "torkade fikon", "kålrot", "sötmandel",
          "grön chili", "aubergine", "broccoli", "körsbärstomater", "cocktailtomater", "rädisa", "potatis",
          "pitabröd"}
# Where a food publishes only a small and a large piece, the piece Smako counts.
PIECE_PORTION = {"schalottenlök": "stk_liten", "äpple": "stk_middels", "potatis": "stk_stor"}
# Foods a recipe counts in portions ("4 port ris"): Matvaretabellen's published
# uncooked portion. Owner decision 2026-12-05.
PORTIONS = {"ris", "pasta", "couscous", "potatis"}
# Published spoon sizes: 1 dl = 100 ml, spiseskje 15 ml, teskje 5 ml.
VOLUME = (("dl", 100.0), ("spiseskje", 15.0), ("teskje", 5.0))


def entry(name, food):
    portions = {p["id"]: p for p in food.get("portions", []) if p.get("unit") == "g"}
    volume = next(((pid, ml) for pid, ml in VOLUME if pid in portions), None)
    result = {"food_id": food["foodId"], "description": food["foodName"], "source_url": food.get("uri") or URL,
              "portions": [portions[k] for k in sorted(portions)]}
    if volume:
        pid, ml = volume
        result["g_per_ml"] = round(portions[pid]["quantity"] / ml, 4)
        result["volume_basis"] = f"published weight of 1 {portions[pid]['portionName']} ({ml:g} ml)"
    piece = PIECE_PORTION.get(name, "stk")
    if piece in portions and name in PIECES:
        result["piece_g"] = portions[piece]["quantity"]
        if piece != "stk":
            result["piece_basis"] = f"published weight of one {portions[piece]['portionName']}"
    if "cm_rot" in portions:
        result["cm_g"] = portions["cm_rot"]["quantity"]
    if "stilk" in portions:
        result["stalk_g"] = portions["stilk"]["quantity"]
    if "porsjon" in portions and name in PORTIONS:
        result["portion_g"] = portions["porsjon"]["quantity"]
    if "fedd" in portions:
        result["clove_g"] = portions["fedd"]["quantity"]
    if not ({"g_per_ml", "piece_g"} & result.keys()):
        raise SystemExit(f"{food['foodId']} has no volume or piece weight")
    return result


def usda_entries(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        files = {name.rsplit("/", 1)[-1]: name for name in archive.namelist()}

        def rows(name):
            return csv.DictReader(io.TextIOWrapper(archive.open(files[name]), encoding="utf-8"))

        names = {r["fdc_id"]: r["description"] for r in rows("food.csv")}
        measures = {(r["fdc_id"], r["modifier"]): float(r["gram_weight"]) / float(r["amount"])
                    for r in rows("food_portion.csv") if float(r["amount"] or 0)}
    result = {}
    for name, (food, measure, ml) in USDA.items():
        grams = measures[food, measure]
        result[name] = {"food_id": f"fdc:{food}", "description": names[food],
                        "source_url": f"https://fdc.nal.usda.gov/food-details/{food}/nutrients",
                        "portions": [{"portionName": measure, "quantity": grams, "unit": "g"}],
                        "source_label": "enligt USDA",
                        **({"g_per_ml": round(grams / ml, 4), "volume_basis": f"published weight of 1 {measure} ({ml:g} ml)"}
                           if ml else {"piece_g": grams})}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Refusing to replace a retained reference version. Choose a new path.")
    response = httpx.get(URL, timeout=120, follow_redirects=True)
    response.raise_for_status()
    foods = {f["foodId"]: f for f in response.json()["foods"]}
    usda = httpx.get(USDA_URL, timeout=300, follow_redirects=True)
    usda.raise_for_status()
    stated = {name: {field: grams, "description": basis, "source_label": label}
              for name, (field, grams, basis, label) in STATED.items()}
    result = {
        "attribution": "Matvaretabellen 2026. Mattilsynet. www.matvaretabellen.no",
        "license_url": "https://www.mattilsynet.no/mat-og-drikke/matvaretabellen/opphavsrett",
        "acquisition": {"url": str(response.url), "status": response.status_code,
                        "sha256": hashlib.sha256(response.content).hexdigest(),
                        "observed_at": datetime.now(UTC).isoformat()},
        "usda": {"attribution": "U.S. Department of Agriculture, FoodData Central, SR Legacy 2018-04 (public domain, CC0)",
                 "url": USDA_URL, "sha256": hashlib.sha256(usda.content).hexdigest(),
                 "observed_at": datetime.now(UTC).isoformat()},
        "decision": "Owner decisions 2026-12-05 and 2026-12-16: linked recipes only; shown to the person, who can change it.",
        "foods": {**{name: entry(name, foods[food_id]) for name, food_id in FOODS.items()},
                  **usda_entries(usda.content), **stated},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: [v.get("g_per_ml"), v.get("piece_g"), v.get("clove_g"), v.get("portion_g"), v.get("cm_g")]
                      for k, v in result["foods"].items()},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
