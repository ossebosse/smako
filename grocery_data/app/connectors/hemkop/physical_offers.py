"""Store-query physical campaigns on the existing Hemköp transport and OWN contract.

The public storefront's offline beam calls /search/campaigns/offline with q equal
to its route store ID. No online session, default store, image identity or catalog
price is reused. Explicit productCodes bind either a resolved package or an open
campaign choice. Supported count, membership and cap facts use PurchaseTerms;
all unsupported conditions remain review evidence. A campaign whose price and
conditions are clear but whose exact variant or package is not stated is kept as an
open choice: it is shown, never planned with (`_what_is_sold`).
"""
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from grocery_data.app.connectors.hemkop.connector import HemkopConnector
from grocery_data.app.connectors.hemkop.models import validated_catalog_page
from grocery_data.app.connectors.willys.parser import parse_package_text
from grocery_data.app.domain import (
    Chain,
    CoverageLevel,
    ParseFailure,
    PriceContextType,
    ProductParseResult,
    RawBatch,
    SourceCollectionAudit,
    SourceOffer,
    SourceProduct,
)
from grocery_data.app.domain.purchase_terms import PurchaseTerms
from grocery_data.app.domain.unreviewed_fields import unknown

POLICY = 'hemkop-physical-singleton-offers-v1'
PARSER = 'hemkop-physical-offers-v2'
URL = 'https://www.hemkop.se/search/campaigns/offline'
ROW_FIELDS = frozenset({'showGoodPriceIcon', 'manufacturer', 'googleAnalyticsCategory',
    'displayVolume', 'online', 'priceNoUnit', 'originalImage', 'priceUnit',
    'offlinePromotionLowestHistoricalPrice', 'title', 'price', 'thumbnail',
    'lowestHistoricalPrice', 'energyDeclaration', 'inactivePotentialPromotions',
    'ranking', 'productBasketType', 'potentialPromotions', 'image',
    'promotionProductOrdinaryComparePrice', 'solrSearchScore',
    'promotionProductOrdinaryComparePriceUnit', 'labels', 'name'})
PROMOTION_FIELDS = frozenset(['promotionPercentage', 'promotionRedeemLimit', 'productCodes', 'code', 'threshold', 'price', 'endDate', 'startDate', 'promotionType', 'textLabelGenerated', 'weightVolume', 'sorting', 'redeemLimit', 'campaignType', 'textLabelManual', 'offerStatus', 'promotionTheme', 'savePrice', 'realMixAndMatch', 'mainProductCode', 'discountPrice', 'splashTitleText', 'timesUsed', 'qualifyingCount', 'cartLabel', 'validUntil', 'conditionLabel', 'rewardLabel', 'textLabel', 'brands', 'comparePrice', 'redeemLimitLabel', 'name', 'priority', 'description'])


def page_rows(document, store_id):
    if (document.chain != Chain.HEMKOP or document.method != 'GET'
            or document.http_status != 200 or document.kind != 'physical_offers'
            or document.url != URL or document.store_external_id != store_id
            or document.query.get('q') != store_id
            or document.query.get('type') is not None):
        raise ValueError('Hemkop physical campaign source/store/query mismatch')
    payload = document.json_payload()
    page = validated_catalog_page(payload, requested_page=document.page_number,
                                  requested_size=int(document.query['size']), require_product_identity=False,
                                  empty_list_terminal=True)
    for row in page.results:
        promotions = row.get('potentialPromotions')
        if not isinstance(promotions, list) or any(not isinstance(p, dict) for p in promotions):
            raise ValueError('Hemkop physical campaign promotion schema changed')
    return page


def unreviewed(row):
    """The row's fields that nobody has reviewed; such a row is held back, never the whole shop."""
    return [*unknown(row, ROW_FIELDS, 'row'),
            *(u for p in row['potentialPromotions'] for u in unknown(p, PROMOTION_FIELDS, 'promotion'))]


async def fetch(client, store):
    before = client._metrics_snapshot()
    documents = []
    total = None
    for index in range(20):
        document = await client._request('GET', '/search/campaigns/offline',
            kind='physical_offers', store_external_id=store.external_id,
            params={'q': store.external_id, 'page': index, 'size': 30, 'disableMimerSort': 'true'},
            page_number=index)
        documents.append(document)
        page = page_rows(document, store.external_id)
        if total is not None and total != page.total_results:
            raise ValueError('Hemkop campaign count changed during traversal')
        total = page.total_results
        if index + 1 >= page.number_of_pages:
            return RawBatch(chain=Chain.HEMKOP, documents=tuple(documents), transport=client._metrics_since(before))
    raise ValueError('Hemkop bounded campaign page budget exceeded')


NUMBER = r'\d+(?:[,.]\d+)?'
SIZE = re.compile(rf'(?:\d+\s*x\s*)?{NUMBER}\s*(?:g|kg|ml|cl|dl|l|st)')
DRAINED = re.compile(rf'{NUMBER}/({NUMBER}\s*(?:g|kg|ml|cl|dl|l))')  # 350/200g: 200 g without the liquid.
ABOUT = re.compile(rf'ca:?\s*({NUMBER})\s*(?:[-–]\s*({NUMBER})\s*)?(kg|g)')
RATE = re.compile(r'(\d[\d \u00a0]*(?:,\d+)?)\s*(?:kr)?/(kg|l|st)(\s*\+\s*pant)?')
# Words that tell which variants a campaign has, as opposed to what a purchase requires.
VARIANTS = re.compile(r'flera (?:sorter|färger|smaker|varianter)|av sorterna|valfri|gäller', re.IGNORECASE)
NOT_A_CONDITION = re.compile(r'fetthalt\s+max\s+\d+(?:[,.]\d+)?\s*%|\bstl\.?\s*\d+/\d+', re.IGNORECASE)
CONDITION = re.compile(
    r'pant|endast|vid köp|handla|kupong|aktiver|personlig|medlem|hushåll|samtidigt|\bkund|\bbutik|\blagret\b|\bkort(?:et)?\b'
    r'|\bmax(?:imalt|\.)?\s*(?:\d|ett?\b|två|tre\b|fyra|fem\b|per\b|antal)|\bper (?:köp|person)|\bkl\b|\bt\.?\s?o\.?\s?m\b|\bfr\.?\s?o\.?\s?m\b'
    r'|\b(?:[0-2]?\d|3[01])/(?:0?[1-9]|1[0-2])(?!\d)|måndag|tisdag|onsdag|torsdag|fredag|lördag|söndag|\bhelg(?:en|er|erna)?\b'
    # "gäller" followed by variants is no condition; by a number or nothing it is not understood.
    r'|gäller(?:\s+(?:ej|även|inte))?\s*(?:\d|[,.•]|$)', re.IGNORECASE)


def _number(text):
    return Decimal(re.sub(r'[ \u00a0]', '', text).replace(',', '.'))


def _weight_rate(row, p):
    """The campaign's price per kilo, when its three statements of it agree; ``None`` for a price per piece."""
    if row.get('priceUnit') != 'kr/kg' or p.get('promotionType') != 'SubtotalOrderPromotion':
        return None
    stated = {re.sub(r'\s*kr/', '/', str(p.get(k) or '')) for k in ('comparePrice', 'cartLabel', 'rewardLabel')}
    rates = {(_number(m[1]), m[2]) for text in stated if (m := RATE.fullmatch(text))}
    if (any(not RATE.fullmatch(text) for text in stated) or len(rates) != 1 or (rate := rates.pop())[1] != 'kg' or not rate[0]
            or (row.get('productBasketType') or {}).get('code') != 'VIKT'
            or not str(p.get('mainProductCode') or '').endswith('_KG')
            or p.get('price') is not None or p.get('qualifyingCount') is not None or p.get('productCodes')
            or p.get('realMixAndMatch') or p.get('redeemLimit') is not None):
        raise ValueError('weight_price_conflict')
    return rate[0]


def _confirmed(p, price, count, quantity, unit):
    """Whether the campaign's own comparison price is this price for this package."""
    stated = RATE.fullmatch(str(p.get('comparePrice') or ''))
    if not stated or {'kg': 'g', 'l': 'ml', 'st': 'st'}[stated[2]] != unit:
        return False
    rate = price / count / quantity * (1 if unit == 'st' else 1000)
    return abs(rate - _number(stated[1])) <= max(Decimal('0.01'), rate / 200)


def _what_is_sold(row, p, ids, count, price, weighed):
    """(one certain product?, its package, purchase terms) from what the campaign states.

    Hemköp leaves out productCodes for many foods. The campaign then still names its main
    product, so a campaign without any word about variants is that product, if the package it
    states also gives the comparison price it states. Otherwise it is an open choice.
    """
    size, stated = row.get('displayVolume'), p.get('weightVolume')
    description = p.get('description') or ''
    words = f"{row['name']} {description}"
    # A main product outside the listed ones shows only that the campaign has several.
    several = len(ids) > 1 or bool(ids) and p['mainProductCode'] not in ids or (not ids and bool(VARIANTS.search(description) or re.search(r',|/|\balt\b|\beller\b', row['name'])))
    if weighed:
        # Without a stated package the food is weighed in the shop.
        about = ABOUT.fullmatch(stated) if stated else None
        if stated and not about:
            raise ValueError('weight_package_not_proven')
        terms = {'purchase_form': 'variable_package' if about else 'loose_weight', 'quantity_basis': 'requirement'}
        if about:
            grams = [float(_number(n) * (1000 if about[3] == 'kg' else 1)) for n in about.groups()[:2] if n]
            terms = {**terms, **({'minimum_package_g': grams[0], 'maximum_package_g': grams[1], 'quantity_basis': 'source_interval'}
                                 if len(grams) == 2 else {'approximate_package_g': grams[0], 'quantity_basis': 'source_approximation'})}
        # Kinds of one food at one price per kilo ("av sorterna Aroma, Ingrid Marie") may be planned as that food.
        one_food = several and not re.search(r',|/|\balt\b|\beller\b', row['name']) and 'av sorterna' in words
        return not several, (None, None), {**terms, **({'uniform_weight_rate': True} if one_food else {})}
    package = None
    text = size.strip() if isinstance(size, str) else ''
    if not several:
        if pieces := re.fullmatch(r'(\d+)\s*(?:p|pack|-pack)', text):
            package = Decimal(pieces[1]), 'st'
        elif SIZE.fullmatch(text):
            package = parse_package_text(text)[:2]
        elif drained := DRAINED.fullmatch(text):
            package = parse_package_text(drained[1])[:2]
            package = package if _confirmed(p, price, count, *package) else None
        # Sold by the piece: the campaign itself states no package, at most the shop's usual weight.
        if stated is None and count == 1 and (not ids or not text or text.startswith('ca')):
            package = Decimal(1), 'st'
        elif package and not ids and (stated != size or not _confirmed(p, price, count, *package)):
            package = None
        if str(p.get('comparePrice') or '').endswith('pant'):
            package = None  # The deposit comes on top and its amount is not stated.
    if not package:
        return False, (None, None), {'purchase_form': 'fixed_package', 'quantity_basis': 'unknown'}
    return True, package, {'purchase_form': 'piece' if package == (1, 'st') else 'fixed_package', 'quantity_basis': 'source_exact'}


def parse(raw, references, store):
    products, failures, seen = [], [], set()
    for doc, reference in zip(raw.documents, references, strict=True):
        page = page_rows(doc, store.external_id)
        for index, row in enumerate(page.results):
            ref = f'{reference}#result={index}'
            try:
                if new := unreviewed(row):
                    raise ValueError('unreviewed_public_offer_field:' + ','.join(u['field'] for u in new))
                promotions = row['potentialPromotions']
                if len(promotions) != 1:
                    raise ValueError('multiple_or_missing_campaigns')
                p = promotions[0]
                if row.get('inactivePotentialPromotions'):
                    raise ValueError('inactive_personal_campaigns_require_review')
                identity = p.get('mainProductCode')
                ids = p.get('productCodes') or []
                if (not identity or not isinstance(identity, str) or not isinstance(ids, list)
                        or any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids)):
                    raise ValueError('explicit_campaign_variant_membership_missing')
                rate = _weight_rate(row, p)
                weighed = rate is not None
                count = 1 if weighed else p.get('qualifyingCount')
                mixing = p.get('realMixAndMatch')
                if (type(count) is not int or not 1 <= count <= 100
                        or not isinstance(mixing, bool) and not (weighed and mixing is None)
                        or (count == 1 and mixing)
                        or (count > 1 and len(ids) > 1 and not mixing)
                        or p.get('campaignType') not in {'GENERAL', 'LOYALTY'}
                        or not weighed and (p.get('promotionType') != 'MixMatchPricePromotion' or row.get('priceUnit') != 'kr/st')
                        or any(p.get(k) not in (None, '', 0) for k in ['promotionPercentage',
                            'threshold', 'discountPrice', 'textLabelManual', 'offerStatus'])):
                    raise ValueError('purchase_conditions_require_review')
                if ((p.get('conditionLabel') or '') != (f'{count} för' if count > 1 else '')
                        or any(p.get(k) not in (None, '', 'Klubbpris' if p['campaignType']=='LOYALTY' else '',
                                               'Välj och blanda' if count > 1 else '')
                               for k in ['textLabel', 'textLabelGenerated'])):
                    raise ValueError('purchase_label_requires_review')
                description = p.get('description') or ''
                if CONDITION.search(NOT_A_CONDITION.sub('', description)):
                    raise ValueError('additional_purchase_or_deposit_condition_requires_review')
                cap = p.get('redeemLimit')
                if cap is not None:
                    if (type(cap) is not int or cap < 1 or p.get('promotionRedeemLimit') != cap
                            or p.get('redeemLimitLabel') != f'Max {cap} köp'):
                        raise ValueError('purchase_limit_conflict')
                elif p.get('promotionRedeemLimit') or p.get('redeemLimitLabel'):
                    raise ValueError('purchase_limit_unproven')
                size = row.get('displayVolume')
                if p.get('weightVolume') not in (None, size):
                    raise ValueError('campaign_package_conflict')
                start, end = campaign_dates(p)
                if (start is None or end is None or start > end
                        or datetime.fromtimestamp(p['validUntil'] / 1000, tz=UTC).date() != end
                        or not p.get('code') or not (weighed or isinstance(p.get('price'), (int, float)))):
                    raise ValueError('campaign_price_or_dates_conflict')
                price = rate if weighed else Decimal(str(p['price']))
                # A range belongs to the open campaign, never to its main image/product.
                resolved, (quantity, unit), sold = _what_is_sold(row, p, ids, count, price, weighed)
                open_group = not resolved
                mixed = bool(mixing and ids)
                key = f"{p['code']}:group" if open_group else f"{p['code']}:{identity}"
                if key in seen:
                    raise RuntimeError('duplicate campaign/product identity')
                seen.add(key)
                excluded = re.search(r'gäller (?:ej|inte)\s+([^•]+)', description, re.IGNORECASE)
                terms = PurchaseTerms(source_reference=ref, **sold,
                    identity_scope='campaign_group' if open_group else 'product',
                    variant_selection='required' if open_group else 'resolved',
                    eligible_variant_ids=tuple(ids or [identity]), complete_group_size=count,
                    mixing_allowed=mixed, exclusions=(excluded[1].strip(),) if excluded else (),
                    campaign_group_id=f"hemkop:campaign:{p['code']}:{start}:{end}" if mixed else None,
                    limit_scope='household_campaign' if cap else 'offer')
                about = terms.approximate_package_g or terms.minimum_package_g
                terms = terms.model_dump(mode='json')
                offer = SourceOffer(external_id=str(p['code']), type='multibuy' if count>1 else 'member_price' if p['campaignType']=='LOYALTY' else 'sale_price',
                    valid_from=start, valid_to=end, price=price, quantity=count, max_quantity=cap,
                    description=description or None, member_only=p['campaignType']=='LOYALTY',
                    source_payload={'hemkop_physical_campaign': p, 'purchase_terms': terms,
                        'price_contract_id': f"hemkop:campaign:{p['code']}:{start}:{end}",
                        **({'price_basis_unit': 'kg'} if weighed else {}), 'source_row': row})
                products.append(SourceProduct(chain=Chain.HEMKOP, store_external_id=store.external_id,
                    external_product_id=key, name=row['name'], brand=row.get('manufacturer'),
                    package_text=size, package_quantity=quantity, package_unit=unit,
                    sale_unit='kg' if weighed else 'st', basket_type='VIKT' if weighed and not about else 'ST',
                    average_weight_kg=about / 1000 if about else None,
                    offers=(offer,), raw_reference=ref, fetched_at=doc.fetched_at,
                    source_fields={'verified_store_scope': True, 'hemkop_physical_policy': POLICY,
                        'variant_count': 1 if resolved else len(ids), 'source_variant_id': identity if resolved else None,
                        # Without productCodes only the campaign's main product is known to belong to it.
                        **({} if ids else {'variant_membership': 'main_product_only'}),
                        'purchase_terms': terms, 'source_sha256': doc.payload_hash,
                        'source_query': doc.query, 'purchase_blockers': []}))
            except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                failures.append(ParseFailure(raw_record_reference=ref, error_code='unsupported_physical_offer',
                    error_message='Hemkop physical row requires review:' + str(exc), parser_version=PARSER,
                    sample={'name': row.get('name')}))
    return ProductParseResult(products=products, failures=failures)


def _calendar_date(written: date) -> date:
    """The day meant when the year written is that of the week (Sunday to Saturday, as in
    the USA) holding 1 January: 27/12-2027 for 27 December 2026. Other dates are unchanged."""
    if written.month != 12 or written.day < 26:
        return written
    meant = written.replace(year=written.year - 1)
    saturday = meant + timedelta(days=(5 - meant.weekday()) % 7)
    return meant if saturday.year == written.year else written


def campaign_dates(promotion: dict) -> tuple[date | None, date | None]:
    """First and last day. Around New Year Hemköp writes next year on the last days of
    December; the year is changed only when the row's own ``validUntil`` (the end) or its
    end (the start) shows it. Anything else stays as written, for the caller to refuse."""
    start, end = (datetime.strptime(v, '%d/%m-%Y').replace(tzinfo=UTC).date() if (v := promotion.get(k)) else None
                  for k in ['startDate', 'endDate'])
    until = promotion.get('validUntil')
    if end and until and _calendar_date(end) == datetime.fromtimestamp(until / 1000, tz=UTC).date():
        end = _calendar_date(end)
    if start and end and start > end >= _calendar_date(start):
        start = _calendar_date(start)
    return start, end


class RetainedPhysicalOffers(HemkopConnector):
    coverage = CoverageLevel.OFFERS_ONLY
    parser_version = PARSER

    def __init__(self, connector, store, locator, offers):
        self.client, self.parser = connector.client, connector.parser
        self.store = store.model_copy(update={'coverage': CoverageLevel.OFFERS_ONLY,
            'price_context_type': PriceContextType.PHYSICAL_STORE,
            'physical_store_external_id': store.external_id,
            'source_fields': {**store.source_fields, 'offer_policy': POLICY,
                'official_store_url': f'https://www.hemkop.se/butik/{store.external_id}'}})
        self.locator, self.offers = locator, offers

    def collection_policy_audit(self):
        return SourceCollectionAudit(source_policy=self.source_policy, operator_opt_in=True,
            store_allowlist=(self.store.external_id,), requests_per_second=self.client.requests_per_second,
            max_concurrency=1)

    async def fetch_stores(self, area):
        return self.locator

    def parse_stores(self, raw, references, area):
        return [self.store]

    def catalog_eligible(self, store):
        return store.external_id == self.store.external_id

    async def fetch_catalog(self, store):
        return self.offers

    def parse_catalog(self, raw, references, store):
        from grocery_data.app.services.offer_rows import qualify_rows
        parsed = parse(raw, references, store)
        result, self.row_acceptance = qualify_rows(parsed, store=store,
            observed_at=max(d.fetched_at for d in raw.documents))
        return result

    async def aclose(self):
        pass  # The municipal job owns the existing shared Hemkop client.
