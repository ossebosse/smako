"""Four whole leaflets: the text, places and fonts of every page, and each price read from it.

The quotes were compared one by one with pictures of the pages on 1 January 2027 (two
editions of week 39 and two over New Year): product, price, number of packages and
whether it is a member price."""
import copy
import gzip
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from grocery_data.app.connectors.willys.flyer_text import caption_fields, flat, qualify_document
from grocery_data.app.domain.purchase_terms import PurchaseTerms

EDITIONS = json.loads(gzip.decompress((Path(__file__).parent/'fixtures/willys-flyer-editions-20270101.json.gz').read_bytes()))
WINDOW = ('2026-12-26', '2027-01-03')


class Page:
    def __init__(self, value):
        self.value = value
        self.rect = SimpleNamespace(width=value['size'][0], height=value['size'][1])

    def get_text(self, mode=None):
        return {'blocks': copy.deepcopy(self.value['blocks'])} if mode else self.value['text']


def read(edition, pages=None):
    value = EDITIONS[edition]
    pages = pages or value['pages']
    return qualify_document([Page(p) for p in pages], {'pages': pages, 'pageTexts': value['viewer']})


@pytest.mark.parametrize('edition', EDITIONS)
def test_every_price_is_the_one_printed_for_that_product(edition):
    result = read(edition)
    keys = ('page', 'title', 'brand', 'price', 'price_basis_unit', 'required_packages', 'member_only', 'max_quantity', 'package_quantity', 'package_unit')
    assert [[ad[k] for k in keys] for ad in result['ads'] if ad['status'] == 'qualified'] == EDITIONS[edition]['quotes']
    assert [[ad['page'], ad['title'], ad['reason']] for ad in result['ads'] if ad['status'] != 'qualified'] == EDITIONS[edition]['unread']
    for ad in result['ads']:
        if ad['status'] != 'qualified':
            continue
        printed = re.search(r'Max (\d+) (?:köp|förp)/hushåll', flat(ad['text']))
        assert ad['max_quantity'] == (int(printed[1]) if printed else None), ad['title']
        terms = PurchaseTerms.model_validate(ad['purchase_terms'])
        # An open choice says so, and is never one exact product.
        assert ad['exact_checkout_supported'] is False or terms.variant_selection == 'resolved'
        if re.search('olika sorter', ad['text'], re.IGNORECASE) and len(ad['names']) == 1:
            assert terms.variant_selection == 'required', ad['title']


def test_only_flowers_and_prices_that_contradict_themselves_are_left_in_the_new_editions():
    for edition in ('hemma-v53', 'stor-v53'):
        left = {title: reason for _, title, reason in EDITIONS[edition]['unread'] if reason != 'duplicate_advertisement'}
        # One coffee box for 19:90 is not the printed 1:50 a capsule. Flowers have no comparison price.
        assert set(left) <= {'TULPANER 7-PACK', 'HELGBUKETT', 'HELGBUKETT BRUDORKIDÉ', 'KAFFEKAPSLAR 10-PACK'}


def test_two_prices_of_one_product_are_two_offers():
    ads = [a for a in read('stor-v53')['ads'] if a['title'] == 'SMÖR']
    assert [(a['price'], a['required_packages'], a['member_only'], a['max_quantity'], a['tier']) for a in ads] == [('39.9', 1, False, 2, 1), ('99', 3, True, 2, 3)]


def test_a_price_that_contradicts_the_printed_comparison_price_is_held_back():
    pages = copy.deepcopy(EDITIONS['stor-v53']['pages'])
    spans = [s for b in pages[2]['blocks'] for line in b['lines'] for s in line['spans'] if 'Price' in s['font'] and s['text'].strip() == '399']
    assert len(spans) == 1
    spans[0]['text'] = '389'
    found = {a['brand']: a['status'] for a in read('stor-v53', pages)['ads'] if a['page'] == 3 and a['title'] == 'FÄRSK OXFILÉ'}
    assert found == {'PREMIUM BUTCHER': 'quarantine', 'NATURES MEADOW': 'qualified'}


@pytest.mark.parametrize(('caption', 'wanted'), [
    ('BRAND • Ca 1,1-2 kg • Jämförpris 399:00 kr/kg', {'approximate_package_range_g': [1100.0, 2000.0], 'package_quantity': None}),
    ('BRAND • 225/125g • Jämförpris 96:00 kr/kg', {'package_quantity': 125.0, 'package_unit': 'g'}),
    ('BRAND • 12p/33cl • Jämförpris 9:32 kr/l +pant', {'package_quantity': 3960.0, 'package_unit': 'ml', 'deposit_status': 'unknown'}),
    ('BRAND • 4x125g • Jämförpris 57:80 kr/kg', {'package_quantity': 500.0, 'package_unit': 'g'}),
    ('SPANIEN • Klass 1 • Jämförpris 19:90 kr/kg • Max 3 kg/hushåll', {'maximum_purchase_g': 3000.0, 'max_quantity': None}),
    ('BRAND • 500g • Gäller ej lemonad • Jämförpris 20:00 kr/kg', {'exclusions': ['lemonad'], 'names': ['Test']}),
])
def test_what_a_caption_says(caption, wanted):
    ad = caption_fields({'title': 'TEST', 'text': 'TEST\n'+caption}, WINDOW)
    assert {k: list(v) if isinstance(v, tuple) else v for k, v in ((k, ad[k]) for k in wanted)} == wanted


def test_a_weight_limit_belongs_to_a_weighed_product():
    with pytest.raises(ValueError):
        PurchaseTerms(source_reference='x', purchase_form='fixed_package', maximum_purchase_g=3000)
