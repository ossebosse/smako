"""Owner decision 2026-12-22: a shop that loses its campaigns is said the same morning."""

from grocery_data.app.services.coop_offer_job import (
    note_problems,
    offer_counts,
    unreviewed_fields,
)


def item(group, *, blocked=False, unreviewed=()):
    return {"source_fields": {"source_group_id": group, "purchase_blockers": ["x"] if blocked else []},
            "offers": [{"source_payload": {"group_offer_id": group, "source_record": {"unreviewedFields": list(unreviewed)}}}]}


def problem(outcome, *, usual=None, failed=0):
    row = {"store_id": "a", "selected": True, "failed_attempts": failed}
    selection = {"stores": [row, {"store_id": "b", "selected": True}]}
    note_problems(selection, {"a": outcome}, previous={"stores": [{"store_id": "a", "usual_offers": usual}]})
    assert "problem" not in selection["stores"][1]  # Not fetched this time.
    return row.get("problem"), row["usual_offers"]


def test_offers_are_counted_once_and_as_used_when_one_item_is():
    parsed = {"products": [item("1", blocked=True), item("1"), item("2", blocked=True)]}
    assert offer_counts(parsed) == {"read": 2, "used": 1}


def test_a_new_field_is_named_with_its_value_and_number_of_offers():
    new = {"field": "offer.newLabel", "value": "1"}
    parsed = {"products": [item("1", blocked=True, unreviewed=[new]), item("1", blocked=True, unreviewed=[new]), item("2")]}
    assert unreviewed_fields(parsed) == [{"field": "offer.newLabel", "value": "1", "offers": 1}]


def test_problems():
    good = {"offer_counts": {"read": 84, "used": 60}}
    assert problem(good) == (None, 60)
    assert problem(good, usual=62) == (None, 60)
    assert problem({"offer_counts": {"read": 84, "used": 20}}, usual=60) == ("few", 50)
    assert problem({"offer_counts": {"read": 12, "used": 3}}, usual=12)[0] is None  # Too small to compare.
    assert problem({"status": "failed"}, usual=60, failed=1) == ("unread", 60)
    assert problem({**good, "unreviewed_fields": [{"field": "x", "value": 1, "offers": 1}]}, usual=60)[0] == "new_field"
