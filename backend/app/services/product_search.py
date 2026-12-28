"""Consumer retrieval over the activated artifact. No provider dependencies or I/O.

Text postings only select alternatives. Only validated GTIN evidence groups rows;
conflicting package evidence deliberately splits even a shared GTIN.
"""

from __future__ import annotations

import hashlib
import re
import weakref
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal
from zoneinfo import ZoneInfo

from app.models.product import ProductCandidate, QuantityConfidence, SaleModel
from app.services.ingredient_normalizer import _search_text
from app.services.price_universe_runtime import normalized_memberships
from app.services.product_lookup import _package_description
from app.services.pure_memo import pure_memo
from app.services.search_words import (
    NOT_COMPOUNDS,
    alternatives,
    asks_for_babies,
    asks_for_pets,
    is_audience_word,
)
from app.services.user_pricing import price_contracts_for_candidate
from pydantic import BaseModel, ConfigDict, Field, field_validator

from grocery_data.app.domain.identifiers import InvalidGtinError, normalize_gtin
from grocery_data.app.domain.promotion_pricing import (
    MembershipProgram,
    PriceContract,
    PromotionEligibility,
    PromotionMechanism,
    UserPricingContext,
)
from grocery_data.app.services.fixed_checkout_price import resolve_effective_price

if TYPE_CHECKING:
    from app.services.price_universe_runtime import PreparedPriceUniverse

_VARIANTS = {
    "mjolken": "mjolk",
    "kaffet": "kaffe",
    "kaffen": "kaffe",
    "kycklingfileer": "kycklingfile",
    "toalettpappret": "toalettpapper",
    "agg": "agg",
    "aggen": "agg",
    "potatisar": "potatis",
}
_COMPOUNDS = ("mjolk", "kaffe", "kycklingfile", "toalettpapper")
_COFFEE_TERMS = {
    "kaffe",
    "bryggkaffe",
    "kokkaffe",
    "snabbkaffe",
    "pulverkaffe",
    "bonkaffe",
    "espressokaffe",
    "kaffebonor",
    "espressobonor",
}
_QUANTITY = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|gram|g|ml|cl|dl|liter|litre|l|st)\b")
_CHAIN_LABELS = {
    "coop": "Coop",
    "hemkop": "Hemköp",
    "willys": "Willys",
    "ica": "ICA",
    "lidl": "Lidl",
    "citygross": "City Gross",
}


@pure_memo(16384)
def search_text(value: str) -> str:
    """Reuse Swedish metadata normalization; normalize explicit query quantities."""

    def quantity(match: re.Match) -> str:
        amount = Decimal(match[1].replace(",", "."))
        unit = match[2]
        factor, base = {
            "kg": (1000, "g"),
            "gram": (1, "g"),
            "g": (1, "g"),
            "l": (1000, "ml"),
            "liter": (1000, "ml"),
            "litre": (1000, "ml"),
            "dl": (100, "ml"),
            "cl": (10, "ml"),
            "ml": (1, "ml"),
            "st": (1, "st"),
        }[unit]
        return f" {format((amount * factor).normalize(), 'f')} {base} "

    value = _QUANTITY.sub(quantity, value.casefold())
    tokens = re.findall(r"[a-z0-9]+", _search_text(value))
    return " ".join(_VARIANTS.get(token, token) for token in tokens)


class ProductSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    query: str = Field(min_length=1, max_length=120)
    postal_code: str = Field(default="22350", pattern=r"^[0-9]{5}$")
    memberships: tuple[MembershipProgram, ...] = Field(default=(), max_length=6)
    membership_price_policy: Literal["selected", "all_advertised"] = "selected"
    limit: int = Field(default=20, ge=1, le=40)
    offset: int = Field(default=0, ge=0, le=1000)
    view: Literal["relevance", "cheapest", "campaigns", "multiple", "unit"] = "relevance"
    unit: Literal["kg", "l", "st"] | None = None
    product_key: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        value = value.strip()
        if not search_text(value):
            raise ValueError("Skriv ett produktnamn eller en streckkod.")
        if re.fullmatch(r"[0-9 -]+", value):
            normalize_gtin(value)
        return value

    @field_validator("postal_code", mode="before")
    @classmethod
    def postal(cls, value: str) -> str:
        return str(value).replace(" ", "")


_CONTRACT_FIELDS = tuple(PriceContract.model_fields)


def _immutable_contract_value(value):
    if value is None or isinstance(value, (str, bytes, int, float, Decimal, date)):
        return True
    if isinstance(value, (tuple, frozenset)):
        return all(_immutable_contract_value(child) for child in value)
    if isinstance(value, BaseModel):
        return (
            value.model_config.get("frozen") is True
            and not value.__pydantic_private__
            and not value.__pydantic_extra__
            and all(
                _immutable_contract_value(getattr(value, name)) for name in type(value).model_fields
            )
        )
    return False


@dataclass(frozen=True, slots=True)
class _ContractRecord:
    values: tuple
    supplied: frozenset[str]

    def restore(self):
        # Only the ordinary normalizer's validated, recursively immutable
        # values enter a record. No user/raw input is accepted on this path.
        # Preserve supplied fields as well as all field values/defaults.
        return PriceContract.model_construct(
            _fields_set=set(self.supplied), **dict(zip(_CONTRACT_FIELDS, self.values, strict=True))
        )


def _compact_contracts(contracts, supplied_sets):
    result = []
    for contract in contracts:
        if (
            type(contract) is PriceContract
            and not contract.__pydantic_private__
            and not contract.__pydantic_extra__
            and PriceContract.__pydantic_post_init__ is None
        ):
            values = tuple(getattr(contract, name) for name in _CONTRACT_FIELDS)
            if all(_immutable_contract_value(value) for value in values):
                supplied = frozenset(contract.model_fields_set)
                supplied = supplied_sets.setdefault(supplied, supplied)
                result.append(_ContractRecord(values, supplied))
                continue
        # An unsupported future shape/custom model keeps its original object;
        # compaction may never weaken its existing validation or behavior.
        result.append(contract)
    return tuple(result)


class _ContractRows(Mapping):
    """Same read-only row order/values without a catalogue of model wrappers.

    All contracts are normalized and validated before index publication.
    Reconstituted models are temporary for one product read; the existing
    product-search result cache remains the cache for repeated searches.
    """

    def __init__(self, rows):
        self._rows = MappingProxyType(rows)

    def __len__(self):
        return len(self._rows)

    def __iter__(self):
        return iter(self._rows)

    def __contains__(self, key):
        return key in self._rows

    def __getitem__(self, key):
        return tuple(
            value.restore() if isinstance(value, _ContractRecord) else value
            for value in self._rows[key]
        )


class ProductSearchIndex:
    """Immutable postings and prevalidated contracts prepared before activation."""

    def __init__(self, prepared: PreparedPriceUniverse):
        self.belong_to(prepared)
        self.stores = MappingProxyType({s.store_id: s for s in prepared.stores})
        postings, names, groups, gtins = (defaultdict(set) for _ in range(4))
        row_keys, contracts, supplied_sets = {}, {}, {}
        coffee_related = set()
        non_human_food = set()
        for i, product in enumerate(prepared.universe.products):
            if product.store_id not in self.stores:
                continue
            gtin = None
            if product.gtin:
                try:
                    gtin = normalize_gtin(product.gtin).normalized_gtin
                except InvalidGtinError:
                    pass
            # Unknown or contradictory sizes cannot silently inherit a comparison.
            package = (product.package_quantity, product.package_unit, product.sale_model)
            evidence = (
                ("gtin", gtin, package)
                if gtin and package[0]
                else ("context_product", product.store_id, product.product_id)
            )
            key = hashlib.sha256(repr(evidence).encode()).hexdigest()[:32]
            if (
                product.product_role == "non_human_food"
                or product.canonical_food == "non_human_food"
            ):
                non_human_food.add(key)
            row_keys[i] = key
            groups[key].add(i)
            if gtin:
                gtins[gtin].add(key)
            package_text = _package_description(product) or ""
            for name in (
                product.name,
                f"{product.name} {package_text}",
                f"{product.brand or ''} {product.name} {package_text}",
            ):
                names[search_text(name)].add(key)
            text = search_text(f"{product.name} {product.brand or ''} {package_text}")
            if re.search(r"\b(?:till|for|med) kaffe\b", text):
                coffee_related.add(key)
            tokens = set(text.split())
            # Compound heads match goods, not accessories or flavoured sweets.
            tokens.update(
                {
                    term
                    for term in _COMPOUNDS
                    if term != "kaffe" and any(t.endswith(term) for t in tokens)
                }
            )
            if tokens & _COFFEE_TERMS or set(search_text(product.category).split()) & _COFFEE_TERMS:
                tokens.add("kaffe")
            for token in tokens:
                postings[token].add(key)
            candidate = ProductCandidate.from_product(product, 1)
            try:
                row_contracts = tuple(
                    c
                    for c in price_contracts_for_candidate(candidate)
                    if c.eligibility in {PromotionEligibility.PUBLIC, PromotionEligibility.MEMBER}
                )
            except ValueError:
                # Invalid offer axes cannot become an authoritative campaign.
                candidate = candidate.model_copy(
                    update={"offers": [], "member_price": None, "effective_price": product.price}
                )
                row_contracts = price_contracts_for_candidate(candidate)
            contracts[i] = _compact_contracts(row_contracts, supplied_sets)
        self.postings = MappingProxyType({k: frozenset(v) for k, v in postings.items()})
        self.names = MappingProxyType({k: frozenset(v) for k, v in names.items()})
        self.groups = MappingProxyType({k: tuple(sorted(v)) for k, v in groups.items()})
        self.gtins = MappingProxyType({k: frozenset(v) for k, v in gtins.items()})
        self.contracts = _ContractRows(contracts)
        self.vocabulary = tuple(sorted(postings))
        self.row_count = len(row_keys)
        self.coffee_related = frozenset(coffee_related)
        self.non_human_food = frozenset(non_human_food)
        # Reporting the existing chain universe grants no context eligibility.
        # Missing artifacts cannot tell us whether a source failed or a mapping
        # is absent; use a truthful general reason, never manufacture freshness.
        self.chain_contexts = MappingProxyType(
            {
                chain: frozenset(s.store_id for s in self.stores.values() if s.chain == chain)
                for chain in sorted(
                    set(normalized_memberships({})) | {s.chain for s in self.stores.values()}
                )
            }
        )

    def divided(self, shops):
        """{shop: its own entries}, in the positions of the whole list (price_list_part)."""
        products = self.universe.products
        found = {shop: {"groups": {}, "contracts": {}, "postings": {}, "names": {}, "gtins": {}} for shop in shops}
        sold_in = {}
        for key, positions in self.groups.items():
            for n in positions:
                if (shop := products[n].store_id) in found:
                    found[shop]["groups"].setdefault(key, []).append(n)
                    found[shop]["contracts"][n] = self.contracts._rows[n]
                    sold_in.setdefault(key, set()).add(shop)
        for field in ("postings", "names", "gtins"):
            for word, keys in getattr(self, field).items():
                for key in keys:
                    for shop in sold_in.get(key, ()):
                        found[shop][field].setdefault(word, set()).add(key)
        return {shop: {
            "groups": {key: tuple(positions) for key, positions in entries["groups"].items()},
            "contracts": entries["contracts"],
            **{field: {word: frozenset(keys) for word, keys in entries[field].items()}
               for field in ("postings", "names", "gtins")},
            "coffee_related": self.coffee_related.intersection(entries["groups"]),
            "non_human_food": self.non_human_food.intersection(entries["groups"]),
        } for shop, entries in found.items()}

    def belong_to(self, prepared) -> None:
        """Know the list without keeping it: a replaced list is then freed at once.

        If the two held each other, hundreds of MB would wait for a full garbage
        collection, which stops the whole site for seconds.
        """
        self.universe = prepared.universe
        self._list = weakref.ref(prepared)

    @property
    def prepared(self) -> PreparedPriceUniverse:
        return self._list()

    def __getstate__(self):
        # A saved list says so again when it is read (PreparedPriceUniverse.__setstate__).
        return {name: value for name, value in self.__dict__.items() if name not in {"_list", "universe"}}

    @classmethod
    def joined(cls, prepared, shops, place, *, vocabulary, chains):
        """The index of the divided ``shops`` together, without reading their rows again.

        ``place`` is {position in the whole list: position in the part}. ``vocabulary`` has the
        words of the whole list, also those no shop of the part has: a search widens a word only
        when nobody has it, and must do so for a part exactly when it does for the whole list.
        """
        part = object.__new__(cls)
        part.belong_to(prepared)
        part.stores = MappingProxyType({s.store_id: s for s in prepared.stores})
        groups = {}
        for shop in shops:
            for key, positions in shop["groups"].items():
                if kept := [place[n] for n in positions if n in place]:
                    groups.setdefault(key, []).extend(kept)
        part.groups = MappingProxyType({key: tuple(sorted(positions)) for key, positions in groups.items()})
        keys = frozenset(groups)

        def together(field, words=()):
            found = dict.fromkeys(words, frozenset())
            for shop in shops:
                for word, own in shop[field].items():
                    if own := own & keys:
                        found[word] = found.get(word, frozenset()) | own
            return MappingProxyType(found)

        part.postings = together("postings", vocabulary)
        part.names, part.gtins = together("names"), together("gtins")
        part.contracts = _ContractRows({place[n]: row for shop in shops for n, row in shop["contracts"].items()
                                        if n in place})
        part.vocabulary = tuple(vocabulary)
        part.row_count = len(part.contracts)
        part.coffee_related = frozenset().union(*(shop["coffee_related"] for shop in shops)) & keys
        part.non_human_food = frozenset().union(*(shop["non_human_food"] for shop in shops)) & keys
        part.chain_contexts = MappingProxyType({
            chain: frozenset(s.store_id for s in prepared.stores if s.chain == chain) for chain in chains})
        return part

    def retrieve(self, request: ProductSearchRequest):
        query = search_text(request.query)
        if request.product_key:
            return (
                {request.product_key} if request.product_key in self.groups else set(),
                set(),
                False,
            )
        if re.fullmatch(r"[0-9 -]+", request.query):
            keys = self.gtins.get(normalize_gtin(request.query).normalized_gtin, frozenset())
            return set(keys), set(keys), True
        exact = set(self.names.get(query, ()))
        matches = None
        for token in set(query.split()):
            keys = set(self.postings.get(token, ()))
            if token not in self.postings and len(token) >= 3:
                start = bisect_left(self.vocabulary, token)
                # Bounded prefix expansion, never a fuzzy scan over product rows.
                for word in self.vocabulary[start : start + 32]:
                    if not word.startswith(token):
                        break
                    keys.update(self.postings[word])
            matches = keys if matches is None else matches & keys
        selected = (matches or set()) | exact
        if query == "kaffe":
            selected -= self.coffee_related
        if query in {"kaffe", "mjolk", "kycklingfile"}:
            selected -= self.non_human_food
        return selected, exact, False

    def _compound_heads(self, word: str, limit: int = 200) -> list[str]:
        """Indexed words that end in the word, with at least three letters before it."""
        reverse = getattr(self, "_reverse_vocabulary", None)
        if reverse is None:
            reverse = self._reverse_vocabulary = tuple(sorted(w[::-1] for w in self.vocabulary))
        backwards = word[::-1]
        start = bisect_left(reverse, backwards)
        heads = []
        for candidate in reverse[start : start + limit]:
            if not candidate.startswith(backwards):
                break
            full = candidate[::-1]
            if len(full) - len(word) >= 3 and full not in NOT_COMPOUNDS.get(word, ()):
                heads.append(full)
        return heads

    def _people_retrieve(self, request: ProductSearchRequest):
        """retrieve() plus other spellings, synonyms and compound words (step 5).

        Only for the search people see. retrieve() itself, which recipe and
        basket preparation use, is unchanged.
        """
        keys, exact, barcode = self.retrieve(request)
        if barcode or request.product_key:
            return keys, exact, barcode
        matches = None
        for word in sorted(set(search_text(request.query).split()), key=is_audience_word):
            found = set()
            for alternative in alternatives(word):
                found.update(self.postings.get(alternative, ()))
                if len(alternative) >= 3 and alternative.isalpha():
                    for head in self._compound_heads(alternative):
                        found.update(self.postings[head])
            if not found and len(word) >= 3:
                start = bisect_left(self.vocabulary, word)
                for indexed in self.vocabulary[start : start + 32]:
                    if not indexed.startswith(word):
                        break
                    found.update(self.postings[indexed])
            if is_audience_word(word) and (matches is not None and not matches & found or not found):
                continue  # "kattmat lax": the word says who it is for; the name need not have it.
            matches = found if matches is None else matches & found
        selected = set(keys) | (matches or set())
        # The same exclusions as retrieve(): coffee additives are not coffee,
        # and pet food is not human food for these generic words.
        query = search_text(request.query)
        if query == "kaffe":
            selected -= self.coffee_related
        if query in {"kaffe", "mjolk", "kycklingfile"}:
            selected -= self.non_human_food
        return selected, exact, barcode

    @staticmethod
    def _relevance(words, name, exact, category=""):
        """0 exact name; 1–3 the category names the food, 4–6 it does not; 7 other.

        Within each half: starts with the search, whole words, compound words.

        The shop's own category weighs in (step 7): a product whose category
        names the searched food ("Mejeri > Ost", also "Hushållsost") ranks before
        one that only mentions it ("Ost & Broccoli soppa" under Soppor). A name
        where the searched word comes after "utan" ("Pasta utan ägg") is last (8).
        """
        if exact:
            return 0
        names = search_text(name).split()
        options = [alternatives(w) for w in words]
        for i, n in enumerate(names):
            if i and names[i - 1] == "utan" and any(n in o for o in options):
                return 8
        if len(names) >= len(words) and all(names[i] in o for i, o in enumerate(options)):
            level = 1
        elif all(any(n in o for n in names) for o in options):
            level = 2
        elif all(any(n in o or any(n.endswith(a) and len(n) - len(a) >= 3 for a in o) for n in names) for o in options):
            level = 3
        else:
            return 7
        sections = search_text(category or "").split()
        named = all(any(c in o for c in sections) for o in options)
        return level + (0 if named else 3)

    def search(
        self,
        request: ProductSearchRequest,
        *,
        now: datetime,
        stale_hours: float = 48,
        warning_hours: float = 36,
    ) -> dict:
        prepared = self.prepared
        usable, stale, ages = prepared._context_partition(now=now, stale_age_hours=stale_hours)
        states = tuple((key, "STALE" if ages[key] >= stale_hours else
                        "AGING" if ages[key] >= warning_hours else "FRESH") for key in usable)
        target_date = now.astimezone(ZoneInfo("Europe/Stockholm")).date()
        user = UserPricingContext(memberships=(tuple(MembershipProgram)
            if request.membership_price_policy == "all_advertised" else request.memberships))
        cache_key = repr(
            (
                prepared.universe.universe_id,
                request.model_dump_json(),
                user.cache_identity,
                states,
                stale,
                target_date,
            )
        )
        return prepared.product_search_cache.get_or_compute(
            cache_key,
            lambda: self._results(request, usable, stale, dict(states), target_date, user),
        )

    def _price(self, position, states, target_date, user):
        product = self.universe.products[position]
        store = self.stores[product.store_id]
        contracts = self.contracts[position]
        if product.purchase_terms and any(o.price_basis_unit == 'kg' for o in product.offers):
            from app.services.user_pricing import _offer_contract
            contracts = tuple(_offer_contract(ProductCandidate.from_product(product, 1), o,
                index=i, rate_contract=True) for i, o in enumerate(product.offers))
        if any(o.limit_unit == 'purchase_packages' for o in product.offers):
            from app.services.user_pricing import _offer_contract
            contracts = (*contracts, *(_offer_contract(ProductCandidate.from_product(product, 1), o,
                index=i, rate_contract=True) for i, o in enumerate(product.offers) if o.limit_unit == 'purchase_packages'))
        quantity = 1
        eligible = True
        try:
            resolution = resolve_effective_price(contracts, 1, user, on_date=target_date)
            applied = resolution.applied_promotion
            effective = float(resolution.checkout_total)
        except ValueError:
            active = [c for c in contracts if c.is_active(target_date) and c.price is not None
                      and c.mechanism in {PromotionMechanism.SALE_PRICE, PromotionMechanism.MULTIBUY}]
            permitted = [c for c in active if user.allows(c)]
            if not active:
                raise
            # Display the complete quoted purchase, never an invented residual unit price.
            applied = min(permitted or active, key=lambda c: (c.required_packages, c.price, c.reference))
            eligible = bool(permitted)
            quantity = applied.required_packages
            effective = float(applied.price)
        try:
            public = resolve_effective_price(contracts, quantity, UserPricingContext(), on_date=target_date)
            public_price = float(public.checkout_total)
        except ValueError:
            public_price = None
        promotions = []
        for contract in contracts:
            if not contract.is_active(target_date) or contract.mechanism in {
                PromotionMechanism.REGULAR,
                PromotionMechanism.OTHER,
            }:
                continue
            price = contract.resolved_price(Decimal(str(product.price)) if product.price is not None else None)
            if price is None:
                continue
            promotions.append(
                {
                    "description": contract.description,
                    "price": float(price),
                    "required_packages": contract.required_packages,
                    "max_quantity": contract.max_quantity,
                    "membership_required": contract.eligibility == PromotionEligibility.MEMBER,
                    "membership_label": (
                        contract.membership_program.consumer_label
                        if contract.membership_program
                        else None
                    ),
                    "eligible": user.allows(contract),
                    "valid_from": contract.valid_from,
                    "valid_to": contract.valid_to,
                }
            )
        fixed = product.sale_model in {SaleModel.FIXED_PACKAGE, SaleModel.SOLD_BY_PIECE}
        if product.purchase_terms and product.purchase_terms.usage != "exact":
            fixed = False
        unit_price = unit = None
        if (
            fixed
            and product.package_quantity
            and product.package_unit
            and product.quantity_confidence
            in {QuantityConfidence.EXACT, QuantityConfidence.DERIVED}
        ):
            unit = {"g": "kg", "ml": "l", "st": "st"}[product.package_unit]
            unit_price = round(
                effective * (1 if unit == "st" else 1000) / (quantity * product.package_quantity), 2
            )
        weight_rate = None
        sales_unit_only = False
        if not fixed and eligible:
            from app.services.purchase_quantity_resolver import project_sales_unit
            try:
                project_sales_unit(product)
                sales_unit_only = True
            except ValueError:
                pass
        if not fixed and eligible:
            from app.services.basket_calculator import comparable_weight_rate
            from app.services.user_pricing import price_candidate_for_context
            try:
                priced = price_candidate_for_context(ProductCandidate.from_product(product, 1),
                    user, on_date=target_date, planning_mode="estimated")
                weight_rate = comparable_weight_rate(priced)
            except ValueError:
                # Unknown quantity/cap/deposit remains blocked, never a zero quote.
                pass
            if weight_rate:
                unit_price, unit = weight_rate
        display_price = weight_rate[0] if weight_rate else effective if (fixed or sales_unit_only) and quantity == 1 and eligible else None
        online = store.price_semantics == "online_price" or (
            store.price_context_type or ""
        ).casefold() in {"online_fulfillment", "online_store"}
        linked = (store.price_context_type or "").casefold() in {
            "physical_store",
            "physical-store",
            "store_linked",
        }
        source = product.source_provenance
        return {
            "purchase_terms": product.purchase_terms.model_dump(mode='json') if product.purchase_terms else None,
            "purchase_usage": 'sales_unit_only' if sales_unit_only else product.purchase_terms.usage if product.purchase_terms else 'legacy',
            "deposit": applied.deposit.model_dump(mode='json') if applied and applied.deposit else None,
            "quoted_price": float(applied.price) if applied and applied.deposit else effective,
            "quoted_quantity": quantity,
            "purchase_eligible": eligible,
            "quoted_price_unit": unit if weight_rate else 'kg' if any(o.price_basis_unit == 'kg' for o in product.offers) else product.sale_unit if product.sale_model in {SaleModel.SOLD_BY_WEIGHT, SaleModel.VARIABLE_WEIGHT_PACKAGE} else 'package',
            "chain": store.chain,
            "store_name": store.name,
            "context_type": store.price_context_type,
            "context_label": "Onlinepris"
            if online
            else ("Butikskopplat pris" if linked else "Annat prisunderlag"),
            "availability_label": "Källrapporterat sortiment; inte lagerbesked eller garanterat hyllpris.",
            "regular_price": product.price,
            "current_public_price": public_price,
            "effective_price": effective if fixed and quantity == 1 and eligible else None,
            "display_price": display_price,
            "display_price_unit": unit if weight_rate else None,
            "price_basis": "sales_unit" if sales_unit_only else "unit" if weight_rate else "package" if fixed else "not_compared",
            "comparison_reason": (
                "sales_unit_contents_unknown" if sales_unit_only else "weighed_total_estimated" if weight_rate else "package_semantics_unproven"
                if not fixed
                else "quantity_not_verified"
                if unit_price is None
                else None
            ),
            "comparison_label": (
                "Pris per köpförpackning. Kan köpas som exakt vara i hela antal. Innehållets vikt/volym är okänd; ingen gram-, liter- eller receptjämförelse." if sales_unit_only else
                "Jämförpriset är belagt. Välj uppskattad vikt och kostnad för inköpsberäkning; slutbeloppet beror på faktisk vikt." if weight_rate else
                "Varupris bevarat; komplett köpberäkning kräver komplettering: " + "; ".join(product.purchase_terms.critical_blockers or ("okänd pant eller mängd",))
                if product.purchase_terms and product.purchase_terms.usage == "blocked" else
                ("Välj en variant som ingår i kampanjen. Vi har inte kontrollerat innehåll och näring för varianterna."
                 if product.purchase_terms and product.purchase_terms.variant_selection == 'required'
                 else "Pris per kilo. Vad du betalar beror på vad varan väger."
                 if product.purchase_terms and product.purchase_terms.usage == 'estimated'
                 else "Relevant produkt, men förpackningens pris eller mängd kan inte jämföras säkert.")
                if not fixed
                else "Aktuellt förpackningspris. Jämförpris saknas eftersom mängden är osäker."
                if unit_price is None
                else "Aktuellt jämförbart pris."
            ),
            "sale_unit": product.sale_unit,
            "unit_price": unit_price,
            "unit": unit,
            "membership_required": bool(
                applied and applied.eligibility == PromotionEligibility.MEMBER
            ),
            "membership_label": (
                applied.membership_program.consumer_label
                if applied and applied.membership_program
                else None
            ),
            "promotions": promotions,
            "freshness": states[product.store_id],
            "observed_at": source.source_observed_at if source else None,
            "source_provider": source.source_provider if source else None,
            **(
                {"collection_location": source.collection_location}
                if source and source.collection_location
                else {}
            ),
        }

    def _results(self, request, usable, stale, states, target_date, user):
        keys, exact, barcode = self._people_retrieve(request)
        words = search_text(request.query).split()
        pets, babies = asks_for_pets(words), asks_for_babies(words)
        results = []
        matching_chains = set()
        # Bounded by the immutable beta dataset; no raw-row scan. Only postings hits.
        for key in sorted(keys):
            positions = [
                i for i in self.groups[key] if self.universe.products[i].store_id in usable
            ]
            if not positions:
                continue
            # One comparison per approved context. Repeated source listings do
            # not manufacture another store; retain its latest observation.
            positions = list(
                {
                    self.universe.products[i].store_id: i
                    for i in sorted(
                        positions,
                        key=lambda i: (
                            self.universe.products[i].source_provenance.source_observed_at,
                            i,
                        ),
                    )
                }.values()
            )
            prices = []
            for i in positions:
                try:
                    prices.append(self._price(i, states, target_date, user))
                except ValueError:
                    if self.universe.products[i].price is not None:
                        raise
                    # An optional offer outside its period supplies no price.
                    continue
            if not prices:
                continue
            matching_chains.update(p["chain"] for p in prices)
            prices.sort(
                key=lambda p: (
                    p["display_price"] is None,
                    p["display_price_unit"] or "package",
                    p["display_price"] or float("inf"),
                    p["store_name"],
                )
            )
            product = self.universe.products[positions[0]]
            verified = bool(product.gtin and product.gtin in self.gtins)
            row = {
                "product_key": key,
                "name": product.name,
                "brand": product.brand,
                "package": _package_description(product),
                "package_quantity": product.package_quantity,
                "package_unit": product.package_unit,
                "gtin": product.gtin if verified else None,
                "identity_basis": "verified_gtin" if verified else "context_product",
                "comparison_semantics": "same_product" if verified else "single_context_product",
                "prices": prices,
                "best_price": prices[0]["effective_price"],
                "display_price": prices[0]["display_price"],
                "display_price_unit": prices[0]["display_price_unit"],
                "has_campaign": any(p["promotions"] for p in prices),
            }
            # Pet and baby products only when the search asks for them (step 5).
            hidden = ((key in self.non_human_food and not pets)
                      or (search_text(product.category or "").split()[:1] == ["barn"] and not babies))
            row["_relevance"] = (9 if hidden else 0) + (
                0 if barcode else self._relevance(words, product.name, key in exact, product.category))
            if request.view == "campaigns" and not row["has_campaign"]:
                continue
            if request.view == "multiple" and not (verified and len(prices) > 1):
                continue
            if request.view == "unit":
                compatible = [
                    p["unit_price"]
                    for p in prices
                    if p["unit"] == request.unit and p["unit_price"] is not None
                ]
                if not compatible or request.unit is None:
                    continue
                row["sort_unit_price"] = min(compatible)
            results.append(row)
        # Hidden pet and baby products go only when anything else matched.
        if any(r["_relevance"] < 9 for r in results):
            results = [r for r in results if r["_relevance"] < 9]
        results.sort(
            key=lambda r: (
                0 if request.view != "relevance" else r["_relevance"],
                r.get("sort_unit_price", r["display_price"]) is None,
                "" if request.view == "unit" else r["display_price_unit"] or "package",
                r.get("sort_unit_price", r["display_price"]) or float("inf"),
                r["name"],
                r["product_key"],
            )
        )
        for r in results:
            del r["_relevance"]
        specific = len(results) == 1 and results[0]["identity_basis"] == "verified_gtin"
        page = results[request.offset : request.offset + request.limit]
        result_chains = {p["chain"] for row in results for p in row["prices"]}
        page_chains = {p["chain"] for row in page for p in row["prices"]}
        coverage = []
        for chain, contexts in self.chain_contexts.items():
            current = contexts.intersection(usable)
            old = contexts.intersection(stale)
            if not contexts:
                status, reason, label = (
                    "INELIGIBLE",
                    "no_eligible_price_context",
                    "Saknar aktuellt verifierat prisunderlag",
                )
            elif not current:
                status, reason, label = "STALE", "stale_price_contexts", "Priset är för gammalt"
            elif chain in page_chains:
                status, reason, label = "VISIBLE", "current_match", "Aktuell"
            elif chain in result_chains:
                status, reason, label = (
                    "OTHER",
                    "outside_page",
                    "Aktuella träffar på andra resultatsidor",
                )
            elif chain in matching_chains:
                status, reason, label = "OTHER", "filtered_out", "Ingen träff med valt filter"
            else:
                status, reason, label = (
                    "NO_MATCH",
                    "no_exact_identity" if barcode else "no_relevant_match",
                    "Ingen produkt med den streckkoden" if barcode else "Ingen relevant träff",
                )
            coverage.append(
                {
                    "chain": chain,
                    "label": _CHAIN_LABELS.get(chain, chain.title()),
                    "status": status,
                    "reason": reason,
                    "status_label": label,
                    "current_contexts": len(current),
                    "stale_contexts": len(old),
                    "next_step": ("Vi har inga aktuella priser från butiken. Det betyder inte att butiken saknar varan." if not current else None),
                }
            )
        return {
            "query": request.query,
            "price_universe_id": self.universe.universe_id,
            "price_area": self.universe.key.city,
            "postal_code": request.postal_code,
            "semantics": "exact_identity" if specific else "matching_alternatives",
            "exact_gtin": barcode,
            "exact_match_found": bool(results) if barcode else bool(exact),
            "searchable_products": len(self.groups),
            "index_rows": self.row_count,
            "total": len(results),
            "offset": request.offset,
            "next_offset": request.offset + request.limit
            if request.offset + request.limit < min(len(results), 1040)
            else None,
            "excluded_stale_context_count": len(stale),
            "live_provider_calls": 0,
            "chain_coverage": coverage,
            "results": page,
        }
