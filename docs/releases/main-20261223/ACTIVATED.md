# Betan: ett okänt fält stoppar bara sitt erbjudande, 2026-12-23

Ägaren godkände 2026-12-22 (#126, #128) och 2026-12-23 (#129).

| Del | Bygge | Main | Aktiverad (UTC) |
|---|---|---|---|
| Schemaläggare | `source-ops-f8eccf538385` | #126 | 22 dec 17:29 |
| Schemaläggare | `source-ops-77240720edb0` | #128 | 23 dec 08:14 |
| App | `app-77240720edb0-9a4d8800` (`sha256:e3a28116…`) | #128 | 23 dec 08:53 |
| Schemaläggare | `source-ops-65c1a4ed2f06` (`sha256:db6e3a42…`) | #129 | 23 dec 08:58 |

- #126 löste inte Stora Coop: tjänsten skickar `nutritionCode` som `["1"]`, och
  bara texten `"1"` var godkänd (läst från sidans bearbetade data, inte från
  svaret). Morgonen 23 december avvisades butikerna igen. #128 och #129 gör det.
- Provhämtning av Stora Coop Lund med #128: 84 erbjudanden lästa, 54 med godkända
  varor (319 varor), ett tillbakahållet. Butikerna hämtas nästa gång 24 dec 05:17.
- Morgonkontrollen 23 dec hämtade alla planerade butiker hos Coop, Willys
  reklamblad, Lidl och City Gross.
- Första appaktiveringen bröts när SSH-anslutningen föll under säkerhetskopian.
  Serverjobbet stoppades ordnat före bytet. Kör med `ServerAliveInterval`.
- Reläuppgiften pekar på `00e09e1d77af` sedan 22 dec (ägaren körde bytet).

Kvar: appdelen av #129 (Hemköps problem i /admin och på kartan) och #127
(omförsök) släpps efter torsdagens hämtning 24 dec, tillsammans med
`PRICE_BASE_COLLECTION_DAYS=Mon`.

Återställning: appen `app-6ee147a9477c-b6296b8d`; schemaläggaren
`compose-args-source-ops-6ee147a9477c`.
