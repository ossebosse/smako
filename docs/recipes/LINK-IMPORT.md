# Recept från en länk (pilot)

Ägarbeslut 2026-12-04: börja med alternativ 1, en persons eget recept från en
länk. Smako läser ingrediensraderna och portionerna från receptsidan och
länkar till sidan för tillagningen. Receptet ligger kvar i personens egen plan
och går aldrig in i det gemensamma receptbiblioteket.

## Läsa i förväg för kartan (ägarbeslut 2027-01-01)

Kartan visar recept från andra sidor som Smakos egna, se
[STORE-MAP.md](../STORE-MAP.md). Då behöver ingredienserna vara lästa innan någon
trycker. `scripts/read_external_recipes.py` läser dem från adresserna i
`external-recipe-links.json`:

```
python scripts/read_external_recipes.py --output <mapp>/external-recipes.json --limit 25
```

- Bara fakta sparas: namn, portioner, tid och ingrediensrader. Aldrig metod,
  bilder eller beskrivning. Filen ligger utanför Git.
- En sida i taget per webbplats med minst en halv sekunds paus (normalt en),
  robots.txt följs enligt RFC 9309, och fem fel i rad stoppar webbplatsen.
  Avbryts körningen fortsätter nästa där den slutade. Ett recept läses om efter
  180 dagar och tas bort om sidan är borta.
- Full läsning är 2 371 sidor och är insamling av data. Den kräver ägarens
  godkännande varje gång och ingår inte i något schema.

Granskning av villkoren 2027-01-01 och 2027-01-02. Alla tillåter receptsidorna i robots.txt.

| Webbplats | Recept i listan | Villkor | Läses i förväg |
|---|---|---|---|
| Arla | 1 617 | inga användarvillkor hittade | ja |
| Zeta | 590 | inga användarvillkor hittade | ja |
| Recepten.se | 164 | "Avtal" säger inget om läsning eller kopiering | ja |
| Felix | 153 | Orkla: får kopieras och lagras om källan anges; kommersiellt bruk nämns inte | ja, sedan 2027-01-02 |
| Abba | 274 | samma villkor som Felix (Orkla) | ja, sedan 2027-01-02 |
| Tasteline | 2 529 | punkt 4: bara privat, icke-kommersiellt bruk | nej |

Att inga villkor hittades är inte ett tillstånd. Katalogskyddet
(upphovsrättslagen 49 §) kan gälla den som hämtar en väsentlig del av en
samling. Säger en webbplats nej tas den bort ur `READ_AHEAD` i
`external_recipe_facts.py`; då visas bara namn och länk igen.

En ny webbplats läses med `--addresses` (en adress per rad) och läggs sedan i listan
med `scripts/build_external_recipe_links.py --add`, som tar namnen från sidorna och
behåller allt som redan står där.

### Fler webbplatser, granskade 2027-01-02

Ett femtiotal svenska receptsidor provades med några sidor vardera. Andelen är hur
många ingrediensrader som fick en mängd Smako kan köpa, mätt på 4–6 recept (Arla 80 %,
Zeta 65 % på 12).

| Läge | Webbplatser |
|---|---|
| Går att läsa, inga villkor hittade. Ägaren frågar först. | Valio (97 %, minst 1 190 recept; rader med mängden 0 stoppar läsaren), Kungsörnen (91 %, 500), Scan (85 %, 980), Kronfågel (80 %, 575) |
| Går att läsa, inga villkor hittade. Inte beslutat. | Lidl, Recept.se, Santa Maria, Guldfågeln, Svenskt Kött, Matklubben, GoGreen, Fontana |
| Villkoren begränsar eller förbjuder kommersiellt bruk | Köket, Hemköp, Kokaihop, Findus, Diet Doctor |
| Ingen ingredienslista i det format Smako läser | Undertian, Landleys Kök, Vegomagasinet, Jävligt gott, Receptfavoriter |

### Instagram, granskat 2027-01-02

Instagrams villkor förbjuder automatisk insamling utan tillstånd. Länkar därifrån
läses därför inte. Receptet står ofta i bildtexten. Metas API ger bildtexter för
högst 30 hashtaggar per vecka, bara inlägg från det senaste dygnet, efter
granskning av appen. Det som återstår är att personen själv klistrar in texten.
Ett prov på en bildtext: utan symboler och med en vara per rad förstod Smako 11 av
14 rader; med symbolerna kvar ingen.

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
   kort visar knappen **Laga efter receptet hos <webbplats>**. Tillagningssteget är
   en enda mening om att tillagningen finns i originalreceptet.
5. **Ägarbeslut 2026-12-06: ett recept från en länk läggs alltid till.** En
   rad som personen lämnar utan mängd sparas i `Recipe.unpriced`
   (`UnpricedIngredient`: namn och receptets originaltext, högst 40). En rad
   med mängd vars livsmedel ingen vald butik säljer (`DATA_BLOCKED`) hoppas
   över i `clean_recipe` och `basket` i stället för att stoppa planen. Båda
   står i `checks.unpriced_ingredients` (pass, recept, namn, mängd eller
   text). Planens kort säger direkt efter sparandet **Okänt pris: …**, och
   inköpslistan har efter totalen blocket **Okänt pris – köp själv**;
   totalen räknas utan dem. Bara recept med `source` får detta; ett eget
   recept utan länk behöver fortfarande en vara och en mängd på varje rad.
   Kost, allergier och Ät inte prövas som förut på de rader Smako känner;
   en rad med okänt pris har ingen vara Smako kan kontrollera.

## Avgränsningar

- **Bara tillåtna receptsidor.** `LINKED_RECIPE_SITES` i
  `backend/app/models/recipe.py`: ICA, Arla, Köket, Coop, Tasteline,
  Recepten.se, Zeta och Mathem. Coop står kvar som källa för sparade recept,
  men en Coop-länk ger meddelandet att sidan inte går att läsa
  (`UNREADABLE_SITES`): kontrollerat 2026-12-05 har Coops receptsidor bara ett
  recept-id i HTML:en och hämtar ingredienserna med skript. Coops
  webbplatskarta listar 9 246 receptsidor, men sidorna har samma uppbyggnad.
  Endast https; omdirigeringar måste stanna på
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
- **Salt finns hemma (ägarbeslut 2026-12-06).** En rad med salt köps aldrig,
  vilken mängd receptet än anger (”1 tsk salt”, ”2 krm havssalt”, ”salt och
  peppar”). Den får status `pantry` och notisen ”1 tsk salt i receptet; Smako
  räknar med att du har salt hemma”. Smaksatt salt (örtsalt, vitlökssalt)
  köps som andra varor. ”En nypa” av något annat räknas som efter smak
  (ägarbeslut 2026-12-05).
- **Peppar och kryddor utan mängd (ägarbeslut 2026-12-07).** Peppar utan
  mängd (”vitpeppar, nymalen”) finns hemma, som salt. En annan torkad krydda
  (`DRIED_SPICES` i `staples.py`) utan mängd eller i styck (”muskot,
  finriven”, ”1 lagerblad”) köps som en förpackning av den minsta storleken i
  personens område (`fill_packs`). En krydda med mått (”1 tsk muskot”)
  räknas som vanligt.
- **Smaksättare utan mängd (ägarbeslut 2026-12-08).** En smaksättare som
  håller länge (`LONG_KEEPING_CONDIMENTS` i `staples.py`: vinäger och ättika,
  soja-, fisk-, ostron-, hoisin-, ponzu- och worcestershiresås, senap,
  Tabasco, sriracha, sambal oelek och sweet chilisås) utan mängd köps som en
  förpackning av den minsta storleken, som en krydda. Det som blir över går
  till skafferiet. Med mängd (”1 msk balsamvinäger”) räknas den som vanligt.
- **Delar av rätten är rubriker (2026-12-07).** En rad utan mängd som börjar
  med stor bokstav och följs av rader med mängd (”Köttfärssås”,
  ”Ostbechamel” på Köket) är en rubrik för raderna som gör den delen, inte en
  vara att köpa. Bara på sidor där övriga rader börjar med liten bokstav eller
  en siffra.
- **Omräkning till gram med granskade vikter (ägarbeslut 2026-12-05).** Om
  Smakos recept räknar en vara i gram och länken anger dl, msk, tsk, krm eller
  styck räknas mängden om med en granskad vikt för just det livsmedlet:
  Matvaretabellens publicerade vikt för 1 dl, 1 msk, 1 tsk, en hel bit eller
  en vitlöksklyfta (`backend/app/data/link_import/amount-conversions-20261216.json`,
  skapad av `scripts/import_link_amount_conversions.py` med källa, tid och
  hash). Ägg räknas som medelstora ägg med Smakos standardvikt. Raden får
  status `converted` och notisen ”ungefärlig vikt enligt Matvaretabellen”;
  personen ser mängden och kan ändra den. Anger receptet själv vikten på samma
  rad (”15 dl vetemjöl, 900 g”) går den först. Saknas en granskad vikt (till
  exempel oliver i styck) lämnas mängden tom som tidigare. Styckvikterna
  gäller en hel bit; Smakos ätbara mängd kan därför bli något för stor, aldrig
  för liten. Omräkningen gäller bara utkast från länk, inte Smakos egna recept
  eller näringsberäkningen.
- **Namn.** Namnet slås upp bland de namn Smakos egna recept använder, också
  i enkel singular/plural och utan ord som ”färsk”, ”malen”, ”riven” och
  ”grovskuren”. Finns det inte där används granskade namn
  (`backend/app/data/link_import/name-aliases.json`, ägarbeslut 2026-12-05):
  samma livsmedel i samma form, till exempel ”torkad timjan” → timjan
  (Smakos timjan är torkad), ”japansk soja” →
  sojasås, och ”olja” → rapsolja som förslag. Torkad basilika kopplas inte,
  eftersom Smakos basilika är färsk. Det är ett förslag som personen ser och
  kan ändra; produkterna väljs sedan som för alla egna recept. Okända namn
  markeras.
- **Egna recept och planens val (ägarbeslut 2026-12-05).** Personen har valt
  rätten själv, så den tas med även om den inte stämmer med valen av matkök,
  tid och antal ingredienser; de valen gäller Smakos bibliotek. Kost,
  allergier och Ät inte kontrolleras som vanligt. Kortet visar tiden som
  receptsidan anger (`totalTime`) och att receptet inte jämförs med valen.
- **Juridik.** Ingredienslistor är i huvudsak fakta. Webbplatsens recepttext
  och dess samling (katalogskydd, upphovsrättslagen 49 §) används inte: en
  sida hämtas bara när en person själv klistrar in den eller trycker på den på
  kartan, och receptet stannar i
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

### Efter ägarbesluten, 2026-12-05

Samma 38 recept och samma referens, med omräkning, granskade namn och egna
middagar tillåtna (`resolution-20261205-c.json`, lokalt):

| Utfall | Före | Efter |
| --- | ---: | ---: |
| Hittar köpbara varor som raden fylls i | 130 (30 %) | 300 (68 %) |
| Hittar varor när personen skriver mängden | 203 (46 %) | 54 (12 %) |
| Hittar ingen vara | 105 (24 %) | 84 (19 %) |
| Recept där alla rader hittar varor | 3 | 6 |
| Recept med högst två olösta rader | 19 | 26 |
| Hela inköpslistor som klarar kontrollen | 0 | 6 |

163 rader räknades om till gram. De sex inköpslistorna (54–146 kr, Malmö,
oktoberdata) klarade planerarens slutkontroll; tidigare stoppades alla av
regeln för egna middagar. Kvar som olösta är främst namn som saknar ett
granskat motsvarande namn: buljongtärningar, kalvfond, ”mat- och baksmör”,
cocktail- och körsbärstomater, torkad basilika, vitt vin och
matlagningsyoghurt.

### Fler vikter och tolkningar, 2026-12-05

Vikter för ytterligare elva livsmedel (parmesan, färska örter, ingefära, ris,
pasta, rismjöl, krossade tomater), fler bråktecken (”1⅖ kg”), ”600 – ca 700 g”
och ”X eller Y”, där den första varan Smako känner används och raden säger
det (`resolution-20261205-d.json`): 306 rader (69 %) hittar varor som de fylls
i, 49 (11 %) när personen skriver mängden och fortfarande 84 (19 %) ingen
vara. Tolkningen av raderna är alltså nära taket. Av de 84 är 74 namn som
Smakos 345 receptnamn inte har, och 10 namn Smako har men saknar varor för i
referensdatan (saffran, salladslök, ostronsås, cashewnötter med flera).

En provkörning där namnen matchades som en fri rad i inköpslistan (namn och
butikens kategori) hittade varor för 28 av 84 rader, men flera var fel vara:
”vitt vin” gav alkoholfritt vin, ”ättika” även rengöringsättika, ”citroner”
även citronyoghurt och ”frysta eller färska kycklingklubbor” frysta
dumplings. Okända namn får därför inte kopplas automatiskt; de kräver att
personen väljer varan eller att namnet granskas in i Smakos katalog.

### Efter de fyra ägarbesluten om varor, 2026-12-05

Granskad katalog för femton namn, ”mat- och baksmör” som smör, portioner,
buljongtärning som 5 dl buljong och vin/sprit som Systembolaget
(`resolution-20261205-f.json`, samma 38 recept och referens):

| Utfall | Förra mätningen | Nu |
| --- | ---: | ---: |
| Hittar varor som raden fylls i | 306 | 337 |
| Hittar varor när personen skriver mängden | 49 | 44 |
| Hittar ingen vara automatiskt | 84 | 54 |
| Köps på Systembolaget eller är kranvatten | 17 | 21 |
| Hela inköpslistor som klarar kontrollen | 6 | 11 |

Mätningen kan inte välja varor åt personen. De 54 raderna utan vara är
just de rader där personen nu kan trycka ”Välj vara” och välja i butikens
sortiment; en ”1 burk”-rad får då förpackningens mängd.

**Buljong.** Smakos normalisering gör ”kycklingbuljong” till ”buljong”, och
den matchar i dag all buljong i referensen: kött, fisk, grönsak och även
”Buljong Grädde”. Tre av de elva listorna (kycklinggryta, Marry me chicken,
ICA:s köttfärssås) köper kycklingbuljong den vägen; två (chili con carne,
köttfärslimpa) har köttbuljong vars 19 träffar inte är granskade. Regeln är
äldre än länkimporten och påverkar alla recept med de namnen. Den behöver
rättas i normaliseringen innan buljong kan få granskade varor. (Rättat
samma dag, se nästa avsnitt.)

### Åtta åtgärder mot de största hindren, 2026-12-05

1. **Buljong per sort.** Kyckling-, höns-, grönsaks-, kött-, ox-, kalv-,
   fisk- och svampbuljong behåller sina namn och har granskade tärningar och
   buljong i ml färdig buljong. ”buljong” utan sort är oförändrat.
2. **Fler vikter.** Matvaretabellens vikter för 88 livsmedel (40 nya), cm
   ingefära, stjälk selleri och ark nori. Körsbärstomater ingår inte:
   butikerna säljer bara konserverade under det namnet. ”En nypa” är inte
   definierad; det är ett ägarbeslut.
3. **Billiga namn.** Olivolja classico/fruttato, jungfruolivolja,
   paprikakrydda, ”honung flytande” och turkisk yoghurt (som
   matlagningsyoghurt).
4. **Granskade varor.** `scripts/review_linked_names.py` samlade kandidater
   för 38 namn; 25 namn med 165 varor godkändes (naturell vara av samma slag;
   smaksatt, lätt, vegansk, sojabaserad, fryst eller i annan form uteslöts).
   Ej godkända: passerade och soltorkade tomater (normaliseringen gör dem
   till färsk ”tomat”, se nedan), shiitake (bara torkad finns), oxfond (bara
   med rödvin), matlagningsvin (färgen saknas i receptraden), naanbröd och
   vaniljstång (räknas i styck), och namn utan varor i referensen.
5. **Rubriker, radbrytningar och valfria rader.** ”ev.”, ”gärna”, ”till
   servering”, ”X - anteckning”, hopskrivna ord (”nymalensvartpeppar”) och
   ”bland-, vego- eller nötfärs”.
6. **Rader utan mängd.** Baslivsmedel (salt, peppar, olja …) räknas som
   ”Har du hemma?”; andra blir rader där personen skriver mängden. Rättelse
   av en tidigare uppgift: rader utan mängd tappades inte tyst, dialogen
   listade dem i en notis. Nu blir de rader i stället. ”1 burk” utan vald
   vara får den vanliga förpackningen i personens område, ”1 kruka” den
   minsta.
7. **Kö av personers val.** `scripts/linked_pick_queue.py` räknar, skrivskyddat,
   hur många olika personer som valt samma varor för ett namn (minst två).
   Underlag för granskning, aldrig ett automatiskt godkännande.
8. **Större urval.** 249 recept från ICA, Arla, Köket, Tasteline, Zeta,
   Mathem och Recepten.se (`drafts-20261205-large.json`, lokalt). Coops
   receptlista ritas med skript och kunde inte samlas.

Samma referens (Malmö, oktoberdata); ”före” är koden före åtgärderna:

| 249 recept | Före | Efter |
| --- | ---: | ---: |
| Rader som hittar varor som de fylls i | 1 566 | 1 821 |
| Rader som hittar varor när personen skriver mängden | 434 | 311 |
| Rader utan mängd som personen måste fylla i | 411 | 202 |
| Räknas som ”Har du hemma?” / valfria | – | 183 / 10 |
| Rader där ingen vara hittas automatiskt | 648 | 511 |
| Recept där alla rader hittar varor (och listan klarar kontrollen) | 37 | 47 |
| Recept klara utan att personen skriver något | 8 | 15 |

| De första 38 recepten | Förra mätningen | Nu |
| --- | ---: | ---: |
| Rader som hittar varor som de fylls i | 337 | 355 |
| Rader utan vara automatiskt | 54 | 49 |
| Hela inköpslistor som klarar kontrollen | 11 | 13 |
| Recept klara utan att personen skriver något | 3 | 7 |

Kvar överst bland raderna utan vara: salladslök (17), schalottenlök (13),
äggula, färsk timjan och rosmarin (som tidigare felaktigt blev Smakos torkade),
5-minuterssill, apelsin, saffran och rostade sesamfrön.

**Äldre regler i normaliseringen.** ”passerade tomater” och ”soltorkade
tomater” blev ”tomat” (färsk), och ”torsk” blev ”fisk”. Det gällde fritext
och varunamn, inte Smakos bibliotek (där har varje ingrediens eget namn och
form). Rättat samma kväll; se ”Formen i normaliseringen” i
`docs/PLANNING-ARCHITECTURE.md`.

### Ägarbesluten och två granskade omgångar, 2026-12-05/06

Ägaren godkände förslagen för de största hindren:

- **Granskade varor.** Omgång 3: 26 namn (salladslök, schalottenlök,
  saffran, passerade och soltorkade tomater, färsk timjan och rosmarin,
  rött och vitt matlagningsvin, filmjölk, banan, päron, rucola, kålrot,
  hela pepparkorn med flera). Omgång 4: 33 namn (malen vit- och
  kryddpeppar, gula och bruna senapsfrön, naturella, saltade och rostade
  cashewnötter, saltade jordnötter, hel kyckling, klubbor, ben, vingar,
  innerfiléer och färs av kyckling, kanelstång, torkad och färsk dragon,
  färsk oregano, körvel och spenat, körsbärstomater på burk, ättika 24 %,
  carnaroli- och grötris, prosciutto crudo, grön pesto, salsiccia,
  snabbnudlar med kycklingsmak, Tabasco, laxsida, svensk ansjovis, jäst för
  söta degar och tärnat bacon). Ett godkännande utan GTIN kan ange märke och
  förpackning, så att färsk och torkad vara med samma namn hålls isär.
- **Radtolkning.** ”En nypa” är efter smak. Färg eller form efter komma
  (”matlagningsvin, rött”, ”sill, inlagd”) hör till namnet när det namnet
  är granskat. Ostens ålder (”22 mån”, ”D.O.P. 14 månader”) är en notis.
  Hopskrivna ord (”finhackadevitlöksklyftor”, ”finrivenParmigiano”),
  ”handfull”, ”gullök” och ”torkade lasagneplattor” tolkas. Salt finns
  alltid hemma (ägarbeslut 2026-12-06).
- **Äggula** räknas ur hela ägg (cirka 17 g per medelstort ägg) också i
  egna recept.
- **Vikter.** 17 nya livsmedel från Matvaretabellen, bland andra färsk
  timjan och rosmarin, passerade tomater, pesto, grötris och färsk spenat
  (`amount-conversions-20261206.json`, samma källhash som förut).
- **Coop** ger ett meddelande om att sidan inte går att läsa.
- **Dialogen** klickades igenom i Edge: hämtning, ifyllda rader och sparad
  källa. Raderna ”I receptet: …” får full bredd och omräkningsnotisen visas
  inte två gånger.

| 249 recept, samma referens | Efter förra omgången | Efter omgång 3 | Efter omgång 4 och salt |
| --- | ---: | ---: | ---: |
| Rader som hittar varor som de fylls i | 1 821 | 1 923 | 1 864 |
| Hittar varor när personen skriver mängden | 311 | 358 | 359 |
| Rader där ingen vara hittas automatiskt | 511 | 355 | 276 |
| ”Har du hemma?” | 183 | 190 | 345 |
| Recept där alla rader hittar varor | 47 | 79 | 102 |
| Recept klara utan att personen skriver något | 15 | 22 | 29 |

Ifyllda rader sjunker i sista kolumnen eftersom 155 saltrader nu räknas som
hemma i stället för att köpas (utan saltregeln: 1 982 ifyllda, 277 utan
vara, 101 hela recept).

**Inte godkänt** (finns inte i referensens sortiment, eller är inte ett
livsmedel): äppelcidervinäger, blåmusslor, forellrom, inläggningssill,
grovkornig dijonsenap, färsk shiitake, rostade sesamfrön (att använda
orostade vore en ersättning), röd currypasta (bara Panang), ”färska örter”
och ”blandad svamp”. Vaniljstång, naanbröd, päron och avokado i styck saknar
publicerad vikt per styck; raden fylls i när personen skriver vikten.
Matlagningsvin utan färg och kokosolja (säljs i ml, recepten räknar gram)
stoppas fortfarande.

### Ägarbeslut 2026-12-06: köttfärs, körsbärstomater, oxfond och skal

- **Köttfärs är nötfärs.** Recept som vill ha blandfärs skriver det.
- **Ett val i receptet frågas, det görs inte.** När en rad erbjuder varor
  Smako känner (”köttfärs nöt- eller blandfärs”)
  visar dialogen en knapp per vara under ”Receptet låter dig välja. Vilken
  vill du ha?”, namnfältet står tomt och receptet sparas först när varje
  sådan rad har en vara. Mängden står kvar om enheten är densamma. Känner
  Smako bara en av varorna används den, och raden säger det.
- **Färska körsbärstomater** säljs som körsbärs-, cocktail-, vinbärs- eller
  babyplommontomater (cocktail- och babyplommontomater i referensen hos
  Willys, Hemköp, City Gross och ICA). Stora plommontomater, tomatmix och
  tomater på burk ingår inte. ”1 burk körsbärstomater” är de konserverade.
- **Oxfond.** Den förra rapporten sade fel: rader med oxfond hittade varor,
  men bara genom planerarens fria namnmatchning, och dialogen visade namnet
  som okänt. Butikerna i referensen säljer oxfond som ”Oxfond med Rödvin”
  (Garant, Touch of Taste); vinet ingår i fonden och det är den oxfond
  recepten menar. Den är nu granskad. Knorrs Fond du Chef (anges som utspädd
  mängd) och ICA:s ”Fond” utan sort ingår inte.
- **Rivet skal är hela frukten.** ”zest av 1 citron” och ”rivet skal och
  saft av ½ citron” blir så många citroner; en mängd skal (”1 msk finrivet
  citronskal”) blir hela frukter räknat lågt, så att det aldrig köps för
  få: en citron ger cirka 2 tsk skal, en lime 1 tsk och en apelsin 1 msk.
  Raden säger mängden i receptet och hur många frukter Smako räknar med.
- **Mätt på samma 249 recept** (före valfrågan; piloten räknar en valrad
  som den första varan): rader som inte löses 276 → 264, utan mängd
  184 → 175, recept där varje matrad löses 102 → 108 och recept klara utan
  att skriva något 29 → 30.

### Sjätte granskade omgången, 2026-12-06

De 264 rader som inte löstes hade 246 olika namn: ingen enskild vara
stoppade mycket. Två slags hinder återstod, ordalydelse och varor utan
granskning.

**Ordalydelse.**
- En kvist är ett förpackningsord även när den skrivs ihop med örten
  (”2 timjankvistar”, ”persiljekvistar”). En kvist är färsk ört där Smako
  har den, också ”1 kvist timjan”.
- ”krukar” räknas som kruka.
- ”1/2 - ev 1 dl” räknas som spannet 1/2–1.
- Fler beredningsord som bara säger hur varan är skuren eller tinad:
  finstrimlad, tinade, grovt (hackade), tjock- och tunnskurna.
- ”Eko” före namnet är en notis; hur mycket ekologiskt personen köper
  följer personens egna val.
- ”eller motsvarande mängd” stryks.
- Pluraländelser inom parentes (”shiitakesvamp(ar)”) hör till ordet.
- Saker som inte är mat (grillspett, rökflis, steksnöre, bakplåtspapper)
  köps inte, och raden säger det.
- Granskade namn: extrajungfru olivolja (också ”Classico”) är olivolja,
  och en grön chilifrukt är en grön chili.

**Granskade varor** (`review-b6.csv`, `review-b6b.csv`): pärllök,
mandelspån och rostade mandelspån (två varor), fransyska (inte lövbiff),
färskt ankbröst, röd stenbitsrom, forellrom, skånsk senap, kvarngryn, kyld
pajdeg, vita minimarshmallows, malen ingefära, hel spiskummin, vitost,
pancetta och tärnad pancetta (två varor), rökt sidfläsk, grytbitar av nöt,
marinerade kronärtskockor, inlagd jalapeño, tikka masala-kryddmix,
revbensspjäll, surdegsbaguette och dumlekola. ”Soltorkade tomater i olja”
är Smakos soltorkade tomater, som redan är de på burk.

Rättelse: forellrom stod tidigare som inte godkänd. Butikerna säljer den som
regnbågsrom, rom från regnbågsforell, och den är nu granskad. Revbensspjäll
säljs som revben.

**Mätt på samma 249 recept** (`resolution-large-m.json`): rader som inte
löses 264 → 230, ifyllda och lösta 1 885 → 1 910, lösta när mängden skrivs
359 → 366, recept där varje matrad löses 108 → 119 och recept klara utan att
skriva något 30 → 33. Ingen rad blev sämre.

**Fortfarande inte i referensens sortiment:** äppelcidervinäger, rostade
sesamfrön, pistagenötter (bara saltade eller hackade), vörtbröd, koncentrerad
svartvinbärssaft, Tabascos gröna och chipotle-sås, blåmusslor med skal,
hel grillad kyckling och färsk shiitake.

### Ihopskrivna ord och radens namn, 2026-12-06

Zetas sidor skriver ofta en länk och nästa ord utan mellanslag
(”vitlöksklyftafinhackad”, ”stortomat”, ”knippebladpersilja”,
”skogschampinjonereller”). Ett sådant ord delas bara när det som blir kvar
är en vara Smako känner; en beredning efter varan blir en notis. Riktiga
sammansättningar (färskost, smördeg, vispgrädde) och ord där resten är
okänd (”urkärnadeaprikoser”) lämnas hela.

Ägaren 2026-12-06: ”strimlad basilika” och ”finhackad schalottenlök” är
basilika och schalottenlök i butiken. Radens namn är varan som köps när
orden före den bara säger hur den skärs, värms eller hur stor den är
(”stor skivad tomat” → tomat, ”pressade vitlöksklyftor” → vitlöksklyfta,
”smält smör” → smör). Ord som gör varan till en annan produkt står kvar:
fryst, färsk, malen, riven, krossade och skalade (”riven ost”, ”krossade
tomater”). Ägaren samma dag: en storlek som hör till varans namn (”stora vita
bönor”) står kvar, och ett skärord före kött, fågel och fisk står kvar
(”strimlad kyckling”), eftersom butikerna också säljer dem färdigskurna.
Storleken stryks bara före färska grönsaker (”stor tomat” → tomat).
Basilikablad är basilika.

Mätt på samma 249 recept (`resolution-large-o.json`): rader som inte löses
230 → 214, recept där varje matrad löses 119 → 120. Ingen rad blev sämre;
20 rader byter bara namn till varan som köps.

### De tio största hindren, 2026-12-06

Ägaren godkände förslagen för de tio största hindren samma dag.

**Ett slags vara frågas, den gissas inte.** En rad som nämner ett slags vara
i stället för en vara (”färska örter, t.ex koriander, mynta el
bladpersilja”, ”blandad svamp”, ”vitt bröd”, ”mjukt bröd”) visar
valknapparna. Receptets egna exempel erbjuds; utan exempel erbjuds varor
butikerna säljer (örter: persilja, dill, basilika, gräslök, koriander;
svamp: champinjoner, kantareller, ostronskivling, portabello, shiitake;
bröd: rostbröd, ljust surdegsbröd, lantbröd, surdegsbaguette). Ett
alternativ efter komma (”shiitakesvamp(ar), eller portabello”) är också ett
val.

**Tabasco.** Butikerna har bara Tabasco Original och Habanero. En rad med
Tabascos gröna sås eller chipotlesås frågar vilken av de två (ägarbeslut).

**Granskade varor:** äppelcidervinäger, rostade sesamfrön (Twin Dragon),
pistagenötter (Dr. Oetkers hackade, osaltade; ägarbeslut: de räknas som
pistagenötter), Tabasco Habanero, pecorino (Garant, 8 månader; Pecorino
Romano anges inte på varan och ingår inte), vit balsamvinäger,
inläggningssill (Din egen sill, 5 minuters sill), färsk shiitake,
ostronskivling, portabello, rostbröd, ljust surdegsbröd och lantbröd.
Zetas Balsamvinäger Sigillo Rosso är balsamvinäger.

Rättelse: äppelcidervinäger, rostade sesamfrön och färsk shiitake stod
tidigare som saknade. De finns i referensen, men under namn som tidigare
sökningar missade (”Äppelcider Vinäger”, ”Sesam Rostad Vit”, ”Svamp
Shi-Take Eko”).

**Mätt på samma 249 recept** (`resolution-large-p.json`): rader som inte
löses 214 → 179, recept där varje matrad löses 120 → 140 och recept klara
utan att skriva något 33 → 39. Ingen rad blev sämre.

**Vikter för sjunde omgången** (`amount-conversions-20261206b.json`, samma
källa; de tidigare livsmedlen är oförändrade): pistagenötter (1 dl 50 g),
rostade sesamfrön (rostning ändrar inte vad en sked väger, så sesamfröns
publicerade vikt gäller), vaniljsocker och en grön chili (7 g). Kryddnejlika,
chiliflakes och kokosflingor får ingen vikt: Matvaretabellen anger malen
nejlika och riven kokos, inte formen recepten anger.
Mätt (`resolution-large-q.json`): 16 rader får mängden ifylld (383 → 367
rader som kräver att personen skriver), recept klara utan att skriva något
39 → 41. Ingen rad blev sämre. En grön chili har nu en vikt men ingen vara att
köpa.

**Fortfarande inte i referensen:** Pecorino Romano, rosébalsamvinäger,
vörtbröd, hela osaltade pistagenötter, salt hel sill, blåmusslor med skal,
koncentrerad svartvinbärssaft och färsk grön chili.

### Åttonde omgången: tolkning utan nya varor, 2026-12-06

Ägaren bad om allt som går utan nya beslut. Inga varor godkändes i den här
omgången.

- **Osynliga tecken** (mjukt bindestreck, nollbreddstecken, U+2060) tas bort
  ur raden: ”Extra jungfruolivolja Classico” med ett dolt tecken efter är
  olivolja.
- **Förkortningar.** ”brk” är burk. ”smk” och ”2 delar” är mängder Smako inte
  kan läsa; varan känns igen och personen fyller i mängden.
- **Märken.** Kikkoman och Zetas Classico tas bort ur namnet (”Kikkoman
  Ekologisk Sojasås” är sojasås med notisen om ekologiskt).
- **Granskade namn** (`name-aliases.json`): gruyèreost, mozzarellaost,
  philadelphiaost (färskost), felstavningarna parmigianno reggiano,
  basmatisris, matlangningsvin och helgkyckling, hasselnötkärnor, haricot
  verts, mörk blockchoklad, kulpotatis (Smakos potatis kul), sardellfiléer
  (sardeller), ljus soja (sojasås, som kinesisk soja) och grönsallad
  (sallad). ”Mjöligpotatis” och ”kalltvatten” delas.
- **Köps inte.** Pastavatten och kallt vatten är kranvatten. Is görs av
  kranvatten.
- **Öl köps i butiken.** Butikerna säljer folköl, också porter, så öl
  skickas inte till Systembolaget. Öl behöver en granskad vara.
- **Vin eller matlagningsvin.** ”Rödvin eller matlagningsvin” räknas som rött
  matlagningsvin; vinet köps på Systembolaget.
- **Fler sorter frågas.** ”Strimlat nötkött t ex högrev, …”, ”rom (t ex
  regnbågsrom eller stenbitsrom)”, vinäger och blandade rotfrukter frågar
  vilken, som örter och svamp. Nötkött och rom erbjuder bara receptets egna
  exempel. Exemplen efter ”t ex” blir en notis.
- **Vikter** (`amount-conversions-20261206c.json`, samma källa; tidigare
  livsmedel oförändrade): grekisk yoghurt (Matvaretabellens grekiska yoghurt,
  1 dl 100 g för både 10 % och 2 %) och rökt paprikapulver (paprikapulvrets
  vikt; samma malda pulver, rökt).

**Mätt på samma 249 recept** (`resolution-large-r.json`): rader som inte
löses 179 → 152, recept där varje matrad löses 140 → 150 och recept klara
utan att skriva något 41 → 43. Ingen rad blev sämre. Sallad, hasselnötter,
mörk choklad, ponzusås, pastasås och kronärtskockscreme känns nu igen men
saknar granskad vara.

### Åttonde granskade omgången, 2026-12-06

Ägaren godkände alla föreslagna varor (”Approve all”), 38 livsmedel:
romansallad, hjärtsallad, sallad (färsk blandsallad; inlagd ”Blandad Sallad”
ingår inte), kummin (hel; spiskummin är en annan krydda), filodeg, sötad
kondenserad mjölk, vitlökspulver, honungsmelon (inte e-cigarettsmaken
”Dripped”), färsk rödkål (inte inlagd), spetskål, hummer-, kantarell- och
skaldjursfond, camembert, roquefort, grana padano (det är inte parmesan),
sardellkräm, rostad lök, torskrygg, salsicciafärs naturell, bakpotatis (i
styck, som recepten räknar den), serranoskinka, trattkantareller, hela
naturella hasselnötter, mörk bakchoklad, kalamata- och halkidikioliver, grön
sparris, råsocker (rårörsocker), röd currypasta, tandoorikrydda, ponzusås i
flaska, kardemummakärnor, aprikosmarmelad, kronärtskockscrème, vaniljglass,
porter (folköl, också för ”mörk öl”) och italiensk salladskrydda.

Inte godkända, för att de var frågor och inte förslag: pilgrimsmusslor
(butikerna har kammusslor), pastasås, rostad sesamolja, vit misopasta,
blåmusslor och kaffe.

**Mätt på samma 249 recept** (`resolution-large-t.json`): rader som inte
löses 152 → 111, recept där varje matrad löses 150 → 168 och recept klara
utan att skriva något 43 → 46. Ingen rad blev sämre. Två recept som nu når
korgkontrollen (viltfärsköttbullar och svamprisotto) får ingen hel korg i de
valda butikerna.

### Bibliotekets granskade varor för egna recept, 2026-12-08

En lasagne från Köket gav okänt pris för muskot, balsamvinäger,
selleristjälkar och parmesan i Lund. Orsakerna och åtgärderna:

- **Egna recept lånar bibliotekets granskade identitet** (ägarbeslut
  2026-12-08). Smakos recept hittar många varor genom granskade kopplingar
  (`pack:intake_all_…` i `intake-all-20261026.json`): ”muskot” hittar
  ”Muskotnöt Malen”, som en namnsökning aldrig hittar. När planeraren söker
  varor för en rad i ett eget recept (länkat eller skrivet) utan form, krav
  eller vald vara används nu samma form och granskade kopplingar som de flesta
  av bibliotekets rader med namnet (`pantry_usage.library_identity`,
  `personal_planner._library_identity` i `resolve`). Bara granskade
  intagskopplingar lånas, aldrig tillagade eller avrunna former. Receptraden
  ändras inte, så näring och mängder räknas som förut. Lånet lägger bara till
  granskade varor och tar inte bort något som namnet redan hittar.
- **Planerarens uppslagscache** skiljer nu recept med olika form och krav för
  samma namn också för egna recept. Tidigare kunde ett misslyckat uppslag för
  ett eget recept ge samma svar för ett recept med granskade kopplingar.
- **Riven muskot är muskot** (ägarbeslut 2026-12-08): en hel muskotnöt rivs.
  Hela och malna muskotnötter (Santa Maria och Kockens, sju varor i fyra
  kedjor) är godkända för muskot i `owner-approved-products-20261205.json`,
  också i Smakos egna recept. Skrivet ”malen muskot” kan alltså också bli en
  hel nöt; mängden i gram är densamma.
- **En förpackning** (`fill_packs`, `generic_items.one_package`) räknar också
  med de granskade varorna och de godkända varorna för namnet. Tidigare hittade
  den ingen muskot.
- **Stjälkar.** ”2 selleristjälkar” och ”2 stjälkselleri” är två stjälkar
  selleri, som ”2 stjälkar selleri”. Granskade namn: stångselleri (selleri)
  och balsamico (balsamvinäger).
- **Smaksättare utan mängd** köps som en liten förpackning (se ovan).

Mätt på samma 249 recept och referens (Malmö, oktoberdata; `resolution-large-main.json`
före, `resolution-large-v.json` efter, lokalt):

| 249 recept | Main | Nu |
| --- | ---: | ---: |
| Rader som hittar varor som de fylls i | 2 024 | 2 048 |
| Hittar varor när personen skriver mängden | 368 | 350 |
| Rader där ingen vara hittas automatiskt | 111 | 107 |
| Recept där varje matrad löses | 168 | 172 |
| Recept klara utan att skriva något | 48 | 50 |
| Inköpslistor som klarar kontrollen | 165 | 172 |
| Inköpslistor som stoppas | 3 | 0 |

Ingen rad blev sämre. De flesta förbättringar kommer från lånet (färsk timjan,
koriander, dragon och rosmarin, salladslök, kronärtskockscrème, grön chili).
Lasagnen själv (`https://www.koket.se/klassisk-lasagne-jennie-walldens-recept`):
alla matrader hittar varor och inköpslistan klarar kontrollen; muskot blir en
påse hel muskotnöt (10 g) och balsamvinäger en flaska (150 ml). Parmesanen
hittade varor i referensen redan före ändringen; i Lund på betan prövas den
först efter släppet.

### Fel varor i egna recept, namn, rödlök och örter (ägarbeslut 2026-12-10, kväll)

Gästprovet i Lund med Marry me chicken från ICA visade tre fel. Smöret blev
"Havssalt med Smör 70%", vispgrädden "Imat Matlagningsgrädde 13%" och
"4 kycklingfiléer" färdigrätten "Kyckling Jacob Fryst/1 Port". Ägaren
godkände allt som föreslogs ("Ja för allt").

En rad i ett eget recept utan vald vara, form eller krav
(`PersonalPlanner._library_whole_identity`):
- En mejerirad (mjölk, grädde, smör, ost, yoghurt, crème fraiche, kvarg och
  liknande) köper inte en växtbaserad vara (Imat, Oatly, havre, soja,
  vegansk). Det gäller inte när receptet själv skriver havre, soja eller kokos.
- Smör köper inte en blandning med olja ("Smör & raps", "Havssalt med Smör")
  eller ett matfett under 80 %.
- Ingen rad köper en färdigrätt (".../1 Port", butikens färdigmathylla) eller
  djurmat. En vara på butikens hylla för chips, snacks eller godis räknas som
  snacks ("Brynt Smör Ramslök" är chips).
- Rått kött, fågel och fisk (kyckling, färs, lax, torsk, sej, högrev,
  fläskfilé, kalkon) behåller bara det som bibliotekets egen lista för varan
  godtar, som för vällagrad ost. Efter de första reglerna blev kyckling
  pålägget "Mortadella Nöt Kyckling Skivad" och sedan barnmaten "Sötpotatis
  Kyckling Linser". Listan tar bort pålägg, korv, barnmat, djurmat, gravad och
  rökt fisk.
- En korv köps inte för en rad som inte skriver korv ("Kryddkorv Högrev",
  "Ost&bacon Grillkorv"), och en smaksatt olja inte för en olja ("Olivolja
  Vit Tryffel").
- Som tidigare gäller det bara när varan själv säljs. Annars tas inget bort,
  utom en korv eller en vara som inte är varan (se 2026-12-13 ovan).
- Skriven kycklingfilé eller kycklingbröst är bibliotekets kycklingbröst
  (`pack:chicken_breast`) och lårfilé kycklinglår (`_library_identity`).

Länkimporten:
- Samma vara under annat namn (`name-aliases.json`): rött äpple och röda
  äpplen → äpple, knippmorötter → morot, kruspersilja → persilja, hela
  konserverade tomater → hela tomat, rostad sesamolja → sesamolja, Pecorino
  Romano → pecorino, Kapris Små → kapris, dillvippor → dill och
  delikatesspotatis → potatis. Ett alias får nu också peka på ett namn som är
  bundet till granskade varor (pecorino, sesamolja).
  - Grovkornig dijonsenap är en annan senap och har inget alias.
- En rödlök i styck räknas som en gul lök enligt Matvaretabellen (160 g), med
  texten "ungefärlig vikt, räknat som en gul lök (160 g)". Matvaretabellen har
  ingen styckvikt för rödlök. Rödlök i dl eller msk räknas inte om.
- "1 st koriander" (persilja, bladpersilja, dill, basilika, mynta, gräslök,
  körvel) är en kruka eller ett knippe: den minsta förpackningen i området,
  som "1 kruka". Ett tal utan "st" ("10 smådillvippor") är kvistar och räknas
  inte om.

Mätning (lokalt, Malmö, oktoberdata, alla 249 länkade recept ensamma i en
plan): 248 får en plan som förut, med 10,9 s i mittvärde och 39 s som längst.
Romantisk skaldjurspasta stoppas fortfarande av två butiker. Rader att fylla
i minskade från 315 till 278, och recept utan sådana rader ökade från 75 till
85. Ingen inköpslista har längre växtbaserad grädde, smörblandning, chips,
färdigrätt, pålägg, barnmat eller korv för en rad som inte är det. Grädde
blev till exempel "Mat Grädde Lång Hållbarhet 10%" i stället för Imat i 40
recept, och smör "Smör Normalsaltat 82%" i stället för en blandning i 63
recept. Rådata: `.local/link-recipes/each-plan-20261210f.json`.

Vikter för chiliflakes, ströbröd och sambal oelek finns varken i
Matvaretabellen eller i Livsmedelsverkets tabeller över volymvikter
(PM 2024, Portionsguiden, Matmallen 2008). De räknas inte om.

### Prov i Lund på betan, 2026-12-10

Efter släppet `app-1c510e6100bf-899dd9c4` planerades lasagnen från Köket som
gäst i Lund (22350, 12 butiker). Därefter planerades 24 andra länkade recept,
tre i varje plan. Två hinder hittades:

- Smör köptes som "Baguetter Örtsmör 2-pack" (frysta vitlöksbaguetter).
  Snacksorden saknade pluralformerna. Nu ingår baguetter, sandwiches och
  smörgåsar. Testkatalogen kopplar inte det namnet till smör, så testet
  kontrollerar själva ordlistan med betans produktnamn.
- Varje plan med tre egna middagar stoppades med "Vi hittade ingen meny som
  uppfyller alla dina krav". Egna recept saknar granskad receptfamilj, så alla
  fick reservfamiljen "övrigt". Gränsen på två middagar per familj stoppade då
  den tredje. Ett eget recept tas som det är valt (ägarbeslut 2026-12-05), så
  variationskontrollen jämför nu bara bibliotekets middagar. Kapacitetsbeviset
  för rättformer räknar inte heller de egna middagarna.

Mätningen på 249 länkade recept (Malmö, oktoberdata) är oförändrad: samma
rader, 172 inköpslistor som klarar kontrollen, och samma priser.

Ägarbeslut 2026-12-10: "vällagrad ost" är bibliotekets hårdost. En rad i ett
eget recept som heter vällagrad, lagrad, extralagrad eller mellanlagrad ost,
eller hårdost, behåller bara de varor som bibliotekets egen lista för "ost"
godtar (`complete_recipes._whole_food_identity`). Mozzarella väljs inte längre.
Finns ingen sådan vara tas inget bort.

Gästens portioner: länkdialogen fyllde i receptets portioner, oftast 4. En gäst
får planera högst 2, så receptet nekades (403) och dialogen stängdes. Nu räknar
båda gränssnitten om mängderna till gästens antal portioner och säger det i
dialogen.

### Varor som inte är varan, 2026-12-13

En genomgång av 103 vanliga rader i egna recept i fem butiker i Malmö
(oktober–decemberdata) fann varor som inte alls var det raden skrev:
"ingefära" fick "Tofu Marinerad Sojasås & ingefära", "riven ost" bryggkaffe
("Mellanrost"), "mjölk" en handtvål, "ris" lakrits och kapris, "bacon" hos ICA
bara korv med bacon, "skinka" och "räkor" mjukost och "chili" ost med chili.
De kom med därför att en rad utan form söker på namnet, och regeln "tas inget
bort" behöll dem när inget annat fanns.

För en rad i ett eget recept utan form, krav eller vald vara gäller nu
(`PersonalPlanner._not_the_goods`) samma regel som för en rad i
inköpslistan (`generic_items`): radens ord är varans eget namn och inte en
smak eller en del av en blandning, och butikens kategori säger emot inte.
Varan godtas också när

- namnet börjar med varan, med bara ord som eko, färsk, ett märke eller
  radens egna bestämningar före och inget "&" eller "och" efter
  ("Ingefära Ekologisk", "Kapris Små"); "Tomatpuré Vitlök" är inte vitlök;
- butikens kategori namnger varan (Gouda på osthyllan är ost);
- bibliotekets egen lista för varan godtar den, eller den är granskad eller
  ägargodkänd.

En vara som inte är varan tas bort även när inget annat finns, och en korv
lika så. Raden blir då en rad att fylla i. Övriga regler nedan (fel form,
smakolja, smörblandning) tar som förut bort bara när varan själv säljs.

### Snacks och fel form för egna recept, 2026-12-09

Ett test på betan i Lund (gäst, 12 butiker) med lasagnen ovan gav pris på alla
rader, men tre fel varor: ”smör” blev Majskakor Smör & havssalt, ”vällagrad
ost” blev Ost-och Chiaruta och ”torkad rosmarin” (Smakos rosmarin är torkad)
blev en färsk Rosmarin Klass 1. För en rad i ett eget recept utan form, krav
eller vald vara tar planeraren nu bort (`PersonalPlanner._library_whole_identity`):

- en vara vars namn är ett tilltugg, kex eller en smörgås (`_SNACK`: kakor,
  snack, chips, kex, ruta, popcorn, baguette, smörgås …), om inte radens eget
  namn är ett sådant ord;
- en färsk vara (Klass 1, kruka, frukt och grönt) där bibliotekets rader med
  namnet vill ha det torkade (`pantry_usage.library_form` = `dry`).

Granskade kopplingar och ägargodkända varor stannar alltid. Om ingen vara
skulle bli kvar tas inget bort. Bibliotekets slutna helvarulistor
(`complete_recipes._whole_food_identity`) prövades först men avvisades: de tog
bort vanliga varor som laktosfri mjölk, matlagningsgrädde och de flesta
olivoljor, och 148 av 172 korgar blev dyrare, två gick inte att handla.

Mätning med samma 249 recept och referens som ovan: inga rader ändrades (2 048
ifyllda, 350 efter inskriven mängd, 107 utan vara), 172 korgar klarar
kontrollen som före. 79 korgar blev 1–23 kr dyrare (oftast cirka 9–15 kr)
eftersom riktigt smör, riktig ost och torkade örter ersätter popcorn, majskakor
och krukor. Kvar att lösa: ”rosmarin, färsk” (formordet efter kommatecken)
läses i dag som Smakos torkade rosmarin.

### Egna middagar i biblioteksläget

Sidorna planerar alltid i biblioteksläget och skickar `recipe_choices`.
Tidigare avvisades varje eget recept där med ”Receptet stämmer inte med dina
val …”, och ännu tidigare kraschade planeraren (`design.base_id` på `None`).
Sedan ägarbeslutet 2026-12-05 hoppar `clean_recipe` och `_check_final` över
valkontrollen för recept utan författat `design`; se
`docs/PLANNING-ARCHITECTURE.md`.

### Hopskrivna ord och vikt per styck, 2026-12-16

Från 40 recept på kartan och 2 296 sparade rader: ord på båda sidor om varan
("litenrödlökfinhackad"), "potatisari bitar", "classicotill stekning", "senapt ex
sötstark" och "centimeter". "1 halloumi, à 250 g" och "4 kycklingfiléer (à ca
150 g)" räknas med receptets egen vikt gånger antalet. Crème fraiche som säljs i
ml räknas 1 ml som 1 g också för "1 burk". Inga namn eller vikter lades till.

## Tester

`backend/tests/test_recipe_link_import.py`: radtolkning, JSON-LD, länkar och
omdirigeringar, privata adresser, API:t med begränsning, kranvatten och
varumärken, omräkning och granskade namn (och att tabellerna stämmer med
Smakos bibliotek), tid från sidan, att länken sparas och att planeraren
behåller den, och att en egen middag planeras trots planens val av tid och
antal ingredienser. Sedan 2026-12-05 även buljong per sort, baslivsmedel
hemma, valfria rader och rubriker, en förpackning i området, formord och de
granskade namnen från det större urvalet.
`backend/tests/test_link_review_tools.py`: en förpackning av en vara,
granskningsbladet och kön av personers val.

### Fler vikter, namn och varor, 2026-12-16

Ägaren godkände listan i
[LINK-NAMES-WEIGHTS-20261216.md](requests/LINK-NAMES-WEIGHTS-20261216.md) och gav
Claude rätt att lägga till fler: vikter från Matvaretabellen, USDA eller en
förpackning och rena stavningsvarianter utan att fråga. Byts en vara mot en
annan, eller är en siffra en egen uppskattning, frågas ägaren först.

- 49 nya vikter (`amount-conversions-20261216.json`; de 111 tidigare är oförändrade),
  39 namn och 10 varor bundna till granskade produkter. Notisen säger varifrån
  vikten kommer.
- En vikt kan gälla ett namn och inte hela livsmedlet: 150 g är en kycklingfilé,
  inte en kyckling, och 85 g per dl är torkade röda linser, inte kokta.
- Avvikelser från listan, efter butikernas sortiment: en bakpotatis är 375 g
  (butikernas egen vikt, inte 300 g), räkor med skal är en egen vara (inte
  skalade räkor), och en baguette i styck är butikens vanliga storlek.
- "1 chilipeppar" är en färsk frukt och blir aldrig kryddan; "1 tsk chilipeppar" är det.
- Mätt på 40 recept med samma ögonblicksbild: 32 får en prissumma, förut 27.

### Vispgrädde är vispgrädde (ägarbeslut 2026-12-19)

QA av kartan visade att Arlas recept skrev vispgrädde medan inköpslistan köpte
matlagningsgrädde 10 %. Ägaren: ”Kräv vispgrädde där det uttryckligen skrivs
vispgrädde”.

- En rad som skriver vispgrädde behåller namnet vispgrädde. För näring, skafferi
  och övriga regler är den grädde (`ingredient_normalizer`).
- Raden köper bara vispgrädde: en vara som heter vispgrädde, eller grädde med
  minst 30 % fett (”Grädde 40%”). Matlagnings-, mellan- och växtbaserad grädde,
  spray och vispad grädde räknas inte, även när inget annat säljs; då får
  personen välja vara själv (`PersonalPlanner._library_whole_identity`).
- En vara som personen själv valt för raden gäller som förut. En rad som bara
  skriver grädde eller matlagningsgrädde får fortfarande matlagningsgrädde.
- Smakos egna recept berörs inte: deras grädde är redan vispgrädde.
