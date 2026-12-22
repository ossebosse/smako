"""Owner-approved base-price assignments; each source context keeps its identity.

Lund/Malmö (owner decision 2026-10-29): Coop Online Syd (730400) prices three
Stora Coop stores. Stockholm (owner decision 2026-12-21): each Coop store's own
webshop prices that same store. Its ledger account in Coop's public store
registry equals the online context ID.
"""

POLICY_VERSION = "stora-coop-syd-base-v1"
SOURCE_CONTEXT_ID = "730400"
# Exact public store identities, not name matching. Jägersro is registered as
# Coop Forum Jägersro in Coop's locator and as Stora Coop at Primat/Coop Östra.
TARGETS = {
    "1281": {"2696": "105760"},
    "1280": {"3850": "105810", "3853": "105860"},
}

OWN_WEBSHOP_POLICY_VERSION = "coop-own-webshop-base-v1"
# Physical store identity -> ledger account (= the store's own online context).
OWN_WEBSHOP_TARGETS = {
    "0180": {
        "3706": "016041",  # Coop Hagastaden
        "16170": "016170",  # Stora Coop Spånga
        "1958": "030500",  # Stora Coop Vinsta
        "2207": "035000",  # Coop Daglivs
        "657": "252700",  # Stora Coop Bromma
        "2275": "256600",  # Stora Coop Västberga
    },
}


def assignments(municipality_code: str | None) -> dict[str, tuple[str, str]]:
    """Physical store identity -> (ledger account, source online context)."""

    if municipality_code in TARGETS:
        return {
            identity: (ledger, SOURCE_CONTEXT_ID)
            for identity, ledger in TARGETS[municipality_code].items()
        }
    return {
        identity: (ledger, ledger)
        for identity, ledger in OWN_WEBSHOP_TARGETS.get(municipality_code or "", {}).items()
    }


def policy_version(municipality_code: str | None) -> str | None:
    if municipality_code in TARGETS:
        return POLICY_VERSION
    if municipality_code in OWN_WEBSHOP_TARGETS:
        return OWN_WEBSHOP_POLICY_VERSION
    return None
