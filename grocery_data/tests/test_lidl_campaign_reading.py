"""Lidl's own national list on 1 January 2027: 45 reduced foods were held back, and what they now say."""
import copy
import gzip
import json
from datetime import datetime
from pathlib import Path

import pytest

from grocery_data.app.connectors.lidl import municipal_offers
from grocery_data.app.domain import PromotionType, RawBatch, RawFetch, SourceStore
from grocery_data.app.domain.purchase_terms import PurchaseTerms
from grocery_data.app.services.offer_rows import row_blockers

SAVED = json.loads(gzip.decompress((Path(__file__).parent / 'fixtures/lidl-campaign-rows-20270101.json.gz').read_bytes()))
STORE = SourceStore(chain='lidl', external_id='0104', name='Lidl', address='Gatan 1', city='Stockholm', coverage='offers_only',
                    raw_reference='r', source_fields={'official_store_url': 'https://www.lidl.se/s/sv-SE/butiker/'})
TITLES = {str(i['gridbox']['data']['productId']): i['gridbox']['data']['fullTitle'] for i in SAVED['items']}


def fetched(kind, payload):
    return RawFetch(chain='lidl', kind=kind, method='GET', url='https://www.lidl.se/q/api/search', http_status=200,
                    payload=json.dumps(payload).encode(), connector_version='test', fetched_at=datetime.fromisoformat(SAVED['observed']))


def read(monkeypatch, change=None, decisions=None):
    """Every food row, through the connector, with what the leaflet's captions said about them."""
    items = copy.deepcopy(SAVED['items'])
    for item in items:
        if change and item['gridbox']['data']['fullTitle'] == change[0]:
            change[1](item['gridbox']['data'])
    metadata = {'publication_id': 'week', 'pdf_url': 'u', 'pdf_sha256': 's', 'products': [],
                'offer_start': SAVED['start'], 'offer_end': SAVED['end']}
    monkeypatch.setattr(municipal_offers, 'national_metadata', lambda *_: metadata)
    monkeypatch.setattr(municipal_offers, 'qualify', lambda *_: ([], SAVED['decisions'] if decisions is None else decisions))
    page = fetched('offer_page', {'type': 'search', 'resultType': 'search', 'numFound': len(items), 'offset': 0,
                                  'fetchsize': len(items), 'items': items})
    connector = municipal_offers.MunicipalLidlOfferConnector(
        store=STORE, registry={'sitemap': fetched('sitemap', {})}, catalog=RawBatch(chain='lidl', documents=(page,)),
        publication=fetched('national_publication', {'flyer': {'id': 'week', 'pdfUrl': 'u', 'flyerUrlAbsolute': 'u'}}), pdf=b'')
    parsed = connector.parse_catalog(connector.catalog, ['r'], connector.store)
    return {TITLES[p.external_product_id]: p for p in parsed.products}


def terms(product):
    assert not row_blockers(product)
    return PurchaseTerms.model_validate(product.source_fields['purchase_terms'])


@pytest.fixture
def foods(monkeypatch):
    return read(monkeypatch)


def test_every_food_with_a_stated_price_is_read(foods):
    held = {t for t in TITLES.values() if t not in foods}
    assert {t for t in held if 'WORLD' not in t and not t.startswith('Kattmat')} == {
        # Plants and bouquets.
        'Blommande växter i silverkeramik', 'Bukett nyårsdröm', 'Gröna växter', 'Tulpaner i kruka', 'Gott nytt årbukett', 'Nyårsbukett',
        # Food for animals.
        'Hundsnacks av nötkött', 'Tuggpinnar för hundar', 'Hundgodis för träning',
        # The price needs a coupon that the person activates first.
        "VITA D'OR Rapsolja", 'Oxfilé',
        # "Ca" before the price per kilo.
        'Müslibar'}


def test_a_caption_that_proves_too_little_does_not_hide_lidls_own_price(foods):
    for title, price in {'Västerbottensost®': '79.9', 'Morötter': '8.9', 'Vitlök': '14.9', 'CHEF SELECT Potatisgratäng': '16.9'}.items():
        assert str(foods[title].offers[0].price) == price
        assert terms(foods[title]).usage == 'exact'


@pytest.mark.parametrize(('said', 'reason'), [
    ('Västerbottensost® 400 g Jfr 177,56 kr/kg', 'page_period_outside_publication'),
    ('Västerbottensost® 450 g Jfr 199,56 kr/kg', 'page_period_outside_publication'),
    ('Västerbottensost® 450 g Max 3 förp./ kupong', 'page_critical_condition_requires_review'),
    ('Västerbottensost® 450 g Gäller endast lördag', 'unclassified_caption_condition_or_variant'),
    ('Västerbottensost® 450 g', 'document_structured_price_conflict'),
    ('Västerbottensost® 450 g', 'document_member_context_conflict'),
    ('Västerbottensost® 450 g', 'local_critical_condition_requires_review'),
])
def test_a_leaflet_that_says_something_else_holds_the_price_back(monkeypatch, said, reason):
    identity = next(k for k, v in TITLES.items() if v == 'Västerbottensost®')
    assert 'Västerbottensost®' in read(monkeypatch, decisions=[])
    assert 'Västerbottensost®' not in read(monkeypatch, decisions=[
        {'product_id': identity, 'caption': said, 'reason': reason, 'status': 'review'}])


def test_food_sold_by_weight_or_by_the_piece(foods):
    loose = foods['Honungspomelo']
    assert (loose.sale_unit, loose.package_quantity, terms(loose).purchase_form, terms(loose).usage) == ('kg', None, 'loose_weight', 'estimated')
    minced = foods['GUDRUNS Nötfärs']
    assert (terms(minced).purchase_form, terms(minced).approximate_package_g, minced.offers[0].max_quantity) == ('variable_package', 1800, 2)
    assert terms(foods['Granatäpple']).purchase_form == 'piece'
    assert (foods['Avokado'].package_quantity, foods['Avokado'].package_unit) == (3, 'st')
    assert (foods['MATRIKET Crème fraice'].package_quantity, foods['MATRIKET Crème fraice'].package_unit) == (500, 'ml')


def test_a_limit_in_kilos_is_kept_as_kilos(foods):
    sweets = foods['Lösviktgodis']
    assert terms(sweets).maximum_purchase_g == 3000 and sweets.offers[0].max_quantity is None


def test_two_for_one_price(foods):
    oats, bread = foods['OATLY Ikaffe'], foods['MATRIKET Tunnbröd']
    for product in (oats, bread):
        assert (product.offers[0].type, product.offers[0].quantity, terms(product).complete_group_size) == (PromotionType.MULTIBUY, 2, 2)
    assert bread.offers[0].member_only and not oats.offers[0].member_only


def test_a_choice_between_kinds_is_shown_and_never_planned_with(foods):
    for title in ('CLOETTA Godis', 'Gröna oliver i marinad', 'TRATTORIA ALFREDO Minipizza'):
        assert terms(foods[title]).usage == 'variant_selection_required'


def test_a_deposit_is_never_assumed_away(foods):
    for title, status in {'FREEWAY Läsk': 'unknown', 'Mineralvatten': 'unknown', 'Alkoholfri cider': 'not_stated', 'GOD MORGON Äppeljuice': 'not_stated'}.items():
        assert terms(foods[title]).deposit_status == status and terms(foods[title]).usage == 'blocked'
    # Milk, ice cream and sauces are not sold in containers with a deposit.
    for title in ('MATRIKET Mellanmjölk med längre hållbarhet', 'Bearnaisesås'):
        assert terms(foods[title]).usage == 'exact'


@pytest.mark.parametrize('change', [
    lambda r: r['regionsPrices']['1']['currentPrice'].update(price=89),
    lambda r: r['regionsPrices']['1']['currentPrice']['packaging'].update(text='400 g'),
    lambda r: r['regionsPrices']['1']['currentPrice'].update(priceLegendName='**', priceLegendText='Gäller endast i en annan butik'),
    lambda r: r.update(fullTitle='En annan ost'),
    lambda r: r['keyfacts'].update(description='Aktivera personlig kupong'),
    lambda r: r['keyfacts'].update(description='Max 3 förp./kupong'),
    lambda r: r['keyfacts'].update(description='Max 1 förp./hushåll Max 3 förp./hushåll'),
    lambda r: r.update(storeEndDate=1767225599),
])
def test_a_price_that_does_not_add_up_or_has_a_condition_stays_back(monkeypatch, change):
    assert 'Västerbottensost®' not in read(monkeypatch, ('Västerbottensost®', change), decisions=[])
