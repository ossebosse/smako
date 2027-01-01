"""Conservative, edition-independent Willys text rules. No product/edition list.

PDF text positions and typography establish the local price/caption relation;
the separately printed comparison price checks its arithmetic. Unclassified
caption conditions and ambiguous relations remain review cases. Words that are
no condition but are not known to describe one exact product are kept in the
name and make the advertisement an open choice: shown, never planned with.
"""
import hashlib
import re
from collections import Counter
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

RULES = 'willys-document-text-rules-v7-open-choices'
COUNTRIES = {'sverige', 'danmark', 'spanien', 'italien', 'frankrike', 'kina', 'brasilien',
             'nederländerna', 'tyskland', 'norge', 'finland', 'belgien', 'polen', 'portugal', 'marocko', 'irland',
             'chile', 'colombia', 'peru', 'ecuador', 'costa rica', 'dominikanska republiken', 'argentina', 'uruguay',
             'guatemala', 'honduras', 'panama', 'mexiko', 'usa', 'kanada', 'sydafrika', 'namibia', 'kenya', 'zimbabwe',
             'egypten', 'israel', 'turkiet', 'grekland', 'cypern', 'österrike', 'ungern', 'rumänien', 'bulgarien',
             'kroatien', 'serbien', 'litauen', 'lettland', 'estland', 'island', 'storbritannien', 'england', 'skottland',
             'indien', 'thailand', 'vietnam', 'indonesien', 'nya zeeland', 'australien', 'senegal', 'elfenbenskusten'}
AMOUNT = r'\d+(?:[,.]\d+)?'
MONEY = r'\d+[,:]\d{2}'
UNITS = {'kg': (1000, 'g'), 'g': (1, 'g'), 'ml': (1, 'ml'), 'cl': (10, 'ml'), 'dl': (100, 'ml'), 'l': (1000, 'ml'), 'p': (1, 'st')}
TIER = re.compile(rf'Jämförpris\s+(\d+)\s+för\s+({MONEY}(?:[-–]{MONEY})?)\s*kr/(kg|l|st)\b(\s*\+\s*pant)?,?', re.IGNORECASE)
# Words that can change what a purchase costs or who may make it. Never shown as a mere description.
CONDITION = re.compile(r'kupong|aktiv|person|medlem|kund|hushåll|endast|\bbara\b|köp|handla|samtidig|butik|undantag|villkor|kräv|krav\b|rabatt'
    r'|spara|gäller|pant\b|\bmax|\bminst|\bper\b|\bapp(?:en)?\b|plus\b|\bkort(?:et)?\b|\bkr\b|pris|värde|\bkl\b|först|lager|\bom\b|\bnär\b'
    r'|\b(?:mån|tis|ons|tors?|fre|lör|sön)(?:dag\w*)?\b|helg|januari|februari|\bmars\b|april|\bmaj\b|juni|juli|augusti|september|oktober|november|december'
    r'|från och|\bt\s*o\s*m\b', re.IGNORECASE)
# Price labels that stand alone in the same bold capitals as a product's name.
LABEL = re.compile(r'(?:SPARA\b|TILLFÄLLIGT PARTI|ALLTID BILLIGT|(?:KÖP )?\d+ FÖR\b)')


def flat(text):
    return re.sub(r'\s+', ' ', text).strip()


def text_bag(text):
    # The viewer and PDF have different reading orders, but preserve the same
    # page characters, including amounts, letters and duplicate occurrences.
    return Counter(c for c in text.casefold() if c.isalnum())


def _line(line):
    return ''.join(s['text'] for s in line['spans'])


def _parts(lines):
    """A PDF block's lines, split where a price label or slogan was joined with a product's caption."""
    first = next((i for i, line in enumerate(lines) if re.search(r'•|Jämförpris', _line(line))), None)
    if first is None or not all(line['spans'] and 'bbox' in line for line in lines):
        return [lines]
    size = round(lines[first]['spans'][0]['size'], 1)
    start, heading = first, None
    while start and (above := lines[start-1]) and _line(above).strip().isupper() and 'Bold' in above['spans'][0]['font'] \
            and round(above['spans'][0]['size'], 1) == (heading or round(above['spans'][0]['size'], 1)) > size:
        heading, start = round(above['spans'][0]['size'], 1), start-1
    end = first
    while end < len(lines) and round(lines[end]['spans'][0]['size'], 1) == size:
        end += 1
    return [part for part in (lines[:start], lines[start:end], lines[end:]) if part]


def blocks(page):
    result = []
    for b in page.get_text('dict')['blocks']:
        if b['type'] != 0:
            continue
        parts = _parts(b['lines'])
        for lines in parts:
            box = list(b['bbox']) if len(parts) == 1 else [f(line['bbox'][i] for line in lines) for i, f in enumerate((min, min, max, max))]
            result.append({'bbox': box, 'text': '\n'.join(map(_line, lines)) + '\n', 'spans': [s for line in lines for s in line['spans']]})
    for body in list(result):
        # A heading stored on its own right above its caption: same left edge, nothing between.
        if '•' not in body['text'].split('\n')[0] or 'Jämförpris' not in flat(body['text']):
            continue
        above = [h for h in result if h['text'].strip().isupper() and '•' not in h['text'] and re.search('Bold|Black', h['spans'][0]['font'])
                 and abs(h['bbox'][0]-body['bbox'][0]) <= 2 and abs(body['bbox'][1]-h['bbox'][3]) <= 3]
        if len(above) == 1:
            heading, a, c = above[0], above[0]['bbox'], body['bbox']
            result[result.index(body)] = {'bbox': [min(a[0], c[0]), min(a[1], c[1]), max(a[2], c[2]), max(a[3], c[3])],
                                          'text': heading['text']+body['text'], 'spans': heading['spans']+body['spans']}
            result.remove(heading)
    return result


def period(text):
    # Willys Hemma prints the year on both dates over New Year (2026-12-26).
    matches = re.findall(r'Priserna gäller[^\n]*?från\s+\w+\s+(\d{1,2})/(\d{1,2})(?:\s+(20\d{2}))?\s+t\s*o\s*m\s+\w+\s+(\d{1,2})/(\d{1,2})\s+(20\d{2})', flat(text), re.IGNORECASE)
    windows = set()
    for d, m, sy, ed, em, y in matches:
        end = date(int(y), int(em), int(ed))
        start = date(int(y) - ((int(m), int(d)) > (int(em), int(ed))), int(m), int(d))
        if not 0 <= (end-start).days <= 13 or sy and int(sy) != start.year:
            raise ValueError('document_period_outside_supported_window')
        windows.add((start.isoformat(), end.isoformat()))
    if len(windows) != 1:
        raise ValueError('document_period_missing_or_conflicting')
    return next(iter(windows))


def near_label(label, price):
    x0, y0, x1, y1 = price['bbox']
    lx0, ly0, lx1, ly1 = label['bbox']
    return (lx0 <= x1 and lx1 >= x0 and y0 - (y1-y0)*.55 <= ly0 <= y1
            and ly1 >= y0-(y1-y0)*.6)


def price_blocks(rows):
    prices = []
    for block in rows:
        spans = [s for s in block['spans'] if s['font'].endswith('Serif-Price')]
        if not spans:
            continue
        digits = [s['text'].strip() for s in spans]
        if len(digits) != 2 or not all(s.isdecimal() for s in digits) or len(digits[1]) != 2:
            prices.append({**block, 'error': 'unrecognized_price_typography'})
            continue
        labels = [b for b in rows if near_label(b, block)]
        text = flat('\n'.join(b['text'] for b in labels))
        units = {unit.casefold() for unit in re.findall(r'Per\s+(förp|st|kg|knippe)\b', text, re.IGNORECASE)}
        units = {'st' if unit == 'knippe' else unit for unit in units}  # A bunch is sold as one piece.
        multibuys = set(re.findall(r'\b(\d+)\s+FÖR\b', text))
        x0, y0, x1, y1 = block['bbox']
        audience = [b for b in labels if 'För dig med' in flat(b['text'])]
        if not audience and re.search(r'KÖP \d+ FÖR', text):
            # A tile with two prices prints whom the lower one is for below it.
            audience = [b for b in rows if 'För dig med' in flat(b['text']) and b['bbox'][0] <= x1 and b['bbox'][2] >= x0
                        and y1-(y1-y0)*.15 <= b['bbox'][1] <= y1+(y1-y0)*.4]
        deposit_near = any(re.search(r'\bpant\b', b['text'], re.IGNORECASE)
            and b['bbox'][0] <= x1 and b['bbox'][2] >= x0
            and y0-(y1-y0)*.6 <= b['bbox'][1] <= y1+(y1-y0)*.6 for b in rows)
        # "Köp 5 för … Per förp" is a number of packages. Without any label ("+pant" has its place)
        # the unit stays unknown, and only the product's own comparison price can confirm it.
        if (len(units) > 1 or len(multibuys) > 1 or units and multibuys and not (units == {'förp'} and re.search(r'KÖP \d+ FÖR', text))
                or any('WillysPlus' not in re.sub(r'\s', '', b['text']) for b in audience)):
            error = 'price_unit_or_audience_ambiguous'
        else:
            error = None
        prices.append({**block, 'price': str(Decimal(digits[0])+Decimal(digits[1])/100),
            'unit': next(iter(units), None), 'required_packages': int(next(iter(multibuys), 1)),
            'deposit_unknown': deposit_near,
            'member_only': bool(audience), 'labels': [b['text'] for b in labels], 'error': error})
    return prices


def printed(text):
    # "82:92- 99:50": the dash of a range may end a printed line.
    return re.sub(r'(?<=\d)\s*([-–])\s*(?=\d+(?:[,:.]\d+)?\s*(?:kr|kg|g|ml|cl|dl|l)\b)', r'\1', flat(text))


def price_tiers(text):
    """[(packages, the caption with only that number's comparison price)] for "1 för …, 3 för …"."""
    text = printed(text)
    found = list(TIER.finditer(text))
    return [(int(m[1]), flat(TIER.sub(lambda n, m=m: f' Jämförpris {m[2]} kr/{m[3]}{m[4] or ""} ' if n.start() == m.start() else ' ', text)))
            for m in found] if len(found) > 1 and len({m[1] for m in found}) == len(found) else []


def caption_fields(ad, window):
    text = printed(ad['text'])
    title = ad['title']
    unknown_deposit = bool(re.search(r'\bpant\b|\+pant', text, re.IGNORECASE))
    variant_text = re.sub(r'Gäller endast \d+[-–]\d+ \w+', '', text, flags=re.IGNORECASE)
    # A historical reference-price range is not a package/variant range.
    history = rf'L?ägsta\s+30-dgrspris\s+{MONEY}(?:[-–]{MONEY})?\s*kr(?:/kg)?'
    variant_text = re.sub(history, '', variant_text, flags=re.IGNORECASE)
    open_group = bool(re.search(r'Olika sorter', variant_text, re.IGNORECASE))
    # "SMÖRGÅS- PÅLÄGG" is one word printed on two lines.
    headline = re.sub(r'(?<=[A-ZÅÄÖ])- (?=[A-ZÅÄÖ])', '', title)
    names = [headline.capitalize()]
    shared_form = re.fullmatch(r'(EKOLOGISKA )?(PASSERADE|RÖKT),\s*(KROSSADE|KOKT) (TOMATER|SKINKA)', headline)
    if shared_form:
        names = [flat(' '.join(filter(None, (shared_form[1], shared_form[i], shared_form[4])))).capitalize()
                 for i in (2, 3)]
    elif ',' in headline:
        alternatives = [re.sub(r'[®™]', '', p).strip() for p in headline.split(',')]
        if all(re.fullmatch(r'[A-ZÅÄÖÉÈÜ]+(?: [A-ZÅÄÖÉÈÜ]+)*(?: \d+-PACK)?(?: \d+G)?', p) for p in alternatives):
            names = [re.sub(r' \d+G$', '', p).capitalize() for p in alternatives]
            open_group = False  # "FUSILLI, PENNE RIGATE … Olika sorter": both named kinds are sold at this price.
        else:
            open_group = True  # "POLKA-, GULBETOR": the kinds cannot be told apart with certainty.
    about_range = re.search(rf'\bCa\s+({AMOUNT})[-–]({AMOUNT})\s*(kg|g)\b', variant_text, re.IGNORECASE)
    approximate = bool(about_range or re.search(rf'\bCa\s+{AMOUNT}\s*(?:kg|g)\b', variant_text, re.IGNORECASE))
    range_pattern = rf'(?<![\w.,])({AMOUNT})[-–]({AMOUNT})\s*(g|kg|ml|cl|dl|l|p)\b'
    quantity_range = None if about_range else re.search(range_pattern, variant_text, re.IGNORECASE)
    # Packages of different sizes at one price are different products.
    open_group = open_group or bool(quantity_range)
    # 225/125g is 125 g without its liquid; the comparison price has to confirm it.
    drained = re.search(rf'(?<![\w.,/])({AMOUNT})/({AMOUNT})\s*(g|kg|ml|cl|dl|l)\b', variant_text, re.IGNORECASE)
    if open_group:
        names = [headline.capitalize()]
    body = text[len(title):].strip()
    parts = [p.strip() for p in body.split('•')]
    if len(parts) < 2:
        raise ValueError('caption_structure_requires_review')
    brand = parts[0]
    body = ' • '.join(parts[1:])
    body = re.sub(r'\+\s*pant\b|\bexkl\.?\s*pant\b|\bpant tillkommer\b', '', body, flags=re.IGNORECASE)
    # Critical conditions are parsed completely, rather than silently dropped.
    limits = re.findall(r'Max\s+(\d+)\s+(?:köp|förp)/hushåll', body, re.IGNORECASE)
    weight_limits = re.findall(rf'Max\s+({AMOUNT})\s*kg/hushåll', body, re.IGNORECASE)
    if len(set(limits)) > 1 or len(set(weight_limits)) > 1 or limits and weight_limits or ('Max' in body and not (limits or weight_limits)):
        raise ValueError('purchase_limit_unit_requires_review')
    start, end = window
    short = re.search(r'Gäller endast (\d+)[-–](\d+) (\w+)', body, re.IGNORECASE)
    if short:
        months = ['januari','februari','mars','april','maj','juni','juli','augusti','september','oktober','november','december']
        if short[3].casefold() not in months:
            raise ValueError('short_period_month_unknown')
        month = months.index(short[3].casefold())+1
        year = int(window[0][:4]) + (month < int(window[0][5:7]))  # January in a flyer from December
        start, end = (date(year, month, int(short[i])).isoformat() for i in (1, 2))
        if not window[0] <= start <= end <= window[1]:
            raise ValueError('short_period_outside_document')
        body = body.replace(short[0], ' • ')
    comparison = re.search(rf'Jämförpris\s+({MONEY})(?:[-–]({MONEY}))?\s*kr/(kg|l|st)\b', body, re.IGNORECASE)
    if not comparison:
        raise ValueError('independent_comparison_price_missing')
    comparison_price = Decimal(comparison[1].replace(':','.').replace(',','.'))
    comparison_unit = comparison[3].casefold()
    comparison_high = Decimal(comparison[2].replace(':','.').replace(',','.')) if comparison[2] else None
    body = body.replace(comparison[0], ' • ')
    body = re.sub(history, ' • ', body, flags=re.IGNORECASE)
    body = re.sub(rf'Max\s+{AMOUNT}\s*(?:köp|förp|kg)/hushåll', ' • ', body, flags=re.IGNORECASE)
    # The whole fruit has the large price; the shop's price for a cut one is another offer.
    split = re.search(rf'\bDelad\s+({MONEY})\s*kr/kg\b', body, re.IGNORECASE)
    if split:
        body = body.replace(split[0], ' • ')
    if approximate:
        body = re.sub(r'\bCa\s+(?=\d)', '', body, flags=re.IGNORECASE)
    for words in ('Olika sorter', 'Olika storlekar', 'Begränsat parti'):
        body = re.sub(words, ' • ', body, flags=re.IGNORECASE)
    minimum, maximum, range_unit, about = None, None, None, None
    amounts = quantity_range or about_range
    if amounts:
        factor, range_unit = UNITS[amounts[3].casefold()]
        minimum, maximum = (Decimal(amounts[i].replace(',', '.'))*factor for i in (1, 2))
        if minimum >= maximum:
            raise ValueError('invalid_variant_quantity_range')
        body = re.sub(r'(?:\bCa\s+)?' + re.escape(amounts[0].split(maxsplit=1)[1] if about_range else amounts[0]), ' • ', body, flags=re.IGNORECASE)
        if about_range:
            about, minimum, maximum, range_unit = (float(minimum), float(maximum)), None, None, None
    sizes = []
    if drained and (open_group or comparison_high):
        sizes = [drained[1]+drained[3], drained[2]+drained[3]]
        body = body.replace(drained[0], ' • ')
    elif drained:
        body = body.replace(drained[0], drained[2]+drained[3])
    if re.search(r'RÄK', title):
        body = re.sub(r'(?<![\w/])\d{1,3}/\d{2,3}(?![\w/])', ' • ', body)  # Shrimps per kilo or pound.
    # "12p/33cl" and "4x125g" are the whole package of that many.
    body = re.sub(rf'(?<![\w.,/])(\d+)(?:p/|\s*x\s*)({AMOUNT})\s*(g|kg|ml|cl|dl|l)\b',
                  lambda m: f'{int(m[1])*Decimal(m[2].replace(",", "."))}{m[3]}', body, flags=re.IGNORECASE)
    pack_pattern = r'(?<!\w)(\d+(?:[,.]\d+)?)\s*(kg|g|ml|cl|dl|l|p)\b'
    packs = list(re.finditer(pack_pattern, body, re.IGNORECASE))
    if not packs and not amounts:
        packs = list(re.finditer(pack_pattern, title, re.IGNORECASE))
    sizes = [*sizes, *(p[0] for p in packs)] if sizes or len(packs) > 1 else []
    if about_range and packs:
        raise ValueError('multiple_package_quantities_require_review')
    quantity, unit = None, None
    if sizes:
        # Several sizes at one price: which one a person buys is their choice.
        open_group, names = True, [headline.capitalize()]
        values = []
        for size in sizes:
            amount, size_unit = re.fullmatch(rf'({AMOUNT})\s*(\w+)', size).groups()
            factor, size_unit = UNITS[size_unit.casefold()]
            values.append((Decimal(amount.replace(',', '.'))*factor, size_unit))
        sizes = [[float(v), u] for v, u in values]
        for p in packs:
            body = body.replace(p[0], ' • ')
    elif packs:
        p = packs[0]
        factor, unit = UNITS[p[2].casefold()]
        quantity = Decimal(p[1].replace(',','.'))*factor
        body = body.replace(p[0], ' • ')
    if bool(comparison_high) != bool(quantity_range or sizes) and not sizes:
        raise ValueError("quantity_and_comparison_range_mismatch")
    if weight_limits and (quantity or sizes or quantity_range or approximate):
        raise ValueError('purchase_limit_unit_requires_review')  # A weight cap counts kilos, never packages.
    # A single explicit descriptor can be supported without guessing variants.
    descriptors = []
    # Closed descriptive grammar, retained in the product name. These words
    # never establish ingredients, nutrition, or unspecified variety membership.
    for pattern in (r'\b\d+(?:[,.]\d+)?%', r'\b(?:från\s+)?\d+\s+månader\b', r'\bskivad\b', r'\bdjupfrysta\b',
                    r'\bItaliensk\b', r'\bExtra virgin\b', r'\bSqueezy\b', r'\bKrispiga\b', r'\bGlutenfria\b',
                    r'\bTunna skivor\b', r'\bSuper crunch\b', r'\bMed kappa\b', r'\bFrån frigående höns utomhus\b(?:[\s•]+M/L\b)?'):
        descriptors.extend(flat(m[0].replace('•', '')) for m in re.finditer(pattern, body, re.IGNORECASE))
        body = re.sub(pattern, '', body, flags=re.IGNORECASE)
    # Explicit alternatives within one descriptor dimension, never an open
    # "different varieties" group or a package/price interval.
    variant_groups = (('Normalsaltat', 'Extrasaltat'), ('Enrisrökt', 'Alspånsrökt'),
                      ('Original', 'Tryffel'), ('Original', 'Gurka'), ('Vanilj', 'Kladdkaka'))
    for group in variant_groups:
        if all(re.search(r'\b'+word+r'\b', body, re.IGNORECASE) for word in group):
            if len(names) != 1:
                raise ValueError('multiple_variant_dimensions_require_review')
            names = [names[0]+' '+word for word in group]
            for word in group:
                body = re.sub(r'\b'+word+r'\b', '', body, flags=re.IGNORECASE)
    # A descriptor identical to the complete headline carries no new variant.
    body = re.sub(r'(?<!\w)'+re.escape(title)+r'(?!\w)', '', body, flags=re.IGNORECASE)
    if re.search(r'\bOriginal\b', body, re.IGNORECASE):
        descriptors.append('Original')
        body = re.sub(r'\bOriginal\b', '', body, flags=re.IGNORECASE)
    exclusions = []
    for exclusion in re.finditer(r'Gäller ej ([A-Za-zÅÄÖåäöÉé ,&-]+?)\s*(?=•|$)', body, re.IGNORECASE):
        if CONDITION.search(exclusion[1]):
            raise ValueError('exclusion_scope_requires_review')
        if open_group or not re.fullmatch(r'ekologiska?', exclusion[1].strip(), re.IGNORECASE):
            exclusions.append(exclusion[1].strip())
        else:
            descriptors.append('ej ekologisk')
        body = body.replace(exclusion[0], ' • ')
    for word in [*sorted(COUNTRIES, key=len, reverse=True), 'djupfryst', 'tillfälligt parti', 'klass 1']:
        body = re.sub(r'\b'+re.escape(word)+r'\b', '', body, flags=re.IGNORECASE)
    residual = re.sub(r'[\s•./\ue000-\uf8ff]', '', body)
    if residual and len(names) == 1 and quantity:
        from grocery_data.app.services.product_declarations import exact_declaration

        # A manufacturer can prove that an apparent slash is one complete
        # compound variant. This does not authorize its price or another pack.
        declaration = exact_declaration(' '.join([*names, *descriptors, body]),
                                        brand, quantity, unit)
        if declaration:
            names, descriptors, residual = [declaration['name'].capitalize()], [], ''
    if residual:
        words = [flat(re.sub(r'[\ue000-\uf8ff]', '', p)).strip(' .,/') for p in body.split('•')]
        words = [w for w in words if w]
        if any(re.search(r'\d', w) or CONDITION.search(w) for w in words):
            raise ValueError('unclassified_caption_condition_or_variant:' + residual[:80])
        # Further brands are written in capitals; other words stay readable in the name.
        brand = ', '.join([brand, *(w for w in words if w.isupper())])
        descriptors.extend(w for w in words if not w.isupper())
        open_group, names = True, [headline.capitalize()]
    return {'brand': '' if brand.casefold() in COUNTRIES or not quantity and re.split(r'[, ]', brand)[0].casefold() in COUNTRIES else brand,
        'names': [' '.join([name, *descriptors]) for name in names],
        'package_quantity': float(quantity) if quantity and not approximate else None,
        'package_unit': unit if not approximate else None,
        'approximate_package_quantity_g': float(quantity) if approximate and quantity else None,
        'approximate_package_range_g': about, 'listed_sizes': sizes,
        'open_variant_group': open_group, 'exclusions': exclusions,
        'variant_package_minimum': float(minimum) if minimum else None,
        'variant_package_maximum': float(maximum) if maximum else None,
        'variant_package_unit': range_unit,
        'comparison_price_maximum': str(comparison_high) if comparison_high else None,
        'split_price': split[1].replace(':', '.') if split else None,
        'maximum_purchase_g': float(Decimal(weight_limits[0].replace(',', '.'))*1000) if weight_limits else None,
        'max_quantity': int(limits[0]) if limits else None, 'valid_from': start, 'valid_to': end,
        'comparison_price': str(comparison_price), 'comparison_unit': comparison_unit,
        'deposit_status': 'unknown' if unknown_deposit else 'not_applicable', 'short_period_explicit': bool(short)}


def geometry_relation(ad, price, page_width, page_height, captions, *, tight=False):
    x0, y0, x1, _ = ad['bbox']
    px0, _, px1, py1 = price['bbox']
    center = (px0+px1)/2
    # Caption below its price, horizontally in the same limited column/tile.
    width, padding = (.20, .02) if tight else (.30, .10)
    if not x0-8 <= center <= max(x1, x0+page_width*width)+page_width*padding:
        return False
    # Price and caption may overlap vertically in compact tiles, but a quote
    # from the preceding tile row is not a candidate. Arithmetic still checks
    # the independent comparison price; ambiguous matches remain blocked.
    if not -(price['bbox'][3]-price['bbox'][1])*.7 <= y0-py1 <= page_height*.22:
        return False
    return not any(other['index'] != ad['index'] and py1 < other['bbox'][1] < y0 and other['bbox'][0] <= center <= other['bbox'][2] for other in captions)


def rate_matches(price, packages, amount, rate):
    """The printed comparison price of ``packages`` of ``amount`` kilos, litres or pieces at this price.

    Willys rounds it from the exact price or from the price of one package in öre: 3 for
    20:00 of 150 g is printed as 44:47 (6:67/0,15), not 44:44."""
    price, rate = Decimal(price), Decimal(rate)
    total = amount*packages
    return (abs(rate*total - price) <= Decimal('.005')*total + Decimal('.005')
            or abs((price/packages).quantize(Decimal('.01'), ROUND_HALF_UP)/amount - rate) <= Decimal('.0051'))


def arithmetic(ad, price):
    """Whether the separately printed comparison price is this price for this package; None when it cannot tell."""
    q, unit = ad['package_quantity'], ad['package_unit']
    per = {'g': 'kg', 'ml': 'l', 'st': 'st'}
    rates = [ad['comparison_price'], *([ad['comparison_price_maximum']] if ad.get('comparison_price_maximum') else [])]
    if ad.get('tier') and ad['tier'] != price['required_packages']:
        return False
    if ad.get('listed_sizes') or ad.get('variant_package_minimum'):
        sizes = ad.get('listed_sizes') or [[ad['variant_package_minimum'], ad['variant_package_unit']], [ad['variant_package_maximum'], ad['variant_package_unit']]]
        if price['unit'] == 'kg' or any(per[u] != ad['comparison_unit'] for _, u in sizes):
            return False

        def fits(amount, rate):
            return rate_matches(price['price'], price['required_packages'], Decimal(str(amount))/(1 if ad['comparison_unit'] == 'st' else 1000), rate)
        if ad.get('listed_sizes'):
            return all(any(fits(size, rate) for size, _ in sizes) for rate in rates)
        # The dearest per kilo is the smallest. One end may be a size that only the comparison price
        # shows (22-28g at 178:57-208:33 is 24 and 28 g), never one outside the printed range.
        low, high = (Decimal(str(size)) for size, _ in sizes)
        ends = [fits(low, rates[-1]), fits(high, rates[0])]
        each = Decimal(price['price'])/price['required_packages']*(1 if ad['comparison_unit'] == 'st' else 1000)
        return all(ends) or any(ends) and len(rates) == 2 and all(low*Decimal('.99') <= each/Decimal(rate) <= high*Decimal('1.01') for rate in rates)
    if price['unit'] == 'kg' and (q is None or unit == 'g'):
        return ad['comparison_unit'] == 'kg' and Decimal(ad['comparison_price']) == Decimal(price['price'])
    if q is None:
        # Explicit per-piece quote ("Per st", "3 för"), never kg → piece. An approximate weight is priced per kilo.
        # A package whose size is not printed is bound like a piece and stays an open choice.
        return None if (price['unit'] in {'st', 'förp'} or not price['unit'] and price['required_packages'] > 1) and not ad.get('approximate_package_quantity_g') and not ad.get('approximate_package_range_g') \
            and not ad.get('maximum_purchase_g') else False
    if price['unit'] == 'kg' or ad['comparison_unit'] != per[unit]:
        return False
    return rate_matches(price['price'], price['required_packages'], Decimal(str(q))/(1000 if unit in {'g','ml'} else 1), ad['comparison_price'])


def relation(ad, price, page_width, page_height, captions):
    return (not price.get('error') and geometry_relation(ad, price, page_width, page_height, captions)
            and arithmetic(ad, price) is not False)


def distant_matches(captions, prices, matches, page_width, page_height):
    """{caption: price} for a price further from its caption than usual that can belong to no other product.

    Both may have only this one partner among everything left on the page, and the price may be
    near no unread caption. It stands straight above the caption, or its comparison price
    proves that it is this price for this package."""
    taken = {i for candidates in matches.values() for i in candidates}
    unread = [a for a in captions if a['index'] not in matches]
    pairs = []
    for i, price in enumerate(prices):
        if i in taken or price.get('error') or any(geometry_relation(a, price, page_width, page_height, captions) for a in unread):
            continue
        x0, _, x1, bottom = price['bbox']
        for ad in captions:
            proof = arithmetic(ad, price) if matches.get(ad['index']) == [] else False
            above = (ad['bbox'][0] <= (x0+x1)/2 <= ad['bbox'][2] and 0 <= ad['bbox'][1]-bottom <= page_height*.35
                     and not any(o is not ad and bottom < o['bbox'][1] < ad['bbox'][1] and o['bbox'][0] <= (x0+x1)/2 <= o['bbox'][2] for o in captions))
            near = proof is True and abs(ad['bbox'][1]-bottom) <= page_height*.22
            if proof is not False and (above or near):
                pairs.append((ad['index'], i))
    ads, used = Counter(a for a, _ in pairs), Counter(i for _, i in pairs)
    return {a: i for a, i in pairs if ads[a] == used[i] == 1}


def qualify_document(doc, listing):
    if len(doc) != len(listing['pages']) or len(doc) != len(listing['pageTexts']):
        raise ValueError('publication_page_count_mismatch')
    mismatched_pages = {i for i,(page,text) in enumerate(zip(doc, listing['pageTexts'], strict=True),1)
                        if text_bag(page.get_text()) != text_bag(text)}
    window = period('\n'.join(p.get_text() for p in doc))
    if period('\n'.join(listing['pageTexts'])) != window:
        raise ValueError('viewer_document_period_conflict')
    ads, page_reports = [], []
    for number, page in enumerate(doc, 1):
        rows = blocks(page)
        captions = []
        caption_styles = {(b['spans'][0]['font'], round(b['spans'][0]['size'], 2))
                          for b in rows if b['spans'] and ('•' in b['text'] or 'Jämförpris' in b['text'])
                          and b['text'].splitlines()[0].strip().isupper()}
        for row in rows:
            lines = row['text'].strip().splitlines()
            if LABEL.match(flat(row['text'])) and not re.search(r'•|Jämförpris', row['text']):
                continue
            style = (row['spans'][0]['font'], round(row['spans'][0]['size'], 2)) if row['spans'] else None
            if not lines or not ('•' in row['text'] or 'Jämförpris' in row['text'] or style in caption_styles):
                continue
            # Known publisher's product-caption typography. An unknown font is
            # not silently treated as an approved layout.
            title = lines[0].strip()
            if not title.isupper() or not any('Bold' in s['font'] or 'Black' in s['font'] for s in row['spans'][:1]):
                continue
            heading = []
            for span in row['spans']:
                if span['font'] != row['spans'][0]['font'] or span['size'] != row['spans'][0]['size']:
                    break
                heading.append(span['text'])
            title = flat(' '.join(heading))
            # "Köp 1 för 39:90, köp 3 för 99:00" is two offers of one product.
            for tier, text in price_tiers(row['text']) or [(None, row['text'])]:
                ad = {k: row[k] for k in ('bbox', 'text')}
                ad.update(page=number, index=len(ads)+len(captions), title=title,
                    status='quarantine', qualification_method=RULES, **({'tier': tier} if tier else {}))
                try:
                    ad.update(caption_fields({**ad, 'text': text}, window))
                except ValueError as exc:
                    ad['reason'] = str(exc)
                captions.append(ad)
        prices = price_blocks(rows)
        unbound_conditions = [b for b in rows if re.search(r'\b(max|kupong|aktivera|personlig|endast)\b', b['text'], re.IGNORECASE)
            and not any(a['bbox'] == b['bbox'] for a in captions)
            # A caption without a readable heading keeps its own conditions; they are not the page's.
            and not re.search(r'•.*Jämförpris', flat(b['text']))]
        matches = {a['index']: [i for i,p in enumerate(prices) if relation(a,p,page.rect.width,page.rect.height,captions)]
                   for a in captions if 'reason' not in a}
        # Resolve adjacent equal-price tiles by the caption's own column before
        # enforcing the one-to-one relation. Never use amount as a tie-breaker.
        for ad in captions:
            candidates = matches.get(ad['index'], [])
            local = [i for i in candidates if geometry_relation(ad, prices[i], page.rect.width,
                     page.rect.height, captions, tight=True)]
            if local:
                matches[ad['index']] = local
        matches.update({a: [i] for a, i in distant_matches(captions, prices, matches, page.rect.width, page.rect.height).items()})
        use = Counter(i for candidates in matches.values() for i in candidates)
        short_banner = bool(re.search(r'Gäller\s+(?:mån|tis|ons|tor|fre|lör|sön)\b', page.get_text(), re.IGNORECASE))
        for ad in captions:
            if number in mismatched_pages:
                ad['reason'] = 'page_viewer_pdf_text_mismatch'
            if unbound_conditions:
                ad['reason'] = 'unbound_critical_condition_on_page'
            if 'reason' in ad:
                continue
            candidates = matches[ad['index']]
            if any(p.get('error') and geometry_relation(ad,p,page.rect.width,page.rect.height,captions,tight=True) for p in prices):
                ad['reason'] = 'unrecognized_nearby_price_requires_review'
            elif short_banner and not ad['short_period_explicit']:
                ad['reason'] = 'short_day_banner_scope_requires_review'
            elif len(candidates) != 1 or use[candidates[0]] != 1:
                ad['reason'] = 'price_caption_relation_not_unique'
            else:
                p = prices[candidates[0]]
                rate_only = p['unit'] == 'kg'
                if p['unit'] == 'förp' and ad['package_quantity'] is None and not ad.get('variant_package_minimum') and not ad.get('listed_sizes'):
                    ad.update(open_variant_group=True, size_not_printed=True, names=ad['names'] if len(ad['names']) == 1 else [ad['title'].capitalize()])
                weighed = ad['package_quantity'] if rate_only else None
                unstated = rate_only or ad.get('variant_package_minimum') or ad.get('listed_sizes') or ad.get('size_not_printed')
                ad.update(status='qualified', price=p['price'], required_packages=p['required_packages'],
                    member_only=p['member_only'], price_bbox=p['bbox'], price_text=p['text'],
                    package_quantity=None if unstated else ad['package_quantity'] or 1,
                    package_unit=None if unstated else ad['package_unit'] or 'st',
                    price_basis_unit='kg' if rate_only else 'package',
                    exact_checkout_supported=not rate_only and not ad.get("open_variant_group") and ad.get("deposit_status") != "unknown" and not p.get("deposit_unknown"),
                    text_sha256=hashlib.sha256(ad['text'].encode()).hexdigest(),
                    binding_checks=['same_page_geometry','unique_price_caption','explicit_price_unit',
                        'complete_caption_grammar','viewer_pdf_text_equal','explicit_period'],
                    price_labels=p['labels'])
                from grocery_data.app.domain.purchase_terms import PurchaseTerms
                about = ad.get('approximate_package_range_g')
                if weighed:
                    # "450g" at a price per kilo: the piece is weighed.
                    ad['approximate_package_quantity_g'] = weighed
                form = ('variable_package' if about or ad.get('approximate_package_quantity_g') else 'loose_weight') if rate_only else 'fixed_package' if ad['package_unit'] != 'st' else 'piece'
                ad['purchase_terms'] = PurchaseTerms(
                    source_reference='document-ad:' + ad['text_sha256'], purchase_form=form,
                    complete_group_size=p['required_packages'],
                    approximate_package_g=ad.get('approximate_package_quantity_g'),
                    minimum_package_g=about[0] if about else None, maximum_package_g=about[1] if about else None,
                    maximum_purchase_g=ad.get('maximum_purchase_g'),
                    quantity_basis='source_approximation' if ad.get('approximate_package_quantity_g') else 'source_interval' if about else 'requirement' if rate_only
                        else 'unknown' if ad.get('listed_sizes') or ad.get('size_not_printed') else 'source_interval' if ad.get('variant_package_minimum') else 'source_exact',
                    variant_package_minimum=ad.get('variant_package_minimum'),
                    variant_package_maximum=ad.get('variant_package_maximum'),
                    variant_package_unit=ad.get('variant_package_unit'),
                    identity_scope='campaign_group' if ad.get('open_variant_group') else 'product',
                    variant_selection='required' if ad.get('open_variant_group') else 'resolved',
                    exclusions=tuple(ad.get('exclusions', ())), limit_scope='household_campaign',
                    deposit_status='unknown' if p.get('deposit_unknown') or ad.get('deposit_status') == 'unknown' else 'not_applicable',
                ).model_dump(mode='json')
        ads.extend(captions)
        page_reports.append({'page':number, 'text_binding_verified':number not in mismatched_pages,
            'identified_captions':len(captions), 'price_blocks':len(prices),
            'unbound_critical_conditions':[b['text'] for b in unbound_conditions],
            'unrecognized_price_blocks':sum(bool(p.get('error')) for p in prices),
            'unclassified_text_blocks':[{'bbox':b['bbox'],'text':b['text']} for b in rows
                if ('•' in b['text'] or 'Jämförpris' in b['text']) and not any(a['bbox']==b['bbox'] for a in captions)]})
    seen = {}
    for ad in ads:
        if ad['status'] != 'qualified':
            continue
        key = tuple(str(ad[k]) for k in ('title','brand','package_quantity','package_unit','price','required_packages','member_only','max_quantity','valid_from','valid_to'))
        if key in seen:
            ad.update(status='duplicate', reason='duplicate_advertisement', duplicate_of=seen[key])
        else:
            seen[key] = ad['index']
    if not ads:
        raise ValueError('unsupported_document_caption_layout')
    return {'ads':ads, 'pages':len(doc), 'valid_from':window[0], 'valid_to':window[1],
        'review_method':RULES, 'page_reports':page_reports, 'image_content':'not_interpreted'}
