# Kartan: kampanjer nära dig

Ägarens beställning 2026-12-15. En knapp på startsidan och knappen
"Kampanjkarta" högst upp på varje sida (ägarens beställning 2026-12-18, i
stället för platsknappen) öppnar en karta över
postnumrets område med alla butiker Smako har varor i. En butik visar sina
kampanjer, en vara visar recept, och ett valt recept läggs i matplanen.

## Ägarbeslut 2026-12-15

- En vara som valts i en viss butik på kartan **köps i den butiken**, även när
  en annan är billigare. Resten av listan jämförs som vanligt.
- Recept från andra sidor döljs inte för att Smako inte kan kontrollera alla
  ingredienser mot en allergi. De märks "Kontrollera själv: …". Recept som
  Smako vet innehåller det som ska undvikas visas inte.
- Kedjornas logotyper används tills vidare. `LOGOS = false` i
  `static/next/map.js` visar namn i stället.

## Utan postnummer: södra Sverige (ägarens beställning 2026-12-19)

- Den som öppnar kartan utan postnummer ser södra Sverige upp till Falun och Gävle;
  resten av landet når man genom att dra i kartan. Orter vars namn skulle ligga på
  varandra har en gemensam markör tills kartan är nära nog, och butikerna
  syns från zoom 10. Bara butiker i och nära bilden ligger på kartan. Listan visar orterna och sedan butikerna i bild.
- Butikerna kommer från `POST /api/store-map/all`: alla områden med priser,
  varje butik en gång med sitt områdes postnummer, som butikens egna frågor
  använder. Inget avstånd skickas, eftersom personen inte har angett någon plats.
- Knappen "Visa var jag är" frågar webbläsaren om platsen. Platsen stannar i
  webbläsaren och skickas aldrig till Smako. Kartan visar de närmaste
  butikerna och listan avstånden. Är närmaste butik längre bort än 25 km säger
  sidan att Smako inte finns där än. Knappen finns också med postnummer.
- Kartbilden för Sverige är en egen fil på 42 MB, zoom 0–8
  (`static/next/map/sverige-20261228.pmtiles`). Webbläsaren hämtar bara de rutor den visar. Den ritas på alla zoomnivåer.
  Från zoom 9 ligger de detaljerade filerna ovanpå: Lund–Malmö och Stockholm
  (2026-12-29). En ort utan egen fil visar den grova kartan förstorad, inte en tom ruta.
  `scripts/map_cut.py` mäter och klipper nya områden.

## Alternativ C: kartan och matplanen ihop (ägarens beställning 2026-12-19)

En egen sida, `/ui/c`, som väljs i /admin. Alternativ A togs bort 2026-12-26
och Alternativ D är standard. C byggde på A och har dessutom detta:

- **Din vecka på kartan.** Finns en matplan för platsen visar kartan veckans
  recept, totalen och antal butiker ovanför kartan. Veckans butiker har en grön
  siffra i den ordning de står i handlingslistan.
- **Recept rakt in i veckan.** Ett recept till en kampanjvara läggs i veckan
  med "Lägg i veckan" (`add_recipe`), eller ersätter en måltid med "Byt mot ett
  recept i veckan" (`edit`, nu med `store_pick`). Kampanjvaran köps i butiken
  man tryckte på. Sedan visas vad totalen blev, med "Ångra"
  (`restore_revision` till versionen före). Utan matplan för platsen samlas
  recepten som i A.
- **Matplanen.** Varje recept visar sina kampanjvaror med butik och "Visa på
  kartan", som öppnar kartan med den butiken. En liten karta visar veckans
  butiker numrerade.
- **Handla.** En liten karta visar butikerna i ordning; ett tryck öppnar
  butikens del av listan. "Allt i en butik?" räknar om samma recept och varor
  med en butik (`recalculate` med `max_stores: 1`), visar skillnaden och kan
  ångras (`recalculate` med det tidigare antalet, eller `"all"` för alla valda
  butiker).
- **Var handlar du?** Knappen i toppen öppnar postnummer, en karta där butiker
  väljs genom att trycka på dem, "Visa var jag är", listan och hur många
  butiker planen får använda.

Inte med, eftersom underlaget saknas: öppettider, en riktig gångväg mellan
butikerna och tipset om en billigare butik.

## Rättat efter QA 2026-12-18

- Plats och butiker väljs i raden "Var du handlar" på Hem, Inköpslista och
  Matplan, och med platsknappen på kartan.
- Ett erbjudande utan slutdatum som kostar hyllpriset (Hemköps "Alltid bra
  pris!", ICA:s hushållsvaror) är ett vanligt pris, ingen kampanj
  (`campaign_recipes.is_campaign`). Det räknas inte på kartan och märks inte
  som kampanj i listan.
- Butikernas egna kampanjtexter visas bara med villkoren ("2 för 27 kr",
  "Max 2 st/hushåll"), aldrig koder, produkttext eller datum (`offerTerms`).
- Finns en matplan kan valen från kartan läggas till i den eller bli en ny
  plan. Är planen gjord för en annan plats blir de alltid en ny plan.
- "Fyll på till N måltider" läser skafferiets nya version efter att planen
  sparats.

## Alternativ D: en ruta per måltid (ägarens beställning 2026-12-25)

En egen sida, `/ui/d`, byggd på Alternativ C. Standard sedan 2026-12-26 (ägarens
beslut); `/ui/a` leder hit.

- Matplan har en streckad tom ruta. När den fylls kommer nästa. Ett recept från
  kartan tar en ruta. Inköpen räknas ut en gång för hela veckan, när personen
  trycker "Räkna ut inköpen".
- "Välj recept" har ett fält för en receptlänk och förslag. En länk går alltid
  genom den vanliga granskningen, så omräknade mått visas innan receptet läggs in.
- "Vad är du sugen på?" gäller rutan: protein, matkök, ekologiskt, antal
  ingredienser, tid och måltid. Ekologiskt styr bara rutans förslag. Andelen för
  hela inköpslistan ligger under rutorna.
- Affärerna väljs bara på kartan, se nästa avsnitt.
- Listan med bara kampanjpriser görs i webbläsaren (`plainRows` i `d.js`): samma
  vara från flera recept läggs ihop, "Har du hemma?" och skafferiets egna varor
  räknas av. Ingen plan skapas, så "Jag har handlat" finns inte för den. Skafferiet
  räknas inte av när personen har allergier eller Ät inte, som i en plan. Recepten
  och de senaste priserna sparas i webbläsaren så att listan går att öppna utan nät.
- "Fisk och skaldjur" ger rätter med fisk eller skaldjur i. Rätter med bara
  fisksås, sardeller eller räkpasta räknas som smaksatta och visas bland de övriga
  förslagen. Planens egna regler för fiskmiddagar är oförändrade.
- Medan priserna räknas fram svarar `/api/personal/suggestions` med `progress` i
  procent när arbetet pågår, annars `null`.
- Vad äter ni?, Allergier, Ät inte, Gillar extra och Vilka rätter? finns under
  Konto och kräver inloggning. "Mina matval" på kartan leder dit. En gäst som
  valt något tidigare behåller valen, ser dem och kan ta bort dem.
- Gillar extra och Vilka rätter? sparas på kontot (`FoodChoices.likes`,
  `popularity`). A, B och C skickar dem inte, och då behålls de sparade.
- Finns inte i D: Fördelning, "Fyll veckan" och de två kampanjrutorna i Matplan.
  "Undvik rätter jag redan fått" visas inte, eftersom personen väljer rätterna.

Gäller alla alternativ: Sortera på kartan är en lista som fälls ut, och "Börja
om" tömmer veckan direkt i stället för att vänta på servern.

### Affärerna väljs på kartan (ägarbeslut 2026-12-31)

Gäller Alternativ D. B och C väljer butiker som förut.

- Tryck på en affär: kampanjerna visas som förut, med "Handla här" överst. Är den
  vald står det "Ta bort affären". Listan under kartan har samma knapp.
- "Var handlar du?", valen "Nära mig", "Hela kommunen" och "Välj själv" och det
  automatiska valet av alla butiker inom 3 km finns inte i D. Andra sidor
  hänvisar till kartan, och en knapp där leder tillbaka. Postnumret finns bara på
  kartan och flyttar bara den. Tidigare egna val av butiker följer med.
- Ett recept från en affär väljer affären, utan fråga. Kampanjvaran köps där även
  när flera affärer jämförs. Tas affären bort är receptet kvar, men inte varan.
- Ett prisområde i taget: "Vill du byta till Lund? Dina affärer i Halmstad tas
  bort." Först efter ett ja byts området.
- Rutan "Dina affärer" i Matplan har alltid "Välj affärer till Smako att jämföra".
  "Högst antal affärer" visas först när minst två är valda.
- Affärer med bara kampanjpriser (`offers_only`) har samma märke överallt, "%" och
  "Bara kampanjpriser" (`onlyOffers` i `core.js`): streckad kant och "%" på kartan,
  i listan, i affärens ruta, i "Dina affärer", på receptet och i inköpslistan.
- Har ingen vald affär vanliga priser föreslås den närmaste som har det, räknat
  från de valda affärerna. Personen kan lägga till den, se den på kartan eller
  "Fortsätt med bara kampanjpriser". Svaret gäller just de affärerna och går att
  ändra.
- Med bara kampanjpriser visas hela inköpslistan, och bara det som är på kampanj i
  de valda affärerna har pris (`POST /api/store-map/campaign-prices`,
  `campaign_prices.py`). Varorna och summorna är planerarens egna. Går mängden inte
  att köpa, eller tog kassan ordinarie pris, får raden inget pris. "4 för 60" när
  listan behöver en visas men räknas inte, utom för varan man valde på kartan.

### Rättens storlekar väljs av personen (ägarbeslut 2026-12-31)

Samma rätt finns ofta med få, fler eller alla ingredienser (`simple`, `standard`,
`extended`). Smako tog den mellersta som gick att köpa och sa inget. Med fler
affärer gick fler att köpa, så "Flygande Jacob med ris" gav 205 kr i en affär men
271 kr med åtta (ägarens rapport).

- Alla storlekar som går att köpa visas på receptkortet med namn och pris:
  **Enkel**, **Lagom** och **Med allt**. Rätter med extra protein har **Vanlig**
  och **Mer protein**. Kortet säger vad den valda har utöver den minsta, och vilka
  som inte går att köpa i affärerna.
- Den som kostar minst att köpa är förvald, så fler affärer gör aldrig det
  förvalda dyrare. Utan pris är den minsta förvald.
- Gäller kartan, "Välj recept" och "Sök recept". Namnet följer med till veckan.
  En annan storlek av en vald rätt byter plats med den.
- En annan fyllning (`6e8c5a64-simple`) är en annan rätt och visas inte som storlek.
- `recipe_sizes.py` vet vilka storlekar en rätt har, `SIZES` i `core.js` vad de
  heter. "Fyll veckan" i C väljer fortfarande själv, efter pris.

## Förslag i Matplan (Alternativ C, ägarbeslut 2026-12-22)

Under recepten i Matplan visas sex rätter i taget med ungefär vad var och en
lägger till: "Förslag som passar dina recept", eller "Förslag att välja bland"
när inget är valt. "Lägg till" lägger rätten i veckan (`add_recipe`, kan ångras),
eller bland de valda recepten när det inte finns någon plan. Priserna och
blandningen beskrivs i PLANNING-ARCHITECTURE.md, "Förslag runt valda recept".
"Skapa matplan" gör fortfarande en hel vecka tills förslagen har ersatt den.

## Alla kampanjer syns (ägarens rapport 2026-12-22)

ICA:s, Hemköps och Willys kampanjer såg ut att saknas på kartan. De fanns i
prislistan, men:

- Siffran på kartan var antalet kampanjer *med recept* (ICA Clemenstorget 1 av
  99). Nu är den butikens alla kampanjer, och listan säger hur många som har
  recept.
- Resten låg hopfälld, och bara 80 skickades (Hemköp Brunnshög har 570), mest
  chips och godis. Nu är listan öppen, alla skickas, 40 ritas åt gången och råvaror
  kommer före övrig mat, snacks och dryck (`store_map._shelf`).

Kvar: ICA skriver ofta en kampanj för flera varor utan storlek ("Nyskördade
morötter i påse, Gul lök i nät"). 52 av Clemenstorgets 111 saknar mängd och kan
därför inte få recept. Willys fyra stora Malmöbutiker får sina kampanjer med
sortimentet från reläet; när det inte har hämtats faller de bort på sitt
slutdatum (sortimentet var från 2026-11-05).

## Alla matpriser läses (ägarens beställning 2027-01-01)

Butikernas kampanjer hämtades, men en del lästes inte: annonsen hade ett villkor
eller en form som Smako inte kände till. Då saknades varan på kartan. Nu skiljs
två frågor åt:

- **Är priset tydligt?** Då visas varan (`PurchaseTerms.price_is_clear`).
- **Går det att räkna på?** Bara då används den i en plan (`usage` är `exact`
  eller `estimated`). Välj mellan sorter, pant av okänd storlek och kilovaror
  utan uppgift om hur de är förpackade visas men väljs aldrig till ett recept.

Motsäger annonsen sig själv, kräver den en kupong eller har den ett villkor som
inte är läst, hålls den kvar som förut. Inget gissas.

| Kedja | Före | Nu | Underlag |
| --- | --- | --- | --- |
| Willys reklamblad | 84 | 161 av 165 annonser | nyårsbladen |
| ICA | 28 185 | 30 663 av 33 593 | 522 butiker, 1 januari |
| Coop | 46 300 | 56 024 av 56 416 | 317 butiker, 1 januari |
| Lidl | 57 | 124 matvaror | rikslistan, 1 januari |
| X:-tra | 15 | 36 av 36 matvaror | bladet för vecka 53 |

Hemköp: 69 av 69 annonser i en butik den 1 januari. Siffrorna är rader eller
annonser i sparat underlag, och ingen rad som lästes före ändringen har tappats.

Det som fortfarande inte visas: rabatt i procent och "köp 3 betala för 2" utan
pris, ICA:s hushållsvaror, blommor, djurmat, husgeråd i X:-tras blad och Lidls
priser som kräver en aktiverad kupong.

Kartan säger "+ pant" när butiken gör det, "högst 3 kg" eller "högst 2 st", och
"ca 1,8 kg" för en bit med egen vikt. Säger en dryck ingenting om pant visas den
utan de orden och används inte i planen (`deposit_status` är `not_stated`).

- **Lidl:** reklambladet kan hålla tillbaka rikslistans pris bara när det säger
  något annat: förpackning, jämförpris eller villkor (`contradicts` i
  `document_qualification.py`). Att en bildtext inte gick att para ihop med ett
  pris räcker inte.
- **X:-tra:** priset kontrolleras mot jämförpriset eller det ordinarie priset i
  annonsen (`_purchase` i `xtra_pdf.py`). Butikerna har samma blad, så "max 2 per
  hushåll" räknas ihop över butikerna.

## Så fungerar det

| Del | Fil |
|---|---|
| API (`/api/store-map`, `/store`, `/recipes`, `/external-recipes`, `/image`) | `api/store_map.py` |
| Butiker, kampanjer, urval efter matval och butiker | `services/store_map.py` |
| Vilka recept varje kampanjvara passar till | `services/campaign_recipes.py` |
| Köp i butiken man tryckte på | `services/store_picks.py`, `PersonalPlanner._narrow_to_pick` |
| Bilder | `services/campaign_images.py`, `campaign_image_index.py` |
| Recept på andra sidor | `services/external_recipes.py`, `services/external_recipe_facts.py`, `data/store_map/external-recipe-links.json`, `scripts/read_external_recipes.py` |
| Gränssnitt | `static/next/map.js`, `a.js`, `c.js` (Alternativ C), `d.js` (Alternativ D), `core.js` (Mina matval) |

- **Priser och kampanjer** kommer ur samma aktiva prisunderlag som planeraren.
  Kartan hämtar inga priser. Alla postnummer i området använder områdets
  priser, i kartan, butiken och varan. Har Smako bara kampanjpriser i en butik
  (`offers_only`) står det i listan och i butiken. Coop Online Syd visas aldrig.
- **Recept per vara** räknas fram med planerarens egen matchning
  (`PersonalPlanner.resolve`), aldrig på namnlikhet. Det görs en gång per
  prisunderlag i bakgrunden och sparas i `campaign-recipes/` under
  `SMAKO_PREPARED_SNAPSHOT_ROOT`. Innan det är klart visas butiker och
  kampanjer, och sidan fyller på med recepten själv.
- **Bara recept som går att handla** föreslås: samma butiker, inom personens
  val och högsta antal, ska sälja alla ingredienser. Mängder prövas först när
  planen skapas.
- **Pris per recept** (ägarens önskan 2026-12-16, `services/recipe_costs.py`):
  ca-pris per portion för mängden som går åt, och vad det kostar att handla
  hela förpackningar för antalet portioner. Varje varas pris kommer ur
  planerarens egen kassa när recepten per vara räknas fram, och sidan summerar.
  Samma butiker, högsta antal butiker och 10-kronorsregel som i planen.
  Kampanjvaran köps i butiken man tryckte på, i så många förpackningar som
  kampanjen kräver ("2 för"), och det står på raden. Planen köper bara det
  receptet behöver, så där kan summan bli lägre. "Har du hemma?" räknas inte
  med, utom vid allergier då planen köper det. Skafferiet räknas inte av.
  Saknas pris på en ingrediens visas inget pris. Recepten kan ordnas efter billigast per portion
  med knappen Sortera.
- **Recept från andra sidor visas som våra** (ägarbeslut 2027-01-01): samma kort
  med antal ingredienser, tid, pris per portion, ingredienser för personens
  portioner och **Lägg till**. Receptets egna ord står mindre under en rad som
  räknats om. Formuläret öppnas bara när portionerna saknas, när personen måste
  välja mellan två varor eller när något annat måste frågas, och med **Ändra
  ingredienserna**. Tillagningen läses på receptets egen sida med knappen
  **Laga efter receptet hos …**. Metod och bilder kopieras aldrig.
  - `POST /api/store-map/external-recipes` svarar med recepten som är lästa i
    förväg, först de där kampanjvaran köps, sedan de där alla ingredienser har
    pris. Sortera gäller även dem. Högst 24 recept jämförs per vara
    (`COMPARED`), andra varje vecka, och högst 8 visas. Recept med något som
    personen valt bort döljs och räknas i raden längst ner.
  - Recepten ligger i `external-recipes.json` bredvid plandatabasen
    (`SMAKO_EXTERNAL_RECIPES` pekar ut en annan fil): namn, portioner, tid och
    ingrediensrader. Filen hör inte hemma i Git. Utan den visas namnen som förut.
  - Bara Abba, Arla, Felix, Recepten.se och Zeta läses i förväg (`READ_AHEAD`). Tasteline
    tillåter bara privat bruk i sina villkor och läses därför ett recept i
    taget när någon trycker. Se [LINK-IMPORT.md](recipes/LINK-IMPORT.md).
  - Kosten prövas på sidans egna ord (`_animal_food` i `external_recipes.py`), eftersom
    raderna har namn som biblioteket saknar ("kalvfond", "Mästarmatjes", "brieost").
    Mätt på 2 795 recept 2027-01-02: 170 som visades vid Vegetariskt göms nu, 118 vid
    Pescetariskt och 195 vid Veganskt. Abbas recept göms för den som inte äter fisk.
  - Kontrollen på betan samma dag visade två luckor, rättade efteråt: recept som Smako bara
    har namnet på prövades svagare ("Matjessillröra" vid Vegetariskt), och ett undviket
    livsmedel först i ett längre ord missades ("laxsida" vid fiskallergi, "Baconpasta" vid
    kött). Det gällde 29, 18 och 9 lästa recept vid allergi mot fisk, skaldjur och nötter.
  - Uppmätt på arbetsdatorn 2027-01-01 mot prisunderlaget för Malmö: 0,06–0,13
    sekunder per recept när servern är varm, alltså upp till cirka 3 sekunder
    för 24. Våra recept väntar inte på det. Av 35 provade recept fick 12 pris
    på allt, 17 en summa med "Minst ca" och 6 ingen summa. 33 gick att lägga
    till utan frågor.
  - På betan 2027-01-02 tog en upprepad fråga 1–2 sekunder i Lund och 3–5 i Stockholm.
    Tre fjärdedelar var samma kassapriser och förpackningsstorlekar en gång till. De
    sparas nu per prislista och dag (`recipe_costs.checkouts`, högst åtta listor):
    24 recept för Malmö gick från 1,0–1,6 till 0,25–0,4 sekunder, med samma svar.
  - Den första frågan i ett område efter en ny prislista tog 9,8 sekunder i Uppsala, för då
    söks varorna till varje ingrediens upp (`resolve`). När någon öppnar en butik räknas
    därför recepten till dess sex första varor i bakgrunden (`external_recipes.count_ahead`).
    Fem sekunder senare tog första varan 0,3–0,6 sekunder i stället för 4–6, och den tredje
    2,5–4 i stället för 5–6 (Malmö, lokalt). En butik räknas åt gången, den senast öppnade
    först, och arbetet väntar medan någon väntar på ett svar. Den som har allergier eller
    Ät inte får inget räknat i förväg: de uppslagen delas inte av andra och tar minne.
    `SMAKO_STORE_MAP_PREWARM=0` stänger av det.
  - I Stockholm räckte inte det: första varan gav inget svar på 45 sekunder. Sedan 2027-01-02
    räknas därför de sparade receptens ingredienser fram när prislistan skrivs, och svaret
    ligger i listans fil (`linked_needs.py`). Alla butiker är med. Varor med kampanj, och varor
    vars pris Smako lärt sig av kvitton, får sitt pris den dag någon frågar. En ingrediens som
    bara ett recept har, och recept för den som har allergier eller Ät inte, söks upp som förut.
    Mätt på arbetsdatorn med Stockholms lista (174 398 rader, 73 butiker med färska priser), tio olika
    varor efter varandra utan något i minnet: 2,8–12,1 sekunder per vara blev 0,2–2,8, med
    samma svar tecken för tecken. En av varorna hade inga recept och är inte med.
- **Ett recept som inte är läst** (ägarbeslut 2026-12-16,
  `services/linked_recipe_costs.py`): knappen **Visa ingredienser och pris** läser
  just den sidan, då och för den personen (`POST /api/store-map/linked-recipe`).
  Bara recept i listan läses, gränsen på 20 läsningar per 10 minuter gäller och
  inget sparas. Kortet visar ingrediensraderna, tiden när sidan anger den,
  matvalen och priset. Raderna tolkas som i "Recept från en länk" och varorna
  är planerarens för ett eget recept. Saknar någon ingrediens pris står det
  "Minst ca" och vilka. Saknar mer än en tredjedel pris, eller det rätten heter
  efter, visas ingen summa. Innehåller receptet något personen valt bort visas
  inget pris. "Lägg till" använder samma läsning.
  Jämfört med 20 riktiga planer 2026-12-16 fick 8 recept en summa. Alla
  var lika eller högst 2,50 kr ifrån. Vilka ingredienser som saknar pris räknas
  på servern utan person eller recept (`services/missing_prices.py`,
  `smako_ops.py missing-prices`), så att vanliga namn och vikter kan granskas.
- **Planen säger vad som hände** med varje kampanjvara (`checks.store_picks`):
  köpt, annan vara i butiken, gick inte att köpa där, eller behövdes inte.
- **Bilder** hämtas en gång från kedjornas egna bildadresser (fast lista, inga
  omdirigeringar, bara bildfiler) och visas sedan från Smako.
  `SMAKO_CAMPAIGN_IMAGES=0` stänger av dem.
- **Kartbilden** är två egna filer, södra Sverige och Lund–Malmö i detalj, så ingen karttjänst ser
  vem som tittar. "© OpenStreetMap" måste synas. Se `static/next/map/README.md`.
- **Mina matval** (kost, allergier, ät inte, tid i köket) sparas på servern per
  konto eller gäst (`PUT /api/personal/food-choices`). Matplanen har en egen
  kopia, så en vecka kan avvika.

## Begränsningar

- Butikernas reklamblad (Willys Hemma, X:-tra) saknar bilder.
- Recept från andra sidor som inte är lästa i förväg har bara namn och länk tills
  personen trycker. De kan inte ordnas efter pris. Listan byggs om med `scripts/build_external_recipe_links.py`.
- Känner Smako bara till "2 för 20" och receptet behöver ett paket, finns inget
  pris för ett. Då köps en annan vara och planen säger det.
- Ett nytt område kräver en ny kartfil. Fem ICA-butiker utan läge i källan har
  granskade lägen i `data/store_map/positions-20261215.json`.

## Tester

`backend/tests/test_store_map.py`, `test_external_recipes.py`, `test_campaign_prices.py`, kartproven i
`backend/tests/test_trial_interfaces_browser.py` och
`test_alternative_d_browser.py`, och `test_ui_language.py`.
