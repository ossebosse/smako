# Betan: rena varunamn och ätbar vikt för färska grönsaker (2026-12-13)

Ägaren 2026-12-12: "Ja börja med alla dessa" (genomgången av rader som bara
har en definition, per kedja) och "2: ja" (ätbar vikt för färska grönsaker).
Ägaren 2026-12-13: "Ja gör det" (main, push och betan om CI inte visar nya fel).

## Ändringar (grenen `plain-product-labels`, main `b3173d7`)

- En vara vars hela namn är livsmedlet, med bara märke, vikt, klass, eko,
  knippe eller fryst runt om, är det livsmedlet. Tidigare blev hela namnet
  livsmedelsklass när butiken saknade en ("Lagerblad 4g ICA").
- Fisksås, äppelcidervinäger, rödvinsvinäger, lagerblad och garam masala köps
  efter deklarerad volym eller vikt i alla kedjor.
- Frysta ärtor heter "Ärter"; majsdeklarationer slutar med "Ursprung: …".
- Tortillapack med antal ("8-pack", "6-p") är tortillas; Willys hylla "Bröd,
  chips & skal" gör dem inte till chips.
- Rödbetor hittas när receptet skriver rödbeta (bara i varusökningen, så
  kokta rödbetor i en persons recept förblir kokta).
- Ägarbeslut 2026-12-12: purjolök, salladslök, rödbeta, fänkål och mynta
  räknas som förpackningens vikt gånger Matvaretabellens ätbara andel, alltid
  uppskattat. Inköpslistan visar "ungefär … när du har rensat". Se
  PLANNING-ARCHITECTURE.md.

## Driftsättning (UTC)

| Releasegren | App | Aktiverad |
|---|---|---|
| `release/main-20261213` (`fe9616a`) | `app-fe9616a93e20-f463189e` | 08:53 |

`prepare --whole-files --from-commit 43fed02`, nio appfiler, 1 507 oförändrade
filer, importkontroll utan nätverk. Bygget avbröts på klientsidan av ett
lokalt tidsgränsanrop men gick klart på servern; kvittot hämtades från
`/opt/smako/evidence/app-fe9616a93e20-f463189e/candidates.json`. Aktiveringen
kördes fristående på servern. Befintliga planer, skafferier och konton
bevarade. `/ready` för 22350 och 21120 med nytt BUILD_ID. Ingen
prisuppdatering eller insamling kördes.

## Tester

- Lokalt: alla fel jämförda med main; 15 nya fel från ändringen rättade. 150
  webbläsartester kan inte köras här (Playwright-webbläsare saknas).
- CI på main `b3173d7`: samma 64 fel som `7dd9bcf`, inga nya.

## Mätning: middagar som går att handla i en butik per kedja

Fryst data på servern, en full butik per kedja, alla biblioteksmiddagar.

| Kedja | Lund före | Lund efter | Malmö före | Malmö efter |
|---|---|---|---|---|
| ICA | 1 830 | 3 116 | 1 724 | 2 962 |
| Coop | 3 176 | 4 238 | 2 898 | 4 004 |
| Hemköp | 3 970 | 4 813 | 5 889 | 6 979 |
| Willys | 6 175 | 7 247 | 6 266 | 7 332 |
| City Gross | – | – | 2 260 | 3 559 |

Malmö efter är mätt före den sista rödbetsrättelsen; Lund efter med den.

## Kvar

- Största stopp efter släppet: limejuice (Hemköp), bröd (ICA, City Gross),
  koriander och äpple (ICA), jordnötter och anchochili (Willys), crème
  fraiche, tofu och grädde (Coop), fetaost (Hemköp Malmö).
- Garam masala hos Hemköp innehåller socker, salt och lök: sortimentslucka.
- Varor med bara kilopris och ingen styckvikt (City Gross fänkål) får ingen
  ätbar vikt.
- Willys-reläet: schemaläggningen pekar på `acee3a203466`; ägaren kör
  omriktningen till `e4b4cc219317` med den fästa PowerShell 7.
