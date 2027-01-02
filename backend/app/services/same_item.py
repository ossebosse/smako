"""The same item in many shops is worked out once (owner request 2027-01-02).

A large city sells an item in tens of shops, and every shop has a row of its own in the
price list. What the item is (name, size, food, form) is the same in all of them; only the
shop, the source and the price differ. A look-up therefore matches an item once and fills in
the shop's own values for the others, instead of matching and validating every row.

Only whole packages are filled in like this (``shared``), and the price as well only when it
is the same for everybody every day (``ordinary``). Everything else goes the whole way.
"""

from __future__ import annotations

from operator import attrgetter

from app.models import Product, ProductCandidate
from app.models.product import PromotionMechanism, SaleModel
from app.services.user_pricing import regular_reference

from grocery_data.app.services.fixed_checkout_price import money

# What is the shop's own. Every other field, also one added later, says which item it is.
OF_THE_SHOP = frozenset({
    "product_id", "store_id", "store_name", "price", "effective_price", "sale_price", "comparison_price",
    "member_price", "offers", "promotion_groups", "source_provenance",
})
_ITEM = attrgetter(*(name for name in Product.model_fields
                     if name not in OF_THE_SHOP | {"purchase_terms", "search_terms"}))  # Two lists; see ``item``.


class Kept:
    """An item's candidate before its price, and an ordinary row's candidate with it."""

    __slots__ = ("candidate", "priced")

    def __init__(self, candidate):
        self.candidate, self.priced = candidate, None


def shared(product) -> bool:
    """Whether what the item is decides how it is matched: a whole package, and not a flyer's own article."""
    return (product.sale_model is SaleModel.FIXED_PACKAGE and product.purchase_terms is None
            and product.price is not None and product.sale_price is not None
            and product.source_provenance is not None
            and not (product.offers and product.source_provenance.source_role == "offers"))


def every_day(product) -> bool:
    """Whether the product has a price of its own on every day, and the same one."""
    return (product.price is not None and not product.offers and not product.promotion_groups
            and product.purchase_terms is None)


def ordinary(product) -> bool:
    """Whether one package has one price, for everybody and every day."""
    return (not product.offers and not product.promotion_groups and product.member_price is None
            and product.effective_price == product.price)


def item(product) -> tuple:
    return (*_ITEM(product), *product.search_terms)


def for_shop(candidate: ProductCandidate, product) -> ProductCandidate:
    """An item's candidate before its price, for the shop that ``product`` is sold in."""
    effective = float(product.effective_price)
    return candidate.with_values(
        product_id=product.product_id, store_id=product.store_id, store_name=product.store_name,
        price=product.price, effective_price=effective, sale_price=product.sale_price,
        comparison_price=product.comparison_price, member_price=product.member_price,
        offers=list(product.offers), promotion_groups=product.promotion_groups,
        source_provenance=product.source_provenance,
        selected_price_mechanism=(PromotionMechanism.SALE_PRICE if effective < product.price
                                  else PromotionMechanism.REGULAR))


def with_price(candidate: ProductCandidate, product) -> ProductCandidate:
    """An ordinary row's candidate with its price, for another shop where the row is ordinary too."""
    price = float(money(product.price))
    return candidate.with_values(
        product_id=product.product_id, store_id=product.store_id, store_name=product.store_name,
        price=product.price, effective_price=price, sale_price=price, comparison_price=product.comparison_price,
        source_provenance=product.source_provenance, offers=[],
        selected_price_contract_id=regular_reference(product))


# What a checkout of an ordinary package cannot depend on: where it is sold, and what the food is.
_NOT_PAID_FOR = frozenset({
    "product_id", "product_name", "canonical_name", "store_id", "store_name", "category", "chain", "gtin",
    "price_context_type", "coverage", "source_provenance", "match_score", "semantic_evidence", "semantic_confidence",
    "canonical_food", "food_family", "product_role", "product_form", "selected_price_contract_id",
    "offers", "promotion_groups", "purchase_terms",
})
_PAID_FOR = attrgetter(*(name for name in ProductCandidate.model_fields if name not in _NOT_PAID_FOR))


def paid_for(candidate: ProductCandidate) -> tuple | None:
    """What decides the checkout of an ordinary whole package; None when more than that does."""
    if (candidate.sale_model is not SaleModel.FIXED_PACKAGE or candidate.offers or candidate.promotion_groups
            or candidate.purchase_terms is not None):
        return None
    return _PAID_FOR(candidate)
