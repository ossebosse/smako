# Planstarter som inte svarade, första planen och minnet (2026-12-04)

Ägarbeslut 2026-12-04: "Yes do it, also look into the memory grow problem"
(rätta att första Malmö-planen nådde 60 s, att en start efter det inte
svarade på 120 s och att minnet växte efter omladdningar; slå ihop och
aktivera som tidigare).

## Orsaker som hittades

- **Förfrågningar som aldrig lästes (504 efter 60 s).** En varm planprocess
  (fork av appen) höll kopior av proxyns keep-alive-anslutningar. När appen
  stängde en vilande anslutning gick ingen FIN ut, Caddy skickade nästa
  förfrågan på den och ingen läste den. Bevis på betan 15:23 UTC: tre
  CLOSE-WAIT-socketar som bara planprocessen ägde, en med 391 olästa byte
  (en `GET /api/plan-jobs/…`), Caddy 504 efter 60,0 s, och den förfrågan
  finns inte i appens mätvärden. Andra sidor svarade under tiden.
- **Händelseloopen stod still (21,5 s vid start).** Den nya vakten skrev
  stackarna: en bakgrundstråd (source-facts-förberedelsen) körde Python medan
  första förfrågan importerade en modul; varje filanrop väntade upp till
  5 ms på tolkens lås.
- **Den delade receptförberedelsen blev aldrig klar.** Biblioteket har
  9 119 innehållsvarianter mot en gräns på 4 096 filer / 32 MB. Båda
  områdena: `status=failed`, 5 023 avvisade skrivningar, generationen stod i
  "preparing" (sekvens 316). Varje ny process förberedde biblioteket själv.
- **Näringsuppvärmningen stannade inte för en persons plan.** En runda byggde
  Malmös produktfakta själv (`PersonalPlanner.__init__` →
  `cached_retained_facts`, utan stoppkontroll) medan förberedelsen fortfarande
  pågick, och körde 22 s in i en Malmö-plan.
- Från förmiddagen: kvalificeringsrader kastades vid tidsgränsen, den varma
  processen dödades direkt vid gränsen, full gc efter varje plan (4–5 s stopp
  och kopiering av delat minne), varma processer behöll gamla prisunderlag
  efter omladdning, omladdningen laddade och projicerade på händelseloopen.

## Ändringar (main)

`309c8ac` rader som hunnit kvalificeras sparas vid stopp · `fb72b51`
planprocesser svarar vid gränsen (3 s respit), varma processer stoppas vid nytt
prisunderlag · `5d42f21` efter en plan samlas bara nya objekt, det frysta
läget en gång i timmen · `7fc4e6b` omladdning laddar/projicerar utanför
loopen · `c7803dc` vakt: alla trådars stackar när loopen står 10 s ·
`2a31c72` webbprocessen byter tråd var 0,5 ms (`SMAKO_SWITCH_INTERVAL_MS`),
anyio-backenden importeras före bakgrundstrådarna · `14a42ce` + `78df8a1`
planprocesser stänger ärvda socketar och signal-fd · `b8cfec0` stackar loggas
om en uppvärmningsrunda inte stannar inom 5 s · `e084109` uppvärmningen väntar
på förberedelsen, förberedelsens utfall loggas per område · `571b35f`
förberedelsens gräns 16 384 filer / 128 MB, test håller biblioteket under två
tredjedelar.

Tester: varje ny test faller utan sin rättning. Linux (WSL): hela sviten
utan live/slow; 37 fel utanför browsertesterna faller likadant på oförändrad
`ac62fa9` (lokala data/historik saknas i klonen), browsertesterna saknar
webbläsare.

## Driftsättning (UTC)

Releasegren `release/plan-stalls-20261204` = aktiva `f9edbdd` + samma
ändringar som cherry-picks. Varje paket kontrollerades i
`--network none --read-only` (import och de nya funktionerna) och aktiverades
med rader bevarade (818–819 planrevisioner, 370–371 privata tillstånd,
4 konton):

| Tid | App | Innehåll |
|---|---|---|
| 14:41:48 | `app-38fa51d8ece8-490405ab` | förmiddagens fem rättningar + vakt |
| 15:18:48 | `app-64fe366770e1-51a7ca62` | kortare låsväntan |
| 15:51:12 | `app-b5eade2bb86f-788079c5` | ärvda socketar stängs |
| 16:28:43 | `app-2730878c98b1-be75292e` | stackar vid sen uppvärmning, signal-fd |
| 16:53:01 | `app-ca576bb29273-f30cddc7` | uppvärmning väntar, utfall loggas |
| 17:21:12 | `app-5fb59d374b2c-7dcbef9e` | förberedelsens gräns |

## Kontroll efteråt (gäst, 3 middagar × 2)

- Förberedelsen: Lund `ready` 106 s, Malmö `ready` 134 s,
  `persistence_failures=0` (första gången); `/ready/preparation` 200.
- Efter `b5eade2`: Malmö (60 s-gräns) och direkt därefter Lund 39,5 s, inga
  CLOSE-WAIT-socketar kvar, ingen förfrågan utan svar.
- Efter `5fb59d3`: första Malmö-planen 61,5 s (gränsen), därefter Lund
  41,8 s och Malmö 34,0 s. Sidladdningar (`/api/personal/state` var 0,5 s
  under 200 s): högst 3,5 s, inga 504. Loopstopp 2,0–2,5 s vid planstart
  (troligen fork av en 3,6 GB-process).
- Minne 17:33: appen 3,6 GB RSS, varm planprocess 3,9 GB, 1,76 GB delat
  mellan dem; containern 9,1 GB.

## Kvar

- Första planen efter en start i ett område kvalificerar alla 1 709 recept
  från början och når 60 s även ensam. Den vanliga planuppvärmningen
  (`price_universe_prewarm_enabled`) är avstängd i betans konfiguration; att
  slå på den är ägarens beslut.
- Minnestillväxten efter omladdningar: följ efter nattens omladdningar
  (varma processer stoppas nu vid nytt prisunderlag, full gc en gång i timmen).

## Återställning

Wrappern utan de nya build-filerna ger föregående app; hela vägen tillbaka:
`app-f9edbdd6d4db-e92def4b`.
