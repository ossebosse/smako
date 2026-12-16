# Betan: main 2026-12-16 (kartans postnummer, City Gross viktvaror, jalapeño)

Ägaren 2026-12-16: "Ja gör det, men se till att aktivera kommande fixar också"
(svar på frågan om att slå ihop PR 120 och aktivera City Gross- och
jalapeñoändringarna), plus rättning av kartan där butikerna inte visade sina
kampanjer.

## Kartfelet

Med 222 25 visade kartan butikerna och antalet kampanjer, men varje butik svarade
503 "Det finns inga priser för det området just nu". Lunds priser ligger under
223 50. `/api/store-map` slog upp området, men `/store` och `/recipes` letade
under postnumret självt. Proven på betan 2026-12-15 använde bara 22350 och 21120.

- Alla tre anropen slår nu upp postnumrets område.
- Siffran på butiken förklaras alltid ovanför kartan, och i butiken står hur många
  kampanjer som har recept.
- Butiker där Smako bara har kampanjpriser (`offers_only`, 16 av 22 i Lund) säger
  det i listan och i butiken.

`test_every_postcode_of_the_area_opens_the_shops_and_the_items` faller utan
rättningen.

## Driftsättning (UTC)

- PR 120 sammanslagen med main (`a78d181`); karträttningen är `a447a21`. CI för
  main är grön på båda.
- **App** `app-10fdb01575af-dddd6d67` (bild `sha256:13b5903c…`), gren
  `release/main-20261216b` (`10fdb01`). Innehållet är exakt `a447a21`;
  sammanslagningen finns för att `ae54a7e` på betan inte ligger i mains historik.
  `--whole-files`, 15 filer, importkontroll utan nätverk. Aktiverad 08:11:24,
  backup `20261216T075948Z`, planer och konton bevarade.
- **Scheduler** `source-ops-72d9c1c9979e` (bild `sha256:0266a11f…`),
  `build_source_patch.py`, bas `8050e99`, förälder `eb29e29`. En fil
  (`grocery_data/app/normalization/products.py`, `5d654cb2…` → `f1ba4d93…`).
  Paket `e8da1e39…`. Bygge utan nätverk, konfiguration = `IMAGE-CONFIG.json`,
  övriga filer lika, import OK. Compose-diff: bara image och BUILD_ID. Bytt 08:14,
  inget jobb igång. Argumentlista
  `/opt/smako/evidence/compose-args-source-ops-72d9c1c9979e`.

City Gross-ändringen märks först efter nästa ordinarie City Gross-insamling och
prisbygge. Ingen insamling startades för hand.

## Kontrollerat på betan

- `/ready` 22350 och 21120: `ready`. `core.js?v=20261216-karta4`.
- 222 25: Lidl visar 3 kampanjer med recept, Hemköp Karhögstorg 88, och Stora Coop
  att Smako har de vanliga priserna men inga kampanjer.
- 222 25, kycklingbröstfilé på Lidl → recept → matplan på 9 s, köpt på Lidl.
- Recepten per vara var klara inom sju minuter efter starten.

## Återställning

App: föregående är `app-ae54a7e1d188-1bf9f51a`. Scheduler: compose med
`compose-args-source-ops-8050e99d07b4`.
