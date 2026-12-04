# Små QA-rättningar (2026-12-04)

Ägarbeslut 2026-12-04 (svensk tid): "Yes do it" (aktivera QA-rättningarna som
låg på main sedan 2026-12-02).

## Ändringar

`5ffe872` (main) / `f9edbdd` (release): ingrediensgränser 10–15 inte längre
hårdkodade (`None` = ingen gräns), felrutan försvinner när man byter vy,
planens ort från postnumret (Malmö-planer sade "Lund"), "Vi hittar ingen vara
att köpa för …", inloggningsfältet heter "Lösenord" (12-teckensregeln bara vid
registrering), streckkodstexten.

Release `release/qa-small-fixes-20261204` = aktiva `a26f4be` (minnesreleasen) +
`5ffe872`. Konflikter: `personal_planner.py` (aktiva popularitetskoden behölls,
`_location_name` lades till), testets fejkserver (båda grenarna), `a.html` och
`b.html`: alla resurser fick `?v=20261204`, eftersom aktiva `core.js?v=20261202`
redan låg i webbläsarnas cache.

Tester på releasegrenen: QA-testerna gröna; 4 recepttester och
medlemskapets browsertest faller likadant på aktiva `a26f4be` (inte orsakade
här); browsertesterna kräver Playwright-webbläsare som saknas på laptopen.

## Driftsättning (UTC)

Bygget väntade på driftlåset (Lunds och Malmös dagliga refresh 06:01–07:14).
App `app-f9edbdd6d4db-e92def4b`, 11 filer, bygge utan nätverk
`sha256:a2082130…`, bara granskade filer ändrade. Kontroll i
`--network none --read-only`: import, ingrediensgränser (ingen gräns / 4–8),
`core.js` och versionsmärken, minnesreleasens släpp-funktioner kvar.
Aktiverad 07:33:28, rader bevarade (814 planrevisioner, 366 privata tillstånd,
4 konton).

## Kontroll efteråt (gäst, 3 middagar × 2)

- Live: `a.html` laddar `?v=20261204`; `core.js` rensar felrutan vid
  `hashchange`; `mine.js` har nya streckkodstexten.
- Efter uppvärmningens tre rundor: första Malmö-planen nådde 60 s (kall
  kvalificeringscache), och en Lund-start direkt efter svarade inte på 120 s
  (samma mönster som "starter som inte svarade" 2026-12-02; servern var
  sysslolös). Därefter Lund 38,0 s, Malmö 36,0 s och 35,3 s; ort "Malmö".

## Minnet efter natten (minnesreleasen)

Efter 7 h med omladdningar (Lund 04:39, Malmö 05:50): appen 5,8 GB, topp
6,9 GB (före minnesreleasen 8,1 / 9,0 GB efter 27 h). Det växer efter
omladdningar; orsaken (kvarhållna underlag eller allokatorns fragmentering) är
inte utredd.

## Återställning

Wrappern utan `app-f9edbdd6d4db-e92def4b.json` ger `app-a26f4be59013-34f0602c`.
