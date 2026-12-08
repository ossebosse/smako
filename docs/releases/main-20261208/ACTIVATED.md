# Betan kör main: stilgrunden 2026-12 i Alternativ A (2026-12-08)

Ägaren 2026-12-08, efter PR 118: "Aktivera betan med".

## Ändringar

- [PR 118](https://github.com/ossebosse/smako/pull/118), main `e3f0cf3`:
  - `next/tokens.css`, stilgrunden 2026-12, med förebilderna Oda, Mealime och Material 3.
  - Ny `a.css`.
  - I `a.js`:
    - Matplan har en stegstapel.
    - "Fler val" visas som rader som öppnar blad.
    - "Välj var du handlar" visas i stället för en grå knapp.
    - Hem har nya vägar in.
  - `core.js` har `moreChoices()`, som B också använder.
  - Bara ljust tema, eftersom `base.css` har fasta färger.
- `services/recipe_link_import.py` från main `9896c2d` (delar av en rätt,
  peppar och kryddor i länkrecept). Den var inne i main men inte släppt.

## Driftsättning (UTC)

- Releasegren `release/main-20261208` (`4e2d9af`). Trädet är lika med main
  `e3f0cf3`, och första föräldern är den aktiva `3862871`.
- `prepare --whole-files --from-commit 3862871`: 7 filer.
- Bygge:
  - Bild `sha256:efe8d84b…` på basbild `6caacdca…`, `app-4e2d9afe0930-e71ce00f`.
  - Importkontroll `--network none --read-only`: appen, `recipe_link_import`,
    `tokens.css` och den nya `a.html`/`core.js`.
- Ingen prisuppdatering kördes.
- Aktiverad 11:50:52 med driftlåset, backup `20261208T113631Z`.
- Bevarat: 836 planrevisioner, 389 privata tillstånd, 4 konton, 3 kvitton.
- Retentionen efteråt är klar.
- SSH med ägarens nyckel i `D:\Keys\smako-claude` via omslagsfil.

## Kontroll efteråt

- `/ready` för 22350 och 21120 svarar `ready` med `app-4e2d9afe0930-e71ce00f`.
- `/ui/a` laddar `tokens.css?v=20261208-stil` och `a.js?v=20261208-stil`.
- I Edge i mobilstorlek visar Matplan stegstapeln och 11 rader under "Fler val",
  utan sidfel.

Tester: `test_trial_interfaces_browser.py`, `test_trial_pantry.py`,
`test_trial_interfaces.py`, `test_ui_language.py` och `test_recipe_link_import.py`
är gröna lokalt (webbläsarproven i Edge). CI på main är röd sedan 2026-12-06
av `KeyError` på receptversioner (`coverage_reference.py`,
`recipe_language_history.py`). Felen fanns redan före den här ändringen.

## Kvar

- Se recept, Handla och platsbladet med butiker i den nya stilen på mobilen.
- Rätta den röda CI:n på main (receptversionerna).

## Återställning

Wrappern utan `app-4e2d9afe0930-e71ce00f.json` ger `app-3862871de044-dbc778a2`.
