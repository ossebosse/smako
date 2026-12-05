"""Tools around linked recipes: one package of a food, the review sheet and the pick queue.

See docs/recipes/LINK-IMPORT.md (owner decisions 2026-12-05).
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest
from app.services.generic_items import one_package, usual_amount

from backend.tests.test_generic_items import loose, product
from backend.tests.test_personal_planning_v2 import prepared

ROOT = Path(__file__).resolve().parents[2]


def _script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_one_package_is_packaged_goods_the_usual_or_the_smallest_size():
    p = prepared(
        product("Krossade Tomater", 400, "g", 12, category="Skafferi > Konserver > Krossade tomater"),
        product("Krossade Tomater Eko", 400, "g", 14, store="hemkop", category="Skafferi > Konserver > Krossade tomater"),
        product("Krossade Tomater", 500, "g", 15, store="citygross", category="Skafferi > Konserver > Krossade tomater"),
        product("Krossade Tomater", 390, "g", 11, store="coop", category="Skafferi > Konserver > Krossade tomater"),
    )
    assert one_package(p, "krossade tomater", smallest=False) == {"quantity": 400.0, "unit": "g"}
    assert one_package(p, "krossade tomater", smallest=True) == {"quantity": 390.0, "unit": "g"}
    assert one_package(p, "drakfrukt", smallest=False) is None


def test_loose_goods_have_no_package():
    p = prepared(loose("Potatis Fast", 1000, 12.9, category="Frukt & Grönt > Potatis"))
    assert one_package(p, "potatis", smallest=False) is None
    # The shopping list's one-tap amount still offers half a kilo.
    assert usual_amount(p, "potatis") == {"quantity": 500.0, "unit": "g"}


@pytest.mark.parametrize(("name", "product_name", "found"), [
    ("dijonsenap", "Dijonsenap Original", True),
    ("körsbärstomater", "Körsbärstomat", True),
    ("grekisk yoghurt", "Naturell Grekisk Yoghurt 0%", True),
    ("sambal oelek", "Sambal Oelek Smaksättare", True),
    ("gräddfil", "Crème fraiche", False),
    ("sesamolja", "Sesamfrön", False),
])
def test_review_sheet_finds_products_with_every_word(name, product_name, found):
    assert _script("review_linked_names").matches(name, product_name) is found


def _sheet(*rows):
    columns = _script("review_linked_names").COLUMNS
    return [dict.fromkeys(columns, "") | row for row in rows]


def test_only_approved_rows_become_approvals_and_each_name_needs_a_reason():
    review = _script("review_linked_names")
    rows = _sheet({"namn": "Dijonsenap", "godkänn": "ja", "enhet": "g", "motivering": "Dijonsenap.",
                   "kedja": "willys", "vara": "Dijonsenap"},
                  {"namn": "dijonsenap", "godkänn": "JA", "kedja": "hemkop", "vara": "Dijonsenap"},
                  {"namn": "dijonsenap", "godkänn": "", "kedja": "willys", "vara": "Dijonsenap Honung"})
    [approval] = review.approvals_from_sheet(rows)
    assert approval["ingredient"] == "dijonsenap" and approval["unit"] == "g"
    assert approval["products"] == [{"chain": "willys", "name": "Dijonsenap"},
                                    {"chain": "hemkop", "name": "Dijonsenap"}]
    with pytest.raises(ValueError, match="motivering"):
        review.approvals_from_sheet(_sheet({"namn": "x", "godkänn": "ja", "enhet": "g", "kedja": "a", "vara": "X"}))
    with pytest.raises(ValueError, match="enheten"):
        review.approvals_from_sheet(_sheet({"namn": "x", "godkänn": "ja", "enhet": "kg", "motivering": "X.",
                                            "kedja": "a", "vara": "X"}))
    with pytest.raises(ValueError, match="olika enheter"):
        review.approvals_from_sheet(_sheet({"namn": "x", "godkänn": "ja", "enhet": "g", "motivering": "X.",
                                            "kedja": "a", "vara": "X"},
                                           {"namn": "x", "godkänn": "ja", "enhet": "ml", "kedja": "b", "vara": "X"}))


def _plans(tmp_path, rows):
    path = tmp_path / "plans.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE consumer_plan_revisions (plan_id TEXT, revision INTEGER, "
                       "owner_actor_hash TEXT, request_json TEXT)")
    connection.executemany("INSERT INTO consumer_plan_revisions VALUES (?, ?, ?, ?)", rows)
    connection.commit()
    return connection


def _request(*picked):
    return json.dumps({"personal": {"slots": [{"recipe": {"ingredients": [
        {"name": name, "quantity": 1, "unit": "g", "product_keys": keys, "product_label": "Vara"}
        for name, keys in picked]}}]}})


def test_pick_queue_counts_people_on_the_latest_revision_only(tmp_path):
    queue = _script("linked_pick_queue")
    connection = _plans(tmp_path, [
        ("p1", 1, "a", _request(("Dijonsenap", ["willys:1"]))),
        ("p2", 1, "b", _request(("dijonsenap", ["willys:1"]))),
        ("p3", 1, "b", _request(("dijonsenap", ["willys:1"]))),          # the same person again
        ("p4", 1, "c", _request(("dijonsenap", ["willys:1"]))),
        ("p4", 2, "c", _request(("dijonsenap", ["hemkop:9"]))),          # changed their mind
        ("p5", 1, "d", _request(("sesamolja", ["willys:2"]))),
        ("p6", 1, None, _request(("dijonsenap", ["willys:1"]))),         # no owner: not counted
    ])
    try:
        rows = queue.pick_queue(connection, min_people=2)
    finally:
        connection.close()
    assert rows == [{"name": "dijonsenap", "product_keys": ["willys:1"], "product_label": "Vara", "people": 2}]
    # Nothing that names a plan or a person is printed.
    assert not {"a", "b", "c", "p1", "p2"} & {str(v) for row in rows for v in row.values()}


def test_pick_queue_never_lists_one_persons_choice(monkeypatch, tmp_path):
    queue = _script("linked_pick_queue")
    monkeypatch.setattr("sys.argv", ["linked_pick_queue", "--plans", str(tmp_path / "x.sqlite3"),
                                     "--min-people", "1"])
    with pytest.raises(SystemExit, match="at least 2"):
        queue.main()
