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
  från början och når 60 s även ensam. Se kvällens avsnitt nedan: valen som
  används värms nu efter varje start och nytt prisunderlag.
- Minnestillväxten efter omladdningar: följ efter nattens omladdningar
  (varma processer stoppas nu vid nytt prisunderlag, full gc en gång i timmen).

## Kväll: uppvärmning av valen som används (2026-12-04)

Ägarbeslut 2026-12-04: "Yes sounds good" (värm den vanliga planen och en
vegetarisk i båda områdena efter en start).

### Orsaker som hittades

- **Ingen plan återanvände en annan plans receptkontroll.** Varje ny plan får
  ett eget variationsfrö (`plan_variation.apply_variation`), och fröet låg i
  nyckeln för den sparade kontrollen per recept. Bara samma plan skickad igen
  träffade. Fröet, senaste, gillade och ogillade middagar påverkar bara vilken
  vecka som väljs, inte om ett recept fungerar; de ligger nu utanför nyckeln.
  Detsamma gäller veckans variationsgränser och måltidstyper som är avstängda
  (frukostens portioner ensamma gav en ny nyckel).
- **Det finns ingen enda standardplan.** Appen väljer butiker inom 3 km från
  personens eget postnummer. Uppvärmningen (`plan_shape_prewarm`) spelar
  därför upp de val som använts mest i området de senaste två veckorna
  (utan inköpslista, skafferi, gillade/ogillade rätter och frö) plus en
  vegetarisk variant av det vanligaste, var och en som en vanlig plan i en
  egen process när planeraren är ledig. Den viker för en persons plan.
  Raderna förs till appen och varma planprocesser ersätts så att nästa ärver
  dem. Näringsuppvärmningen väntar på den.
- **En planprocess kunde vänta för evigt.** 20:46 UTC fastnade en planprocess
  (en tråd, futex i `libsqlite3`, 4,9 s CPU på 16 minuter): den forkades medan
  en annan tråd i appen var inne i SQLite. Tidsgränsen kontrolleras inne i
  processen, så appen väntade i evighet och övervakade den varje sekund (CPU i
  appen). En process som inte hört av sig och inte använder CPU stoppas nu och
  planen forkas igen (en fast varm process lämnar planen till en ny process);
  15 s efter tidsgränsen stoppar appen processen själv.

### Ändringar (main)

`a9a6eec` frö och betygsatta/senaste middagar utanför kontrollnyckeln ·
`9add71b` uppvärmning av valen som används · `5c889bc` variationsgränser och
avstängda måltidstyper utanför nyckeln · `3796929` fast planprocess forkas
igen, appen håller tidsgränsen. Varje ny test faller utan sin rättning
(nyckeltesterna: 0 återanvända rader). Processtesterna (fork) i WSL: 36/36
två gånger i följd; en gång föll `test_a_busy_warm_process_finishes…` vid
parallell körning (tidsberoende, gick igen).

### Driftsättning (UTC)

| Tid | App | Innehåll |
|---|---|---|
| 19:59:21 | `app-6a2cacebb84b-d0bd465e` | frö utanför nyckeln, uppvärmning |
| 20:40:55 | `app-5c889bc4f445-f31a67c6` | variationsgränser, avstängda måltider |
| 21:46:26 | `app-698ba2341dea-44d18e50` | fast planprocess, appens tidsgräns |

Första försöket att aktivera `698ba23` (kring 21:20) stoppades av kontrollen "Planner
CPU active": appen övervakade den fasta processen. En vanlig gästplan fick
appen att stoppa den (uppvärmningen viker för personers planer); efter
näringsuppvärmningen gick aktiveringen igenom. Rader bevarade (829
planrevisioner, 381 privata tillstånd, 4 konton).

### Kontroll efteråt (gäst, som appen skickar: butiker inom 3 km, högst 2)

- Uppvärmningen efter `698ba23`: förberedelsen klar 21:51:01, alla sju val
  (Malmö 3, Lund 4) `complete` 21:55:06; ingen fast process.
- Malmö 26 butiker, blandat: alla 2 979 receptkontroller återanvända, ändå
  49,7 s; samma val igen 38,5 s: kö/start 8 s, produktfakta 1 s,
  receptkontroll 4 s, **veckosökning 25 s**. Malmö vegetariskt (uppvärmt)
  34,2 s. Lund 12 butiker blandat (ej uppvärmt) 34,3 s. Lund veganskt
  17,2 s, igen 19,6 s.
- Före kvällens rättningar (`5fb59d3`): ett annat val i samma område började
  alltid om; efter `6a2cace` gav samma pescetariska val 34,8 s och sedan 20,0 s.

### Kvar

- Veckosökningen över många butiker (Malmö 26, högst 2) tar nu det mesta av
  tiden: 25–35 s även när alla receptkontroller är klara.
- Varma planprocesser skickar inte tillbaka det de lärt sig till appen; vad
  en persons plan kontrollerat stannar i den process som körde den.

## Återställning

Wrappern utan de nya build-filerna ger föregående app; före kvällens
uppvärmning: `app-5fb59d374b2c-7dcbef9e`; hela vägen tillbaka:
`app-f9edbdd6d4db-e92def4b`.
