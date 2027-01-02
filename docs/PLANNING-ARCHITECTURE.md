# Planeringsarkitektur för Smakos produktmål

## Deklarerat antal hela varor i befintlig mängdväg

Ett exakt granskat tillverkarantal får projicera användbar mängd i `st`
för samma källprodukt och förpackning. Receptets form måste vara `as_sold`;
gramvikten för inköpta förpackningar bevaras och får inte användas som
ätlig styckevikt eller näringsgrund. När inköpsenheten är gram kräver den
befintliga skafferijournalen uppmätt antal före förbrukning i stycken.
Två explicita frysta majskolvsrecept använder denna väg. Se
[granskningen](reviews/whole-corn-20261028.md).

## Versionerad bladplockning i befintlig beredning

Samma metodval, inköpsgruppering och uppmätta PersonalStore-journal stödjer
myntablad från tio redan exakt granskade råmyntakontexter. Exakt utgivet
recept och uppskattningsval krävs. Den befintliga produktrelationen används
även vid råvarans kandidatsökning; ingen fuzzy auktorisering eller separat
prisväg. Bladgram × 0,85 / 0,5464 är en uttrycklig brygga mellan två oberoende
begränsade referenser. Faktiska insats-/bladgram och svinn bokförs; kort utbyte
stoppar förbrukning. Bladpartier har egen identitet, okänd näring/hållbarhet
och omprövas mot aktuell källprodukt och personliga krav. Äggstödet består.
Se [granskningen](reviews/mint-leaf-preparation-20261028.md).


## Oförändrat paketantal i befintlig offertcache

En anropsägd, begränsad metadataoffert får återanvändas för samma frysta
exakta fasta kandidatobjekt, användbara enhet och antal hela paket. Den
ordinarie mängdresolvern och källans köpgräns gäller varje gång; namn,
aktuellt behov och rest kommer från den aktuella upplösningen. Erbjudanden,
kampanjgrupper, PurchaseTerms, uppskattningar och egna kalkylatorer/resolvers
behåller ordinarie vägar. Ingen separat pris- eller lagerberäkning införs.
Se [likhets- och prisgrindarna](reviews/plain-food-facts-20261028.md).

## Versionerad gemensam äggberedning

Exakt utgivet receptinnehåll kan ange hen_egg_separation_estimate_v1 via en
metodoperand i befintliga ingredienskrav. Endast uttryckligt uppskattningsläge
får planera insatsen: helt ägg + max(3 × gula, 1,5 × vita), i kvalificerade
ätbara gram. Inga komponentpaket eller nya prisvägar skapas. Befintlig
resolve, gemensam inköpsgruppering, mängdresolver, checkout och audit består.

PersonalStore bokför uppmätt köp, reserverad rå insats och faktiskt uppmätta
separata utfall i samma transaktion/journal. Beredda partier har egen
komponentidentitet och metod-/produktursprung. De kvalificeras på nytt för
aktuell kost, allergi, eko och separat tillåten komponentnäringsuppskattning.
Kort utbyte sparas sanningsenligt men blockerar förbrukning. Delvis förbrukning,
omplanering och frigivning bevarar verkligt lager och historik. Båda utfallen
delar köp; komponentöverskott och paketrest redovisas separat. Inget framtida
restvärde krediteras i checkout. Se [granskningen](reviews/egg-preparation-20261028.md).

## Exakt granskad torr form och ren textklassning

Vatten i en innehållsdeklaration är en konservativ våtformsheuristik. Den
kan nu övervinnas enbart av befintlig exakt granskad torr produktrelation,
med samma källidentitet, sammansättning och mängd; kokt/färdig vara blockeras.
Två rena namn-/kategorifunktioner använder begränsad memoization av enbart
oföränderliga textresultat. Produktfakta, priser och personliga beslut cachas
inte av detta. Fulla klassningssvar för alla 89 458 produkter är identiska.
Se [granskningen](reviews/product-facts-20261028.md).

## Granskad avrunnen massa även för färdigkokta räkor

Samma befintliga exakta mängdprojektion accepterar cooked_drained och
preserved_drained. Den kräver en full granskad relation för samma produkt,
butik, snapshot, nettovikt och sammansättning, deklarerade avrunna gram
samt oförändrad konfliktspärr. Det konverterar inte rå vara till tillagad
vikt. Nettoinköp, förpackningsavrundning och separata personliga krav består.
Se [produktgranskningen](reviews/reviewed-drained-foods-20261027.md).

## Deklarerad avrunnen massa och statisk spärrfrasscope

Exakt granskade fasta förpackningar kan projicera deklarerad avrunnen massa
genom befintlig mängdväg även utan uppskattningsval. Nettoinköp, källidentitet,
konfliktspärrar och personlig kvalificering består. Hela sammansättningen
granskas separat och godkänner inte allergen-/ekokrav. Fasta regelord och
spärrfrasers namn-/kategoriscope beräknas vid inläsning, med identiska fulla
klassningssvar; priser eller användarbeslut cachas inte av detta.
Se [fortsättningsrapporten](reviews/coverage-continuation-20261027.md).

## Ät inte och allergier utan fullständig deklaration (ägarbeslut 2026-11-14)

Endast 351 av 71 169 produktfakta (frusen data 2026-10-23) hade fullständig
ingrediensförteckning, så varje allergi och varje Ät inte gav ingen plan.

- Ett ord i *Ät inte* omfattar sina sorter (`diet_policy.IMPLIED_BY_EXCLUSION`:
  svamp är också champinjoner och kantareller, skaldjur är också räkor) och
  sina böjningar (`names_other_form`: banan och bananer). Ord som bara låter
  lika räknas inte: oliver är inte olivolja och ost är inte ostronskivling.
- *Ät inte* kontrolleras mot receptets ingredienser och varans namn, även i
  sammansatta ord (`mentions`: "lök" träffar rödlök och lökpulver, "fläsk"
  fläskfilé; "glutenfri", "utan ägg" och ord där den andra delen är kortare än
  tre bokstäver räknas inte), och mot deklarationen när den finns. Utan
  fullständig deklaration godtas en vara som inte är sammansatt
  (`is_composite`: sås, buljong, krydd- och smakblandningar, färdigmat, bröd,
  godis med flera, på namn eller källkategori). Sammansatta varor kräver
  fortfarande deklaration.
- *Allergi* kräver fortfarande fullständig deklaration och kontrollerad
  allergen. Undantaget är färsk frukt, grönt, svamp och örter
  (`single_ingredient_by_rule`): de behöver ingen ingrediensförteckning enligt
  EU 1169/2011 artikel 19 och är sin enda ingrediens. Torkat, inlagt, blandat
  och allt vars namn pekar på en stor allergen (nötter, sesam, senap, soja,
  selleri, lupin, vete) omfattas inte. Inga produktfakta skapas; regeln
  tillämpas vid kontrollen.
- Allergier begränsar därför fortfarande planerna kraftigt tills fler
  deklarationer hämtas in, styrt av receptbibliotekets efterfrågan.

## Skalade recept för näringsgränser (ägarbeslut 2026-11-24)

- Recept med `design.scaling: "reviewed_ranges"` får vid inläsning upp till
  fyra skalade syskon med egen identitet (`scalable_recipes.py`):
  huvudråvara ×1,25 eller ×1,5 och/eller tillbehöret på granskat minimum, på
  receptets steg. Stegtexterna är granskade för hela intervallet och ändras
  inte. Syskonen förbereds, indexeras och prövas som vanliga recept.
- `meal_candidates` tar bara med syskonen för en måltid med näringsgränser
  (protein, kolhydrater, fett, energi). Utan gränser är planen oförändrad.
- Veckans rangordning lägger på `scaled_step_kr` (2 kr) per steg från
  receptets mängd, så det närmaste receptet som klarar gränserna vinner.

## Näring som går snabbt och alltid syns (steg 3, 2026-11-15)

- **Delad näringsevidens.** `PersonalPlanner.nutrition_evidence` läser per
  100 g-evidens för en vara och receptingrediens. Den beräknas nu för alla fyra
  makron (energi, protein, kolhydrater, fett) på en gång och delas mellan
  förfrågningar i `planner_shared_cache.SHARED_NUTRITION`, med scope = exakt
  förberett prisunivers (svag referens), `facts_version`, näringsreferensens
  version och inställningar. En fråga om en del av makrona återanvänder
  evidensen; en deklaration med bara några av de fyra behåller sin deklaration
  för de fält den har. Saknas evidens för alla fyra saknas den också för en
  del (alla evidenskällor bär alla fyra). Inga portionskontroller, korgar eller
  priser delas. Gränsen är 400 000 poster (`SMAKO_SHARED_NUTRITION_ENTRIES`),
  `SMAKO_PLANNER_SHARED_RESOLUTION=0` stänger av. På frusen data
  2026-10-23 (Malmö): första näringsbegränsade planen 105 s lokalt, därefter
  36–42 s för nya gränser (tidigare 77–94 s).
- **Uppvärmningen är borttagen (2026-12-26).** Den körde hela planer efter varje
  ny prislista och nådde sin tidsgräns i alla tre försök. Man väljer nu rätterna
  själv, och förslagen läser näringsvärdena för sig (`suggestion_nutrition`).
- **Näring alltid.** Den slutliga planen visar näring per portion även utan
  gränser, när varje ingrediens har värden (alla fyra, annars de som går).
  Det stoppar aldrig en plan och ändrar inget val. Antal portioner påverkar
  inte värdet per portion; portionsvikt är fortsatt ett filter.

## Planer som känns rimliga (steg 4, ägarbeslut 2026-11-15)

Menysökningen rangordnar nu veckor efter **betalt belopp + butikskostnad +
smakkostnad** (`PersonalPlanner._week_purchase_key`, `score`). Samma värde
används i biblioteksökningens kvarhållning och förfining, vid jämförelse med
lösningar från lägre butikstak och i den nedre gränsen
(`bounded_evaluate`). Priser, produkter och kontroller ändras inte.

- **En extra butik måste spara minst 10 kr** (`EXTRA_STORE_MIN_SAVING`).
  Varje butik utöver den första kostar 10 kr i rangordningen. För den valda
  menyn jämför `_fewer_stores` dessutom den exakta billigaste korgen för varje
  lägre butikstak och behåller den med lägst summa + 10 kr per extra butik;
  lika betyder färre butiker. Verifieringsstatus får inte bli sämre. Med
  ekologisk andel, näringsgränser eller "Större köp går bra" söker de stegen
  egna butiksuppsättningar upp till taket; där gäller regeln bara i
  rangordningen. Användarens butikstak är fortfarande ett tak.
- **"Gillar": minst en rätt, med pris och billigare alternativ.** Varje
  gillad term (receptnamn eller ingrediens, även i sammansatta ord:
  "kycklingfilé" nämner kyckling) som någon middag som passar de övriga valen
  nämner finns i minst en middag i en ny vecka. En vecka utan den räknas som
  `LIKE_MISSING_KR` = 1000 kr dyrare i rangordningen, så sökningen alltid hittar
  en plan; går det inte står det i `checks.likes` (`not_included`), och saknas
  sådana recept helt står `not_available`. Utöver det väger varje recept med
  en gillad term 15 kr (`TASTE_WEIGHT_KR`), så fler gillade rätter kommer med
  när de nästan inte kostar något. Ett recept med något som inte gillas räknas
  15 kr dyrare. Tidigare räknades en gillad term högst en gång per vecka och
  bara som 2 kr, och bibliotekssökningen rangordnade efter enbart pris.
  **Sökordning (2026-11-16):** med gillningar söker planeraren först veckan
  som om inget vore gillat (ogillat räknas fortfarande), och lägger sedan in
  varje gillning som saknas genom att byta en middag: för varje middagsplats
  prövas de åtta billigaste gillade recepten (inköp för receptet ensamt) och
  veckan med lägst rangordning som klarar alla regler behålls
  (`_add_likes`). Startpoolen får dessutom de fyra billigaste recepten per
  gillning och, för en blandad vecka, per slag (`_seed_wanted`). Gillningar
  tar därmed ungefär lika lång tid som en vanlig vecka (lokalt 57 s mot 53 s,
  tidigare 62–68 s), och veckan utan gillningarna är känd exakt utan en ny
  planering: `checks.likes[].without` har vad den kostar, hur mycket mindre
  det blir och vilka middagar som byts (med recepten). Den gillade veckan kan
  bli några kronor dyrare än en full sökning med gillningen hade gett (frusen
  data: kyckling 176,23 mot 172,26 kr). Provgränssnitten visar priset på
  receptkortet ("Du gillar kyckling · 32,06 kr dyrare än billigaste
  alternativet", "Visa billigare recept") när bara den gillade middagen byts,
  annars en rad för veckan ("utan kyckling hade veckan kostat X kr mindre",
  "Visa veckan utan kyckling"). Bytet sparar de redan prissatta recepten med
  `change` (`action: replace`, `recipe_ids`) utan ny sökning. Förhandsvisningen
  `preview_without_like` finns kvar i API:t men används inte av gränssnitten. Byte av ett recept kräver inte gillningen
  igen. På frusen data (Lund, 3 middagar) ger "gillar kyckling" en kycklingrätt
  (176,96 kr i stället för 144,17 kr) och billigaste alternativet är
  falukorv (162,17 kr); förhandsvisningen tog 52 s lokalt.
- **"Allt" betyder blandat** (`mixed_week_ok`). Med kostvalet Allt, två eller
  fler middagar och ingen egen fördelning har minst en middag kött, kyckling,
  fisk eller skaldjur och minst en är vegetarisk. Regeln gäller nya veckor och
  byte av ett recept, men bara när de övriga valen (vid byte: den platsens
  recept) gör den möjlig. Delveckor godtas så länge de
  återstående platserna kan uppfylla den. På frusen data blir veckan 144 kr
  med falukorv i stället för tre tofu- och kikärtsrätter för 134 kr.
- **Omväxling som standard.** Högst två middagar med samma huvudprotein
  när veckan har tre eller fler. Sedan 2026-12-26 väljer inget provgränssnitt
  rätter med planeraren; reglerna i `planning_rules.py` styr förslagen i stället.
- **"Har du hemma?"** (`personal.staples_at_home`, `app/services/staples.py`).
  Personen kan bocka för salt, svartpeppar, rapsolja, olivolja, socker,
  vetemjöl och torkade kryddor. Salt, svartpeppar och rapsolja är förbockade
  från början (ägarbeslut 2026-11-15). En förbockad basvara köps inte till
  recepten och redovisas i `personal.at_home`. Det är ett påstående från
  personen, inte en skafferimängd: inget reserveras eller dras av, och raden
  ingår inte i `remaining_demands`. Basvaran köps ändå när måltiden har
  näringsgränser (värdena måste vara deklarerade), när raden har allergier
  (deklaration krävs) och för egna varor eller låsta produkter. Den visade
  näringen använder den granskade generiska referensen i samma enhet
  (salt, vetemjöl, kanel, spiskummin, gurkmeja per gram); annars, som för
  olja i milliliter, visas ingen näring för det receptet. Inget värde hittas
  på. På frusen data blir veckan 87 kr i stället för 144 kr när alla
  basvaror är förbockade.

## Sökning och skafferi (steg 5, 2026-11-16)

Varusökningen som människor ser (`ProductSearchIndex.search`, bl.a.
inköpslistans och skafferiets förslag) hittar mer och visar det rimligaste
först. `ProductSearchIndex.retrieve`, som recept- och korgförberedelsen
använder, är oförändrad, så sökorden kan aldrig göra en vara giltig för ett
recept.

- **Stavningar, synonymer och sammansatta ord** (`app/services/search_words.py`):
  sallat/sallad och ärter/ärtor även sist i sammansatta ord, en granskad
  synonymlista (vindruvor → druvor, köttfärs → blandfärs/nötfärs/fläskfärs,
  soppåsar → avfallspåse/sopsäck, frysta ↔ fryst) och ord som slutar på det
  sökta ordet med minst tre bokstäver före ("sylt" hittar jordgubbssylt,
  "mjöl" vetemjöl), utom granskade undantag (frukost är inte ost).
- **Relevans före pris:** exakt namn, sedan namn som börjar med sökningen,
  hela ord, sammansatta ord och sist övrigt; inom varje nivå som förut.
  Ett namn där ordet kommer efter "utan" ("Pasta utan ägg") hamnar sist.
- **Djur- och barnmat bara på begäran:** varor med `non_human_food` och
  varor i kategorin Barn visas bara när sökningen nämner till exempel hund,
  katt eller barnmat, eller när inget annat matchar. Sådana ord behöver inte
  stå i varans namn ("kattmat lax").
- **Färdiga förslag:** när det skrivna ordet självt är ett ord i områdets
  varor ("mjöl") föreslås bara förslag där det är ett helt ord, så "mjöl"
  ger inte Mjölk. Medan man skriver ("mjö") visas förslagen som förut.
- **Ägg i styck** i skafferiet: recepten räknar ägg i gram, så "ägg 6 st"
  frågar efter storlek och sparar antal × standardvikten utan skal
  (`EGG_STANDARD_EDIBLE_G`: S 42, M 51, L 60 g), samma som för köpta ägg.
- **Sort i stället för produkt:** när ett brett ord inte räcker för recepten
  föreslår skafferiet sorter som räcker som de skrivs (`pantry_usage.KINDS`:
  ris → långkornigt ris, jasminris, basmatiris; lök → gul lök, rödlök),
  tillsammans med listan över bestämda varor. Krav på exakt produkt
  (ägarbeslut 2026-11-13, till exempel olivolja) kräver fortfarande en vald
  vara.

## Fart (steg 6, 2026-11-16)

Mätt på beta 2026-11-16 (3 middagar, salt/peppar/rapsolja hemma): Lund 51 s
(kö-steget 8 s, varufakta 11 s, kvalificering 15 s, veckosökning 16 s), Malmö
81 s (34 butiker, alltså 90 s-gränsen: kö-steget 7 s, varufakta 15 s,
kvalificering 15 s, veckosökning 40 s). Planerarens egna tider för Lund:
varufakta 7,4 s och minnesrensning 7,0 s.

- **Minnesrensningen efter jobbet** (`planner_memory.reclaim_and_freeze`):
  den fulla skräpsamlingen före varje jobb (7–8 s i "kö") och före sökningen
  (7 s) gick igenom alla långlivade delade cacher. Nu körs den fulla
  samlingen efter att jobbets resultat är ute, innan nästa jobb släpps in, och
  fryser det som överlever (`gc.freeze`), så att samlingarna under nästa jobb
  bara går igenom jobbets egna objekt. Före jobbet samlas bara unga objekt.
  Inget levande tillstånd släpps; cykliskt skräp bland frysta objekt samlas
  efter nästa jobb.
- **Varufakta delas mellan förfrågningar** (`cached_retained_facts`): samma
  aktiverade prisunivers och oförändrade källfiler (databas, råfiler,
  Axfood-detaljer: storlek och ändringstid) ger samma faktaobjekt i högst
  `SMAKO_RETAINED_FACTS_TTL` sekunder (600, 0 stänger av). Versionen räknas
  inte om när faktan laddades av planeraren själv och inte ändrats.
- **Veckosökningen slutar när den inte hittar något billigare**
  (`SMAKO_MENU_SEARCH_STALL_SECONDS`, 10 s; 0 som förut). Tidigare letade den
  tills 12 s återstod av tidsgränsen. På frusen Malmödata kom alla sex
  förbättringar inom 0,6 s och resten av en 90 s-gräns ändrade inget: 78 s
  blev 52 s med samma vecka (153,00 kr). Planen redovisar
  `improvement_search_seconds` och `stop_reason`
  `no_improvement_for_stall_seconds`, och meddelandet säger att vi slutade leta
  när vi en stund inte hittat något billigare. Globalt lägsta pris är som
  förut inte bevisat.
- **Näringsuppvärmningen** körs i upp till tre rundor om en runda når sin
  gräns på 45 s; varje runda väntar på en ledig planerare.
- **Gillningar** kostar ingen extra planering (se steg 4).


### Fart för alla områden (2026-11-17)

Ägaren: Malmö är för långsamt, och åtgärderna ska gälla Smako, inte en stad.
Mätt på frysta Malmö-data (34 butiker), varm process:

- Receptprövningen (ett recept i taget) sparas utan gillar, ogillar och antal
  middagar (`_qualification_meal`, `_qualification_context`), och butikerna
  räknas som den mängd som faktiskt jämförs. En ny kombination av sådana val
  i samma butiker gör om 2 s i stället för 14–38 s. Förvärmningen kör en vanlig
  middagsvecka i hela området, så den första sådana planen också slipper det.
- Skalade recept hålls per recept och portioner (`recipe_library._scaled`),
  och spårningen av recept beskrivs först när diagnostiken skrivs: 22 → 14 s
  i receptprövningen även när inget annat är sparat.
- Sökningen slutar inte bara efter 10 s utan förbättring utan också först
  efter 1 000 prövade veckor (`SMAKO_MENU_SEARCH_STALL_EVALUATIONS`). Med
  bara tiden berodde resultatet på datorns fart: fem middagar gav 309,90 kr i
  stället för 283,62 kr när varje vecka tog lite längre.
- Ekologisk andel prövas exakt bara på hela veckor; delveckor prissätts vanligt.

Resultat, fem middagar efter en annan plan i samma butiker: 75 → 35 s med samma
korg (283,62 kr). Första planen för helt nya butiker är fortfarande 40–75 s
lokalt; sökningen (10–25 s) och prövningen av ett recept i taget i alla butiker
(ca 9 s) är det som återstår.

### Flera kärnor och flera användare samtidigt (2026-11-17)

Ägaren: Smako ska dela upp arbetet på så många kärnor det går, bland annat så
att flera användare kan räkna fram sina recept samtidigt. Planeraren är Python
och kör en kärna åt gången, och appen släppte in en plan i taget
(`PLANNER_MAX_CONCURRENT_REQUESTS=1`). Delningen sker med `os.fork`
(`planner_processes.py`): ett barn startar som en exakt kopia av planeraren
med inläst prisunderlag, fakta och varma cacher, gör sin del och skickar bara
tillbaka resultatet. Föräldern fattar alla beslut.

- **En plan per process** (`run_plan_in_process`, anropas från
  `api/plan._run_personal_thread`). Barnet rapporterar sina steg genom ett rör,
  så webbläsaren ser samma förlopp. Det skickar tillbaka planen eller felet och
  det det lärt sig för senare planer: receptprövningens rader, förpacknings-
  priser och produktupplösningar (`register_warm_cache`). En avbruten begäran
  stoppar barnet direkt, och om barnet dör planerar föräldern själv.
- **Receptprövningen på flera kärnor** (`_qualify_in_processes`). Okända recept
  delas i skivor. Föräldern prövar en skiva själv och barnen de andra.
  Raderna läses sedan som kända rader, så resultatet blir detsamma som på en
  kärna.
- **En gemensam budget** (`reserve_processes`). Varje extra process, en plans
  egen eller en provare, tar en plats. Platsen kräver en ledig kärna
  (`SMAKO_PLANNER_PROCESSES`, standard alla utom en, högst 8) och plats i
  minnet just nu. CPython skriver referensräknare i varje objekt en process
  läser, så ett barn kopierar det minne det rör vid. I Malmö var det 0,2–0,45 GB
  per barn av en app på 1,4 GB. Utan budgeten fick tre samtidiga planer med var
  sin uppsättning provare en container på 7 GB att ta slut på minne. Budgeten
  räknar med det största barn som setts, med marginal, och med minst halva
  appens privata minne. Barn som redan kör räknas som om de inte vuxit än.
  Planer som kör samtidigt delar kärnorna.
- **Skydd.** Varje barn fryser det ärvda ur sin skräpsamling (`gc.freeze`), så
  att en skräpsamling inte kopierar allt. Barnet får också högre
  `oom_score_adj`: tar minnet ändå slut stoppas ett barn, aldrig webbappen.
  Låsen i de delade cacherna byts ut i barnet (`register_fork_safe`). Barn
  skriver inga filer och avslutas med `os._exit`.
  `SMAKO_PLAN_PROCESSES=0` stänger av en plan per process.

Mätt på servern på aktiverat Malmö-underlag (54 butiker), samma plan och samma
pris (118,08 kr) i alla körningar, kalla delade cacher:

- **Tre olika planer samtidigt** (6 kärnor, 7 GB): i samma process 152–229 s
  var. Med en process per plan 87–93 s var, med samma tre korgar (106,08,
  134,82 och 158,35 kr) och högst 5,0 GB minne.
- **En plan ensam**: 60 s → 55 s med tre provare (minnet räckte till tre).
  Prövningen går fortare, men sökningen förlorar en del av vinsten. Barnen
  börjar kalla och gör om gemensamt arbete, och det de skickar tillbaka är
  kopior, inte förälderns egna objekt. Att inte skicka tillbaka något gav
  22 s i prövningen men 34 s i sökningen. En snabbare ensam plan kräver att
  prövningen delas upp på ett annat sätt, till exempel att gemensamma
  ingredienser prissätts en gång före delningen.

- **Bakgrundsarbete går sist** (`run_in_background_thread`). Uppvärmningen
  efter en start får ingen provare. Direkt efter aktiveringen 2026-11-17 tog
  den alla provare i tio minuter, och de första planerna (Malmö och Lund)
  hann inte bli klara bredvid den. Med en provare (2026-11-18) prövade
  provaren 1 149 recept för alla fyra näringsämnen. Det höll undan 2,6 GB och
  gav 1,7 MB per recept i uppskattningarna, så en proteinplan bredvid fick
  ingen provare. Uppvärmningens Malmövarv slutade ändå vid sin tidsgräns.
  Tråden gick dessutom med lägsta CPU-prioritet (nice 19) fram till #113. Det
  gav ett eget fel, se "Varför uppvärmningen inte längre har lägsta prioritet"
  nedan. Nu har tråden vanlig prioritet och stannar i stället så fort en
  persons plan släpps in.

- **Näringsunderlag delas i stället för att kopieras per vara**
  (`reference_evidence`, `wrap_evidence`, 2026-11-18). Mätt i en process på
  betan: en Malmöplan med protein minst 29 g byggde 346 774 underlag och växte
  med 3 GB under prövningen av 1 149 recept. Den största delen var två saker.
  Den första var provenienssteget som varje näringsämne hos varje vara fick en
  egen kopia av (ca 1,9 miljoner ordböcker). Den andra var Livsmedelsverkets
  referensunderlag, som byggdes om vid varje anrop (ca 1 miljon objekt). Båda
  är nu ett delat, oföränderligt objekt per steg och per livsmedel. Med mindre
  minne per recept får en näringsplan fler provare.

- **Veckosökningen prisar på flera kärnor** (`SpeculativeWorkers`,
  `evaluation_workers`, ägarbeslut 2026-11-18). Mätt efter uppvärmningen: en
  vanlig Malmöplan tog 43 s, varav 30 s veckosökning på en kärna. Sökningen
  föreslår en meny i taget och beslutar efter varje. Så länge den bästa veckan
  står kvar vet man vilka menyer som kommer härnäst (nästa ankares första
  meny, sedan utbytena mot den bästa veckan). Provare som gaffeln skapar ur
  den sökande processen prisar dem under tiden, mot det tak som gällde när de
  skickades. Sökningen själv är oförändrad. Den tar en provares svar bara för
  exakt den meny den står vid och prisar annars själv som förut. Ett svar som
  beskärs mot ett äldre tak beskärs också mot det nuvarande. En meny som det
  nuvarande taket skulle ha beskurit kan inte slå den bästa veckan. Därför hittar
  sökningen samma veckor i samma ordning, med samma antal prövade menyer, bara
  fortare. En felaktig förutsägelse kostar bara provarens tid. Stoppregeln
  "10 s utan bättre vecka" räknar med provare den prissättning som har gjorts,
  inte väggklockan. Det är varje använt svars egen tid plus det sökningen
  prisade själv. Sökningen stannar alltså efter lika mycket arbete som ensam.
  Med väggklockan sökte den 10 s efter sin sista förbättring, och då sparades
  bara 5 av 19 s (mätt på betan). Medan sökningen väntar på svaret för sin
  nuvarande meny ger den lediga provare nya menyer. Utan det stod provarna
  stilla i 23 av 34 s i en Malmöplan på betan. Provarna tas ur
  samma kärnor och minne som prövningens. Av med
  `SMAKO_PARALLEL_WEEK_SEARCH=0`.
- **Sidan ser en färdig plan direkt.** Den frågade varannan sekund och såg
  därför en färdig plan i snitt en sekund sent. Nu frågar den igen direkt med
  `?wait=2`, och servern håller frågan tills planen är klar eller i högst två
  sekunder. Det blir lika många frågor som förut.

- **En kall plan i taget per område** (`PlannerAdmissionController`,
  `warmth_scope`, ägarbeslut 2026-11-18). Den första planen i ett område efter
  en start eller ett nytt prisunderlag räknar fram det som senare planer
  återanvänder. Tre sådana samtidigt hann inte bli klara på betan. Därför väntar
  en plan i ett område som ännu saknar en färdig plan på områdets första plan.
  Väntan sker i kön, och tidsgränsen börjar först när motorn startar.
  Därefter räknas områdets planer sida vid sida. Andra områden påverkas inte.

- **Ett barn räknas som det det kopierar** (`_child_bytes`, 2026-11-18).
  Tidigare räknades ett barn som minst halva appens privata minne. Appen hade
  vuxit till 5,8 GB med varma cachar, så varje barn räknades som 2,9 GB. Med
  3,5 GB ledigt fick ingen plan en egen process och prövningen bara en
  provare. Ett nytt näringskrav (protein minst 31–35 g, eller protein och
  kcal) tog då 60–80 s i prövningen på en kärna, och sidans frågor om läget
  kunde vänta över 60 s. Nu räknas ett barn som det största barn som har
  setts, plus 25 %. Innan något barn har setts räknas det som högst 1 GB.
- **Planprocesser och provare räknas var för sig** (samma dag, efter
  aktiveringen av #101). En Malmöplans egen process kopierade upp till 2,7 GB
  (den läser hela prisunderlaget och bygger sina cachar), en provare 0,2–0,45
  GB. Med en gemensam största storlek räknades varje provare som 3,4 GB, och
  planen fick ingen provare alls. Nu har varje sort sin egen största storlek.
  Planprocessen skickar provarnas storlek till appen när den lämnar tillbaka
  dem. Det en plan redan har kopierat är redan borta ur det lediga minnet, så
  bara det den kan kopiera till hålls undan.
- **Provare räknas efter sina recept** (2026-11-18, efter #102). En provares
  kopia växer med de recept den prövar, eftersom den fyller sina egna cachar.
  0,6 GB för 460 Malmörecept, 1,5 GB för 1 148. Räknad efter den största
  provaren som hade setts såg två provare för stora ut. Planen fick då en
  provare, som fick hälften av recepten och blev stor igen. Nu räknas varje
  provare som en fast del (0,5 GB, det gaffeln rör direkt) plus det mesta
  minne per recept som har setts (ca 0,9 MB), för den del den får.
  Planprocessen skickar måttet till appen. Utan den fasta delen gav små delar
  2,4 MB per recept, och nästa plan fick ingen provare (#104, rättat samma
  dag).
- **Uppskattningarna följer de senaste barnen** (samma dag, efter #105). Den
  första planen efter en start fyller alla cachar från början och kopierade
  mycket mer per recept än senare planer. Med största värdet någonsin fick
  varje senare näringsplan en provare (mätt: 1 876 recept på två kärnor,
  50 s). Nu gäller största värdet bland de åtta senast avslutade barnen av
  varje sort. Ett barn som räknar höjer fortfarande uppskattningen direkt.
  Marginalen på provarna är 10 %, eftersom båda delarna redan är uppmätta
  maxvärden. Varje reservering loggas som `planner_workers` (antal och MB,
  inget om personen).
- **En plan räknar sig själv som en provare när den ber om provare** (samma
  dag, efter #106). Planprocessen prövar själv en del av recepten och växer
  då ungefär som en provare. Sin stora tillväxt får den senare, i veckosökningen,
  när provarna redan är borta. Att hålla undan den tillväxten mot planens egna
  provare gav en blandad näringsplan i Malmö en provare. Dess del tog mer än
  halva tiden och gjordes sedan om i planen, så planen hann inte bli klar.
- **Ett näringskrav prövar inte om det som redan föll bort**
  (`_with_ordinary_rejections`). Ett krav lägger bara till kontroller. Varje
  ingrediens begränsas till varor med rätt deklaration. Alternativ söks bara
  från en korg som finns. Sedan kommer kontrollerna av näring och vikt. Ett
  recept som samma val utan krav underkände underkänns därför också med
  kravet, av samma skäl. Raderna slås upp under samma begäran utan krav,
  eftersom alla måltiders krav ingår i sammanhanget. Ett nytt krav prövar
  alltså bara de recept som
  klarade sig utan krav (i Malmö ca 1 880 av 2 297). Recept som klarade sig
  prövas igen. Med kravet får varje ingrediens bara varor med rätt
  deklaration, så den billigaste korgen kan bli en annan.

- **Personers planer bär en sammanfattning av produktvägen**
  (`DIAGNOSTIC_DETAIL`, 2026-11-18). Hela vägen (varje prövat recepts
  ingredienser, mängder och instruktioner samt varje produkts sammanhang) var
  13 MB av en Malmöplans 13,2 MB. Den byggdes (cirka 4 s), skickades mellan
  processer, sparades och laddades ned med varje plan. Ingen sida läser den.
  Motorn var klar efter 26 s, men svaret kom först efter 39 s. Webbappens
  planer bär nu antal och receptsökningen. Hela vägen finns kvar där planeraren
  körs direkt: driftens återskapande, tester och mätskript.

`deploy/compose.yaml` släpper nu in tre planer samtidigt
(`PLANNER_MAX_CONCURRENT_REQUESTS=3`). Det gäller först när ägaren beslutar
att slå ihop och aktivera, och bara om serverns `.env` inte sätter ett eget
värde.

### Delat minne, GIL-fri Python och snabb inläsning (2026-11-17)

Ägaren frågade om flera processer kan dela samma minne och godkände stora
ombyggnader. Mätt på servern med Malmö (113 779 produkter):

- **Var minnet finns:**

  | Del | Minne | Objekt | Inläsning |
  |---|---|---|---|
  | Prisunderlaget | ca 960 MB | 1,3 miljoner | 62–76 s |
  | Produktfakta | ca 290 MB | – | 70 s |
  | Receptbiblioteket | ca 280 MB | – | – |
  | En plans cacher | ca 250 MB | – | – |

  Barnprocesserna i #97 delar redan det mesta av underlaget. Det de kopierar
  (0,2–0,45 GB) är mest deras egna nya data.
- **GIL-fri Python 3.14** (`planner_processes.free_threaded`): appen går på
  den och alla planerartester går igenom. Där körs planer och provare som
  trådar på kopior av planeraren (`_thread_copy`), med egen optimerare och
  egen prissession per tråd.
  - Utan egen optimerare rangordnade en tråds prisinställning andra trådars
    varor, och recepten blev 17 kr dyrare.
  - Tre planer samtidigt tog 105–113 s mot 87–93 s med processer. En ensam plan
    i en egen tråd tog 58–59 s mot 61–63 s.
  - Orsaken: ett objekt läses snabbt bara av den tråd som skapade det. Andra
    trådar är ca 1,8 gånger långsammare, med sex trådar på samma data 3,3
    gånger. Webbappens planer körs aldrig i den tråd som läste in underlaget.
  - Ren räkning skalar däremot fullt ut.
  - Läsning utan lås i heta cacher (`pure_memo`, träffar i
    `_ThreadSafeLru`) ändrade inte detta, men är kvar eftersom svaren är
    desamma.
  - Slutsats: processerna i #97 gäller tills vidare.
- **Underlag utanför Python-objekten:** planeraren går igenom alla produkter
  på flera ställen i varje plan (`by_identity`, spårningen, fakta). Produkter
  som skapas vid behov skulle därför alla skapas vid första planen, och
  minnet bli detsamma.
- **Prissättning på kolumner** byggs inte: prisberäkningen återanvänds redan
  mellan planer och processer (`PackageCostCache` med innehållsnycklar och
  prismallar per plan), och profilen saknar en enskild tung del.
- **Binära ögonblicksbilder** (`price_universe_snapshot`) ger däremot stor
  vinst vid start och aktivering.
  - Det färdiga, validerade prisunderlaget sparas med index, och
    produktfakta sparas för sig, i appens egen mapp
    (`SMAKO_PREPARED_SNAPSHOT_ROOT`, `runtime/prepared_snapshots`).
  - En bild hör till exakt en JSON-artefakt (SHA-256) respektive ett
    produktdigest och en källfingeravtryck, och till exakt en kodversion (alla
    kod- och datafiler under `backend/app` och `grocery_data/app`).
  - Innehållets digest kontrolleras före läsning. Cacher och lås börjar tomma.
  - Vid minsta skillnad läses JSON och källorna som förut, och en ny bild
    skrivs.
  - Malmö: prisunderlaget 76 → 5,8 s, produktfakta 70 → 1,5 s. Samma plan och
    samma pris (118,08 kr).
- **Skräpsamling:** den städar inte längre det inlästa underlaget vid varje
  körning. Ett nyaktiverat underlag fryses direkt
  (`reclaim_and_freeze`), inte först efter första jobbet.

### Så går en plan till (läget 2026-11-19)

En översikt över hela vägen, med de delar som finns beskrivna i detalj ovan
och nedan.

1. **Sidan skickar planen** (`POST /api/plans` med `Prefer: respond-async`).
   Appen kontrollerar valen, läser skafferiets version och lägger planen som
   ett jobb (`PlanJobs`). Svaret kommer direkt (202) med en adress att fråga.
   Sidan frågar med `?wait=2`, och servern håller frågan tills planen är klar
   eller i högst två sekunder.
2. **Kön** (`PlannerAdmissionController`). Högst
   `PLANNER_MAX_CONCURRENT_REQUESTS` planer räknas samtidigt (3) och högst
   `PLANNER_MAX_QUEUED_REQUESTS` väntar (4 i `compose.yaml`, 10 på betan
   sedan 2026-11-19). Exakt samma plan räknas en gång. Den första planen i ett
   område efter en start räknas ensam (`warmth_scope`). Tidsgränsen börjar
   först när motorn startar.
3. **En varm planprocess** (`run_plan_warm`, #111). Planen körs i en process
   som har gafflats ur appen tidigare och hålls kvar mellan planer. Finns
   ingen ledig gafflas en ny varm process, upp till två. Är båda upptagna får
   planen en egen nygafflad process som förut (`run_plan_in_process`). Räcker
   inte minnet till en process körs planen i appens egen process. Se nästa
   avsnitt.
4. **Receptprövningen** (`PersonalPlanner._candidates`). Varje recept prövas
   för sig mot butikerna: finns varor som täcker varje ingrediens, klarar de
   allergier, Ät inte, ekokrav och näringskrav? Raderna sparas utan gillar,
   ogillar och antal middagar, så nästa plan i samma butiker återanvänder dem.
   Okända recept delas på provare (`_qualify_in_processes`).
5. **Veckosökningen** (`MenuOptimizer._optimize_complete_slots`). Den
   föreslår hela veckor, billigaste först, och prisar varje vecka som en hel
   korg.
   - Först en snabb undre gräns (`BasketOptimizer.lower_bound`: varje rads
     billigaste vara i någon butik). Kan veckan inte slå den bästa hittills
     hoppas den över (`MenuBoundPruned`).
   - Annars hela korgen (`optimize`): butiksval upp till taket, kampanjer och
     förpackningar.
   - Provare prisar de veckor som säkert kommer härnäst
     (`SpeculativeWorkers`).
   - Sökningen slutar när den både har gått 10 s utan en bättre vecka och har
     prövat 1 000 veckor utan förbättring. Med provare räknas sekunderna som
     prissättningsarbete, annars som väggklocka.
6. **Avslut.** Den valda veckan kontrolleras fullt (näring, allergier,
   mängder), och planen sparas och skickas tillbaka till appen.

Efter en start eller ett nytt prisunderlag förbereder appen varufakta
(`source_facts_prewarm`) och recepten till kartan och förslagen
(`campaign_recipes`). Inga hela planer körs i förväg sedan 2026-12-26.

### Varma planprocesser (#111, 2026-11-19)

En plan som körs i en nygafflad process tog dubbelt så lång tid som samma plan
i en process som redan hade kört en plan. En vanlig Malmöplan tog 68 s ny och
35 s varm, med samma vecka (143,62 kr). Orsaken är två saker:
- **Kopior:** varje sida minne som en ny process rör vid kopieras först.
  CPython skriver referensräknare i varje objekt den läser.
- **Kalla cacher:** varje cache i processen börjar tom.

I sökningens provare var `resolve` 85 av 129 s.

Nu (`run_plan_warm`, `_warm_main`):
- **Antal:** upp till `SMAKO_WARM_PLAN_PROCESSES` (2) planprocesser gafflas
  en gång och tar plan efter plan.
- **Byte:** en process byts efter `SMAKO_WARM_PLANS_PER_PROCESS` (40) planer,
  eller när dess eget minne går över `SMAKO_WARM_PROCESS_LIMIT_MB` (4 096).
  Den stängs när ingen har planerat på `SMAKO_WARM_IDLE_SECONDS` (600).
- **Nytt prisunderlag:** när det byts svarar processen `WarmStale`. Alla
  lediga varma processer tas då bort, och planen körs som förut.
- **Efter varje plan** körs `gc.collect(); gc.freeze()`, så att nästa plans
  skräpsamling inte går igenom det som redan finns.
- **Oförändrat:** kön, minnesbudgeten, stegen till sidan och avbrott fungerar
  som förut.
- **Varje recept** får sitt innehållsdigest beräknat en gång per process
  (`_recipe_digest`), inte två gånger per plan.

En varm process tar 1,2–1,6 GB. Mätt på servern (Malmö, samma resultat
143,62 kr i alla körningar):

| Fall | Tid |
|---|---|
| Ny process | 65–68 s |
| Varm, sökning med provare | 18–21 s |
| Varm, sökning ensam | 25,5 s |
| Protein 26 g, varm, ensam | 49 s |
| Protein 25 g, varm, med provare | 32 s |

Provarna i veckosökningen hjälper alltså också i en varm process, och de är
kvar.

### Valda recept och förslag utan onödigt arbete (2026-12-27)

Ägaren: en användare väljer oftast högst fem recept. Inköpslistan ska gå fort, sidan
ska svara för flera samtidigt och 40 kommuner ska få plats.

Profilen av en lista med fem valda recept i Malmö: två tredjedelar av tiden gick till
att bygga hela receptbiblioteket med alla skalade versioner, för en jämförelse som
aldrig görs när recepten är valda eller med dagens biblioteksökning
(`retain_library_comparison`). Själva inköpsräkningen tog 1–2 s. Nu:
- **Listan** läser bara biblioteket när jämförelsen kan göras (`_prior_recipe_ids`).
- **Förslagen** räknar en vara som veckan inte behöver och som inte finns hemma en gång
  per butik i stället för tre (`Adding.row`). Mängderna per rätt sparas för alla med
  samma varor hemma och lika många portioner (`Links.to_buy`).

Mätt på servern med betans prislistor, en kärna, samma svar i alla 30 jämförelser:

| | Före | Efter |
|---|---|---|
| Lista med 1–5 valda recept, Malmö | 7,2–8,5 s | 1,0–1,4 s |
| Lista med 1–5 valda recept, Lund | 5,5–6,0 s | 0,4–0,8 s |
| Sex förslag, Malmö | 2,5–2,9 s | 1,1–1,8 s |
| Sex förslag, Lund | 1,4–1,5 s | 0,5–0,9 s |

Mål för fem valda recept: under 3 s ensam och under 10 s när sex räknar samtidigt.

### En vara bedöms en gång, inte en gång per butik (2027-01-02)

I Stockholm säljs samma vara i tiotals butiker, och varje butik har en egen rad i prislistan.
`resolve` matchade och prövade varje rad för sig. Nu matchas varan en gång, och raderna för de
andra butikerna får butikens egna uppgifter: namn, id, pris, kampanj och källa (`same_item.py`).
Alla butiker är kvar och svaret är detsamma.

- Vilken vara det är avgörs av alla fält utom butikens egna. Ett nytt fält i `Product` hör till
  varan tills någon säger något annat, så att två varor aldrig blandas ihop av misstag.
- Det som beror på källan (varufakta, granskade kopplingar, mängd) prövas fortfarande per rad.
- Priset delas bara när det är detsamma för alla varje dag: ett paket utan kampanj,
  medlemspris eller köpvillkor. Kassapriset (`recipe_costs.Checkout`) delas på samma sätt.

Mätt på alla 1 042 uppslag som minst två sparade recept har i Stockholm: 147 sekunder blev 67, och
i Malmö (1 045 uppslag, två dagar senare) 74 blev 39. Inget pris och ingen vara skilde.

### Prislistan ligger på disk (2026-12-28)

Ägaren: 40 kommuner ska få plats och en lista ska ändå gå fort. Tidigare låg varje kommuns
hela lista i appens minne (Malmö: 157 812 rader, cirka 1,9 GB med allt runt omkring). Nu är
listan en fil, och appen läser en vara, ett sökord eller ett pris först när någon behöver det.

- **Filen** (`disk_tables`) har tabeller med värden efter plats eller nyckel. Den öppnas med
  `mmap`, så planprocesserna delar samma sidor. Varje värde har en kontrollsumma. Filen hör
  till en publicerad lista, en version av varufakta och en kodversion; annars öppnas den inte.
- **Listan** (`price_list_on_disk`) beter sig som listan i minnet: samma positioner, samma
  ordning, samma svar. Allt som räknas fram en gång per lista följer med i filen: varufakta,
  sökningens ord, vad varje livsmedel träffar, granskade kopplingar och vad rätterna kostar i
  varje butik (`prepared.ahead`). Smako lär sig av alla butiker tillsammans, så filen gäller
  hela kommunen och inte bara de butiker någon valt.
- **Skrivs vid sidan om** (`lists_on_disk`). En egen process läser den publicerade filen,
  räknar fram allt och skriver. Under tiden svarar appen från den gamla listan. Sedan öppnar
  appen den nya filen och byter. En process i taget, och bara när minnet räcker.
- **Vid ett släpp** skriver den nya versionen sina filer innan den gamla appen stoppas
  (`scripts/beta_release_workers/prepared_lists.py`).
- **Saknas filen** läses hela listan in i minnet som förut. Appen skriver då filen i
  bakgrunden och byter till den.
- **Det senast lästa** ligger kvar i minnet, högst 12 000 varor per lista. En lista som ingen
  frågat efter på tio minuter släpper det också.
- `SMAKO_LISTS_ON_DISK=0` stänger av allt detta. Utan `SMAKO_PREPARED_SNAPSHOT_ROOT` ligger
  listorna också i minnet.

- **Recepten från andra sidor** följer med i filen sedan 2027-01-02 (`linked_needs`): vad som går
  att köpa till varje ingrediens som minst två sparade recept har, i varje butik, med pris.
  Stockholms fil tar 84 sekunder längre att skriva (298 i stället för 214 på arbetsdatorn), blir
  1 MB större och behöver 36 MB mer minne medan den skrivs. Priserna för alla butiker ligger i
  filen och inte i appens minne. Saknas raderna söks varorna upp som förut.

`test_price_list_on_disk.py` jämför varje tabell, sökning, varufakta, recept och matplan med
samma lista i minnet.

Mätt på servern 28 december i en egen container med betans listor för Lund (65 000 rader)
och Malmö (157 000 rader). Samma 21 inköpslistor räknades på båda sätten och fick samma
summor.

| | I minnet | På disk |
|---|---|---|
| Appens minne efter start | 1 260 MB | 348 MB |
| Alla processer efter provet | 5 328 MB | 2 327 MB |
| Första receptsökningen | 61 s | 6 s |
| Allt förberett efter start | 8 min | 49 s |
| Fem recept i Lund, en användare | 1,6–6,7 s | 0,6–2,8 s |
| Fem recept i Lund, sex samtidigt | 3,4–7,2 s | 1,2–3,9 s |
| Fem recept i Malmö, en användare | 1,3–6,7 s | 2,7–8,1 s |
| Fem recept i Malmö, sex samtidigt | 1,6–13,9 s | 1,0–10,1 s |
| Andra anrop under tiden, i mitten | 51–60 ms | 6 ms |
| Andra anrop under tiden, som mest | 930 ms | 106 ms |

Den längsta tiden gäller första listan efter en start. En ensam användare i Malmö väntar
alltså någon sekund längre än förut (3–4 s efter den första), flera samtidiga kortare.
Ett förslag i Malmö tar 0,3–0,4 s, och sex samtidiga 2,6–3,2 s. Att skriva en ny lista
tog 3 minuter för Lund och 7 för Malmö, med 2,2 och 2,5 GB minne som mest.

Samma dag provades Stockholms lista från hämtningskön (122 670 rader) på utvecklingsdatorn.
Filen blev 194 MB, processen behövde ca 1 GB minne, och resultatet är bit för bit detsamma
före och efter dessa rättningar:

| Steg | Före | Efter |
|---|---|---|
| Läsa in listan | 68 s | 46 s |
| Skriva filen | 84 s | 33 s |

- Pythons sparfunktion (`pickle`) behåller utrymmet efter ett stort värde och tömmer allt
  före varje nytt värde. Efter ett stort värde tog varje litet 550 µs i stället för 1 µs.
- Samma vara säljs i många butiker. Orden i dess namn räknas nu fram en gång.
- `pure_memo` tar bort flera gamla svar åt gången när det är fullt.
- Recepten förbereds om när koden ändras. Det tog 10 minuter på utvecklingsdatorn, där varje
  liten fil väntade 250 ms på disken. Servern behöver 2 ms.

Ersätter lösningen från 27 december, där en planprocess läste in bara de valda butikerna.
Den gjorde inte listan snabbare, och hela listan måste ändå finnas i minnet för kartan och
sökningen.

### Snabbare första lista och inga listor som fastnar (2026-12-28)

- **Granskade kopplingar letas upp en gång.** Varje ny planprocess gick igenom alla varor
  efter granskade receptkopplingar (2,6 s i Malmö) och ägarens godkända varor (0,4 s).
  `found_ahead` gör det när listan tas i bruk, och processerna ärver svaret.
- **Kvittopriserna** läste alla inställningar 500–900 gånger per lista. Nu läses bara
  sökvägen till databasen.
- **Listor som fastnade.** En planprocess är en kopia av appen. Höll en annan tråd ett lås
  just då följde det med låst, och kopian väntade på det tills tiden var slut: "Vi hann
  inte hitta en fungerande lista" efter 63–93 s. Det hände 3 av cirka 185 listor när 3–6
  personer räknade samtidigt (`compact._OWNERSHIP_LOCK`). Nu får varje kopia nya lås för
  allt som ligger i appens moduler (`planner_processes._renew_locks`). Ett objekt med eget
  lås som inte ligger direkt i en modul anmäler sig med `register_fork_safe`.

**Grön chili.** Jämförelsen hittade ett fel i minnet som alla förfrågningar delar: ett
recept som väger chilin fryst tar inte färsk jalapeño, och det svaret användes sedan
för alla recept med grön chili (eller tvärtom, beroende på vilket recept som kom
först). `RecipeComputationCache.forms_for` skiljer dem nu åt.

### Förslag som inte gör sidan långsam för andra (2026-12-28)

Förslagen räknas i appen, som bara gör en sak i taget. Sex samtidiga förslag i Malmö tog
3,1–3,7 s och höll upp andra anrop lika länge. Nästan all tid gick till att leta upp
butikernas billigaste vara för samma mängd om och om igen: 21 000 gånger per förslag för
1 900 olika mängder. Nu:

- **Billigaste köpet per butik sparas för alla** (`Links.lowest`). Den som undviker just
  den varan får butikens näst billigaste, som förut.
- **Samma vara och mängd räknas en gång per förfrågan** (`Adding.row`).
- **Kampanjvarorna läses en gång per prislista** (`campaign_recipes.once`), inte vid varje
  förslag och kartbesök.
- **Efter en start eller en ny prislista** räknas ett vanligt hushålls mängder och priser i
  bakgrunden (`meal_suggestions.warm`), för två och fyra portioner.

Mätt på en utvecklingsdator med en provlista för Stockholm (120 000 rader, 11 butiker med
hela eller delar av sortimentet), en kärna:

| | Före | Efter |
|---|---|---|
| Sex förslag, inget valt | 0,28 s | 0,06 s |
| Sex förslag, tre valda rätter | 0,51–0,56 s | 0,12–0,13 s |
| Sex förslag, något man inte äter | 0,42–0,46 s | 0,18 s |
| Fyll tre tomma måltider | 0,57–0,60 s | 0,18–0,19 s |

Nio olika fall gav exakt samma förslag och priser som förut.

### Sidan står inte still när en ny prislista läses in (2026-12-28)

Efter varje start och varje ny prislista stod hela appen still flera gånger. Vid en
omläsning av Malmö på servern var stoppen 2,6, 2,8, 3,2 och 4,8 s. Två saker höll hela
appen medan de pågick:

- **Pythons städning av minnet** gick igenom allt som just hade byggts, fast allt skulle
  vara kvar. Den hittade högst två tusen små objekt. Arbete som bygger sådant som blir
  kvar (prislistan, varufakta, kartans rätter, de första förslagen) läggs nu undan i
  stället (`planner_memory.building_what_stays`).
- **Stora faktablock blev text i ett enda anrop** (1–3,5 s). De skrivs och kodas nu 500
  rader i taget med exakt samma text (`meal_prepared_artifacts.rows_in_pieces`).

En ersatt prislista försvinner ur minnet direkt vid bytet. Sökregistret pekade tidigare
tillbaka på sin lista, så den gamla låg kvar tills nästa fulla städning. Pekaren är nu
svag (`ProductSearchIndex.belong_to`). Listorna från appens start låg till och med kvar
tills appen startades om, eftersom startrutinens egna variabler lever lika länge som
appen. Starten gör därför det arbetet i `main._prepare_price_lists`. Därför räcker en full städning per dygn, räknat
från starten. Den tar 5 s på servern och körs bara efter en matplan.

Inläsningen av Malmös lista för sig, en kärna: 102 s före och 96 s efter. Längsta
städning: 1,07 s före och 0,00 s efter.

Appen svarar nu så snart prislistorna är inlästa. Uträkningen som gör den första
matplanen snabb och receptbiblioteket görs i bakgrunden, före varufakta
(`schedule_source_facts_prewarm(first=...)`).

Receptbiblioteket sparas färdigt, som prislistorna (`recipe_library_saved.py`). Att läsa
329 MB recept, kontrollera dem och räkna om dem till 1–4 portioner tog cirka 90 s av
processortid vid varje start. Att läsa tillbaka den sparade filen tar 3 s och ger lika
recept. Filen hör till en biblioteksversion och en kodversion. Släppet sparar den innan
sidan byts, tillsammans med prislistorna.

Två fel syntes när starten slutade vänta. Två trådar läste biblioteket samtidigt, och
receptsökningen gjorde det i sidans egen tråd så att alla andra väntade. Nu väntar den
andra tråden på den första (`computed_once.py`), och sökningen körs i en arbetstråd.

| Mätt i en isolerad kopia på servern | Före | Efter |
|---|---|---|
| Sidan svarar efter omstart | cirka 52 s | 9–10 s |
| Första receptsökningen direkt efter det | 98–162 s utan de två rättelserna | 6–6,5 s |
| Första förslagen direkt efter det | – | 0,7 s |
| Släppets förberedelse, medan den gamla sidan svarar | cirka 180 s | 256 s |

Den som skriver nytt bakgrundsarbete ska alltså använda `building_what_stays()` när
resultatet blir kvar, och aldrig göra om en hel stads rader till text i ett anrop.

### Billigare prissättning och näringskontroll (#112, 2026-11-19)

Profil av en varm vanlig Malmöplan (en kärna, profilerad 45 s):
- **Veckosökningen** tog 35 s, och nästan allt var prissättning.
- **`lower_bound`** tog 21 s av dem. Den räknar ut varje butiks bästa vara
  för varje rad (`_store_best_quotes_with_key`, 20 000 anrop).
- **Fullständiga priser:** 68 000 priser måste räknas fram från början,
  47 000 av dem på den fullständiga vägen.

I en proteinplan (80 s) tog näringskontrollen 30 s: `nutrition_evidence`
anropades 544 000 gånger.

Fyra exakta ändringar:

- **Varor med erbjudanden använder samma pris per antal förpackningar.** Ett
  pris för en vara i fast förpackning beror bara på antalet förpackningar,
  också när varan har erbjudanden (flerköp, medlemspris, begränsade
  kampanjer). Antalet är redan en del av nyckeln. Tidigare räknades sådana
  varor fullt för varje ny mängd. Varor med köpvillkor, okänd mängd eller
  kopplade kampanjgrupper går fortfarande den fullständiga vägen.
- **Den undre gränsen slutar i förtid** (`lower_bound(..., stop_above=)`).
  Den slutar prissätta rader när summan hittills redan är över taket. Varje
  rad kostar minst 0 kr, så beslutet blir detsamma som med hela summan.
  Veckosökningen i en vanlig plan gick från 20 till 15 s.
- **Näringskontrollen delas mellan recept.** Varje rads godkända varor
  sparas under samma nyckel som näringsunderlaget redan använde: form,
  beredning, metod och om förpackningen vägs med ben, skal eller balja. Två
  recept med samma ingrediens i samma form kontrolleras alltså en gång. Det
  halverar antalet rader (7 000 → 3 600), men sparar lite tid, eftersom varje
  rad ändå prövar ungefär 100 varor.
- **Rättelse: hela förpackningar med ben, skal eller balja ingår i nyckeln.**
  `input_evidence` ger inget underlag för en sådan förpackning, men nyckeln
  för delat underlag tog inte med den. Två recept med samma ingrediens och
  form, där bara det ena bad om en sådan förpackning, kunde alltså ha delat
  underlag. I dagens bibliotek (2 851 recept) finns inget sådant par, så
  inget resultat ändras. Ett test kontrollerar det för varje rad i
  biblioteket.

Mätt på servern med samma process och samma fall, före och efter. Varje fall
gav samma pris, samma varor och samma sökväg (antal prövade veckor och
förbättringar):

| Fall | Före | Efter |
|---|---|---|
| Vanlig | 27,4 s | 23,6 s |
| Protein ≥ 30 g | 50,2 s | 46,6 s |
| ≤ 600 kcal | 46,4 s | 41,4 s |
| Gillar kyckling | 40,7 s | 36,6 s |
| Protein ≥ 35 g | 39,1 s | 36,1 s |

Undantaget var den första planen i en ny process, som prövade 1 204 veckor i
stället för 1 180 och hittade samma vecka. Stoppregeln räknar delvis tid, så
snabbare prissättning kan ge fler prövade veckor. Det kan bara behålla eller
förbättra den valda veckan.

På betan efter aktiveringen var tiderna för näringsplaner 4–5 s kortare än
med #111, och övriga planer ungefär oförändrade.

### Varför uppvärmningen inte längre har lägsta prioritet (#113, 2026-11-19)

Efter båda aktiveringarna 2026-11-19 svarade appen inte på över en minut
under de första cirka tio minuterna:
- **#111:** en ny plan fick inget svar inom 60 s.
- **#112:** den första planen hann inte bli klar, och nästa fick inget svar.

Uppvärmningen kör hela planer i en tråd i appens egen process. Den tråden
delar Pythons tolklås (GIL) med tråden som svarar på alla anrop. Med lägsta
CPU-prioritet (nice 19) och alla kärnor upptagna av en persons plan körde
kärnan nästan aldrig tråden, ibland medan den höll låset. Då väntade alla
anrop. Prioritetsinversion, mätt för sig med alla kärnor upptagna: ett steg
på 1 ms i huvudtråden tog i snitt 6,9 ms (högst 14 ms) bredvid en vanlig
tråd, men 73,5 ms (högst 289 ms) bredvid en tråd med nice 19.

Nu har tråden vanlig prioritet. Uppvärmningen frågar kön var fjärdedels
sekund (`others_in_flight`) och stannar så fort något annat släpps in eller
väntar. En stoppad runda räknas inte och prövas igen när planeraren är ledig.

### Prisbygget håller mindre i minnet (2026-12-17)

Serverns minne tog slut nästan varje dag 8–17 december, oftast när Malmös
priser byggdes. Orsaken var tre ställen där samma varor låg i minnet många
gånger:

- **Urvalet** gjorde alla 42 ingrediens-sökningar först och matchade sedan.
  Varje sökning kopierar hela den sparade ICA-katalogen (40 676 varor). Nu
  används och släpps ett sökresultat i taget (`ordered_searches`).
- **Kontrollen av den skrivna filen** lästes in medan det byggda underlaget
  låg kvar. Nu släpps det först. Filen läses fortfarande i sin helhet och
  jämförs med byggets id och antal varor innan den får sitt riktiga namn.
- **Publiceringen** höll två inlästa kopior samtidigt. Den kontrollerar
  fortfarande både kandidaten och den sparade filen, men en i taget.

Uppmätt lokalt med underlaget från 3 december: urvalet med 15 000 varor gick
från 2 719 till 629 MB i topp med identiskt resultat, publiceringen från
2 188 till 1 273 MB. Hela Malmöbygget på servern (17 december, 4 GB tak)
toppade på 2,9 GB mot tidigare ca 6,9 GB, med samma varor och kontrollkorg.

Uppdateringsprocessen har `oom_score_adj` 500. Om minnet ändå tar slut
stoppar kärnan planprocesser (800) först, sedan uppdateringen och sist
appen. En stoppad uppdatering lämnar förra prislistan aktiv.

### Vad appens minne består av (mätt 2026-12-22)

Mätt i en avskild kopia av appbilden `app-c195a22d5bd9` på servern, utan
nätverk och med skrivskyddade data. Appen i drift använde 7,4–7,5 GB.

| Steg | Minne |
|---|---|
| Kod, priser, produktfakta och kampanjkartans recept, Lund och Malmö | 1,9 GB |
| Samma efter sex byten av prislista (planar ut) | 2,3 GB, som mest 3,5 GB under ett byte |
| Dessutom prisförberedelse och uppvärmning av hela veckor, Malmö | +1,0 GB |
| Samma, Lund | ca +1 GB |

Gamla prislistor frigörs vid byte (en levande prislista efter fyra byten, med
och utan planer). De återstående ca 3 GB i drift byggs upp medan planeraren
används; exakt vilka cachar det är har inte mätts. `gc.collect()` räcker inte
för att se vad som frigörs, eftersom appen fryser det inlästa (`gc.freeze`).

### Förslag runt valda recept (ägarbeslut 2026-12-22)

`services/meal_suggestions.py`. Ingen veckosökning. Varje recept i biblioteket
får priset för att *läggas till*: det som är kvar att köpa efter skafferiet och
efter det som blir över i förpackningar de valda recepten redan kräver.

- Priserna är kampanjkartans (`campaign_recipes`, `recipe_costs`), uträknade en
  gång per prislista. Planen räknar exakt när receptet läggs till, så förslagets
  pris är ett ca-pris.
- Veckans butiker räknas som en; andra butiker får tillkomma upp till
  användarens högsta antal och måste spara minst 10 kr var.
- Med allergi räknas bara skafferivaror som är valda som exakt produkt.
- Ordningen: priset att lägga till, 5 % sämre per steg lägre popularitet, 30 %
  sämre per tidigare rätt med samma huvudingrediens. Recept under adminens
  lägsta popularitet, valda och ogillade recept visas inte.
- Listan blandas (ägarbeslut 2026-12-22): av sex förslag en fiskrätt, en kötträtt,
  en kycklingrätt och tre vegetariska, den billigaste av varje sort. En sort utan
  rätter lämnar sin plats till de andra. `mixed=False` ger bara de billigaste.
- Mätt på betans priser: 1,2–2,6 s i Lund, 2,1–2,9 s i Malmö, 2,4 GB med båda.

API: `POST /api/personal/suggestions`. Sida: Matplan i Alternativ C och D. D skickar
`protein` (en sorts rätt) och `every_meal` (matkök och gränser även för frukost och mellanmål).
Inte byggt än: egna recept vars ingredienser inte finns i biblioteket.

### Fyll veckan med förslag (ägarbeslut 2026-12-23)

I Alternativ C väljer personen rätterna och Smako fyller bara i. "Skapa matplan"
är ersatt av "Fyll veckan med N förslag": förslagen läggs i de tomma måltiderna,
kan bytas ett i taget och räknas först när personen trycker "Räkna ut inköpen".
Recept som läggs till i en färdig plan väntar på samma sätt och räknas en gång
(`add_recipes`). Sedan 2026-12-26 är Alternativ A borta,
Alternativ B är bara inköpslistan och Alternativ D är standard. Sedan 2026-12-28 är
de klassiska sidorna (`/personal` och `/klassisk`) borta: `/` öppnar Alternativ D och
gamla länkar leds dit (`next/choice.js`). Ingen sida ber längre servern att välja
veckans rätter; det finns kvar i API:t tills vidare.

- `fill` delar platserna efter personens egen fördelning, annars efter reglerna i
  `planning_rules.py`. Kött och kyckling är ett slag i reglerna.
- Gillar extra: varje sådan mat får en middag när reglerna medger det. Sidan
  säger till när den inte fick plats eller inte passar valen.
- Näringsgränser (`suggestion_nutrition.py`): den billigaste varan med
  näringsdeklaration räknas. Rätter där en vara saknar uppgift visas inte.
- Ekologisk andel: varje rätt räknas med minst den andelen ekologiskt i kronor.
- Alla rätter väljs för samma få butiker. Varje rätt i sina egna billigaste butiker
  gav veckor som inte gick att köpa i två butiker (prov på betans priser 2026-12-23).
- En vecka där alla måltider redan är valda räknas som den är: reglerna för variation
  (rättform, råvara, matkök) gäller bara det Smako väljer. Kost, allergier, gränser och
  samma rätt två gånger prövas som förut.
- Första läsningen av näringsuppgifter per prislista tar ungefär 1 min i Lund och
  2 min i Malmö. Den görs i bakgrunden, och sidan frågar igen (`ready: false`).
- Mätt: förslag 2–3 s i Lund och 5–6 s i Malmö (3–10 s med näringsgränser),
  inköpen för 3–7 middagar 8–16 s.
- Förslagen använder recepten i grundstorlek. Med snäva näringsgränser kan den
  gamla sökningen därför hitta fler rätter.

### Prisuppdateringen går först (2026-12-05)

Morgonens prisuppdatering körde 05:47–07:02 UTC 2026-12-05. Uppdateringsprocessen
för Malmö växte till ungefär 6 GB. Samtidigt laddade appen om Lund, förberedde
produktfakta och värmde planer med extra processer. Ledigt minne föll till
170 MB vid 06:30. Appen svarade knappt på åtta minuter (loopstopp upp till 39 s)
och startades om 06:38. Ledigt minne hade fallit under 1 GB också 2 och
4 december, under samma timmar.

Uppdateringen håller det delade driftlåset under hela körningen: ett `flock`
på en fil under `<prisunderlag>/.refresh-locks/`. Appen tar aldrig låset, för
då kunde en uppdatering som startar i samma ögonblick ge upp. Den läser bara
kärnans lista över hållna lås (`/proc/locks`, `refresh_activity`). Okänt
räknas som att ingen uppdatering körs, som förut. Så länge uppdateringen körs:

- **Uppvärmningarna väntar** (näringsuppvärmningen och valen som används),
  högst 3 timmar.
- **Extra planprocesser** (provare i receptprövningen och veckosökningen)
  räknar 6 GB som upptaget (`SMAKO_REFRESH_RESERVE_MB`). Varje plans egen
  process hålls inte tillbaka, för utan den körs planen i webbprocessen.

Personers planer körs som vanligt, med färre extra kärnor om minnet är
knappt. `SMAKO_REFRESH_AWARE=0` stänger av kontrollen.

### Prövat som inte hjälpte eller inte är exakt

Det här har prövats och lagts åt sidan, så att det inte prövas igen i onödan:

- **Hela planer i en tråd i stället för en process** (GIL-fri Python 3.14,
  2026-11-17). Tre planer samtidigt tog 105–113 s mot 87–93 s med processer.
  En tråd läser objekt som en annan tråd har skapat ungefär 1,8 gånger
  långsammare (se ovan).
- **Barn som inte skickar tillbaka sina cacher**: 22 s i receptprövningen
  men 34 s i sökningen (se "Flera kärnor och flera användare samtidigt").
- **Stoppregel på väggklocka med provare**: sparade bara 5 av 19 s. Nu räknas
  prissättningsarbete.
- **Uppvärmning med alla provare eller med en provare**: tog minnet och
  kärnorna från de första personerna (se "Bakgrundsarbete går sist").
- **Uppvärmning med lägsta prioritet**: prioritetsinversion (#113, ovan).
- **Minnesbudget med en gemensam största storlek för alla barn, eller med
  halva appens minne per barn**: gav planer utan provare (se ovan).
- **Värma upp produktupplösningen före gaffeln, och dela prövningen i
  skivor per provare** (gren `search-workers-groundwork`, 2026-11-18). Det
  var försök att ta bort den kalla starten i sökningens provare. De lades
  ner när varma planprocesser (#111) gav mer: 68 → 35 s per plan i stället
  för en del av provarnas tid.
- **Större cache för näringsgodkända rader ensamt** (4 096 → 65 536,
  #112). Cachen fylldes bara till cirka 7 000 rader, och de flesta
  anropen var första gången. Det sparade 0–1 s. Den större gränsen är kvar.
  Det som tog tid var att varje rad prövar alla sina varor.
- **Billigare men grövre undre prisgräns.** En gräns räknad på pris per
  kilo eller per förpackning är inte säker:
  - Erbjudanden gör priset icke-monotont i antal förpackningar ("4 för
    100 kr" med ordinarie 40 kr gör 4 förpackningar billigare än 3).
  - Verifieringens rangordning väljer inte alltid den billigaste varan i en
    butik.

  En grövre gräns beskär också färre veckor och ändrar sökvägen. Bara det
  exakta förtida stoppet är infört.
- **Prissättning på kolumner** och **underlag utanför Python-objekten**:
  inte byggt, se "Delat minne, GIL-fri Python och snabb inläsning".

Kvar att titta på: i näringsplaner går det mesta av tiden nu till
receptprövningen före veckosökningen. I en profilerad proteinplan var det
46 av 80 s, och veckosökningen 28 s. Det finns ingen mätning ännu av hur mycket varma planprocesser som
gafflades under uppvärmningen missar av de cacher uppvärmningen fyller
senare.

## Innehåll och data (steg 7, 2026-11-16)

- **Portionsvikt dold i provgränssnitten** (C1) tills recepten anger färdig
  vikt: en gräns som inget recept kan uppfylla gav bara "ingen plan". Sparade
  viktgränser skickas inte. API:t är oförändrat.
- **Butikens kategori i sökningen:** en vara vars kategori nämner det sökta
  ("Mejeri > Ost") rangordnas före varor som bara nämner det i namnet ("Ost &
  Broccoli soppa"). "ost" visar nu ostar först, även Hushållsost.
- **Olja hemma ger näring:** rapsolja i milliliter använder samma granskade
  väg som köpt olja: SLV-referensen per 100 g gånger DTU:s densitet 0,92 g/ml
  (`staples.volume_evidence`, `recipe_volume_nutrition.density_converted`).
  Andra oljor saknar granskad densitet och visar fortfarande ingen näring.
- **Glutenfri spaghetti (D6) är inget fel:** receptet ber om pasta, och
  glutenfri spaghetti är pasta. På frusen data kostar vanlig spaghetti 13,90 kr
  och glutenfri 16,50 kr för 400 g hos Willys; den glutenfria väljs bara när de
  valda butikerna saknar en billigare vanlig.

## Förpackningsvikt när avrunnen vikt saknas (ägarbeslut 2026-11-13)

Vill ett recept ha en vara avrunnen (`cooked_drained`, `preserved_drained`)
och produkten anger ingen avrunnen vikt, räknar planeraren med förpackningens
vikt och säger att vikten utan spad kan bli lägre. Det gäller överallt:
matplanen, inköpslistan, "Jag har handlat" och skafferiets valda varor.

- Deklarerad avrunnen vikt går först (`complete_recipes.declared_drained`):
  ägargodkänd förpackningsidentitet, granskningsregistret, faktabevis med
  `basis: drained`, eller källans egen brutto/avrunnet-vikt som normaliseringen
  lagrar som användbar mängd med `DERIVED` (City Gross "400/240 g", Lidl).
- Annars godtas förpackningsvikten bara för en fast förpackning i gram som
  ligger i vätska (`package_weight_drained`): ingrediensförteckningen nämner
  vatten, lake, olja, ättika eller vinäger, eller namn/hylla säger konserv,
  "naturell", "i vatten" o.d. Torkade, smaksatta varor och varor i sås godtas
  inte; torkade bönor väger mer kokta och vore fel åt andra hållet.
- Receptets identitets- och kravkontroller körs före regeln och ändras inte.
- Köpraden får `drained_weight_from_package`; gränssnitten visar notisen.
  `GET /api/personal/pantry-product?name=…` svarar med `drained_from_package`.
- Mätt mot den frysta Malmö-referensen: kikärtor, vita/svarta/kidneybönor,
  kapris och tonfisk får 8–22 nya godkända butiksrader var (Willys, Hemköp).

## Ätbar vikt för färska grönsaker (ägarbeslut 2026-12-12)

Butikerna säljer purjolök, salladslök, rödbeta, fänkål och mynta efter hel
vikt, medan recepten väger den rensade grönsaken. Planeraren räknar därför
förpackningens vikt gånger Matvaretabellens ätbara andel
(`backend/app/data/nutrition/fresh-produce-edible-20261212.json`: purjolök
83 %, salladslök 96 %, rödbeta 86 %, fänkål 93 %, mynta 85 %).

- Mängden är alltid uppskattad (`ESTIMATED`) och används bara när uppskattade
  mängder är tillåtna. Inköpslistan visar "ungefär … när du har rensat".
- Bara ett rent varunamn på en hylla för färsk frukt och grönt godtas
  (`intake_product_links.fresh_produce_usable`). Torkat, förkokt, fryst,
  blandningar och mynta i kruka faller bort.
- Plockade myntablad har kvar sin egen beräkning.
- Varor som bara har kilopris utan styckvikt får ingen påhittad vikt.
- Äpplen av en namngiven sort ("Äpple Granny Smith ca Klass 1") räknas på
  samma sätt, med 90 % ätbar andel (Matvaretabellen 06.758).

## Kryddblandning, crème fraiche, tofu, örtknippen och bröd (ägarbeslut 2026-12-13)

- **Garam masala** får innehålla lite salt och socker, som köpta blandningar
  ofta gör. Stärkelse eller vetemjöl gör den fortfarande till en annan vara
  (`PACKAGE_WEIGHT_IDENTITIES`).
- **Crème fraiche** säljs i ml men recepten väger den i gram. En ren crème
  fraiche räknas som 1 ml = 1 g, alltid uppskattat (`creme_fraiche_grams`).
  Inköpslistan visar "räknat som ungefär … g". Smaksatt crème fraiche faller
  bort.
- **Tofu Naturell** räknas som fast tofu. Silkesmjuk, rökt, friterad och
  marinerad tofu gör det inte (`_requirements_compatible`).
- **Örtknippen utan vikt** ("Koriander bunt klass 1 ICA", 19,95 kr,
  199,50 kr/kg) väger priset delat med butikens eget kilopris, här 100 g
  (`herb_bundle_grams`). Vikten är alltid uppskattad och högst 150 g. Krukor,
  blandade knippen och jämförpris per styck ger ingen vikt.
- **Limejuice och citronjuice** kan köpas som färsk lime eller citron som
  pressas hemma. Saften per gram hel frukt är Matvaretabellens ätbara andel
  gånger USDA:s saft per frukt delat med fruktens ätbara vikt och saftens
  densitet (`backend/app/data/nutrition/citrus-juice-yield-20261213.json`):
  lime 0,475 ml/g (74 %, 44 g saft ur 67 g), citron 0,425 ml/g (53 %, 48 g
  ur 58 g). Mängden är alltid uppskattad, och inköpslistan säger "pressa
  saften, ungefär … ml". Bara ett rent fruktnamn på frukthyllan godtas
  (`fresh_citrus_juice`); flaskad juice prövas som förut mot sin
  ingrediensförteckning. Lime ersätter aldrig citron eller tvärtom.
- **Bröd** i ett recept är vilket mjukt matbröd som helst från butikens egen
  brödhylla, oavsett namn ("Fiberfrisk", "Surdegsbröd Lantgoda"): hyllor för
  matbröd, ljust och mörkt bröd, surdegsbröd, butiksbakat bröd, rostbröd och
  baguetter (`soft_bread_shelf`). Ingrediensförteckningen ska vara ett vanligt
  bröd (`plain_bread_composition`): mjöl, vatten, jäst eller surdeg, salt,
  socker och sirap, rapsolja, samt frön, kärnor, flingor, kli, skållning,
  malt, enzymer och emulgeringsmedel. Mjölk, ägg, smör, ost, frukt, bär,
  kryddor, palm- och annat vegetabiliskt fett gör det till ett annat bröd.
  Fryst bröd, grädda hemma, glutenfritt, knäcke, tunnbröd, snabbmatsbröd,
  söta bröd, vörtbröd och kavring räknas inte. Ett bröd utan förteckning
  kräver som förut ett exakt brödnamn. Recept som vill ha rågbröd eller
  pitabröd behåller sina krav.

## Osaltade jordnötter och City Gross viktvaror (2026-12-13)

- **Jordnötter.** Recept med `pack:peanuts` vill ha rostade osaltade
  jordnötter. ICA:s och Willys "Jordnötter osaltade" skriver inte "rostade"
  men deklarerar bara jordnötter och olja ("JORDNÖTTER (96%), solrosolja,
  shea-/kokosolja"). Jordnötter säljs inte råa i olja, så oljan är
  rostningsfettet och varan godtas (`_oil_roasted_peanuts`). Salt, stärkelse,
  kryddor eller en vara utan förteckning godtas inte.
- **City Gross viktvaror.** City Gross säljer kött, fisk och ost som packas i
  butiken med en ungefärlig vikt ("CA900G") och kilopris. Produktsidan säger
  att butiken visar en uppskattad vikt och ett pris efter kilopriset och tar
  betalt för den verkliga vikten. Importen kastade vikten, så varorna saknade
  mängd och kunde inte planeras (fläskfärs, kycklingbröst, fläskfilé). Nu blir
  en sådan rad en förpackning med uppskattad vikt, som Willys
  `averageWeight` (`ProductNormalizer`). En viktvara utan angiven storlek
  förblir lös vikt. Ändringen märks först när City Gross samlas in och
  prisunderlaget byggs om.

## Färsk grön chili och benfri karré (ägarbeslut 2026-12-15)

- **Grön chili.** Bibliotekets gröna chili är jalapeño, granskad som fryst
  hackad vara. ICA och Coop säljer den bara färsk. "Grön jalapeño" och
  "Jalapeño Grön" på hyllan för färska varor godtas nu med förpackningens
  vikt gånger 92 % (Matvaretabellen 06.125, Jalapeño, rå), alltid
  uppskattat. Ett recept vars text väger upp chilin fryst behåller den
  frysta varan (`frozen_chili_recipe`).
- **Fläskkarré.** Karré som enligt namn eller förteckning är benfri och
  omarinerad är godkänd hos fler kedjor (owner-approved-products-20261130.json).
  Karré med ben eller saltlake ingår inte.
- **Nötkött är inte löst.** "Högrev" hos ICA och Coop säger inte att den är
  benfri, och varken butikens, Scans eller Dabas uppgifter gör det
  (kontrollerat 2026-12-15). Den godkänns först när det är belagt.
  Ett ägargodkännande gäller hela ingrediensen nötkött, även recept som
  kräver en annan styckdetalj, så högrev får inte läggas in där.
- **Ancho hos Willys** finns bara som hel torkad frukt. Recepten vill ha
  mald. Det är en lucka i sortimentet.

## Granskade varor i hela Axfood och vanliga hyllnamn (2026-12-30)

En artikel som granskats hos Willys, Hemköp eller City Gross gäller i alla tre
(`ARTICLE_FAMILIES`, ägarbeslut 2026-11-07 och 2026-11-20). Uppslaget av kandidater
(`intake_product_links.search_positions`) var till 2026-12-30 nycklat per kedja, så
Willys fick aldrig det som granskats hos Hemköp om inte hyllnamnet råkade säga
livsmedlet. Nu är uppslag och godkännande nycklade lika. Uppslaget godkänner inget:
namn, märke, förpackning och alla övriga spärrar prövas som förut.

Torr vetepasta godkänns också när hyllnamnet säger både form och "pasta" ("Fusilli
Pasta", "Pasta Penne Rigate", "Snabbmakaroner"). De nya namnen kräver torrhyllan, och
när butiken anger innehåll får det bara vara vete. Färsk, fryst, fylld och färdig
pasta samt pasta av ägg, bönor, linser eller majs är andra livsmedel. Formen avgör
fortfarande vad ett recept på spagetti får. "Rismjöl Glutenfritt" är rismjöl.

Uppmätt på två aktiva listor: Willys Åkersberga täcker 2 436 av 2 979 middagar mot
2 369 före, Willys Lund 2 415 mot 2 353 och Hemköp Karhögstorg 1 898 mot 1 859.

Fyra hyllnamn till samma dag (`PACKAGE_WEIGHT_IDENTITIES`), prövade mot varorna i
listorna för Österåker och Lund:

- "Majsmjöl Grovmalet" är polenta och majsgryn: samma streckkod (8000439101301) som
  ICA:s redan godkända "Majsmjöl Polenta Grovmalen". Finmalet räknas bara när namnet
  säger polenta.
- "Bamboo Shoot(s)" i vatten är bambuskott, och "Kronärtskocks- Hjärtan" är
  kronärtskockshjärtan. Willys anger avrunnen vikt för båda.
- Mörk balsamvinäger är balsamvinäger, även med "från Modena", "I.G.P." eller
  "Sigillo". Vit, rosé, crema och glaze är andra varor.
- Hel torkad ancho är inte receptens anchochili, som är granskad som mald krydda.

Därefter: Willys Åkersberga 2 517, Willys Lund 2 496, Hemköp Karhögstorg 1 959 och
ICA Maxi Gunnesbo 1 625 (1 609 före).

## Varor i de nya kommunerna (receptkontrollen 2026-12-30)

Kommunerna som kom i drift natten till 30 december har nästan bara Willys och City Gross
med fullt sortiment (Vallentuna, Upplands Väsby och Upplands-Bro en enda Willys). Den
dagliga receptkontrollen visade därför många fler stoppade recept där än i Lund och Malmö.
Tre orsaker:

1. **City Gross fick inte det som granskats hos Willys och Hemköp.** City Gross har samma
   artikelnummer och dessutom en streckkod, som granskningarna hos Willys och Hemköp
   saknar. Den skillnaden räknades som en annan vara, fast en artikel enligt ägarbeslutet
   2026-11-20 är samma vara i alla tre kedjorna. Nu godtas en City Gross-vara med samma
   artikel, samma namn, märke och förpackning. Har någon granskning av artikeln en annan
   streckkod än varan är det fortfarande en annan vara, och hos Willys och Hemköp, som inte
   anger streckkoder, betyder en streckkod fortfarande något annat.
2. **Samma livsmedel under ett annat märkes namn** (`PACKAGE_WEIGHT_IDENTITIES`, med samma
   spärrar som tidigare hyllnamn): paneer (Params "Paneer", ICA:s "Ost Paneer 8% Arla"),
   naturell tempeh, hela fänkålsfrön ("Fänkål Hel Påse", "Fänkålsfrö Hela"), Five Spice som
   femkryddor, kanderade apelsinskal ("Apelsinskal Kanderat", ICA:s "Apelsinskal Dr.
   Oetker"), lösviktsteet "Ceylon Te", vitt och rött matlagningsvin, Santa Marias malda
   "Chili Ancho" (City Gross namn på den granskade burken), rostade osaltade jordnötter
   ("Jordnötter Rostade", Willys "Jordnötter Osaltade", rostade i olja enligt ägarbeslutet
   2026-12-13) och P.A.N:s förkokta majsmjöl ("Majsmjöl Vitt Fint"). Majsmjölet och
   jordnötterna godtas bara när butikens förteckning säger förkokt respektive jordnötter
   utan salt. En svensk matbutik
   får inte sälja vin över 2,25 %, så allt matlagningsvin på hyllan är samma lätta vin som
   Zetas granskade. Rökt, marinerad och smaksatt tempeh, malen fänkål, färsk fänkål,
   suckat, rivet skal och saltat matlagningsvin är andra varor.
3. **Willys sortiment saknar vinäger, matlagningsvin, ättiksprit, mannagryn och
   lasagneplattor**, eftersom de inte ligger i någon varugrupp. Sökningarna som hämtar dem
   (se docs/PRICE-COLLECTION.md) gäller från nästa hela hämtning med ett relä som har
   ändringen. Det är den största enskilda orsaken: äppelcidervinäger ensam stoppar 373
   varianter i varje kommun med bara Willys.

Uppmätt på servern med betans prislistor (`scripts/ops/recipe_supply_health.py`, samma
dag, före och efter): stoppade varianter av 9 119 i de tolv kommuner som kontrollerades
sjönk från 11 917 till 10 933, och ingen ny ingrediens stoppades. Mest i kommunerna med
City Gross: Växjö 669 → 393, Värmdö 701 → 538, Västerås 768 → 618, Uppsala 332 → 245,
Malmö 248 → 190. I kommunerna med bara Willys blir det mindre förrän Willys vinäger och
matlagningsvin är hämtade (punkt 3).

Kvar efter detta, utan en ny regel eller ny granskning: anchochili hos Willys (bara hel
torkad), klibbigt rismjöl, tapiokapärlor, kefir och gelatinblad
(säljs i gram respektive styck, recepten vill ha ml respektive gram), nötkött till gryta
(se 2026-12-15), råa vannameiräkor hos Willys, och varor som butikerna inte säljer.

## Blockerade ingredienser i de egna recepten (ägarens beställning 2027-01-01)

Genomgången, källorna och det som inte är löst står i
[granskningen](reviews/blocked-ingredients-20270101/README.md). Det som är nytt i planeringen:

- **Vikt per deciliter** (`volume_mass_usable`, `volume-mass-20270101.json`): kokosolja som
  säljs i ml räknas i gram och filmjölk som säljs i gram räknas i ml, med livsmedlets egen
  vikt i Matvaretabellen. Alltid uppskattat. Kokosfett och smaksatt fil är andra varor.
  Inköpslistan visar "räknat som ungefär …".
- **Ätbar vikt** gäller också vattenmelon (46 %) och matbanan (65 %). Butikerna kallar den
  kokbanan. Mogenheten syns i butiken, inte i prislistan, så grön matbanan är samma vara.
  "Manchamanteles" väger frukten med skal ("kokbanan med skal"), så skalet räknas bara bort
  för rader som heter matbanan (`_EDIBLE_ONLY_FOR`; planeraren skickar med radens namn).
- **Ungefärlig vikt** godtas för musslor och grislever (`APPROXIMATE_PACKAGES`), bara när
  personen tillåter uppskattade mängder.
- **Torra baljväxter utan förteckning** godtas bara från 450 g (`DRY_PULSES`).
- **Vetetortillas utan förteckning** godtas bara för Santa Marias och Garants "Tortilla
  Original". Det säger inget om allergener: ett val av allergi kräver förteckningen som förut.
- **Åtta rätter har nya versioner** som själva kokar ägg, mungbönor och linser, brygger kaffe
  eller använder en hel apelsin.
- **Sju rätter använder en ersättare** för något som inte säljs (ägarens svar samma dag):
  zucchini, potatismjöl, rostat kikärtsmjöl, grönkål, hel varmrökt makrill och korv utan
  skinn. Namn och steg säger vad som används. Det är nya receptversioner, aldrig alias, se
  [granskningen](reviews/unsold-substitutes-20270101/README.md). Hel varmrökt makrill vägs med
  skinn och ben, så dess näring räknas inte (`gross_inedible_mass`).

## Ordinarie pris från ICA-butikers kampanjer (ägarbeslut 2026-12-17)

De flesta ICA-butiker finns i Smako bara genom sina kampanjer. Kampanjen visar
ofta butikens eget ordinarie pris (`stores.regularPrice`). Det sparas nu som
ordinarie pris för samma butik och finns kvar när kampanjen är slut.

- Bara en exakt streckkod i fast förpackning, utan pant, variantval eller
  köpvillkor, från en godkänd hämtning. Aldrig till en annan butik.
- Det senaste priset gäller och ersätts av ett nyare. Det används i högst 60
  dagar, frukt och grönt i 14. Handlingslistan säger ”Ordinarie pris, sett 13/12”.
- Butiken räknas fortfarande som kampanjbutik: den har inte fullt sortiment.
  En butik vars hela sortiment hämtas får inget härifrån.
- Kontroll 2026-12-17 mot de två ICA-butiker vars hyllpriser hämtas: priser
  från avslutade kampanjer stämde exakt för 82 %, inom 2 % för 90 %. Nästan
  alla stora avvikelser var färsk frukt och grönt, därav den kortare gränsen.
- Lidls överstrukna priser är inte kontrollerade och används inte.

Kod: `backend/app/providers/ica_ordinary_prices.py`, `is_remembered_price`.
Appen och schemaläggaren måste bytas tillsammans, appen först.

### Samma sak för Hemköp (ägarbeslut 2026-12-29)

De flesta Hemköpsbutiker saknar nätbutik (91 av 132 i de 55 kommunerna) och
finns bara genom sina kampanjer. Kampanjsidan visar butikens eget ordinarie
pris (`priceNoUnit`). Det sparas och visas som butikens pris när kampanjen är
slut, med ”Ordinarie pris, sett 29/12”.

- Priset har ingen sista dag. Det ersätts bara av en faktisk källa: ett nyare
  pris från samma butik, eller butikens eget sortiment om det börjar hämtas.
  Aldrig av en annan butiks pris eller ett ungefärligt pris.
- Kampanjens namn räcker inte: ”Läsk” är en grupp och ”Avokado” kan vara fryst
  och tärnad. Vad varan är tas ur Hemköps hämtade sortiment, på exakt
  artikelnummer. En artikel som inte finns där används inte förrän den gör det.
- En gruppkampanj ger bara priset på den artikel som visas, inte på de andra.
- Bara fast förpackning med exakt mängd, pris per styck, från en godkänd
  hämtning, och bara när kampanjpriset inte är högre än det ordinarie.
- Butiken räknas fortfarande som kampanjbutik.
- Kontroll 2026-12-29 mot de 40 butiker vars sortiment hämtas: samma artikel
  hade exakt samma hyllpris i 98 % av 1 815 fall. Avvikelserna fanns nästan
  bara i två butiker (4550 och 4511), där nätbutiken har andra priser än butiken.

Priserna ligger i tabellen `shown_ordinary_prices` i kommunens egen
erbjudandedatabas. Den kopieras från hämtning till hämtning, så städningen av
gamla kampanjer (14 dagar) tar dem inte. Varje hämtning fyller också på från de
kampanjer som finns kvar. Kod: `grocery_data/app/services/hemkop_shown_prices.py`,
`backend/app/providers/hemkop_ordinary_prices.py`.

Prov 2026-12-29: hemleveransen från Hemköp Bålsta (4003) visas för alla fyra
butikerna i Solna, men är inte deras priser. Hela sortimentet (11 518 varor)
lästes en gång och jämfördes med butikernas egna visade ordinarie priser:

| Butik i Solna | Samma pris som Bålsta | Mer än 10 % fel |
|---|---|---|
| Solna Centrum (4138) | 40 % | 2 % |
| Huvudsta (4607) | 17 % | 29 % |
| Ulriksdal (4647) | 16 % | 39 % |
| Frösunda (4655) | 14 % | 34 % |

Bålstas sortiment används därför inte som grundpris för någon av dem. Solna
Centrum har samma pris som Hemköp Sundbyberg (4168) på 47 av 48 varor.

### Solna Centrum lånar Sundbybergs priser (ägarbeslut 2026-12-30)

Hemköp Solna Centrum (4138) har Hemköp Sundbybergs (4168) ordinarie priser som
ungefärligt grundpris. Beslutet gäller bara de två butikerna. Ett annat par
behöver en egen mätning och ett eget beslut. De andra tre i Solna har fortsatt
bara sina kampanjer och de ordinarie priser som kampanjerna har visat.

- Butikens egna priser går före: en artikel med ett eget visat ordinarie pris
  lånas inte, och inte heller en vars egen kampanj är lika dyr eller dyrare än
  det lånade priset. Sundbybergs kampanjer och medlemspriser följer aldrig med.
- Raden säger vems priset är (`SourceProvenance.approximate_from`). I
  inköpslistan står ”ca” före priset och summan, med en förklaring under listan.
  Butikslistan säger ”ungefärliga priser” och kartan vilken butik de kommer från.
- Artikelns identitet, innehåll och granskningar är oförändrade, eftersom det är
  samma vara i samma kedja. Bara priset är ungefärligt.
- Solnas prislista byggs om när Sundbyberg får ett nytt sortiment. Går det inte
  att läsa saknar bara den här butiken grundpriser, och resten byggs som vanligt.
- Får butiken ett eget sortiment upphör lånet av sig självt.

Prov 2026-12-30 med serverns riktiga data, utan publicering: 7 443 lånade priser
bredvid butikens 49 kampanjvaror. Butiken räcker ensam till 1 906 av 2 979
middagar. Hemköp Karhögstorg i Lund räcker med samma regler till 1 898.

Kod: `grocery_data/app/domain/hemkop_nearby_base.py` (paret),
`backend/app/providers/hemkop_nearby_base.py`.

## Egna recept och recept från länk (ägarbeslut 2026-12-05)

En person som själv lägger in ett recept, skrivet eller från en länk
(`docs/recipes/LINK-IMPORT.md`), har valt rätten. Smako tar med den.

- **Valen gäller biblioteket.** Ett eget recept saknar författat `design`.
  Matkök, middagsnivå, antal ingredienser, tid och fiskval
  (`matches_meal`) prövas därför bara för Smakos egna recept; `clean_recipe`
  och `_check_final` hoppar över dem för egna recept. Kost, allergier och
  Ät inte kontrolleras som vanligt på ingredienserna och varorna. Varje eget
  recept räknas som en egen rätt i upprepningsgränsen.
- **Synligt.** Planens kort visar länken, tiden som receptsidan själv anger
  (`RecipeSource.total_minutes`, från `totalTime`) och att egna recept inte
  jämförs med valen av tid, matkök och antal ingredienser.
- **Okänt pris (ägarbeslut 2026-12-06).** Ett recept från en länk planeras
  även när en rad saknar mängd (`Recipe.unpriced`) eller ingen butik säljer
  livsmedlet (`DATA_BLOCKED` i `clean_recipe`/`basket`). Raderna står i
  `checks.unpriced_ingredients`, på planens kort och sist i inköpslistan med
  okänt pris; totalen räknas utan dem. Andra konflikter (kost, allergi, Ät
  inte) stoppar som förut, och recept utan länk är oförändrade.
- **Omräkning till gram för länkade recept.** En mängd i dl, msk, tsk, krm
  eller styck får räknas om till de gram Smakos recept räknar med en granskad
  vikt per livsmedel (`data/link_import/amount-conversions-20261216.json`,
  Matvaretabellens och USDA:s publicerade hushållsmått; `ägg` med Smakos
  standardvikt för medelstora ägg). Raden får status `converted`, personen
  ser den omräknade mängden med en notis och kan ändra den. Gäller bara
  utkast från länk; Smakos egna recept och näringsberäkningen ändras inte.
- **Granskade namn.** Receptsidornas namn som betyder samma livsmedel som ett
  av Smakos namn (`data/link_import/name-aliases.json`, till exempel torkad
  timjan → timjan, vispgrädde → grädde, olja → rapsolja som förslag) föreslås
  i dialogen med en notis. Bara samma livsmedel i samma form; inga
  ersättningar (torkad basilika är inte färsk basilika).
- **Personen väljer varan.** För en rad i sitt eget recept kan personen välja
  varan i butikernas sortiment (”Välj vara”, samma sökning som inköpslistan).
  Raden får `RecipeIngredient.product_keys` (en vara exakt, flera som
  antingen–eller) och `product_label`; planeraren köper dem som ett exakt val
  på inköpslistan (`resolve_choices`). Den valda identiteten är matchningen;
  allergier, kost och Ät inte läses fortfarande från varornas egna uppgifter.
  Fältet sätts aldrig i Smakos gemensamma bibliotek. Okända namn kopplas
  aldrig automatiskt till varor med liknande namn.
- **Förpackningar och portioner.** ”1 burk”, ”1 påse” eller ”1 kruka” betyder
  en förpackning av den vara personen väljer; mängden blir förpackningens
  innehåll gånger antalet. En tärning, bit eller skiva är inte en förpackning.
  ”4 port ris” och pasta räknas med Matvaretabellens okokta portionsvikt.
- **Systembolaget.** Vin och sprit säljs inte i matbutikerna. Sådana rader
  köps inte; dialogen säger att de köps på Systembolaget. Matlagningsvin,
  vinäger och alkoholfritt är matvaror.
- **Granskad katalog för vanliga namn.** De vanligaste namnen i länkade recept
  som Smakos recept inte har (kalvfond, kyckling-, svamp- och fiskfond,
  cocktailtomater, torkad basilika, citron, lime, röd chili, farinsocker,
  isbergssallad, sockerärtor, tacokryddmix, vitvinsvinäger och
  matlagningsyoghurt) är bundna till granskade varor i
  `data/ingredients/owner-approved-products-20261205.json`, samma mekanism som
  ägarens godkända varor 2026-11-30. Den 5 december lades 25 namn till från
  ett större urval (249 recept från sju sajter): bland annat dijonsenap,
  majonnäs, gräddfil, grekisk yoghurt, bacon, torskfilé, fläskfilé, oxfilé,
  sesamolja, sambal oelek, ketchup, risnudlar och färska kantareller. Bara
  naturell vara av samma slag; smaksatt, lätt, vegansk, fryst eller annan
  form ingår inte, och en vara vars enhet skiljer sig stoppas av planeraren.
  Två omgångar till 2026-12-05/06 (26 och 33 namn) se
  `docs/recipes/LINK-IMPORT.md`. Ett godkännande utan GTIN kan nu också ange
  märke (tomt för omärkt frukt och grönt) och förpackning: samma kedja säljer
  färsk ”Timjan” i ask och torkad ”Timjan” i burk. Godkännanden för namn som
  Smakos bibliotek redan har (vitpeppar, kryddpeppar, senapsfrön,
  cashewnötter, hel kyckling, banan, päron, rucola, kålrot med flera) gäller
  också bibliotekets recept, som då får fler godkända varor.
- **Ägarbeslut 2026-12-05 om radtolkning.** ”En nypa” har ingen vikt; raden
  räknas som efter smak (baslivsmedel hemma, annars en rad att fylla i).
  Ägarbeslut 2026-12-06: salt (också havssalt, flingsalt, grovt salt, och
  ”salt och peppar”) räknas alltid som något personen har hemma, vilken mängd
  receptet än anger; raden säger mängden i receptet. Smaksatt salt (örtsalt,
  vitlökssalt) är en annan vara. Samma dag: köttfärs är nötfärs, och när en
  rad erbjuder flera kända varor (”nöt- eller blandfärs”) får personen välja
  i dialogen innan receptet sparas (`IngredientLine.choices`); färska
  körsbärstomater omfattar cocktail-, vinbärs- och babyplommontomater
  (”1 burk” är konserverade); oxfond är butikernas ”Oxfond med rödvin”;
  rivet skal av citron, lime eller apelsin köps som hela frukter, en mängd
  skal räknat lågt (citron 2 tsk, lime 1 tsk, apelsin 1 msk per frukt). En
  färg eller form efter komma (”matlagningsvin, rött”, ”sill, inlagd”) hör
  till namnet bara när det namnet är granskat; annars blir den en notis.
  Sjätte omgången (2026-12-06): en kvist är ett förpackningsord också ihopskriven
  (”timjankvistar”) och betyder färsk ört; ”Eko” före namnet är en notis, eftersom
  andelen ekologiskt följer personens val; saker som inte är mat (grillspett,
  rökflis) köps inte. Ihopskrivna ord delas bara kring en känd vara, och
  radens namn är varan som köps när orden före den bara säger hur den skärs
  eller hur stor den är (”strimlad basilika” → basilika); fryst, färsk, malen,
  riven, krossade och skalade står kvar. En rad som nämner ett slags vara (”färska örter”,
  ”blandad svamp”, ”vitt bröd”) frågar vilken, med receptets egna exempel eller
  varor butikerna säljer; Tabascos gröna och chipotlesås frågar Original eller
  Habanero.
  Ålder på ost (”22 mån”) är en notis. Coops receptsidor går inte att läsa
  (ingredienserna hämtas med skript) och länken ger ett meddelande om det.
- **Två livsmedel i ett eget recept köps var för sig när det är billigare**
  (ägarbeslut 2026-12-16, `_cheaper_apart`). "Ost" och "parmesan" har bara
  parmesan gemensamt, och en gemensam rad köpte därför parmesan till båda.
  Jämförelsen görs i butiken där det gemensamma köpet är billigast. Räcker en
  förpackning till båda och kostar mindre köps den en gång som förut. Gäller
  bara rader med olika namn i egna recept, inte Smakos bibliotek.
- **Äggula och äggvita i egna recept.** `egg_preparation.component` delar
  hela ägg för äggula eller äggvita i gram också i en persons eget recept
  (skrivet eller från länk), med samma granskade uppskattning som Smakos
  recept. Anpassade recept (`preparation`) gör det inte, och en mängd i styck
  räknas inte om.
- **Buljong per sort.** Normaliseringen behåller kyckling-, höns-, grönsaks-,
  kött-, ox-, kalv-, fisk- och svampbuljong som egna namn (”chicken stock”
  blir kycklingbuljong); bara ”buljong” utan sort är det gamla breda namnet,
  som Smakos bibliotek och måltidspaket använder. Varje sort har granskade
  tärningar och buljong i förpackning angiven i ml färdig buljong. Fond i
  flaska (koncentrat), buljong i gram, smaksättning och soppa ingår inte.
- **Rader utan mängd, valfria rader och rubriker.** Rader som bara nämner
  baslivsmedel ur ”Har du hemma?” (salt, peppar, olja med flera, även
  tillsammans: ”salt, peppar och olivolja”) får status `pantry`: de köps inte
  och dialogen säger att de räknas som något personen har hemma. En annan
  vara utan mängd blir en rad där personen fyller i mängden. ”ev.”, ”gärna”,
  ”valfritt”, ”till servering” och ”efter smak” markerar raden som valfri;
  valfria rader utan mängd listas i dialogen men läggs inte till. Rubriker
  (”Sås:”, ”Till servering”, en rad som upprepar receptets namn) är inte
  ingredienser.
- **En förpackning när receptet bara anger förpackningen.** ”1 burk
  krossade tomater” fylls i med den vanligaste förpackningsstorleken av den
  varan i personens område (postnumret skickas med), ”1 kruka basilika”
  eller ”1 knippe dill” med den minsta, så att varan köps en gång
  (`generic_items.one_package`, `recipe_link_import.fill_packs`). Bara
  förpackade varor; raden säger vilken storlek som räknats och personen kan
  ändra den eller välja exakt vara.
- **Formen följer med.** Ett skrivet ord om form ger aldrig en annan form:
  färsk timjan, rosmarin och oregano blir inte Smakos torkade, och passerade,
  soltorkade, rökta, inlagda eller torkade varor blir inte den färska
  varan.
- **Formen i normaliseringen (alla namn).** `canonicalize_ingredient_name`
  nådde tidigare ett enkelt namn genom vilket ord som helst i namnet:
  ”passerade tomater” och ”soltorkade tomater” blev färsk ”tomat”, ”gravad
  lax” rå ”lax”, varan ”Kyckling Grillad” rå ”kyckling”, ”Rostad Lök” gul
  lök, och ”torsk”, ”sej” och ”kolja” blev ”fisk”. Nu stoppar ett formord
  (passerad, soltorkad, torkad, rostad, rökt, gravad, inlagd, marinerad,
  grillad, stekt, friterad, panerad, konserverad, picklad, syltad) den
  vägen, utom när aliaset självt nämner formen (”linser på burk”) eller
  Smakos egen vara är torkad (”torkade kikärtor”). ”torsk” betyder
  torskfilé (granskade varor), ”sej” och ”kolja” behåller sina namn, ”gröna
  bönor” är haricots verts och ”hela tomater”/”tomater på burk” är inte
  färsk tomat. Smakos bibliotek och måltidspaket påverkas inte: deras
  ingredienser har eget `canonical_name` och form. Det som ändras är fritext
  (egna recept, länkar, inköpslistans rader) och varunamn i prisindexet;
  369 av 89 458 varor i den frysta referensen räknas inte längre som den
  enkla varan (`backend/tests/test_ingredient_forms.py`). Rimmad, lättsaltad
  och halstrad räknas också som former; ”saltat” gör det inte (saltat smör är
  vanligt smör). Kost, allergier och Ät inte läser i stället
  `diet_ingredient_names`, som ger både den nya formen och det enkla namnet
  (grillad kyckling är fortfarande kyckling för den som äter vegetariskt,
  torsk och sej fortfarande fisk). Den är medvetet bredare och används aldrig
  för att välja varor. Torskfilé, sej och kolja är råa insatser som ”fisk”,
  så rimmad eller panerad fisk ger aldrig näringsvärden för rå fisk.
- **Granskningsverktyg och kö av val.** `scripts/review_linked_names.py`
  samlar kandidatvaror för ett namn ur den frysta referensen i ett blad som en
  person läser; bara rader markerade ”ja”, med enhet och motivering, blir
  godkännanden. `scripts/linked_pick_queue.py` läser sparade planer skrivskyddat
  och räknar hur många olika personer som valt samma varor för samma namn
  (minst två, standard tre); inget godkänns automatiskt och inga planer eller
  personer namnges.

## Statisk prioritet i den kompletta menysökningen

Den befintliga kompletta V2-sökningen räknar singletonprioriteten en gång
per måltidsplats och anrop. Värdet beror på fast kvalificerat prisunderlag
och fasta preferenser. Återanvändning vid ankarnas sortering behåller
ordning, dagsspecifika värden och alla kandidater; den frigör tid för fler
fullständiga checkouter inom oförändrad deadline. Tolv sekunders
slutreserv, audit och sparning består. Detta ger inget globalt optimumbevis.
Se [fyravarugranskningen](reviews/recipe-four-staples-20261027.md).

## Ordinarie viktpris när en äldre rabattgräns saknar enhet

En äldre katalograd kan ha ett separat ordinarie kilopris och ett kg-erbjudande
vars rabattgräns saknar verifierad enhet. I uppskattat läge får `user_pricing`
använda det ordinarie priset genom befintlig prisresolver, när försäljningsform,
kilopris och mängdunderlag är belagda. `PurchaseQuantityResolver` beräknar
sedan faktisk inköpsmängd och avrundar hela variabla paket. Erbjudandet finns
kvar som källmetadata men tillämpas inte. Varken erbjudandets identifierare
eller förpackningsvikten skapar nya `PurchaseTerms` eller en rabattgränsenhet.
Den befintliga vägen för uttryckligen belagda paketgränser behåller sina rabatter.
Exakt läge, separata inköpsgränser och identitets-/näringsvillkor består.
Se [kontrollpunkten](reviews/recipe-weight-coverage-20261027.md).

## Konkret mängd- och sökkomplettering 2026-10-27

`official_product_facts` använder samma produkt-/butiks-/snapshotbundna
leverantörsbevis för deklarerad gramvikt i en styckförpackning och deklarerad
volym i en gramförpackning. Förpackningens inköpsidentitet behålls, medan
`project_usable_quantity` bara projicerar den uttryckligen begärda användbara
enheten. Näringsomräkning kräver förpackningens belagda mass-/volympar och
oförändrade konfliktspärrar. Ett gramvärde ensamt innebär aldrig en densitet.
Den här vägen används för exakt 12-blads/20-g gelatin och ett källbelagt
1000-g/1000-ml kefirpaket. Nya bevis ingår i befintlig metod-/faktaversion;
inga priser eller observeringstider byts i den frysta jämförelsen.

Den kompletta menysökningen återstartar de prisordnade enstaka receptbytena
när en bättre gemensam korg hittas. Ett tidigare olönsamt byte kan bli
lönsamt efter ett annat byte genom delade förpackningar. Den ordinarie
strömmen av fulla menyförslag fortsätter parallellt i samma seriella sökning.
Det är en ändrad förslagsordning; deadline, slut-audit, sparning och alla
hårda användarvillkor gäller fortfarande. Ingen global optimalitet påstås.

**Den tidigare spärren är löst för versionerad äggseparering enligt ovan.**
Enbart en ny mängdfaktor i `resolve` räcker inte: före äggstödet bokförde
`personal_store` samma mängdenhet för inköp, reservation och förbrukning. Gula och vita från samma
ägg behöver en gemensam inköpsgrupp och separata uppmätta utfall, även vid
delvis förbrukning, omplanering och återstående skafferi. Receptens
insatsnäring och aktiva/vänt-/totaltider måste följa den granskade versionen.
Fler beredningsmetoder ska utöka dessa befintliga vägar och deras förberedda
beroenden, inte lägga till en fristående berednings- eller prisdatabas.
Se [källgranskningen och acceptansfallen](reviews/recipe-coverage-full-20261027/preparation-review.md).

## Tillägg 2026-10-27: full recepttäckning före mer generell optimering

Ägarens mål är att alla 2 200 importerade varianter blir användbara.
Nästa uppdrag är [COVERAGE-FOLLOWUP](CODEX-SOL-NEXT-20261027-COVERAGE-FOLLOWUP.md).
Den gemensamt förberedda produkt-/faktanivån ska därför kompletteras;
fler recept eller mer cache löser inte en saknad ingredienskoppling.

Separera bevis för **produktidentitet och kulinarisk form**, **köpbar
mängd**, **pris i rätt butik** och **personliga egenskapskrav**. Återanvänd
befintliga produktfakta, register, `PersonalPlanner.resolve` och checkout.
En importerad `definition_only` beskriver ett behov, inte en fungerande
produktrelation. Nuvarande `intake_product_links.declared_definition`
kräver både en särskild tillverkardeklaration och exakt mängd. Det är en
gräns i den nuvarande vägen, inte ett permanent krav att varje vanlig
grönsak måste ha just denna maskinella deklaration från tillverkaren.

Godkänd källinformation får efter granskning bindas till rätt produkt och
användas i samma register: exakt identifierad butik-/tillverkarprodukt,
belagd form och sammansättning där den behövs samt korrekt mängdunderlag.
Fuzzy namnträffar räcker inte. Full ingrediensdeklaration krävs när den
behövs för exempelvis en sammansatt produkts renhet; den ska inte krävas
slentrianmässigt för att identifiera en entydigt belagd hel färsk råvara.
Kräv inte att källan redan publicerar Smakos interna klassificeringsfält.

**Skilj också osäker mängd från osäker identitet.** Utveckla vid behov den
befintliga uppskattningsvägen för källbelagda inköpsvikter/ätliga utbyten,
med explicit `estimated`-val. Spara källa, metodversion, råvaruform och
tillämpningsvillkor; kontrollera beräknad inköpsmängd, förpackningsavrundning,
kostnad och förbrukad näringsmängd separat. Generella utbyten är uppskattningar,
inte nya deklarerade fakta om en enskild förpackning. Krukvikt, skal/ben,
avrunnen vara och tillagad vikt är inte utbytbara. Saknat underlag för en
sådan beräkning förblir ett hinder. Ingen uppskattning får kringgå okänd
identitet, allergenrisk, ekologiskt bevis eller ändra användarens mängdpolicy.

Förtydligande efter PR #19: samtliga mängdprojektioner ska följa samma
befintliga mängdkonfliktspolicy, inklusive den nya vägen för granskade
utbyten. Bara kända rena näringskonflikter får undantas från mängdspärren;
ett prefix som `nutrition.` får inte i sig godkänna en okänd mängdkonflikt.
Kontrollen ska ske innan en mängdberäkning accepteras och bevaras genom
efterföljande produktkvalificering. En godkänd mängd gör inte omstridd
näring användbar för ett personligt näringskrav.

Förbered och återanvänd dessa relationer per exakt beroendeversion och
butiksscope. En prisuppdatering ska kunna återanvända oförändrade faktabevis;
en ändrad produkt/form/deklaration ska invalidera berörda relationer.
Bevara originalrecepten och alla aktuella hårda krav. Nya faktaversioner
får inte tyst skrivas in i gamla mätningar eller sparade planer.

Redovisa separat import, individuellt lösta ingredienser och fullständigt
verifierade receptkorgar, med fast nämnare och referensscope. Täckning i
en region/ett mängdläge bevisar inte stöd för alla butiks-/personval.
Hela bibliotekets ökande användbara pool ska senare ingå i tidsproven;
tidigare 55,12 s med en mindre kvalificerad pool är ingen ny tidsutfästelse.

## Tillägg 2026-10-26: hel meny före bred prefixprissättning

För genererade aktuella V2-urval med fler än 64 alternativ i någon slot
föreslår befintlig MenuOptimizer kompletta menyer före gemensam checkout.
Detta väljer algoritm, begränsar inte biblioteket. Alla hårda acceptans-
och produkt-/pris-/närings-/ekoregler samt slutlig aktuell audit/save består.
Kvalificeringens privata singletonpriser och paketidentiteter prioriterar
förslag; de är inga giltighetsintyg eller undre gränser för hela veckan.
Prioriterade och ursprungliga ankare varvas och redan giltiga hela korgar
förbättras inom kvarvarande tid. Oprövade alternativ redovisas som uppskjutna,
inte globalt omöjliga eller dyrare. Resultatet saknar globalt optimumbevis.

Förbättringscheckouter får en nästlad kooperativ deadline som reserverar
tolv sekunder av samma absoluta begäransbudget för aktuell slutkontroll,
lagring och svar. Ett avbrutet förbättringsförsök får inte kasta en tidigare
giltig kandidat eller förlänga den yttre deadlinen. Fulla resultat begränsas
till bästa och pågående utvärdering; högst 4 096 kompakta menyidentiteter
används för att undvika identiska utvärderingar. Privat allokering/lås
behåller ordning. Varje nytt anrop/ägare får egen sökstatus.

I den ordinarie slot-beamen reserveras överlämnade förstamåltidsresultat
tills de konsumeras i samma ordning. Reserverade resultat och fortsatt cache
delar fortfarande totalt 256 poster. Detta ändrar arbete, inte ranking,
tie-break, kandidatgiltighet eller finalkontroller. Äldre återställda UI-val
utan intentmetadata förblir utan metadata tills användaren väljer nytt intent.

[Mätningen](reviews/broad-week-search-20261026.md) visar oförändrat A med
53,37 s API/save/GET och 55,12 s verklig browser, 297,18 kr; B2 behåller exakt
731,20-kronorskorgen. Det är singelprov med förberett underlag, inte p95,
samtidighet, verklig veckouppdatering eller hela valkatalogens kvalificering.
Legacy är fortfarande standard och den nya vägen opt-in.

## Tillägg 2026-10-26: uttryckliga val och känd standardvariation

För nya opt-in-anrop med `smako-current-library-v2` och
`variation_intent.version=explicit-over-default-v2` sparas varje variationsfälts
ursprung: `default`, `explicit` eller `unknown`. UI skickar inte förifyllda
standarder som skenbart uttryckliga begränsningar. Råa tidigare värden och
ursprung bevaras vid återläsning. Utan metadata gäller tidigare tolkning;
legacy/V1 och gamla sparade revisioner omtolkas inte. UI kräver ett nytt val
för att ersätta en äldre okänd standardtolkning. En uttrycklig hård gräns
behålls tills användaren ändrar själva gränsen.
Sparat nytt intent får heller inte tappas när en miljö återgår till legacy:
ägd GET fortsätter fungera, men ny beräkning med de reglerna avvisas om
sökpolicyn inte stöder dem. En redan committad identisk ändring kan återläsas.

Tre klassificeringar förblir separata: måltidsfördelningen använder en enda
kost-/proteinkategori per recept, den kulinariska huvudråvarugränsen använder
profilens enda `primary_protein`, och veckans huvudproteingräns räknar alla
författade substantiella proteinkällor, även båda delarna av en blandrätt.
Varianter delar samtidigt grundrättens `base_id`; ingen av dessa regler
ersätter basupprepningskontrollen.

Innan menyförsök beräknas en konservativ kapacitet ur de faktiskt
kvalificerade aktuella recepten: per vald kategori grupperas distinkta
baser efter den kulinariska primärklass som samma acceptanspredikat använder.
Summan av `min(tak, antal baser)` är en övre kapacitetsgräns. Okänd klass
ger inget omöjlighetsbevis. Om en uttrycklig måltidsfördelning kräver mer än
denna kapacitet får en **känd ärvd** huvudråvarustandard höjas endast till
minsta tillräckliga tak. Övriga variationsregler och samtliga egna hårda
val består. En explicit eller okänd gräns anpassas inte automatiskt.
Två motstridiga hårda val ger ett konkret konfliktbesked inom denna
kvalificerade pool, inte ett globalt bevis om alla tänkbara livsmedel.

Rå begäran, ursprung och normaliserade värden sparas med planen; faktisk
effektiv policy och motiverad standardanpassning sparas i planens checks
och visas för användaren. Original-B behålls som negativt underlag. B2
behåller dess 52 butiks-ID:n och övriga val men markerar bara den tidigare
huvudråvarustandarden som känd standard. Det är ett nytt acceptansfall.

**Ägarbeslut 2026-11-14: tidsgränsen räknas från att motorn börjar.** Tiden i
planerarens kö (admission) räknas inte in i planerarens 60 s. När en begäran
väntar på en ledig plats pausas dess timers (`pause_engine_clock`), och när den
släpps in flyttas alla omslutande deadlines och asyncio-timers fram med kötiden
(`start_engine_clock`). Arbetet efter insläppet, inklusive checkout, audit och
sparning, har fortfarande sina 60 s. Jobbstatus visar `engine.elapsed_seconds`
och `engine.limit_seconds` efter insläppet. Klientens klocka från knapptrycket
visas separat och ändras inte. Mätningar av latens ska därför redovisa kötid och
motortid var för sig.

Samma serverdeadline (räknad från insläppet enligt ovan) följer nya och
personliga ändringsanrop genom async-jobb, tråd, inre loopar och transaktion. Timeout före commit rullar
tillbaka revision, reservationer och mutationskvitto. En full revision som
redan committat kan identifieras i timeoutstatus och återläsas genom ägd GET
eller identiskt återförsök utan dubbel revision. Ett sent färdigt resultat
räknas inte som levererat inom 60 s. Kompletterande samma-meny-jämförelser
och produktkontrafaktiska förklaringar är inte obligatoriska före den
aktuella V2-vinnarens checkout/audit/save; inga oprövade prisomdömen visas.

Beslutad riktning 2026-10-25 efter PR #12, main `d27e0cf`. Utgår från
[produktmålet](PRODUCT-GOAL.md). Implementation och mätning återstår;
`legacy` är fortsatt standard och V1:s befintliga beteende ändras inte av
detta dokument. Nästa etapp finns i
[Sols aktuella uppdrag](CODEX-SOL-NEXT-20261027-COVERAGE-FOLLOWUP.md).

## Varför riktningen ändras

[Senaste rapporten](reviews/personal-choice-latency-20261025.md) visar att
V1:s första A-median går 200,72 → 187,50 s, matkök B 138,69 → 128,74 s och
protein C 66,87 → 62,79 s. D når femminutersgränsen. E får `SEARCH_BLOCKED`,
två av 66 recept kvalificeras; ingen färdig lista. Legacy-kontrollen av A
tar 76,86 s. Detta är olika sökpolicyer, inte en generell produktlatens.
Veckouppdateringens verkliga latens är omätt. De nio nya riktade proven har
även omkörts oberoende på PR #12:s main och passerar.

Dyra gemensamma korgberäkningar och V1:s upprepade förberedelse per
publicering kvarstår. Två försök med numerisk memoisation återställdes utan
visad vinst. Att bara lägga till en cache eller värma kompletta personliga
kombinationer är därför inte den fortsatta huvudarkitekturen.

## 1. Gemensamt förberett underlag med tre skilda beroenden

Utöka befintliga `PriceUniverse`, `PreparedPriceUniverse`, recept-/faktakedja
och förberedelsemoduler. En versionsbunden artefakt beskriver exakt recept-,
produkt-, fakta-, käll-, metod- och prisidentitet. Förbered per recept,
ingrediens och butik, inte varje möjlig meny eller varje butiksdelmängd.

- **Receptstruktur:** kompakta immutabla mängder/enheter, klassificering,
  matkök, huvudproteiner, ingrediensantal, tider, grundrätt och variation.
  Indexera alla aktuella recept. Prisbundna värden ska inte ligga i denna nivå.
- **Produkt- och faktakoppling:** exakta tillåtna ingrediens–produktrelationer
  per butik och källscope, enhets-/råformsomvandling, spårbar näring,
  ingredienser/allergener och ekologisk status. Bevara flera produkter när
  näring, form, förpackning eller villkor skiljer sig. Okänt är inte godkänt.
- **Pris- och inköpsvillkor:** förbered den befintliga kalkylatorns rena
  offertdelar, produktfingeravtryck och exakta förpacknings-/kampanjfunktioner
  där det lönar sig. Bind mängd, enhet, datum, butik, metod och samtliga lästa
  villkor. Gemensamma kampanjer över flera rader är fortsatt gemensamma.

Använd befintlig `PackageCostCache` där dess beroenden passar. Ingen ny
prismotor eller produktmatchning införs. Cachevärden är inte köp-/närings-
godkännanden. Dela inte användarens medlemskap, skafferi, allergiprofil eller
historik som offentliga förberedelsevärden. Personliga prispåslag/avdrag och
behörigheter prövas i rätt ägarscope. Behåll full kontext för personliga
resultat; smalare delnycklar kräver dokumenterade läsberoenden och regressioner.

Index får ge snabb exakt filtrering och säkra närings-/kapacitetsgränser.
Ett nominellt receptvärde får inte utesluta ett recept om ett tillåtet
produktbyte kan uppfylla kravet. Gränser måste vara konservativa för alla
aktuella kandidater. Okända fakta får inte bli optimistiska intyg.

## 2. Förberedelse vid uppdatering, inte efter varje nytt personligt val

Bygg och validera förändrade delar när nytt recept-/fakta-/prisunderlag
förbereds i befintlig livscykel. Publicera en sammanhängande version atomiskt
enligt befintliga lås och LKG-regler. Gamla oförändrade strukturer får delas
endast om deras beroenden fortfarande matchar; inga nya tidsstämplar på gammal
data. Kampanjer ska löpa ut även om inget nytt snapshot har publicerats.

En begäran binds till en sammanhängande version. Före leverans kontrolleras
aktuell giltighet enligt befintligt kontrakt; ett prisbyte får inte blandas
med tidigare närings-/priskorg eller publicera ett gammalt resultat som nytt.
Om det behövs omprövning räknas den in i väntetiden. Visa ändrat underlag
ärligt om en kontrollerad lista inte kan slutföras inom budgeten.

Arbetet ska vara deduplicerat, avbrytbart och återupptagbart inom befintlig
admission. Ingen ny scheduler/kö. Ett valt butiksområde blir en vy över
förberedda butiksdata; bygg inte alla geografiska urval i förväg. Användarjobb
får inte vänta bakom obegränsad förvärmning. Även kall miss måste vara korrekt.
Total bytebudget ska omfatta nycklar, referenser och överlappande versioner,
inte bara antalet poster i var och en av flera cacher.

## 3. En gemensam personlig sökning över aktuellt bibliotek

Inför som separat opt-in-utvecklingspolicy **`smako-prepared-personal-v2`**
en sökväg som använder hela aktuella bibliotekets förberedda underlag.
Använd befintliga kravmodeller, prisberäkning och slutlig audit.

1. Normalisera användarens plats/butiker, måltider, portioner och samtliga
   hårda/mjuka val. Filtrera säkert via index och bygg ett kompakt personligt
   beslutsunderlag; behåll produktalternativ som behövs för näring och eko.
2. Sök efter en fullständig giltig meny tidigt och förbättra dess faktiska
   gemensamma korgkostnad inom kvarvarande budget. Återanvänd inkrementella
   mängder och beräkna om ändrade delar, inte identiska hela korgar i varje steg.
3. Receptval, produktval, inköpsmängder, butiksgräns, näringskrav, ekologisk
   kostnadsandel och variation måste kunna påverka varandra. Välj inte först
   billigaste produkt per recept och lås sedan bort de alternativ som gör
   hela menyn giltig eller billigare. Ekokravet gäller faktisk rabatterad
   matkostnad; antal ekologiska produkter är ingen ersättning.
4. Använd bevisat giltiga undre gränser för säker gallring och en verifierad
   bästa kandidat. Heuristik får prioritera men inte påstå fullständighet
   eller globalt optimum efter en begränsad sökning. Rangordning och pengar
   använder befintlig exakthet, inte avrundade jämförpriser.
5. Gör aktuell gemensam checkout/audit, spara och återläs den fullständiga
   listan innan leveransen räknas klar. Deadlinekontroller behövs även inne
   i dyra korg-/butiks-/näringssteg, inte bara mellan två plananrop.

Detta är en gemensam begränsningsstyrd sökning med befintlig checkout som
auktoritet. Val av algoritm/bibliotek ska motiveras med ett litet likvärdighets-
och tidsprov; inget nytt solverberoende antas redan finnas. Om ett verktyg
använder heltal eller relaxerade kostnader måste avrundning, giltighet och
kopplade erbjudanden visas korrekta. En ny solver är inte en ny priskälla.

Reservera i ett första försök cirka 5 s för begäran/filter, upp till 40 s för
sökning och cirka 10 s för slutkontroll/save, med marginal till 60 s för kö/
transport/UI. Detta är en mätbar budgetfördelning, inte bevisade fasgränser.
En timeout utan färdig giltig lista är ett missat produktmål, inte PASS.
Resultatstatus ska skilja optimum bevisat, giltig bästa hittad, data blockerar,
bevisad omöjlighet och ofullständig sökning. Ingen ny prisregressionstolerans
eller automatisk lättnad av användarkrav beslutas här.

## 4. Butikstak upp till alla valda

Låt `S` vara det normaliserade valda butiksunderlaget och `K` användarens
tak: `1 <= K <= |S|`. ”Alla valda” betyder att taket inte begränsar urvalet
utöver S; det betyder inte obligatoriska inköp i varje butik. Vid tomt eller
otillgängligt underlag lämnas rätt besked, aldrig köp utanför S.

Requestmodellen har i dag tak fyra (`plan.py`).
Att enbart höja dessa är otillräckligt: `_eligible_store_subsets` materialiserar
delmängder och personliga närings-/ekospår har ytterligare kombinationsloopar.
Den nya sökvägen får inte skapa alla delmängder upp till K. Modellera använda
butiker i samma begränsade sökning, med säker täcknings-/kostnadsgallring.
Specialfall utan kopplade villkor kan förenklas endast med visad ekvivalens.

Räkna inte separat om hela korgen för varje lägre butikstak före huvudsvaret.
Nuvarande `same_menu_comparisons` är kompletterande presentation och kan bli
ett separat, uttryckligt anrop efter färdig lista. Detsamma gäller bevisat
fristående förklaringar. Detta får inte skjuta upp obligatorisk audit,
verklig prissättning eller inköpslistans färdigställande.

Val, intent och den upplösta butiksmängden ska sparas och återläsas utan
tyst klippning. Befintliga sparade planer med heltalstak behåller betydelsen.
Butiksidentitet och priskanal får inte slås ihop bara för att namnen liknar
varandra. Visa datatäckning separat från användarens avsedda urval.

## 5. Ändring av tidigare arkitekturkrav

Detta avsnitt ersätter för **V2** kravet i 2026-10-23 års arkitekturbeslut
att en ny personlig kontext måste återspela alla historiska publiceringar
och köra oberoende legacy-spår per publicering före svar. V1 och dess tester
behåller sina kontrakt. V2 ska inte maskeras som en kvalificerad V1.

Publiceringshistorik används för proveniens, återkallelser, inkrementell
förberedelse och releasejämförelser. Den får inte multiplicera användarens
sökning med antalet historiska generationer. Den aktiva sökningen arbetar
mot ett aktuellt manifest, med tidigare fortfarande giltiga ägarvinnare som
kandidater efter ny checkout. Använd aldrig deras gamla kassasumma som intyg.

Pris-/kvalitetsskyddet är fortsatt noll oförklarade regressioner i jämförbara
acceptansfall mot legacy, V1 och tidigare giltig vinnare. Jämförelsen med
fulla äldre sökningar görs utanför det tidskritiska användaranropet.
Ett högre pris vid identiskt underlag och identiska krav förblir ett
releasehinder även om en kortare sökbudget förklarar skillnaden. Ändrade
priser eller krav är däremot inte en likvärdig regressionsjämförelse.
Små uttömmande orakelprov ska kontrollera exakt optimum och säkra gränser.
Samma prisgaranti för alla kalla körningar på alla biblioteksstorlekar följer
inte automatiskt av detta; påstå inte det. En tidsbegränsad ny sökning kan
missa en äldre billig vinnare, vilket är en risk att mäta och stoppa release
på, inte ett godkännande att höja priset.

Källproveniens, exakt artikel-/butiksscope, näring, allergier, ekobevis,
användarägarskap, LKG, aktuella kampanjer, revisionsregler och gemensam audit
är oförändrade krav. Ingen default eller produktionsversion ändras innan
en konkret avgränsad release har granskats; äldre ofullständig fullmatris
blir inte godkänd genom ett nytt policynamn.
