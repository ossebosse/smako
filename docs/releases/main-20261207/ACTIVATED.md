# Betan kör main, och recept från en länk i Alternativ A (2026-12-07)

Ägaren 2026-12-07: länkimporten syntes inte i betan med mobil UI A. Den fanns
bara i dialogen **Redigera recept** på `/personal?ui=standard`. Alternativ A
(standard sedan 2026-11-20) saknade ingången. "Gör nytt släpp på betan också."

## Ändringar

- `next/core.js`: **Recept från en länk** på varje receptkort och **Lägg till
  recept från en länk** under Sök recept. Samma läsning som /personal (tips per
  rad, val mellan varor, Systembolaget, Har du hemma?). Rader utan mängd sparas
  som okänt pris. Receptet läggs i stället för en vald måltid (`edit`) eller
  som en ny middag (`add_recipe`). Kortet länkar till receptsidan och nämner
  raderna med okänt pris. Att välja en bestämd vara per rad finns bara på
  /personal. Commit `78a8818`, main `6e432bc`.
- Lördagens kandidat `app-e85c4021dc41-d27bdc26` (betan kör main, `--whole-files`)
  byggdes 2026-12-06 men aktiverades aldrig. Det här släppet ersätter den:
  samma 63 filer plus `next/core.js` och `next/base.css`.

## Driftsättning (UTC)

- Releasegren `release/main-20261207` (`3862871`): träd lika med main `6e432bc`,
  första förälder den aktiva `fd419d6`.
- `prepare --whole-files --from-commit fd419d6`: 65 filer, inga olösta.
- Bygge `sha256:6caacdca…`, `app-3862871de044-dbc778a2`, bara granskade filer
  ändrade. Importkontroll `--network none --read-only`: appen, länkimporten,
  `primat_ica_catalog`, `collected_semantics`, `production_primat_refresh`,
  `coop_syd_base`, nya `core.js`.
- Ingen prisuppdatering kördes. Aktiverad 16:41:23 med driftlåset, backup
  `20261207T163044Z`. Bevarat: 835 planrevisioner, 388 privata tillstånd,
  4 konton, 3 kvitton.
- SSH med ägarens nyckel i `D:\Keys\smako-claude` via omslagsfil.

## Kontroll efteråt

- `/ready` för 22350 och 21120: `ready`, `app-3862871de044-dbc778a2`.
- `/ui/a` laddar `core.js?v=20261207-link` och `base.css?v=20261207-link` med
  "Lägg till recept från en länk".

Tester: `test_trial_interfaces_browser.py` (nytt prov för länkreceptet i A),
`test_trial_interfaces.py`, `test_ui_language.py`, `test_trial_pantry.py`,
`test_recipe_link_import.py`: alla gröna (webbläsarproven i Edge lokalt).

## Kvar

- Prova ett riktigt länkrecept i Alternativ A på mobilen.
- Första morgonens prisuppdatering med mains appkod: följ i driftstatus.

## Återställning

Wrappern utan `app-3862871de044-dbc778a2.json` ger `app-fd419d636e1b-f25d22e3`.
