# Betan kör main: egna veckor, vällagrad ost och gästens portioner (2026-12-10 kväll)

Ägaren 2026-12-10: "ja gör så" (sammanfoga med main och släpp på betan).

## Ändringar

Main `bef66cd` (grenen `link-import-snack-plurals`) och `078c027` (grenen
`ui-script-version`). Se [LINK-IMPORT.md](../../recipes/LINK-IMPORT.md),
avsnittet "Prov i Lund på betan, 2026-12-10".

- Snacksorden har pluralformer. Smör blev "Baguetter Örtsmör 2-pack" i Lund.
- Variationskontrollen och kapacitetsbeviset för rättformer jämför bara
  bibliotekets middagar. Varje vecka med tre egna middagar stoppades förut.
- Ägarbeslut: vällagrad ost, lagrad ost och hårdost i ett eget recept är
  bibliotekets hårdost. Mozzarella väljs inte längre.
- Länkdialogen räknar om en gästs recept till gästens antal portioner (2) och
  säger det. Förut nekades receptet (403) och dialogen stängdes. Ändringen
  gäller både Alternativ A och /personal.
- Skriptversionerna i `a.html`, `b.html` och `personal.html` är höjda. Utan det
  använde webbläsare som redan hade sidan kvar den gamla `core.js`.

## Driftsättning (UTC)

Två släpp i följd, båda `prepare --whole-files`:

1. Releasegren `release/main-20261210b` (`8b04cee`) från den aktiva `1c510e6`.
   - Tre filer: `personal_planner.py`, `next/core.js` och `personal.js`.
   - Bild `sha256:10159705…`, `app-8b04cee8c530-8b236869`.
   - Importkontroll utan nätverk: appen, snacksorden, regeln för vällagrad ost,
     variationsändringen och gästtexten i `core.js`.
   - Aktiverad 15:59:15, backup `20261210T154717Z`.
   - Bevarat: 846 planrevisioner, 392 privata tillstånd, 4 konton.
   - Retentionen efteråt är klar.
2. Releasegren `release/main-20261210c` (`df0efdd`) från `8b04cee`.
   - Tre HTML-filer med nya skriptversioner.
   - Bild `sha256:bc547b87…`, `app-df0efddfc9f8-0f0534dd`.
   - Första försöket stoppades säkert före bytet: "Planner CPU active; no
     activation". Låset släpptes och ingen fil hade ändrats. Andra försöket
     aktiverades 16:27:47, backup `20261210T161900Z`. Retentionen är klar.

Ingen prisuppdatering kördes. SSH med ägarens nyckel via omslagsfil.

## Kontroll

- Efter första släppet svarar `/ready` för 22350 och 21120 `ready` med
  `app-8b04cee8c530-8b236869`.
- I gränssnittet laddade sidan fortfarande `core.js?v=20261208-lank` ur
  webbläsarens cache. Därför gjordes det andra släppet.
- Efter andra släppet svarar `/ready` för 22350 och 21120 `ready` med
  `app-df0efddfc9f8-0f0534dd`. Sidorna laddar `core.js?v=20261210-gast` och
  `personal.js?v=20261210-gast`.
- Gäst i Lund i Alternativ A: Marry me chicken från ICA (4 portioner) lagd i
  stället för dag 2. Dialogen säger att mängderna räknas om till 2 portioner.
  Ändringen godtogs (202, förut 403), och planen är 595,01 kr. Lasagnens
  vällagrade ost blev Hushållsost, och rosmarinen blev torkad (påse).

## Kvar

Planen visade tre fel för egna recept som de nya reglerna inte täcker:
- smör blev "Havssalt med Smör 70%", ett blandat matfett.
- "4 kycklingfiléer" läses som "kyckling" och blev färdigrätten
  "Kyckling Jacob Fryst/1 Port".
- vispgrädde blev "Imat Matlagningsgrädde 13%", som är havrebaserad.

## Mätningar före släppet (lokalt, Malmö, oktoberdata)

- 249 länkade recept, var och ett ensamt i en plan med de rader som dialogen
  fyller i: 248 fick en plan, med 11 s i mittvärde och 51 s som längst.
  Romantisk skaldjurspasta stoppades, eftersom ingen kombination av två butiker
  har alla varor.
- Åtta veckor med tre egna recept: 7 fick en plan. Den åttonde stoppas av samma
  skäl, för få butiker.
- Raderna i länkpiloten är oförändrade: 172 inköpslistor klarar kontrollen.

## Återställning

Wrappern utan den senaste override-filen ger föregående app. Kedjan är
`app-df0efddfc9f8-0f0534dd` → `app-8b04cee8c530-8b236869` → `app-1c510e6100bf-899dd9c4`.
