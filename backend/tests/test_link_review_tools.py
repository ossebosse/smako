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


def test_a_loose_approval_can_name_the_brand():
    # Fresh "Timjan" (no brand) and dried "Timjan" (Santa Maria) share a shelf name.
    from app.services.owner_product_approvals import approval_for

    from backend.tests.test_personal_planning_v2 import product

    fresh = product("Timjan", 15, "g", 25, store="willys").model_copy(update={"brand": None})
    dried = product("Timjan", 20, "g", 25, store="hemkop").model_copy(update={"brand": "Santa Maria"})
    assert approval_for("färsk timjan", fresh, "raw_edible") is not None
    assert approval_for("färsk timjan", dried, "raw_edible") is None


def test_reviewed_batch_of_2026_12_05_keeps_forms_apart():
    import json

    from app.services.owner_product_approvals import LINKED_RECIPE_PATH

    approvals = {a["ingredient"]: a for a in json.loads(LINKED_RECIPE_PATH.read_text(encoding="utf-8"))["approvals"]}
    shelf = {name: {p["name"] for p in a["products"]} for name, a in approvals.items()}
    assert not any("Svarta" in n or "Oskalade" in n for n in shelf["sesamfrön"])
    assert not any("Örtmarinad" in n or "Klass 1" in n for n in shelf["soltorkade tomater"])
    assert not any("Rustica" in n or "Krossade" in n for n in shelf["passerade tomater"])
    assert not shelf["rött matlagningsvin"] & shelf["vitt matlagningsvin"]
    assert all(p.get("brand") == "" for p in approvals["färsk timjan"]["products"])
    # Not on the shelves of the reference: never replaced by another form.
    # (Fresh shiitake and rostade sesamfrön were found and approved on 2026-12-06.)


def test_reviewed_batch_of_2026_12_06_keeps_forms_apart():
    import json

    from app.services.owner_product_approvals import LINKED_RECIPE_PATH

    approvals = {a["ingredient"]: a for a in json.loads(LINKED_RECIPE_PATH.read_text(encoding="utf-8"))["approvals"]}
    shelf = {name: {p["name"] for p in a["products"]} for name, a in approvals.items()}
    assert all("Malen" in n for n in shelf["vitpeppar"] | shelf["kryddpeppar"])
    assert not shelf["senapsfrön"] & shelf["bruna senapsfrön"]
    assert not shelf["cashewnötter"] & (shelf["saltade cashewnötter"] | shelf["rostade cashewnötter"])
    assert not any("Marinerade" in n for n in shelf["kycklingben"])
    assert not any(w in n for n in shelf["kycklingvingar"] for w in ("Buffalo", "Heta", "Krispy"))
    assert not any(w in n for n in shelf["pesto"] for w in ("Rosso", "Nötfri", "Calabrese", "Tofu"))
    assert not any("Tärnat" in n for n in shelf["bacon"]) and all("Tärnat" in n for n in shelf["tärnat bacon"])
    assert all(p.get("brand") == "" for name in ("färsk oregano", "färsk dragon", "färsk körvel", "färsk spenat")
               for p in approvals[name]["products"])
    assert all(p.get("brand") for p in approvals["dragon"]["products"])
    # Ättika is 24 %, ättiksprit 12 %; ättika for cleaning is neither.
    assert all(p.get("brand", "").casefold() != "häxan" for p in approvals["ättika"]["products"])
    assert not shelf["ättika"] & shelf["ättiksprit"]
    # Not on the shelves of the reference, or not one food: never approved. (Forellrom
    # is sold as regnbågsrom; it was approved in the batch of 2026-12-06.)
    assert not {"köttfärs", "blåmusslor"} & approvals.keys()


def test_owner_decisions_of_2026_12_06_on_tomatoes_and_oxfond():
    import json

    from app.services.owner_product_approvals import LINKED_RECIPE_PATH

    approvals = {a["ingredient"]: a for a in json.loads(LINKED_RECIPE_PATH.read_text(encoding="utf-8"))["approvals"]}
    shelf = {name: {p["name"] for p in a["products"]} for name, a in approvals.items()}
    # Fresh cherry tomatoes go by körsbärs-, cocktail-, vinbärs- or babyplommon-; never canned or large plum.
    assert all("Cocktail" in n or "Cockt" in n or "abyplommon" in n for n in shelf["körsbärstomater"])
    assert not shelf["körsbärstomater"] & shelf["konserverade körsbärstomater"]
    # Swedish shops sell oxfond as "Oxfond med Rödvin"; a stock concentrate sold as diluted litres is not it.
    assert shelf["oxfond"] == {"Oxfond med Rödvin"}


def test_sixth_reviewed_batch_keeps_forms_apart():
    import json

    from app.services.owner_product_approvals import LINKED_RECIPE_PATH

    approvals = {a["ingredient"]: a for a in json.loads(LINKED_RECIPE_PATH.read_text(encoding="utf-8"))["approvals"]}
    shelf = {name: {p["name"] for p in a["products"]} for name, a in approvals.items()}
    assert shelf["forellrom"] == {"Regnbågsrom"}
    assert not shelf["mandelspån"] & shelf["rostade mandelspån"]
    assert not shelf["pancetta"] & shelf["tärnad pancetta"]
    assert all("Rök" in n or "rök" in n for n in shelf["rökt sidfläsk"])
    assert all("Nöt" in n for n in shelf["grytbitar av nöt"])
    assert shelf["minimarshmallows"] == {"Marshmallows Mini Vit"}
    assert not any("Färsk" not in n for n in shelf["ankbröst"])
    assert not any(w in n for n in shelf["fransyska"] for w in ("Lövbit", "Skivad"))
    assert all("Surdeg" in n and "Cereal" not in n for n in shelf["surdegsbaguette"])
    assert "soltorkade tomater i olja" in approvals["soltorkade tomater"]["recipe_names"]
    # Not in the reference: never approved from this batch.
    assert not {"vörtbröd", "svartvinbärssaft"} & approvals.keys()


def test_seventh_reviewed_batch_of_2026_12_06():
    import json

    from app.services.owner_product_approvals import LINKED_RECIPE_PATH

    approvals = {a["ingredient"]: a for a in json.loads(LINKED_RECIPE_PATH.read_text(encoding="utf-8"))["approvals"]}
    shelf = {name: {p["name"] for p in a["products"]} for name, a in approvals.items()}
    # Äppelcidervinäger and roasted sesame are on the shelves under these names; earlier searches missed them.
    assert shelf["äppelcidervinäger"] == {"Äppelcider Vinäger"}
    assert shelf["rostade sesamfrön"] == {"Sesam Rostad Vit"} and not shelf["sesamfrön"] & shelf["rostade sesamfrön"]
    # Owner: Dr. Oetker's unsalted chopped pistachios are pistagenötter; salted snacks never.
    assert shelf["pistagenötter"] == {"Pistage Hackad"}
    assert shelf["tabasco habanero"] == {"Tabasco Habanero Sauce"} and not shelf["tabasco"] & shelf["tabasco habanero"]
    assert all("8" in n for n in shelf["pecorino"]) and "pecorino romano" not in approvals["pecorino"]["recipe_names"]
    assert shelf["vit balsamvinäger"] == {"Balsamvinäger Vit"}
    assert all("Din Egen" in n or "5minuters" in n for n in shelf["inläggningssill"])
    assert all("Shi" in n for n in shelf["shiitake"])
    assert not any(w in n for n in shelf["rostbröd"] | shelf["ljust surdegsbröd"] | shelf["lantbröd"]
                   for w in ("Brioche", "Glutenfri", "Grekiskt", "Morot", "Kärnsund"))


def test_eighth_reviewed_batch_of_2026_12_06():
    import json

    from app.services.owner_product_approvals import LINKED_RECIPE_PATH

    approvals = {a["ingredient"]: a for a in json.loads(LINKED_RECIPE_PATH.read_text(encoding="utf-8"))["approvals"]}
    shelf = {name: {p["name"] for p in a["products"]} for name, a in approvals.items()}
    # Pickled red cabbage, an e-cigarette flavour and a pickled "Blandad Sallad" are not the fresh food.
    assert not any("Dansk" in n or "Klassisk" in n for n in shelf["rödkål"])
    assert not any("Dripped" in n for n in shelf["honungsmelon"])
    assert shelf["sallad"] == {"Blandsallad", "Blandsallad Klass 1"}
    # Kummin is caraway: never spiskummin, and whole only.
    assert not any("Spis" in n or "Malen" in n for n in shelf["kummin"])
    assert not any("Osötad" in n for n in shelf["kondenserad mjölk"])
    assert not any("Rostade" in n or "Hackade" in n for n in shelf["hasselnötter"])
    assert not any(w in n for n in shelf["salsicciafärs"] for w in ("Chili", "Fänkål"))
    assert not any("Lättsockrad" in n or "Squeezy" in n for n in shelf["aprikosmarmelad"])
    assert not any("Grekisk" in n for n in shelf["italiensk salladskrydda"])
    # Porter is folköl from the shop; the recipe's dark beer is the same.
    assert "mörk öl" in approvals["porter"]["recipe_names"] and all("3.5" in n for n in shelf["porter"])
    # Not proposed, or not one food: left for a later decision.
    assert not {"pilgrimsmusslor", "pastasås", "rostad sesamolja", "vit misopasta", "kaffe"} & approvals.keys()


def test_whole_nutmeg_is_muskot_and_one_package_finds_it():
    # Owner decision 2026-12-08: grated nutmeg is nutmeg; a whole nut is grated.
    # A name search for "muskot" never finds "Muskotnöt": the approval does.
    p = prepared(
        product("Muskotnöt Hel Påse", 13, "g", 29.9, store="willys", brand="Kockens"),
        product("Muskotnöt Malen Burk", 40, "g", 34.9, store="willys", brand="Kockens"),
    )
    assert one_package(p, "muskot", smallest=True) == {"quantity": 13.0, "unit": "g"}


def test_the_nutmeg_approval_is_dry_and_names_whole_and_ground_nuts():
    from app.services.owner_product_approvals import LINKED_RECIPE_PATH

    approvals = json.loads(LINKED_RECIPE_PATH.read_text(encoding="utf-8"))["approvals"]
    (muskot,) = [a for a in approvals if a["ingredient"] == "muskot"]
    assert muskot["forms"] == ["dry"] and muskot["unit"] == "g"
    names = {p["name"] for p in muskot["products"]}
    assert {"Muskotnöt Hel", "Muskotnöt Hel Påse", "Muskotnöt Malen", "Muskotnöt Malen Burk"} <= names
    assert all(p["brand"] and p["package_quantity"] for p in muskot["products"])
