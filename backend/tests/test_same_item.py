"""An item that is judged once gets the same candidate and checkout in every shop (2027-01-02)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.config import Settings
from app.models import ProductCandidate
from app.models.recipe import Recipe
from app.services import linked_recipe_costs, personal_planner, recipe_costs, same_item, store_map
from app.services.personal_policy import PolicyConflict
from app.services.planner_shared_cache import SHARED_RESOLUTION

from backend.tests.test_personal_planning_v2 import NOW, prepared, product
from backend.tests.test_store_map import deal


def rows():
    """One milk in many shops, each with something of its own, and a few that are other items."""
    def milk(store, price=15, size=1000, name="Mjölk 3 %", **extra):
        row = product(name, size, "ml", price, identity=f"{store}-{name}-{size}", store=store, **extra)
        return row.model_copy(update={"chain": "ica"})
    return (milk("a"), milk("b", 17.95), milk("c", 12, offers=[deal(20, 2)]), milk("d", 16, effective_price=11),
            milk("e", 15, comparison_price=15, comparison_unit="kr/l"), milk("f", 15, member_price=10),
            milk("g", 29, size=2000), milk("h").model_copy(update={"category": "Mejeri"}), milk("i", 15, name="Mjölk & kakor"),
            milk("j", 15, search_terms=["mjölk"]), milk("k", 15, gtin="7310865004703"), milk("b2", 17.95))


@pytest.fixture
def planner_for(monkeypatch, tmp_path):
    real = personal_planner.PersonalPlanner
    monkeypatch.setattr(personal_planner, "PersonalPlanner", lambda *a, **kw: real(*a, **{"now": NOW, "facts": {}, **kw}))
    settings = Settings(price_provider="mock", complete_recipes_enabled=True, plan_store_path=tmp_path / "plans.sqlite3")

    def make(*products):
        SHARED_RESOLUTION.clear()
        recipe_costs._checkouts.clear()
        return linked_recipe_costs.Pricer(prepared(*products), settings, store_map.MapChoices())
    return make


RECIPE = Recipe.model_validate({"name": "Gröt", "servings": 2, "instructions": ["Koka."],
                                "ingredients": [{"name": "mjölk", "quantity": 900, "unit": "ml"}]})


def found(pricer):
    try:
        products = pricer.planner.resolve("mjölk", 900, "ml", profile=pricer.profile, recipe=RECIPE)
    except PolicyConflict:
        return {}
    return {c.store_id: (c.model_dump(), pricer.checkout.terms("mjölk", "ml", c, 900)) for _, c in products}


def test_every_shop_gets_what_it_gets_when_it_is_alone(planner_for, monkeypatch):
    together = found(planner_for(*rows()))
    assert len(together) > 8
    monkeypatch.setattr(same_item, "shared", lambda _product: False)
    monkeypatch.setattr(same_item, "paid_for", lambda _candidate: None)
    assert found(planner_for(*rows())) == together
    for row in rows():
        assert found(planner_for(row)) == {k: v for k, v in together.items() if k == row.store_id}


def test_the_item_is_matched_once(planner_for, monkeypatch):
    from app.services.product_matcher import ProductMatcher

    pricer, matched, match = planner_for(*rows()), [], ProductMatcher.match
    monkeypatch.setattr(ProductMatcher, "match", lambda self, need, products, **kw: (
        matched.extend(p.store_id for p in products if kw.get("store_ids")) or match(self, need, products, **kw)))
    found(pricer)
    assert matched.count("a") == 1 and not {"b", "b2", "c", "d", "f"} & set(matched)
    assert {"g", "h", "j", "k"} <= set(matched)  # Another size, shelf, word or barcode is another item.


def test_what_is_the_shops_own_is_filled_in():
    """A field that belongs to the shop but is not filled in would show one shop's value in another."""
    own = {"product_id", "store_id", "store_name", "price", "effective_price", "sale_price", "comparison_price",
           "member_price", "offers", "promotion_groups", "source_provenance"}
    assert own == same_item.OF_THE_SHOP
    one, other = rows()[2], rows()[3]
    filled = same_item.for_shop(ProductCandidate.from_product(one, 0.9), other)
    assert filled == ProductCandidate.from_product(other, 0.9)


def test_a_checkout_reads_nothing_that_is_not_in_its_key(planner_for):
    """A field the checkout reads but the key lacks would give one package another's price."""
    pricer, read = planner_for(rows()[0]), set()
    (_, candidate), = pricer.planner.resolve("mjölk", 900, "ml", profile=pricer.profile, recipe=RECIPE)

    class Recorder:
        def __getattr__(self, name):
            read.add(name)
            return getattr(candidate, name)

        def model_copy(self, *, update=None, deep=False):
            return candidate.model_copy(update=update, deep=deep)

    from app.services.basket_calculator import BasketCalculator
    from app.services.purchase_quantity_resolver import PurchaseQuantityResolver

    need = SimpleNamespace(canonical_name="mjölk", required_quantity=900, unit="ml")
    assert BasketCalculator().quote_item(need, Recorder()).total_price == 15
    PurchaseQuantityResolver().resolve(Recorder(), required_quantity=1, required_unit="ml")
    only_named = {"product_id", "product_name", "canonical_name", "store_id", "store_name", "category", "chain", "gtin",
                  "price_context_type", "coverage", "source_provenance", "match_score", "semantic_evidence",
                  "semantic_confidence", "canonical_food", "food_family", "product_role", "product_form",
                  "selected_price_contract_id"}
    known_empty = {"offers", "promotion_groups", "purchase_terms"}
    assert {"price", "package_quantity", "usable_quantity"} <= read
    assert read & set(ProductCandidate.model_fields) - only_named - known_empty <= (
        set(ProductCandidate.model_fields) - same_item._NOT_PAID_FOR)
