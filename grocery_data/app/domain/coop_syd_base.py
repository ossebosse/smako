"""Owner-approved base-price assignments; each source context keeps its identity.

Skåne (owner decisions 2026-10-29 and 2026-11-17): Coop Online Syd (730400) prices
the Stora Coop stores there. Stockholm (owner decision 2026-12-21) and everywhere
else (2026-12-30): a Coop store with its own webshop has that webshop's ordinary
prices, and a Stora Coop without one has its area's.

``services/fixtures/coop_webshops.json`` names every shop, with what Coop itself says:
the store's ledger account in Coop's public store registry is its own webshop's id,
or Coop's pickup search names the webshop for the shop's exact address. It is written
by ``municipal_cli coop-webshops`` and read by a person; see docs/SCALE-PLAN.md.
Exact public store identities, not name matching. Jägersro is registered as Coop Forum
Jägersro in Coop's locator and as Stora Coop at Primat/Coop Östra.
"""
import json
from pathlib import Path

POLICY_VERSION = "stora-coop-syd-base-v1"
OWN_WEBSHOP_POLICY_VERSION = "coop-own-webshop-base-v1"
SOURCE_CONTEXT_ID = "730400"
TABLE_PATH = Path(__file__).parents[1] / "services/fixtures/coop_webshops.json"


def read_table(path: Path = TABLE_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# Municipality -> physical store identity -> (ledger account, source online context).
SHOPS: dict[str, dict[str, tuple[str, str]]] = {}
# Webshop -> the municipality whose shops it serves, and the pickup search that lists it.
WEBSHOP_MUNICIPALITY: dict[str, str] = {}
WEBSHOP_SEARCH: dict[str, str] = {}
for _row in read_table()["shops"]:
    _code, _source = _row["municipality_code"], _row["pickup_store_id"]
    SHOPS.setdefault(_code, {})[_row["store_id"]] = (_row["ledger_account_number"], _source)
    if _source != SOURCE_CONTEXT_ID:
        if WEBSHOP_MUNICIPALITY.setdefault(_source, _code) != _code:
            raise ValueError("a webshop is collected for one municipality only")
        WEBSHOP_SEARCH.setdefault(_source, _row["search"])


def assignments(municipality_code: str | None) -> dict[str, tuple[str, str]]:
    """Physical store identity -> (ledger account, source online context)."""

    return dict(SHOPS.get(municipality_code or "", {}))


def webshops(municipality_code: str | None) -> tuple[str, ...]:
    """The webshops to collect for a municipality. Coop Online Syd has its own job."""

    return tuple(sorted({source for _ledger, source in assignments(municipality_code).values()}
                        - {SOURCE_CONTEXT_ID}))


def policy_version(municipality_code: str | None) -> str | None:
    sources = {source for _ledger, source in assignments(municipality_code).values()}
    if SOURCE_CONTEXT_ID in sources:
        return POLICY_VERSION
    return OWN_WEBSHOP_POLICY_VERSION if sources else None
