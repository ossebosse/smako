"""Reviewed links survive a new collection only through the retailer article id.

Product ids change with every snapshot. An article id from the product's own
provenance, or from facts bound to that exact product and snapshot, is the
global identity; name, brand and package must still match the reviewed row.
"""
from types import SimpleNamespace

import pytest
from app.services.intake_product_links import compatible, entries, search_positions

CASES = [(key, row, evidence) for key, row in entries().items() if row["kind"] != "definition_only"
         for evidence in row["evidence"] if evidence.get("retailer_product_id")]


def test_registry_carries_article_ids_for_snapshot_bound_evidence():
    assert len(CASES) >= 200
    assert all(e["retailer_product_id_evidence"]["basis"] == "reviewed_product_facts_same_product_and_snapshot"
               for _, _, e in CASES)


def new_collection(evidence, *, article_in_provenance=None):
    provenance = SimpleNamespace(source_snapshot_id="new-snapshot", retailer_product_id=article_in_provenance)
    return SimpleNamespace(gtin=None, name=evidence["name"], brand=evidence.get("brand"), product_id="new-product-id",
                           store_id=evidence["store_id"], source_provenance=provenance,
                           package_quantity=evidence["package_quantity"], package_unit=evidence["package_unit"],
                           usable_quantity=evidence["package_quantity"], usable_unit=evidence["package_unit"],
                           quantity_confidence=evidence.get("quantity_confidence", "exact"),
                           category=evidence["category"], purchase_terms=None, sale_model="fixed_package")


def bound_fact(product, article):
    return SimpleNamespace(source_product_id=product.product_id, source_snapshot_id="new-snapshot",
                           retailer_product_id=article, ingredients=(), field_sources={}, conflicts=())


@pytest.fixture(params=CASES[:12], ids=lambda c: c[1]["name"])
def case(request):
    return request.param


def test_same_article_in_a_new_collection_is_the_reviewed_product(case):
    key, _, evidence = case
    product = new_collection(evidence)
    assert compatible(key, product, bound_fact(product, evidence["retailer_product_id"]))
    assert compatible(key, new_collection(evidence, article_in_provenance=evidence["retailer_product_id"]))


def test_no_article_unbound_fact_or_other_article_cannot_cross_a_snapshot(case):
    key, _, evidence = case
    product = new_collection(evidence)
    assert not compatible(key, product)
    unbound = bound_fact(product, evidence["retailer_product_id"])
    unbound.source_snapshot_id = "older-snapshot"
    assert not compatible(key, product, unbound)
    assert not compatible(key, product, bound_fact(product, "other-article"))


def test_same_article_with_changed_label_or_package_is_rejected(case):
    key, _, evidence = case
    product = new_collection(evidence)
    fact = bound_fact(product, evidence["retailer_product_id"])
    product.name += " färdigrätt"
    assert not compatible(key, product, fact)
    product.name = evidence["name"]
    product.package_quantity += 1
    product.usable_quantity += 1
    assert not compatible(key, product, fact)


def test_article_applies_in_every_store_of_the_same_chain_only(case):
    key, _, evidence = case
    product = new_collection(evidence)
    chain = evidence["store_id"].split(":")[1]
    product.store_id = f"context:{chain}:another-store"
    assert compatible(key, product, bound_fact(product, evidence["retailer_product_id"]))
    product.store_id = "context:other-chain:store"
    assert not compatible(key, product, bound_fact(product, evidence["retailer_product_id"]))


def test_retrieval_finds_the_article_through_bound_facts():
    _, row, evidence = CASES[0]
    product = new_collection(evidence)
    facts = {(product.store_id, product.product_id): bound_fact(product, evidence["retailer_product_id"])}
    prepared = SimpleNamespace(universe=SimpleNamespace(products=[product]),
                               product_search_cache=SimpleNamespace(get_or_compute=lambda _key, compute: compute()))
    assert search_positions(prepared, facts).get(row["name"]) == frozenset({0})
    assert search_positions(prepared).get(row["name"]) is None


def found_in(store_id, evidence, *, article=None):
    product = new_collection(evidence)
    product.store_id = store_id
    fact = bound_fact(product, article or evidence["retailer_product_id"])
    prepared = SimpleNamespace(universe=SimpleNamespace(products=[product]),
                               product_search_cache=SimpleNamespace(get_or_compute=lambda _key, compute: compute()))
    return product, fact, search_positions(prepared, {(product.store_id, product.product_id): fact})


@pytest.mark.parametrize("chain", ["willys", "hemkop", "citygross"])
def test_every_accepted_article_is_also_looked_up_in_the_other_axfood_chains(chain):
    """Oatly's oat cream was reviewed at Hemköp and sold at Willys, but Willys never got it."""
    accepted = 0
    for key, row, evidence in CASES:
        if evidence["store_id"].split(":")[1] not in {"willys", "hemkop", "citygross"}:
            continue
        product, fact, found = found_in(f"context:{chain}:another-store", evidence)
        if compatible(key, product, fact):
            accepted += 1
            assert found.get(row["name"]) == frozenset({0}), (row["name"], evidence["store_id"])
    assert accepted >= 100


def test_the_lookup_stays_inside_the_article_family():
    row, evidence = next((r, e) for _, r, e in CASES if r["name"] == "havregrädde" and "hemkop" in e["store_id"])
    assert found_in("context:willys:another-store", evidence)[2].get(row["name"])
    assert not found_in("context:coop:another-store", evidence)[2].get(row["name"])
    assert not found_in("context:willys:another-store", evidence, article="other-article")[2].get(row["name"])
