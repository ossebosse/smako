# Betan: lasagnen per kedja och kommun (2026-12-11, tre släpp)

Ägaren 2026-12-11: "Åtgärda alla fel sedan kom med prisskillnaderna. Aktivera
på betan med rättningarna om det krävs."

## Ändringar (grenen `fix-lasagne-chains`)

- ICA:s cirka-förpackningar ("Lök gul ca 180 g", 1,96 kr) kostade 5–7 gånger
  för lite: Primat gav förpackningspriset som kilopris. `primat.py` anger
  priset per kg och `user_pricing.py` räknar om rader byggda före rättelsen.
- Smör känner igen kedjornas namn ("Smör Normalsaltat 80%", "Smörstav 82%").
- En rad på inköpslistan köper inte snacks ("Smör Havssalt Majskakor").
- Ägarens begäran: torra lasagneplattor och riven Parmigiano Reggiano i alla
  kedjor efter förpackningens vikt (`PACKAGE_WEIGHT_IDENTITIES`), även Coops
  hylla "Lasagne" och namn som "Riven Parmigiano Regggiano".
- Krossade och passerade tomater räknas inte som avrunna konserver. Mängden var
  okänd, så ingen ICA-korg kunde köpa dem. Det slår igenom när nattens
  prisuppdatering läser om Primat-raderna.
- Butikstaket och priskorgen säger på svenska vad som saknas i stället för
  "No complete basket can be built with the selected stores."

## Driftsättning (UTC)

| Releasegren | App | Aktiverad |
|---|---|---|
| `release/main-20261211b` (`5f0f986`) | `app-5f0f986dd1f8-ac3f2fa5` | 09:24 |
| `release/main-20261211c` (`2cb83b6`) | `app-2cb83b64bf79-e2949b06` | 10:34 |
| `release/main-20261211d` (`fe125fa`) | `app-fe125fa71786-0db697ee` | 11:03 |
| `release/main-20261211e` (`0cb3469`) | `app-0cb3469397f9-cbc93465` | aldrig aktiv, återställd |
| `release/main-20261211f` (`de2169a`) | `app-de2169a79b1e-b7948e32` | 17:21 |
| `release/main-20261211g` (`43fed02`) | `app-43fed02c83dd-85926d32` | kväll |

Alla tre: `prepare --whole-files`, endast granskade filer ändrade,
importkontroll utan nätverk, backup före byte, `/ready` för 22350 och 21120.
Ingen prisuppdatering eller insamling kördes av släppen.

## Lasagne bolognese, 2 portioner, en butik (beta efter släpp d)

| Kedja | Lund | Malmö |
|---|---|---|
| Hemköp | 221,57 (Brunnshög) | 218,58 (Kronprinsen) |
| Coop | 207,84 (Stora Coop Lund) | 209,12 (Forum Jägersro, Stora Coop Stadion) |
| ICA | väntar på nattens uppdatering (krossade tomater) | samma |
| Willys | saknar torra lasagneplattor i datan | samma |

Två butiker valfritt: Lund 186,47, Malmö 178,41.

Kvar: "billigaste av kedjans butiker" för Coop och ICA i Malmö hinner inte
inom tidsgränsen (63 s), fast varje butik för sig svarar på 7 s. Willys data är
från 2026-11-26 och innehåller bara färska lasagneplattor.

## Släpp e och f (kväll)

- e (Willys sidstorlek) byttes in men aktiveringen avbröts efter bytet:
  `docker inspect` på en behållare som försvann mellan `docker ps` och
  inspektionen (en tillfällig profileringsbehållare med `--rm`, startad från
  denna session). Aktiveringen återställde `app-fe125fa71786-0db697ee`; betan
  svarade 502 i cirka två minuter. Kör inga egna behållare under en aktivering.
- f = main `2b71c32`: Willys reläsidor om 100 godtas (30 eller 100, samma
  storlek inom en körning), rött och vitt matlagningsvin för ICA och Coop
  (ägarbeslut 2026-12-05: matlagningsvin är dagligvara), butikslistan märker
  butiker med bara veckans erbjudanden och `scripts/chain_recipe_check.py`.
  Första försöket stoppades säkert ("Planner CPU active"), andra lyckades.

## Kontroll efter f (`scripts/chain_recipe_check.py`, 2 portioner, en butik)

| Recept | Kedja | Lund | Malmö |
|---|---|---|---|
| Bolognese | Coop | 207,84 (Stora Coop Lund) | 209,12 (Stora Coop Stadion) |
| Bolognese | Hemköp | 221,57 (Brunnshög) | 218,58 (Kronprinsen) |
| Bolognese | ICA | inget fullt pris | inget fullt pris |
| Bolognese | Willys | saknar lasagneplattor | saknar lasagneplattor |
| Al ragù | Hemköp | 391,57 | 383,88 |
| Al ragù | Coop | stoppas av olivolja | stoppas av olivolja |

Kvar:
- Willys: det lokala reläet har inte levererat sedan 2026-11-26. 3 dec
  stoppades det av sidstorleken (rättat i f); 10 dec och 11 dec av att
  SSH-namnet `smako` saknas i `~/.ssh/config` (filen ändrad 2026-12-04).
  Ny reläversion `e4b4cc219317` är installerad och klarar `-CheckInstall`;
  den schemalagda uppgiften pekar fortfarande på `acee3a203466`.
- Al ragù hos Coop: olivoljeraden kräver granskade produkter
  (`owner-approved-products-20261130.json`), och listan har inga Coop-GTIN.
- Selleri: Coop har både Stjälkselleri 350 g (21,90) och Eko 200 g (30,90);
  planen tar Eko och 350 g syns inte bland kandidaterna. Orsak ej funnen;
  nästa steg är produktspårning. Coops eget jämförpris för Eko (56,18 kr/kg)
  motsvarar 550 g, inte de angivna 200 g.
- Malmö "billigaste av kedjan": kall kostnad är skalning av hela biblioteket
  i varje planprocess (`_registered_portions`, cirka 45 s). Ett försök att
  värma upp i webbprocessen gav ingen mätbar vinst i en isolerad behållare och
  togs inte med.
- CI på main: 63 tester faller, samma uppsättning sedan 2026-12-10; inga nya.

## Släpp g: olivolja i alla kedjor

Olivoljeraden i expansionen har bara en definition; den granskade listan
(2026-11-30) hade ICA, Zeta, Grappolini och Fontana men inga Coop-oljor. Ny
namnregel med deklarerad ml-volym (`intake_product_links.PACKAGE_WEIGHT_IDENTITIES`),
prövad mot alla produkter med "oliv" i Lund och Malmö. Al ragù efter g:
Coop 335,23 (Lund) / 336,51 (Malmö), Hemköp 351,21 / 343,52.

Genomgång av rader med bara definition (168 som dagens bibliotek använder):
en statisk räkning med `product_form_compatible` gav falska nollor (mynta
hos Hemköp köps i en riktig plan men räknades som 0), så den används inte som
underlag. Ett tillförlitligt underlag kräver riktiga planer per kedja.
