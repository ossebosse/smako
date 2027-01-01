"""X:-tra's leaflet for 28 December 2026–3 January 2027: 15 of its 36 foods were read, and what the rest say."""
import copy
import gzip
import json
from pathlib import Path

import pytest

from grocery_data.app.connectors.coop import xtra_pdf
from grocery_data.app.domain.purchase_terms import PurchaseTerms
from grocery_data.app.services.offer_rows import qualify_rows
from grocery_data.tests.test_xtra_pdf_text import source

LEAFLET = json.loads(gzip.decompress((Path(__file__).parent / "fixtures/xtra-campaign-pages-20270101.json.gz").read_bytes()))


def read(monkeypatch, change=None):
    """{name: the accepted product}; ``change`` is (old text, new text) in the leaflet."""
    store, doc = source()
    pages = copy.deepcopy(LEAFLET["pages"])
    if change:
        spans = [s for p in pages for s in p["spans"] if change[0] in s["text"]]
        assert spans, change
        for span in spans:
            span["text"] = span["text"].replace(*change)
    monkeypatch.setattr(xtra_pdf, "read_layout", lambda _: ({**LEAFLET["metadata"], "title": f"Aktuella erbjudanden {store.name}"}, pages))
    rows, _ = xtra_pdf.parse_pdf(doc, store, "leaflet")
    accepted, _ = qualify_rows(rows, store=store, observed_at=doc.fetched_at)
    return {p.name: p for p in accepted.products}, {p.name for p in rows.products}


def terms(product):
    return PurchaseTerms.model_validate(product.source_fields["purchase_terms"])


def test_every_food_is_read(monkeypatch):
    foods, every = read(monkeypatch)
    assert every - set(foods) == {"Fårfäll Fanny", "Matlådor 3-pack", "Noppborttagare", "Ostbricka", "Smörgåsjärn", "Ugnsformar 3-pack"}
    assert len(foods) == 36


def test_the_big_prices_on_the_first_page_and_in_the_coupon_box(monkeypatch):
    foods, _ = read(monkeypatch)
    beef, cider = foods["Färsk entrecôte/biff med kappa"], foods["Alkoholfri cider"]
    assert (str(beef.offers[0].price), beef.sale_unit, terms(beef).approximate_package_g, beef.offers[0].max_quantity) == ("249", "kg", 950, 2)
    assert (str(cider.offers[0].price), cider.offers[0].quantity) == ("25", 2)


@pytest.mark.parametrize(("name", "form", "usage"), [
    ("Färsk fläskytterfilé", "variable_package", "estimated"),  # "Ca 1 kg", a price per kilo
    ("Päron Conference", "loose_weight", "estimated"),
    ("Ananas", "piece", "exact"),
    ("Avokado", "piece", "exact"),
    ("Klassikerost", "variable_package", "variant_selection_required"),  # "Ca 667-700 g", two cheeses
    ("Gratäng", "fixed_package", "variant_selection_required"),
    ("Burrata", "unresolved", "blocked"),  # 240 g with the brine; the cheese alone is not stated
    ("Läsk", "fixed_package", "blocked"),  # "Pant tillkommer"
    ("Citronjuice", "fixed_package", "blocked"),  # nothing about a deposit
    ("Bearnaisesås", "fixed_package", "exact"),
])
def test_what_an_advertisement_leaves_open_stays_open(monkeypatch, name, form, usage):
    product = read(monkeypatch)[0][name]
    assert (terms(product).purchase_form, terms(product).usage, terms(product).price_is_clear) == (form, usage, True)


def test_the_kinds_an_offer_does_not_cover_are_named(monkeypatch):
    foods, _ = read(monkeypatch)
    assert terms(foods["Gräddglass (ej laktosfri)"]).exclusions == ("laktosfri",)
    assert "Havredryck iKaffe (ej Ikaffe light och Ikaffe eko)" in foods


@pytest.mark.parametrize(("change", "name"), [
    (("Jfr-pris 65:22/liter", "Jfr-pris 45:22/liter"), "Bearnaisesås"),
    (("Jfr-pris 72:73-100:-/kg", "Jfr-pris 52:73-100:-/kg"), "Snacks"),
    (("Jfr-pris 52:94/kg", "Jfr-pris 32:94/kg"), "Avokado"),
    (("Ord. pris från 24:90/st", "Ord. pris från 14:90/st"), "Gratäng"),
    (("Gäller ej Ikaffe light och ", "Gäller endast lördag. "), "Havredryck iKaffe"),
    (("Gäller ej Ikaffe light och ", "Gäller endast medlemmar."), "Havredryck iKaffe"),
    (("Gäller ej Ikaffe light och ", "Aktivera kupong."), "Havredryck iKaffe"),
])
def test_an_advertisement_that_disagrees_with_itself_or_has_a_condition_stays_back(monkeypatch, change, name):
    foods, every = read(monkeypatch, change)
    assert name in every and name not in foods


def test_a_limit_in_packages_is_counted_in_whole_offers(monkeypatch):
    foods, _ = read(monkeypatch, ("Ord. pris 21:90/st.", "Ord. pris 21:90/st. Max 4 st/hushåll."))
    assert foods["Bearnaisesås"].offers[0].max_quantity == 2
    assert "Bearnaisesås" not in read(monkeypatch, ("Ord. pris 21:90/st.", "Ord. pris 21:90/st. Max 3 st/hushåll."))[0]
