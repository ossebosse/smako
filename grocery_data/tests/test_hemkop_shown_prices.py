"""The ordinary price beside a Hemköp campaign is kept for that shop (owner decision 2026-12-29). Synthetic rows."""
import json
import sqlite3
from contextlib import closing

import pytest

from grocery_data.app.services.hemkop_shown_prices import FACTS, remember, remembered, shown_price

CREAM = "101173865_ST"


def row(price="16,98", *, article=CREAM, codes=None, campaign=12, count=1, **changes):
    return {"name": "Vispgrädde", "priceUnit": "kr/st", "priceNoUnit": price, "price": f"{price} kr",
            "productBasketType": {"code": "ST"}, "potentialPromotions": [{
                "mainProductCode": article, "productCodes": codes or [article], "qualifyingCount": count,
                "price": campaign}], **changes}


def offers(path, *seen):
    """The offers database: one approved collection per (shop, day, rows)."""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS catalog_snapshots (id, state, chain, coverage, scope_key)")
        db.execute("CREATE TABLE IF NOT EXISTS source_products (id, store_external_id, fetched_at, source_fields)")
        db.execute("CREATE TABLE IF NOT EXISTS promotions (source_product_id, catalog_snapshot_id, source_payload)")
        for shop, day, rows, *state in seen:
            snapshot = f"{shop}-{day}"
            db.execute("INSERT INTO catalog_snapshots VALUES (?, ?, 'hemkop', 'offers_only', ?)",
                       (snapshot, *(state or ["promoted"]), f"solna:hemkop:{shop}:offer-rows"))
            for n, item in enumerate(rows):
                db.execute("INSERT INTO source_products VALUES (?, ?, ?, ?)", (f"{snapshot}-{n}", shop, f"{day} 04:00:00",
                           json.dumps({"verified_store_scope": True, "source_sha256": "a" * 64})))
                db.execute("INSERT INTO promotions VALUES (?, ?, ?)",
                           (f"{snapshot}-{n}", snapshot, json.dumps({"source_row": item})))
    return path


def the_range(path, **articles):
    """Another shop's collected range, where the article's own name and package are."""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE catalog_snapshots (id, is_active, state, chain, coverage, created_at)")
        db.execute("CREATE TABLE source_products (id, catalog_snapshot_id, external_product_id)")
        db.execute(f"CREATE TABLE products (source_product_id, {', '.join(FACTS)})")
        db.execute("INSERT INTO catalog_snapshots VALUES ('r', 1, 'promoted', 'hemkop', 'full_online_catalog', '')")
        for article, changes in articles.items():
            facts = {"name": "Vispgrädde 36%", "category_path": '["Mejeri"]', "semantic_confidence": "high",
                     "sale_model": "fixed_package", "quantity_confidence": "exact", "package_quantity": 500,
                     "package_unit": "ml", "usable_quantity": 500, "usable_unit": "ml", "sale_unit": "st", **changes}
            db.execute("INSERT INTO source_products VALUES (?, 'r', ?)", (article, article))
            db.execute(f"INSERT INTO products VALUES ({', '.join('?' * (len(FACTS) + 1))})",
                       (article, *(facts.get(name) for name in FACTS)))
    return path


def prices(database, *shops):
    return {shop: {r["article"]: (r["regular_price"], r["observed_at"].date().isoformat()) for r in rows}
            for shop, rows in remembered(database, set(shops)).items()}


def test_a_price_stays_until_the_same_shop_shows_another_one(tmp_path):
    catalogue = the_range(tmp_path / "range.sqlite", **{CREAM: {}})
    database = offers(tmp_path / "offers.sqlite", ("4138", "2026-03-02", [row("17,50")]), ("4138", "2026-03-01", [row()]),
                      ("4655", "2026-03-01", [row("18,00")]))
    assert remember(database, catalogue) == {"status": "saved", "prices": 2, "articles": 1, "of_unknown_articles": 0}
    expected = {"4138": {CREAM: (17.5, "2026-03-02")}, "4655": {CREAM: (18.0, "2026-03-01")}}
    assert prices(database, "4138", "4655") == expected
    (cream,) = remembered(database, {"4138"})["4138"]
    assert (cream["name"], cream["package_quantity"], cream["category_path"]) == ("Vispgrädde 36%", 500, ["Mejeri"])

    with closing(sqlite3.connect(database)) as db, db:  # The clean-up takes the old campaigns two weeks later.
        db.executescript("DELETE FROM promotions; DELETE FROM source_products")
    with closing(sqlite3.connect(catalogue)) as db, db:  # And the article leaves the range.
        db.execute("DELETE FROM source_products")
    offers(database, ("4138", "2026-12-20", [row("19,95", article="other_ST")]))
    remember(database, catalogue)
    assert prices(database, "4138", "4655") == expected
    offers(database, ("4138", "2026-12-28", [row("19,95")]))
    remember(database, catalogue)
    assert prices(database, "4138", "4655") == {**expected, "4138": {CREAM: (19.95, "2026-12-28")}}


def test_a_group_campaign_gives_the_price_of_the_article_it_shows(tmp_path):
    catalogue = the_range(tmp_path / "range.sqlite", **{CREAM: {}, "loose_ST": {"sale_model": "sold_by_weight"}})
    database = offers(tmp_path / "offers.sqlite", ("4138", "2026-12-28", [
        row(codes=[CREAM, "second_ST"], count=2, campaign=30), row(article="loose_ST"), row(article="unknown_ST")]))
    assert remember(database, catalogue)["of_unknown_articles"] == 1
    assert prices(database, "4138") == {"4138": {CREAM: (16.98, "2026-12-28")}}  # Not of the second article.


def test_a_refused_collection_and_an_older_database_give_nothing(tmp_path):
    database = offers(tmp_path / "offers.sqlite", ("4138", "2026-12-28", [row()], "rejected"))
    assert remembered(database, {"4138"}) == {}
    assert remember(database, tmp_path / "none.sqlite")["prices"] == 0


@pytest.mark.parametrize("changes", [
    {"priceNoUnit": "17,98"}, {"priceNoUnit": None}, {"priceNoUnit": "ca 17"}, {"priceUnit": "kr/kg"},
    {"productBasketType": {"code": "KG"}}, {"potentialPromotions": []}, {"campaign": 20}, {"count": 0},
    {"codes": ["another_ST"]}, {"price": "0,00 kr", "priceNoUnit": "0,00"}])
def test_an_unclear_price_is_not_kept(changes):
    assert shown_price(row(**changes)) is None


@pytest.mark.parametrize("written,value", [("16,98", "16.98"), ("1\u00a0049,00", "1049.00"), ("249", "249.0")])
def test_swedish_prices(written, value):
    assert str(shown_price(row(written))[1]) == value
