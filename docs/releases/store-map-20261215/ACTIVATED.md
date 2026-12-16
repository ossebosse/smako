# Betan: kartan med kampanjer nära dig (2026-12-15)

Ägaren 2026-12-15: "Nej gör logotyperna, vi kan ta bort sen. Sätt igång. Gör
klart hela förslaget. Sedan pusha och aktivera på betan så jag kan testa
direkt".

Hur det fungerar, ägarbesluten och begränsningarna: [STORE-MAP.md](../../STORE-MAP.md).

## Driftsättning (UTC)

Releasegrenen `release/store-map-20261215` bygger på det som körde på betan
(`89b06fe`) plus enbart kartan. Mains City Gross- och jalapeñoändringar från
2026-12-14/15 (`72d9c1c`, `e5eb61e`) är **inte** med och väntar på eget beslut.

| Commit | App | Aktiverad |
|---|---|---|
| `50cda3e` (hela kartan) | `app-50cda3e49d07-ecc52bf5` | 2026-12-15 22:19 |
| `8b09ef8` (Mina matval väntar på sparade val) | `app-8b09ef852ef0-3d330be8` | 2026-12-15 22:50 |
| `ae54a7e` (nytt val syns även när sidan ritas om) | `app-ae54a7e1d188-1bf9f51a` | 2026-12-16 00:15 |

`prepare --whole-files`, importkontroll utan nätverk för varje bild. Planer,
skafferier och konton bevarade. Ingen prisuppdatering eller insamling kördes.
Nästa släpp från main använder `--from-commit` med senaste commit ovan.

## Kontrollerat på betan

- Kartan svarar på 1–2 s: 22 butiker för 22350 och 50 för 21120, alla med läge.
- Recepten per vara var klara cirka 8 minuter efter första starten och inom
  2 minuter efter nästa (sparade på servern). Efter en ny prisuppdatering räknas
  de om i bakgrunden.
- Bilder: sex varor per butik provade i Lund. Alla kedjor har bilder utom
  Willys Hemma och X:-tra, där källan är reklambladet.
- Blandfärs på ICA Kvantum Malmborgs Tuna → Lasagne/köttbullar → matplan på
  8–13 s, köpt i den butiken.
- Med nötallergi stoppades Arlas rödkålssallad med valnötter när Smako hade
  läst ingredienserna.

Före släppet, lokalt med Lunds priser: tio varor i nio butiker gav tio planer.
Nio köptes i butiken. X:-tras champinjoner har bara priset "2 för 20" och
receptet behövde ett paket, så planen sade att en annan vara valdes.

## Tester

Bred körning (`not live and not slow`) på kartan plus CI-lagningen i PR 120:
kvar är bara miljöfel på Windowsdatorn (WebKit saknas, `fcntl` finns inte) och
tidsgränser som går igenom när filerna körs för sig. Utan PR 120 faller också
`test_a_recipe_from_a_link_is_put_in_the_plan_with_unknown_prices[a]`, som
PR 120 rättar.
