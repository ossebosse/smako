"""Approximate ordinary prices for a Hemköp shop from the nearby shop the owner has approved.

The other shop's collected range gives name, package and ordinary price, never
its campaigns. Every such row says whose price it is (``approximate_from``).
What the shop itself shows wins: an article with an ordinary price of its own,
or with a campaign that is not below the borrowed price, is not borrowed. A
source that cannot be read leaves only this shop without ordinary prices.
"""
from __future__ import annotations

import pickle
import sqlite3
import zlib
from contextlib import closing
from pathlib import Path

from app.errors import PriceProviderError
from app.models import Store
from app.providers.base import GroceryPriceProvider
from app.providers.federated import FederatedGroceryPriceProvider

from grocery_data.app.domain.hemkop_nearby_base import POLICY_VERSION, borrowed

ARTICLES = "hemkop:public-product"


def _own_prices(products) -> dict[str, float]:
    """{article: what the shop itself shows for one package}; 0 for an ordinary price, which always wins."""
    found: dict[str, float] = {}
    for product in products:
        source = product.source_provenance
        if not source or source.retailer_id_namespace != ARTICLES or not source.retailer_product_id:
            continue
        shown = [0.0] if product.price is not None else [
            offer.price / offer.required_packages for offer in product.offers if offer.price_basis_unit == "package"]
        if shown:
            article = source.retailer_product_id
            found[article] = min(*shown, found.get(article, shown[0]))
    return found


class HemkopNearbyBaseProvider(GroceryPriceProvider):
    source_name = "hemkop-nearby-base"
    attribution_text = "Ungefärliga ordinarie priser från en närliggande Hemköpsbutik"

    def __init__(self, base, own, *, database: Path, shops: dict):
        super().__init__(use_member_prices=False)
        self.base, self.own, self.database = base, own, database
        self.shops, self.sources = shops, borrowed(shops)
        self.stores, self._packed, self.diagnostics = {}, {}, {}
        self._unpacked = (None, [])
        self._baseline_ids: set[str] = set()
        self._loaded = False

    async def _source(self, nearby):
        """The other shop's ordinary prices with their article numbers, from the build's closed database."""
        found = await self.own.exact_store_catalogue("hemkop", nearby.shop, city=nearby.city)
        if len(found) != 1:
            raise PriceProviderError("the nearby shop's range is missing or ambiguous")
        source = found[0]
        lineage = source.source_provenance
        if not lineage or lineage.source_provider != "own" or lineage.provider_store_id != nearby.shop:
            raise PriceProviderError("the nearby shop's range lacks exact lineage")
        with closing(sqlite3.connect(Path(self.database).resolve().as_uri() + "?mode=ro", uri=True)) as db:
            articles = dict(db.execute("SELECT id, external_product_id FROM products WHERE catalog_snapshot_id=?",
                                       (lineage.source_snapshot_id,)))
        rows = await self.own.get_store_products(source.store_id)
        self.own.release_products()
        ordinary = []
        for product in rows:
            seen = product.source_provenance
            if product.price is None or product.price <= 0:
                continue
            if (product.store_id != source.store_id or product.chain != "hemkop" or not seen
                    or seen.source_channel != "catalog" or seen.source_snapshot_id != lineage.source_snapshot_id
                    or product.product_id not in articles):
                raise PriceProviderError("the nearby shop's rows changed lineage")
            ordinary.append((articles[product.product_id], product))
        if not ordinary:
            raise PriceProviderError("the nearby shop has no ordinary prices")
        return lineage, ordinary

    def _place(self, identity, stores):
        """The shop as the list already knows it from its campaigns, otherwise as Hemköp's register states it."""
        known = [s for s in stores if (s.chain or "").casefold() == "hemkop"
                 and identity in (s.physical_store_external_id, s.source_store_id)]
        if any(s.coverage != "offers_only" for s in known):
            return None  # It has a range of its own now.
        if len(known) > 1:
            raise PriceProviderError("ambiguous Hemköp shop")
        if known:
            return known[0]
        official = self.shops[identity]
        shop = Store(store_id="own:hemkop:" + identity, chain="hemkop", name=official.name, city=official.city,
                     address=official.address, postal_code="".join((official.postal_code or "").split()) or None,
                     latitude=official.latitude, longitude=official.longitude, physical_store_external_id=identity,
                     source_store_id=identity, price_context_type="physical_store")
        return shop.model_copy(update={"store_id": FederatedGroceryPriceProvider._context_id(shop)})

    async def find_stores(self, postal_code):
        stores = await self.base.find_stores(postal_code)
        self._baseline_ids = {s.store_id for s in stores}
        if not self._loaded:
            self._loaded = True
            for identity, nearby in self.sources.items():
                try:
                    await self._borrow(identity, nearby, stores)
                except (PriceProviderError, OSError, sqlite3.Error, ValueError, TypeError) as exc:
                    self.diagnostics[identity] = {"status": "source_unavailable", "source": nearby.shop,
                                                  "reason": str(exc)[:200] or type(exc).__name__}
        return [*(s for s in stores if s.store_id not in self.stores), *self.stores.values()]

    async def _borrow(self, identity, nearby, stores):
        shop = self._place(identity, stores)
        if shop is None:
            self.diagnostics[identity] = {"status": "has_its_own_range", "source": nearby.shop}
            return
        lineage, ordinary = await self._source(nearby)
        shown = _own_prices(await self.base.get_store_products(shop.store_id)) if shop.store_id in self._baseline_ids else {}
        rows = [product.model_copy(update={
            "store_id": shop.store_id, "store_name": shop.name, "price_context_type": "physical_store",
            "effective_price": product.price, "sale_price": product.price,
            "piece_price": product.price if str(product.sale_model) == "sold_by_piece" else product.piece_price,
            "member_price": None, "offers": [], "promotion_groups": (), "purchase_terms": None,
            "conditional_price_signal": False, "conditional_variant_choice": False,
            "source_provenance": product.source_provenance.model_copy(update={
                "store_id": shop.store_id, "store_name": shop.name, "provider_store_id": nearby.shop,
                "source_role": "basket", "approximate_from": nearby.name}),
        }) for article, product in ordinary if article not in shown or 0 < shown[article] < product.price]
        self._packed[shop.store_id] = zlib.compress(pickle.dumps(rows, protocol=5), 1)
        self.stores[shop.store_id] = shop.model_copy(update={
            "coverage": "full_online_catalog", "tier": "full_online_catalog", "price_semantics": "online_price",
            "price_label": f"Ungefärligt pris från {nearby.name}",
            "confirmed_at": lineage.source_observed_at.isoformat(),
            "source_provenance": lineage.model_copy(update={
                "store_id": shop.store_id, "store_name": shop.name, "source_role": "basket",
                "approximate_from": nearby.name})})
        self.diagnostics[identity] = {"status": "assigned", "source": nearby.shop, "prices": len(rows),
                                      "left_out_for_the_shops_own": len(ordinary) - len(rows),
                                      "source_snapshot_id": lineage.source_snapshot_id,
                                      "source_observed_at": lineage.source_observed_at.isoformat()}

    def products_of(self, store_id):
        if self._unpacked[0] != store_id:
            packed = self._packed.get(store_id)
            if packed is None:
                return []
            self._unpacked = (store_id, pickle.loads(zlib.decompress(packed)))  # our own rows, packed above
        return self._unpacked[1]

    def release_products(self):
        self._unpacked = (None, [])

    async def search_products(self, query, store_ids):
        known = [s for s in store_ids if s in self._baseline_ids]
        rows = await self.base.search_products(query, known) if known else []
        return [*rows, *(p for s in store_ids for p in self.products_of(s))]

    async def get_store_products(self, store_id):
        rows = await self.base.get_store_products(store_id) if store_id in self._baseline_ids else []
        return [*rows, *self.products_of(store_id)]

    async def get_offers(self, store_id):
        return await self.base.get_offers(store_id) if store_id in self._baseline_ids else []

    def report(self):
        return {**self.base.report(), "hemkop_nearby_base": {"policy": POLICY_VERSION, "shops": self.diagnostics}}

    async def aclose(self):
        await self.base.aclose()
