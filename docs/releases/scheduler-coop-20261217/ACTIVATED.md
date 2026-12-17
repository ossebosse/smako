# Schemaläggaren: Coops kampanjer läses igen, 2026-12-17

Ägaren godkände aktivering, extra hämtning och diskrensning 2026-12-17.
Bara schemaläggaren är bytt. Appen är fortfarande `app-40ee629b00ff-18b2fc72`.

| Bild | Main | Aktiverad (UTC) | Innehåll |
|---|---|---|---|
| `source-ops-6c04858e2e02` (`sha256:5798b55f…`) | `6c04858` | 09:48 | Coops nya erbjudandetjänst, köpgränser i Online Syd |
| `source-ops-49ba8c99102d` (`sha256:8682ba98…`) | `49ba8c9` | ca 11:33 | Ett "3 för 2"-erbjudande stoppar inte resten av butiken |

CI är grön för båda. Säkerhetskopia före bytet: `20261217T092008Z`.

## Resultat

- **Lund** (publicerat 14:39 UTC): alla tio Coop-butiker har kampanjer från
  17 december. Stora Coop Lund har 11 468 ordinarie priser och 165 kampanjrader.
- **Malmö** (publicerat 13:45 UTC): 14 Coop-butiker har kampanjer, även Jägersro
  och Stadion. Deras ordinarie priser är från 10 december tills Malmö byggs om.
- Kartan på betan kontrollerad med 222 25 och 211 20: samma butiker visas.
- Online Syds parkerade kandidat från 10 december lästes om
  (`5423f870db804a85972c9d2db8dac5cb`). En ny hämtning 11:44 avbröts av ett
  enstaka svar utan JSON (HTTP 200, ingen spärr) på sida 611. Nästa, 13:52,
  godkändes: `8945acb89fc14bc0bac2a18ada2bd0dc`, 11 468 varor.
- Utan kampanjer: Coop Djupadal (Coop har stängt av butikens erbjudandeblad,
  `disable_store_offers_flyer`; felet syns som `AttributeError` i
  `row_approved_import`), Malmö Central och Kornettsgatan (tomt svar från Coop)
  och X:-tra Nydala (inga godkända rader).

## Att veta

- **Serverns minne tar slut.** Kärnan har dödat en Python-process nästan varje
  dag sedan åtminstone 10 december, oftast när priserna byggs på morgonen. Den
  17 december startade appen om 07:48 och 13:10 UTC, och en planprocess dödades
  13:55. Appen höll ca 6,8 GB och prisbygget ca 5,8 GB av 15,6, utan växlingsfil.
  Appen stod också still i ca 7 minuter före 11:44. De extra hämtningarna
  innebar fler prisbyggen än vanligt den dagen. Inte åtgärdat.
- Ordinarie priser från ICA:s kampanjer (`ac571f5`) finns på main men är **inte
  aktiverade**. App och schemaläggare måste bytas tillsammans, appen först.
- Diskrensning: ledigt 88 → 161 GB.

Återställning: `smako-scheduler:source-ops-72d9c1c9979e`
(`sha256:0266a11f…`) med dess compose-argument.
