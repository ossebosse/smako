"""A smaller webshop's own lowest number of products, for the collection queue only.

A chain's fixed minimum stops a list that has collapsed. It was measured in Malmö, so a
smaller shop elsewhere never got past it. A shop's size is accepted when two complete
traversals, the shop's latest, with every category, page and row accounted for, found nearly the same
number of products. Municipalities that are live keep their reviewed minimums.
"""
from __future__ import annotations

from sqlalchemy import select

from grocery_data.app.domain.raw import CatalogCompletion
from grocery_data.app.storage import session_scope
from grocery_data.app.storage.models import CatalogSnapshotModel

SMALLEST_SHOP = 3_000  # Below this a list is never taken for a whole shop.
SAME_SIZE = 0.05
MARGIN = 0.9


def complete_size(metrics: dict | None, store_id: str) -> int | None:
    evidence = ((metrics or {}).get("catalog_completion") or {}).get(store_id)
    if not evidence:
        return None
    evidence = CatalogCompletion.model_validate(evidence)
    whole = evidence.has_exact_evidence and evidence.exact_evidence_reconciles and evidence.is_full_traversal
    return evidence.products_observed if whole else None


def measured_minimum(factory, *, chain: str, scope_key: str, store_id: str, default: int) -> int:
    """90 % of the shop's measured size when that is below ``default``, else ``default``."""
    with session_scope(factory) as session:
        rows = session.scalars(select(CatalogSnapshotModel.metrics).where(
            CatalogSnapshotModel.chain == chain, CatalogSnapshotModel.scope_key == scope_key,
            CatalogSnapshotModel.state.in_(("promoted", "rejected"))).order_by(CatalogSnapshotModel.created_at.desc()).limit(12)).all()
    # A fetch that broke off says nothing about the size, so it is passed over.
    sizes = [size for row in rows if (size := complete_size(row, store_id)) is not None][:2]
    if len(sizes) < 2 or min(sizes) < SMALLEST_SHOP or max(sizes) - min(sizes) > SAME_SIZE * max(sizes):
        return default
    return min(default, int(min(sizes) * MARGIN))
