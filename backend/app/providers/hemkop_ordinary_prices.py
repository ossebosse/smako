"""Ordinary prices a Hemköp shop without a collected range has shown beside its campaigns.

Owner decision 2026-12-29, as for ICA's campaign shops: the price stays after
the campaign and is replaced only by an actual source, that is a newer price
from the same shop or the shop's own range.
"""
from __future__ import annotations

from app.providers.ica_ordinary_prices import IcaOrdinaryPriceProvider

from grocery_data.app.services.hemkop_shown_prices import remembered


class HemkopOrdinaryPriceProvider(IcaOrdinaryPriceProvider):
    chain = "hemkop"
    source_name = "hemkop-campaign-ordinary-prices"
    attribution_text = "Hemköpsbutikernas egna ordinarie priser från deras kampanjer"

    def with_a_range(self, stores):
        # Hemköp's range is its web shop's price context, beside the shop's campaigns.
        return frozenset(identity for store in stores
                         if (store.chain or "").casefold() == "hemkop" and store.coverage != "offers_only"
                         for identity in (store.source_store_id, store.physical_store_external_id) if identity)

    def rows(self, places):
        return remembered(self.database, places)

    def retailer_identity(self, row):
        return {"retailer_product_id": row["article"], "retailer_id_namespace": "hemkop:public-product",
                "retailer_identity_source_sha256": row["source_sha256"]}
