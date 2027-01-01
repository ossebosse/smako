"""Coop's campaign service since December 2026, read from the same store page.

The page stopped calling /dke/offers/sorting-groups/{ledger} on 2026-12-09 and
now calls /viingx/offers/api/stores/{siteId}/offers. The site number is proven
by the store response the same page loads: it must name this store and ledger.

The response is kept as fetched (known fields only). ``as_sorting_groups``
expresses it in the earlier shape, so every existing price, date, limit and
variant rule in structured_offers.py applies unchanged.
"""
from __future__ import annotations

import re
from copy import copy
from urllib.parse import urlsplit

from grocery_data.app.domain.unreviewed_fields import shape

ITEM_NAMESPACE = "coop:material-number"
_HOST, _STORE_HOST = "external.api.coop.se", "proxy.api.coop.se"
_OFFER_KEYS = frozenset({
    "offerId", "articles", "brand", "categoryFilter", "contentAndTypeEnriched", "dealComparisionPriceEnriched",
    "dealRole", "description", "descriptionMedium", "discountType", "isPil", "leadingCategory", "mediaCode",
    "offerHeading", "offerLimitationText", "productArea", "productGroup", "productType", "recyclingInfo",
    "siteId", "priceTerm", "termStyle", "validityEnd", "validityStart", "weeks", "ageRestriction", "otherLogos",
    "offerRulesText", "nutritionCode", "environmentalCode"})
# The Keyhole label. On 2026-12-22 one of Stora Coop Lund's 84 offers had it (Coop's
# walnuts) and the page drew one "Nyckelhål" mark. Not a purchase condition. The service
# sends it as a list of codes. Any other value is unreviewed and holds back its own offer.
_NUTRITION_CODES = ("1", ["1"])
# The FSC label: on 2027-01-01 the baking chocolate in 128 shops had code 6, and the page printed
# "Märkt med FSC" on exactly those cards. Not a purchase condition.
_ENVIRONMENT_CODES = ("6", ["6"])
# A regional offer. It has no mediaCode, as it is in no leaflet, but the shop's own page prints it
# (nine shops, 27 offers on 2027-01-01).
_REGIONAL_ROLE = "REG"
_ARTICLE_KEYS = frozenset({"brand", "materialId", "onlineName", "unitOfMeasurement", "valueOfMeasurement"})
# Every reviewed offer has had these. One that lacks a field is held back, never guessed: a cheese
# without mediaCode (2026-12-26) and loose sweets without materialId (2026-12-28) each hid every
# campaign in three Göteborg shops. What proves the shop, the dates and the price stops the source.
_USUAL_OFFER = {"mediaCode": [], "dealRole": [], "isPil": False, "offerHeading": ""}
_USUAL_ARTICLE = ("materialId", "onlineName", "unitOfMeasurement", "valueOfMeasurement")
_TERM_KEYS = frozenset({"termStyle", "discountType", "unitOfMeasure", "quantityOfMeasure", "offerPrice",
                        "percentageOff", "steps"})
# "3 för 2, billigaste på köpet": kept as evidence, never priced (2026-12-17).
_BUY_X_PAY_Y = "buyXPayY"
_BUY_X_PAY_Y_KEYS = frozenset({"buyQuantityOfMeasure", "payQuantityOfMeasure", "claim"})
_STEP_KEYS = frozenset({"discountType", "quantityOfMeasure", "unitOfMeasure", "offerPrice", "comparisonPrice"})
_STYLES = {"discountPrice": "Discount Price", "regularPrice": "Regular Price",
           "percentageOff": "Percentage Off", "ladderDeal": "Ladder Deal"}
_DEALS = {"UNIT_DISCOUNT": "styckpris", "SET_DISCOUNT": "pris"}
# The page prints "Medlemspris" on exactly the offers with this role: 169 of
# 169 cards in three Lund shops on 2026-12-17. Each card is still compared.
_MEMBER_ROLE = "MF"


def offers_url(site_id):
    return f"https://{_HOST}/viingx/offers/api/stores/{site_id}/offers"


def is_offers_response(url):
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.hostname == _HOST
            and parts.path.startswith("/viingx/offers/api/stores/") and parts.path.endswith("/offers"))


def is_store_response(url, ledger):
    parts = urlsplit(url)
    return (bool(ledger) and parts.scheme == "https" and parts.hostname == _STORE_HOST
            and parts.path == f"/external/store/stores/{ledger}")


def is_evidence(evidence):
    return isinstance(evidence, dict) and is_offers_response(str(evidence.get("source_url") or ""))


def _known(value, allowed, where, ignored=()):
    if not isinstance(value, dict):
        raise ValueError(f"{where} requires schema review")  # noqa: TRY004 - reported as a schema change
    unknown = sorted(f"{where}.{k}" for k in set(value) - allowed - set(ignored))
    if unknown:
        raise ValueError("new public offer fields require schema review: " + ", ".join(unknown))
    return {k: v for k, v in value.items() if k in allowed}


def sanitized_response(payload):
    """Known fields only.

    An unknown field may be a purchase condition, so its own offer is held back
    (``unreviewedFields``, with the value to review) while the shop's other offers
    are used (owner decision 2026-12-22: one Keyhole label hid 84 offers). A changed
    response, category or known field still stops the shop.
    """
    def offer(value):
        unreviewed = []

        def _known(part, allowed, where, ignored=()):
            if not isinstance(part, dict):
                raise ValueError(f"{where} requires schema review")  # noqa: TRY004 - reported as a schema change
            unreviewed.extend({"field": f"{where}.{k}", "value": shape(part[k])}
                              for k in sorted(set(part) - allowed - set(ignored)))
            return {k: v for k, v in part.items() if k in allowed}

        row = _known(value, _OFFER_KEYS, "offer", ("imageURL",))
        row["articles"] = [_known(a, _ARTICLE_KEYS, "article", ("imageURL",)) for a in value["articles"]]
        term = row["priceTerm"] = _known(
            value["priceTerm"], _TERM_KEYS | _BUY_X_PAY_Y_KEYS
            if isinstance(value["priceTerm"], dict) and value["priceTerm"].get("termStyle") == _BUY_X_PAY_Y
            else _TERM_KEYS, "priceTerm")
        if "steps" in term:
            term["steps"] = [_known(s, _STEP_KEYS, "priceTerm.steps") for s in term["steps"]]
        code = row.get("nutritionCode")
        if code not in (None, [], *_NUTRITION_CODES):
            unreviewed.append({"field": "offer.nutritionCode", "value": shape(row.pop("nutritionCode"))})
        code = row.get("environmentalCode")
        if code not in (None, [], *_ENVIRONMENT_CODES):
            unreviewed.append({"field": "offer.environmentalCode", "value": shape(row.pop("environmentalCode"))})
        for field, empty in _USUAL_OFFER.items():
            if field not in row:
                row[field] = copy(empty)
                if field != "mediaCode" or _REGIONAL_ROLE not in (row.get("dealRole") or []):
                    unreviewed.append({"field": f"offer.{field}", "value": "missing"})
        # Goods without an article number, and a campaign that names no goods, are shown by their
        # printed name and never bound to a product (2026-12-26 and 2026-12-28, settled 2027-01-01).
        unreviewed.extend({"field": f"article.{field}", "value": "missing"}
                          for field in _USUAL_ARTICLE if field != "materialId" and any(field not in a for a in row["articles"]))
        for field in ("dealRole", "mediaCode"):
            if not isinstance(row[field], list) or not all(isinstance(v, str) for v in row[field]):
                raise ValueError(f"offer.{field} requires schema review")
        if unreviewed:
            row["unreviewedFields"] = [u for n, u in enumerate(unreviewed) if u not in unreviewed[:n]][:20]
        return row

    _known(payload, frozenset({"categories"}), "response")
    return {"categories": [
        {"name": c["name"], "count": c["count"], "offers": [offer(v) for v in c["offers"]]}
        for c in (_known(c, frozenset({"name", "count", "offers"}), "category") for c in payload["categories"])]}


def site_evidence(payload, url):
    parts = urlsplit(url)
    return {"source_url": f"https://{parts.hostname}{parts.path}",
            **{k: payload[k] for k in ("id", "siteId", "ledgerAccountNumber")}}


def source_matches(evidence, store):
    """The offers belong to the site that Coop's own store response names for this store."""
    site = evidence.get("site_evidence") or {}
    ledger = str(store.source_fields.get("ledger_account_number") or "")
    return (bool(ledger) and bool(site.get("siteId"))
            and is_store_response(str(site.get("source_url") or ""), ledger)
            and str(site.get("id")) == store.external_id
            and str(site.get("ledgerAccountNumber")) == ledger
            and evidence.get("source_url") == offers_url(site["siteId"]))


def is_empty(data):
    return (isinstance(data, dict) and isinstance(data.get("categories"), list)
            and all(isinstance(c, dict) and c.get("offers") == [] and type(c.get("count")) is int
                    and c["count"] == 0 for c in data["categories"]))


def _member(offer, card):
    """True/False when the role and the printed card agree, otherwise None (the row is held back)."""
    label = " ".join(str((card or {}).get("aria_label") or "").split())
    if " ".join(offer["offerHeading"].split()) not in label:
        return None
    member = _MEMBER_ROLE in offer["dealRole"]
    return member if member == ("medlemspris" in label.casefold()) else None


def _printed_as_price(offer, card):
    """The card of a "PIL" offer prints the price and no word of an offer or membership.

    1,405 of 1,405 in 317 shops on 2027-01-01 did, and no other offer: it is a price the shop
    advertises without a discount, with no condition left unsaid."""
    label = " ".join(str((card or {}).get("aria_label") or "").split()).casefold()
    return bool(re.search(r"\d kronor", label)) and not re.search(r"erbjudande|medlem|kupong|aktivera", label)


def _price(term, member):
    style = _STYLES.get(term.get("termStyle"))
    price = {"isMemberPrice": member, "termStyle": style, "unit": term.get("unitOfMeasure"),
             "dealType": _DEALS.get(term.get("discountType")),
             "isItemPriceDiscount": term.get("discountType") == "UNIT_DISCOUNT",
             "isPercentageDiscount": style == "Percentage Off"}
    if style is None:
        # A kind of offer nobody has reviewed: kept as evidence, never priced.
        price.update(termStyle="Buy X, Pay Y", claim=str(term.get("claim") or term.get("termStyle")))
    elif "steps" in term or style == "Ladder Deal":
        price["steps"] = [{"discountValue": s.get("offerPrice"), "quantity": s.get("quantityOfMeasure"),
                           "unit": s.get("unitOfMeasure"), "comparisonPrice": s.get("comparisonPrice"),
                           "dealType": _DEALS.get(s.get("discountType"))} for s in term.get("steps", [])]
    else:
        price.update(quantity=term["quantityOfMeasure"],
                     discountValue=term["percentageOff" if style == "Percentage Off" else "offerPrice"])
    return price


def _row(offer, card, ledger):
    if offer["termStyle"] != offer["priceTerm"]["termStyle"] or offer["discountType"] != offer["priceTerm"]["discountType"]:
        raise ValueError("offer and price term disagree")
    shared = {
        "campaignStartDate": offer["validityStart"], "campaignEndDate": offer["validityEnd"],
        "storeLedgerAccountNumber": ledger, "channelCodes": offer["mediaCode"],
        "roleDescriptions": offer["dealRole"], "eagId": offer["offerId"], "isPil": offer["isPil"],
        **({"printedAsPrice": True} if offer["isPil"] and _printed_as_price(offer, card) else {}),
        **({"regional": True} if not offer["mediaCode"] and _REGIONAL_ROLE in offer["dealRole"] else {}),
        **({"ageRestriction": offer["ageRestriction"]} if "ageRestriction" in offer else {}),
        **({"unreviewedFields": offer["unreviewedFields"]} if offer.get("unreviewedFields") else {}),
        "priceInformation": _price(offer["priceTerm"], _member(offer, card))}
    amount, text = offer.get("contentAndTypeEnriched"), offer.get("descriptionMedium")
    if str(amount or "").strip().rstrip(".").casefold() == "lösvikt":
        # Sold loose is now said in the amount field; the rules read it in the description.
        amount, text = "", f"{text or ''} Lösvikt.".strip()
    texts = {
        "title": offer["offerHeading"], "parentTitle": offer["offerHeading"],
        "description": text, "amountInformation": amount,
        "comparativePriceText": offer.get("dealComparisionPriceEnriched"),
        "dealOfferLimitText": offer.get("offerLimitationText"),
        # Any rule text holds back its own row, as before the new service.
        "dealOfferRulesText": offer.get("offerRulesText"),
        "recyclingInformationText": offer.get("recyclingInfo"),
        # This service states a limit only in offerLimitationText, which is checked word for word.
        "limitations": ["0"]}

    def variant(place, article):
        # Without a number the goods are kept as evidence and can never be bound to a product.
        number = article.get("materialId")
        amount_of = article.get("valueOfMeasurement")
        return {**shared, "id": f"{offer['siteId']}-{offer['offerId']}-{number or f'unnumbered{place}'}",
                "externalId": number or None,
                "content": {**texts, "brand": article.get("brand"), "onlineProductName": article.get("onlineName"),
                            "weightVolume": "" if amount_of is None else str(amount_of),
                            "netContentUnit": article.get("unitOfMeasurement")}}

    variants = [variant(n, a) for n, a in enumerate(offer["articles"], 1)]
    if not variants:
        # Counted and kept as evidence. Without an article number it can never be bound to a product.
        return {**shared, "id": f"{offer['siteId']}-{offer['offerId']}", "externalId": None,
                "content": {**texts, "brand": offer.get("brand")}, "clusterInteriorOffers": []}
    if len(variants) == 1:
        return {**variants[0], "clusterInteriorOffers": []}
    return {**shared, "id": f"{offer['siteId']}-{offer['offerId']}", "externalId": None,
            "content": {**texts, "brand": offer.get("brand")}, "clusterInteriorOffers": variants}


def as_sorting_groups(evidence, cards, *, ledger):
    categories = evidence["data"]["categories"]
    every = [c for c in categories if c["name"] == "Alla"]
    if len(every) != 1:
        raise ValueError("missing unique all-offers group")
    offers = every[0]["offers"]
    site = str(evidence["site_evidence"]["siteId"])
    if any(str(o["siteId"]) != site for c in categories for o in c["offers"]):
        raise ValueError("offer belongs to different physical store")
    # The page draws one card per offer in this order; percentages carry no price.
    shown = offers if len(cards) == len(offers) else [
        o for o in offers if o["priceTerm"].get("termStyle") in _STYLES.keys() - {"percentageOff"}]
    card_of = {o["offerId"]: card for o, card in zip(shown, cards, strict=False)}
    return {"sortingGroups": [
        {"id": "alla" if c["name"] == "Alla" else c["name"], "offerAmount": c["count"],
         "offers": [_row(o, card_of.get(o["offerId"]), ledger) for o in c["offers"]]} for c in categories]}
