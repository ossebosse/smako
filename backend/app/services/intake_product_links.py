"""Reviewed exact public product identities; never price or personal approval."""
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from app.models.product import QuantityConfidence
from app.services.ingredient_normalizer import _search_text
from app.services.universe_retirement import on_retire

PATH = Path(__file__).parents[1] / "data/ingredients/intake-all-20261026.json"


@lru_cache(maxsize=1)
def entries():
    rows = json.loads(PATH.read_bytes())["ingredients"]
    rows.extend(json.loads(PATH.with_name("recipe-shapes-20261026.json").read_bytes())["ingredients"])
    rows.extend(json.loads(PATH.with_name("expansion-20261101.json").read_bytes())["ingredients"])
    rows.extend(json.loads(PATH.with_name("expansion-round2-20261101.json").read_bytes())["ingredients"])
    rows.extend(json.loads(PATH.with_name("expansion-round4-20261102.json").read_bytes())["ingredients"])
    rows.extend(json.loads(PATH.with_name("blocked-20270101.json").read_bytes())["ingredients"])
    return {row["requirements"][0].removeprefix("pack:"): row for row in rows}


# Authored recipes ask for fresh leaves ("raw_edible"); the reviewed registry
# so far only listed frozen chopped packs. A plain fresh bunch of the same herb
# is the same food. Owner decision 2026-11-07: accept it by identity, but only
# on its own exact published package mass (no density, yield or per-piece
# estimate) and only from a fresh-produce shelf, so dried jars stay out.
FRESH_HERBS = {"koriander": r"koriander", "gräslök": r"gräslök"}
FRESH_HERB_DESCRIPTORS = (r"(?:eko|ekologisk|ekologiska|svensk|svenska|sverige|klass [12]|krav|färsk|färska|knippe|i knippe|"
                          r"i ask|ask|blad|bunt|i bunt|flowpack|\d+-p)")
# Cut-herb bunches weigh grams to tens of grams. A larger "package" on a fresh
# herb row is a source quantity we cannot trust as edible leaves.
FRESH_HERB_MAX_GRAMS = 150.0


def fresh_herb_alternative(row, product, fact=None):
    canonical = row["name"]
    if row["kind"] != "frozen_edible" or row["form"] != "raw_edible" or canonical not in FRESH_HERBS:
        return False
    label = " ".join(product.name.casefold().replace(",", " ").split())
    brand = " ".join((getattr(product, "brand", None) or "").casefold().split())
    if brand and brand != canonical and label.startswith(brand + " "):
        label = label[len(brand) + 1:]
    # The store's own brand after the name ("Koriander bunt klass 1 ICA").
    for part in (brand, "ica"):
        if part and part != canonical and label.endswith(" " + part):
            label = label[:-len(part) - 1]
    label = re.sub(r"\b\d+(?:[,.]\d+)?\s*(?:g|gr)\b", "", label)
    label = " ".join(label.split())
    descriptor = FRESH_HERB_DESCRIPTORS
    if not re.fullmatch(rf"(?:{descriptor} )*{FRESH_HERBS[canonical]}(?: {descriptor})*", label):
        return False
    category = (getattr(product, "category", None) or "").casefold()
    if not re.search(r"frukt|grönt|grönsak|kryddväxt", category) or re.search(r"fryst|skafferi|torkad", category):
        return False
    composition = " ".join(fact.ingredients).casefold().split("kan innehålla")[0] if fact else ""
    if re.search(r"\b(?:salt|socker|olja|smör|grädde|vitlök)\b", composition):
        return False
    return (getattr(product, "sale_model", None) == "fixed_package" and product.purchase_terms is None
            and product.package_unit == product.usable_unit == row["unit"] == "g"
            and product.usable_quantity == product.package_quantity
            and 0 < product.usable_quantity <= FRESH_HERB_MAX_GRAMS
            and (getattr(product, "quantity_confidence", None) == QuantityConfidence.EXACT
                 or (getattr(product, "quantity_confidence", None) == QuantityConfidence.ESTIMATED
                     and _weighed_from_price(product))))


def _weighed_from_price(product):
    """An estimate is accepted only where it is the bundle weight from price and price per kilo."""
    price, rate = getattr(product, "price", None), getattr(product, "comparison_price", None)
    return bool(price and rate and (getattr(product, "comparison_unit", None) or "").casefold() == "kg"
                and product.package_quantity == round(price / rate * 1000, 1))


def herb_bundle_grams(product):
    """Owner decision 2026-12-13: a fresh herb bundle without a stated weight
    weighs its price divided by the store's own price per kilo, as an estimate.
    Only a plain bundle on a fresh shelf; never a pot or a mixed bundle."""
    if (getattr(product, "sale_model", None) not in {"unknown", None} or product.package_quantity is not None
            or product.usable_quantity is not None or product.purchase_terms is not None
            or product.source_provenance is None):
        return None
    price, rate = product.price, getattr(product, "comparison_price", None)
    unit = (getattr(product, "comparison_unit", None) or "").casefold()
    if not price or not rate or unit != "kg" or price <= 0 or rate <= 0:
        return None
    label = " ".join(product.name.casefold().replace(",", " ").split())
    brand = " ".join((getattr(product, "brand", None) or "").casefold().split())
    for part in (brand, "ica"):
        if part and label.endswith(" " + part):
            label = label[:-len(part) - 1]
    if not any(re.fullmatch(rf"(?:{FRESH_HERB_DESCRIPTORS} )*{herb}(?: {FRESH_HERB_DESCRIPTORS})*", label)
               for herb in FRESH_HERBS.values()):
        return None
    category = (getattr(product, "category", None) or "").casefold()
    if not re.search(r"frukt|grönt|grönsak|kryddväxt|färska kryddor", category) or re.search(r"fryst|skafferi|torkad|kruka", category):
        return None
    grams = round(price / rate * 1000, 1)
    return grams if 0 < grams <= FRESH_HERB_MAX_GRAMS else None


# Owner decision 2026-12-13: plain crème fraiche sold in millilitres counts
# one millilitre as one gram, always shown as approximate.
CREME_FRAICHE_LABEL = re.compile(
    r"(?:(?:lätt|laktosfri|naturell|ekologisk|eko) )*cr[èée]me fra[iî]che(?: (?:lätt|naturell|laktosfri|eko|ekologisk|kokbar|"
    r"eko/kokbar|lätt/kokbar|original|\d+(?:[,.]\d+)?\s*%))*")


def creme_fraiche_grams(product):
    if (getattr(product, "sale_model", None) != "fixed_package" or product.purchase_terms is not None
            or product.package_unit != "ml" or product.usable_unit != "ml"
            or not product.package_quantity or product.usable_quantity != product.package_quantity
            or getattr(product, "quantity_confidence", None) != QuantityConfidence.EXACT):
        return None
    label = " ".join(re.sub(r"\b\d+(?:[,.]\d+)?\s*(?:ml|cl|dl|l)\b", "", product.name.casefold()).split())
    return float(product.package_quantity) if CREME_FRAICHE_LABEL.fullmatch(label) else None


PLAIN_FILMJOLK = (r"(?:naturell )?(?:filmjölk|fil)(?: (?:naturell|original|laktosfri|eko|ekologisk|mild|"
                  r"\d+(?:[,.]\d+)? ?%))*")

# Owner decision 2026-11-07: where an authored identity has no supplier
# declaration of edible/drained mass, Smako may plan with the exact published
# package mass instead. This only covers the identities listed here; for fresh
# avocado that mass includes peel and stone, so the recipe gets somewhat less
# flesh than written. Identity, shelf, composition and exact quantity remain.
PACKAGE_WEIGHT_IDENTITIES = {
    # Firm whole avocados for wedges/sticks; diced, frozen and ready-to-eat
    # (soft) fruit are other authored forms.
    ("avokado", "raw_edible"): (
        r"(?:\d+-pack )?(?:avokado|avocado)(?: (?:hass|eko|ekologisk|ekologiska|klass [12]|stor|\d+-pack))*",
        r"frukt|grönt", r"tärn|fryst|guacamole|kräm|mogen|olja", r"\b(?:salt|socker|olja|kryddor)\b|citron|syra"),
    # Cheese without brine: shredded mozzarella is sold and used by its net mass.
    ("mozzarella", "as_sold"): (
        r"(?:riven )?mozzarella(?: (?:riven|familjefavoriter|laktosfri|eko|ekologisk|\d+%))*",
        r"riven ost", r"pizza|sticks|paj|gnocchi|burrata|bufala|\blag\b|mini|kul|boll", r"\b(?:lag|vatten|kryddor|örter|vitlök)\b"),
    # Dry rice-paper sheets: the package mass is the dry sheet mass.
    ("rispapper", "dry"): (
        r"rispapper(?: (?:rund|runda|fyrkantig|\d+ ?cm|vietnamesisk|eko|ekologisk))*",
        r"rispapper", r"rulle|rullar|färdig|wrap", r"\b(?:socker|olja)\b|kryddor"),
    ("rispapper", "as_sold"): (
        r"rispapper(?: (?:rund|runda|fyrkantig|\d+ ?cm|vietnamesisk|eko|ekologisk))*",
        r"rispapper", r"rulle|rullar|färdig|wrap", r"\b(?:socker|olja)\b|kryddor"),
    # Canned bamboo shoots: shops publish only the net mass including brine,
    # so the recipe gets less drained bamboo than written.
    ("bambuskott", "preserved_drained"): (
        r"bambuskott(?: (?:skivade|strimlade|i bitar|hela|eko|ekologiska))*|bamboo shoots? (?:skivor i vatten|sliced in water)",
        r"konserv|bambuskott|skafferi", r"sås|wok|mix", r"\b(?:socker|olja|chili)\b|kryddor"),
    # Plain hot-smoked salmon portions; the mass may include skin.
    ("varmrökt lax", "as_sold"): (
        r"varmrökt lax(?: (?:naturell|portionsbit|portionsbitar|dubbelbit|enkelfilé|i bit|bit))*",
        r"fisk|rökt|lax", r"peppar|citron|glaze|chili|dill|örter|mexican|kryddad|honung",
        r"\b(?:socker|peppar|kryddor|olja|honung)\b"),
    # Blue-mould cheese itself; processed spreads ("Ädelost Mjukost", smältost)
    # and flavoured cheeses are other foods.
    ("ädelost", "as_sold"): (
        r"(?:ädelost(?: danablu| special)?|danablu|gräddädel)(?: (?:eko|ekologisk|classic|halvmåne|extra creamy|grädd|\d+(?:[,.]\d+)? ?%))*",
        r"ost|blåmögel", r"mjukost|päron|smält|bredbar",
        r"smältsalt|vatten|hårdost|päron"),
    # Owner request 2026-11-21 ("lös alla blockerande ingredienser"): inputs
    # that had no reviewed product left in Lund or Malmö. Each pattern was
    # checked against every keyword-matching product in both cities; drained
    # forms are planned by package mass under the 2026-11-13 decision.
    # Fresh mozzarella in brine; the package mass includes the brine.
    ("mozzarella", "preserved_drained"): (
        r"(?:mini ?)?mozzarella(?: (?:di bufala|bufala|boll|bollar|kula|kulor|minibollar|mini|italiensk|classic|light|laktosfri|eko|ekologisk|fresh|fior di latte|\d+(?:[,.]\d+)? ?%|\d+-pack))*",
        r"ost|mozzarella", r"riven|pizza|sticks|paj|gnocchi|burrata|skivad|skivor|panerad|tomat|pesto|sallad",
        r"\b(?:kryddor|örter|vitlök|olja|basilika|tomat|chili)\b"),
    # Halloumi as sold (block).
    ("halloumi", "as_sold"): (
        r"halloumi(?: (?:ost|grillost|original|light|lätt|eko|ekologisk|block|\d+(?:[,.]\d+)? ?%))*",
        r"ost|halloumi", r"fries|strips|chili|krydd|panerad|wrap|burgare|smaksatt|tärnad",
        r"\b(?:chili|kryddor|vitlök)\b"),
    # Coarse maize grits / polenta; dry mass. Willys and Hemköp call the bag ICA names
    # "Majsmjöl Polenta Grovmalen" (8000439101301) "Majsmjöl Grovmalet" (2026-12-30).
    ("majsgryn", "dry"): (
        r"(?:glutenfri )?(?:polenta(?: majsgryn| eko| ekologisk| grovmalen)*|polentagryn|majsgryn(?: eko| ekologisk| polenta)*|majsmjöl (?:polenta )?grovmal(?:en|et))",
        r"gryn|skafferi|mjöl|polenta|majs", r"snabb|färdig|instant|kaka|kakor|chips|flingor", r"\b(?:salt|socker|olja|vatten)\b"),
    ("polenta", "dry"): (
        r"(?:glutenfri )?(?:polenta(?: majsgryn| eko| ekologisk| grovmalen| finmalen)*|polentagryn|majsgryn(?: eko| ekologisk| polenta)*|majsmjöl (?:polenta )?grovmal(?:en|et)|majsmjöl polenta finmalen)",
        r"gryn|skafferi|mjöl|polenta|majs", r"snabb|färdig|instant|kaka|kakor|chips|flingor", r"\b(?:salt|socker|olja|vatten)\b"),
    # Cooked peeled prawns, frozen or in brine; the mass may include glaze or brine.
    ("räkor", "cooked_drained"): (
        r"(?:sallads)?räkor(?: (?:handskalade|skalade|i lake|kokta|kokta & skalade|vannamei|vannamei kokta & skalade|msc|s|m|l|xl|\d+/\d+))*",
        r"räk|skaldjur|fisk", r"panerad|smaksatt|ramslök|med skal|rå|scampi|sallad med|röra|chili|vitlök|tempura|nudlar|paj",
        r"\b(?:socker|olja|kryddor|ramslök|vitlök|chili)\b|panering|vetemjöl"),
    # Dark balsamic vinegar as poured; white and rosé, glazes and creams are other foods.
    ("balsamvinäger", "as_sold"): (
        r"balsamvinäger(?: (?:från modena|di modena|i\.?g\.?p\.?|sigillo (?:rosso|blu)|eko|ekologisk))*",
        r"vinäger|skafferi", r"\bvit\b|bianco|ros[eé]|crema|creme|glaze|kräm|dressing",
        r"stärkelse|olja|glukos|\bsocker\b|vitvins|frukt|hallon|fikon"),
    # Artichoke hearts in brine (not oil-marinated).
    ("kronärtskocka", "preserved_drained"): (
        r"kronärtskocks-? ?hjärtan(?: (?:i lag|hela|halvor|kvartar|eko|ekologiska))*",
        r"konserv|grönsak|skafferi|kronärtskock", r"olja|marinerad|grillad|kräm|tapenade", r"\bolja\b|örter|vitlök"),
    # Japonica sushi rice, dry.
    ("sushiris", "dry"): (
        r"(?:sushi ?ris|sushi rice)(?: (?:eko|ekologiskt|japanskt|\d+-pack))*",
        r"ris|skafferi|asien|sushi", r"vinäger|kit|färdig|kokt|krisp", r"\b(?:salt|socker|vinäger|olja)\b"),
    # Sauerkraut; the mass includes its brine.
    ("surkål", "preserved_drained"): (
        r"(?:wein)?surkål(?: (?:klassisk|original|mild|eko|ekologisk|på burk|i burk))*",
        r"konserv|grönsak|surkål|inlagt|skafferi", r"rödkål|kimchi|vin|kryddad|bacon", r"\b(?:socker|olja|bacon|vin)\b"),
    # Whole sardines in oil or water; the mass includes the oil.
    ("sardiner", "preserved_drained"): (
        r"sardiner(?: (?:i )?(?:olja|olivolja|solrosolja|vatten|vegetabilisk olja|eko|msc|\d+-pack))*",
        r"fisk|konserv|sardin|skafferi", r"tomat|chili|citron|pastej|krydd|vitlök",
        r"tomat|chili|citron|vitlök|kryddor"),
    # Grape leaves in brine.
    ("vinblad", "preserved_drained"): (
        r"(?:handplockade )?vinblad(?: (?:i lag|i saltlag|handplockade|eko|ekologiska))*",
        r"konserv|grönsak|vinblad|skafferi|världens", r"fyllda|dolma|ris", r"\bris\b|\bolja\b"),
    # Sheet gelatine by mass.
    ("gelatinblad", "as_sold"): (
        r"gelatin ?blad(?: (?:\d+-pack|\d+ st))?",
        r"bak|gelatin|skafferi|övrigt", r"pulver|vegansk|agar", r"agar|pektin"),
    # Plain black tea leaves sold by mass.
    ("svart te", "dry"): (
        # Loose "Ceylon Te" (Horse Head 350 g) is black tea leaves, as the reviewed Ahmad
        # "Ceylon Tea" (which keeps its own review: the English name is no shelf name here).
        (r"(?:svart te(?: (?:yellow label|english breakfast|ceylon|assam|eko|ekologiskt|lösvikt|\d+-pack))*"
         r"|ceylon te(?: (?:lösvikt|eko|ekologiskt))*)"),
        r"\bte\b", r"earl|grey|smak|chai|vanilj|citron|lemon|peach|mango|caramel|bär|jordgubb|mix|lady",
        r"arom|bergamott|skal|frukt|karamell|socker"),
    # Canned water chestnuts; mass includes the water.
    ("vattenkastanjer", "preserved_drained"): (
        r"(?:water chestnut slices )?vattenkastanj(?:er)?(?: (?:skivade|hela|i bitar))*",
        r"konserv|grönsak|skafferi|asien|vattenkastanj", r"sås|wok|mix", r"\b(?:socker|olja)\b"),
    # Shelled cooked mussels in water or frozen meat; not smoked or oiled.
    ("musslor", "cooked_drained"): (
        r"(?:blå)?musslor(?: (?:i vatten|i lag|utan skal|kokta|chilenska|msc))*",
        r"skaldjur|fisk|konserv|havsdelikatess|musslor", r"rökt|olja|sås|grädde|creme|crème|vongole|kammussl|mandel",
        r"^(?!.*(?:utan skal|vatten)).*|rökt|olja"),
    # Fresh mung bean sprouts (in Sweden sold as böngroddar).
    ("böngroddar", "raw_edible"): (
        r"(?:mungböns|bön)groddar(?: (?:ekologisk|ekologiska|eko|färska))*",
        r"frukt|grönt|grodd|sallad", r"konserv|lag|brine|alfalfa|ärt|rödbet|vete|mix|sallad med", r"vatten|salt|syra"),
    ("böngroddar", "as_sold"): (
        r"(?:mungböns|bön)groddar(?: (?:ekologisk|ekologiska|eko|färska))*",
        r"frukt|grönt|grodd|sallad", r"konserv|lag|brine|alfalfa|ärt|rödbet|vete|mix|sallad med", r"vatten|salt|syra"),
    ("groddade mungbönor", "as_sold"): (
        r"(?:mungböns|bön)groddar(?: (?:ekologisk|ekologiska|eko|färska))*",
        r"frukt|grönt|grodd|sallad", r"konserv|lag|brine|alfalfa|ärt|rödbet|vete|mix|sallad med", r"vatten|salt|syra"),
    # Tomatillo salsa verde.
    ("salsa verde av tomatillo", "as_sold"): (
        r"(?:salsa verde|tomatillo salsa)(?: (?:mild|medium|het|hot))*",
        r"sås|salsa|skafferi|mexik|tillbehör", r"pesto|ört|persilja", r"persilja|kapris|ansjovis"),
    # Dry-cured ham, sliced.
    ("lufttorkad skinka", "as_sold"): (
        r"(?:luftt?torkad skinka )?(?:prosciutto(?: crudo| di parma)?|jam[oó]n serrano(?: gts)?|serranoskinka|lufttorkad skinka)(?: (?:skivad|skivor|eko|\d+ mån))*",
        r"lufttork|chark|delikatess|pålägg|luftorkat|kött", r"pizza|melon|mix|tryffel|pancetta|ost", r"\b(?:socker|kryddor|ost)\b|vatten"),
    # Canned cooked green lentils; the mass includes the water.
    ("gröna linser", "cooked_drained"): (
        r"(?:gröna linser|linser gröna)(?: (?:eko|ekologiska|ekologisk|kokta|i vatten))*",
        r"linser|bönor|konserv|skafferi", r"torkad|curry|indian|cannellini|soppa|gryta|sallad",
        r"^(?!.*vatten).*|socker|olja|tomat|kryddor"),
    # Raw peeled prawns (frozen).
    ("råa räkor", "raw_edible"): (
        r"(?:scampi vannameiräka|vannamei ?räkor råa|råa (?:vannamei ?)?räkor|scampi)(?: (?:skalade|frysta|msc|asc|\d+/\d+))*",
        r"räk|skaldjur|fisk", r"panerad|kokt|marinerad|vitlök|chili|smaksatt|tempura", r"^(?!.*rå).*|vitlök|chili|olja|kryddor"),
    # Silken tofu.
    ("silkestofu", "as_sold"): (
        r"(?:tofu silkesmjuk|silkestofu|silken tofu|silkesmjuk tofu)(?: (?:eko|ekologisk|naturell))*",
        r"tofu|vegetar|asien|skafferi", r"rökt|marinerad|friterad|chili|örter", r"sojasås|kryddor|chili|olja"),
    # Puff pastry made without dairy or egg.
    ("vegansk smördeg", "as_sold"): (
        r"(?:glutenfri )?smördeg(?: (?:vegansk|glutenfri|laktosfri|fryst|plattor|rektangulär|rulle|kyld))*",
        r"paj|bak|smördeg|fryst|färdigmat|deg|julbord", r"stänger|twist|krustad|vol-au|bakverk",
        r"smör|mjölk|grädde|ägg|vassle|laktos(?!fri)"),
    # Matjes herring; mass includes the brine.
    ("matjessill", "preserved_drained"): (
        r"(?:bohus|mästar)?matjes(?:s?ill|filé|fileér|filéer)?(?: (?:hel|hela|i bitar|bitar|klassisk|mästar))*",
        r"sill|fisk", r"sås|tomat|röra|senap|löksill", r"tomat|senap|gräddfil|majonnäs"),
    # Plain roasted nori sheets.
    ("nori", "as_sold"): (
        r"(?:sjögräs )?(?:sushi nori|yaki nori(?: sushi)?|nori)(?: (?:roasted seeweed|roasted seaweed|ark|\d+-pack|sushi))*",
        r"tillbehör|skafferi|asien|sushi|nori", r"snacks|chips|krydd|wasabi|teriyaki|chili", r"\b(?:salt|olja|socker)\b|kryddor"),
    # Clarified butter.
    ("ghee", "as_sold"): (
        r"(?:klarnat smör )?ghee(?: (?:eko|ekologisk|nötig|skirat smör|klarnat smör))*",
        r"matfett|smör|ghee|skafferi|matolja", r"vegansk|växtbaser", r"olja|kryddor|vegetabil"),
    # Cured pork cheek (not pancetta or bacon).
    ("guanciale", "as_sold"): (
        r"guanciale(?: (?:stagionato|dolce|tärnad|skivad|i bit|bit))*",
        r"chark|delikatess|bacon|stekfläsk|kött", r"pancetta|bacon|pasta|sås", r"\b(?:kryddor|peppar|chili|vitlök)\b"),
    # Owner request 2026-12-11 ("Åtgärda alla fel"): no chain could buy the
    # library's lasagne on its own. Reviewed links covered only Hemköp's
    # Barilla sheets and Hemköp/Willys parmesan, while ICA, Coop and Willys
    # sell the same dry sheets and grated Parmigiano Reggiano.
    # Dry wheat lasagne sheets; not fresh, bean/lentil or ready lasagne.
    ("lasagneplattor", "dry"): (
        r"(?:pasta )?lasagne(?:plattor)?(?: (?:pasta|eko|ekologisk|ekologiska|torra|plattor|durum|durumvete|fullkorn|classic|classiche|all uovo|\d+-pack))*",
        # Coop shelves dry sheets under "Lasagne" alone.
        r"pasta|skafferi|torrvar|^lasagne\s", r"färsk|fryst|kyl|färdig|bolognese|vegetarisk|spenat|glutenfri|bön|lins|kikärt|majs|portion|gratäng|lax",
        r"bönor|bönmjöl|linser|linsmjöl|kikärt|majs|rismjöl|spenat|kött|tomat"),
    # Grated Parmigiano Reggiano only (no rind); not Grana Padano or pecorino.
    ("parmesan", "as_sold"): (
        r"(?=.*\b(?:riven|grovriven|finriven|flakes|flingor)\b)(?:(?:riven|grovriven|finriven) )?(?:parmesan |parmigiano )*(?:parmigiano reg+iano|parmesan(?:ost)?)(?: (?:parmigiano reg+iano|parmesan|riven|grovriven|finriven|flakes|flingor|eko|ekologisk|dop|lagrad|\d+ ?mån(?:ader)?|\d+(?:[,.]\d+)? ?%))*",
        r"ost|parmesan|parmigiano", r"grana|padano|pecorino|crème|creme|fraiche|chips|salami|snacks|sås|pesto|krutong|dressing|smaksatt|tryffel|mix|blandning|vegansk|bit\b",
        r"grana|pecorino|vegetabil|olja|kryddor"),
    # Salt-brined dill cucumbers; mass includes brine.
    ("saltgurka", "preserved_drained"): (
        r"saltgurk(?:a|or)(?: (?:hel|hela|skivad|skivade|eko|ekologisk))*",
        r"gurka|inlagd|konserv|pickles|skafferi", r"chips|majonnäs|smörgås|relish", r"\bsötningsmedel\b"),
    # Owner request 2026-12-11 ("Varför kommer inte olivoljan"): the reviewed
    # list held ICA, Zeta, Grappolini and Fontana bottles only, so Coop could
    # not cook lasagne al ragù. Plain olive oil by its declared volume. Blends
    # ("Raps- & olivolja") and foods in oil do not match the whole label;
    # spray and flavoured oils are excluded.
    ("olivolja", "as_sold"): (
        r"(?:extra (?:virgin|vergine) )?olivolja(?: (?:extra|virgin|vergine|jungfru|eko|ekologisk|ekologiska|classico|classic|mild|fruktig|fruttato|tradición|tradicion|unfiltered|ofiltrerad|italiensk|spansk|grekisk|kalamata|florens|arbequina|koroneiki|picual|gentile))*",
        r"olja|skafferi", r"spray|citron|chili|vitlök|basilika|tryffel|smaksatt",
        r"rapsolja|solrosolja|arom|citron|chili|vitlök|basilika|tryffel"),
    # Owner request 2026-12-12 (chain survey): plain bottles and spice packs
    # that the reviewed lists held only for Willys and Hemköp. Each by its
    # declared volume or net weight; flavoured, sweetened or ground variants
    # and dressings do not match the whole label.
    ("fisksås", "as_sold"): (
        r"(?:fisksås|fish sauce)(?: (?:fish sauce|fisksås|thai|premium|original|eko|ekologisk))*",
        r"sås|asia|asiat|världen|skafferi", r"dill|pepparrot|söt|sweet|chili|vitlök|lime|vegansk|vegan",
        r"grädde|dill|pepparrot|chili|vitlök"),
    ("äppelcidervinäger", "as_sold"): (
        r"(?:äppelcidervinäger|äppelcider vinäger|äppelvinäger)(?: (?:eko|ekologisk|krav|ofiltrerad|naturell|\d+(?:[,.]\d+)? ?%))*",
        r"vinäger|ättika|skafferi|smaksättare|olja", r"dressing|honung|shot|dryck|kapsl|tablett|gummies",
        r"honung|socker|arom"),
    ("rödvinsvinäger", "as_sold"): (
        r"rödvinsvinäger(?: (?:reserva|eko|ekologisk|\d+(?:[,.]\d+)? ?%))*",
        r"vinäger|ättika|skafferi|smaksättare|olja", r"dressing|balsam|glaze|kräm",
        r"socker|druvmust|arom"),
    ("lagerblad", "dry"): (
        r"(?:krydda )?lagerblad(?: (?:hela|hel|eko|ekologisk|ekologiska|påse|burk|torkade))*",
        r"krydd|skafferi", r"malen|mald|färsk|fryst", r"\bsalt\b|socker"),
    ("garam masala", "dry"): (
        r"garam masala(?: (?:indian spices|eko|ekologisk|påse|burk|krydda|kryddblandning))*",
        r"krydd|skafferi|asia|världen|indi", r"sås|pasta|paste|kit|gryta|marinad|curry",
        # Owner decision 2026-12-13: a little salt and sugar in a bought blend
        # is still garam masala; a filler such as starch or flour is not.
        r"stärkelse|vetemjöl"),
    # Every reviewed cream product is whipping cream; a lactose-free one is
    # still cream. Plant-based, cooking and coffee cream are other products.
    ("grädde", "as_sold"): (
        r"(?:laktosfri )?vispgrädde(?: (?:laktosfri|eko|ekologisk|krav|svensk|\d+(?:[,.]\d+)? ?%|\d+ ?dl))*",
        r"grädde|mejeri|matlagning", r"växt|vegan|havre|soja|kokos|imitation|spray|vispad|ersättning",
        r"vegetabil|palm|socker|kokos|havre|soja"),
    # Supply check 2026-12-30 (the new municipalities, Willys and Hemköp only):
    # the same foods as the reviewed products, under the names other brands use.
    # Plain paneer, also Param's and ICA's name for Apetina's ("Ost Paneer 8% Arla").
    ("paneer", "as_sold"): (
        r"(?:ost )?paneer(?: (?:cheese|ost|original|naturell|eko|ekologisk|arla|\d+(?:[,.]\d+)? ?%))*",
        r"ost|mejeri", r"krydd|marin|tikka|masala|chili|grill|vegan|växt|tofu|spenat|palak|smak|färdig|curry|sås",
        r"\b(?:kryddor|chili|vitlök|olja)\b|stärkelse|vegetabil"),
    # Plain tempeh, whole or diced, as Yipin's reviewed "Tempeh Original Fast Tärnad/vegansk".
    # Smoked, marinated and teriyaki tempeh are other foods.
    ("tempeh", "as_sold"): (
        r"tempeh(?: (?:original|naturell|fast|färsk|helbit|tärnad|tärnad/vegansk|vegansk|eko|ekologisk))*",
        r"vegetari|tofu|tempeh", r"rökt|alspån|marin|teriyaki|bbq|chili|ingefära|curry|smak|krydd|sås",
        r"sirap|ättika|rök|teriyaki|sojasås|socker|ingefära|chili"),
    # Whole fennel seeds on the spice shelf: Kockens "Fänkål Hel", Santa Maria "Fänkålsfrö Hela".
    # Ground fennel, fresh fennel, tea and sausage are other foods.
    ("fänkålsfrön", "dry"): (
        r"(?:fänkål hel|fänkålsfrö(?:n)?(?: hela)?)(?: (?:påse|burk|eko|ekologisk|ekologiska))*",
        r"krydd|skafferi", r"malen|mald|malet|\bte\b|salami|korv|färs|knäcke|klass|frukt|grönt",
        r"\b(?:salt|socker)\b|anis|citrongräs|\bte\b"),
    # Ground Chinese five spice under its English name, as Risberg's reviewed "Five Spice".
    ("femkryddor", "dry"): (
        r"(?:five spice|fem ?kryddor|kinesisk femkrydda)(?: (?:kinesisk stil|chinese|kryddmix|kryddblandning|risberg|påse|burk|eko|ekologisk))*",
        r"krydd|skafferi|asia|asien|världen", r"sås|marinad|paste|kit|nötter|chips|anka|kyckling|fläsk",
        r"\b(?:salt|socker)\b|stärkelse|vetemjöl|glutamat|smakförstärkare"),
    # Cooking wine as Zeta's reviewed bottles. A Swedish grocery sells no wine over 2.25 %,
    # so every "matlagningsvin" on its shelf is the same low-alcohol cooking wine (ICA, Zeta,
    # Garant Eko). Salted or flavoured cooking wine, and alcohol-free wine, are other foods.
    ("vitt matlagningsvin", "as_sold"): (
        r"(?:vitt matlagningsvin|matlagningsvin vitt?)(?: (?:eko|ekologisk|ekologiskt|\d+(?:[,.]\d+)? ?%))*",
        r"vinäger|matlagning|krydd|skafferi|smaksätt", r"alkoholfri|glögg|rött|röd|rosé|marsala|sherry|dryck",
        r"\bsalt\b|socker|arom|druvmust|krydd"),
    ("rött matlagningsvin", "as_sold"): (
        r"(?:rött matlagningsvin|matlagningsvin (?:rött|röd))(?: (?:eko|ekologisk|ekologiskt|\d+(?:[,.]\d+)? ?%))*",
        r"vinäger|matlagning|krydd|skafferi|smaksätt", r"alkoholfri|glögg|vitt?\b|rosé|marsala|sherry|dryck",
        r"\bsalt\b|socker|arom|druvmust|krydd"),
    # P.A.N. precooked white maize flour; City Gross names the reviewed bag "Majsmjöl Vitt
    # Fint" and Adelina's raw "Majsmjöl Vit" looks the same, so the declaration must say
    # precooked (a missing declaration refuses: the lookahead matches the empty text).
    ("förkokt vitt majsmjöl", "dry"): (
        r"(?:majsmjöl vitt? fint|majsmjöl vitt?|förkokt vitt majsmjöl|harina p\.?a\.?n\.?(?: blanca)?)",
        r"mjöl|skafferi|bak", r"gult|gul\b|polenta|grov|masa|tortilla|ströbröd|glutenfri mix|mix",
        r"^(?!.*förkok)|socker|\bsalt\b|stärkelse"),
    # Santa Maria's ground ancho, as the reviewed "Chili Ancho Burk" (City Gross leaves out
    # "Burk"). Whole dried ancho in a bag or on the produce shelf is another food.
    ("anchochili", "dry"): (
        r"chili ancho(?: (?:burk|mald|malen))*",
        r"krydd|skafferi", r"torkad|\bhel\b|hela|klass|frukt|grönt|flakes|flingor",
        r"\bsalt\b|socker|vitlök|spiskummin|oregano"),
    # Shelled roasted unsalted peanuts, as Estrella's reviewed "Jordnötter Rostade Osaltade":
    # City Gross calls the bag "Jordnötter Rostade", Willys sells "Jordnötter Osaltade" roasted
    # in oil (owner decision 2026-12-13). The declaration must name the peanuts and no salt.
    ("rostade jordnötter", "as_sold"): (
        r"jordnötter (?:rostade(?: osaltade)?|osaltade)",
        r"nöt|snacks|godis|skafferi|bak", r"\bsalt|chili|honung|dragera|choklad|fågel|säck|djur|smör|bågar|ringar",
        r"^(?!.*jordnöt)|\bsalt\b|stärkelse|socker|krydd|arom|honung|chili|glukos"),
    # Candied orange peel as Dr. Oetker's reviewed "Apelsinskal Kanderat" (ICA calls the same
    # 100 g bag "Apelsinskal Dr. Oetker"). Dried grated peel and candied citron (suckat) are other foods.
    ("kanderade apelsinskal", "as_sold"): (
        (r"(?:kanderade? |kanderat )apelsinskal(?: (?:hackade?|eko))*"
         r"|apelsinskal (?:kanderade?|kanderat)(?: (?:hackade?|eko))*|apelsinskal dr\.? ?oetker"),
        r"bak|mjöl|skafferi|tårt", r"rivet|riven|torkat|malet|mald|choklad|doppade|krydd|suckat|cedrat",
        r"choklad|kakao|cedrat"),
    # Owner request 2027-01-01 (blocked ingredients before the release). The
    # names, shelves and declarations were read in every Coop, Willys and Hemköp
    # catalogue on the beta; see docs/reviews/blocked-ingredients-20270101.
    # Whole Padrón peppers; only the stalk is left, so the package weight is used.
    ("padrónpaprika", "raw_edible"): (
        r"(?:padr[oó]n ?paprika|(?:paprika|peppar) padr[oó]n)(?: (?:eko|ekologisk|grön|gröna|klass [12]))*",
        r"frukt|grönt|paprika|färska örter", r"fryst|inlagd|konserv|krydd|chips|snack|grillad|olja",
        r"\b(?:salt|olja|ättika|vinäger)\b"),
    # Hulled millet grains ("Ekologisk hirs, skalad"); not flakes or flour.
    ("hirs", "dry"): (
        r"(?:glutenfri )?hirs(?:gryn)?(?: (?:hel|skalad|eko|ekologisk|krav|glutenfri))*",
        r"gryn|matvete|couscous|skafferi|mjöl", r"fågel|husdjur|barn", r"flingor|mjöl|salt|socker"),
    # Plain cultured milk sold by the litre; packs in grams are estimated below.
    ("filmjölk", "as_sold"): (
        PLAIN_FILMJOLK, r"fil|mejeri", r"frukt|dryck", r"socker|frukt|bär|arom|sylt|honung|vanilj"),
    # Fresh blue mussels in their shells. Frozen ones are cooked already.
    ("musslor", "as_sold"): (
        r"(?:färska |levande )?blåmusslor(?: (?:färska|levande|i nät|med skal))*",
        r"fisk|skaldjur", r"fryst|konserv|färdig|sås|kokt", r"utan skal|kokt|rökt|salt|olja|vatten|sås"),
    ("fläsklever", "raw_edible"): (
        r"(?:gris|fläsk)lever(?: (?:i bit|bit|i skivor|skivad|färsk|sverige|svensk))*",
        r"kött|fläsk|inälv", r"pastej|korv|husdjur|hund|katt", r"salt|krydd|lök|pastej"),
    # Dry foods for the recipes that used to ask for them ready-cooked.
    ("gröna mungbönor", "dry"): (
        r"(?:gröna |torkade )*mungbönor(?: (?:gröna|torkade|hela|eko|ekologisk|ekologiska))*",
        r"linser|bönor|baljväxt|skafferi", r"grodd|fryst|konserv|kokt|krossa|delade|burgare", r"vatten|salt|kokt"),
    ("svarta linser", "dry"): (
        (r"(?=.*(?:beluga|svarta))(?:(?:svarta|torkade) )*(?:beluga ?)?linser"
         r"(?: (?:svarta|beluga|torkade|eko|ekologisk|ekologiska))*"),
        r"linser|bönor|baljväxt|skafferi", r"fryst|konserv|kokt|färdig|röda|gröna|sallad|soppa", r"vatten|salt|kokt"),
    ("kaffe", "dry"): (
        r"(?:[\w&!.'’ -]+ )?bryggkaffe(?: [\w&!.'’ -]+)?",
        r"kaffe|skafferi", r"koffeinfri|hela bönor|kapsel|kapslar|snabb|cold|koncentrat|arom|vanilj|hasselnöt|choklad|karamell",
        r"arom|socker|mjölk|cikoria"),
    # The whole fish with skin and bones; the recipe cleans it. Seasoned fillets are another food.
    ("hel varmrökt makrill", "as_sold"): (
        r"(?:hel )?varmrökt makrill(?: hel)?", r"fisk|makrill|rökt", r"filé|konserv|tomat|pastej",
        r"socker|peppar|vitlök|dill|paprika|olja|tomat"),
}
# Ready-cooked pulses are sold under the same plain name in cartons of 380–400 g.
# A dry row therefore needs a declaration, or a bag too large to be one of them.
DRY_PULSES = {("gröna mungbönor", "dry"), ("svarta linser", "dry")}
UNDECLARED_DRY_PULSE_GRAMS = 450.0
# These are also sold by approximate weight ("ca 350 g"). The estimate is the
# store's own; it is planned only where the person's list allows estimates.
APPROXIMATE_PACKAGES = {("musslor", "as_sold"), ("fläsklever", "raw_edible"), ("hel varmrökt makrill", "as_sold")}


# Dry goods, plain foods and cured mixtures are matched by the same label,
# shelf, composition and exact-package gates as definition-only rows.
PACKAGE_WEIGHT_KINDS = {"definition_only", "dairy", "dry", "plain", "mixture"}


def _package_label(product):
    return " ".join(re.sub(r"\b\d+(?:[,.]\d+)?\s*(?:kg|g|ml|cl|l)\b", "", product.name.casefold()).split())


def package_weight_alternative(row, product, fact=None):
    entry = PACKAGE_WEIGHT_IDENTITIES.get((row["name"], row["form"]))
    # Grams for solids; a liquid (olive oil) by its declared millilitres.
    if entry is None or row["kind"] not in PACKAGE_WEIGHT_KINDS or row["unit"] not in {"g", "ml"}:
        return False
    pattern, shelf, excluded, composition_excluded = entry
    label = _package_label(product)
    category = (getattr(product, "category", None) or "").casefold()
    if re.search(excluded, label) or re.search(excluded, category) or not re.search(shelf, category + " " + label):
        return False
    if not re.fullmatch(pattern, label):
        return False
    composition = " ".join(fact.ingredients).casefold().split("kan innehålla")[0] if fact else ""
    if re.search(composition_excluded, composition):
        return False
    if ((row["name"], row["form"]) in DRY_PULSES and not composition.strip()
            and (product.package_quantity or 0) < UNDECLARED_DRY_PULSE_GRAMS):
        return False
    if fact is not None:
        from app.services.complete_recipes import identity_conflicts
        from app.services.official_product_facts import _mass_blocking

        if _mass_blocking(fact.conflicts) or identity_conflicts(fact):
            return False
    sold_as = (getattr(product, "sale_model", None), getattr(product, "quantity_confidence", None))
    return (product.purchase_terms is None and product.package_unit == product.usable_unit == row["unit"]
            and bool(product.usable_quantity) and product.usable_quantity == product.package_quantity
            and (sold_as == ("fixed_package", QuantityConfidence.EXACT)
                 or (sold_as == ("variable_weight_package", QuantityConfidence.ESTIMATED)
                     and (row["name"], row["form"]) in APPROXIMATE_PACKAGES)))


def _chain(store_id):
    parts = (store_id or "").split(":")
    return parts[1] if len(parts) > 2 and parts[0] == "context" else None


# Willys, Hemköp and City Gross publish the same article codes ("101083881_ST")
# for the same product. Owner report 2026-11-20: reviews made at City Gross or
# Hemköp Malmö left Lund (no City Gross) without products. One article code
# therefore identifies the product in all three chains; name, brand and
# package are still compared, the chains' own category trees are not.
ARTICLE_FAMILIES = {"willys": "axfood", "hemkop": "axfood", "citygross": "axfood"}


def _article_family(store_id):
    chain = _chain(store_id)
    return ARTICLE_FAMILIES.get(chain, chain)


def _articles(product, fact):
    """Retailer article ids of this exact product: its own provenance (unless
    that id is a flyer advertisement, not an article) and facts bound to this
    product and snapshot. Owner decision 2026-11-07: an article id identifies
    the same product in every store of the chain."""
    provenance = getattr(product, "source_provenance", None)
    found = set()
    article = getattr(provenance, "retailer_product_id", None) if provenance else None
    namespace = getattr(provenance, "retailer_id_namespace", None) or ""
    if article and not namespace.endswith("flyer-document-ad"):
        found.add(article)
    if (fact is not None and provenance is not None
            and getattr(fact, "source_product_id", None) == product.product_id
            and getattr(fact, "source_snapshot_id", None) == provenance.source_snapshot_id
            and getattr(fact, "retailer_product_id", None)):
        found.add(fact.retailer_product_id)
    return found


def same_chain_article(evidence, product, fact):
    return bool(evidence.get("retailer_product_id") and _chain(product.store_id)
                and _article_family(product.store_id) == _article_family(evidence["store_id"])
                and evidence["retailer_product_id"] in _articles(product, fact))


# Owner decision 2026-12-12: stores sell leek, spring onion, beetroot, fennel and
# mint by the gross weight of a piece, bunch or bag, while recipes weigh the
# trimmed vegetable. The package weight times the edible part in
# Matvaretabellen is used, and is always an estimate. Only a fresh-produce
# shelf and a label that says nothing but the food qualifies.
FRESH_PRODUCE_PATH = Path(__file__).parents[1] / "data/nutrition/fresh-produce-edible-20261212.json"
FRESH_PRODUCE_LABELS = {"purjolök": r"purjolök", "salladslök": r"salladslök", "rödbeta": r"rödbet(?:a|or)",
                        "fänkål": r"fänkål", "mynta": r"mynta",
                        # The reviewed green chili is jalapeño (owner request 2026-12-15).
                        "grön chili": r"(?:grön jalapeño|jalapeño grön)",
                        # A named variety is still an apple (owner decision 2026-12-12, "liknande").
                        "äpple": r"äpple(?:n)?(?: (?:granny smith|golden delicious|golden|pink lady|royal gala|gala|"
                                 r"jonagold|aroma|ingrid marie|red delicious|elstar|kanzi|fuji|braeburn|"
                                 r"cripps pink|cosmic crisp|jazz|cox orange|olika sorter|svenska|röda|gröna|gula|stora|små))*",
                        # Owner request 2027-01-01. The peel is counted away; how ripe a
                        # plantain is, is seen in the shop and never in the price list.
                        "vattenmelon": r"(?:vattenmelon|melon vatten)(?: (?:mini|kärnfri|röd|hel|delad))*",
                        "matbanan": r"(?:mat|kok)banan(?:er)?(?: gröna?)?"}
# One product, two authored names: the recipe says how ripe it should be.
_SAME_PRODUCE = {"grön matbanan": "matbanan"}
# Another recipe weighs the whole plantain with its peel ("kokbanan med skal"),
# so its edible weight is only used for a row that asks for the peeled fruit.
_EDIBLE_ONLY_FOR = {"matbanan": {"matbanan", "grön matbanan"}}
_FRESH_PRODUCE_WORDS = (r"(?: (?:st|ca|eko|ekologisk|ekologiska|krav|klass [12]|knippe|bunt|i bunt|svensk|svenska|sverige|"
                        r"import|ica(?: i(?: love(?: eco)?)?)?))*")
# Coop names the produce shelf itself; the other chains nest it under fruit and vegetables.
_FRESH_PRODUCE_SHELF = re.compile(
    r"^frukt (?:&|och) grönt\b|^(?:lök|kål|övriga rotfrukter|övriga grönsaker|färska örter & smaksättare|"
    r"melon|banan|övrig exotisk frukt)$")
# The picked-leaf recipe input has its own measured preparation.
_LEAF_ONLY_KEYS = {"intake_all_3f61df003596"}


@lru_cache(maxsize=1)
def fresh_produce_fractions():
    foods = json.loads(FRESH_PRODUCE_PATH.read_bytes())["foods"]
    return {name: food["edible_percent"] / 100 for name, food in foods.items()}


def fresh_produce_usable(product, fact=None):
    """(food, estimated edible grams) of a plain fresh vegetable, else None."""
    if (getattr(product, "sale_model", None) not in {"fixed_package", "variable_weight_package"}
            or getattr(product, "purchase_terms", None) is not None or getattr(product, "package_unit", None) != "g"
            or not getattr(product, "package_quantity", None) or getattr(product, "source_provenance", None) is None):
        return None
    # Facts from another collection say nothing about this product.
    if fact is not None and (fact.source_product_id != product.product_id
                             or fact.source_snapshot_id != product.source_provenance.source_snapshot_id):
        return None
    category = " ".join((getattr(product, "category", None) or "").casefold().split())
    if not _FRESH_PRODUCE_SHELF.search(category):
        return None
    label = _package_label(product)
    name = next((name for name, pattern in FRESH_PRODUCE_LABELS.items()
                 if re.fullmatch(pattern + _FRESH_PRODUCE_WORDS, label)), None)
    # A pot or a source error, as for the other fresh herbs.
    if name is None or name == "mynta" and product.package_quantity > FRESH_HERB_MAX_GRAMS:
        return None
    if fact is not None:
        from app.services.complete_recipes import identity_conflicts
        from app.services.official_product_facts import _mass_blocking

        composition = " ".join(fact.ingredients).casefold().split("kan innehålla")[0]
        if (_mass_blocking(fact.conflicts) or identity_conflicts(fact)
                or re.search(r"\b(?:salt|socker|olja|smör|ättika|vinäger|vatten|lag)\b", composition)):
            return None
    return name, round(product.package_quantity * fresh_produce_fractions()[name], 8)


# Owner decision 2026-12-13: lime and lemon juice may be bought as the fruit
# and squeezed. Juice per gram of whole fruit is Matvaretabellen's edible part
# times USDA's juice yield per fruit, always an estimate.
CITRUS_JUICE_PATH = Path(__file__).parents[1] / "data/nutrition/citrus-juice-yield-20261213.json"
_CITRUS_WORDS = r"(?: (?:eko|ekologisk|ekologiska|klass [12]|ca|ica|styck|i nät|nät|\d+-?p(?:ack)?|\d+ ?st))*"
CITRUS_FRUIT_LABELS = {"limejuice": r"(?:ica )?(?:eko )?(?:lime|limefrukt|limefrukter)" + _CITRUS_WORDS,
                       "citronjuice": r"(?:ica )?(?:eko )?(?:citron|citroner)" + _CITRUS_WORDS}


@lru_cache(maxsize=1)
def citrus_juice_fractions():
    juices = json.loads(CITRUS_JUICE_PATH.read_bytes())["juices"]
    return {name: juice["ml_per_g_whole_fruit"] for name, juice in juices.items()}


def fresh_citrus_juice(product, fact=None):
    """(juice, estimated ml) when a plain fresh lime or lemon is squeezed, else None."""
    if (getattr(product, "sale_model", None) not in {"fixed_package", "variable_weight_package"}
            or getattr(product, "purchase_terms", None) is not None or getattr(product, "package_unit", None) != "g"
            or not getattr(product, "package_quantity", None) or getattr(product, "source_provenance", None) is None):
        return None
    if fact is not None and (fact.source_product_id != product.product_id
                             or fact.source_snapshot_id != product.source_provenance.source_snapshot_id):
        return None
    category = " ".join((getattr(product, "category", None) or "").casefold().split())
    if not re.search(r"frukt|grönt|citrus|citron & lime", category) or re.search(r"torkad|juice|dryck|skafferi|fryst|konserv", category):
        return None
    label = _package_label(product)
    name = next((name for name, pattern in CITRUS_FRUIT_LABELS.items() if re.fullmatch(pattern, label)), None)
    if name is None:
        return None
    if fact is not None:
        from app.services.complete_recipes import identity_conflicts
        from app.services.official_product_facts import _mass_blocking

        composition = " ".join(fact.ingredients).casefold().split("kan innehålla")[0]
        if _mass_blocking(fact.conflicts) or identity_conflicts(fact) or re.search(r"\b(?:socker|salt|olja|vatten|sirap)\b", composition):
            return None
    return name, round(product.package_quantity * citrus_juice_fractions()[name], 8)


def squeezed_citrus(canonical, product, fact=None):
    """The projected product is fresh fruit whose estimated juice is the requested juice."""
    juice = fresh_citrus_juice(product, fact)
    return bool(juice and juice[0] == canonical and getattr(product, "usable_unit", None) == "ml"
                and getattr(product, "quantity_confidence", None) == QuantityConfidence.ESTIMATED
                and getattr(product, "usable_quantity", None) == juice[1])


def frozen_chili_recipe(recipe):
    """The method weighs the chili frozen, with its thaw liquid."""
    return any(re.search(r"frys", step.casefold()) and re.search(r"jalapeñ|chili", step.casefold())
               for text in getattr(recipe, "instructions", None) or ()
               for step in re.split(r"(?<=[.!])\s+", text))


def fresh_produce_alternative(row, product, fact=None):
    if (row["form"] != "raw_edible" or row["unit"] != "g" or row["kind"] != "definition_only"
            or row["requirements"][0].removeprefix("pack:") in _LEAF_ONLY_KEYS):
        return False
    return (product.usable_unit == "g" and product.quantity_confidence == QuantityConfidence.ESTIMATED
            and fresh_produce_usable(product, fact) == (_SAME_PRODUCE.get(row["name"], row["name"]),
                                                        product.usable_quantity))


# Owner request 2027-01-01: coconut oil is sold by the millilitre and weighed in
# the recipe; cultured milk mostly the other way round. The food's own weight per
# decilitre in Matvaretabellen joins them, always as an estimate. Hardened
# coconut fat ("Kokosfett") is another product and never counts as the oil.
VOLUME_MASS_PATH = Path(__file__).parents[1] / "data/nutrition/volume-mass-20270101.json"
VOLUME_MASS_RULES = {
    "kokosolja": ((r"(?:(?:virgin|neutral|kallpressad|ekologisk|eko) )*kokosolja"
                   r"(?: (?:virgin|neutral|kallpressad|ekologisk|eko|smak- & doftfri|doftfri))*"),
                  r"olja|skafferi|matfett", r"hår|hud|kropp|hälsa|kost", r"härdat|raps|solros|palm|arom|mct"),
    "filmjölk": (PLAIN_FILMJOLK, r"fil|mejeri", r"frukt|dryck", r"socker|frukt|bär|arom|sylt|honung|vanilj")}


@lru_cache(maxsize=1)
def volume_mass_foods():
    return json.loads(VOLUME_MASS_PATH.read_bytes())["foods"]


def volume_mass_usable(product, fact=None):
    """(food, estimated quantity, unit) of a plain food sold in the other unit, else None."""
    if (getattr(product, "sale_model", None) != "fixed_package" or getattr(product, "purchase_terms", None) is not None
            or not getattr(product, "package_quantity", None) or getattr(product, "source_provenance", None) is None):
        return None
    if fact is not None and (fact.source_product_id != product.product_id
                             or fact.source_snapshot_id != product.source_provenance.source_snapshot_id):
        return None
    label, category = _package_label(product), (getattr(product, "category", None) or "").casefold()
    for name, (pattern, shelf, other_shelf, composition_excluded) in VOLUME_MASS_RULES.items():
        food = volume_mass_foods()[name]
        if (product.package_unit != food["sold_in"] or not re.fullmatch(pattern, label)
                or not re.search(shelf, category) or re.search(other_shelf, category)):
            continue
        if fact is not None:
            from app.services.complete_recipes import identity_conflicts
            from app.services.official_product_facts import _mass_blocking

            composition = " ".join(fact.ingredients).casefold().split("kan innehålla")[0]
            if (_mass_blocking(fact.conflicts) or identity_conflicts(fact)
                    or re.search(composition_excluded, composition)):
                return None
        grams_per_ml = food["g_per_dl"] / 100
        quantity = product.package_quantity * (grams_per_ml if food["used_in"] == "g" else 1 / grams_per_ml)
        return name, round(quantity, 8), food["used_in"]
    return None


def volume_mass_alternative(row, product, fact=None):
    return (row["form"] == "as_sold" and row["kind"] == "definition_only"
            and getattr(product, "quantity_confidence", None) == QuantityConfidence.ESTIMATED
            and product.usable_unit == row["unit"]
            and volume_mass_usable(product, fact) == (row["name"], product.usable_quantity, row["unit"]))


def compatible(key, product, fact=None):
    row = entries().get(key)
    if row is None:
        return False
    if (fresh_herb_alternative(row, product, fact) or package_weight_alternative(row, product, fact)
            or fresh_produce_alternative(row, product, fact) or volume_mass_alternative(row, product, fact)):
        return True
    if (row["name"] == "grönsaksfond" and row["form"] == "as_sold" and row["unit"] == "ml"
            and product.usable_unit == "ml" and product.usable_quantity == product.package_quantity):
        # Owner request 2026-11-26: a liquid Touch of Taste concentrate whose
        # manufacturer states the dilution, in any store (stock_concentrate).
        from app.services.stock_concentrate import identity as concentrate

        if concentrate(product, fact) is not None:
            return True
    if row["kind"] == "definition_only":
        return reviewed_definition(row, product, fact) or declared_definition(row, product, fact)
    if fact is not None and row["kind"] in {"plain", "dry"}:
        composition = " ".join(fact.ingredients).casefold().split("kan innehålla")[0]
        excluded = r"\b(?:salt|socker|olja|smör|sirap|sugar|oil)\b"
        if re.search(excluded, composition) or (row["kind"] == "dry" and "vatten" in composition):
            return False
    # GTIN alone cannot hide a changed label, unit or package. Snapshot, price,
    # source qualification, edible forms and personal facts remain live gates.
    def identity(evidence):
        if evidence.get("gtin"):
            return str(getattr(product, "gtin", "")) == evidence["gtin"]
        provenance = getattr(product, "source_provenance", None)
        if same_chain_article(evidence, product, fact):
            # The retailer article id is the global identity that lets a
            # reviewed link survive a new collection and apply in every store
            # of the chain. It must come from this product's own provenance or
            # from facts bound to this exact product and snapshot; never from
            # its name. Name, brand and package are still compared below.
            return True
        return (product.product_id == evidence["product_id"] and product.store_id == evidence["store_id"]
                and provenance is not None and provenance.source_snapshot_id
                == evidence["source_provenance"]["source_snapshot_id"])

    return any(identity(evidence)
               and _search_text(product.name) == _search_text(evidence["name"])
               and _search_text(getattr(product, "brand", None) or "") == _search_text(evidence.get("brand") or "")
               and product.package_unit == evidence["package_unit"]
               and product.package_quantity == evidence["package_quantity"]
               and product.usable_unit == row["unit"]
               and product.usable_quantity == product.package_quantity
               and getattr(product, "quantity_confidence", None) == evidence.get("quantity_confidence", "exact")
               for evidence in row["evidence"])


# Composition of a link reviewed while the store published no ingredient list.
UNDECLARED_COMPOSITION = "b0e7b46e22f689bdb85a2ce14897b8ee7a968b529bac95ac593aa149c2979b9e"


def first_declaration(evidence, fact):
    """Owner report 2026-11-20: since declarations are collected with the
    products (2026-11-16), links reviewed without a declaration stopped
    matching, so olive oil, fish sauce and 38 more inputs had no product in
    Lund or Malmö. The review approved identity, form and quantity only. A
    declaration that appears later on the same article, name, brand, category
    and package is not changed content; allergy and exclusion gates still read
    it. A link reviewed against a declaration still needs that declaration."""
    if evidence.get("composition_sha256") != UNDECLARED_COMPOSITION or not fact.ingredients:
        return False
    # A link whose quantity review read a declaration knows the food's content.
    quantity = evidence.get("quantity") or {}
    return not (quantity.get("declared_ingredients") or quantity.get("label_source"))


REREVIEW_PATH = Path(__file__).parents[1] / "data/ingredients/composition-rereviews-20261120.json"


@lru_cache(maxsize=1)
def composition_rereviews():
    """Reviewed pin -> current declarations re-reviewed as the same food.

    Each accepted declaration is stored with its full text and checked here
    against its hash, so a changed text needs a new review."""
    if not REREVIEW_PATH.exists():
        return {}
    result = {}
    for item in json.loads(REREVIEW_PATH.read_text(encoding="utf-8"))["rereviews"]:
        for accepted in item["accepted"]:
            value = {"ingredients": accepted["ingredients"], "ingredients_complete": accepted["ingredients_complete"],
                     "ingredient_evidence_kind": accepted["ingredient_evidence_kind"]}
            digest = hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            if digest != accepted["composition_sha256"] or not accepted.get("review"):
                raise ValueError(f"composition re-review {accepted['composition_sha256']} does not match its text")
            result.setdefault(item["pin"], set()).add(digest)
    return {pin: frozenset(values) for pin, values in result.items()}


def composition_signature(fact):
    """Reviewed composition, independent of a catalogue's price generation.

    The caller separately verifies the current fact's product/snapshot binding.
    A new price document or UUID must not invalidate identical food content.
    """
    value = {name: getattr(fact, name, None) for name in (
        "ingredients", "ingredients_complete", "ingredient_evidence_kind")}
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def same_label(evidence, product, global_identity=False):
    """The reviewed label. A product identified by GTIN or article code keeps
    its identity when a chain re-cases the brand ("GALBANI" -> "Galbani") or
    moves it in its own category tree, and Willys, Hemköp and City Gross each
    write their own (owner report 2026-11-20). Name and brand are compared
    without case or marks, the package exactly. A renamed product still needs
    review; a source-scoped link (no GTIN or article) stays exact."""
    if not global_identity:
        return not any(getattr(product, field, None) != evidence.get(field)
                       for field in ("name", "brand", "category", "package_quantity", "package_unit", "sale_model"))
    same_brand = _search_text(getattr(product, "brand", None) or "") == _search_text(evidence.get("brand") or "")
    same_name = _search_text(product.name) == _search_text(evidence["name"])
    # A fresh-produce yield belongs to the produce shelf; there the category
    # is part of the identity (a product moved to dairy is another food).
    if (evidence.get("identity_basis") == "whole_fresh_produce"
            and getattr(product, "category", None) != evidence.get("category")
            and (_chain(product.store_id) == _chain(evidence["store_id"])
                 or not re.search(r"frukt|grönt|grönsak", (getattr(product, "category", None) or "").casefold()))):
        return False
    return (same_brand and same_name
            and all(getattr(product, field, None) == evidence.get(field)
                    for field in ("package_quantity", "package_unit", "sale_model")))


@lru_cache(maxsize=1)
def _article_gtins():
    """GTINs recorded by any review of an article; a City Gross product with another is another product."""
    found = {}
    for row in entries().values():
        for evidence in (*row.get("reviewed_links", ()), *row.get("evidence", ())):
            if evidence.get("retailer_product_id") and evidence.get("gtin"):
                found.setdefault(evidence["retailer_product_id"], set()).add(evidence["gtin"])
    return found


def _review_identity(evidence, product, fact):
    provenance = getattr(product, "source_provenance", None)
    original = evidence.get('source_provenance', {})
    # Stable, exact food identity; the live price, qualification and request
    # scope remain downstream gates. Unidentified rows retain the snapshot and
    # store gate; a GTIN or retailer article identifies the product in every
    # store of the same chain (owner decision 2026-11-07).
    if evidence.get('gtin'):
        identified = evidence['gtin'] == getattr(product, 'gtin', None)
        global_identity = True
    elif evidence.get('retailer_product_id'):
        identified = same_chain_article(evidence, product, fact)
        global_identity = True
    else:
        identified = (evidence['product_id'] == product.product_id and provenance
                      and evidence['source_snapshot_id'] == provenance.source_snapshot_id)
        global_identity = False
    same_store = evidence["store_id"] == product.store_id
    same_chain = _chain(evidence["store_id"]) is not None and _chain(evidence["store_id"]) == _chain(product.store_id)
    other_chain = (global_identity and not same_chain and _chain(product.store_id) is not None
                   and (evidence.get("gtin") or _article_family(evidence["store_id"]) == _article_family(product.store_id)))
    store_fields = ('source_provider', 'source_channel', 'source_role')
    if not other_chain:
        store_fields += ('chain', 'price_context', 'retailer_id_namespace')
    if not global_identity or same_store:
        store_fields += ('provider_store_id',)
    if (not provenance or not evidence.get("review") or not evidence.get("source_sha256")
            or not (same_store or (global_identity and (same_chain or other_chain)))
            or not identified
            or any(getattr(provenance, field, None) != original.get(field) for field in store_fields)
            # Willys and Hemköp rows carry no GTIN; a City Gross review may. City Gross
            # also publishes one for an article reviewed at Willys or Hemköp: there the
            # article is the identity (supply check 2026-12-30, owner decision 2026-11-20).
            or ((evidence.get("gtin") or None) != (getattr(product, "gtin", None) or None)
                and not (other_chain and evidence.get("gtin") and not getattr(product, "gtin", None))
                and not (other_chain and _chain(product.store_id) == "citygross"
                         and not evidence.get("gtin") and evidence.get("retailer_product_id")
                         and not _article_gtins().get(evidence["retailer_product_id"], set())
                         - {getattr(product, "gtin", None)}))
            or not same_label(evidence, product, global_identity)):
        return False
    if fact is not None:
        from app.services.complete_recipes import identity_conflicts
        from app.services.official_product_facts import _mass_blocking

        if (_mass_blocking(fact.conflicts) or identity_conflicts(fact)
                or fact.source_product_id != product.product_id
                or fact.source_snapshot_id != provenance.source_snapshot_id):
            return False
    if evidence.get("composition_sha256"):
        return bool(fact and fact.source_product_id == product.product_id
                    and fact.source_snapshot_id == provenance.source_snapshot_id
                    and (composition_signature(fact) == evidence["composition_sha256"]
                         or first_declaration(evidence, fact)
                         or composition_signature(fact) in composition_rereviews().get(evidence["composition_sha256"], ())))
    return (evidence.get("identity_basis") == "whole_fresh_produce"
            and not (fact and fact.ingredients))


def reviewed_definition(row, product, fact):
    """Independent identity/form and quantity review; no personal fact approval."""
    for proof in row.get("reviewed_links", ()):
        if not _review_identity(proof, product, fact):
            continue
        quantity = proof["quantity"]
        if (quantity["unit"] == row["unit"] == product.usable_unit
                and quantity["usable_quantity"] == product.usable_quantity
                and quantity["confidence"] == product.quantity_confidence
                and quantity["basis"] == row["form"]):
            return True
    return False


def reviewed_drained_quantity(canonical, form, requirements, product, fact):
    """A source-bound declared drained mass can also live in the review registry."""
    for requirement in requirements:
        row = entries().get(requirement.removeprefix('pack:'), {})
        if row.get('name') != canonical or row.get('form') != form:
            continue
        for proof in row.get('reviewed_links', ()):
            quantity = proof['quantity']
            if quantity.get('method') == 'reviewed_source_already_drained_mass_v1':
                source, label = quantity.get('source', {}), quantity.get('label_source', {})
                if (quantity.get('form_evidence_location') == 'review_registry'
                        and quantity.get('source_quantity_basis') == 'declared_drained'
                        and _review_identity(proof, product, fact)
                        and product.sale_model == 'fixed_package' and product.purchase_terms is None
                        and product.package_unit == product.usable_unit == quantity['unit'] == 'g'
                        and 0 < quantity.get('declared_drained_quantity', 0)
                        == quantity['usable_quantity'] == product.usable_quantity == product.package_quantity
                        <= quantity.get('declared_net_quantity', 0)
                        and quantity['basis'] == form and form in {'preserved_drained', 'cooked_drained'}
                        and product.quantity_confidence == quantity['confidence'] == 'exact'
                        and all(s.get('sha256') and s.get('url')
                                and s.get('evidence_kind') == 'reviewed_manufacturer_drained_mass'
                                and s.get('declared_net_g') == quantity['declared_net_quantity']
                                and s.get('declared_drained_g') == quantity['declared_drained_quantity']
                                for s in (source, label))):
                    return True
                continue
            if (quantity.get('method') == 'reviewed_declared_drained_mass_v1'
                    and quantity.get('form_evidence_location') == 'review_registry'
                    and _review_identity(proof, product, fact)
                    and product.sale_model == 'fixed_package' and product.purchase_terms is None
                    and product.package_unit == product.usable_unit == quantity['unit'] == 'g'
                    and quantity.get('declared_net_quantity') == product.package_quantity
                    and 0 < quantity['usable_quantity'] == product.usable_quantity <= product.package_quantity
                    and quantity['basis'] == form and form in {'preserved_drained', 'cooked_drained'}
                    and product.quantity_confidence == quantity['confidence'] == 'exact'
                    and quantity.get('source', {}).get('sha256')
                    and quantity.get('label_source', {}).get('sha256')):
                return True
    return False


@lru_cache(maxsize=1)
def _quantity_reviews():
    result = {}
    for row in entries().values():
        for proof in row.get("reviewed_links", ()):
            if proof["quantity"].get("method") in {
                "usda_sr28_refuse_v1", "matvaretabellen_edible_fraction_v1",
                "reviewed_declared_drained_mass_v1",
                "reviewed_declared_piece_count_v1",
            }:
                # Global identities are looked up per chain; _review_identity
                # still checks the exact product, label and package.
                key = (('gtin', _chain(proof['store_id']), proof['gtin']) if proof.get('gtin')
                       else ('article', _chain(proof['store_id']), proof['retailer_product_id'])
                       if proof.get('retailer_product_id') else ('product', proof['store_id'], proof['product_id']))
                result.setdefault(key, []).append(proof)
    return result


def project_reviewed_quantity(product, fact, *, allow_estimates=False, required_unit=None, ingredient=None):
    """Project reviewed usable quantity; retain gross package and source time.

    Declared drained contents are exact; population edible yields need consent.
    Every review retains the exact source product, context and gross package.
    ``ingredient`` is the recipe row's own name, where the row decides the form.
    """
    if allow_estimates and required_unit == "ml":
        juice = fresh_citrus_juice(product, fact)
        if juice:
            return product.model_copy(update={"usable_quantity": juice[1], "usable_unit": "ml",
                                              "quantity_confidence": QuantityConfidence.ESTIMATED})
    if allow_estimates and required_unit in {"g", "ml"}:
        converted = volume_mass_usable(product, fact)
        if converted and converted[2] == required_unit:
            return product.model_copy(update={"usable_quantity": converted[1], "usable_unit": required_unit,
                                              "quantity_confidence": QuantityConfidence.ESTIMATED})
    if required_unit not in {"g", "st"}:
        return product
    if allow_estimates and required_unit == "g":
        produce = fresh_produce_usable(product, fact)
        if produce and ingredient in _EDIBLE_ONLY_FOR.get(produce[0], {ingredient}):
            return product.model_copy(update={"usable_quantity": produce[1], "usable_unit": "g",
                                              "quantity_confidence": QuantityConfidence.ESTIMATED})
        grams = creme_fraiche_grams(product)
        if grams:
            return product.model_copy(update={"usable_quantity": grams, "usable_unit": "g",
                                              "quantity_confidence": QuantityConfidence.ESTIMATED})
        grams = herb_bundle_grams(product)
        if grams:
            return product.model_copy(update={"sale_model": "fixed_package", "package_quantity": grams,
                                              "package_unit": "g", "usable_quantity": grams, "usable_unit": "g",
                                              "quantity_confidence": QuantityConfidence.ESTIMATED})
    chain = _chain(product.store_id)
    keys = [('gtin', chain, getattr(product, 'gtin', None)),
            *(('article', chain, article) for article in sorted(_articles(product, fact))),
            ('product', product.store_id, product.product_id)]
    proofs = [proof for key in keys for proof in _quantity_reviews().get(key, ())]
    for proof in proofs:
        q = proof["quantity"]
        if q.get('method') == 'reviewed_declared_piece_count_v1':
            quantity = q.get('usable_quantity')
            source = q.get('source', {})
            if (required_unit == 'st' and _review_identity(proof, product, fact)
                    and fact is not None and fact.ingredients_complete
                    and product.sale_model == 'fixed_package' and product.package_unit == 'g'
                    and product.quantity_confidence == 'exact' and product.purchase_terms is None
                    and q.get('confidence') == 'exact' and q.get('basis') == 'as_sold'
                    and q.get('unit') == 'st' and q.get('declared_net_quantity') == product.package_quantity
                    and isinstance(quantity, int) and not isinstance(quantity, bool) and 0 < quantity < 100000
                    and source.get('evidence_kind') == 'reviewed_manufacturer_count_declaration'
                    and source.get('sha256') and source.get('url')
                    and source.get('consumer_gtin') == proof.get('gtin') == product.gtin
                    and product.gtin is not None and source.get('declared_piece_count') == quantity
                    and source.get('declared_net_g') == product.package_quantity):
                return product.model_copy(update={'usable_quantity': quantity, 'usable_unit': 'st',
                                                   'quantity_confidence': QuantityConfidence.EXACT})
            continue
        if required_unit != 'g':
            continue
        if q.get('method') == 'reviewed_declared_drained_mass_v1':
            quantity = q.get('usable_quantity')
            if (_review_identity(proof, product, fact)
                    and product.sale_model == 'fixed_package' and product.package_unit == 'g'
                    and product.purchase_terms is None
                    and q.get('confidence') == 'exact'
                    and q.get('basis') in {'preserved_drained', 'cooked_drained'}
                    and q.get('unit') == 'g' and q.get('declared_net_quantity') == product.package_quantity
                    and isinstance(quantity, (int, float)) and not isinstance(quantity, bool)
                    and 0 < quantity <= product.package_quantity
                    and q.get('source', {}).get('sha256')
                    and q.get('label_source', {}).get('sha256')):
                return product.model_copy(update={'usable_quantity': quantity, 'usable_unit': 'g',
                                                   'quantity_confidence': QuantityConfidence.EXACT})
            continue
        if (not _review_identity(proof, product, fact)
                or not allow_estimates
                or product.sale_model not in {"fixed_package", "variable_weight_package"} or product.package_unit != "g"
                or product.purchase_terms is not None
                or q.get("confidence") != "estimated" or q.get("basis") != "raw_edible"
                or q.get("source", {}).get("sha256") is None
                or not 0 < q.get("edible_fraction", 0) < 1
                or q["usable_quantity"] != round(product.package_quantity * q["edible_fraction"], 8)):
            continue
        return product.model_copy(update={"usable_quantity": q["usable_quantity"], "usable_unit": "g",
                                          "quantity_confidence": "estimated"})
    return product


def declared_definition(row, product, fact):
    """A reviewed definition supplies no product evidence by itself.

    Reuse the ordinary, exact supplier declaration gate. The declaration must
    additionally state this input's usable mass/volume and basis, including
    edible-only or drained contents where required. A label, invented form tag,
    generic nutrition reference or net whole-fruit weight cannot supply that.
    """
    from types import SimpleNamespace

    from app.services.complete_recipes import _supplier_classification

    if (fact is None or getattr(fact, "conflicts", ())
            or product.usable_unit != row["unit"]
            or getattr(product, "quantity_confidence", None) != "exact"):
        return False
    basis = {"raw_edible": "edible_as_sold", "dry": "dry",
             "cooked_drained": "cooked_drained", "preserved_drained": "preserved_drained",
             "as_sold": "as_sold"}[row["form"]]
    for proof in fact.field_sources.get("product_classification", ()):
        if (proof.get("kind") != "manufacturer_culinary_declaration"
                or proof.get("declared_usable_quantity") != product.usable_quantity
                or proof.get("declared_usable_unit") != row["unit"]
                or proof.get("declared_quantity_basis") != basis):
            continue
        view = SimpleNamespace(product_classification=fact.product_classification,
            field_sources={"product_classification": (proof,)})
        if _supplier_classification(product, view, row["required_classification"]):
            return True
    return False


def gross_purchase_input(recipe, name):
    """Gross bone/pod/shell/cob mass has no supported edible nutrition yield."""
    for ingredient in recipe.ingredients:
        if ingredient.canonical_name == name:
            for requirement in ingredient.product_requirements or ():
                row = entries().get(requirement.removeprefix("pack:"), {})
                if row.get("gross_inedible_mass"):
                    return True
    return False


def recipe_product(recipe, name, product, fact=None):
    from app.services.ingredient_normalizer import canonicalize_ingredient_name

    canonical = canonicalize_ingredient_name(name)
    for ingredient in recipe.ingredients:
        if ingredient.canonical_name != canonical:
            continue
        if ingredient_product(canonical, ingredient.form, ingredient.product_requirements or (), product, fact):
            return True
    return False


def package_weight_product(canonical, form, requirements, product, fact=None):
    """An owner-approved package-mass identity counts as the reviewed form."""
    for requirement in requirements:
        if requirement.startswith("pack:intake_all_"):
            row = entries().get(requirement.removeprefix("pack:"))
            if row and row["name"] == canonical and row["form"] == form and package_weight_alternative(row, product, fact):
                return True
    return False


def ingredient_product(canonical, form, requirements, product, fact=None, *, reviewed_only=False):
    for requirement in requirements:
        if requirement.startswith("pack:intake_all_"):
            key = requirement.removeprefix("pack:")
            row = entries().get(key)
            if row and row["name"] == canonical and row["form"] == form:
                if reviewed_only:
                    if row["kind"] == "definition_only" and (reviewed_definition(row, product, fact)
                                                             or package_weight_alternative(row, product, fact)):
                        return True
                elif compatible(key, product, fact):
                    return True
    return False


@lru_cache(maxsize=1)
def reference_version():
    rereviews = {pin: sorted(values) for pin, values in composition_rereviews().items()}
    return hashlib.sha256(json.dumps([entries(), rereviews] if rereviews else entries(),
                                     ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def search_positions(prepared, facts=None):
    """Index exact public identifiers once per existing prepared universe.

    Ingredient query spelling does not have to match a retailer's spelling.
    These positions are retrieval only; all request gates run after retrieval.
    Retailer article ids come from each product's provenance or from facts
    bound to that exact product and snapshot, so reviewed links keep finding
    the same article after a new collection. An article is looked up in its whole
    family, as the reviews are (``ARTICLE_FAMILIES``): until 2026-12-30 it was
    looked up per chain, so a store of Willys never got what was reviewed at
    Hemköp unless the shelf name happened to say the food.

    Goes through every product (3 s in Malmö), so the app does it when a list is
    taken into use (meal_prepared_artifacts.found_ahead) and keeps it apart from
    people's own searches, which would push it out of the small search cache.
    """
    if (ahead := getattr(prepared, "ahead", None)) is not None:
        if facts is ahead.facts:
            return ahead.found["reviewed"]
        if not facts:
            return ahead.found["reviewed without facts"]
    products = prepared.universe.products
    version = getattr(facts, "version", None) if facts else ""  # None: facts nobody can tell from others.
    held = _FOUND.get(id(products))
    if held is not None and held[0] is products and version is not None and (reference_version(), version) in held[1]:
        return held[1][reference_version(), version]

    def compute():
        gtins, scoped, articles = {}, {}, {}
        for row in entries().values():
            for evidence in row.get("reviewed_links", ()):
                if evidence.get("retailer_product_id"):
                    articles.setdefault((_article_family(evidence["store_id"]), evidence["retailer_product_id"]), set()).add(row["name"])
                key = (evidence["store_id"], evidence["product_id"], evidence["source_snapshot_id"])
                scoped.setdefault(key, set()).add(row["name"])
                if evidence.get('gtin'):
                    gtins.setdefault(evidence['gtin'], set()).add(row['name'])
            if row["kind"] == "definition_only":
                continue
            for evidence in row["evidence"]:
                if evidence.get("gtin"):
                    gtins.setdefault(evidence["gtin"], set()).add(row["name"])
                else:
                    if evidence.get("retailer_product_id"):
                        articles.setdefault((_article_family(evidence["store_id"]), evidence["retailer_product_id"]), set()).add(row["name"])
                    key = (evidence["store_id"], evidence["product_id"], evidence["source_provenance"]["source_snapshot_id"])
                    scoped.setdefault(key, set()).add(row["name"])
        positions = {}
        # Package-mass identities are found by their reviewed label pattern:
        # a retailer may index "Glutenfri Polenta Eko" under polenta, not
        # majsgryn. Retrieval only; package_weight_alternative still decides.
        labelled = [(name, re.compile(entry[0])) for (name, _form), entry in PACKAGE_WEIGHT_IDENTITIES.items()]
        # "Jalapeño Grön" does not say chili.
        labelled.append(("grön chili", re.compile(FRESH_PRODUCE_LABELS.get("grön chili", r"(?!)") + _FRESH_PRODUCE_WORDS)))
        # "Melon Vatten Mini" and "Kokbanan" are not spelled like the recipes either.
        for name in ("vattenmelon", "matbanan", "grön matbanan"):
            pattern = FRESH_PRODUCE_LABELS.get(_SAME_PRODUCE.get(name, name), r"(?!)")
            labelled.append((name, re.compile(pattern + _FRESH_PRODUCE_WORDS)))
        labelled += [(name, re.compile(rule[0])) for name, rule in VOLUME_MASS_RULES.items()]
        for n, product in enumerate(products):
            provenance = product.source_provenance
            key = (product.store_id, product.product_id, provenance.source_snapshot_id if provenance else None)
            names = gtins.get(getattr(product, "gtin", None), set()) | scoped.get(key, set())
            label = _package_label(product)
            names = names | {name for name, pattern in labelled if pattern.fullmatch(label)}
            if articles:
                fact = facts.get((product.store_id, product.product_id)) if facts is not None else None
                for article in _articles(product, fact):
                    names = names | articles.get((_article_family(product.store_id), article), set())
            for name in names:
                positions.setdefault(name, set()).add(n)
        return MappingProxyType({name: frozenset(values) for name, values in positions.items()})

    found = compute()
    if version is not None:
        kept = held[1] if held is not None and held[0] is products else {}
        if len(_FOUND) > 6 or len(kept) > 4:
            _FOUND.clear()
        _FOUND[id(products)] = (products, {**kept, (reference_version(), version): found})
    return found


_FOUND: dict[int, tuple[tuple, dict]] = {}  # id(products) -> (products, {versions: name -> positions})


@on_retire
def _drop_replaced_found(prepared) -> None:
    """The entry keeps the whole product list alive (universe_retirement)."""
    _FOUND.pop(id(prepared.universe.products), None)
