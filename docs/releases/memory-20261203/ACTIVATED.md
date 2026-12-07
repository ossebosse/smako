# Mindre minne i appen (2026-12-03)

Ägarbeslut 2026-12-03 (svensk tid): minska RAM utan att planeraren blir
långsammare; "merge to main and push, then check 1-3, place fixes for them too
… Merge those too to main and activate."

## Ändringar

- `87feaea` Ögonblicksbilden av prisunderlaget skriver lika värden en gång (text,
  datum) och behåller den poolade fältmetadatan (`compact.pooled_reduce`) i
  stället för 289 000 egna mängder. Att skriva en bild avpoolar inte längre den
  levande appens varor.
- `ec1f351`, `843c3e4` Samma delning inne i produktfakta (frysta dataklasser):
  lika text, tal, tupler och dictar med samma nycklar i samma ordning skrivs en
  gång; listor och andra föränderliga värden lämnas.
- `63ae732` När ett nytt underlag aktiveras släpper processens cacher det gamla
  direkt (`universe_retirement.py`): generiska varor, samma vara, inventariets
  hash, ägargodkännanden och faktacacherna. Förut höll de upp till två ersatta
  underlag (0,4–1,7 GB vardera) tills nyare poster trängde ut dem; faktacachen i
  upp till 6 h. Lokalt omladdningsprov: på main levde gamla varulistan kvar
  (hållen av `generic_items`, `meal_prepared_artifacts`,
  `owner_product_approvals`), med rättningen frigörs den.

Main `97f2403`. Release `release/memory-20261203` = aktiva `d7e8507` + de fyra
committarna (`a26f4be`).

## Mätningar före (serverns data 2026-12-03, lokalt)

| Del | Före | Efter |
|---|---|---|
| Lund-underlag efter laddning | 745 MB | 404 MB |
| Malmö-underlag efter laddning | 1 726 MB | 858 MB |
| Produktfakta Lund + Malmö | 587 MB | 322 MB |
| Bildfiler Malmö / Lund | 227 / 94 MB | 145 / 62 MB |

Referensplaner Malmö (lokalt, en process): samma recept och totalsummor,
148,8 / 52,4 / 101,9 s mot 153,1 / 53,5 / 103,5 s före. Laddade objekt och
fakta (version, nyckelordning) identiska med före.

## Driftsättning (UTC)

App `app-a26f4be59013-34f0602c`, 8 filer, bygge utan nätverk
`sha256:ef289ef5…`, bara granskade filer ändrade (1 487 oförändrade).
Importkontroll i `--network none --read-only`: app, fyra registrerade
släpp-funktioner, delning i fakta. Aktiverad 23:08:25, rader bevarade (809
planrevisioner, 361 privata tillstånd, 4 konton). `/ready` Lund och Malmö
`ready`. SSH med ägarens nyckel i `D:\Keys\smako-claude` via en omslagsfil som
lägger till `-F`/`-i` på verktygets ssh-anrop (ingen ändring i `~/.ssh`).

## Kontroll efteråt (gäst, 3 middagar × 2, blandat)

- Första Malmö-planerna direkt efter starten nådde 60 s-gränsen (kvalificering
  1 050 av 1 709 recept; nya faktabilden byggdes under första planen, kall cache,
  uppvärmningen avbröts av proven, Lunds dagliga refresh startade 23:17). Två
  504 på `/api/personal/state` under samma period; `/health` inne i servern
  svarade 0,4 s under en plan.
- Efter uppvärmningens tre rundor: Malmö 48,9 s och 47,0 s (156,96 kr), Lund
  27,3 s (169,89 kr; 44 s och 49 s under uppvärmningen). Sidor 0,1–0,3 s.
- Minne: appen 3,78 GB efter 21 min (före: 8,1 GB, topp 9,0 GB efter 27 h).
  Planeraren fick 5–6 arbetare med 7–9 GB ledigt (före: 0–2 vid 2,5 GB).
  Rättvis jämförelse först efter ett dygn med omladdningar.

## Kvar

- Följ minnet efter Lunds och Malmös nästa omladdning (släpps det gamla
  underlaget i drift?).
- Ingen ändring av kvalificeringscachen: efter en omstart tar Malmö mer än 60 s
  tills uppvärmningen är klar, som tidigare.
- QA-rättningarna `5ffe872` finns på main men är inte aktiverade.

## Återställning

Wrappern utan `app-a26f4be59013-34f0602c.json` ger `app-d7e85078e138-3e9d3ec8`
(underlag `/opt/smako/evidence/app-a26f4be59013-34f0602c/`).
