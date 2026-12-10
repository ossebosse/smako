# Betan kör main: egna recept köper inte snacks eller fel form (2026-12-10)

Ägaren 2026-12-10: "YES RELEASE IT" (gäller main `b5274bd`).

## Ändringar

- Main `b5274bd` (grenen `link-import-whole-identity`). Se
  [LINK-IMPORT.md](../../recipes/LINK-IMPORT.md), avsnittet "Snacks och fel form
  för egna recept, 2026-12-09":
  - En rad i ett eget recept väljer inte bort varan själv för ett snacks, ett
    kex eller en smörgås med samma ord, till exempel smör och Majskakor
    (`personal_planner._library_whole_identity`).
  - Ett livsmedel som biblioteket använder torkat (`pantry_usage.library_form`)
    köps inte i kruka eller som färsk klass 1 när den torkade varan finns.
  - Om varje kandidat flaggas, eller ingen gör det, behålls listan som den var.

## Driftsättning (UTC)

- Releasegren `release/main-20261210` (`1c510e6`). Trädet är lika med main
  `b5274bd`, och första föräldern är den aktiva `5bc0753`.
- `prepare --whole-files --from-commit 5bc0753`: 2 filer, `pantry_usage.py`
  och `personal_planner.py`.
- Bygge:
  - Bild `sha256:cd8adf7c…` på basbild `5395c5f8…`, `app-1c510e6100bf-899dd9c4`.
  - 1 513 andra runtimefiler är oförändrade.
  - Importkontroll `--network none --read-only` av kandidatbilden:
    `library_form("smör")` är `as_sold`, `library_form("rosmarin")` är `dry`.
    Snacksmönstret träffar "majskakor" men inte "smör normalsaltat".
- Ingen prisuppdatering kördes.
- Aktiverad 13:10:56 med driftlåset, backup `20261210T125535Z`.
- Bevarat: 842 planrevisioner, 392 privata tillstånd, 4 konton, 3 kvitton.
- Retentionen efteråt är klar.
- SSH med ägarens nyckel i `D:\Keys\smako-claude` via omslagsfil.

## Kontroll efteråt

- `/ready` för 22350 och 21120 svarar `ready` med `app-1c510e6100bf-899dd9c4`.
- `POST /api/personal/recipe-from-link` med Köket, "Klassisk lasagne", postnummer
  22350, ger samma utkast som förra släppet: 25 rader och 21 ifyllda. Det ger
  66 g selleri, 40 g parmesan, 10 g muskot, 150 ml balsamvinäger och torkad
  rosmarin.

## Tester och mätning

Lokalt:
- `test_recipe_link_import.py` har tre nya tester och är grönt.
- Ruff och compileall är rena.
- Fel i den bredare sviten är desamma som med main-koden i samma mapp.

Mätning på 249 länkade recept (Malmö, oktoberdata):
- Raderna är oförändrade.
- 172 inköpslistor klarar kontrollen, som förut.
- 79 listor blev 1–23 kr dyrare, eftersom riktigt smör, ost och torkade örter
  ersätter popcorn, majskakor och krukor.

## Kvar

- Lägg lasagnen i en plan i Lund och se att smör, ost och rosmarin är rätt varor.
  Planen gjordes inte från Claude.
- "rosmarin, färsk" läses fortfarande som torkad rosmarin.

## Återställning

Wrappern utan `app-1c510e6100bf-899dd9c4.json` ger `app-5bc075350119-21f6a655`.
