"""Apply the owner's explicit Coop base-price assignments in normal builds.

The existing OWN catalogue supplies ordinary prices and immutable lineage.
Physical campaigns continue through the ordinary municipal offer provider.
Skåne: Coop Online Syd (730400) prices the Stora Coop stores; any gap fails the
build as before. Elsewhere: each store's own webshop, or the area's webshop named
for exactly that store; a webshop without a usable catalogue leaves only its
stores without base prices (reported), never another store's prices.
"""

import pickle
import zlib

from app.errors import PriceProviderError
from app.models import Store
from app.providers.base import GroceryPriceProvider
from app.providers.coop_municipality_offers import approved_inventory
from app.providers.federated import FederatedGroceryPriceProvider

from grocery_data.app.domain.coop_syd_base import (
    SOURCE_CONTEXT_ID,
    assignments,
    policy_version,
)

_SYD_LOOKUP_POSTAL_CODE = "22660"


def assigned_stores(inventory):
    code = inventory.get("area", {}).get("municipality_code")
    expected = assignments(code)
    if not expected:
        return {}
    approved = approved_inventory(inventory, include_xtra=True)
    result = {}
    for identity, (ledger, _source) in expected.items():
        if identity not in approved:
            continue
        store = approved[identity]
        fields = store["source_fields"]
        if (fields.get("ledger_account_number") != ledger
                or fields.get("source_id_namespace") != "coop-public-store-registry"):
            raise ValueError("Stora Coop base-price assignment identity changed")
        result[identity] = store
    return result


class CoopSydBaseProvider(GroceryPriceProvider):
    source_name = "stora-coop-syd-base"
    attribution_text = "Stora Coop med Coops ordinarie priser i Skåne"

    def __init__(self, base, own, *, inventory):
        super().__init__(use_member_prices=False)
        self.base, self.own = base, own
        code = inventory.get("area", {}).get("municipality_code")
        self.policy = policy_version(code)
        self.sources = {identity: source for identity, (_ledger, source)
                        in assignments(code).items()}
        self.targets = assigned_stores(inventory)
        # A webshop's whole range per shop, packed: as objects Stockholm's six
        # stayed in memory for the whole build. One shop is unpacked at a time.
        self.stores, self._packed = {}, {}
        self._unpacked = (None, [])
        self.diagnostics = {}
        self._loaded = False

    def products_of(self, store_id):
        if self._unpacked[0] != store_id:
            self._unpacked = (None, [])
            packed = self._packed.get(store_id)
            if packed is None:
                return []
            self._unpacked = (store_id, pickle.loads(zlib.decompress(packed)))  # our own rows, packed below
        return self._unpacked[1]

    def release_products(self):
        self._unpacked = (None, [])

    async def _source_rows(self, context_id, city):
        """The exact OWN online context and its qualified ordinary prices."""

        label = "Coop Online Syd" if context_id == SOURCE_CONTEXT_ID else f"Coop online {context_id}"
        # Reads the frozen OWN database, never another retailer or network.
        if context_id == SOURCE_CONTEXT_ID:
            # Its existing verified pickup service area.
            sources = await self.own.find_stores(_SYD_LOOKUP_POSTAL_CODE)
        else:
            # A store's own webshop has no pickup link; only its exact ID counts.
            sources = await self.own.exact_online_context("coop", context_id, city=city)
        sources = [s for s in sources if s.chain == "coop"
                   and s.source_store_id == context_id
                   and s.price_context_type == "online_fulfillment"
                   and s.coverage == "full_online_catalog"]
        if len(sources) != 1:
            raise PriceProviderError(f"{label} base source is unavailable or ambiguous")
        source = sources[0]
        lineage = source.source_provenance
        if (not lineage or lineage.source_provider != "own"
                or lineage.provider_store_id != context_id):
            raise PriceProviderError(f"{label} base source lacks exact lineage")
        rows = await self.own.get_store_products(source.store_id)
        self.own.release_products()  # a whole range; its next reader reads it again
        ordinary = []
        for product in rows:
            if product.price is None or product.price <= 0:
                continue
            provenance = product.source_provenance
            # OWN catalog rows use the verified local StoreModel ID;
            # store discovery supplies its exact public context mapping.
            if (product.store_id != source.store_id or product.chain != "coop"
                    or not provenance or provenance.source_provider != "own"
                    or provenance.source_channel != "catalog"
                    or provenance.provider_store_id not in {context_id, source.store_id}
                    or provenance.source_snapshot_id != lineage.source_snapshot_id):
                raise PriceProviderError(f"{label} product lineage changed")
            ordinary.append(product)
        if not ordinary:
            raise PriceProviderError(f"{label} has no qualified ordinary prices")
        return source, lineage, ordinary

    async def find_stores(self, postal_code):
        baseline = await self.base.find_stores(postal_code)
        self._baseline_ids = {s.store_id for s in baseline}
        if not self.targets:
            return baseline
        if not self._loaded:
            loaded = {}
            waiting = list(self.targets)
            for identity, official in self.targets.items():
                context_id = self.sources[identity]
                waiting.remove(identity)
                if context_id == SOURCE_CONTEXT_ID:
                    if context_id not in loaded:
                        loaded[context_id] = await self._source_rows(
                            context_id, None)
                elif context_id not in loaded:
                    try:
                        loaded[context_id] = await self._source_rows(
                            context_id, official["city"])
                    except PriceProviderError as exc:
                        self.diagnostics[identity] = {
                            "context_id": None, "source_context_id": context_id,
                            "base_products": 0, "status": "source_unavailable",
                            "reason": str(exc),
                        }
                        continue
                source, lineage, ordinary = loaded[context_id]
                matches = [s for s in baseline if s.chain == "coop"
                           and s.price_context_type == "physical_store"
                           and s.physical_store_external_id == identity]
                if len(matches) > 1:
                    raise PriceProviderError("Ambiguous Stora Coop destination")
                target = matches[0] if matches else Store(
                    store_id="own:coop:" + identity, chain="coop", name=official["name"],
                    city=official["city"], address=official["address"],
                    postal_code=official["postal_code"], latitude=official.get("latitude"),
                    longitude=official.get("longitude"), physical_store_external_id=identity,
                    source_store_id=identity, price_context_type="physical_store",
                )
                if (target.address != official["address"]
                        or target.postal_code != official["postal_code"]
                        or target.city.casefold() != official["city"].casefold()):
                    raise PriceProviderError("Stora Coop destination identity changed")
                context = (target.store_id if matches else
                           FederatedGroceryPriceProvider._context_id(target))
                provenance = lineage.model_copy(update={
                    "store_id": context, "source_role": "owner_assigned_base_price",
                })
                self.stores[context] = target.model_copy(update={
                    "store_id": context, "coverage": "full_online_catalog",
                    "tier": "full_online_catalog", "price_semantics": "online_price",
                    "price_label": "Ordinarie pris",
                    "confirmed_at": lineage.source_observed_at.isoformat(),
                    "source_provenance": provenance,
                })
                projected = [p.model_copy(update={
                    "product_id": p.product_id + ":stora-syd:" + identity,
                    "store_id": context, "store_name": target.name,
                    "price_context_type": "physical_store", "coverage": "full_online_catalog",
                    "price": p.price, "effective_price": p.price, "sale_price": p.price,
                    "piece_price": p.price if str(p.sale_model) == "sold_by_piece" else p.piece_price,
                    "member_price": None, "offers": [], "promotion_groups": (),
                    "purchase_terms": None, "conditional_price_signal": False,
                    "conditional_variant_choice": False,
                    "source_provenance": p.source_provenance.model_copy(update={
                        "store_id": context, "source_role": "owner_assigned_base_price",
                        "provider_store_id": context_id,
                        "price_context": source.price_context_type,
                    }),
                }) for p in ordinary]
                self._packed[context] = zlib.compress(pickle.dumps(projected, protocol=5), 1)
                del projected
                self.diagnostics[identity] = {
                    "context_id": context, "base_products": len(ordinary),
                    "source_snapshot_id": lineage.source_snapshot_id,
                    "source_observed_at": lineage.source_observed_at.isoformat(),
                    **({} if context_id == SOURCE_CONTEXT_ID
                       else {"source_context_id": context_id, "status": "assigned"}),
                }
                del source, lineage, ordinary
                if context_id != SOURCE_CONTEXT_ID and context_id not in {self.sources[other] for other in waiting}:
                    del loaded[context_id]  # priced its last shop
            self._loaded = True
        # Replace the metadata of the same physical checkout; no duplicate shop.
        return [*(s for s in baseline if s.store_id not in self.stores),
                *self.stores.values()]

    async def search_products(self, query, store_ids):
        base_ids = [s for s in store_ids if s in self._baseline_ids]
        rows = await self.base.search_products(query, base_ids) if base_ids else []
        return [*rows, *(p for s in store_ids for p in self.products_of(s))]

    async def get_store_products(self, store_id):
        # New destinations can exist even when their weekly offer feed is empty.
        rows = await self.base.get_store_products(store_id) if store_id in self._baseline_ids else []
        return [*rows, *self.products_of(store_id)]

    async def get_offers(self, store_id):
        return await self.base.get_offers(store_id) if store_id in self._baseline_ids else []

    def report(self):
        return {**self.base.report(), "stora_coop_syd_base": {
            "policy": self.policy, "stores": self.diagnostics,
        }}

    async def aclose(self):
        await self.base.aclose()
