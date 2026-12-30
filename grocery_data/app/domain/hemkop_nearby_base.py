"""A Hemköp shop without a range of its own that borrows another shop's ordinary prices.

Owner decision 2026-12-30: Hemköp Solna Centrum has no online range, and Hemköp
Sundbyberg's prices were the same for 47 of 48 goods. They are used as
approximate ordinary prices there, and only there. Another pair of shops needs
its own measurement and its own decision. The shop's own prices always win.
"""
from __future__ import annotations

from typing import NamedTuple

POLICY_VERSION = "hemkop-nearby-base-v1"


class NearbyShop(NamedTuple):
    shop: str  # Hemköp's own shop number, never a name match.
    name: str  # What the person reads beside the price.
    city: str


SOURCES = {"4138": NearbyShop("4168", "Hemköp Sundbyberg", "Sundbyberg")}


def borrowed(shops) -> dict[str, NearbyShop]:
    """{shop: where its approximate prices come from}, for those of ``shops`` that have such a source."""
    return {shop: SOURCES[shop] for shop in sorted(shops) if shop in SOURCES}
