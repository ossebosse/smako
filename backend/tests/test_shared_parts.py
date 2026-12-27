"""Equal immutable parts of products are one object; nothing else changes."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

from app.models.product import OfferKind, OfferMetadata, Product
from app.models.provenance import SourceProvenance
from app.models.shared_parts import SharedParts
from pydantic import BaseModel, ConfigDict

SEEN = datetime(2026, 12, 27, 6, 0, tzinfo=UTC)


def _product(store: str = "a", *, seen: datetime = SEEN, price: float = 20.5) -> Product:
    # Through JSON, so every product starts with its own copies.
    return Product.model_validate_json(Product(
        product_id="mjolk", name="Mjölk 1 l", canonical_name="mjölk", category="Mejeri",
        store_id=store, store_name="Butiken", package_quantity=1000, package_unit="ml",
        price=price, effective_price=18.5,
        offers=[OfferMetadata(kind=OfferKind.CAMPAIGN, price=18.5, description="Veckans", valid_from=date(2026, 12, 21),
                              valid_to=date(2027, 1, 3))],
        source_provenance=SourceProvenance(
            source_provider="own", source_channel="catalog", source_snapshot_id="s1",
            source_observed_at=seen),
    ).model_dump_json())


def test_equal_parts_are_shared_and_content_is_unchanged():
    parts = SharedParts()
    before = [_product("a"), _product("b")]
    text = [(p.model_dump_json(), p.model_dump_json(exclude_unset=True)) for p in before]
    first, second = (parts.adopt(p) for p in before)
    assert [first, second] == [_product("a"), _product("b")]
    assert [(p.model_dump_json(), p.model_dump_json(exclude_unset=True))
            for p in (first, second)] == text
    assert first is before[0] and first is not second
    assert first.source_provenance is second.source_provenance
    assert first.offers[0] is second.offers[0]
    assert first.name is second.name
    assert first.model_fields_set == _product("a").model_fields_set


def test_lists_stay_each_products_own():
    parts = SharedParts()
    first, second = parts.adopt(_product("a")), parts.adopt(_product("b"))
    assert first.offers is not second.offers
    first.offers.clear()
    assert len(second.offers) == 1


def test_values_that_only_compare_equal_stay_apart():
    class Row(BaseModel):
        model_config = ConfigDict(frozen=True)
        value: Decimal | float | datetime

    parts = SharedParts()
    same_instant = SEEN.astimezone(timezone(timedelta(hours=1)))
    for one, other in ((Decimal("1.0"), Decimal("1.00")), (SEEN, same_instant), (0.0, -0.0)):
        assert one == other
        shared = [parts.adopt(Row.model_construct(value=value)).value for value in (one, other)]
        assert [repr(v) for v in shared] == [repr(one), repr(other)]


def test_a_part_with_other_supplied_fields_or_its_own_list_is_not_merged():
    class Part(BaseModel):
        model_config = ConfigDict(frozen=True)
        name: str = "x"
        rows: list[str] | None = None

    class Whole(BaseModel):
        model_config = ConfigDict(frozen=True)
        part: Part

    parts = SharedParts()
    default, given, again = (parts.adopt(Whole(part=p)).part
                             for p in (Part(), Part(name="x"), Part(name="x")))
    assert default is not given and given is again
    listed = [parts.adopt(Whole(part=Part(rows=["a"]))).part for _ in range(2)]
    assert listed[0] is not listed[1]


def test_a_part_whose_supplied_fields_were_handed_out_is_left_alone():
    parts = SharedParts()
    parts.adopt(_product("a"))
    second = _product("b")
    handed_out = second.source_provenance.model_fields_set
    kept = second.source_provenance
    parts.adopt(second)
    assert second.source_provenance is kept
    assert kept.model_fields_set is handed_out


def test_models_that_can_change_are_left_alone():
    class Loose(BaseModel):
        name: str

    parts = SharedParts()
    parts.adopt(_product())
    row = Loose(name=str(b"Butiken", "ascii"))
    name = row.name
    assert parts.adopt(row) is row and row.name is name
