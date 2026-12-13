# Betan: ägarbesluten 2026-12-13 och bröd från brödhyllan (2026-12-13)

Ägaren 2026-12-13: "1. Ja 2. Ja 3. Ja 4. Ja" (garam masala, crème fraiche,
Tofu Naturell, örtknippen), "man köper lime eller citron och klämmer ut
saften" (citronsaft och limejuice av färsk frukt) och "Det låter bra, ta med
brödregeln" (brödregeln samt main, push och betan om CI inte visar nya fel).
Ägaren godkände aktiveringen med "Yes" efter att ha fått veta om den enda nya
CI-skillnaden (se Tester).

## Ändringar (grenen `plain-labels-2`, main `71b06aa`)

- Köpt garam masala får innehålla lite salt och socker, inte stärkelse eller
  mjöl.
- Naturell crème fraiche som säljs i ml räknas 1 ml som 1 g, ungefärligt.
- "Tofu Naturell" är fast tofu.
- Ett örtknippe utan vikt väger priset delat med butikens kilopris,
  uppskattat, högst 150 g, aldrig kruka.
- Lime- och citronsaft kan köpas som färsk frukt och pressas: saft per gram
  hel frukt från Matvaretabellens ätbara andel och USDA:s saftutbyte
  (`citrus-juice-yield-20261213.json`), uppskattat och visat.
- Receptets "bröd" är vilket vanligt mjukt matbröd som helst från butikens
  egen brödhylla, oavsett namn. Frön, kli, enzymer och emulgeringsmedel är
  tillåtna; mjölk, ägg, ost, frukt, kryddor och andra fetter är det inte.
  Frysta, glutenfria, grädda hemma-, jul-, söta och knäckebröd räknas inte.
  Brödhyllans varor söks nu även när namnet saknar ordet bröd.

## Driftsättning (UTC)

| Releasegren | App | Aktiverad |
|---|---|---|
| `release/main-20261213b` (`89b06fe`) | `app-89b06fed107f-6a3567a8` | 16:47 |

`prepare --whole-files --from-commit fe9616a`, importkontroll utan nätverk.
Aktiveringen kördes fristående på servern. Befintliga planer, skafferier och
konton bevarade (918 planversioner, 4 medlemskonton, 3 kvitton). `/ready`
svarar `ready` i appen med det nya avtrycket. Ingen prisuppdatering eller
insamling kördes.

## Tester

- Lokalt: de nya testerna i `test_owner_decisions_20261213.py` och de berörda
  sviterna går igenom; bred körning (`not live and not slow`) har 71 fel, inga
  nya mot main.
- CI på main `71b06aa`: 64 fel mot 63 i föregående körning. Det nya är
  `test_loop_watchdog.py::test_a_stalled_event_loop_writes_every_threads_stack_and_its_length`
  (en loggrad saknades i en ovanligt långsam körning, 41 min). Testet går
  igenom lokalt och vakthundskoden är oförändrad; bedömt som tidsberoende
  och orelaterat.

## Mätning: middagar som går att handla i en butik per kedja

Fryst data på servern, en full butik per kedja, alla biblioteksmiddagar.

| Butik | Före | Efter |
|---|---|---|
| Lund ICA | 3 684 | 4 368 |
| Malmö ICA | 3 668 | 4 304 |
| Malmö City Gross | 3 860 | 4 624 |
| Lund/Malmö Coop, Hemköp, Willys | oförändrat | oförändrat |

Bröd finns inte längre bland stoppen.

## Kvar

- ICA: nötkött, jordnötter, grön chili. City Gross: fläskkött, fläskfärs,
  kyckling. Willys: anchochili.
- Fel kandidater i personers egna recept; rapport om sortimentsluckor.
- Kontrollera Willys-reläet efter 2026-12-14 03:17.
- Oklart om lime får ersätta citron i recept; inte infört.
