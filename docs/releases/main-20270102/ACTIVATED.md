# Betan: main-20270102, 2 januari 2027

Två släpp samma eftermiddag. Det första var kampanjläsningen, inom ägarens stående godkännande för
insamlingen (26 december) och beställningen 1 januari. Det andra var recepten från andra sidor och
rättningen av kosten, som ägaren godkände samma dag i den sessionen. Tider i UTC.

| Släpp | App | Aktiverad | Schemaläggare | Aktiverad |
|---|---|---|---|---|
| 1, `22264815` | `app-2226481a5ee2-defa1459` | 12:58 | `source-ops-2226481a5ee2` | 13:03 |
| 2, `63cccc69` | `app-63cccc69b47c-f809498b` | 14:18 | `source-ops-63cccc69b47c` | 14:23 |

Från `098dbcb1`.

| Ändring | Släpp | Verkan |
|---|---|---|
| #249 | 1 | Matpriserna i kampanjerna hos Hemköp, Willys, ICA, Coop, Lidl och X:-tra läses. Det som inte går att tolka säkert hålls tillbaka. Kartan visar pant, högsta antal och vikt på varor som väger olika |
| #248 | 2 | Recept från andra sidor visas som våra. Blockerade ingredienser i 41 receptvarianter är lösta |
| #250 | 2 | Kosten prövas på sidornas egna ord, och recept från Felix och Abba är med |

- Släppet delades för att #248 utan #250 hade visat rätter med kött för den som valt Vegetariskt.
- De nyss lästa kampanjerna syns efter nästa insamling, på morgonen den 3 januari. Pant och högsta antal
  syntes direkt.

## Mätning av morgonen

Dagens listor med #244 och #246, svensk tid:

| Steg | 2 januari | 1 januari |
|---|---|---|
| Sista kampanjinsamlingen klar | 07:37 | |
| Stockholms lista med dagens kampanjer | 06:42 | |
| Sista nya kommunen klar | 09:21 | 10:19 |

Ägarens mål, klockan 9–10, nås på en vanlig dag. Stockholms lista byggdes om 09:35 med nya grundpriser
från ICA. Natten till måndag läses även grundpriserna, och den mäts den 4 januari.

## Prov

- De fem kontrollerna på `main` var gröna för båda versionerna.
- Kampanjläsningen jämfördes med den gamla på serverns sparade sidor. Inga rader försvann.
- Efter första bytet: rätt BUILD_ID, 1 322 butiker på kartan med samma antal kampanjer som före, och
  inga serverfel i loggen.
- Efter andra bytet: rätt BUILD_ID, alla 53 områden `ready`, samma antal kampanjer på kartan, alla sju köer på
  och inga serverfel i loggen.
- Receptfilen byttes 14:29 av receptsessionen: 2 795 recept, sha256
  `f1e32782112395ef67719382cdee77345640c2da630e7bcc1c3edb616fb0c825`. Den gamla (2 369 recept) ligger kvar som
  `external-recipes-20270101.json` i samma mapp.
- Receptsessionens kontroll i Lund, Malmö och Stockholm: recept från Arla, Zeta, Recepten.se, Felix och Abba
  visas, och inga lästa recept med kött visas vid Vegetariskt.

## Kända fel

Hittade av receptsessionen efter bytet. De gäller recepten från andra sidor, inte Smakos egna. Kortet säger
"Kontrollera själv". En rättning kommer som egen PR.

- Recept som Smako bara har namnet på prövas svagare. Tre matjesrätter från Tasteline visas vid Vegetariskt.
- Ord som "laxsida", "torskrygg" och "kräftstjärtar" missas vid allergi: 29 lästa recept för fisk, 18 för
  skaldjur och 9 för nötter.
- `POST /api/store-map/external-recipes` tar 1–4 s i Lund, 3–7 s i Malmö och 3–12 s i Stockholm. Med fyra
  samtidiga frågor fick två inget svar på 60 s.

## Bevarat och återgång

- 1 047 sparade planer, 543 personliga lägen och 4 konton, lika många före och efter båda bytena.
- Säkerhetskopior `/srv/smako/backups/20270102T123311Z` (släpp 1) och `/srv/smako/backups/20270102T140247Z` (släpp 2).
- Tillbaka vid behov: app `app-2226481a5ee2-defa1459` och schemaläggare `source-ops-2226481a5ee2`, eller
  hela vägen till `app-098dbcb1477e-45898fef` och `source-ops-098dbcb1477e`. Receptfilen kan ligga kvar,
  för de versionerna läser den inte.

## Att följa upp

- Den 3 januari räknas kampanjerna per kedja om på kartan.
- Den 4 januari mäts måndagens hela hämtning mot målet.
