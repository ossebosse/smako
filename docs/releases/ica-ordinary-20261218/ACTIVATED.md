# Betan: ordinarie priser från ICA-butikers kampanjer, 2026-12-18

Ägaren godkände 2026-12-18 ("Ja gör så … sedan aktivera") att ordinarie
priser från ICA:s kampanjer (`ac571f5`, ägarbeslut 2026-12-17) aktiveras på
betan. Appen och schemaläggaren byttes, appen först.

| Del | Bygge | Main | Aktiverad (UTC) |
|---|---|---|---|
| App | `app-54248cb34a65-3978eae2` (`sha256:1fc902c6…`) | `54248cb` | 2026-12-18 11:12 |
| Schemaläggare | `source-ops-ac571f531bfc` (`sha256:cbee4711…`) | `ac571f5` på `source-ops-b64ab2fabc8e` | 2026-12-18 11:18 |

- Appen: `beta_release.py prepare --whole-files --from-commit 9a70238`
  (samma innehåll som den körda `40ee629`), 21 filer, appen kör nu `main`.
  CI grön för `54248cb` (run 50262055734). Planer och konton bevarade
  (925 planversioner, 4 konton).
- Schemaläggaren: `build_source_patch.py --ica-ordinary`, bas
  `release/scheduler-base-20261218` (`c4a51f0`, exakta filer från
  `source-ops-b64ab2fabc8e`). Sex filer: `ica_area_offers.py`,
  `ica_ordinary_prices.py` (ny), `price_universe_runtime.py`,
  `production_price_universe_build.py`, `campaign_validity.py`,
  `prepared_universe_activation.py`.
- Schemaläggarens compose-argument beskriver en äldre app, som tidigare;
  appen har sina egna (`overrides/app-54248cb34a65-3978eae2.json`). Använd
  aldrig schemaläggarens argument för att starta appen.

## Provbygge före bytet

Den nya schemaläggarbilden i egen behållare: 4 GB tak, inget nätverk, data
skrivskyddad, driftlåset hållet, publicering bara i en provmapp.

| | Lund | Malmö |
|---|---|---|
| Varor / butiker | 64 876 / 33 | 156 079 / 65 |
| Ordinarie priser från kampanjer | 1 568 i 11 ICA-butiker (185 frukt och grönt) | 2 440 i 20 ICA-butiker (324 frukt och grönt) |
| Högsta minne | 1,4 GB | 2,9 GB |
| Kontrollkorg | 13/13, 291,04 kr | 13/13, 270,95 kr |

## Efter bytet

Appen svarar klar för 22350 och 21120. Hämtprogrammet kör rätt avbild
(`cbee4711`), med `COOP_ONLINE_CONTEXT_IDS=730400` och takten `mon_thu`.
Inget minnesstopp efter bytet.

De aktiva prislistorna är fortfarande de som byggdes före bytet (Lund 07:38 UTC,
Malmö 08:52 UTC). Nästa schemalagda bygge är måndag 21 december 03:17. Då ska
de minnade ordinarie priserna synas i listorna. Räkna `source_role ==
"campaign_ordinary_price"` i de nya listorna och se att appen laddar dem.
Provbygget gav 1 568 minnade priser i Lund och 2 440 i Malmö.

Återställning, appen först tillbaka sist: schemaläggaren
`source-ops-b64ab2fabc8e` (`compose-args-source-ops-b64ab2fabc8e`), appen
`app-40ee629b00ff-18b2fc72`.
