"""Owner-approved base-price assignments; each source context keeps its identity.

Skåne (owner decisions 2026-10-29 and 2026-11-17): Coop Online Syd (730400) prices
the Stora Coop stores there. Stockholm (owner decision 2026-12-21): each Coop
store's own webshop prices that same store. Its ledger account in Coop's public
store registry equals the online context ID. Every other Stora Coop (owner
decision 2026-12-30): its own webshop, or the one that Coop's pickup search names
for that shop's exact address. Evidence shop by shop:
``connectors/coop/fixtures/stora_coop_webshops_2026_12_30.json``.
"""

POLICY_VERSION = "stora-coop-syd-base-v1"
SOURCE_CONTEXT_ID = "730400"
# Exact public store identities, not name matching. Jägersro is registered as
# Coop Forum Jägersro in Coop's locator and as Stora Coop at Primat/Coop Östra.
TARGETS = {
    "1281": {"2696": "105760"},
    "1280": {"3850": "105810", "3853": "105860"},
    "1283": {"3852": "105710", "3854": "105740"},  # Stora Coop Väla Hbg, Stora Coop Råå Hbg
    "1290": {"3759": "093300"},  # Stora Coop Härlöv
}

OWN_WEBSHOP_POLICY_VERSION = "coop-own-webshop-base-v1"
# Physical store identity -> ledger account (= the store's own online context).
OWN_WEBSHOP_TARGETS = {
    "0117": {
        "2814": "015400",  # Stora Coop Åkersberga
    },
    "0120": {
        "1927": "255400",  # Stora Coop Värmdö
    },
    "0123": {
        "15480": "015480",  # Stora Coop Barkarby
    },
    "0126": {
        "18": "015220",  # Stora Coop Stuvsta
        "28": "015350",  # Stora Coop Huddinge
    },
    "0127": {
        "3532": "015430",  # Stora Coop Tumba
    },
    "0136": {
        "636": "250400",  # Stora Coop Haninge
    },
    "0139": {
        "3498": "026810",  # Stora Coop Kungsängen
    },
    "0160": {
        "3719": "015470",  # Stora Coop Arninge
    },
    "0162": {
        "2703": "015700",  # Stora Coop Danderyd
    },
    "0163": {
        "2246": "255700",  # Stora Coop Häggvik
    },
    "0180": {
        "3706": "016041",  # Coop Hagastaden
        "16170": "016170",  # Stora Coop Spånga
        "1958": "030500",  # Stora Coop Vinsta
        "2207": "035000",  # Coop Daglivs
        "657": "252700",  # Stora Coop Bromma
        "2275": "256600",  # Stora Coop Västberga
    },
    "0181": {
        "640": "250800",  # Stora Coop Södertälje
    },
    "0182": {
        "89": "016141",  # Stora Coop Orminge
    },
    "0183": {
        "3147": "015810",  # Stora Coop Sundby Park
    },
    "0188": {
        "3478": "036968",  # Stora Coop Norrteljeporten
    },
    "0191": {
        "1954": "026000",  # Stora Coop Märsta
    },
    "0380": {
        "643": "251300",  # Stora Coop Boländerna
    },
    "0484": {
        "659": "253000",  # Stora Coop Eskilstuna
    },
    "0580": {
        "2303": "056010",  # Stora Coop Garnisonen Linköping
    },
    "0581": {
        "55030": "055030",  # Stora Coop Ingelsta
        "254": "056095",  # Stora Coop Risängen
    },
    "0680": {
        "3460": "072000",  # Stora Coop Jönköping
    },
    "0780": {
        "1929": "075800",  # Stora Coop Norremark
    },
    "0980": {
        "3225": "022500",  # Stora Coop Visby
    },
    "1380": {
        "3805": "105610",  # Stora Coop Halmstad
    },
    "1383": {
        "2677": "112000",  # Stora Coop Varberg
    },
    "1384": {
        "2278": "255900",  # Stora Coop Kungsbacka
    },
    "1480": {
        "655": "252500",  # Stora Coop Bäckebol
        "656": "252600",  # Stora Coop Backaplan
        "1938": "255500",  # Stora Coop Sisjön
    },
    "1481": {
        "133900": "133900",  # Stora Coop Kållered
    },
    "1490": {
        "652": "252200",  # Stora Coop Borås
    },
    "1780": {
        "1225": "162000",  # Stora Coop Bergvik
        "3494": "163000",  # Stora Coop Välsviken
    },
    "1880": {
        "3795": "175010",  # Coop Forum Marieberg
        "3787": "176211",  # Stora Coop Ladugårdsängen
    },
    "1980": {
        "3778": "185510",  # Stora Coop Stenby Västerås
    },
    "2080": {
        "3506": "195030",  # Stora Coop Falun
    },
    "2180": {
        "1344": "201700",  # Stora Coop Valbo
    },
    "2281": {
        "2239": "232000",  # Stora Coop Sundsvall
    },
    "2380": {
        "1930": "231900",  # Stora Coop Östersund
    },
    "2480": {
        "1437": "231400",  # Stora Coop Ersboda
        "232400": "232400",  # Stora Coop Avion
    },
    "2482": {
        "1436": "231300",  # Stora Coop Sörböle
    },
    "2580": {
        "1551": "242200",  # Stora Coop Storheden
    },
}
# Physical store identity -> (ledger account, the area's webshop that serves the shop).
AREA_WEBSHOP_TARGETS = {
    "2480": {
        "3516": ("235660", "231400"),  # Stora Coop Tomtebo
    },
    "2482": {
        "3886": ("232200", "231300"),  # Stora Coop Norrböle
    },
    "2580": {
        "1926": ("241600", "242200"),  # Stora Coop Örnäset
    },
}
WEBSHOP_MUNICIPALITIES = tuple(sorted({*OWN_WEBSHOP_TARGETS, *AREA_WEBSHOP_TARGETS}))
# Webshop -> the pickup search that lists it.
WEBSHOP_SEARCH = {
    "015220": "Huddinge",
    "015350": "Huddinge",
    "015400": "Åkersberga",
    "015430": "Tumba",
    "015470": "Täby",
    "015480": "Järfälla",
    "015700": "Danderyd",
    "015810": "Sundbyberg",
    "016041": "Stockholm",
    "016141": "Saltsjö-Boo",
    "016170": "Spånga",
    "022500": "Visby",
    "026000": "Märsta",
    "026810": "Kungsängen",
    "030500": "Vällingby",
    "035000": "Stockholm",
    "036968": "Norrtälje",
    "055030": "Norrköping",
    "056010": "Linköping",
    "056095": "Norrköping",
    "072000": "Jönköping",
    "075800": "Växjö",
    "105610": "Halmstad",
    "112000": "Varberg",
    "133900": "Kållered",
    "162000": "Karlstad",
    "163000": "Karlstad",
    "175010": "Örebro",
    "176211": "Örebro",
    "185510": "Västerås",
    "195030": "Falun",
    "201700": "Valbo",
    "231300": "Skellefteå",
    "231400": "Umeå",
    "231900": "Östersund",
    "232000": "Sundsvall",
    "232400": "Umeå",
    "242200": "Luleå",
    "250400": "Haninge",
    "250800": "Södertälje",
    "251300": "Uppsala",
    "252200": "Borås",
    "252500": "Hisings Backa",
    "252600": "Göteborg",
    "252700": "Stockholm",
    "253000": "Eskilstuna",
    "255400": "Gustavsberg",
    "255500": "Askim",
    "255700": "Sollentuna",
    "255900": "Kungsbacka",
    "256600": "Stockholm",
}


def assignments(municipality_code: str | None) -> dict[str, tuple[str, str]]:
    """Physical store identity -> (ledger account, source online context)."""

    if municipality_code in TARGETS:
        return {
            identity: (ledger, SOURCE_CONTEXT_ID)
            for identity, ledger in TARGETS[municipality_code].items()
        }
    code = municipality_code or ""
    return {
        **{identity: (ledger, ledger)
           for identity, ledger in OWN_WEBSHOP_TARGETS.get(code, {}).items()},
        **AREA_WEBSHOP_TARGETS.get(code, {}),
    }


def webshops(municipality_code: str | None) -> tuple[str, ...]:
    """The webshops to collect for a municipality. Coop Online Syd has its own job."""

    return tuple(sorted({source for _ledger, source in assignments(municipality_code).values()}
                        - {SOURCE_CONTEXT_ID}))


def policy_version(municipality_code: str | None) -> str | None:
    if municipality_code in TARGETS:
        return POLICY_VERSION
    if municipality_code in OWN_WEBSHOP_TARGETS:
        return OWN_WEBSHOP_POLICY_VERSION
    return None
