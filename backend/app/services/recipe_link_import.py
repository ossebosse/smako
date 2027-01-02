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
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import get_args
from urllib.parse import urljoin, urlsplit, urlunsplit

from app.models.personal import Staple
from app.models.recipe import LINKED_RECIPE_SITES, linked_recipe_site
from app.services.ingredient_normalizer import canonicalize_ingredient_name, normalize_quantity
from app.services.staples import DRIED_SPICES, LONG_KEEPING_CONDIMENTS

MAX_PAGE_BYTES = 3_000_000
MAX_REDIRECTS = 4
MAX_LINES = 60
USER_AGENT = "Smako/1.0 (recipe link added by a user)"
DATA = Path(__file__).resolve().parents[1] / "data" / "link_import"
CONVERSIONS_FILE = DATA / "amount-conversions-20261216.json"
ALIASES_FILE = DATA / "name-aliases.json"


class LinkImportError(ValueError):
    """A message the person can act on."""


# --- Link and page ----------------------------------------------------------


# Checked 2026-12-05: Coop's recipe pages carry only a recipe id in their HTML and
# load the ingredients with a script, so there is nothing to read. A saved
# source from coop.se stays valid (LINKED_RECIPE_SITES).
UNREADABLE_SITES = frozenset({"Coop"})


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
        names = ", ".join(sorted(set(LINKED_RECIPE_SITES.values()) - UNREADABLE_SITES))
        raise LinkImportError(f"Smako kan läsa recept från {names}. Klistra in en länk från någon av dem.")
    if site in UNREADABLE_SITES:
        raise LinkImportError(f"{site}s receptsidor visar ingredienserna först när sidan har laddats, så Smako "
                              "kan inte läsa dem. Skriv in receptet själv i stället.")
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


def fetch_page(url: str, *, user_agent: str = USER_AGENT) -> tuple[str, str]:
    """Fetch one allowed page; redirects must stay on allowed recipe sites."""

    import httpx

    current, _site = checked_url(url)
    timeout = httpx.Timeout(10.0, connect=5.0)
    headers = {"User-Agent": user_agent, "Accept": "text/html,application/xhtml+xml"}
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
    # Invisible characters some pages put after a word ("Classico" + U+2060) are dropped.
    text = re.sub("[\u00ad\u200b-\u200d\u2060\ufeff]", "", html.unescape(_TAGS.sub(" ", html.unescape(value))))
    return re.sub(r"\s+", " ", text).strip()


def shown_name(name: str) -> str:
    """A dish's name as Smako writes it: "JANSSONS FRESTELSE" on the page is "Janssons frestelse"."""
    name = re.sub(r"\s+", " ", name).strip()
    return name.capitalize() if name.isupper() and len(name) > 4 else name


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
    "bit", "bitar", "ask", "askar", "flaska", "flaskor", "kvist", "kvistar", "blad", "näve", "nävar", "krukar",
    "handfull", "handfullar",
    "tetra", "pkt.", "sats", "tärning", "tärningar", "kub", "kuber", "ark", "rulle", "rullar", "portion", "portioner", "port", "stjälk", "stjälkar", "huvud",
    "cm", "frp", "brk", "smk", "del", "delar",
}
# Pack words that are one bought package ("1 burk", "1 kruka basilika"); a picked
# product's package then gives the amount. A cube, slice or clove is not a package.
_PACKAGES = {"burk", "burkar", "förp", "förpackning", "förpackningar", "paket", "pkt", "pkt.", "påse", "påsar",
             "ask", "askar", "flaska", "flaskor", "tetra", "kruka", "krukor", "krukar", "knippe", "knippen", "huvud", "frp", "brk"}
# Preparation words before a food's name; the name is also looked up without them.
_PREPARED = {"färsk", "färska", "fryst", "frysta", "hackad", "hackade", "finhackad", "finhackade", "grovhackad",
             "grovhackade", "grovskuren", "grovskurna", "skivad", "skivade", "tärnad", "tärnade", "malen", "mald",
             "malda", "kokhett", "kokande", "varmt", "varm", "kallt", "kall", "rumsvarmt", "rumsvarm", "smält",
             "smälta", "pressad", "pressade", "nymalen", "nymald", "grovmalen", "finmalen", "grovmald",
             "svensk", "svenskt", "svenska", "riven", "rivna", "rivet", "finriven", "finrivet", "finrivna", "grovriven", "liten", "stor", "stora", "medelstor",
             "medelstora", "strimlad", "strimlade", "finstrimlad", "finstrimlade", "tinad", "tinade", "grovt",
             "tjockskuren", "tjockskurna", "tunnskuren", "tunnskurna", "strimlat", "tunt", "fint",
             "nyriven", "nyrivet", "nyrivna"}
# Words after a food's name that only say how it is cut or sold ("bacon skivor").
_TRAILING = {"skivor", "skivad", "skivade", "skivat", "strimlad", "strimlade", "tärnad", "tärnade", "naturell", "naturella",
             "färsk", "färska", "fryst", "frysta", "hackad", "hackade"}
# Smako's recipes count these herbs dried; "färsk timjan" is not the same food.
_DRIED_IN_SMAKO = {"timjan", "rosmarin", "oregano"}
# Processed forms that Smako's general name rules fold into the raw food
# ("passerade tomater" -> tomat). A linked line keeps them apart.
_PROCESSED = {"passerad", "passerade", "soltorkad", "soltorkade", "rökt", "rökta", "inlagd", "inlagda", "picklad",
              "picklade", "syltad", "syltade", "torkad", "torkade"}
# Staples the person usually has at home ("Har du hemma?"). A line without an
# amount for one of them is "efter smak", not a missing purchase.
_STAPLES = set(get_args(Staple))
# Lines that are only a heading for the lines after them.
_HEADINGS = {"ingredienser", "till servering", "servering", "garnering", "till garnering", "pensling", "till pensling",
             "topping", "fyllning", "deg", "sås", "gräddsås", "marinad", "glasyr", "smet", "tillbehör", "botten",
             "dressing", "kryddblandning", "till stekning", "stekning"}
_OPTIONAL = re.compile(r"^(?:ev\.?|eventuellt|gärna)\s+|\s*\(?(?:valfritt|om du vill)\)?$", re.IGNORECASE)
# Tap water is never on a shopping list. Bottled or sparkling water is.
_TAP_WATER = re.compile(r"(?:(?:kallt|varmt|ljummet|kokande|kokhett|hett|ljumt)\s+)?(?:kran|pasta|pastakok)?vatten",
                        re.IGNORECASE)
# Ice is made from tap water.
_ICE = re.compile(r"(?:krossad\s+)?(?:is|isbitar|iskuber)", re.IGNORECASE)
ICE_NOTE = "is gör du av kranvatten och den ingår inte i inköpslistan"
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
# Things a recipe uses that are not food ("4 trägrillspett", "rökflis"): never on the shopping list.
_NOT_FOOD = re.compile(
    r"(?:trä|bambu|metall)?(?:grill)?spett|rökflis|steksnöre|bakplåtspapper|plastfolie|aluminiumfolie|"
    r"glasspinnar|tandpetare|muffinsformar|bakformar",
    re.IGNORECASE,
)
NOT_FOOD_NOTE = "är inte mat och ingår inte i inköpslistan"


def _not_bought(name: str) -> str | None:
    if _TAP_WATER.fullmatch(name):
        return "kranvatten köps inte"
    if _ICE.fullmatch(name):
        return ICE_NOTE
    if _SYSTEMBOLAGET.fullmatch(name) and not re.search(r"alkoholfri|matlagning", name, re.IGNORECASE):
        return SYSTEMBOLAGET_NOTE
    if _NOT_FOOD.fullmatch(name):
        return NOT_FOOD_NOTE
    return None


# Brand words in ingredient lines ("Arla Ko® Gräddfil", "Smör från Arla®").
# Zeta and Casa di Luca are the Zeta site's own brands on its lines ("Zeta fetaost"),
# and Felix and Abba name their own ("2 msk Felix tomatpuré").
_BRAND = re.compile(r"\s*\bfrån\s+\S*[®™]\S*|\S*[®™]\S*|\bArla(?:\s+Ko)?\b|^\s*(?:zeta|felix|abba)\b|\bcasa di luca\b|\bkikkoman\b|\bclassico\b",
                    re.IGNORECASE)
_LINE = re.compile(
    rf"^(?:ca\.?\s+|cirka\s+|ungefär\s+)?(?P<q>{_NUMBER})"
    rf"(?:\s*(?:-|–|—|till)\s*(?:ca\.?\s+|cirka\s+|ev\.?\s+|eventuellt\s+)?(?P<q2>{_NUMBER}))?"
    r"\s*(?P<unit>[A-Za-zÅÄÖåäö]+\.?)?(?=\s|$)\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_PACK_WEIGHT = re.compile(
    r"(?:à|á|a|om|ca\.?|cirka)?\s*(?P<q>\d+(?:[.,]\d+)?)\s*(?P<unit>kg|kilo|gram|g|hg|ml|cl|dl|l)\b",
    re.IGNORECASE,
)
# "1 halloumi, à 250 g": the weight of each piece, in the recipe's own words.
_EACH_WEIGHT = re.compile(
    r"(?<!\w)(?:à|á|a)\s*(?:ca\.?\s*|cirka\s*)?(?P<q>\d+(?:[.,]\d+)?)\s*(?P<unit>kg|kilo|gram|g|hg|ml|cl|dl|l)\b",
    re.IGNORECASE,
)
_SERVING_NOTE = re.compile(
    r"\s+(?:(?:till|för)\s+(?:servering|stekning|garnering|pensling|smörjning|formen|frityr|"
    r"att\s+steka\s+i|steka\s+i)|efter\s+smak)\b.*$",
    re.IGNORECASE,
)


# The alternatives a line offers, gathered while that line is read (parse_line).
_OFFERED: ContextVar[list[dict] | None] = ContextVar("linked_recipe_offered", default=None)
_CANNED = {"körsbärstomater": "konserverade körsbärstomater"}
_FRUIT_PLURAL = {"citron": "citroner", "lime": "lime", "apelsin": "apelsiner"}
_FRUIT = {"citron": "citron", "citroner": "citron", "lime": "lime", "limefrukt": "lime", "limefrukter": "lime",
          "apelsin": "apelsin", "apelsiner": "apelsin"}
# Owner decision 2026-12-06: grated zest is the whole fruit, grated. The zest of one
# fruit is counted low, so that never too few are bought.
_ZEST_ML = {"citron": (10, "2 tsk"), "lime": (5, "1 tsk"), "apelsin": (15, "1 msk")}
_PEEL = r"(?:(?:fin|grov)?rivet\s+skal|skal(?:et)?|zest|juice|saft|pressad\s+saft)"
_ZEST_OF = re.compile(
    rf"^{_PEEL}(?:\s*(?:,|och|&)\s*{_PEEL})*\s+(?:av|från)\s+(?P<q>\d+(?:[.,/]\d+)?(?:\s*[½¼¾])?|[½¼¾])\s*"
    r"(?P<fruit>citroner|citron|limefrukter|limefrukt|lime|apelsiner|apelsin)\b(?P<rest>.*)$", re.IGNORECASE)
_ZEST_AMOUNT = re.compile(
    r"^(?P<q>\d+(?:[.,/]\d+)?(?:\s*[½¼¾])?|[½¼¾])\s*(?P<unit>msk|tsk|krm|ml)\.?\s+"
    r"(?:(?:fin|grov)?riv(?:et|en|na)\s*)?(?P<fruit>citron|lime|apelsin)(?:skal|zest)\b(?P<rest>.*)$", re.IGNORECASE)
_ZEST_UNIT_ML = {"msk": 15, "tsk": 5, "krm": 1, "ml": 1}


# Some pages run a word into the food's name ("vitlöksklyftafinhackad", "stortomat",
# "knippebladpersilja", "skogschampinjonereller"). Words that may stand before the food:
_GLUED_BEFORE = _PREPARED | {
    "torkad", "torkade", "urkärnad", "urkärnade", "skivad", "skivade", "krispig", "krispiga", "små", "mellanstor",
    "mellanstora", "skalad", "skalade", "rostad", "rostade", "rostat", "krossad", "krossade", "knippe", "kvist", "kvistar",
    "mjölig", "kokt", "kokta", "nykokt", "nykokta", "syrlig", "syrligt", "syrliga",
}
# Words that may follow it: a preparation becomes a note; "eller", "gärna" and "till" start the rest of the line.
_GLUED_AFTER = _PREPARED | {"krossad", "krossade", "skalad", "skalade", "eller", "gärna", "till", "delad", "delade",
                              "halverad", "halverade", "grillad", "grillade", "grillat", "tunt", "fint"}
# "potatisari bitar": the "i" belongs to the cut after it.
_GLUED_CUT = re.compile(r"\s+(?:bitar|skivor|klyftor|tärningar|kuber|strimlor|halvor|kvartar)\b", re.IGNORECASE)


# "classicotill stekning", "22 månriven", "senapt ex sötstark": what follows shows where the word ends.
_GLUED_REST = re.compile(
    r"(?<=[^\W\d_]{4})till(?=\s+(?:stekning|servering|garnering|marinad|pensling|formen)\b)"
    r"|(?<=\d\smån)(?=riven|grovriven|finriven)|(?<=[^\W\d_]{4})t\.?\s?ex\.?(?=\s)", re.IGNORECASE)


def _unglued(body: str, library_use) -> str:
    """Split a word that a page ran together, only where the food left over is one Smako knows."""
    body = _GLUED_REST.sub(lambda m: f" {m[0] or ','}", body)

    def known(word: str) -> bool:
        return (word.casefold() in _GENERIC or _TAP_WATER.fullmatch(word) is not None
                or _lookup(word, library_use)[0] is not None)

    def both(word: str, cut: bool) -> str | None:
        """"litenrödlökfinhackad", "koktapotatisari bitar": words on both sides of the food."""
        for before in sorted(_GLUED_BEFORE, key=len, reverse=True):
            if not word.casefold().startswith(before):
                continue
            rest = word[len(before):]
            for after in [*(["i"] if cut else []), *sorted(_GLUED_AFTER, key=len, reverse=True)]:
                food = rest[:-len(after)]
                if rest.casefold().endswith(after) and len(food) >= 4 and known(food):
                    return f"{word[:len(before)]} {food}{' ' if after in ('eller', 'till') else ', '}{after}"
        return None

    def split(match: re.Match) -> str:
        word = match[0]
        folded = word.casefold()
        if known(word) and not _GLUED.match(folded):
            return word
        cut = bool(_GLUED_CUT.match(body, match.end()))
        if found := both(word, cut):
            return found
        if cut and folded.endswith("i") and len(word) >= 5 and known(word[:-1]):
            return f"{word[:-1]}, i"
        for before in sorted(_GLUED_BEFORE, key=len, reverse=True):
            if folded.startswith(before) and len(word) - len(before) >= 4 and known(word[len(before):]):
                return f"{word[:len(before)]} {word[len(before):]}"
        for after in sorted(_GLUED_AFTER, key=len, reverse=True):
            if folded.endswith(after) and len(word) - len(after) >= 4 and known(word[:-len(after)]):
                food = word[:-len(after)]
                return f"{food} {after}" if after in ("eller", "till") else f"{food}, {after}"
        return word

    return re.sub(r"[^\W\d_]{8,}", split, body)


# Owner decision 2026-12-06: a line that names a kind of food, not one food ("färska örter,
# t.ex koriander, mynta el bladpersilja", "blandad svamp", "vitt bröd"), asks the person which.
# The recipe's own examples are offered; without examples, foods the shops sell.
_GENERIC = {
    "örter": "herb", "färska örter": "herb", "blandade örter": "herb", "kryddörter": "herb",
    "färska kryddörter": "herb", "blandade färska örter": "herb",
    "svamp": "mushroom", "blandad svamp": "mushroom", "färsk svamp": "mushroom", "blandad färsk svamp": "mushroom",
    "smakrik svamp": "mushroom",
    "bröd": "bread", "vitt bröd": "bread", "ljust bröd": "bread", "mjukt bröd": "bread", "dagsgammalt bröd": "bread",
    "dagsgammalt ljust bröd": "bread", "franskbröd": "bread", "gott bröd": "bread",
    # The same rule for a kind of beef, roe, vinegar or root vegetables.
    "nötkött": "beef", "strimlat nötkött": "beef", "rom": "roe", "vinäger": "vinegar",
    "rotfrukter": "root", "blandade rotfrukter": "root", "rotfruktsmix": "root",
}
_GENERIC_OFFER = {
    "herb": ["persilja", "dill", "basilika", "gräslök", "koriander"],
    "mushroom": ["champinjoner", "kantareller", "ostronskivling", "portabello", "shiitake"],
    "bread": ["rostbröd", "ljust surdegsbröd", "lantbröd", "surdegsbaguette"],
    # Beef and roe are asked only among the recipe's own examples.
    "beef": [], "roe": [],
    "vinegar": ["vitvinsvinäger", "rödvinsvinäger", "äppelcidervinäger"],
    "root": ["morot", "palsternacka", "rotselleri", "rödbeta", "potatis"],
}
# Owner decision 2026-12-06: Tabasco's green and chipotle sauces are not sold; the person picks one that is.
_TABASCO = ["tabasco", "tabasco habanero"]
_EXAMPLES = re.compile(r"(?:\bt\.?\s?ex\.?|\btill exempel\b|\bex\.?|\bgärna\b)\s*(?P<rest>.+)$", re.IGNORECASE)
_EXAMPLE_SPLIT = re.compile(r",|/|\beller\b|\bel\.?(?=\s|$)|\boch\b|\bsamt\b", re.IGNORECASE)


def _asked(original: str, body: str, line: IngredientLine, library_use) -> IngredientLine | None:
    words = line.name.casefold().split()
    while len(words) > 1 and words[0] in _PREPARED and words[0] not in ("färsk", "färska"):
        words.pop(0)
    kind = _GENERIC.get(" ".join(words))
    offer: list[str] = []
    if kind:
        examples = _EXAMPLES.search(re.sub(r"[()]", " ", body))
        for part in _EXAMPLE_SPLIT.split(examples["rest"]) if examples else []:
            part = re.sub(r"^\s*(?:ett|en)?\s*(?:knippe|kruka|näve)?\s*", "", part).strip(" .")
            for candidate in ([f"färsk {part}"] if kind == "herb" else []) + [part]:
                if part and (known := _lookup(candidate, library_use)[0]):
                    offer.append(known)
                    break
        if not offer:
            offer = [name for name in _GENERIC_OFFER[kind] if _lookup(name, library_use)[0]]
        written = " ".join(words)
        note = f"Receptet anger {written}"
    elif line.status == "unknown" and re.search(r"\btabasco\b", original, re.IGNORECASE):
        offer = [name for name in _TABASCO if _lookup(name, library_use)[0]]
        note = f"Receptet anger Tabasco {line.name}, som butikerna inte har"
    elif line.status != "unknown" and (other := re.match(r"(?:eller|el\.?|alt\.?)\s+([^\W\d_][^,;]*)",
                                                         line.note.split("; ")[-1] if line.note else "")):
        # "shiitakesvamp(ar), eller portabello": the alternative after a comma is a choice too.
        known = _lookup(other[1].strip(), library_use)[0]
        if not known or known == line.name:
            return None
        line.choices = [{"name": name, "unit": _lookup(name, library_use)[1]} for name in (line.name, known)]
        line.note = "; ".join(filter(None, [f"Receptet låter dig välja: {line.name} eller {known}.",
                                            *[part for part in line.note.split("; ") if part != other[0]]]))
        return line
    else:
        return None
    offer = list(dict.fromkeys(offer))
    if not offer:
        return None
    match = _LINE.match(body)
    prefix = ""
    if match:
        unit = (match["unit"] or "").casefold().rstrip(".")
        prefix = body[: match.start("rest") if (_UNITS.get(unit) or unit in _PACKS) else match.start("unit")]
        if not match["unit"]:
            prefix = body[: match.start("rest")]
    asked = _parse_line(original, f"{prefix} {offer[0]}".strip(), library_use)
    if len(offer) > 1:
        asked.choices = [{"name": name, "unit": _lookup(name, library_use)[1]} for name in offer]
        lead = f"Receptet låter dig välja: {', '.join(offer[:-1])} eller {offer[-1]}."
        asked.note = "; ".join(filter(None, [lead, f"{note}.", asked.note]))
    else:
        asked.note = "; ".join(filter(None, [f"{note}; Smako räknar med {offer[0]}.", asked.note]))
    return asked


def _zest(body: str) -> tuple[str, str]:
    """"zest av 1 citron", "1 msk finrivet citronskal": whole fruit to buy, and a note."""

    if match := _ZEST_OF.match(body):
        fruit = _FRUIT[match["fruit"].casefold()]
        return f"{match['q']} {fruit}{match['rest']}", f"{body} i receptet; Smako köper hela frukten"
    if match := _ZEST_AMOUNT.match(body):
        try:
            ml = _number(match["q"]) * _ZEST_UNIT_ML[match["unit"].casefold()]
        except (ValueError, ZeroDivisionError):
            return body, ""
        fruit = match["fruit"].casefold()
        each, written = _ZEST_ML[fruit]
        count = max(1, -(-round(ml * 1000) // (each * 1000)))
        whole = f"{count} hela {_FRUIT_PLURAL[fruit]}" if count > 1 else f"1 hel {fruit}"
        note = (f"{match['q']} {match['unit']} rivet skal i receptet; ett {fruit}skal ger cirka {written}, "
                f"så Smako räknar med {whole}")
        return f"{count} {fruit}{match['rest']}", note
    return body, ""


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
    # "ev. bröd", "salt efter smak": the recipe does not need it to be bought.
    optional: bool = False
    # "nöt- eller blandfärs": the recipe lets the person choose; the dialog asks
    # which (owner decision 2026-12-06). Each choice is {"name", "unit"}.
    choices: list[dict] | None = None


def _base(quantity: float, unit: str) -> tuple[float, str]:
    unit = {"kilo": "kg", "gram": "g"}.get(unit, unit)
    if unit == "hg":
        return quantity * 100, "g"
    value, base = normalize_quantity(quantity, unit)
    return round(value, 3), base


def _name_and_note(rest: str) -> tuple[str, list[str]]:
    notes: list[str] = []
    # "finrivenParmigiano Reggiano": a page ran two words together.
    rest = re.sub(r"(?<=[a-zåäö])(?=[A-ZÅÄÖ][a-zåäö])", " ", rest)
    # "shiitakesvamp(ar)": a plural ending in brackets is part of the word, not a note.
    rest = re.sub(r"(?<=[^\W\d_])\((?:ar|er|or|r|n|na)\)", "", rest)
    for part in re.findall(r"\(([^)]*)\)", rest):
        if part.strip():
            notes.append(part.strip())
    name = re.sub(r"\([^)]*\)", " ", rest)
    name = re.sub(r"\s(?:à|á)\s.*$", " ", name)
    name = _BRAND.sub(" ", name)
    # "rödvin eller motsvarande mängd matlagningsvin": the same amount of the other food.
    name = re.sub(r"\bmotsvarande\s+mängd\s+", "", name, flags=re.IGNORECASE)
    # "Eko Gräddfil": the person's own choice of organic share decides, not the recipe.
    organic = re.match(r"\s*(?:eko|ekologisk|ekologiska|ekologiskt)\s+(?=\S)", name, re.IGNORECASE)
    if organic:
        name = name[organic.end():]
        notes.append(ORGANIC_NOTE)
    # "strimlat nötkött t ex högrev, ...": the examples are a note; the line asks which.
    examples = re.search(r"\s+(?:t\.?\s?ex\.?|till exempel)\s.*$", name, re.IGNORECASE)
    if examples:
        notes.append(examples[0].strip())
        name = name[: examples.start()]
    serving = _SERVING_NOTE.search(name)
    if serving:
        notes.append(serving[0].strip())
        name = name[: serving.start()]
    # "persilja - färsk", "citron - eko": what follows the dash is a note.
    if " - " in name:
        name, extra = name.split(" - ", 1)
        if extra.strip():
            notes.append(extra.strip())
    # "bland-, vego- eller nötfärs" is one either/or name, not a name and a note.
    if "," in name and not re.search(r"\w-\s*,", name):
        name, extra = name.split(",", 1)
        if extra.strip():
            notes.append(extra.strip())
    # "Parmigiano Reggiano 22 mån", "D.O.P. 14 månader": the age is a note, not another food.
    aged = _AGED.search(name)
    if aged:
        notes.append(aged[0].strip())
        name = name[: aged.start()]
    name = re.sub(r"\s+", " ", name).strip(" .;:-–")
    return name[:120], notes


ORGANIC_NOTE = "receptet anger ekologisk; hur mycket ekologiskt du köper följer dina val"
_SPRIG = re.compile(r"([^\W\d_]{3,}?)kvist(?:ar|en|arna)?", re.IGNORECASE)
# "2 selleristjälkar" is two stalks of celery, as "2 stjälkar selleri".
_STALK = re.compile(r"([^\W\d_]{3,}?)stjälk(?:ar|en|arna)?", re.IGNORECASE)
_AGED = re.compile(r"\s+(?:d\.?o\.?p\.?\s*)?\d+\s*(?:mån|månader|månaders)\.?\s*$", re.IGNORECASE)


_COLOURS = {"rött": "rött", "röd": "rött", "rod": "rött", "vitt": "vitt", "vit": "vitt",
            # "Sill, inlagd", "dragon, färsk": the same rule for a word naming the form.
            "inlagd": "inlagd", "inlagda": "inlagd", "färsk": "färsk", "färska": "färsk",
            "torkad": "torkad", "torkade": "torkad", "rökt": "rökt"}


def _coloured(name: str, notes: list[str], library_use) -> str:
    """"matlagningsvin, rött" names a red cooking wine; the colour is not a note.

    Only when the coloured name is one Smako knows: the colour is never guessed.
    """
    if not name or not notes or (colour := _COLOURS.get(notes[0].casefold().strip())) is None:
        return name
    coloured = f"{colour} {name}"
    known = _lookup(coloured, library_use or _library_use)[0]
    if known is None or not canonicalize_ingredient_name(known).startswith(colour):
        return name
    notes.pop(0)
    return coloured


_ADJECTIVES = {"gula": "gul", "röda": "röd", "gröna": "grön", "vita": "vit", "svarta": "svart",
               "färska": "färsk", "stora": "stor", "små": "liten", "kokta": "kokt", "torkade": "torkad"}


def _candidates(name: str) -> list[str]:
    """The name as written, then simple singular and plural forms of the last word.

    Only used to look the name up among the names Smako's own recipes use;
    the person sees and can change the result before anything is planned.
    """

    words = name.casefold().split()
    if len(words) > 2 and words[-2] == "i" and words[-1] in _TRAILING:
        words = words[:-2]
    while len(words) > 1 and words[-1] in _TRAILING:
        words.pop()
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
    if last.endswith("or") and len(last) >= 6:
        forms.append(last[:-1])  # "avokador" -> "avokado"
    bare = list(head)
    while bare and bare[0] in _PREPARED:
        bare.pop(0)
    # "hackad färsk rosmarin": the preparation goes, the form "färsk" stays.
    kept = [w for w in head if w == "färsk" or w not in _PREPARED]
    heads = [list(h) for h in dict.fromkeys(tuple(h) for h in (head, kept, bare))]
    return list(dict.fromkeys([name.casefold(), *(" ".join([*h, form]) for h in heads for form in forms)]))


def _library_use(name: str) -> tuple[str | None, str | None]:
    """The name Smako's recipes know this by, and the unit they use for it."""

    from app.services.pantry_usage import usual_recipe_use

    written = set(name.casefold().split())
    for candidate in _candidates(name):
        if not _same_form(written, candidate):
            continue
        use = usual_recipe_use(candidate)
        if use.get("used_in_recipes"):
            # "stor skivad tomat", "pressad vitlöksklyfta": the row names the food that is bought.
            # Owner 2026-12-06: meat, poultry and fish are also sold cut ("strimlad kyckling"),
            # and a size can be part of a product's name ("stora vita bönor"): those stay.
            words = candidate.split()
            while len(words) > 1 and (words[0] in _CUT_ONLY or words[0] in _SIZES):
                words.pop(0)
            plain = " ".join(words)
            if plain != candidate and not _SOLD_CUT.search(plain):
                bare = usual_recipe_use(plain)
                sized = set(candidate.split()) & _SIZES
                if (bare.get("used_in_recipes") and bare.get("unit") == use.get("unit")
                        and (not sized or bare.get("form") == "raw_edible")):
                    return plain, bare.get("unit")
            return candidate, use.get("unit")
    return None, None


# Words before a food that only say how it is cut or warmed; never another product.
# Forms that are other products (fryst, färsk, malen, riven, krossade, skalade) are not here.
_SIZES = {"stor", "stora", "liten", "små", "medelstor", "medelstora", "mellanstor", "mellanstora"}
_CUT_ONLY = _PREPARED - _SIZES - {"färsk", "färska", "fryst", "frysta", "malen", "mald", "malda", "nymalen", "nymald",
                                  "grovmalen", "finmalen", "grovmald", "riven", "rivna", "rivet", "finriven", "finrivet",
                                  "finrivna", "grovriven", "svensk", "svenskt", "svenska"}
# Foods a shop also sells cut, so a cut word before them stays in the name.
_SOLD_CUT = re.compile(
    r"kyckling|kött|fläsk|nöt|kalv|lamm|biff|filé|kotlett|lax|torsk|fisk|räk|sej|kolja|skinka|bacon|korv|"
    r"kalkon|anka|ank|vilt|älg|hjort|rådjur",
    re.IGNORECASE,
)


def _same_form(written: set[str], candidate: str) -> bool:
    """False when Smako's name for the candidate is another form of the food.

    "färsk timjan" is not Smako's dried timjan; "passerade tomater" is not the
    fresh tomato Smako's general name rules fold it into.
    """

    canonical = canonicalize_ingredient_name(candidate)
    if written & {"färsk", "färska"} and canonical in _DRIED_IN_SMAKO:
        return False
    processed = written & _PROCESSED
    return not processed or bool(processed & set(canonical.split()))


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
    if expanded := _suspended(name, library_use):
        return _lookup(expanded, library_use)
    # "halloumi eller grillost": the recipe itself allows either; the first one
    # Smako knows is used, and the person sees which.
    parts = [part.strip() for part in re.split(r"\s+eller\s+", name) if part.strip()]
    # "rödvin eller matlagningsvin": the wine is bought at Systembolaget; cooking wine of its colour is not.
    colours = [_COLOURS[w] for p in parts if _SYSTEMBOLAGET.fullmatch(p)
               for w in re.findall(r"röd|rött|vitt|vit", p.casefold())]
    if colours:
        parts = [f"{colours[0]} {p}" if p.casefold() == "matlagningsvin" else p for p in parts]
    if len(parts) > 1:
        found: dict[str, tuple[str | None, str]] = {}
        for part in parts:
            known, unit, note = _lookup(part, library_use)
            if known is not None and known not in found:
                found[known] = (unit, note)
        if found:
            known, (unit, note) = next(iter(found.items()))
            if len(found) > 1:
                offered = _OFFERED.get()
                if offered is not None and not offered:
                    offered.extend({"name": k, "unit": u} for k, (u, _) in found.items())
                chosen = f"Receptet låter dig välja: {' eller '.join(found)}."
            else:
                chosen = f"Receptet anger {' eller '.join(parts)}; Smako räknar med {known}."
            return known, unit, f"{chosen} {note}".strip()
    known, unit = library_use(name)
    if known is not None:
        return known, unit, ""
    aliases = name_aliases()
    for candidate in _candidates(name):
        alias = aliases.get(candidate)
        if alias:
            known, unit = library_use(alias["name"])
            if known is None and alias["name"] in reviewed_catalogue():
                # The alias names a food bound to reviewed products (pecorino, sesamolja).
                known, unit = reviewed_catalogue()[alias["name"]]
            if known is not None:
                return known, unit, f"Smako använder namnet {known}. {alias['basis']}"
    catalogue = reviewed_catalogue()
    for candidate in _candidates(name):
        if candidate in catalogue:
            return *catalogue[candidate], ""
    # Words a page ran together ("nymalensvartpeppar", "färsktimjan").
    glued = _GLUED.match(name.casefold().strip())
    if glued:
        # A preparation goes ("finhackadevitlöksklyftor"); a form ("färsktimjan") stays.
        if glued[1] in _PREPARED and glued[1] not in _FORMS:
            return _lookup(glued[2], library_use)
        return _lookup(f"{glued[1]} {glued[2]}", library_use)
    return None, None, ""


_FORMS = {"färsk", "färska", "torkad", "torkade"}
_GLUED_WORDS = ("nymalen", "nymald", "grovmalen", "finmalen", "torkad", "torkade", "färsk", "färska", "finhackad",
                "finhackade", "grovhackad", "grovhackade", "hackad", "hackade", "riven", "finriven", "finrivet",
                "finrivna", "strimlad", "strimlade", "tärnad", "tärnade")
# Longest first: "finhackadevitlöksklyftor" is "finhackade" + "vitlöksklyftor".
_GLUED = re.compile(r"^(" + "|".join(sorted(_GLUED_WORDS, key=len, reverse=True)) + r")([^\W\d_]{4,})$")
# An optional leading word names the kind: "köttfärs nöt- eller blandfärs".
_SUSPENDED = re.compile(r"^(?:[^\W\d_]+\s+)?((?:[^\W\d_]+-\s*,?\s*)+)(?:och|eller)\s+([^\W\d_]+)$")


def _suspended(name: str, library_use) -> str | None:
    """"bland-, vego- eller nötfärs" -> "blandfärs eller vegofärs eller nötfärs".

    The shared ending is taken from the last word only when it makes a name
    Smako knows; otherwise the line stays as written.
    """

    match = _SUSPENDED.match(name.casefold().strip())
    if not match:
        return None
    heads = re.findall(r"([^\W\d_]+)-", match[1])
    last = match[2]
    catalogue = reviewed_catalogue()
    for size in range(len(last) - 2, 2, -1):
        tail = last[-size:]
        names = [head + tail for head in heads]
        if any(library_use(n)[0] is not None or n in catalogue for n in names):
            return " eller ".join([*names, last])
    return None


# Owner decision 2026-12-10: Matvaretabellen publishes no piece weight for a red
# onion; one is counted as a yellow onion, shown as approximate.
_PIECE_LIKE = {"rödlök": "gul lök"}
# Owner decision 2026-12-10: "1 st koriander" is one bunch or pot of the fresh
# herb, like "1 kruka": the smallest package in the person's area.
_FRESH_HERBS = {"persilja", "bladpersilja", "koriander", "dill", "basilika", "mynta", "gräslök", "körvel"}
HERB_NOTE = "ett styck färsk ört räknas som en kruka eller ett knippe"
# 2026-12-16: "1 baguette" is one baguette as the shop sells it; they weigh 150-400 g.
BAGUETTE_NOTE = "en baguette räknas som butikens vanliga storlek"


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
        like = _PIECE_LIKE.get(canonical) if unit == "st" and not clove else None
        # A weight can belong to one kind only: a chicken fillet is not a chicken.
        food = amount_conversions().get(known.casefold()) or amount_conversions().get(like or canonical)
        if not food:
            return None
        per = (food.get("g_per_ml") if unit == "ml"
               else food.get("clove_g") if clove else food.get("piece_g"))
        if not per:
            return None
        grams, note = amount * per, (f"ungefärlig vikt, räknat som en {like} ({per:g} g) enligt Matvaretabellen, "
                                     "ändra om du vet vikten" if like else
                                     f"ungefärlig vikt {food.get('source_label', 'enligt Matvaretabellen')}, "
                                     "ändra om du vet vikten")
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


def _per_cm(known: str, cm: float, recipe_unit: str | None) -> tuple[float, str] | None:
    """Grams for "4 cm ingefära" from Matvaretabellen's published weight of 1 cm of root."""

    food = amount_conversions().get(canonicalize_ingredient_name(known))
    if recipe_unit != "g" or not food or not food.get("cm_g") or not 0 < cm <= 50:
        return None
    grams = round(cm * food["cm_g"], 1)
    return grams, "ungefärlig vikt enligt Matvaretabellen, ändra om du vet vikten"


def _per_stalk(known: str, stalks: float, recipe_unit: str | None) -> tuple[float, str] | None:
    """Grams for "2 stjälkar selleri" from Matvaretabellen's published weight of one stalk."""

    food = amount_conversions().get(canonicalize_ingredient_name(known))
    if recipe_unit != "g" or not food or not food.get("stalk_g") or not 0 < stalks <= 30:
        return None
    return round(stalks * food["stalk_g"]), "ungefärlig vikt enligt Matvaretabellen, ändra om du vet vikten"


def _portion(known: str, portions: float, recipe_unit: str | None) -> tuple[float, str] | None:
    """Uncooked grams for "4 port ris" from Matvaretabellen's published portion."""

    food = amount_conversions().get(canonicalize_ingredient_name(known))
    if recipe_unit != "g" or not food or not food.get("portion_g"):
        return None
    grams = round(portions * food["portion_g"])
    return (grams, "okokt portionsvikt enligt Matvaretabellen, ändra om du vet vikten") if grams > 0 else None


PANTRY_NOTE = "efter smak; Smako räknar med att du har det hemma (Har du hemma?)"
SALT_NOTE = "Smako räknar med att du har salt hemma"
# Owner decision 2026-12-07: pepper of any colour without an amount is at home,
# like salt. Other dried spices without an amount, or counted in pieces ("1
# lagerblad"), are one package of the smallest size (fill_packs).
_PEPPER = {"vitpeppar", "svartpeppar", "peppar", "kryddpeppar", "rosépeppar", "grönpeppar"}
PEPPER_NOTE = "Smako räknar med att du har peppar hemma"
SPICE_NOTE = "kryddan köps som en förpackning"
# Owner decision 2026-12-08: a long-keeping condiment without an amount, likewise.
CONDIMENT_NOTE = "ingen mängd i receptet; köps som en förpackning"
# Plain salt in any grain. Flavoured salt (örtsalt, vitlökssalt) is another food.
_SALT = {"salt", "bordssalt", "havssalt", "grovt salt", "fint salt", "grovsalt", "flingsalt", "kosher salt",
         "finkornigt salt", "grovkornigt salt", "fingsalt", "salt flingor", "saltflingor", "malt salt"}


def _salt(name: str, library_use) -> bool:
    """"1 tsk salt", "2 krm havssalt", "1/2 tsk salt och peppar": salt, alone or with other staples."""

    parts = [part.strip().casefold() for part in re.split(r"\s+(?:och|&)\s+|\s*,\s*", name) if part.strip()]
    if not any(part in _SALT for part in parts):
        return False
    return all(part in _SALT or _staples_only(part, library_use) for part in parts)


def parse_line(text: str, *, library_use=None) -> IngredientLine:
    library_use = library_use or _library_use
    original = _text(text)[:300]
    if not original:
        return IngredientLine(text="", name="", quantity=None, unit=None, status="heading")
    if original.endswith(":") or (original.isupper() and len(original.split()) <= 3 and not re.search(r"\d", original)):
        return IngredientLine(text=original, name="", quantity=None, unit=None, status="heading")
    bare = re.sub(r"\s*\(.*?\)\s*", " ", original).strip(" .:").casefold()
    if bare in _HEADINGS:
        return IngredientLine(text=original, name="", quantity=None, unit=None, status="heading")
    optional = bool(_OPTIONAL.search(original))
    body = _OPTIONAL.sub("", original).strip() or original
    body = _unglued(body, library_use)
    body, zest_note = _zest(body)
    token = _OFFERED.set([])
    try:
        line = _parse_line(original, body, library_use)
        offered = _OFFERED.get()
    finally:
        _OFFERED.reset(token)
    if len(offered) > 1 and line.name in {choice["name"] for choice in offered}:
        line.choices = offered
    if not line.choices and (asked := _asked(original, body, line, library_use)):
        line = asked
    if zest_note:
        line.note = "; ".join(filter(None, [zest_note, line.note]))
    taste = re.search(r"efter smak|till servering|att strö över", original, re.IGNORECASE)
    if line.status in ("no_amount", "unit_differs", "matched") and line.name and (
            line.status == "no_amount" or line.unit == "st") and _staples_only(line.name, library_use):
        # "salt", "1 st salt", "olja att steka i": the staple is usually at home.
        line.status, line.quantity, line.unit = "pantry", None, None
        line.note = "; ".join(dict.fromkeys(filter(None, [*line.note.split("; "), *PANTRY_NOTE.split("; ")])))
    elif line.status not in ("pantry", "not_bought", "heading") and line.name and _salt(line.name, library_use):
        # Owner decision 2026-12-06: salt is at home, whatever amount the recipe gives.
        amount = re.sub(r"\s*\(.*?\)", "", original).strip()
        line.status, line.quantity, line.unit, line.packs = "pantry", None, None, None
        line.note = "; ".join(filter(None, [f"{amount} i receptet", SALT_NOTE]))
    elif line.status == "no_amount" and line.name.casefold() in _PEPPER:
        line.status = "pantry"
        line.note = "; ".join(filter(None, [line.note, PEPPER_NOTE]))
    elif line.status in ("no_amount", "unit_differs", "matched") and (
            line.status == "no_amount" or line.unit == "st") and _spice(line.name, library_use):
        # "muskot, finriven", "1 lagerblad": one small package, never a guessed weight.
        line.recipe_unit = _lookup(line.name, library_use)[1]
        line.status, line.quantity, line.unit, line.packs = "needs_amount", None, None, 1.0
        line.note = "; ".join(filter(None, [line.note, SPICE_NOTE]))
    elif line.status == "no_amount" and _condiment(line.name, library_use):
        # "balsamvinäger": one small bottle, never a guessed amount.
        line.recipe_unit = _lookup(line.name, library_use)[1]
        line.status, line.quantity, line.unit, line.packs = "needs_amount", None, None, 1.0
        line.note = "; ".join(filter(None, [line.note, CONDIMENT_NOTE]))
    line.optional = optional or bool(taste and line.status in ("no_amount", "pantry"))
    return line


def _spice(name: str, library_use) -> bool:
    known = _lookup(name, library_use)[0]
    return bool(known) and canonicalize_ingredient_name(known) in DRIED_SPICES


def _condiment(name: str, library_use) -> bool:
    known = _lookup(name, library_use)[0]
    return bool(known) and canonicalize_ingredient_name(known) in LONG_KEEPING_CONDIMENTS


def _staples_only(name: str, library_use) -> bool:
    """"salt", "salt och peppar": only staples, none counted in pieces."""

    parts = [part for part in re.split(r"\s+(?:och|&)\s+|\s*,\s*", name) if part.strip()]
    for part in parts:
        known = part if canonicalize_ingredient_name(part) in _STAPLES else _lookup(part, library_use)[0]
        if not known or canonicalize_ingredient_name(known) not in _STAPLES or _converted(known, 1, "st", "g"):
            return False
    return bool(parts)


def _parse_line(original: str, body: str, library_use) -> IngredientLine:
    match = _LINE.match(body)
    if not match:
        # A unit without a number ("st svartpeppar") is no amount either.
        first, _, rest = body.partition(" ")
        bare = rest if rest and (_UNITS.get(first.casefold().rstrip(".")) or first.casefold() in _PACKS) else body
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
    raw_unit = "cm" if raw_unit == "centimeter" else raw_unit
    rest = match["rest"]
    unit_key = _UNITS.get(raw_unit)
    if raw_unit and unit_key is None and raw_unit not in _PACKS:
        # Not a unit: the word belongs to the name ("2 gula lökar").
        rest = f"{match['unit']} {rest}".strip()
    name, name_notes = _name_and_note(rest)
    name = _coloured(name, name_notes, library_use)
    if raw_unit in ("burk", "burkar") and (fresh := _lookup(name, library_use)[0]) in _CANNED:
        # "1 burk körsbärstomater" is the canned food, never the fresh one.
        name = _CANNED[fresh]
    notes.extend(name_notes)
    if unit_key in (None, "st") and raw_unit not in _PACKS and (sprig := _SPRIG.fullmatch(name)):
        # "2 timjankvistar" is two sprigs: a pack word, never a guessed weight.
        name, raw_unit = sprig[1].casefold(), "kvist"
        if name.endswith("e") and not _lookup(name, library_use)[0]:
            name = name[:-1] + "a"  # "persiljekvist" -> persilja
    elif (unit_key in (None, "st") and raw_unit not in _PACKS and (stalk := _STALK.fullmatch(name))
          and _lookup(stalk[1], library_use)[0]):
        name, raw_unit = stalk[1].casefold(), "stjälk" if quantity == 1 else "stjälkar"
    elif (unit_key in (None, "st") and raw_unit not in _PACKS and name.casefold().startswith("stjälk")
          and _lookup(name, library_use)[0] and _per_stalk(_lookup(name, library_use)[0], 1, "g")):
        # "2 stjälkselleri": two stalks, not two heads.
        raw_unit = "stjälk" if quantity == 1 else "stjälkar"
    if raw_unit in ("kvist", "kvistar") and _lookup(f"färsk {name.casefold()}", library_use)[0]:
        # A sprig is the fresh herb; Smako's plain "timjan" is dried.
        name = f"färsk {name.casefold()}"
    if raw_unit in ("nypa", "nypor") and not _not_bought(name):
        # Owner decision 2026-12-05: a pinch has no defined weight. It is "efter
        # smak": a staple goes to "Har du hemma?", anything else is a row to fill in.
        known, _, alias_note = _lookup(name, library_use)
        notes.extend([f"{match['q']} {raw_unit} i receptet"] + ([alias_note] if alias_note else []))
        return IngredientLine(text=original, name=known or name, quantity=None, unit=None, status="no_amount",
                              note="; ".join(notes))
    if raw_unit in _PACKS:
        weight = _PACK_WEIGHT.search(rest)
        if weight:
            each, base = _base(float(weight["q"].replace(",", ".")), weight["unit"].casefold())
            # "2 burkar, 400 g" weighs each can; "10 ark filodeg, ca 270 g" weighs all
            # the sheets together. Slices, sheets and cloves are pieces, not packages:
            # their weight is the total unless the recipe writes "à".
            total = raw_unit not in _PACKAGES and quantity > 1 and not _EACH_WEIGHT.search(rest)
            amount, unit = (round(each, 3) if total else round(each * quantity, 3)), base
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
            # "4 cm ingefära" (published weight per cm of root), "2 ark nori" (one sheet is one piece).
            measured = (_per_cm(known, quantity, recipe_unit) if raw_unit == "cm"
                        else _converted(known, quantity, "st", recipe_unit) if raw_unit == "ark"
                        else _per_stalk(known, quantity, recipe_unit) if raw_unit in ("stjälk", "stjälkar")
                        else None) if known else None
            if measured:
                notes.append(f"{match['q']} {raw_unit}, {measured[1]}")
                return IngredientLine(text=original, name=known, quantity=measured[0], unit="g", status="converted",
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
    if unit == "st" and recipe_unit != "st" and (weight := _EACH_WEIGHT.search(rest)):
        each, base = _base(float(weight["q"].replace(",", ".")), weight["unit"].casefold())
        if recipe_unit in (None, base) and 0 < each * quantity <= 100000:
            amount, unit = round(each * quantity, 3), base
            notes.append("mängden enligt receptets vikt")
    if known is not None and recipe_unit and recipe_unit != unit and raw_unit not in _PACKS:
        # The recipe itself may also state the amount in Smako's unit
        # ("15 dl vetemjöl, 900 g"). Use that; never convert by density here.
        for stated in _PACK_WEIGHT.finditer(" ".join(name_notes)):
            value, base = _base(float(stated["q"].replace(",", ".")), stated["unit"].casefold())
            if base == recipe_unit and 0 < value <= 100000:
                amount, unit = value, base
                notes.append("mängden enligt receptets vikt")
                break
    if (known is not None and unit == "st" and raw_unit in ("st", "styck", "stycken") and recipe_unit and recipe_unit != unit
            and canonicalize_ingredient_name(known) in _FRESH_HERBS):
        notes.append(HERB_NOTE)
        return IngredientLine(text=original, name=known, quantity=None, unit=None, status="needs_amount",
                              note="; ".join(notes), recipe_unit=recipe_unit, packs=amount)
    if known == "baguette" and unit == "st":
        notes.append(BAGUETTE_NOTE)
        return IngredientLine(text=original, name=known, quantity=None, unit=None, status="needs_amount",
                              note="; ".join(notes), recipe_unit=recipe_unit, packs=amount)
    if known == "chilipulver" and unit == "st":
        # "1 chilipeppar" is a fresh fruit, not the spice.
        return IngredientLine(text=original, name=name, quantity=amount, unit=unit, status="unknown",
                              note="; ".join(name_notes))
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


def facts_from_page(page: str, url: str) -> dict:
    """What Smako takes from a page: name, portions, time and the ingredient lines as written."""

    final_url, site = checked_url(url)
    node = recipe_data(page)
    lines = node.get("recipeIngredient") or node.get("ingredients")
    lines = [lines] if isinstance(lines, str) else lines
    return {
        "url": final_url,
        "site": site,
        "name": _text(node.get("name"))[:150] or "Recept från " + site,
        "servings": servings_from(node.get("recipeYield")),
        "total_minutes": total_minutes(node),
        "lines": [line for line in lines[:MAX_LINES] if isinstance(line, str)],
    }


def draft_from_page(page: str, url: str, *, today: str | None = None, library_use=None) -> dict:
    """A reviewable recipe draft: name, portions, lines and the source link."""

    return draft_from_facts(facts_from_page(page, url), today=today, library_use=library_use)


def draft_from_facts(facts: dict, *, today: str | None = None, library_use=None) -> dict:
    """The draft of a page that has been read; the lines are always read with today's rules."""

    site, name = facts["site"], shown_name(facts["name"])
    lines = [parse_line(line, library_use=library_use) for line in facts["lines"]]
    lines = [line for line in lines if line.status != "heading" or line.text]
    for line in lines:
        # A part's own name ("Annas saftiga lussebullar" in "… med kesella") heads its lines.
        words = line.text.casefold().split()
        if line.status == "no_amount" and len(words) >= 2 and name.casefold().startswith(line.text.casefold()):
            line.status, line.name, line.note = "heading", "", ""
    lowercase = sum(1 for line in lines if line.text[:1].islower() or line.text[:1].isdigit())
    for line, after in pairwise(lines):
        # A part of the dish ("Köttfärssås", "Ostbechamel") heads the lines that make it.
        # Only on a page whose lines otherwise start in lower case or with an amount.
        if (line.status == "no_amount" and line.text[:1].isupper() and not re.search(r"[\d,(]", line.text)
                and after.status != "heading" and after.text[:1].isdigit() and lowercase * 2 > len(lines)):
            line.status, line.name, line.note = "heading", "", ""
    ingredient_lines = [line for line in lines if line.status != "heading"]
    digest = hashlib.sha256("\n".join(line.text for line in ingredient_lines).encode()).hexdigest()
    draft = {
        "name": name,
        "servings": facts["servings"],
        "ingredients": [asdict(line) for line in lines],
        "instructions": [f"Tillagningen finns i originalreceptet på {site}."],
        "source": {
            "url": facts["url"],
            "site": site,
            "retrieved_at": today or datetime.now(UTC).date().isoformat(),
            **({"total_minutes": facts["total_minutes"]} if facts["total_minutes"] else {}),
        },
        "ingredients_sha256": digest,
    }
    _recount(draft)
    return draft


def _recount(draft: dict) -> None:
    counts: dict[str, int] = {}
    for line in draft["ingredients"]:
        counts[line["status"]] = counts.get(line["status"], 0) + 1
    ingredient_lines = [line for line in draft["ingredients"] if line["status"] != "heading"]
    draft["counts"] = counts
    draft["prefilled"] = sum(1 for line in ingredient_lines if line["quantity"] is not None)
    draft["lines"] = len(ingredient_lines)


# Pack words where the package size varies a lot (a pot of basil, a bunch of
# dill): the smallest package, so the product Smako picks is bought once.
_SMALLEST_PACKAGE = {"kruka", "krukor", "krukar", "knippe", "knippen", "huvud"}


def fill_packs(draft: dict, one_package) -> dict:
    """"1 burk krossade tomater": the amount in one usual package of the food.

    Owner decision 2026-12-05. ``one_package(name, smallest=...)`` gives a size
    from the products of that name in the person's area, or None. Only lines
    whose food Smako knows, in Smako's unit; the person sees the amount and the
    note, and can change it or pick the exact product instead.
    """

    for line in draft["ingredients"]:
        if line["status"] != "needs_amount" or not line.get("packs") or not line.get("recipe_unit"):
            continue
        pack_word = _LINE.match(_OPTIONAL.sub("", line["text"]).strip())
        smallest = bool(pack_word and (pack_word["unit"] or "").casefold().rstrip(".") in _SMALLEST_PACKAGE
                        ) or SPICE_NOTE in line["note"] or CONDIMENT_NOTE in line["note"] or HERB_NOTE in line["note"]
        found = one_package(line["name"], smallest=smallest)
        if (found and found["unit"] == "ml" and line["recipe_unit"] == "g"
                and canonicalize_ingredient_name(line["name"]) == "crème fraiche"):
            found = {**found, "unit": "g"}  # Owner decision 2026-12-13: 1 ml counts as 1 g.
        if not found or found["unit"] != line["recipe_unit"] or not found["quantity"] > 0:
            continue
        packs = line["packs"]
        size = f"{found['quantity']:g} {found['unit']}"
        kind = "minsta" if smallest else "vanliga"
        explained = (f"räknat som {packs:g} förpackningar à {size} (den {kind} storleken)" if packs != 1 else
                     f"räknat som en förpackning à {size} (den {kind} storleken)")
        line.update(quantity=round(packs * found["quantity"], 3), unit=found["unit"], status="converted",
                    note="; ".join(filter(None, [line["note"], f"{explained}, ändra om din är en annan"])))
    _recount(draft)
    return draft


def draft_from_link(url: str) -> dict:
    final_url, page = fetch_page(url)
    return draft_from_page(page, final_url)
