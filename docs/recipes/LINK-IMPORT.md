# Recept från en länk (pilot)

Ägarbeslut 2026-12-04: börja med alternativ 1, en persons eget recept från en
länk. Smako läser ingrediensraderna och portionerna från receptsidan och
länkar till sidan för tillagningen. Receptet ligger kvar i personens egen plan
och går aldrig in i det gemensamma receptbiblioteket.

## Så fungerar det

1. I dialogen **Välj recept / Redigera recept** klistrar personen in en länk
   och väljer **Hämta ingredienserna**.
2. `POST /api/personal/recipe-from-link` (`backend/app/api/personal.py`)
   hämtar sidan och returnerar ett utkast (`recipe_link_import.py`). Inget
   sparas.
3. Dialogen fylls i. Varje rad visar receptets originaltext och, vid behov,
   vad personen ska göra. Personen granskar och sparar med den vanliga
   ändringen `edit`; planen räknas om som för andra egna recept.
4. Receptet får `source` (`RecipeSource`: länk, webbplats, hämtdatum). Planens
   kort visar länken **Så lagar du rätten: <webbplats>**. Tillagningssteget är
   en enda mening om att tillagningen finns i originalreceptet.

## Avgränsningar

- **Bara tillåtna receptsidor.** `LINKED_RECIPE_SITES` i
  `backend/app/models/recipe.py`: ICA, Arla, Köket, Coop, Tasteline,
  Recepten.se, Zeta och Mathem. Endast https; omdirigeringar måste stanna på
  listan; adresser som pekar på privata nät avvisas. Sidan får vara högst
  3 MB och hämtningen tar högst cirka 10 sekunder. Högst 20 hämtningar per
  person och 10 minuter.
- **Bara strukturerade data.** Smako läser schema.org `Recipe` i JSON-LD:
  `name`, `recipeYield` och `recipeIngredient`. Tillagningstext, bilder och
  betyg kopieras aldrig. Sidans HTML sparas inte.
- **Ingen gissad mängd.** En rad fylls i bara när mängden står i texten
  (g, kg, hg, ml, cl, dl, l, msk, tsk, krm, st, eller en förpackning med
  angiven vikt, ”1 burk … à 400 g”). Ett intervall räknas med det större
  värdet och det står på raden. Förpackningar och bitar utan vikt (”2 klyftor
  vitlök”, ”1 kruka basilika”) lämnas tomma.
- **Ingen omräkning mellan volym, styck och vikt.** Om Smakos egna recept
  räknar en vara i gram och länken anger dl, msk eller styck lämnas mängden
  tom med enheten gram, eftersom planen annars stoppas (”Vi hittar ingen vara
  att köpa …”). Anger receptet själv vikten på samma rad (”15 dl vetemjöl,
  900 g”) används den. Densitetstabellen i `recipe_volume_nutrition.py` gäller
  bara näringsuppskattning och används inte för inköpsmängder.
- **Namn.** Namnet slås upp bland de namn Smakos egna recept använder, också
  i enkel singular/plural och utan ord som ”färsk”, ”malen” och ”grovskuren”.
  Det är ett förslag som personen ser och kan ändra; produkterna väljs sedan
  som för alla egna recept. Okända namn markeras.
- **Juridik.** Ingredienslistor är i huvudsak fakta. Webbplatsens recepttext
  och dess samling (katalogskydd, upphovsrättslagen 49 §) används inte: en
  sida hämtas bara när en person själv klistrar in den, och receptet stannar i
  personens plan. Att ta in länkade recept i det gemensamma biblioteket kräver
  ett nytt ägarbeslut och en granskning av webbplatsernas villkor eller ett
  avtal.

## Mätning

Loggen skriver per hämtning webbplats, antal rader, antal ifyllda rader och
antal per status, utan länk eller person (`recipe link draft site=…`).

Första mätningen 2026-12-04, en sida vardera från ICA, Arla, Köket och
Tasteline, 55 rader:

| Status | Rader | Betydelse |
| --- | ---: | --- |
| `matched` | 15 | Mängd och enhet som Smakos recept använder |
| `unit_differs` | 18 | Känd vara, men i dl/msk/st där Smako räknar gram eller ml |
| `unknown` | 6 | Namnet används inte i Smakos recept |
| `no_amount` | 13 | Ingen mängd i receptet (salt, peppar, smör till stekning) |
| `needs_amount` | 3 | Förpackning eller bit utan vikt |

Alla fyra sidor publicerade JSON-LD (Arla med kodat `type`-attribut, som
hanteras). Den största luckan är `unit_differs`: en tredjedel av raderna
behöver att personen skriver in vikten. Nästa steg som kräver ägarbeslut är
om granskade densiteter och styckvikter får räkna om inköpsmängder för
länkade recept.

### Mot Smakos produktmatchning, 2026-12-05

`scripts/link_recipe_pilot.py` hämtade 38 middagsrecept (ICA 9, Arla 10,
Köket 9, Tasteline 10; Coop bygger sina sidor i webbläsaren och gav inga
länkar) och körde varje rad genom den ordinarie resolvern på den frysta
täckningsreferensen (Malmö, prisdata 23 oktober, uppskattat läge, samma
uppställning och klocka som CI). Utkasten ligger i `.local/link-recipes/` och
checkas aldrig in.

| Utfall | Rader | Andel |
| --- | ---: | ---: |
| Hittar köpbara varor som raden fylls i | 130 | 30 % |
| Hittar varor när personen skriver mängden i Smakos enhet | 203 | 46 % |
| Hittar ingen vara | 105 | 24 % |

Dessutom 60 rader utan mängd (salt, peppar, olja till stekning) och 17 rader
kranvatten som inte köps. 3 av 38 recept har alla rader lösbara; 19 har högst
två olösta rader.

Olösta rader har tre slags orsaker:

- **Namn som Smako inte känner**: ”torkad timjan” (”timjan” går), ”olja”
  (”rapsolja” går), ”kinesisk soja”, ”körsbärstomater” (”körsbärstomat” går),
  buljongtärningar, ”kalvfond”, ”mat- och baksmör”. Att koppla sådana namn är
  granskade alias eller receptversioner, aldrig en automatisk ersättning.
- **Varor som saknas i referensens sortiment eller matchning**: citron,
  salladslök, cashewnötter, saffran med flera. Referensen är från oktober och
  är inte dagens beta.
- **Enhet**: namn som Smakos recept inte använder får ingen känd enhet, så
  utkastet vet inte om gram, milliliter eller styck behövs.

### Hinder: middagar i biblioteksläget

`/personal` planerar alltid i biblioteksläget och skickar `recipe_choices`.
Då kräver `matches_meal` och `_check_final` ett författat `design` för varje
middag. Ett eget recept, inskrivet eller från länk, saknar det och avvisas med
”Receptet stämmer inte med dina val av matkök, antal ingredienser eller tid”.
Det är avsiktligt: val som tid och matkök kan inte kontrolleras för ett eget
recept och ska inte släppas tyst. Tidigare kraschade planeraren i stället
(`design.base_id` på `None`); det är rättat så att personen får meddelandet.
Hur egna recept ska förhålla sig till dessa val kräver ett ägarbeslut.

## Tester

`backend/tests/test_recipe_link_import.py`: radtolkning, JSON-LD, länkar och
omdirigeringar, privata adresser, API:t med begränsning, kranvatten och
varumärken, att länken sparas och att planeraren behåller den, och att en egen
middag i biblioteksläget avvisas med meddelande i stället för att krascha.
