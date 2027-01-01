import json
from datetime import UTC, datetime

import pytest

from grocery_data.app.connectors.hemkop.physical_offers import (
    PARSER,
    POLICY,
    URL,
    page_rows,
    parse,
    unreviewed,
)
from grocery_data.app.domain import RawBatch, RawFetch, SourceStore
from grocery_data.app.services.offer_rows import qualify_rows


def source():
    promotion = {'code': 'fixture-campaign', 'mainProductCode': 'fixture-product_ST',
        'productCodes': ['fixture-product_ST'], 'qualifyingCount': 1, 'realMixAndMatch': False,
        'promotionType': 'MixMatchPricePromotion', 'campaignType': 'GENERAL', 'price': 20,
        'startDate': '28/09-2026', 'endDate': '04/10-2026', 'weightVolume': '500g',
        'validUntil': int(datetime(2026,10,4,21,59,59,tzinfo=UTC).timestamp()*1000)}
    row = {'name': 'Fixture pasta', 'manufacturer': 'Fixture', 'displayVolume': '500g',
        'priceUnit': 'kr/st', 'potentialPromotions': [promotion]}
    payload = {'results': [row], 'pagination': {'currentPage': 0, 'pageSize': 30,
        'numberOfPages': 1, 'totalNumberOfResults': 1}}
    document = RawFetch(chain='hemkop', store_external_id='fixture-store', method='GET',
        kind='physical_offers', url=URL, query={'q':'fixture-store','size':'30','page':'0'},
        page_number=0, http_status=200, content_type='application/json',
        fetched_at=datetime(2026,9,28,9,tzinfo=UTC), connector_version='hemkop-v1',
        payload=json.dumps(payload).encode())
    store = SourceStore(chain='hemkop', external_id='fixture-store', name='Fixture',
        city='Dalby', address='Fixture 1', postal_code='24750', coverage='offers_only', raw_reference='fixture-register',
        price_context_type='physical_store', source_fields={'offer_policy': POLICY,
            'official_store_url':'https://www.hemkop.se/butik/fixture-store'})
    return document, store


def test_singleton_physical_campaign_preserves_channel_package_dates_and_observation():
    doc, store = source()
    parsed = parse(RawBatch(chain='hemkop', documents=(doc,)), ['fixture-source'], store)
    approved, evidence = qualify_rows(parsed, store=store, observed_at=doc.fetched_at)
    assert not evidence['shared_blockers'] and len(approved.products) == 1
    p = approved.products[0]
    assert p.gtin is None and p.sale_price is None and p.regular_price is None
    assert p.source_fields['source_variant_id'] == 'fixture-product_ST'
    assert p.package_quantity == 500 and p.offers[0].price == 20
    assert p.offers[0].source_payload['campaign_evidence']['observed_current_at'] == doc.fetched_at.isoformat().replace('+00:00','Z')


@pytest.mark.parametrize('change', [{'query':{'q':'wrong','size':'30'}}, {'store_external_id':'wrong'},
    {'url':'https://www.hemkop.se/search/campaigns/online'}, {'http_status':403}, {'chain':'willys'}])
def test_wrong_store_or_source_is_a_shared_failure(change):
    doc, store = source()
    with pytest.raises(ValueError): page_rows(doc.model_copy(update=change), store.external_id)


@pytest.mark.parametrize('change', [{'mainProductCode':None}, {'productCodes':['one','one']},
    {'realMixAndMatch':True}, {'qualifyingCount':2}, {'campaignType':'PERSONAL_SEGMENTED'},
    {'conditionLabel':'Handla andra varor för 200 kr'}, {'redeemLimitLabel':'Max 2 köp'},
    {'weightVolume':'600g'}])
def test_unproven_variants_and_unsupported_conditions_stay_quarantined(change):
    doc, store = source(); payload = doc.json_payload()
    payload['results'][0]['potentialPromotions'][0].update(change)
    parsed = parse(RawBatch(chain='hemkop', documents=(doc.model_copy(update={'payload':json.dumps(payload).encode()}),)), ['fixture'], store)
    assert not parsed.products and len(parsed.failures) == 1
    assert parsed.failures[0].parser_version == PARSER


@pytest.mark.parametrize('where', ['row', 'promotion'])
def test_an_unreviewed_field_holds_back_only_its_own_offer(where):
    """Owner decision 2026-12-22; it used to stop every campaign in the shop."""
    doc, store = source()
    payload = doc.json_payload()
    other = json.loads(json.dumps(payload['results'][0]))
    other['potentialPromotions'][0].update(code='other', mainProductCode='other_ST', productCodes=['other_ST'])
    payload['results'].append(other)
    payload['pagination']['totalNumberOfResults'] = 2
    first = payload['results'][0]
    (first if where == 'row' else first['potentialPromotions'][0])['newPurchaseRestriction'] = 'unknown'
    doc = doc.model_copy(update={'payload': json.dumps(payload).encode()})
    parsed = parse(RawBatch(chain='hemkop', documents=(doc,)), ['fixture'], store)
    approved, evidence = qualify_rows(parsed, store=store, observed_at=doc.fetched_at)
    assert [p.external_product_id for p in approved.products] == ['other:other_ST'] and not evidence['shared_blockers']
    assert unreviewed(first) == [{'field': where + '.newPurchaseRestriction', 'value': 'unknown'}]
    assert not unreviewed(other)



def test_actual_saved_dalby_edition_is_replayed_without_image_identity_or_ordinary_price():
    import gzip
    from pathlib import Path
    fixture = json.loads(gzip.decompress((Path(__file__).parent/'fixtures/hemkop-physical-20260928.json.gz').read_bytes()))
    raw = RawBatch.model_validate(fixture['batch']); store = SourceStore.model_validate(fixture['store'])
    parsed = parse(raw, [f'real-page-{i}' for i in range(len(raw.documents))], store)
    # 48 until 2027-01-01, when "gäller ej ekologiskt", prices per kilo and rows without productCodes were read.
    assert len(parsed.products) == 73 and not parsed.failures
    assert sum(p.source_fields['purchase_terms']['variant_selection']=='resolved' for p in parsed.products)==32
    for product in parsed.products:
        assert product.gtin is None and product.regular_price is None and product.sale_price is None
        p = product.offers[0].source_payload['hemkop_physical_campaign']
        terms = product.source_fields['purchase_terms']
        codes = p.get('productCodes') or [p['mainProductCode']]
        if terms['variant_selection']=='resolved':
            assert codes == [product.source_fields['source_variant_id']]
        else:
            assert tuple(codes) == tuple(terms['eligible_variant_ids'])
            assert product.source_fields['source_variant_id'] is None and product.package_quantity is None
        assert product.fetched_at in {d.fetched_at for d in raw.documents}


def test_synthetic_new_edition_with_reused_campaign_id_needs_new_approval():
    doc, store = source()
    def qualify(document):
        parsed = parse(RawBatch(chain='hemkop', documents=(document,)), ['fixture-source'], store)
        return qualify_rows(parsed, store=store, observed_at=document.fetched_at)
    old, old_evidence = qualify(doc)
    payload = doc.json_payload()
    promo = payload['results'][0]['potentialPromotions'][0]
    promo.update(price=25,startDate='05/10-2026',endDate='11/10-2026',
        validUntil=int(datetime(2026,10,11,21,59,59,tzinfo=UTC).timestamp()*1000))
    changed = doc.model_copy(update={'payload':json.dumps(payload).encode(),
        'fetched_at':datetime(2026,10,5,9,tzinfo=UTC)})
    new, new_evidence = qualify(changed)
    assert old_evidence['accepted_ids'] == new_evidence['accepted_ids']
    assert old_evidence['evidence_sha256'] != new_evidence['evidence_sha256']
    assert old.products[0].source_fields['source_sha256'] != new.products[0].source_fields['source_sha256']
    assert old.products[0].offers[0].price == 20 and new.products[0].offers[0].price == 25
    assert new.products[0].fetched_at == changed.fetched_at


def _dated(start, end, until):
    doc, store = source()
    payload = json.loads(doc.payload)
    payload['results'][0]['potentialPromotions'][0].update(startDate=start, endDate=end,
        validUntil=int(datetime(*until, 22, 59, 59, tzinfo=UTC).timestamp() * 1000))
    doc = doc.model_copy(update={'payload': json.dumps(payload).encode()})
    return parse(RawBatch(chain='hemkop', documents=(doc,)), ['fixture-source'], store)


@pytest.mark.parametrize('start,end,until,days', [
    ('21/12-2026', '27/12-2027', (2026, 12, 27), ('2026-12-21', '2026-12-27')),  # As sent 2026-12-26.
    ('25/12-2026', '31/12-2027', (2026, 12, 31), ('2026-12-25', '2026-12-31')),
    ('28/12-2027', '03/01-2027', (2027, 1, 3), ('2026-12-28', '2027-01-03')),
    ('28/12-2027', '31/12-2027', (2026, 12, 31), ('2026-12-28', '2026-12-31')),
    ('28/12-2026', '03/01-2027', (2027, 1, 3), ('2026-12-28', '2027-01-03'))])
def test_the_year_of_the_new_year_week_is_read_as_the_calendar_year(start, end, until, days):
    offer = _dated(start, end, until).products[0].offers[0]
    assert (offer.valid_from.isoformat(), offer.valid_to.isoformat()) == days


@pytest.mark.parametrize('start,end,until', [
    ('21/12-2026', '27/12-2027', (2026, 12, 28)),  # The row's own end time says another day.
    ('14/12-2026', '20/12-2027', (2026, 12, 20)),  # Not the week of New Year.
    ('21/12-2026', '26/12-2027', (2026, 12, 26)),
    ('05/10-2027', '11/10-2026', (2026, 10, 11))])
def test_other_date_conflicts_are_still_refused(start, end, until):
    parsed = _dated(start, end, until)
    assert not parsed.products and 'campaign_price_or_dates_conflict' in parsed.failures[0].error_message


def _real_rows():
    """Rows as Hemköp sent them 2026-12-27 to 2027-01-01; most were held back until then."""
    import gzip
    from pathlib import Path
    saved = json.loads(gzip.decompress((Path(__file__).parent/'fixtures/hemkop-physical-rows-20270101.json.gz').read_bytes()))
    return saved['rows']


def _approved(rows):
    doc, store = source()
    payload = {'results': rows, 'pagination': {'currentPage': 0, 'pageSize': 100,
        'numberOfPages': 1, 'totalNumberOfResults': len(rows)}}
    doc = doc.model_copy(update={'payload': json.dumps(payload).encode(), 'query': {**doc.query, 'size': '100'},
        'fetched_at': datetime(2026, 12, 30, 9, tzinfo=UTC)})
    return qualify_rows(parse(RawBatch(chain='hemkop', documents=(doc,)), ['fixture'], store), store=store, observed_at=doc.fetched_at)


def test_every_campaign_of_the_week_is_read_with_its_own_conditions():
    rows = _real_rows()
    approved, evidence = _approved(rows)
    assert len(approved.products) == len(rows) == 31 and not approved.failures and not evidence['shared_blockers']
    found = {(p.name, p.package_text): p for p in approved.products}

    def terms(name, size):
        product = found[name, size]
        return product, product.offers[0], product.source_fields['purchase_terms']

    # A price per kilo for a piece of about 900 g, for members.
    product, offer, t = terms('Svensk fläskytterfilé', 'ca 900g')
    assert (str(offer.price), product.sale_unit, offer.source_payload['price_basis_unit'], offer.member_only) == ('59.95', 'kg', 'kg', True)
    assert (t['purchase_form'], t['approximate_package_g'], t['variant_selection']) == ('variable_package', 900, 'resolved')
    assert product.package_quantity is None and float(product.average_weight_kg) == .9
    _, _, t = terms('Svensk oxfilé', 'ca 1-2,1kg')
    assert (t['minimum_package_g'], t['maximum_package_g'], t['quantity_basis']) == (1000, 2100, 'source_interval')
    # Weighed in the shop: no package is stated.
    for name, size in [('Gruyère', None), ('Prosciutto Crudo', 'ca: 100g'), ('Clementiner', 'ca: 115g')]:
        product, _, t = terms(name, size)
        assert (t['purchase_form'], t['variant_selection'], product.sale_unit) == ('loose_weight', 'resolved', 'kg')
    # Four kinds of apple at one price per kilo are still apples; two cuts of meat are two foods.
    assert terms('Svenska äpplen', 'ca: 160g')[2]['uniform_weight_rate'] is True
    assert 'uniform_weight_rate' not in terms('Sirloin steak, Top blade', 'ca 265-300g')[2]
    # By the piece, never by the shop's usual weight of one.
    for name, size in [('Mango', 'ca333g'), ('Ekologisk basilika', 'ca192g')]:
        product, _, t = terms(name, size)
        assert (t['purchase_form'], product.package_quantity, product.package_unit) == ('piece', 1, 'st')
    # 450/200g is 200 g of shrimps in 250 g of liquid, as the comparison price shows.
    for name, size, grams in [('Handskalade räkor', '450/200g', 200), ('Burrata', '275/100g', 100), ('Vitlöksbaguette 2-pack', '2x175g', 350)]:
        assert terms(name, size)[0].package_quantity == grams
    # What the campaign does not cover, and how many times it may be used, are kept.
    product, offer, t = terms('Svenskt smör', '500g')
    assert (product.package_quantity, offer.max_quantity, t['limit_scope'], t['exclusions']) == (500, 2, 'household_campaign', ['ekologiskt, extrasaltat'])
    assert terms('Kaffe', '450g')[2]['variant_selection'] == 'required'
    # The price is certain but not exactly which variant or package: shown, never planned with.
    for name, size in [('Rostbröd', '1kg'), ('Tortilla Original 8-pack', '200-320g'), ('Kokt hummer', '380g'),
                       ('Grillade kycklingklubbor 2-pack', 'råvikt ca 560g'), ('Potatisgratäng', '700-800g'), ('Läsk', '1,5l')]:
        product, _, t = terms(name, size)
        assert t['variant_selection'] == 'required' and product.package_quantity is None and product.source_fields['source_variant_id'] is None


@pytest.mark.parametrize('name,change,reason', [
    ('Svensk fläskytterfilé', {'cartLabel': '69,95 kr/kg'}, 'weight_price_conflict'),
    ('Svensk fläskytterfilé', {'comparePrice': None}, 'weight_price_conflict'),
    ('Svensk fläskytterfilé', {'redeemLimit': 2, 'promotionRedeemLimit': 2, 'redeemLimitLabel': 'Max 2 köp'}, 'weight_price_conflict'),
    ('Svensk fläskytterfilé', {'threshold': 200}, 'purchase_conditions'),
    ('Svenskt smör', {'description': 'gäller vid köp av bröd'}, 'additional_purchase'),
    ('Svenskt smör', {'description': 'gäller endast fredag'}, 'additional_purchase'),
    ('Svenskt smör', {'description': 'gäller t.o.m. lördag'}, 'additional_purchase'),
    ('Svenskt smör', {'description': 'gäller 2/1'}, 'additional_purchase'),
    ('Svenskt smör', {'description': 'max 2 per hushåll'}, 'additional_purchase'),
    ('Svenskt smör', {'description': 'gäller'}, 'additional_purchase')])
def test_conditions_that_are_not_understood_are_still_held_back(name, change, reason):
    row = next(r for r in _real_rows() if r['name'] == name)
    row['potentialPromotions'][0].update(change)
    approved, _ = _approved([row])
    assert not approved.products and reason in approved.failures[0].error_message


@pytest.mark.parametrize('name,change', [
    ('Torkad mango', {'comparePrice': '170,00/kg'}),  # Not this price for this package.
    ('Torkad mango', {'weightVolume': None, 'comparePrice': '140,00/kg +pant'}),
    ('Torkad mango', {'description': 'flera sorter'}),
    ('Burrata', {'comparePrice': '80,00/kg'})])
def test_a_product_that_the_campaign_does_not_prove_stays_an_open_choice(name, change):
    row = next(r for r in _real_rows() if r['name'] == name)
    row['potentialPromotions'][0].update(change)
    product, = _approved([row])[0].products
    assert product.source_fields['purchase_terms']['variant_selection'] == 'required' and product.package_quantity is None
