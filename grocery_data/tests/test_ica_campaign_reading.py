"""Real offers from ICA's shops on 1 January 2027 that were shown by no one, and what they now say."""
import gzip
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from grocery_data.app.connectors.ica.models import IcaSchemaError
from grocery_data.app.connectors.ica.parser import IcaParser, parse_package
from grocery_data.app.domain import Chain, SourceStore
from grocery_data.app.domain.purchase_terms import PurchaseTerms
from grocery_data.app.services.offer_rows import row_blockers

ROWS = json.loads(gzip.decompress((Path(__file__).parent/'fixtures/ica-campaign-rows-20270101.json.gz').read_bytes()))
STORE = SourceStore(chain=Chain.ICA, external_id='1', name='ICA', coverage='offers_only', raw_reference='r', source_fields={'store_id': '1'})


def read(name, package=None, mechanic=None, **changed):
    row = next(r for r in ROWS if r['details']['name'] == name and package in {None, r['details'].get('packageInformation')}
               and mechanic in {None, r['details']['mechanicInfo']})
    row = {**row, **changed, 'details': {**row['details'], **changed.get('details', {})}}
    product = IcaParser()._parse_offer(row, STORE, 'r', datetime.now(UTC))
    terms = product.source_fields.get('purchase_terms')
    return product, PurchaseTerms.model_validate(terms) if terms else None


def test_every_food_with_a_price_is_read():
    held = []
    for row in ROWS:
        try:
            product = IcaParser()._parse_offer(row, STORE, 'r', datetime.now(UTC))
        except IcaSchemaError:
            held.append(row)
            continue
        if row_blockers(product):
            held.append(row)
    assert ROWS and {(r['category'] or {}).get('articleGroupName') for r in held if r['parsedMechanics']['benefitType'] == 'FIXED'} <= {
        'Hem & fritid', 'Hälsa & skönhet'}
    # A discount in per cent, "3 for 2" on a range of prices and a gift state no price.
    assert {r['details']['mechanicInfo'] for r in held if (r['category'] or {}).get('articleGroupName') not in {'Hem & fritid', 'Hälsa & skönhet'}} <= {
        '50% rabatt', '75% rabatt', 'Köp 3 betala för 2', 'Gåva'}


def test_a_shrimp_size_is_not_a_date():
    product, terms = read('Räkor med skal', '500 g', '59 kr/st')
    assert (product.package_quantity, product.package_unit, terms.usage) == (500, 'g', 'exact')
    assert not row_blockers(product)
    for words in ('Gäller 2/1', 'Gäller 31/12-3/1', 'Gäller lördag'):
        with pytest.raises(IcaSchemaError, match='date'):
            read('Räkor med skal', '500 g', '59 kr/st', details={'customerInformation': words})


def test_kinds_of_one_fruit_are_sold_at_one_price_per_kilo():
    product, terms = read('Svenska äpplen')
    assert product.sale_unit == 'kg' and terms.purchase_form == 'loose_weight' and terms.uniform_weight_rate and terms.usage == 'estimated'
    # Two foods under one price are shown, but neither is planned with.
    product, terms = read('Svenska äpplen', details={'name': 'Äpplen, päron'})
    assert terms.usage == 'variant_selection_required' and not row_blockers(product)


def test_a_fruit_sold_by_the_piece_keeps_its_price_per_piece():
    product, terms = read('Kaki', '140-175 g')
    assert (product.package_quantity, product.package_unit, terms.purchase_form, terms.complete_group_size) == (1, 'st', 'piece', 2)
    assert not row_blockers(product)


def test_a_deposit_of_unknown_size_is_shown_and_never_planned_with():
    product, terms = read('Läsk mixers')
    assert not row_blockers(product)
    assert terms.deposit_status == 'unknown' and terms.price_is_clear and terms.usage == 'blocked'


@pytest.mark.parametrize(('details', 'form', 'usage'), [
    ({'packageInformation': '', 'customerInformation': ''}, 'unresolved', 'variant_selection_required'),
    ({'packageInformation': '', 'customerInformation': 'Från Delikatessen. Mild'}, 'loose_weight', 'estimated'),
    ({'packageInformation': '220 g', 'customerInformation': ''}, 'variable_package', 'estimated'),
    ({'packageInformation': '1-3 kg', 'customerInformation': ''}, 'variable_package', 'estimated'),
])
def test_a_price_per_kilo_says_how_the_food_is_sold_or_is_only_shown(details, form, usage):
    product, terms = read('Brie', details=details)
    assert (product.sale_unit, terms.purchase_form, terms.usage) == ('kg', form, usage)
    assert not row_blockers(product)


def test_a_limit_written_among_the_product_information_is_kept():
    product, _ = read('Aladdin, Paradis')
    assert product.offers[0].max_quantity == 1
    # A fat content is no limit.
    assert read('Aladdin, Paradis', details={'customerInformation': 'Max 15% fetthalt'})[0].offers[0].max_quantity is None
    _, terms = read('Svenska äpplen', details={'customerInformation': 'Max 3kg/hushåll'})
    assert terms.maximum_purchase_g == 3000
    with pytest.raises(IcaSchemaError, match='restriction'):
        read('Aladdin, Paradis', details={'customerInformation': 'Max 2 askar per hushåll'})


def test_an_item_without_a_valid_code_is_shown_but_is_no_exact_product():
    product, terms = read('Snoddas')
    assert product.gtin is None and terms.usage == 'variant_selection_required' and not row_blockers(product)


@pytest.mark.parametrize(('text', 'wanted'), [
    ('24-p', (24, 'st')), ('15p', (15, 'st')), ('500 Gra', (500, 'g')), ('130 gr', (130, 'g')), ('2x80 g', (160, 'g')),
    ('140-175 g', (None, None)), ('450/250 g', (None, None)), ('300', (None, None)), ('6 x 33 cl', (1980, 'ml'))])
def test_how_a_package_is_written(text, wanted):
    assert parse_package(text) == wanted
