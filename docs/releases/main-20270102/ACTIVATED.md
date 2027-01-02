# Betan: main-20270102, 2 januari 2027

Tre släpp samma dag. Det första var kampanjläsningen, inom ägarens stående godkännande för
insamlingen (26 december) och beställningen 1 januari. Det andra var recepten från andra sidor och
rättningen av kosten, och det tredje rättningen av allergierna i de recepten. Ägaren godkände båda samma
dag i den sessionen. Tider i UTC.

| Släpp | App | Aktiverad | Schemaläggare | Aktiverad |
|---|---|---|---|---|
| 1, `22264815` | `app-2226481a5ee2-defa1459` | 12:58 | `source-ops-2226481a5ee2` | 13:03 |
| 2, `63cccc69` | `app-63cccc69b47c-f809498b` | 14:18 | `source-ops-63cccc69b47c` | 14:23 |
| 3, `7dbeb7ad` | `app-7dbeb7add4d0-77b75049` | 16:46 | `source-ops-7dbeb7add4d0` | 16:51 |

Från `098dbcb1`.

| Ändring | Släpp | Verkan |
|---|---|---|
| #249 | 1 | Matpriserna i kampanjerna hos Hemköp, Willys, ICA, Coop, Lidl och X:-tra läses. Det som inte går att tolka säkert hålls tillbaka. Kartan visar pant, högsta antal och vikt på varor som väger olika |
| #248 | 2 | Recept från andra sidor visas som våra. Blockerade ingredienser i 41 receptvarianter är lösta |
| #250 | 2 | Kosten prövas på sidornas egna ord, och recept från Felix och Abba är med |
| #252 | 3 | Allergier hittas även när maten står först i ordet ("laxsida"), och recept med bara ett känt namn prövas lika hårt |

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
- Efter tredje bytet: rätt BUILD_ID, alla 53 områden `ready`, samma antal kampanjer på kartan, alla sju köer på
  och inga serverfel i loggen.
- Receptsessionens allergikontroll efter tredje bytet: fisk, skaldjur och nötter, 9 varor i Lund och 32 recept
  per val, inget olämpligt. Tre varor där gammal och ny kod svarar olika svarade som den nya. Vegetariskt: 35
  varor och 164 recept utan kött eller fisk.

## Kända fel

Hittade av receptsessionen efter andra bytet. De gäller recepten från andra sidor, inte Smakos egna. De två
första är rättade i släpp 3 (#252). Väntetiden är kvar och får en egen ändring.

- Recept som Smako bara har namnet på prövas svagare. Tre matjesrätter från Tasteline visas vid Vegetariskt.
- Ord som "laxsida", "torskrygg" och "kräftstjärtar" missas vid allergi: 29 lästa recept för fisk, 18 för
  skaldjur och 9 för nötter.
- `POST /api/store-map/external-recipes` tar 1–4 s i Lund, 3–7 s i Malmö och 3–12 s i Stockholm. Med fyra
  samtidiga frågor fick två inget svar på 60 s. Kallt efter tredje bytet, i Stockholm (198 butiker): första
  varan fick inget svar inom 45 s, två nya varor tog 9,6 och 13,9 s, samma vara igen 3,4–5,7 s.
- "Risotto på svamp och spenat" kan visas vid Vegetariskt fast den har kycklingbuljong. Den syntes inte i
  kontrollen.

## Bevarat och återgång

- 1 047 sparade planer, 543 personliga lägen och 4 konton, lika många före och efter båda bytena.
- Säkerhetskopior `/srv/smako/backups/20270102T123311Z` (släpp 1) och `/srv/smako/backups/20270102T140247Z` (släpp 2)
  och `/srv/smako/backups/20270102T162502Z` (släpp 3).
- Tillbaka vid behov: app `app-63cccc69b47c-f809498b` och schemaläggare `source-ops-63cccc69b47c`, app
  `app-2226481a5ee2-defa1459` och schemaläggare `source-ops-2226481a5ee2`, eller
  hela vägen till `app-098dbcb1477e-45898fef` och `source-ops-098dbcb1477e`. Receptfilen kan ligga kvar:
  de två äldsta versionerna läser den inte.

## Att följa upp

- Den 3 januari räknas kampanjerna per kedja om på kartan.
- Nästa släpp, tidigast den 3 januari på eftermiddagen, har #253–#256. Ledigt minne mäts före och efter, även
  med Stockholm öppnat, och samma frågor i Stockholm tas om mot tiderna ovan.
- Den 4 januari mäts måndagens hela hämtning mot målet.
