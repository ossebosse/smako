"""A list with only the chosen shops answers as the whole list does (owner decision 2026-12-27)."""
from __future__ import annotations

import gc
import weakref
from dataclasses import dataclass
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from app.config import Settings
from app.models import ProductCandidate
from app.models.personal import ExtraNeed
from app.services import campaign_recipes, price_list_saved, receipt_prices
from app.services.generic_items import generic_item_index, generic_search_positions
from app.services.meal_prepared_artifacts import (
    ingredient_search_positions,
    prepare_ingredient_search,
)
from app.services.personal_planner import PersonalPlanner
from app.services.personal_policy import PolicyConflict
from app.services.personal_source_facts import (
    FactsCollection,
    cached_retained_facts,
    load_retained_facts,
)
from app.services.price_list_part import part_of, with_companions
from app.services.product_search import ProductSearchRequest

from backend.tests.test_personal_planning_v2 import NOW, prepared, product, request, run, state

GTIN = "7310865004703"


@dataclass(frozen=True)
class Fact:
    """Product facts, told apart only by their name here."""

    name: str
    source: str | None = None


COMPLETED, COOPS = Fact("completed from another shop"), Fact("coop's")


@pytest.fixture
def whole():
    result = prepared(
        product("Äggula", 200, "g", 40, store="coop"),
        product("Äggulan färsk pasta", 250, "g", 30, store="ica"),
        product("Mjölk", 1000, "ml", 12, store="ica"), product("Mjölk eko", 1000, "ml", 18, store="willys"),
        product("Pasta Penne", 500, "g", 15, store="ica", gtin=GTIN),
        product("Pasta Penne", 500, "g", 11, store="willys", gtin=GTIN),
        product("Bröd", 500, "g", 25, store="willys"))
    pasta = [ProductCandidate.from_product(p, 1) for p in result.universe.products if p.name == "Pasta Penne"]
    object.__setattr__(result, "economic_pool", result.economic_pool.model_copy(
        update={"candidates_by_name": {"pasta": pasta}, "matched_candidates_by_name": {"pasta": pasta[:1]}}))
    return result


def identities(p, positions):
    return {(p.universe.products[n].store_id, p.universe.products[n].product_id) for n in positions}


@pytest.mark.parametrize("shops", [("ica",), ("willys",), ("ica", "willys"), ("coop", "ica", "willys")])
def test_every_search_finds_what_the_whole_list_finds_in_those_shops(whole, shops):
    part = part_of(whole, shops, facts={})
    assert {p.store_id for p in part.universe.products} == set(shops) == {s.store_id for s in part.stores}
    for word in ("äggula", "ägg", "mjölk", "pasta", "penne", "bröd", "mjöl", "finns inte"):
        for search in (lambda p, word=word: ingredient_search_positions(p, word, complete=False),
                       lambda p, word=word: generic_search_positions(p, word),
                       lambda p, word=word: {n for key in p.product_search_index.retrieve(ProductSearchRequest(query=word))[0]
                                             for n in p.product_search_index.groups.get(key, ())}):
            assert identities(part, search(part)) == {i for i in identities(whole, search(whole)) if i[0] in shops}
    for name in ("canonical", "gtin", "chain", "context", "category", "name_token"):
        for entry in getattr(whole.universe.indexes, name):
            wanted = {i for i in identities(whole, entry.product_indexes) if i[0] in shops}
            assert identities(part, part.universe.indexes.positions(name, entry.key)) == wanted


def test_a_word_only_another_shop_has_is_not_widened(whole):
    """Without the whole list's words "äggula" found the pasta in the ICA shop."""
    assert not ingredient_search_positions(part_of(whole, ["ica"], facts={}), "äggula", complete=False)


def test_the_goods_are_judged_by_every_shops_category():
    p = prepared(
        product("Banan", 1000, "g", 25, store="ica").model_copy(update={"category": "Okategoriserad"}),
        product("Banan", 1000, "g", 20, store="coop").model_copy(update={"category": "Godis > Skumgodis"}))
    part = part_of(p, ["ica"], facts={})
    [position] = part.universe.indexes.positions("context", "ica")
    [before] = p.universe.indexes.positions("context", "ica")
    assert generic_item_index(part).categories(position) == generic_item_index(p).categories(before)
    assert len(generic_item_index(part).categories(position)) == 2
    assert generic_item_index(part).reason("banan", position) == generic_item_index(p).reason("banan", before)


def test_facts_and_recipe_prices_come_from_the_whole_list(whole):
    facts = FactsCollection({("ica", "Mjölk"): COMPLETED, ("coop", "Äggula"): COOPS})
    place = {(p.store_id, p.product_id): n for n, p in enumerate(whole.universe.products)}
    need = campaign_recipes.Need("pasta", "g", ((0, 0),), ("ica", "willys"), (
        (place["ica", "Pasta Penne"], 500.0, (15.0,), 1), (place["willys", "Pasta Penne"], 500.0, (11.0,), 1)))
    links = campaign_recipes.Links(whole.universe.universe_id, (need,), {("ica", "Pasta Penne"): (0,), ("willys", "Pasta Penne"): (0,)})
    part = part_of(whole, ["willys"], facts=facts, links=links)
    assert cached_retained_facts(part) == load_retained_facts(part) == {}
    assert cached_retained_facts(part_of(whole, ["ica"], facts=facts)) == {("ica", "Mjölk"): COMPLETED}
    kept = campaign_recipes.current(part)
    assert (kept.universe_id, kept.needs[0].stores, kept.products) == (part.universe.universe_id, ("willys",), {("willys", "Pasta Penne"): (0,)})
    [(position, *terms)] = kept.needs[0].prices
    assert part.universe.products[position].store_id == "willys" and terms == [500.0, (11.0,), 1]
    assert campaign_recipes.current(part_of(whole, ["ica"], facts=facts)) is None  # Not worked out yet.


def test_what_is_worked_out_ahead_goes_with_the_shops(whole, monkeypatch):
    """Without it each new choice of shops searched for every food of the library again."""
    monkeypatch.setattr("app.services.declaration_semantics.declaration_food_class",
                        lambda product, fact: "bread" if fact else None)
    monkeypatch.setattr("app.services.meal_prepared_artifacts.own_facts", lambda facts: lambda product: facts.get(product.name))
    part = part_of(whole, ["willys", "coop"], facts=FactsCollection({"Bröd": COMPLETED}, version="with bread"))
    searched = prepare_ingredient_search(whole)
    assert set(prepare_ingredient_search(part)) == set(searched)
    for food, found in searched.items():
        assert identities(part, prepare_ingredient_search(part)[food]) == {
            i for i in identities(whole, found) if i[0] in {"willys", "coop"}}
    assert {part.universe.products[n].name: kind for n, kind in part.part.declared.items()} == {"Bröd": "bread"}
    assert {food: [c.store_id for c in found] for food, found in part.economic_pool.candidates_by_name.items()} == {"pasta": ["willys"]}


def test_a_part_buys_what_the_whole_list_buys(whole):
    wanted = [ExtraNeed(query=q, quantity=n, unit=u, confirmed=True) for q, n, u in (("mjölk", 1500, "ml"), ("pasta penne", 400, "g"))]
    for shops in (["ica"], ["willys"], ["ica", "willys"]):
        chosen = request(extras=wanted).model_copy(update={"allowed_store_ids": shops})
        parts = [run(p, chosen).optimized_basket.model_dump(mode="json") for p in (whole, part_of(whole, shops, facts={}))]
        assert parts[0] == parts[1]
    missing = request(extras=[ExtraNeed(query="äggula", quantity=100, unit="g", confirmed=True)]).model_copy(
        update={"allowed_store_ids": ["ica"]})
    said = []
    for p in (whole, part_of(whole, ["ica"], facts={})):
        with pytest.raises(PolicyConflict) as error:
            run(p, missing)
        said.append((str(error.value), error.value.code))
    assert said[0] == said[1]


def test_two_parts_of_a_list_are_different_lists_and_a_part_is_not_divided_again(whole):
    ica, willys = (part_of(whole, [shop], facts={}) for shop in ("ica", "willys"))
    ids = {p.universe.universe_id for p in (whole, ica, willys)} | {p.universe.products_digest for p in (whole, ica, willys)}
    assert len(ids) == 6 and part_of(whole, ["ica"], facts={}).universe.universe_id == ica.universe.universe_id
    with pytest.raises(ValueError, match="whole list"):
        part_of(ica, ["ica"], facts={})
    with pytest.raises(ValueError, match="outside the price list: hemkop"):
        part_of(whole, ["hemkop"], facts={})


def test_the_contexts_of_a_chosen_shop_go_with_it(whole, monkeypatch):
    monkeypatch.setattr(type(whole), "online_stand_ins", lambda _self: {"coop": frozenset({"willys"})})
    monkeypatch.setattr(type(whole), "store_companions", lambda _self: {"ica": frozenset({"willys"})})
    assert with_companions(whole, ["willys"]) == {"ica", "willys"}
    assert with_companions(whole, ["coop"]) == {"coop", "ica", "willys"}


def test_a_barcode_on_a_chosen_shops_receipt_is_lent_from_the_shop_that_lists_it(whole, monkeypatch):
    day = date(2026, 9, 1)
    entry = {"name": "PASTA", "price": 9.0, "last_seen": day, "store": "Coop", "persistent": True,
             "forget_after": day + timedelta(days=3650), "temporary_until": day}
    learned = {"version": 4, "prices": {}, "items": {receipt_prices.gtin_key(GTIN): {"coop": entry}}}
    monkeypatch.setattr(receipt_prices, "_state", lambda: learned)
    part = part_of(whole, ["coop"], facts={})
    assert part.part.receipts == 4
    assert {(p.store_id, p.name) for p in part.universe.products} == {
        ("coop", "Äggula"), ("ica", "Pasta Penne"), ("willys", "Pasta Penne")}
    chosen = request(extras=[ExtraNeed(query="pasta penne", quantity=400, unit="g", confirmed=True)]).model_copy(
        update={"allowed_store_ids": ["coop"]})
    bought = [run(p, chosen).optimized_basket.model_dump(mode="json") for p in (whole, part)]
    assert bought[0] == bought[1] and bought[1]["total"] == 9
    learned["items"] = {}
    assert part_of(whole, ["coop"], facts={}).universe.universe_id != part.universe.universe_id


def test_the_areas_other_shops_are_still_named(whole):
    stores = tuple(s.model_copy(update={"coverage": "offers_only" if s.store_id == "ica" else "full_catalog"})
                   for s in whole.stores)
    object.__setattr__(whole, "stores", stores)
    missing = request(extras=[ExtraNeed(query="bröd", quantity=100, unit="g", confirmed=True)]).model_copy(
        update={"allowed_store_ids": ["ica"]})
    said = []
    for p in (whole, part_of(whole, ["ica"], facts={})):
        with pytest.raises(PolicyConflict) as error:
            run(p, missing)
        said.append(str(error.value))
    assert said[0] == said[1] and "till exempel coop, willys." in said[1]


def test_one_chosen_shop_is_named_when_it_lacks_something(whole):
    """The text spoke of "none of the chosen shops" although only one was chosen."""
    wanted = [ExtraNeed(query=q, quantity=100, unit=u, confirmed=True) for q, u in (("mjölk", "ml"), ("bröd", "g"))]
    planner = PersonalPlanner(request(extras=wanted).model_copy(update={"allowed_store_ids": ["ica"]}),
                              Settings(price_provider="mock"), whole, state(), now=NOW)
    text = planner._store_cap_text({"mjölk [1]": [SimpleNamespace(store_id="ica")], "bröd [2]": []})
    assert text.startswith("ica har inte allt du behöver. I ica saknas bröd.")


def saved(whole, folder, *, facts=None, links=None, **limits):
    facts = FactsCollection(facts or {})
    path = price_list_saved.save(folder, whole, facts=facts, links=links, source_sha256="a" * 64)
    return price_list_saved.SavedList(path, "a" * 64, **limits)


def test_shops_read_back_from_their_files_are_the_same_part(whole, tmp_path):
    facts = {("ica", "Mjölk"): COMPLETED, ("coop", "Äggula"): COOPS}
    n = next(n for n, p in enumerate(whole.universe.products) if (p.store_id, p.name) == ("willys", "Bröd"))
    links = campaign_recipes.Links(whole.universe.universe_id, (
        campaign_recipes.Need("bröd", "g", ((0, 0),), ("willys",), ((n, 500.0, (25.0,), 1),)),), {("willys", "Bröd"): (0,)})
    again = saved(whole, tmp_path, facts=facts, links=links)
    for shops in (["ica"], ["willys", "ica"], ["coop", "ica", "willys"]):
        expected, read = part_of(whole, shops, facts=FactsCollection(facts), links=links), again.part(shops)
        assert read.universe == expected.universe and read.stores == expected.stores
        assert read.economic_pool == expected.economic_pool
        for kind in ("candidates_by_name", "semantic_candidates_by_name", "matched_candidates_by_name"):
            assert getattr(read.economic_pool, kind) == getattr(expected.economic_pool, kind)
        for field in ("facts", "categories", "elsewhere", "found", "declared"):
            assert getattr(read.part, field) == getattr(expected.part, field)
        assert (read.part.links.needs, read.part.links.products) == (expected.part.links.needs, expected.part.links.products)
        for field in ("groups", "postings", "names", "gtins", "vocabulary", "chain_contexts", "row_count"):
            assert getattr(read.product_search_index, field) == getattr(expected.product_search_index, field)
        assert read._context_partition(now=NOW, stale_age_hours=48) == expected._context_partition(now=NOW, stale_age_hours=48)


def test_the_shops_of_the_whole_list_together_are_the_whole_list(whole):
    everything = part_of(whole, [s.store_id for s in whole.stores], facts={})
    assert everything.universe.products == whole.universe.products
    assert everything.universe.indexes == whole.universe.indexes
    for field in ("groups", "postings", "names", "gtins", "vocabulary", "chain_contexts", "row_count"):
        assert getattr(everything.product_search_index, field) == getattr(whole.product_search_index, field)
    assert dict(everything.product_search_index.contracts) == dict(whole.product_search_index.contracts)


def test_a_shop_is_read_once_and_the_least_used_leave_first(whole, tmp_path, monkeypatch):
    again, read = saved(whole, tmp_path, kept_rows=4), []
    before = price_list_saved.snapshot.read
    monkeypatch.setattr(price_list_saved.snapshot, "read",
                        lambda path, **named: read.append(named["source_sha256"][65:]) or before(path, **named))
    first = again.part(["ica"])
    assert again.part(["ica"]) is first and read == ["ica"]
    again.part(["ica", "coop"])
    assert read == ["ica", "coop"]
    first = weakref.ref(first.universe)
    gc.disable()
    try:
        again.part(["willys"])  # Three rows more than the four that are kept.
        assert first() is None  # Gone without a garbage collection.
    finally:
        gc.enable()
    again.part(["ica"])
    assert read == ["ica", "coop", "willys", "ica"]


def test_a_damaged_or_unfinished_folder_is_not_used(whole, tmp_path, monkeypatch):
    again = saved(whole, tmp_path)
    shop = price_list_saved._file(again.folder, "ica")
    shop.write_bytes(shop.read_bytes()[:-3])
    with pytest.raises(price_list_saved.SavedListDamaged):
        again.part(["ica"])
    assert again.part(["coop"])
    price_list_saved._file(again.folder, "willys").write_bytes(price_list_saved._file(again.folder, "coop").read_bytes())
    with pytest.raises(price_list_saved.SavedListDamaged):  # Another shop's file under this one's name.
        again.part(["willys"])
    monkeypatch.setattr(price_list_saved, "frame_of", lambda *_, **__: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        price_list_saved.save(tmp_path, whole, facts=FactsCollection({}), links=None, source_sha256="b" * 64)
    with pytest.raises(price_list_saved.SavedListDamaged):
        price_list_saved.SavedList(price_list_saved.folder_for(tmp_path, "city:lund", "b" * 64, FactsCollection({}).version), "b" * 64)
    price_list_saved.remove_siblings(again.folder)
    assert [path.name for path in again.folder.parent.iterdir()] == [again.folder.name]
