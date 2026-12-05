"""Read a recipe's ingredient list from a recipe page a person links to.

Pilot for a person's own recipes (docs/recipes/LINK-IMPORT.md). Smako reads
only the structured schema.org ``Recipe`` data a page publishes: its name,
portions and ingredient lines. The cooking method is never copied; the plan
links to the page instead. The result is a draft the person reviews in the
existing recipe dialog. Nothing here enters the shared recipe library.

Every line keeps its original text. A line is prefilled only when its amount
is plain from the text; pack words without a stated weight, ranges and names
Smako's recipes do not use are flagged rather than guessed. Owner decision
2026-12-05: a volume or piece amount is converted to the grams Smako's recipes
count with a reviewed food-specific weight (data/link_import), and reviewed
names map recipe-site wording to Smako's names. Both are shown to the person.
"""

from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import re
import socket
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

from app.models.recipe import LINKED_RECIPE_SITES, linked_recipe_site
from app.services.ingredient_normalizer import canonicalize_ingredient_name, normalize_quantity

MAX_PAGE_BYTES = 3_000_000
MAX_REDIRECTS = 4
MAX_LINES = 60
USER_AGENT = "Smako/1.0 (recipe link added by a user)"
DATA = Path(__file__).resolve().parents[1] / "data" / "link_import"
CONVERSIONS_FILE = DATA / "amount-conversions-20261205d.json"
ALIASES_FILE = DATA / "name-aliases.json"


class LinkImportError(ValueError):
    """A message the person can act on."""


# --- Link and page ----------------------------------------------------------


def checked_url(url: str) -> tuple[str, str]:
    """Return the normalized https URL and its site name, or raise."""

    if not isinstance(url, str) or not url.strip() or len(url) > 2000:
        raise LinkImportError("Klistra in länken till receptet.")
    raw = url.strip()
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    site = linked_recipe_site(parts.hostname)
    if parts.scheme not in {"https", "http"} or site is None or parts.username or parts.password:
        names = ", ".join(sorted(set(LINKED_RECIPE_SITES.values())))
        raise LinkImportError(f"Smako kan läsa recept från {names}. Klistra in en länk från någon av dem.")
    if parts.port not in (None, 443, 80):
        raise LinkImportError("Länken går inte att öppna. Kopiera den direkt från webbläsaren.")
    return urlunsplit(("https", parts.hostname, parts.path or "/", parts.query, "")), site


def _public_host(host: str) -> None:
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)}
    except OSError as exc:
        raise LinkImportError("Vi når inte receptsidan just nu. Försök igen om en stund.") from exc
    if not addresses or not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        raise LinkImportError("Vi når inte receptsidan just nu. Försök igen om en stund.")


def fetch_page(url: str) -> tuple[str, str]:
    """Fetch one allowed page; redirects must stay on allowed recipe sites."""

    import httpx

    current, _site = checked_url(url)
    timeout = httpx.Timeout(10.0, connect=5.0)
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}
    with httpx.Client(timeout=timeout, follow_redirects=False, headers=headers) as client:
        for _ in range(MAX_REDIRECTS + 1):
            _public_host(urlsplit(current).hostname or "")
            try:
                with client.stream("GET", current) as response:
                    if response.is_redirect:
                        current, _site = checked_url(urljoin(current, response.headers.get("location", "")))
                        continue
                    if response.status_code == 404:
                        raise LinkImportError("Receptsidan finns inte längre. Kontrollera länken.")
                    if response.status_code != 200:
                        raise LinkImportError("Vi kunde inte hämta receptsidan. Försök igen om en stund.")
                    kind = response.headers.get("content-type", "")
                    if "html" not in kind.casefold():
                        raise LinkImportError("Länken går inte till en receptsida.")
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_PAGE_BYTES:
                            raise LinkImportError("Receptsidan är för stor för att läsas.")
                    return current, body.decode(response.encoding or "utf-8", errors="replace")
            except httpx.HTTPError as exc:
                raise LinkImportError("Vi når inte receptsidan just nu. Försök igen om en stund.") from exc
    raise LinkImportError("Länken skickar vidare för många gånger. Kopiera den direkt från receptet.")


# --- Structured recipe data -------------------------------------------------

_SCRIPT = re.compile(r"<script\b([^>]*)>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
# Some sites encode the attribute: type="application/ld&#x2B;json".
_LD_TYPE = re.compile(r"\btype\s*=\s*[\"']?application/ld\+json\b", re.IGNORECASE)
_TAGS = re.compile(r"<[^>]+>")


def _is_recipe(node: dict) -> bool:
    kind = node.get("@type")
    kinds = kind if isinstance(kind, list) else [kind]
    return any(isinstance(k, str) and k.rsplit("/", 1)[-1] == "Recipe" for k in kinds)


def _recipe_nodes(node, depth=0):
    if depth > 6:
        return
    if isinstance(node, list):
        for item in node:
            yield from _recipe_nodes(item, depth + 1)
    elif isinstance(node, dict):
        if _is_recipe(node):
            yield node
        for key in ("@graph", "mainEntity", "mainEntityOfPage", "itemListElement", "item"):
            if key in node:
                yield from _recipe_nodes(node[key], depth + 1)


def _text(value) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", html.unescape(_TAGS.sub(" ", html.unescape(value)))).strip()


def recipe_data(page: str) -> dict:
    """The first schema.org Recipe with ingredient lines on the page."""

    blocks = [body for attrs, body in _SCRIPT.findall(page) if _LD_TYPE.search(html.unescape(attrs))]
    for block in blocks:
        try:
            data = json.loads(block.strip(), strict=False)
        except ValueError:
            continue
        for node in _recipe_nodes(data):
            lines = node.get("recipeIngredient") or node.get("ingredients")
            if isinstance(lines, str):
                lines = [lines]
            if isinstance(lines, list) and any(isinstance(line, str) and line.strip() for line in lines):
                return node
    raise LinkImportError("Vi hittade ingen ingredienslista på sidan. Skriv in receptet själv i stället.")


def servings_from(value) -> int | None:
    values = value if isinstance(value, list) else [value]
    for item in values:
        if isinstance(item, bool):
            continue
        if isinstance(item, (int, float)) and item == int(item):
            number = int(item)
        else:
            match = re.search(r"\d+", _text(item) if isinstance(item, str) else "")
            if not match:
                continue
            number = int(match[0])
        return number if 1 <= number <= 12 else None
    return None


# --- Ingredient lines -------------------------------------------------------

_FRACTIONS = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3, "⅛": 0.125, "⅜": 0.375, "⅝": 0.625,
              "⅞": 0.875, "⅕": 0.2, "⅖": 0.4, "⅗": 0.6, "⅘": 0.8, "⅙": 1 / 6, "⅚": 5 / 6}
_FRACTION_CHARS = "".join(_FRACTIONS)
_NUMBER = rf"(?:\d+\s*[{_FRACTION_CHARS}]|\d+\s+\d+/\d+|\d+/\d+|\d+(?:[.,]\d+)?|[{_FRACTION_CHARS}])"

# Units that convert exactly to g, ml or st.
_UNITS = {
    "g": "g", "gr": "g", "gram": "g", "kg": "kg", "kilo": "kg", "hg": "hg",
    "ml": "ml", "cl": "cl", "dl": "dl", "l": "l", "liter": "l",
    "msk": "msk", "matsked": "msk", "matskedar": "msk", "tsk": "tsk", "tesked": "tsk", "teskedar": "tsk",
    "krm": "krm", "kryddmått": "krm",
    "st": "st", "styck": "st", "stycken": "st",
}
# Words whose amount depends on the pack or the piece: never guessed.
_PACKS = {
    "burk", "burkar", "förp", "förpackning", "förpackningar", "paket", "pkt", "påse", "påsar",
    "kruka", "krukor", "knippe", "knippen", "klyfta", "klyftor", "skiva", "skivor", "nypa", "nypor",
    "bit", "bitar", "ask", "askar", "flaska", "flaskor", "kvist", "kvistar", "blad", "näve", "nävar",
    "tetra", "pkt.", "sats", "tärning", "tärningar", "kub", "kuber", "ark", "rulle", "rullar", "portion", "portioner", "port", "stjälk", "stjälkar", "huvud",
}
# Pack words that are one bought package ("1 burk", "1 kruka basilika"); a picked
# product's package then gives the amount. A cube, slice or clove is not a package.
_PACKAGES = {"burk", "burkar", "förp", "förpackning", "förpackningar", "paket", "pkt", "pkt.", "påse", "påsar",
             "ask", "askar", "flaska", "flaskor", "tetra", "kruka", "krukor", "knippe", "knippen", "huvud"}
# Preparation words before a food's name; the name is also looked up without them.
_PREPARED = {"färsk", "färska", "fryst", "frysta", "hackad", "hackade", "finhackad", "finhackade", "grovhackad",
             "grovhackade", "grovskuren", "grovskurna", "skivad", "skivade", "tärnad", "tärnade", "malen", "mald",
             "malda", "kokhett", "kokande", "varmt", "varm", "kallt", "kall", "rumsvarmt", "rumsvarm", "smält",
             "smälta", "pressad", "pressade", "nymalen", "nymald", "grovmalen", "finmalen", "grovmald",
             "svensk", "svenskt", "svenska", "riven", "rivna", "rivet"}
# Tap water is never on a shopping list. Bottled or sparkling water is.
_TAP_WATER = re.compile(r"(?:(?:kallt|varmt|ljummet|kokande|kokhett|hett|ljumt)\s+)?(?:kran)?vatten", re.IGNORECASE)
# Owner decision 2026-12-05: wine and spirits are sold only at Systembolaget, not
# by the grocery stores Smako prices. Such a line is not bought and says where to
# buy it. Cooking wine, vinegar and alcohol-free drinks are grocery goods.
_SYSTEMBOLAGET = re.compile(
    r"(?:(?:torrt?|halvtorrt?|sött?|vitt|rött|rosé|mousserande|kraftigt|fruktigt|friskt)\s+)*"
    r"(?:vitt\s+vin|rött\s+vin|rosévin|rödvin|vitvin|vin|portvin|sherry|marsala|madeira|"
    r"cognac|konjak|brandy|vodka|whisky|(?:mörk|ljus)\s+rom|calvados|grappa|likör|amaretto|sake|mirin\s+med\s+alkohol)",
    re.IGNORECASE,
)
SYSTEMBOLAGET_NOTE = "köps på Systembolaget och ingår inte i inköpslistan"


def _not_bought(name: str) -> str | None:
    if _TAP_WATER.fullmatch(name):
        return "kranvatten köps inte"
    if _SYSTEMBOLAGET.fullmatch(name) and not re.search(r"alkoholfri|matlagning", name, re.IGNORECASE):
        return SYSTEMBOLAGET_NOTE
    return None


# Brand words in ingredient lines ("Arla Ko® Gräddfil", "Smör från Arla®").
_BRAND = re.compile(r"\s*\bfrån\s+\S*[®™]\S*|\S*[®™]\S*|\bArla(?:\s+Ko)?\b", re.IGNORECASE)
_LINE = re.compile(
    rf"^(?:ca\.?\s+|cirka\s+|ungefär\s+)?(?P<q>{_NUMBER})"
    rf"(?:\s*(?:-|–|—|till)\s*(?:ca\.?\s+|cirka\s+)?(?P<q2>{_NUMBER}))?"
    r"\s*(?P<unit>[A-Za-zÅÄÖåäö]+\.?)?(?=\s|$)\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_PACK_WEIGHT = re.compile(
    r"(?:à|á|a|om|ca\.?|cirka)?\s*(?P<q>\d+(?:[.,]\d+)?)\s*(?P<unit>kg|g|hg|ml|cl|dl|l)\b",
    re.IGNORECASE,
)
_SERVING_NOTE = re.compile(
    r"\s+(?:till|för)\s+(?:servering|stekning|garnering|pensling|smörjning|formen|frityr|"
    r"att\s+steka\s+i|steka\s+i)\b.*$",
    re.IGNORECASE,
)


def _number(text: str) -> float:
    text = text.strip()
    if text in _FRACTIONS:
        return _FRACTIONS[text]
    match = re.fullmatch(rf"(\d+)\s*([{_FRACTION_CHARS}])", text)
    if match:
        return int(match[1]) + _FRACTIONS[match[2]]
    match = re.fullmatch(r"(?:(\d+)\s+)?(\d+)/(\d+)", text)
    if match:
        if int(match[3]) == 0:
            raise ValueError("division by zero")
        return int(match[1] or 0) + int(match[2]) / int(match[3])
    return float(text.replace(",", "."))


@dataclass
class IngredientLine:
    text: str
    name: str
    quantity: float | None
    unit: str | None
    # matched | converted | unit_differs | unknown | needs_amount | no_amount | not_bought | heading
    status: str
    note: str = ""
    recipe_unit: str | None = None
    # "1 burk", "2 tärningar": how many packages the recipe names. The person
    # picks the product; its package then gives the amount (owner decision 2026-12-05).
    packs: float | None = None


def _base(quantity: float, unit: str) -> tuple[float, str]:
    if unit == "hg":
        return quantity * 100, "g"
    value, base = normalize_quantity(quantity, unit)
    return round(value, 3), base


def _name_and_note(rest: str) -> tuple[str, list[str]]:
    notes: list[str] = []
    for part in re.findall(r"\(([^)]*)\)", rest):
        if part.strip():
            notes.append(part.strip())
    name = re.sub(r"\([^)]*\)", " ", rest)
    name = re.sub(r"\s(?:à|á)\s.*$", " ", name)
    name = _BRAND.sub(" ", name)
    serving = _SERVING_NOTE.search(name)
    if serving:
        notes.append(serving[0].strip())
        name = name[: serving.start()]
    if "," in name:
        name, extra = name.split(",", 1)
        if extra.strip():
            notes.append(extra.strip())
    name = re.sub(r"\s+", " ", name).strip(" .;:-–")
    return name[:120], notes


_ADJECTIVES = {"gula": "gul", "röda": "röd", "gröna": "grön", "vita": "vit", "svarta": "svart",
               "färska": "färsk", "stora": "stor", "små": "liten", "kokta": "kokt", "torkade": "torkad"}


def _candidates(name: str) -> list[str]:
    """The name as written, then simple singular and plural forms of the last word.

    Only used to look the name up among the names Smako's own recipes use;
    the person sees and can change the result before anything is planned.
    """

    words = name.casefold().split()
    if not words:
        return []
    words = [_ADJECTIVES.get(w, w) for w in words[:-1]] + [words[-1]]
    head, last = words[:-1], words[-1]
    forms = [last]
    for suffix, replacement in (("arna", ""), ("orna", "a"), ("erna", ""), ("ar", ""), ("or", "a"),
                                ("er", ""), ("na", ""), ("n", "")):
        if last.endswith(suffix) and len(last) - len(suffix) >= 3:
            forms.append(last[: -len(suffix)] + replacement)
    if len(last) >= 3:
        forms.extend([last[:-1] + "or"] if last.endswith("a") else [last + "er", last + "ar"])
    bare = list(head)
    while bare and bare[0] in _PREPARED:
        bare.pop(0)
    heads = [head] if bare == head else [head, bare]
    return list(dict.fromkeys([name.casefold(), *(" ".join([*h, form]) for h in heads for form in forms)]))


def _library_use(name: str) -> tuple[str | None, str | None]:
    """The name Smako's recipes know this by, and the unit they use for it."""

    from app.services.pantry_usage import usual_recipe_use

    for candidate in _candidates(name):
        use = usual_recipe_use(candidate)
        if use.get("used_in_recipes"):
            return candidate, use.get("unit")
    return None, None


@lru_cache(maxsize=1)
def name_aliases() -> dict:
    return json.loads(ALIASES_FILE.read_text(encoding="utf-8"))["aliases"]


@lru_cache(maxsize=1)
def reviewed_catalogue() -> dict[str, tuple[str, str]]:
    """Recipe spellings -> (Smako's name, unit) for names bound to reviewed products."""

    from app.services.owner_product_approvals import LINKED_RECIPE_PATH

    names = {}
    for approval in json.loads(LINKED_RECIPE_PATH.read_text(encoding="utf-8"))["approvals"]:
        for spelling in (approval["ingredient"], *approval["recipe_names"]):
            names[spelling.casefold()] = (approval["ingredient"], approval["unit"])
    return names


@lru_cache(maxsize=1)
def amount_conversions() -> dict:
    return json.loads(CONVERSIONS_FILE.read_text(encoding="utf-8"))["foods"]


def _lookup(name: str, library_use) -> tuple[str | None, str | None, str]:
    """Smako's name and unit for this name, then through a reviewed alias, with a note."""

    if not name:
        return None, None, ""
    known, unit = library_use(name)
    if known is not None:
        return known, unit, ""
    aliases = name_aliases()
    for candidate in _candidates(name):
        alias = aliases.get(candidate)
        if alias:
            known, unit = library_use(alias["name"])
            if known is not None:
                return known, unit, f"Smako använder namnet {known}. {alias['basis']}"
    catalogue = reviewed_catalogue()
    for candidate in _candidates(name):
        if candidate in catalogue:
            return *catalogue[candidate], ""
    # "halloumi eller grillost": the recipe itself allows either; the first one
    # Smako knows is used, and the person sees which.
    parts = [part.strip() for part in re.split(r"\s+eller\s+", name) if part.strip()]
    if len(parts) > 1:
        for part in parts:
            known, unit, note = _lookup(part, library_use)
            if known is not None:
                chosen = f"Receptet anger {' eller '.join(parts)}; Smako räknar med {known}."
                return known, unit, f"{chosen} {note}".strip()
    return None, None, ""


def _converted(known: str, amount: float, unit: str, recipe_unit: str | None, *,
               clove: bool = False) -> tuple[float, str] | None:
    """Grams for a volume or piece amount from a reviewed weight; None when there is none."""

    if recipe_unit != "g" or unit not in ("ml", "st"):
        return None
    canonical = canonicalize_ingredient_name(known)
    if canonical == "ägg" and unit == "st":
        from app.services.official_product_facts import EGG_STANDARD_EDIBLE_G

        grams, note = amount * EGG_STANDARD_EDIBLE_G["m"], "räknat som medelstora ägg"
    else:
        food = amount_conversions().get(canonical)
        if not food:
            return None
        per = (food.get("g_per_ml") if unit == "ml"
               else food.get("clove_g") if clove else food.get("piece_g"))
        if not per:
            return None
        grams, note = amount * per, "ungefärlig vikt enligt Matvaretabellen, ändra om du vet vikten"
    grams = round(grams) if grams >= 10 else round(grams, 1)
    return (grams, note) if grams > 0 else None


# Swedish stock cubes are made for 5 dl of water each (Knorr: 6 cubes, 3 litres;
# the packs are sold by the broth they make). Owner decision 2026-12-05.
STOCK_CUBE_ML = 500
_STOCK_CUBE = re.compile(r"^(?P<stock>\w*buljong)(?:tärning|tärningar|tärn)?$", re.IGNORECASE)


def _stock_cubes(original: str, name: str, cubes: float, notes: list[str], library_use) -> IngredientLine | None:
    """"2 kycklingbuljongtärningar" or "1 tärning grönsaksbuljong": millilitres of broth."""

    match = _STOCK_CUBE.match(name.strip())
    if not match or not 0 < cubes <= 20:
        return None
    stock = match["stock"].casefold()
    known, _unit, alias_note = _lookup(stock, library_use)
    notes = [*notes, *([alias_note] if alias_note else []),
             f"{cubes:g} tärning{'ar' if cubes != 1 else ''}, räknat som 5 dl buljong per tärning"]
    return IngredientLine(text=original, name=known or stock, quantity=cubes * STOCK_CUBE_ML, unit="ml",
                          status="converted" if known else "unknown", note="; ".join(notes))


def _portion(known: str, portions: float, recipe_unit: str | None) -> tuple[float, str] | None:
    """Uncooked grams for "4 port ris" from Matvaretabellen's published portion."""

    food = amount_conversions().get(canonicalize_ingredient_name(known))
    if recipe_unit != "g" or not food or not food.get("portion_g"):
        return None
    grams = round(portions * food["portion_g"])
    return (grams, "okokt portionsvikt enligt Matvaretabellen, ändra om du vet vikten") if grams > 0 else None


def parse_line(text: str, *, library_use=None) -> IngredientLine:
    library_use = library_use or _library_use
    original = _text(text)[:300]
    if not original:
        return IngredientLine(text="", name="", quantity=None, unit=None, status="heading")
    if original.endswith(":") or (original.isupper() and len(original.split()) <= 3 and not re.search(r"\d", original)):
        return IngredientLine(text=original, name="", quantity=None, unit=None, status="heading")
    match = _LINE.match(original)
    if not match:
        # A unit without a number ("st svartpeppar") is no amount either.
        first, _, rest = original.partition(" ")
        bare = rest if rest and (_UNITS.get(first.casefold().rstrip(".")) or first.casefold() in _PACKS) else original
        name, notes = _name_and_note(bare)
        if reason := _not_bought(name):
            return IngredientLine(text=original, name=name, quantity=None, unit=None, status="not_bought",
                                  note=reason)
        known, _, alias_note = _lookup(name, library_use)
        notes.extend([alias_note] if alias_note else [])
        return IngredientLine(text=original, name=known or name, quantity=None, unit=None,
                              status="no_amount", note="; ".join(notes))
    try:
        low = _number(match["q"])
        high = _number(match["q2"]) if match["q2"] else None
    except (ValueError, ZeroDivisionError):
        return IngredientLine(text=original, name=original[:120], quantity=None, unit=None, status="needs_amount")
    quantity = high if high is not None and high > low else low
    notes: list[str] = []
    if high is not None and high > low:
        notes.append(f"{match['q']}–{match['q2']} i receptet, räknat med {match['q2']}")
    raw_unit = (match["unit"] or "").casefold().rstrip(".")
    rest = match["rest"]
    unit_key = _UNITS.get(raw_unit)
    if raw_unit and unit_key is None and raw_unit not in _PACKS:
        # Not a unit: the word belongs to the name ("2 gula lökar").
        rest = f"{match['unit']} {rest}".strip()
    name, name_notes = _name_and_note(rest)
    notes.extend(name_notes)
    if raw_unit in _PACKS:
        weight = _PACK_WEIGHT.search(rest)
        if weight:
            each, base = _base(float(weight["q"].replace(",", ".")), weight["unit"].casefold())
            amount, unit = round(each * quantity, 3), base
        else:
            if reason := _not_bought(name):
                notes.append(reason)
                return IngredientLine(text=original, name=name, quantity=None, unit=None, status="not_bought",
                                      note="; ".join(notes))
            if raw_unit in ("tärning", "tärningar") and (cubes := _stock_cubes(original, name, quantity, notes,
                                                                                 library_use)):
                return cubes
            known, recipe_unit, alias_note = _lookup(name, library_use)
            notes.extend([alias_note] if alias_note else [])
            portion = _portion(known, quantity, recipe_unit) if (
                known and raw_unit in ("port", "portion", "portioner")) else None
            if portion:
                notes.append(f"{match['q']} {raw_unit}, {portion[1]}")
                return IngredientLine(text=original, name=known, quantity=portion[0], unit="g", status="converted",
                                      note="; ".join(notes), recipe_unit=recipe_unit)
            clove = _converted(known, quantity, "st", recipe_unit, clove=True) if (
                known and raw_unit in ("klyfta", "klyftor")) else None
            if clove:
                notes.append(f"{match['q']} {raw_unit}, {clove[1]}")
                return IngredientLine(text=original, name=known, quantity=clove[0], unit="g", status="converted",
                                      note="; ".join(notes), recipe_unit=recipe_unit)
            return IngredientLine(text=original, name=known or name, quantity=None, unit=None,
                                  status="needs_amount", note="; ".join(notes), recipe_unit=recipe_unit,
                                  packs=quantity if raw_unit in _PACKAGES else None)
    else:
        amount, unit = _base(quantity, unit_key or "st")
    if not name:
        return IngredientLine(text=original, name="", quantity=None, unit=None, status="needs_amount")
    if reason := _not_bought(name):
        notes.append(reason)
        return IngredientLine(text=original, name=name, quantity=None, unit=None, status="not_bought",
                              note="; ".join(notes))
    if not 0 < amount <= 100000:
        return IngredientLine(text=original, name=name, quantity=None, unit=None, status="needs_amount")
    if unit == "st" and "tärning" in name.casefold() and (cubes := _stock_cubes(original, name, amount, notes,
                                                                               library_use)):
        return cubes
    known, recipe_unit, alias_note = _lookup(name, library_use)
    notes.extend([alias_note] if alias_note else [])
    if known is not None and recipe_unit and recipe_unit != unit and raw_unit not in _PACKS:
        # The recipe itself may also state the amount in Smako's unit
        # ("15 dl vetemjöl, 900 g"). Use that; never convert by density here.
        for stated in _PACK_WEIGHT.finditer(" ".join(name_notes)):
            value, base = _base(float(stated["q"].replace(",", ".")), stated["unit"].casefold())
            if base == recipe_unit and 0 < value <= 100000:
                amount, unit = value, base
                notes.append("mängden enligt receptets vikt")
                break
    if known is None:
        status = "unknown"
    elif recipe_unit and recipe_unit != unit:
        status = "unit_differs"
        converted = _converted(known, amount, unit, recipe_unit, clove="klyft" in name.casefold())
        if converted:
            amount, unit, status = converted[0], recipe_unit, "converted"
            notes.append(converted[1])
    else:
        status = "matched"
    return IngredientLine(text=original, name=known or name, quantity=amount, unit=unit, status=status,
                          note="; ".join(notes), recipe_unit=recipe_unit)


# --- Draft ------------------------------------------------------------------


_DURATION = re.compile(r"^P(?:(?P<d>\d+)D)?(?:T(?:(?P<h>\d+)H)?(?:(?P<m>\d+)M)?(?:\d+S)?)?$", re.IGNORECASE)


def minutes_from(value) -> int | None:
    """Minutes from an ISO 8601 duration ("PT1H30M"); None when absent or odd."""

    match = _DURATION.match(_text(value).strip()) if isinstance(value, str) else None
    if not match or not any(match.groupdict().values()):
        return None
    minutes = int(match["d"] or 0) * 1440 + int(match["h"] or 0) * 60 + int(match["m"] or 0)
    return minutes if 1 <= minutes <= 1440 else None


def total_minutes(node: dict) -> int | None:
    total = minutes_from(node.get("totalTime"))
    if total is None:
        parts = [minutes_from(node.get(key)) for key in ("prepTime", "cookTime")]
        if any(parts):
            total = sum(p or 0 for p in parts)
            total = total if total <= 1440 else None
    return total


def draft_from_page(page: str, url: str, *, today: str | None = None, library_use=None) -> dict:
    """A reviewable recipe draft: name, portions, lines and the source link."""

    final_url, site = checked_url(url)
    node = recipe_data(page)
    raw_lines = node.get("recipeIngredient") or node.get("ingredients")
    raw_lines = [raw_lines] if isinstance(raw_lines, str) else raw_lines
    lines = [parse_line(line, library_use=library_use) for line in raw_lines[:MAX_LINES] if isinstance(line, str)]
    lines = [line for line in lines if line.status != "heading" or line.text]
    name = _text(node.get("name"))[:150] or "Recept från " + site
    counts: dict[str, int] = {}
    for line in lines:
        counts[line.status] = counts.get(line.status, 0) + 1
    ingredient_lines = [line for line in lines if line.status != "heading"]
    digest = hashlib.sha256("\n".join(line.text for line in ingredient_lines).encode()).hexdigest()
    return {
        "name": name,
        "servings": servings_from(node.get("recipeYield")),
        "ingredients": [asdict(line) for line in lines],
        "instructions": [f"Tillagningen finns i originalreceptet på {site}."],
        "source": {
            "url": final_url,
            "site": site,
            "retrieved_at": today or datetime.now(UTC).date().isoformat(),
            **({"total_minutes": minutes} if (minutes := total_minutes(node)) else {}),
        },
        "ingredients_sha256": digest,
        "counts": counts,
        "prefilled": sum(1 for line in ingredient_lines if line.quantity is not None),
        "lines": len(ingredient_lines),
    }


def draft_from_link(url: str) -> dict:
    final_url, page = fetch_page(url)
    return draft_from_page(page, final_url)
