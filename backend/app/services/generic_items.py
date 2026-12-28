"""Which products a generic shopping-list row ("banan", "kaffe") may be bought as.

A generic row used to accept every product whose name merely contained the
typed words, so "banan" was bought as banana yoghurt and "smör" as butter
flavoured popcorn. A row is now a product only when the word names the goods:

* the word is in the product name as its own word (plural and definite forms
  count, and a few listed compounds such as bryggkaffe for kaffe);
* it is not a flavour or a part of a mix ("med smör", "banan & vanilj");
* and the store's own category agrees. A category that names the goods
  accepts the product. A specific category that does not, rejects it. The same
  product in another chain shares that evidence through its GTIN or its exact
  name and brand. Where only broad categories exist ("Skafferi"), the word
  must be the first or last word of the name.

Nothing here prices or ranks a product, and exact product choices do not pass
through this filter. Recipes keep their own reviewed product links.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path

from app.services.pure_memo import pure_memo
from app.services.universe_retirement import on_retire

VERSION = "generic-items-v1"

_TOKEN = re.compile(r"[a-z0-9]+|&|,|/")
_SEPARATORS = frozenset({"&", ",", "/"})
# Endings that keep a Swedish noun the same goods: banan/bananer, ägg/äggen.
_ENDINGS = frozenset({"", "er", "ar", "or", "n", "en", "et", "r", "ter", "s", "na", "erna", "arna", "orna"})
# The word after these is a flavour or an ingredient, not the goods.
_FLAVOUR_BEFORE = frozenset({"med", "smak", "smaksatt", "av", "och", "i", "a", "till", "for", "pa", "utan", *_SEPARATORS})
_LIST_AFTER = frozenset({"och", *_SEPARATORS})
# Words that may stand before the goods without changing what it is.
_LEADING = frozenset(
    ["ekologisk", "ekologiska", "ekologiskt", "eko", "krav", "svensk", "svenska", "svenskt", "farsk", "farska", "farskt", "fryst", "frysta", "glutenfri", "glutenfritt", "laktosfri", "laktosfritt", "mini", "stor", "stora", "liten", "sma", "extra", "original", "klassisk", "naturell", "vegansk", "kokt", "kokta", "torkad", "torkade", "hel", "hela", "mald", "malet", "fast", "mjolig", "rod", "roda", "gul", "gula", "gron", "grona", "vit", "vita", "svart", "svarta", "ny", "nya", "sot", "sota", "fin", "fina", "grov", "grova", "mild", "lagrad"]
)
_PACK = re.compile(r"^\d+(p|pack|st|g|kg|ml|cl|l|dl)?$|^(pack|st|klass|styck|kg|g|ml|l|eko|krav|ca)$")
# Compounds that are the same goods as their last part. Other compounds are
# other goods: jordnötssmör is not smör and kokosmjölk is not mjölk.
_COMPOUNDS = {
    "kaffe": {"bryggkaffe", "kokkaffe", "snabbkaffe", "bonkaffe", "espressokaffe"},
    "mjolk": {"mellanmjolk", "lattmjolk", "standardmjolk", "minimjolk", "helmjolk", "lantmjolk"},
    "fars": {"notfars", "blandfars", "flaskfars", "kycklingfars", "hogrevsfars"},
    # QA 2026-12-27: the stores write nötfärs, ärter and spaghetti.
    "kottfars": {"notfars", "blandfars"},
    "arta": {"arter"},
    "artor": {"arter"},
    "spagetti": {"spaghetti"},
    "vindruvor": {"druvor"},
    "selleri": {"rotselleri", "blekselleri", "stjalkselleri"},
    "ris": {"jasminris", "basmatiris", "arborioris", "avorioris", "carnaroliris", "fullkornsris", "langkornsris"},
    "ost": {"hushallsost", "prastost", "herrgardsost", "greveost", "hardost"},
    "gradde": {"vispgradde", "matlagningsgradde", "mellangradde", "matgradde", "kaffegradde"},
    "juice": {"apelsinjuice", "appeljuice"},
    "socker": {"strosocker"},
    "mjol": {"vetemjol"},
    "olja": {"rapsolja", "olivolja"},
    "brod": {"formbrod", "rostbrod", "lantbrod"},
    "buljong": {"buljongtarning", "buljongtarningar", "kycklingbuljong", "honsbuljong", "gronsaksbuljong", "kottbuljong",
                "oxbuljong", "fiskbuljong", "svampbuljong"},
    "fil": {"filmjolk", "mellanfil", "lattfil"},
    "potatis": {"matpotatis"},
    "pasta": {"fullkornspasta", "fullkornpasta", "bonpasta", "linspasta", "fiberpasta", "majspasta", "durumpasta",
              "snabbpasta", "farskpasta"},
}
# Cuts and forms of the same goods: lax is also laxfilé and laxbitar.
_CUTS = frozenset(["file", "fileer", "filer", "bitar", "portioner", "sida", "rygg", "ryggfile", "lar", "larfile", "brost", "brostfile", "vingar", "klubbor"])
# QA 2026-12-27: the stores' shelves say "Färsk fisk" or "Fryst", never "Sej", so lax, sej and
# fiskpinnar were said not to be sold. These shelves fit these goods.
_FROZEN = frozenset({"fryst", "frysta", "djupfryst", "djupfrysta"})
_FISH = ("lax", "torsk", "sej", "kolja", "sill", "stromming", "makrill", "roding", "oring", "abborre", "gos", "gadda",
         "rodspatta", "hoki", "pangasius", "tilapia", "kummel", "fiskpinnar", "fisk")
_SHELVES = {**{fish: _FROZEN | {"fisk"} for fish in _FISH}, "artor": _FROZEN | {"gronsaker"}}
# After the goods' own word these say that it is something made of it: "Apelsin Marmelad" is no apelsin.
_MADE_OF = frozenset(["marmelad", "sylt", "gele", "saft", "juice", "paj", "soppa", "sas", "pure", "glass", "yoghurt", "kvarg",
                      "dryck", "lask", "godis", "kaka", "kakor", "chips", "vinager", "dressing", "buljong", "ketchup",
                      "fruktdryck", "nektar", "granola", "musli", "panerad", "panerade", "varmr"])
# "Makrillfilé i Tomatsås" is not makrill, but it is "makrill i tomatsås". Goods that are usually sold
# in their sauce (sill, fiskbullar, sardiner) are not listed.
_NOT_IN_SAUCE = (*(fish for fish in _FISH if fish not in {"sill", "stromming", "fiskpinnar"}), "bonor")
# The stores write "Kyckling Buljong Tärningar" and people kycklingbuljongtärningar: read both as separate words.
_STOCK = re.compile(r"\b([a-z]*?)(buljong)(tarning[a-z]*)?\b")
# Owner decision 2026-12-27: oxbuljong is "Mörk Oxe", köttbuljong may be oxbuljong and hönsbuljong
# may be kycklingbuljong. Every other kind is only itself, and never the reverse.
_STOCK_KINDS = {"ox": ("oxe",), "kott": ("ox", "oxe"), "hons": ("kyckling",)}
# Never bought for the word, also from a brand with the word in its name ("Vika Bröd").
_OTHER_GOODS = {"brod": frozenset({"knackebrod", "strobrod"}), "buljong": frozenset({"gradde"})}
# A plain name here is the fresh food itself, whatever the shelf is called: "Apelsin Klass 1" lies under Citrusfrukt.
_PRODUCE = frozenset({"frukt", "gront", "gronsaker"})
_CURATED = {
    row["query"].casefold(): row
    for row in json.loads((Path(__file__).parents[1] / "data/shopping_generics.json").read_text(encoding="utf8"))
}


def _curated(query: str) -> dict | None:
    """The reviewed generic a typed name means, also in plural: tomater is the row for tomat."""
    key = query.strip().casefold()
    if key in _CURATED:
        return _CURATED[key]
    words = _goods_words(query)
    if len(words) != 1:
        return None
    for row in _CURATED.values():
        names = _words(row["query"]) + _words(row["name"])
        if len(_words(row["query"])) == 1 and any(same_word(words[0], name) for name in names):
            return row
    return None


def curated_name(query: str) -> str | None:
    """The reviewed generic's own name for what somebody typed: gurkor is gurka."""
    row = _curated(query)
    return row["query"] if row else None


@pure_memo(65536)
def _fold(value: str) -> str:
    text = unicodedata.normalize("NFKD", (value or "").casefold())
    return "".join(c for c in text if not unicodedata.combining(c))


@pure_memo(65536)
def _tokens(value: str) -> tuple[str, ...]:
    text = _fold(value).replace("-", " ")
    return tuple(_TOKEN.findall(_STOCK.sub(r"\1 \2 \3", text) if "buljong" in text else text))


def _words(value: str) -> tuple[str, ...]:
    return tuple(t for t in _tokens(value) if t not in _SEPARATORS)


@pure_memo(4096)
def _goods_words(query: str) -> tuple[str, ...]:
    """The words of a generic that name goods, the goods' own word last.

    Amounts and percentages are properties. In "tonfisk i vatten" and "apelsinjuice utan
    fruktkött" the goods stand before the small word and the rest says which kind.
    """
    words = tuple(w for w in _words(query) if not w[0].isdigit())
    if len(words) > 1 and words[-2] == "buljong" and words[-1].startswith("tarning"):
        words = words[:-1]
    at = next((n for n, word in enumerate(words) if n and word in {"i", "med", "utan"}), None)
    if at is None and len(words) > 1 and words[-1].endswith("sas") and _never_in_sauce(words[-2]):
        at = len(words) - 1  # "vita bönor tomatsås"
    if at is None or at == len(words) - 1 and words[at] in {"i", "med", "utan"}:
        return words
    kind = tuple(w for w in words[at:] if w not in {"i", "med"})
    return (*words[: at - 1], *kind, words[at - 1])


@pure_memo(4096)
def _names_the_form(query: str) -> bool:
    """"ananas i juice" says which goods it is, so the store's shelf decides nothing more."""
    words = [w for w in _words(query) if not w[0].isdigit()]
    return any(word in {"i", "med", "utan"} for word in words[1:-1])


def _never_in_sauce(head: str) -> bool:
    return any(_head_matches(goods, head) for goods in _NOT_IN_SAUCE)


def unasked_sauce(query: str, name: str) -> str | None:
    """The sauce these goods lie in, when the row does not ask for it."""
    wanted = _goods_words(query)
    if not wanted or not _never_in_sauce(wanted[-1]) or any(word.endswith("sas") for word in wanted):
        return None
    return next((word.casefold() for word in re.findall(r"\w+", name) if _fold(word).endswith("sas")), None)


def sold_only_as(prepared, query: str, store_ids) -> str | None:
    """"makrill i tomatsås" when that is the only makrill these stores have."""
    products, index = prepared.universe.products, generic_item_index(prepared)
    for position in sorted(generic_search_positions(prepared, query)):
        sauce = unasked_sauce(query, products[position].name)
        if sauce and products[position].store_id in store_ids and index.accepts(asked := f"{query.strip()} i {sauce}", position):
            return asked
    return None


def same_word(first: str, second: str) -> bool:
    """The same noun in another number or form, never another word."""
    if first == second:
        return True
    short, long = (first, second) if len(first) <= len(second) else (second, first)
    if len(short) >= 3 and long.startswith(short) and long[len(short):] in _ENDINGS:
        return True
    if len(short) >= 4 and short[-1] == "a" and long in {short[:-1] + "or", short[:-1] + "orna"}:
        return True
    return len(short) >= 4 and short[-1] == "e" and long in {short[:-1] + "ar", short[:-1] + "arna"}


def _same_qualifier(first: str, second: str) -> bool:
    """The same word before the goods: "fryst broccoli" is "Broccoli Buketter Frysta"."""
    return same_word(first, second) or (first in _FROZEN and second in _FROZEN)


def _kinds(wanted: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    """The words before the goods, each with the other words that may stand for it."""
    stock = wanted[-1] == "buljong"
    return tuple((word, *(_STOCK_KINDS.get(word, ()) if stock else ())) for word in wanted[:-1])


@pure_memo(4096)
def _shelves(words: tuple[str, ...]) -> frozenset[str]:
    """Shelf words that fit these goods although they do not name them."""
    head = words[-1]
    fitting = next((shelves for goods, shelves in _SHELVES.items() if _head_matches(goods, head) or _head_matches(head, goods)), frozenset())
    return fitting | (_FROZEN if _FROZEN & set(words[:-1]) else frozenset())


def word_forms(query: str) -> tuple[str, ...]:
    """Search words for the last word of a generic: its base forms and listed compounds."""
    words = _goods_words(query)
    if not words:
        return ()
    head = words[-1]
    forms = {head}
    for ending in sorted(_ENDINGS - {""}, key=len, reverse=True):
        if head.endswith(ending) and len(head) - len(ending) >= 3:
            forms.add(head[: -len(ending)])
    if head.endswith("or") and len(head) >= 5:
        forms.add(head[:-2] + "a")
    if head.endswith("ar") and len(head) >= 5:
        forms.add(head[:-2] + "e")
    for base in tuple(forms):
        forms.update(_COMPOUNDS.get(base, ()))
        forms.update(base + cut for cut in _CUTS)
    return tuple(sorted(forms))


@pure_memo(4096)
def _compounds_of(head: str) -> frozenset[str]:
    return frozenset(_COMPOUNDS.get(head, ())).union(*(compounds for base, compounds in _COMPOUNDS.items() if same_word(head, base)))


def _head_matches(head: str, token: str) -> bool:
    if len(head) >= 3 and token.startswith(head) and token[len(head):] in _CUTS:
        return True
    return token in _compounds_of(head) or same_word(head, token)


def _name_role(query: str, name: str, brand: str | None) -> str | None:
    """None: the words are not in the name. Otherwise flavour, core or mention."""
    wanted = _goods_words(query)
    if not wanted:
        return "core"  # nothing but numbers to go on; the planner's own checks decide
    tokens = _tokens(name)
    words = [t for t in tokens if t not in _SEPARATORS]
    brand_words = set(_words(brand or ""))
    if set(wanted) <= brand_words:
        return "core"  # the row names the brand itself
    kinds = _kinds(wanted)
    if any(not any(_same_qualifier(word, t) for word in same for t in (*words, *brand_words)) for same in kinds):
        return None
    head = wanted[-1]
    hits = [i for i, t in enumerate(tokens) if _head_matches(head, t)]
    if not hits:
        # "Röd Lök" is rödlök: the head word written as two words.
        for i in range(len(tokens) - 1):
            if _head_matches(head, tokens[i] + tokens[i + 1]):
                tokens = [*tokens[:i], tokens[i] + tokens[i + 1], *tokens[i + 2:]]
                hits = [i]
                break
    if not hits:
        return None
    modifiers = {word for same in kinds for word in same}
    role = "flavour"
    for i in hits:
        before = tokens[i - 1] if i else None
        after = tokens[i + 1] if i + 1 < len(tokens) else None
        if before in _FLAVOUR_BEFORE and before not in modifiers:
            continue
        if "for" in tokens[:i] and "for" not in modifiers:
            continue  # "Citronsås för Ugnsbakad Lax" goes with the goods.
        if after in _LIST_AFTER:
            continue
        lead = [t for t in tokens[:i] if t not in _SEPARATORS]
        tail = [t for t in tokens[i + 1:] if t not in _SEPARATORS and not _PACK.match(t)]
        made = [t for before, t in zip(tokens[i:], tokens[i + 1:], strict=False) if t in _MADE_OF and before not in _FLAVOUR_BEFORE]
        if _names_the_form(query):  # "Ananas i Egen Juice" is ananas i juice; "Ananas Jordgubb Juice" is a juice.
            made = [t for n, t in enumerate(tokens[i + 1:], i + 1) if t in _MADE_OF and not _FLAVOUR_BEFORE & set(tokens[i + 1:n])]
        else:
            made = [t for t in made if not any(same_word(word, t) for word in wanted)]
        if made:
            continue
        first = all(t in _LEADING or t in brand_words or any(same_word(m, t) for m in modifiers) for t in lead)
        if first or not tail:
            return "core"
        role = "mention"
    return role


def _category_names(head: str, category: str) -> bool:
    for token in _words(category):
        if _head_matches(head, token):
            return True
        # "Bryggkaffe" names kaffe, and "Gryn" names havregryn.
        if len(token) > len(head) + 1 and token.endswith(head):
            return True
        if len(token) >= 3 and len(head) > len(token) + 1 and (head.endswith(token) or (len(token) >= 5 and head.startswith(token))):
            return True
    return False


class GenericItemIndex:
    """Category evidence shared between the rows of one product. Built once per price data."""

    def __init__(self, prepared):
        self.products = prepared.universe.products
        by_identity, by_label = defaultdict(list), defaultdict(set)
        for position, product in enumerate(self.products):
            label = _fold(product.brand or "") + "|" + _fold(product.name)
            identity = product.gtin or label
            by_identity[identity].append(position)
            by_label[label].add(identity)
        self._by_identity = dict(by_identity)
        self._by_label = dict(by_label)
        self._chain_rows = Counter(p.chain or p.store_id for p in self.products)
        self._category_rows = Counter((p.chain or p.store_id, p.category) for p in self.products)
        self._whole = None

    @classmethod
    def read_ahead(cls, prepared):
        """The index of a list on disk (price_list_on_disk), worked out when it was written."""
        index = object.__new__(cls)
        index.products, index._whole = prepared.universe.products, prepared.ahead.categories
        return index

    def categories(self, position) -> tuple:
        """((category, whether it says what the goods are), ...) of the product's rows in every shop."""
        if self._whole is not None:
            return self._whole[position]
        return tuple(sorted({(p.category, self._specific(p)) for p in map(self.products.__getitem__, self._related(position))},
                            key=repr))

    def _specific(self, product) -> bool:
        """A category narrow enough to say what the goods are.

        A path ("Frukt > Bananer") is narrow. A single name is narrow when it
        holds a small part of a full assortment, as Coop's leaf categories do;
        "Skafferi" or "Mejeri, ost & ägg" say too little to reject a product.
        """
        category = product.category or ""
        if not category or _fold(category) == "okategoriserad":
            return False
        if " > " in category:
            return True
        chain = product.chain or product.store_id
        total = self._chain_rows[chain]
        return total >= 500 and self._category_rows[chain, category] / total < 0.02

    def _related(self, position):
        product = self.products[position]
        label = _fold(product.brand or "") + "|" + _fold(product.name)
        seen = set()
        for identity in {product.gtin or label, *self._by_label.get(label, ())}:
            seen.update(self._by_identity.get(identity, ()))
        return seen

    def reason(self, query: str, position: int) -> str | None:
        """None when the product is the generic; otherwise why it is not."""
        product = self.products[position]
        role = _name_role(query, product.name, product.brand)
        if role is None:
            return "the words are not in the product name"
        if role == "flavour":
            return "the word is a flavour or one part of a mix"
        curated = _curated(query)
        if curated:
            words = _words(product.name)
            if any(same_word(_fold(excluded), w) for excluded in curated.get("exclude", ()) for w in words):
                return "a prepared or preserved form the generic does not ask for"
        wanted = _goods_words(query)
        if not wanted:
            return None
        head = wanted[-1]
        if _OTHER_GOODS.get(head, frozenset()) & set(_words(product.name)):
            return "another kind of goods with the word in it"
        if "utan" in _words(product.name) and "med" in _words(query):
            return "without what the row asks for"
        if unasked_sauce(query, product.name):
            return "prepared in a sauce the generic does not ask for"
        if set(wanted) & set(_words(product.brand or "")):
            # The row names a brand ("coca cola", "zoégas skånerost"); the
            # store's category is named after the goods, not the brand.
            return None
        related = self.categories(position)
        if any(_category_names(head, category) for category, _ in related):
            return None
        # The last part of a path is the shelf: "Fisk > Rökt & gravat" is not where the raw fish is.
        if role == "core" and (shelves := _shelves(wanted)) and any(
                not shelves.isdisjoint(_words((category or "").rsplit(" > ", 1)[-1])) for category, _ in related):
            return None
        if role == "core" and self.closeness(query, position) == 0 and any(
                _PRODUCE & (shelf := set(_words(category or ""))) and "torkad" not in shelf for category, _ in related):
            return None
        if role == "core" and _names_the_form(query) and product.product_role != "non_human_food":
            return None
        if any(specific for _, specific in related):
            return "the store's category is for other goods"
        return None if role == "core" else "the word is not what the product is called"

    def accepts(self, query: str, position: int) -> bool:
        return self.reason(query, position) is None

    def closeness(self, query: str, position: int) -> int:
        """Fewer extra words is closer to the plain goods; used only to order equal prices."""
        wanted = _goods_words(query)
        words = [w for w in _words(self.products[position].name) if not _PACK.match(w)]
        return sum(1 for w in words if not any(same_word(q, w) or _head_matches(q, w) for q in wanted))


_INDEXES: OrderedDict[int, GenericItemIndex] = OrderedDict()


def generic_item_index(prepared) -> GenericItemIndex:
    """One index per loaded price data, kept apart from the small search cache."""
    products = prepared.universe.products
    index = _INDEXES.get(id(products))
    if index is None or index.products is not products:
        in_memory = getattr(prepared, "ahead", None) is None
        index = _INDEXES[id(products)] = GenericItemIndex(prepared) if in_memory else GenericItemIndex.read_ahead(prepared)
        while len(_INDEXES) > 4:
            _INDEXES.popitem(last=False)
    else:
        _INDEXES.move_to_end(id(products))
    return index


def generic_search_positions(prepared, query: str) -> frozenset[int]:
    """Rows to consider for a generic: the plain search plus other forms of its last word."""
    from app.services.meal_prepared_artifacts import ingredient_search_positions

    positions = set(ingredient_search_positions(prepared, query, complete=False))
    words = _goods_words(query)
    if not words:
        return frozenset(positions)
    # Read the search index's own word lists directly: plural forms, listed
    # compounds and cuts of the last word, narrowed by the other words.
    index = prepared.product_search_index
    keys = set()
    for form in word_forms(query):
        keys.update(index.postings.get(form, ()))
    for same in _kinds(words):
        narrowed = set()
        for token in index.vocabulary:
            if any(_same_qualifier(word, token) or words[-1] == "buljong" and token.startswith(word + "buljong") for word in same):
                narrowed.update(index.postings[token])
        keys &= narrowed
    for key in keys:
        positions.update(index.groups[key])
    return frozenset(positions)


def reviewed_positions(prepared, query: str) -> frozenset[int]:
    """Products reviewed as this recipe food: Smako's intake links and owner approvals.

    Retrieval only, as the planner uses them: "muskot" finds "Muskotnöt Malen",
    which a name search cannot (owner decision 2026-12-08).
    """
    from app.services.ingredient_normalizer import canonicalize_ingredient_name
    from app.services.intake_product_links import search_positions as intake_positions
    from app.services.owner_product_approvals import search_positions as approved_positions

    canonical = canonicalize_ingredient_name(query)
    return frozenset(intake_positions(prepared).get(canonical, ())) | frozenset(approved_positions(prepared, canonical))


def _sold_sizes(prepared, query: str, *, reviewed: bool = False) -> tuple[Counter, int]:
    """({(package size, unit): products}, products sold loose by weight) for a generic."""
    index = generic_item_index(prepared)
    sizes, loose = Counter(), 0
    trusted = reviewed_positions(prepared, query) if reviewed else frozenset()
    for position in generic_search_positions(prepared, query) | trusted:
        product = index.products[position]
        if not (product.package_quantity and product.package_unit in {"g", "ml", "st"}):
            continue
        if position not in trusted and not index.accepts(query, position):
            continue
        if str(getattr(product.sale_model, "value", product.sale_model)) in {"sold_by_weight", "variable_weight_package"}:
            loose += 1
        else:
            sizes[(float(product.package_quantity), product.package_unit)] += 1
    return sizes, loose


def _package_sizes(prepared, query: str, *, loose: bool, reviewed: bool = False) -> Counter:
    sizes, by_weight = _sold_sizes(prepared, query, reviewed=reviewed)
    if loose and by_weight:
        # Loose goods have no package; half a kilo is the usual first amount.
        sizes[(500.0, "g")] += by_weight
    return sizes


def piece_weight(query: str) -> float | None:
    """Grams for one piece of a food, from the reviewed weights that linked recipes use."""
    from app.services.recipe_link_import import _converted, amount_conversions

    words = _goods_words(query)
    if not words:
        return None
    if found := _converted(query, 1, "st", "g"):
        return found[0]
    if len(words) > 1:
        return None
    # "bananer" and "citroner" weigh as the banan and the citron they are.
    return next((food["piece_g"] for name, food in amount_conversions().items()
                 if food.get("piece_g") and len(_words(name)) == 1 and same_word(words[0], _words(name)[0])), None)


def usual_amount(prepared, query: str) -> dict | None:
    """The package size most products of this generic are sold in, for a one-tap add."""
    sizes = _package_sizes(prepared, query, loose=True)
    if piece_weight(query):
        # QA 2026-12-27: "citron" was suggested as 330 ml, the size of a drink with that flavour.
        sizes = Counter({size: count for size, count in sizes.items() if size[1] != "ml"}) or sizes
    if not sizes:
        return None
    (quantity, unit), _count = max(sizes.items(), key=lambda row: (row[1], -row[0][0]))
    return {"quantity": quantity, "unit": unit}


def _one_is_enough(sizes: dict[float, int]) -> float:
    """The smallest of the usual package sizes, so that one package of any of them covers "1 st".

    QA 2026-12-27: stock is sold for 3 and 4 litres. Counted as 4, one package became two of 3.
    """
    usual, most = max(sizes.items(), key=lambda row: (row[1], -row[0]))
    return min(size for size, number in sizes.items() if 0.6 * usual <= size and 3 * number >= most)


def counted_amount(prepared, query: str, count: float, *, packages: bool = False) -> dict | None:
    """``count`` pieces of a generic in the unit the shops sell it in; None when nobody sells it.

    QA 2026-12-27: "gurka 1 st" and "tandkräm 1 st" found nothing, because the packages say grams
    and millilitres. A food with a reviewed piece weight counts that weight, or the common package
    of about that size (a cucumber is sold as 300 g); anything else counts one common package.
    """
    if packages:
        found = one_package(prepared, query, smallest=False, enough=True)
        return found and {"quantity": min(100000, found["quantity"] * count), "unit": found["unit"], "approximate": False}
    sizes, by_weight = _sold_sizes(prepared, query)
    if any(unit == "ml" for _size, unit in sizes) and re.search(r"buljong ?tarning", _fold(query)):
        # Packages say how much stock they make; one cube makes 5 dl (owner decision 2026-12-05).
        from app.services.recipe_link_import import STOCK_CUBE_ML

        return {"quantity": min(100000, STOCK_CUBE_ML * count), "unit": "ml", "approximate": True}
    units = Counter({"g": by_weight} if by_weight else {})
    for (_size, unit), number in sizes.items():
        units[unit] += number
    piece = piece_weight(query)
    if piece and set(units) - {"ml"}:
        del units["ml"]  # A drink with the taste of a fruit is not the fruit.
    if not units:
        return None
    unit = units.most_common(1)[0][0]
    if unit == "st":
        return {"quantity": count, "unit": "st", "approximate": False}
    sold = {size: number for (size, u), number in sizes.items() if u == unit}
    if piece and unit == "g":
        sold = {size: number for size, number in sold.items() if 0.6 * piece <= size <= 1.6 * piece} or {piece: 1}
    if not sold:
        return None  # Sold by weight only, and nobody has said what one weighs.
    size = max(sold.items(), key=lambda row: (row[1], -row[0]))[0] if piece else _one_is_enough(sold)
    return {"quantity": min(100000, round(size * count, 1)), "unit": unit, "approximate": bool(piece and unit == "g")}


def sold_amount(prepared, query: str, count: float, store_ids) -> tuple[float, str]:
    """A saved row of ``count`` pieces, in what these stores sell the goods in.

    The page counts pieces when a row is written (``counted_amount``). A row saved before that,
    or changed to "st" by hand, is counted here instead of being reported as not sold.
    """
    index = generic_item_index(prepared)
    for position in generic_search_positions(prepared, query):
        product = index.products[position]
        if "st" in {product.usable_unit, product.package_unit} and product.store_id in store_ids and index.accepts(query, position):
            return count, "st"
    counted = counted_amount(prepared, query, count)
    return (counted["quantity"], counted["unit"]) if counted else (count, "st")


def one_package(prepared, query: str, *, smallest: bool, enough: bool = False) -> dict | None:
    """One package of this generic for a recipe's "1 burk" or "1 kruka" (linked recipes).

    Packaged goods only. ``smallest`` gives the smallest package, so that any
    product the planner picks is bought once (herb pots and bunches vary a lot);
    otherwise the size most products are sold in (a can of tomatoes). Products
    reviewed as the recipe food count too (reviewed_positions).
    """
    sizes = _package_sizes(prepared, query, loose=False, reviewed=True)
    if not sizes:
        return None
    units = Counter()
    for (_quantity, unit), count in sizes.items():
        units[unit] += count
    unit = units.most_common(1)[0][0]
    same = {size: count for size, count in sizes.items() if size[1] == unit}
    if smallest:
        quantity = min(size[0] for size in same)
    elif enough:
        quantity = _one_is_enough({size: count for (size, _unit), count in same.items()})
    else:
        quantity = max(same.items(), key=lambda row: (row[1], -row[0][0]))[0][0]
    return {"quantity": quantity, "unit": unit}


# ---- The same product in other chains ---------------------------------------
# Chains give the same product different article numbers and word orders
# ("Bryggkaffe Mörkrost Skånerost" at Coop, "Skånerost Bryggkaffe Mörkrost" at
# Willys). Names alone never attach a price; these matches are only offered to
# the user, who confirms them as an either/or row.

def _brand_key(brand: str | None) -> str:
    return "".join(t for t in _tokens(brand or "") if t not in _SEPARATORS)


def same_product_key(product) -> tuple | None:
    """Brand, the set of name words and the package; None when that says too little."""
    if not product.package_quantity or product.package_unit not in {"g", "ml", "st"}:
        return None
    brand = _brand_key(product.brand)
    if not brand:
        return None
    brand_words = set(_words(product.brand or "")) | {brand}
    words = frozenset(w for w in _words(product.name) if w not in brand_words)
    if not words:
        return None
    return brand, words, round(float(product.package_quantity), 3), product.package_unit


class SameProductIndex:
    def __init__(self, prepared):
        index = prepared.product_search_index
        self.products = prepared.universe.products
        self.by_key = defaultdict(set)
        self.key_of, self.gtin_of = {}, {}
        for search_key, positions in index.groups.items():
            key = same_product_key(self.products[positions[0]])
            if key is not None:
                self.by_key[key].add(search_key)
                self.key_of[search_key] = key
                self.gtin_of[search_key] = self.products[positions[0]].gtin

    def others(self, search_keys) -> list[str]:
        found = set()
        for search_key in search_keys:
            key = self.key_of.get(search_key)
            if key is not None:
                found |= self.by_key[key]
        # Two different barcodes are two products, however alike the names are.
        chosen = {self.gtin_of.get(k) for k in search_keys} - {None}
        return sorted(k for k in found - set(search_keys)
                      if not (chosen and self.gtin_of.get(k) and self.gtin_of[k] not in chosen))


_SAME: OrderedDict[int, SameProductIndex] = OrderedDict()


def same_product_index(prepared) -> SameProductIndex:
    if (ahead := getattr(prepared, "ahead", None)) is not None:
        return ahead.same_products
    products = prepared.universe.products
    index = _SAME.get(id(products))
    if index is None or index.products is not products:
        index = _SAME[id(products)] = SameProductIndex(prepared)
        while len(_SAME) > 4:
            _SAME.popitem(last=False)
    return index


@on_retire
def _drop_replaced_indexes(prepared) -> None:
    """Each index keeps its whole product list alive (universe_retirement)."""
    products = prepared.universe.products
    for cache in (_INDEXES, _SAME):
        for key, index in list(cache.items()):
            if index.products is products:
                cache.pop(key, None)
