"""A list read from its file answers as the same list in memory does (owner goal 2026-12-27)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from app.api import plan
from app.config import Settings
from app.models import ProductCandidate
from app.models.personal import ExtraNeed
from app.models.product import OfferMetadata
from app.services import campaign_recipes, planner_processes, price_list_on_disk, receipt_prices
from app.services.generic_items import (
    generic_item_index,
    generic_search_positions,
    same_product_index,
)
from app.services.meal_prepared_artifacts import (
    found_ahead,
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
from app.services.product_planning_trace import ProductPlanningTrace
from app.services.product_search import ProductSearchRequest

from backend.tests.test_personal_planning_v2 import NOW, prepared, product, request, run, state

GTIN = "7310865004703"
SOURCE = "a" * 64
WORDS = ("äggula", "ägg", "mjölk", "pasta", "penne", "bröd", "mjöl", "finns inte")


@dataclass(frozen=True)
class Fact:
    """Product facts, told apart only by their name here."""

    name: str
    source: str | None = None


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


def links_of(whole):
    place = whole.position_of
    ica, willys = (next(k for k in place if k[0] == shop and whole.universe.products[place[k]].name == "Pasta Penne")
                   for shop in ("ica", "willys"))
    need = campaign_recipes.Need("pasta", "g", ((0, 0),), ("ica", "willys"), (
        (place[ica], 500.0, (15.0,), 1), (place[willys], 500.0, (11.0,), 1)))
    return campaign_recipes.Links(whole.universe.universe_id, (need, campaign_recipes.Need("salt", "g", ((0, 3),), aside=True)),
                                  {ica: (0,), willys: (0,)})


def on_disk(whole, folder, *, facts=None, links=None):
    path = folder / "list.tables"
    price_list_on_disk.write(path, whole, facts=FactsCollection(facts or {}), links=links or links_of(whole),
                             source_sha256=SOURCE)
    return price_list_on_disk.open_list(path, source_sha256=SOURCE)


def test_every_table_holds_what_the_list_in_memory_holds(whole, tmp_path):
    read = on_disk(whole, tmp_path)
    assert tuple(read.universe.products) == whole.universe.products
    assert read.universe.products[-1] == whole.universe.products[-1]
    assert read.universe.products[1:3] == whole.universe.products[1:3]
    assert read.universe.products_digest == whole.universe.products_digest
    assert (read.stores, read.source_name, read.oldest_observed_at) == (
        whole.stores, whole.source_name, whole.oldest_observed_at)
    for name in price_list_on_disk.INDEXES:
        entries = getattr(whole.universe.indexes, name)
        assert tuple(getattr(read.universe.indexes, name)) == entries
        assert all(read.universe.indexes.positions(name, e.key) == e.product_indexes for e in entries)
        assert read.universe.indexes.positions(name, "finns inte") == ()
    assert read.universe.indexes.store_availability == whole.universe.indexes.store_availability
    for field in (*price_list_on_disk.SEARCH, "contracts", "stores", "chain_contexts"):
        assert dict(getattr(read.product_search_index, field)) == dict(getattr(whole.product_search_index, field))
    for field in ("vocabulary", "row_count", "coffee_related", "non_human_food"):
        assert getattr(read.product_search_index, field) == getattr(whole.product_search_index, field)
    for kind in price_list_on_disk.POOLS:
        assert dict(getattr(read.economic_pool, kind)) == getattr(whole.economic_pool, kind)
    assert dict(read.position_of) == whole.position_of and dict(read.product_keys) == whole.product_keys
    assert read.online_stand_ins() == whole.online_stand_ins() and read.store_companions() == whole.store_companions()
    assert [read.universe.products.shops[n] for n in range(7)] == [p.store_id for p in whole.universe.products]


def test_every_search_finds_the_same(whole, tmp_path):
    read = on_disk(whole, tmp_path)
    for word in WORDS:
        for search in (lambda p, word=word: ingredient_search_positions(p, word, complete=False),
                       lambda p, word=word: generic_search_positions(p, word),
                       lambda p, word=word: p.product_search_index.retrieve(ProductSearchRequest(query=word)),
                       lambda p, word=word: p.product_search_index.search(ProductSearchRequest(query=word), now=NOW)):
            assert search(read) == search(whole)
    assert dict(prepare_ingredient_search(read)) == dict(prepare_ingredient_search(whole))
    assert {how: dict(foods) for how, foods in read.ahead.found.items()} == {
        how: dict(foods) for how, foods in found_ahead(whole, FactsCollection({})).items()}


def test_what_is_known_about_each_product_is_the_same(whole, tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.declaration_semantics.declaration_food_class",
                        lambda _product, fact: "bread" if fact else None)
    monkeypatch.setattr("app.services.meal_prepared_artifacts.own_facts",
                        lambda facts: lambda p: facts.get((p.store_id, p.product_id)))
    bread = next(k for k, n in whole.position_of.items() if whole.universe.products[n].name == "Bröd")
    facts = FactsCollection({bread: Fact("from the shop")})
    read = on_disk(whole, tmp_path, facts=facts)
    assert cached_retained_facts(read) is load_retained_facts(read) is read.ahead.facts
    assert dict(read.ahead.facts) == facts and read.ahead.facts.version == facts.version
    assert read.ahead.declared == {whole.position_of[bread]: "bread"}
    assert read.ahead.declared_positions == {"bread": {whole.position_of[bread]}}
    one, other = generic_item_index(whole), generic_item_index(read)
    for n in range(len(whole.universe.products)):
        assert other.categories(n) == one.categories(n)
        assert [other.reason(word, n) for word in WORDS] == [one.reason(word, n) for word in WORDS]
    keys = list(whole.product_search_index.groups)
    assert [same_product_index(read).others([key]) for key in keys] == [
        same_product_index(whole).others([key]) for key in keys]


def test_recipe_prices_are_the_same(whole, tmp_path):
    before = links_of(whole)
    read = on_disk(whole, tmp_path, links=before)
    links = campaign_recipes.current(read)
    assert campaign_recipes.load_or_build(read, None) is links
    for one, other in zip(before.needs, links.needs, strict=True):
        assert (other.ingredient, other.unit, other.recipes, other.stores, other.aside, other.prices) == (
            one.ingredient, one.unit, one.recipes, one.stores, one.aside, one.prices)
    assert dict(links.products) == before.products and dict(links.foods_at) == before.foods_at
    assert links.lowest(0, 600, read.universe.products) == before.lowest(0, 600, whole.universe.products)
    assert campaign_recipes.campaign_positions(read) == campaign_recipes.campaign_positions(whole)


def test_a_person_gets_the_same_plan(whole, tmp_path):
    read = on_disk(whole, tmp_path)
    wanted = [ExtraNeed(query=q, quantity=n, unit=u, confirmed=True)
              for q, n, u in (("mjölk", 1500, "ml"), ("pasta penne", 400, "g"))]
    for shops in ([], ["ica"], ["willys"], ["ica", "willys"]):
        chosen = request(extras=wanted).model_copy(update={"allowed_store_ids": shops})
        plans = [run(p, chosen) for p in (whole, read)]
        assert plans[0].optimized_basket == plans[1].optimized_basket and plans[1].optimized_basket.total
        assert [p.data.model_copy(update={"pricing_timestamp": NOW}) for p in plans[:1]] == [
            p.data.model_copy(update={"pricing_timestamp": NOW}) for p in plans[1:]]
    missing = request(extras=[ExtraNeed(query="äggula", quantity=100, unit="g", confirmed=True)]).model_copy(
        update={"allowed_store_ids": ["ica"]})
    said = []
    for p in (whole, read):
        with pytest.raises(PolicyConflict) as error:
            run(p, missing)
        said.append((str(error.value), error.value.code))
    assert said[0] == said[1]


def test_only_what_can_be_bought_today_is_in_a_persons_pool(tmp_path):
    ordinary = product("Pasta Penne", 500, "g", 15, store="ica")
    offer = OfferMetadata(kind="campaign", description="9 kr", price=9, valid_from=NOW.date(), valid_to=NOW.date() + timedelta(days=2))
    campaign = product("Pasta Penne", 500, "g", 9, store="willys").model_copy(
        update={"price": None, "offers": [offer]})
    whole = prepared(ordinary, campaign, product("Mjölk", 1000, "ml", 12, store="ica"))
    rows = [ProductCandidate.from_product(p, 1) for p in whole.universe.products if p.name == "Pasta Penne"]
    object.__setattr__(whole, "economic_pool", whole.economic_pool.model_copy(
        update={"candidates_by_name": {"pasta": rows}, "matched_candidates_by_name": {"pasta": rows}}))
    read = on_disk(whole, tmp_path)
    for shop in ("ica", "willys", "finns inte"):
        assert read.campaign_only_products(shop) == whole.campaign_only_products(shop)
    for day in (NOW, NOW + timedelta(days=1), NOW + timedelta(days=9)):
        for shops in ((), ("ica",)):
            views = [p.request_view(now=day, allowed_context_ids=shops) for p in (whole, read)]
            assert views[0].usable_context_ids == views[1].usable_context_ids
            assert views[0].cache_identity == views[1].cache_identity
            assert views[0].economic_pool.ingredients == views[1].economic_pool.ingredients
            for kind in price_list_on_disk.POOLS:
                pools = [getattr(view.economic_pool, kind) for view in views]
                assert dict(pools[1]) == pools[0] and ("pasta" in pools[1]) == ("pasta" in pools[0])
                assert views[1].positions(kind, "pasta") == views[0].positions(kind, "pasta")
                assert pools[1].get("finns inte") is None and bool(pools[1]) == bool(pools[0])
    assert read.request_view(now=NOW).economic_pool.candidates_by_name["pasta"][0].store_id in {"ica", "willys"}


def test_a_plans_own_notes_do_not_reach_the_next_plan(whole, tmp_path):
    read = on_disk(whole, tmp_path)
    first, second = ProductPlanningTrace(read), ProductPlanningTrace(whole)
    assert (first.products, first.omitted_products) == (second.products, second.omitted_products)
    for row in first.products.values():
        row["selected"] = "changed"
    assert ProductPlanningTrace(read).products == second.products
    planner = PersonalPlanner(request(), Settings(price_provider="mock"), read, state(), now=NOW)
    planner.by_identity.setdefault(("ica", "lent"), 3)
    assert planner.by_identity["ica", "lent"] == 3 and ("ica", "lent") not in read.position_of
    key, position = next(iter(whole.position_of.items()))
    assert planner.by_identity.setdefault(key, 99) == planner.by_identity.get(key) == position


def test_receipts_teach_a_list_on_disk_too(whole, tmp_path, monkeypatch):
    day = date(2026, 9, 1)
    entry = {"name": "PASTA", "price": 9.0, "last_seen": day, "store": "Coop", "persistent": True,
             "forget_after": day + timedelta(days=3650), "temporary_until": day}
    monkeypatch.setattr(receipt_prices, "_state", lambda: {
        "version": 4, "prices": {}, "items": {receipt_prices.gtin_key(GTIN): {"coop": entry}}})
    chosen = request(extras=[ExtraNeed(query="pasta penne", quantity=400, unit="g", confirmed=True)]).model_copy(
        update={"allowed_store_ids": ["coop"]})
    bought = [run(p, chosen).optimized_basket for p in (whole, on_disk(whole, tmp_path))]
    assert bought[0] == bought[1] and bought[1].total == 9


def test_other_shops_products_are_not_read(whole, tmp_path, monkeypatch):
    read = on_disk(whole, tmp_path)
    products = read.universe.products
    seen, load = [], type(products).__getitem__
    monkeypatch.setattr(type(products), "__getitem__", lambda self, n: seen.append(n) or load(self, n))
    chosen = request(extras=[ExtraNeed(query="pasta penne", quantity=400, unit="g", confirmed=True)]).model_copy(
        update={"allowed_store_ids": ["willys"]})
    assert run(read, chosen).optimized_basket.total == 11
    assert seen and {products.shops[n] for n in seen} == {"willys"}


def test_the_decision_trace_still_says_which_shops_were_left_out(whole):
    planner = PersonalPlanner(request().model_copy(update={"allowed_store_ids": ["willys"]}),
                              Settings(price_provider="mock"), whole, state(), now=NOW)
    ica, willys = (next(n for n, p in enumerate(whole.universe.products) if p.name == "Pasta Penne" and p.store_id == shop)
                   for shop in ("ica", "willys"))
    assert planner._in_chosen_shops({ica, willys}) == [willys]
    planner._followed_positions = {ica}
    assert sorted(planner._in_chosen_shops({ica, willys})) == sorted([ica, willys])


def test_a_file_that_is_not_this_list_is_not_opened(whole, tmp_path, monkeypatch):
    assert price_list_on_disk.open_list(tmp_path / "list.tables", source_sha256=SOURCE) is None
    assert on_disk(whole, tmp_path) is not None
    path = tmp_path / "list.tables"
    assert price_list_on_disk.open_list(path, source_sha256="b" * 64) is None
    monkeypatch.setattr("app.services.disk_tables.code_fingerprint", lambda: "another version")
    assert price_list_on_disk.open_list(path, source_sha256=SOURCE) is None


def test_a_list_that_cannot_be_written_leaves_the_old_file(whole, tmp_path, monkeypatch):
    read = on_disk(whole, tmp_path)
    with pytest.raises(ValueError, match="on disk already"):
        on_disk(read, tmp_path)
    monkeypatch.setattr(price_list_on_disk, "_head", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        on_disk(whole, tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["list.tables"]
    assert price_list_on_disk.open_list(tmp_path / "list.tables", source_sha256=SOURCE) is not None


def test_freshness_is_judged_as_for_the_list_in_memory(whole, tmp_path):
    read = on_disk(whole, tmp_path)
    for day in (NOW, NOW + timedelta(days=3), datetime(2020, 1, 1, tzinfo=UTC)):
        assert read._context_partition(now=day, stale_age_hours=48) == whole._context_partition(now=day, stale_age_hours=48)
    assert read.oldest_base_observed_at == whole.oldest_base_observed_at


def test_the_areas_other_shops_are_still_named(whole, tmp_path):
    stores = tuple(s.model_copy(update={"coverage": "offers_only" if s.store_id == "ica" else "full_catalog"})
                   for s in whole.stores)
    object.__setattr__(whole, "stores", stores)
    missing = request(extras=[ExtraNeed(query="bröd", quantity=100, unit="g", confirmed=True)]).model_copy(
        update={"allowed_store_ids": ["ica"]})
    said = []
    for p in (whole, on_disk(whole, tmp_path)):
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


def test_a_changed_plan_can_run_in_a_warm_process_too(whole, monkeypatch):
    monkeypatch.setattr(plan.GLOBAL_PREPARED_PRICE_UNIVERSES, "get_for_request", lambda *_a: whole)
    seen = {}

    class Planner:
        def __init__(self, request, settings, prepared, state, **named):
            seen.update(list=prepared, **named)

        def create(self, **named):
            return {**seen, **named}

    monkeypatch.setattr("app.services.personal_planner.PersonalPlanner", Planner)
    name, payload = plan.warm_personal(request(), Settings(price_provider="mock"), whole, state(),
                                       plan_id="p", replace_slot="s")
    assert planner_processes._WARM_RUNNERS[name](payload) == {"list": whole, "plan_id": "p", "replace_slot": "s"}


def test_the_recipes_are_prepared_once_and_not_for_every_municipality(whole, tmp_path, monkeypatch):
    from app.services import meal_prepared_artifacts as artifacts

    monkeypatch.setenv("RECIPE_PREPARATION_CACHE_ROOT", str(tmp_path / "recipes"))
    monkeypatch.setattr(artifacts, "_ready_content", None)
    times = []

    def prepare(recipes):
        times.append(len(recipes))
        return {"method_signature": "m"}

    monkeypatch.setattr(artifacts, "prepare_content", prepare)
    read = on_disk(whole, tmp_path)
    (tmp_path / "recipes").mkdir(exist_ok=True)
    first = artifacts.prepare_current_sources(read, read.ahead.facts)
    assert times and times[0] == first["content_variants"] > 2_000
    before = len(times)  # The library itself may have asked once too.
    assert artifacts.prepare_current_sources(read, read.ahead.facts)["content_variants"] == times[0]
    assert len(times) == before
    monkeypatch.setenv("RECIPE_PREPARATION_CACHE_ROOT", str(tmp_path / "elsewhere"))
    (tmp_path / "elsewhere").mkdir(exist_ok=True)
    artifacts.prepare_current_sources(read, read.ahead.facts)
    assert len(times) == before + 1  # Another folder has none of it.


def test_suggestions_do_not_read_every_campaign_to_ask_for_the_pictures(whole, tmp_path, monkeypatch):
    from app.config import get_settings
    from app.services import campaign_images, campaign_recipes

    asked = []
    monkeypatch.setattr(campaign_images, "prepare", lambda universe_id, products: asked.append(products))
    read = on_disk(whole, tmp_path)
    read.ahead.let_go()
    campaign_recipes.prepare(read, get_settings())
    assert not len(read.universe.products._recent)  # No product was read.
    assert [p.product_id for p in asked[0]()] == [
        p.product_id for p in map(whole.universe.products.__getitem__, campaign_recipes.campaign_positions(whole))]


def test_the_map_of_every_shop_reads_no_products(tmp_path, monkeypatch):
    """It looked through every campaign of 34 municipalities: 30 seconds (2026-12-29)."""
    from datetime import timedelta

    from app.services import store_map

    from backend.tests.test_store_map import deal

    whole = prepared(product("Mjölk", 1000, "ml", 15, store="ica", offers=[deal(12, days=1)]),
                     product("Pasta Penne", 500, "g", 15, store="ica", offers=[deal(9, days=30)]),
                     product("Pasta Penne", 500, "g", 11, store="willys"))
    place = whole.position_of
    key = next(k for k in place if k[0] == "ica" and whole.universe.products[place[k]].name == "Pasta Penne")
    links = campaign_recipes.Links(whole.universe.universe_id, (campaign_recipes.Need(
        "pasta", "g", ((0, 0),), ("ica", "willys"), ((place[key], 500.0, (9.0,), 1),)),), {key: (0,)})
    read, today = on_disk(whole, tmp_path, links=links), store_map.today()
    contexts = [{"context_id": "ica"}, {"context_id": "willys"}]
    count = store_map._counted
    with monkeypatch.context() as patch:
        patch.setattr(store_map, "_counted", lambda *a: pytest.fail("looks through the campaigns"))
        shops = store_map.overview(read, contexts, store_map.MapChoices())
        assert [(s["store_id"], s["campaigns"], s["with_recipes"]) for s in shops] == [("ica", 2, 1), ("willys", 0, 0)]
        patch.setattr(store_map, "today", lambda: today + timedelta(days=2))
        assert store_map.overview(read, contexts, store_map.MapChoices())[0]["campaigns"] == 1  # The milk is over.
        assert not len(read.universe.products._recent)
    # A list nobody has been able to replace is counted once a day instead.
    asked = []
    monkeypatch.setattr(store_map, "_counted", lambda *a: asked.append(a[2]) or count(*a))
    monkeypatch.setattr(store_map, "today", lambda: today + timedelta(days=5))
    for _ in range(3):
        assert store_map.overview(read, contexts, store_map.MapChoices())[0]["campaigns"] == 1
    assert asked == [today + timedelta(days=5)]


def test_a_lists_campaigns_are_let_go_when_nobody_asks(whole, tmp_path):
    from app.services import campaign_recipes, store_map

    read, date = on_disk(whole, tmp_path), store_map.today()
    links = campaign_recipes.current(read)
    rows = store_map._campaigns(read, links, date)
    assert store_map._campaigns(read, links, date) is rows
    campaign_recipes.forget(read)
    assert store_map._campaigns(read, links, date) == rows
    assert store_map._campaigns(read, links, date) is not rows
