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
| `release/main-20261211d` (`fe125fa`) | `app-fe125fa71786-0db697ee` | ca 11:00 |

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
