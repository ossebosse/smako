"""Bounded X:-tra PDF text-layout adapter. No OCR, images or fabricated SKU.

Versioned typography/grid recognition; all detected textual ads retained.
Unknown picture-only content means overall advertisement completeness is unknown.
Source price identity is an opaque document/ad ID, never a claimed retailer GTIN.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pymupdf

from grocery_data.app.connectors.coop.connector import CoopRowApprovedOfferConnector
from grocery_data.app.domain import ParseFailure, ProductParseResult, SourceOffer, SourceProduct
from grocery_data.app.domain.purchase_terms import PurchaseTerms

POLICY = "coop-xtra-pdf-text-v1"
PARSER = "xtra-pdf-text-v2"


def _money(s):
    return Decimal(s.replace(":-", "").replace(":", ".").replace(",", "."))


def _unique(spans):
    result = []
    seen = set()
    for s in spans:
        key = (s["text"], tuple(round(v, 1) for v in s["bbox"]), round(s["size"], 1))
        if key not in seen:
            seen.add(key)
            result.append(s)
    return result


def read_layout(pdf):
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        pages = []
        for i, page in enumerate(doc):
            spans = []
            for block in page.get_text("dict")["blocks"]:
                if block["type"] != 0:
                    continue
                for line in block["lines"]:
                    for s in line["spans"]:
                        spans.append(
                            {
                                "id": len(spans),
                                "block": block["number"],
                                **{k: s[k] for k in ["text", "bbox", "size", "font", "origin"]},
                            }
                        )
            pages.append(
                {
                    "page": i + 1,
                    "width": page.rect.width,
                    "height": page.rect.height,
                    "spans": spans,
                    "images": len(page.get_images()),
                }
            )
        return doc.metadata, pages


_DAY = r"(\d{1,2})/(\d{1,2})(?:\s+(20\d{2})\b)?"  # "28/12", or "28/12 2026" around New Year


def _day_in_period(day, month, year, start, end):
    """A printed day without a year belongs to the year that puts it in, or nearest, the period."""
    years = [int(year)] if year else sorted({start.year, end.year})
    days = [date(y, int(month), int(day)) for y in years]
    return min(days, key=lambda d: max(start - d, d - end))


def bound_period(metadata, pages, store, document):
    fields = store.source_fields
    link = fields.get("offers_url", "")
    url = urlsplit(link)
    if (
        fields.get("concept") != "X:-tra"
        or not store.address
        or url.scheme != "https"
        or url.hostname != "dr.coop.se"
        or parse_qs(url.query).get("store") != [str(fields.get("ledger_account_number"))]
        or document.url != link
        or document.store_external_id != store.external_id
        or document.payload_hash != fields.get("pdf_sha256")
        or document.fetched_at.isoformat() != fields.get("pdf_observed_at")
        or not fields.get("official_store_url", "").startswith("https://x-tra.se/butiker/")
        or store.name.casefold() not in metadata.get("title", "").casefold()
    ):
        raise ValueError("PDF/store/link/hash/observation evidence mismatch")
    year = int(re.fullmatch(r"D:(\d{4})\d{10}.*", metadata["creationDate"])[1])
    headers = " ".join(s["text"] for s in pages[0]["spans"])
    m = re.search(rf"v\.(\d{{1,2}}),\s*{_DAY}\s*[–-]\s*{_DAY}", headers)
    if not m:
        raise ValueError("explicit campaign period missing")
    start = date(int(m[4] or year), int(m[3]), int(m[2]))
    over_new_year = start.month == 12 and int(m[6]) == 1
    end = date(int(m[7] or start.year + over_new_year), int(m[6]), int(m[5]))
    week = start.isocalendar()
    if not 0 <= (end - start).days <= 13 or week.week != int(m[1]):
        raise ValueError("campaign week/date mismatch")
    for p in pages:
        editions = re.findall(r"cx_(\d{2})(\d{2})_[^\s]+", " ".join(s["text"] for s in p["spans"]))
        if editions != [(str(week.year)[2:], m[1].zfill(2))]:
            raise ValueError("page edition missing or disagrees with period")
    return start, end


def page_ads(page, start, end):
    spans = _unique(page["spans"])
    # A style contract, not a product list. Reject changed or ambiguous layouts.
    titles = [
        s
        for s in spans
        if s["font"] == "ProximaNovaCond-Extrabld"
        and 9.5 <= s["size"] <= 10.5
        and re.search("[A-Za-zÅÄÖåäö]", s["text"])
    ]
    titles.sort(key=lambda s: (round(s["bbox"][1] / 6), s["bbox"][0]))
    groups = []
    for title in titles:
        group = next((g for g in groups if abs(g[0]["bbox"][1] - title["bbox"][1]) < 6), None)
        if group is None:
            groups.append([title])
        else:
            group.append(title)
    prices = [
        s
        for s in spans
        if s["font"] == "ProximaNovaCond-Extrabld"
        and s["size"] >= 45
        and re.fullmatch(r"\d+", s["text"].strip())
    ]
    prices = [
        s
        for s in prices
        if not any(
            h["size"] > s["size"] * 1.4
            and abs(s["bbox"][0] - h["bbox"][2]) < 5
            and 0.1 * h["size"] < s["bbox"][1] - h["bbox"][1] < 0.5 * h["size"]
            for h in prices
        )
    ]
    page_text = " ".join(s["text"] for s in spans if s["bbox"][1] < 190)
    specific = re.search(
        rf"Gäller endast\s+\w+\s+{_DAY}\s*[–-]\s*\w+\s+{_DAY}", page_text
    )
    if specific:
        first = max(start, _day_in_period(*specific.group(1, 2, 3), start, end))
        last = min(end, _day_in_period(*specific.group(4, 5, 6), start, end))
    else:
        first, last = start, end
    if ("Gäller endast" in page_text and not specific) or first > last:
        return [], {
            "shared_blocker": "page_validity_unparsed",
            "unclassified_price_spans": [p["id"] for p in prices],
        }
    start, end = first, last
    ads = []
    used = set()
    condition_used = set()
    conditions = [s for s in spans if "Medlemspris" in s["text"]]
    for gi, group in enumerate(groups):
        group.sort(key=lambda s: s["bbox"][0])
        previous_y = max((max(t["bbox"][3] for t in g) for g in groups[:gi]), default=0)
        for ti, title in enumerate(group):
            x, y = title["bbox"][:2]
            left = x - 30
            right = group[ti + 1]["bbox"][0] - 30 if ti + 1 < len(group) else page["width"] - 15
            body = [
                s
                for s in spans
                if s["font"] in {"ProximaNovaCond-Regular", "ProximaNovaCond-Bold"}
                and 7 <= s["size"] <= 8.6
                and y - 1 <= s["bbox"][1] <= y + 48
                and left <= (s["bbox"][0] + s["bbox"][2]) / 2 < right
            ]
            body.sort(key=lambda s: (round(s["origin"][1], 1), s["bbox"][0]))
            text = " ".join(s["text"].strip() for s in body)
            candidates = [
                s
                for s in prices
                if left <= (s["bbox"][0] + s["bbox"][2]) / 2 < right
                and previous_y < s["bbox"][1] < y
                and y - s["bbox"][1] < 210
            ]
            blockers = []
            amount = None
            unit = None
            quantity = 1
            member = False
            price_spans = []
            if len(candidates) != 1:
                blockers.append("price_column_row_assignment_ambiguous")
            else:
                head = candidates[0]
                used.add(head["id"])
                price_spans = [head]
                suffix = [
                    s
                    for s in spans
                    if s["font"] == head["font"]
                    and (re.fullmatch(r"\d{2}", s["text"].strip()) or s["text"].strip() == ":-")
                    and 0.3 < head["size"] ** -1 * s["size"] < 0.72
                    and abs(s["bbox"][0] - head["bbox"][2]) < 5
                    and 0.1 * head["size"] < s["bbox"][1] - head["bbox"][1] < 0.5 * head["size"]
                ]
                if len(suffix) != 1:
                    blockers.append("price_fraction_ambiguous")
                else:
                    price_spans += suffix
                    amount = _money(
                        head["text"].strip()
                        + (
                            "." + suffix[0]["text"].strip()
                            if suffix[0]["text"].strip() != ":-"
                            else ""
                        )
                    )
                nearby = [
                    s
                    for s in spans
                    if head["bbox"][0] - 40
                    <= s["bbox"][0]
                    <= max(v["bbox"][2] for v in price_spans) + 10
                    and head["bbox"][1] <= s["bbox"][1] < y
                ]
                groupset = {
                    int(m[1])
                    for s in nearby
                    if (m := re.fullmatch(r"(\d+) för", s["text"].strip()))
                }
                units = {
                    s["text"].strip()[1:]
                    for s in nearby
                    if re.fullmatch(r"/(st|kg|nät)", s["text"].strip()) and s["size"] > 6
                }
                # "/" and "kg" may be printed as two pieces of text, side by side.
                for word in nearby:
                    slash = next((s for s in nearby if s["text"].strip() == "/" and s["size"] > 6
                                  and abs(s["bbox"][2] - word["bbox"][0]) < 3
                                  and abs(s["bbox"][1] - word["bbox"][1]) < 5), None)
                    if slash and word["text"].strip() in {"st", "kg", "nät"}:
                        units.add(word["text"].strip())
                        price_spans += [slash, word]
                if len(groupset) > 1 or len(units) > 1 or (groupset and units):
                    blockers.append("purchase_unit_or_group_ambiguous")
                elif groupset:
                    quantity = next(iter(groupset))
                    unit = "st"
                elif units:
                    unit = next(iter(units))
                else:
                    blockers.append("purchase_unit_missing")
                labels = [s for s in nearby if "Medlemspris" in s["text"]]
                member = bool(labels)
                condition_used.update(s["id"] for s in labels)
                price_spans += [
                    s
                    for s in nearby
                    if re.fullmatch(r"(\d+ för|/(st|kg|nät)|Medlemspris)", s["text"].strip())
                ]
            ads.append(
                {
                    "page": page["page"],
                    "ad": len(ads) + 1,
                    "title": title["text"].strip().rstrip("."),
                    "body": text,
                    "bbox": [
                        left,
                        previous_y,
                        right,
                        max([title["bbox"][3], *[s["bbox"][3] for s in body]]),
                    ],
                    "text_spans": [title, *body],
                    "price_spans": price_spans,
                    "purchase_price": str(amount) if amount is not None else None,
                    "sale_unit": unit,
                    "required_packages": quantity,
                    "member_only": member,
                    "valid_from": str(start),
                    "valid_to": str(end),
                    "blockers": blockers,
                }
            )
    unassigned_conditions = [s["id"] for s in conditions if s["id"] not in condition_used]
    linked = {s["id"] for a in ads for s in a["text_spans"]}
    unassigned_critical = [
        s["id"]
        for s in spans
        if s["id"] not in linked
        and s["size"] >= 7
        and re.search(r"\bMax\s+\d|\bpant\b|aktiver|personlig|kupong", s["text"], re.IGNORECASE)
    ]
    if unassigned_conditions:
        for ad in ads:
            ad["blockers"].append("unassigned_page_membership_condition")
    if unassigned_critical:
        for ad in ads:
            ad["blockers"].append("unassigned_page_critical_condition")
    return ads, {
        "unclassified_price_spans": [p["id"] for p in prices if p["id"] not in used],
        "unassigned_condition_spans": unassigned_conditions + unassigned_critical,
        "detected_text_ads": len(ads),
        "advertisement_completeness": "unknown_nontext_content_not_interpreted",
    }


_NUMBER = r"\d+(?:[.,]\d+)?"
_MASS = {"kg": ("g", 1000), "g": ("g", 1), "ml": ("ml", 1), "cl": ("ml", 10), "liter": ("ml", 1000)}
_AMOUNT = re.compile(rf"(?<![\d,.–-])(?:(ca)\s+)?(?:(\d+)\s*[x×]\s*)?({_NUMBER})(?:\s*[-–]\s*({_NUMBER}))?\s*(kg|g|ml|cl|liter)\b",
                     re.IGNORECASE)
_COMPARISON = re.compile(r"Jfr-pris\s+(\d+(?:[,:.]\d+)?(?::-)?)(?:\s*[-–]\s*(\d+(?:[,:.]\d+)?(?::-)?))?\s*/(kg|liter|st)\b")
_ORDINARY = re.compile(r"(?:Ord\. pris|Tidigare lägsta priss?)\s+(?:från\s+)?(\d+(?:[,:.]\d+)?(?::-)?)/(st|kg)\b")
# "Gäller ej laktosfri." names kinds of the food. A day, a shop or a card is another matter.
_ONLY = re.compile(r"Gäller (ej|endast) ([A-Za-zÅÄÖåäö ,-]+?)\.")
_OTHER_CONDITION = re.compile(r"dag\b|helg|butik|kort|medlem|köp|kund|online|förköp|så länge", re.IGNORECASE)
# Foods in ml that are never sold as drinks in a container with a deposit.
_NO_DRINK = re.compile(r"sås\b|glass\b|visp|grädd|majonnäs|dressing|olja\b|vinäger|yoghurt|\bfil\b|filmjölk|soppa|buljong|fond\b|soja\b",
                       re.IGNORECASE)


def _purchase(ad):
    """(package, unit, purchase terms, price basis) for one advertisement; adds to ``ad["blockers"]``.

    What the advertisement leaves open stays open in the terms: a choice between kinds, a deposit,
    or how a food sold by weight is packed. Such a price is shown and never planned with."""
    text, title, blockers, sale = ad["body"], ad["title"], ad["blockers"], ad["sale_unit"]
    price = Decimal(ad["purchase_price"]) if ad["purchase_price"] else None
    required = ad["required_packages"]
    only = _ONLY.search(text)
    if only and _OTHER_CONDITION.search(only[2]):
        only = None
    conditions = text.replace(only[0], "") if only else text
    if re.search(r"Gäller|endast|aktiver|personlig|kupong", conditions, re.IGNORECASE):
        blockers.append("additional_condition_requires_review")
    ad["name"] = f"{title} ({only[1]} {only[2].strip()})" if only else title
    open_choice = bool(only or re.search(r"Välj mellan|olika sorter|Ord\. pris från \d", text, re.IGNORECASE) or "/" in title)
    ad["resolved_variant"] = not open_choice
    produce = bool(re.search(r"\bKlass \d\b", text))

    amounts = list(_AMOUNT.finditer(_COMPARISON.sub("", text)))
    found = amounts[0] if amounts else None
    ad["package_text"] = found[0] if found else None
    low = high = unit = None
    if found:
        unit, factor = _MASS[found[5].lower()]
        low, high = (Decimal(found[n].replace(",", ".")) * factor if found[n] else None for n in (3, 4))
    exact = bool(found and not (found[1] or found[2] or high) and len({m[0] for m in amounts}) == 1)
    drained = bool(re.search(r"utan (?:spad|lag)\b", text))

    limit = re.search(r"Max\s+(\d+)\s+(st|köp)/hushåll", text, re.IGNORECASE)
    count = int(limit[1]) if limit else None
    if "Max" in text and not limit:
        blockers.append("purchase_limit_unparsed")
    elif limit and required > 1 and limit[2].lower() == "st":
        if count % required:
            blockers.append("purchase_limit_unparsed")
        count //= required  # The limit of an offer "3 för" counts how many times it is given.
    ad["purchase_limit"] = count

    # The printed comparison price shows that the price stands beside its own product.
    comparison = _COMPARISON.search(text)
    checked = False
    if comparison and price and sale == "kg":
        checked = comparison[3] == "kg" and _money(comparison[1]) == price
        if not checked:
            blockers.append("printed_weight_rate_conflict")
    elif comparison and price and not drained and not (found and found[2]):
        if comparison[3] == "st":
            pieces = re.search(r"\b(\d+)-pack\b", title) or re.search(r"\b(\d+)(?:\s*[-–]\s*(\d+))?\s*stycken\b", text)
            sizes = [Decimal(n) for n in pieces.groups() if n] if pieces else []
        else:
            sizes = [n / 1000 for n in (low, high) if n]
        printed = [_money(comparison[n]) for n in (1, 2) if comparison[n]]
        computed = sorted(price / required / size for size in sizes)
        if len(computed) == len(printed):
            checked = all(abs(a - b) <= Decimal(".02") for a, b in zip(computed, sorted(printed), strict=True))
            if not checked:
                blockers.append("printed_comparison_conflicts_with_purchase")
    ordinary = _ORDINARY.search(text)
    if ordinary and price and ordinary[2] == (sale if sale == "kg" else "st"):
        if _money(ordinary[1]) < price / required:
            blockers.append("printed_ordinary_price_below_campaign")
        elif found:
            checked = True
    if not checked and not (sale == "kg" or produce or drained and comparison or comparison and found and found[2]):
        blockers.append("independent_price_package_check_unavailable")

    if "pant" in text.lower():
        deposit = "unknown"
    elif unit == "ml" and not _NO_DRINK.search(title):
        deposit = "not_stated"
    else:
        deposit = "not_applicable"
    terms = {"identity_scope": "campaign_group" if open_choice else "product",
             "variant_selection": "required" if open_choice else "resolved", "complete_group_size": required,
             "exclusions": (only[2].strip(),) if only and only[1].lower() == "ej" else (),
             "deposit_status": deposit, "limit_scope": "household_campaign" if limit else "offer"}
    if sale == "kg":
        if found and unit == "g" and (found[1] or high):
            weights = ({"minimum_package_g": float(low), "maximum_package_g": float(high)} if high
                       else {"approximate_package_g": float(low)})
            return None, None, {**terms, **weights, "purchase_form": "variable_package",
                                "quantity_basis": "source_interval" if high else "source_approximation"}, "kg"
        if re.search(r"\blösvikt\b", text, re.IGNORECASE) or produce:
            return None, None, {**terms, "purchase_form": "loose_weight", "quantity_basis": "requirement"}, "kg"
        return None, None, {**terms, "purchase_form": "unresolved", "quantity_basis": "unknown"}, "kg"
    if sale not in {"st", "nät"}:
        blockers.append("weight_price_not_supported_for_concrete_purchase")
        return None, None, None, "package"
    if exact and not drained:
        return low, unit, {**terms, "purchase_form": "fixed_package",
                           "quantity_basis": "unknown" if open_choice else "source_exact"}, "package"
    if produce and (not found or found[1]):
        return Decimal(1), "st", {**terms, "purchase_form": "piece", "quantity_basis": "source_exact"}, "package"
    if not found and not re.search(r"\bstycken\b", text):
        blockers.append("fixed_package_unverified")
    if open_choice and not drained:
        return None, None, {**terms, "purchase_form": "fixed_package", "quantity_basis": "unknown"}, "package"
    return None, None, {**terms, "purchase_form": "unresolved", "quantity_basis": "unknown"}, "package"


def parse_pdf(document, store, reference):
    metadata, pages = read_layout(document.payload)
    try:
        start, end = bound_period(metadata, pages, store, document)
        if len(pages) != store.source_fields.get("pdf_pages"):
            raise ValueError("document page count disagrees with retained source")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return ProductParseResult(
            failures=[
                ParseFailure(
                    raw_record_reference=reference,
                    error_code="schema_changed",
                    error_message=str(exc),
                    parser_version=PARSER,
                )
            ]
        ), {"shared_blocker": str(exc), "pages": []}
    products = []
    report = {
        "document_sha256": document.payload_hash,
        "observed_at": document.fetched_at.isoformat(),
        "store_id": store.external_id,
        "source_url": document.url,
        "metadata": metadata,
        "valid_from": str(start),
        "valid_to": str(end),
        "pages": [],
        "complete": False,
    }
    shared_text = [
        {"page": p["page"], **s}
        for p in pages
        for s in p["spans"]
        if "hushåll och kan enbart" in s["text"]
        or "Lokala avvikelser" in s["text"]
        or "Våra erbjudanden för" in s["text"]
        or (s["bbox"][1] < 190 and "Gäller endast" in s["text"])
    ]
    for page in pages:
        ads, status = page_ads(page, start, end)
        for ad in ads:
            text = ad["body"]
            title = ad["title"]
            blockers = ad["blockers"]
            package, unit, terms, basis = _purchase(ad)
            ad["reference_prices"] = re.findall(
                r"(?:Ord\. pris|Tidigare lägsta pris)[^.]*?(?:/st\.|/kg\.|/liter\.)", text
            )
            ad["comparison_text"] = re.findall(r"Jfr-pris[^.]*\.", text)
            ad["package_quantity"] = str(package) if package else None
            ad["package_unit"] = unit
            terms_data = None
            if not blockers:
                terms_data = PurchaseTerms(
                    source_reference=f"{reference}#page={ad['page']}&ad={ad['ad']}", **terms).model_dump(mode="json")
            deposit = (terms or {}).get("deposit_status", "not_applicable")
            ad["deposit_status"] = ("unknown" if deposit != "not_applicable" else "not_indicated_nonbeverage_solid")
            # The shops share one leaflet and one limit per household, so the same advertisement
            # is the same campaign whichever shop's copy it was read from.
            campaign = hashlib.sha256("|".join(str(v) for v in (title, text, *(ad[k] for k in (
                "purchase_price", "required_packages", "member_only", "valid_from", "valid_to")))).encode()).hexdigest()
            ad["blockers"] = sorted(set(blockers))
            identity = f"pdf:{document.payload_hash}:p{ad['page']}:ad{ad['ad']}"
            ad["source_product_id"] = identity
            ad["status"] = "blocked" if ad["blockers"] else "extracted_qualified"
            payload = {
                "policy": POLICY,
                "document_sha256": document.payload_hash,
                "source_url": document.url,
                "observed_at": document.fetched_at.isoformat(),
                "page": ad["page"],
                "ad": ad["ad"],
                "price_role": "member_purchase" if ad["member_only"] else "campaign_purchase",
                "advertisement": ad,
                "shared_text": shared_text,
                "price_contract_id": f"coop:household:xtra:{campaign}",
                **({"purchase_terms": terms_data, "price_basis_unit": basis} if terms_data else {}),
                **({"deposit_unknown": True} if terms_data and deposit == "unknown" else {}),
            }
            offers = (
                ()
                if not ad["purchase_price"]
                else (
                    SourceOffer(
                        external_id=identity,
                        type="multibuy"
                        if ad["required_packages"] > 1
                        else "member_price"
                        if ad["member_only"]
                        else "sale_price",
                        price=ad["purchase_price"],
                        quantity=ad["required_packages"] if ad["required_packages"] > 1 else None,
                        member_only=ad["member_only"],
                        max_quantity=ad["purchase_limit"],
                        valid_from=ad["valid_from"],
                        valid_to=ad["valid_to"],
                        description=title + "; " + text,
                        source_payload=payload,
                    ),
                )
            )
            products.append(
                SourceProduct(
                    chain="coop",
                    store_external_id=store.external_id,
                    external_product_id=identity,
                    name=ad["name"],
                    brand=text.split(".")[0] if text else None,
                    package_text=ad["package_text"],
                    package_quantity=package,
                    package_unit=unit,
                    sale_unit="st" if ad["sale_unit"] == "nät" else ad["sale_unit"],
                    offers=offers,
                    raw_reference=f"{reference}#page={ad['page']}&ad={ad['ad']}",
                    fetched_at=document.fetched_at,
                    basket_type="VIKT" if terms_data and terms["purchase_form"] == "loose_weight" else "ST",
                    average_weight_kg=(Decimal(str(terms.get("approximate_package_g") or terms["minimum_package_g"])) / 1000
                                       if terms_data and terms["purchase_form"] == "variable_package" else None),
                    source_fields={
                        "coop_physical_policy": POLICY,
                        "verified_store_scope": True,
                        **({'purchase_terms':terms_data} if terms_data else {}),
                        "variant_count": 1 if ad["resolved_variant"] else None,
                        "source_variant_id": identity,
                        "purchase_blockers": ad["blockers"],
                        "pdf_text_evidence": {
                            "document_sha256": document.payload_hash,
                            "page": ad["page"],
                            "ad": ad["ad"],
                        },
                    },
                )
            )
        report["pages"].append({"page": page["page"], **status, "ads": ads})
    return ProductParseResult(products=products), report


def row_evidence_matches(product, store):
    """Do not let the text-policy marker stand in for a bound price contract."""
    try:
        offer = product.offers[0]
        payload = offer.source_payload
        ad = payload["advertisement"]
        digest = store.source_fields["pdf_sha256"]
        return (
            len(product.offers) == 1
            and payload["policy"] == POLICY
            and payload["document_sha256"] == digest
            and payload["source_url"] == store.source_fields["offers_url"]
            and payload["observed_at"]
            == product.fetched_at.isoformat()
            == store.source_fields["pdf_observed_at"]
            and product.external_product_id == f"pdf:{digest}:p{ad['page']}:ad{ad['ad']}"
            and offer.external_id == product.external_product_id
            and product.name == ad.get("name", ad["title"])
            and bool(ad["text_spans"])
            and bool(ad["price_spans"])
            and not ad["blockers"]
            and offer.price == Decimal(ad["purchase_price"])
            and product.package_quantity == (Decimal(ad["package_quantity"]) if ad['package_quantity'] else None)
            and product.package_unit == ad["package_unit"]
            and offer.member_only == ad["member_only"]
            and (offer.quantity or 1) == ad["required_packages"]
            and offer.max_quantity == ad["purchase_limit"]
            and str(offer.valid_from) == ad["valid_from"]
            and str(offer.valid_to) == ad["valid_to"]
            and (not product.source_fields.get('purchase_terms')
                 or offer.source_payload.get('purchase_terms') == product.source_fields['purchase_terms'])
        )
    except (KeyError, TypeError, ValueError, IndexError):
        return False


class XtraTextOfferConnector(CoopRowApprovedOfferConnector):
    """Same collector/OWN contract, isolated retained PDF transport."""

    parser_version = PARSER
    connector_version = "xtra-pdf-text-v1"

    def __init__(self, *, store, locator, offers):
        self.store, self.locator, self.offers = store, locator, offers
        self.row_acceptance = None

    def catalog_eligible(self, store):
        return (
            store.source_fields.get("offer_policy") == POLICY
            and store.source_fields.get("concept") == "X:-tra"
        )

    def parse_catalog(self, raw, references, store):
        from grocery_data.app.services.offer_rows import qualify_rows

        if len(raw.documents) != 1:
            raise ValueError("one source PDF required per bounded document import")
        self.extracted, self.layout_report = parse_pdf(raw.documents[0], store, references[0])
        result, self.row_acceptance = qualify_rows(
            self.extracted, store=store, observed_at=raw.documents[0].fetched_at
        )
        return result
