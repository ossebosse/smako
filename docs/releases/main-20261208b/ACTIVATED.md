# Betan kör main: egna recept hittar bibliotekets varor (2026-12-08 kväll)

Ägaren 2026-12-08: "Ja sammanfog med Main sedan aktivera".

## Ändringar

- Main `0c83e60` (grenen `link-import-library-identity`), se
  [LINK-IMPORT.md](../../recipes/LINK-IMPORT.md), avsnittet 2026-12-08:
  - En rad i ett eget recept hittar de varor som är granskade för Smakos recept
    med samma namn (`personal_planner._library_identity`). Receptraden ändras inte.
  - Planerarens uppslagscache skiljer egna recept från biblioteksrecept med samma namn.
  - Ägarbeslut: riven muskot är muskot. Hela och malna muskotnötter är godkända.
  - Ägarbeslut: en smaksättare som håller länge (vinäger, soja, senap med flera)
    utan mängd i ett länkat recept köps som den minsta förpackningen.
  - Förpackningsregeln räknar med granskade varor.
  - Rader med selleristjälkar och stjälkselleri läses som stjälkar.
  - Nya granskade namn: balsamico och stångselleri.
- Fem filer från `9271d18` (Recept från en länk: ett kort per ingrediens i
  Alternativ A). Ändringen låg i main men var inte släppt.

## Driftsättning (UTC)

- Releasegren `release/main-20261208b` (`5bc0753`). Trädet är lika med main
  `0c83e60`, och första föräldern är den aktiva `4e2d9af`.
- `prepare --whole-files --from-commit 4e2d9af`: 12 filer.
- Bygge:
  - Bild `sha256:5395c5f8…` på basbild `efe8d84b…`, `app-5bc075350119-21f6a655`.
  - Importkontroll `--network none --read-only` av kandidatbilden: appen, raderna
    för selleristjälkar, balsamvinäger, muskot och parmesan, bibliotekets
    identitet för muskot och parmesan, och godkännandet av hela muskotnötter.
- Ingen prisuppdatering kördes.
- Aktiverad 20:39:06 med driftlåset, backup `20261208T202533Z`.
- Bevarat: 839 planrevisioner, 390 privata tillstånd, 4 konton, 3 kvitton.
- Retentionen efteråt är klar.
- SSH med ägarens nyckel i `D:\Keys\smako-claude` via omslagsfil.

## Kontroll efteråt

- `/ready` för 22350 och 21120 svarar `ready` med `app-5bc075350119-21f6a655`.
- `POST /api/personal/recipe-from-link` med Köket, "Klassisk lasagne" (Jennie
  Walldén), postnummer 22350, ger:
  - 66 g selleri för "2 selleristjälkar".
  - 40 g parmesan.
  - En påse muskot à 10 g.
  - En flaska balsamvinäger à 150 ml.

## Tester och mätning

Lokalt:
- `test_recipe_link_import.py`, `test_link_review_tools.py`,
  `test_personal_planning_v2.py` och `test_generic_items.py` är gröna.
- Ruff och compileall är rena.
- Fel i den bredare sviten är desamma som med main-koden i samma mapp: lokal
  miljö, saknade Playwright-webbläsare och de kända felen på receptversioner.

Mätning på 249 länkade recept (Malmö, oktoberdata):
- Inköpslistor som klarar kontrollen: 165 → 172.
- Stoppade listor: 3 → 0.
- Ingen rad blev sämre.

## Kvar

- Lägg lasagnen i en plan i Lund på mobilen och se att parmesan och selleri
  prissätts. Planen gjordes inte från Claude.

## Återställning

Wrappern utan `app-5bc075350119-21f6a655.json` ger `app-4e2d9afe0930-e71ce00f`.
