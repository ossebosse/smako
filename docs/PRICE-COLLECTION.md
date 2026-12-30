# Prisinsamling två nätter per vecka

Ägarbeslut 2026-10-28: alla aktiverade bas- och kampanjkällor hämtas natten
mot måndag och natten mot torsdag, med start **03:17 Europe/Stockholm**.
Sommar-/vintertid följer svensk civil tid. `PRICE_COLLECTION_CADENCE=mon_thu`
väljer denna policy; `legacy` bevarar äldre drift vid separata installationer.

Den befintliga behovsstyrda arbetaren kör fortfarande lokala kontroller varje
kvart (`DEMAND_REFRESH_CRON=2,17,32,47 * * * *`). Källhämtningar och befintliga
begränsade felåterförsök får starta 03:17–06:17 dessa två morgnar. En lyckad
källobservation sedan nattens start gör källan färdig för den natten. Senare
körningar gäller lokal publicering, laddningskvitton, kampanjutgång och backup,
inte nya prishämtningar. Ett jobb som redan har startat får avslutas normalt.
Om en källa inte kan hämtas under fönstret behålls kvalificerad LKG; nästa
ordinarie hämtningsfönster visas utan att gamla källtider förnyas.

Misslyckade butiker försöks igen snarast (ägarbeslut 2026-12-22), när som helst
på dygnet: efter 15, 30, 60, 120 och 240 minuter, sedan en gång per natt
(`failure_retry_at`). En butik vars hela sortiment missade sin hämtningsnatt är
genast på tur (`base_fetch_due(catch_up=True)`). Svarar källan med spärr eller för
många anrop väntar den till natten. Primat behåller sina nätter på grund av
radkvoten. Willys-reläet följer samma väntetider (`retry_at` i
`municipal-schedule.json`) och startas varje timme av en egen Windowsuppgift som
inte väcker datorn (`set_price_collection_schedule.ps1 -RetryTaskName`). Detta
ersätter regeln om högst tre timmar efter hämtningsnattens start.

Morgonkontrollen hämtade inte alltid (rättat 2026-12-22): Coop, Willys reklamblad,
Lidl och City Gross planerades varje morgon, men jobbet läste butikens sparade
tid i stället för planens. Var den måndag eller torsdag hämtades ingenting, och
prislistan byggdes ändå om. Jobben hämtar nu de butiker planen anger.

Ingen ny prislista utan nyheter (2026-12-25): när en omhämtad butik inte gav något
nytt behålls den aktiva prislistan (`build_skipped_reason: sources_unchanged`), och
appen laddar inte om samma fil. Det gäller bara samma svenska dag, samma kodversion
och oförändrat källavtryck (`published_sources` och `published_basis` i
`demand-refresh.json`). En förfallen baskälla, en kampanj som börjar eller slutar,
en väntande publicering eller minsta osäkerhet bygger som förut.

Baspriser bara natten mot måndag (ägarbeslut 2026-12-21): med
`PRICE_BASE_COLLECTION_DAYS=Mon` hämtas hela sortimenten (Coop online, Hemköp,
Willys via reläet, Primat-steget) bara natten mot måndag. Det gäller allt som
schemaläggs med `base_fetch_due`. Kampanjkällor (reklamblad, Coops, Lidls och
City Gross erbjudanden) behåller båda nätterna, och butikernas erbjudanden
kontrolleras fortfarande varje morgon kl. 05:17. Ett misslyckat måndagspass
försöks bara igen inom samma tretimmarsfönster. Basen hämtas inte på torsdagen,
och kvalificerade baspriser behålls tills nästa måndag. Standardvärdet
`Mon,Thu` behåller den tidigare rytmen. Reläet tar samma val med
`start_packaged_relay.ps1 -BaseCollectionDays Mon`.

Samma policy används för ICA, Hemköp, Coop/X:-tra, City Gross, Lidl och Willys
reklamblad i aktiverade kommuner. Schemalagda Willys-kataloger kommer via
befintligt Windowsrelä med en veckotrigger måndag/torsdag 03:17, utan tidigare
åttatimmarsrepetition. `set_price_collection_schedule.ps1` visar ändringen före
`-Apply`, sparar föregående uppgift och bevarar konto, transport och inställningar.
Åtgärden binds till den verifierade reläversionen med `-CollectionCadence mon_thu`.
Windows befintliga återhämtning efter missad start bevaras, men reläets egen
policy väntar till nästa insamlingsnatt om en sådan start sker under dagen.
En observation före torsdagens start får inte skjuta upp torsdagshämtningen.
Reläet och servern
använder fortfarande sina befintliga arbetslås och publiceringskvitton.

Willys varor utan varugrupp (2026-12-30): Willys säljer vinäger, matlagningsvin,
ättiksprit, mannagryn och torra lasagneplattor på nätet, men visar dem inte i någon
varugrupp som går att läsa (vinägerns egen grupp svarar 404). Därför saknades de i
alla butiker, och en ensam Willys kunde inte täcka de middagar som behöver dem. En
fullständig hämtning gör därför fem fasta sökningar i butikens egen sökning efter
varugrupperna (`SEARCH_SUPPLEMENT` i `connectors/willys/models.py`, dokumentslaget
`search_page`), med samma takt och samma stopp vid avvisning. En vara som också finns
i en varugrupp behåller raden därifrån. Sökträffarna saknar varugrupp, och ingen
hittas på. `source_artifact.py` kräver alla fem sökningar med alla sidor eller inga
alls: en äldre reläversion skickar inga och godtas fortfarande. Servern måste därför
få ändringen före reläet på ägarens dator. Ett nytt ord läggs till bara efter en
kontroll att varan säljs men saknas i varugrupperna.

`ICA_PRIMAT_BASE_ENABLED=true` låter det befintliga Primat-flödet planera en
redan verifierad baskontext även innan den ingår i det aktiva prisunderlaget.
Endast kommuner med exakt verifierade, fullständiga Primat-kontexter lämnar
OWN-only för det avgränsade bygget. Samma identiteter återkontrolleras mot
aktuell butiksupplösning innan produkter godkänns. Det befintliga kontraktet
är 149 anrop per kommun: en butiksupplösning, de 48 ingredienssökningarna
(100 rader var) och 100 sökningar på receptbibliotekets vanligaste övriga
ingredienser (50 rader var, ägarbeslut 2026-11-22), inte en ny fullständig
produktkatalog. Sökningarna går med 1,1 s mellanrum (Primats gratisnivå: 60
anrop/min, 200 rader/anrop, 20 000 rader/dygn). Butiker med enbart erbjudandekontext räknas inte
som baspriskällor. Inga nya butikskopplingar eller källfakta fabriceras.

Hela ICA-katalogen (ägarbeslut 2026-11-23): med `PRIMAT_ICA_CATALOG_ENABLED=true`
kör schedulern `deploy/scripts/run_primat_ica_catalog.py` dagligen kl. 07:37
(`PRIMAT_ICA_CATALOG_CRON`), efter nattens insamling. Jobbet läser kvoten
(`/me`) och butikerna (`/stores`, räknas inte mot kvoten) och tar alla
ICA-butiker med `tier=full` i Smakos kommuner. Därefter: erbjudandena
(`/prices?offers=1`) på erbjudandedagarna, förpackningsstorlek en gång per matvara (`/batch`) och
nästa del av hela katalogen (`/prices` med sparad markör), inom
kvar idag − `PRIMAT_ICA_CATALOG_RESERVE_ROWS` (1 000). Abonnemangets egna rader per
dygn är gränsen, så en uppgradering hos Primat gäller från nästa körning;
`PRIMAT_ICA_CATALOG_MAX_ROWS` sätter ett eget lägre tak.
Erbjudandedagar (ägarbeslut 2026-12-01): `PRIMAT_ICA_CATALOG_OFFER_DAYS`, standard
`Mon,Thu` (`daily` = varje dag som tidigare). ICA:s erbjudandevecka är mån–sön;
ett dagligt pass tog 6 000–7 800 rader (35–40 % av kvoten) som nu går till
katalogen. Ett pass görs också andra dagar om förra fullständiga passet är
äldre än 84 timmar (t.ex. när torsdagens körning uteblev) och ett pass som
kvoten avbröt fortsätter nästa dag. Utgångna erbjudanden faller bort på sitt
eget slutdatum; erbjudanden utan slutdatum som nästa pass inte visar tas bort
som förut. Senaste misslyckade körning sparas i katalogen och visas i
statusfilen (`last_failed_at`, `last_failed_error`) även efter nästa lyckade.
Butikerna läses en i taget med var sitt bokmärke (`store_rounds`, sedan
2026-12-26). När en butik är klar tas varor bort som den inte längre har, utom om
svaret var mindre än hälften av det den hade. Med
`PRIMAT_ICA_CATALOG_MUNICIPALITIES=queue` läses insamlingsköns kommuner och de
driftsatta; annars en kommalista med kommunkoder, och utan inställningen orterna i
`PRIMAT_ICA_CATALOG_CITIES`. Butikens läge mot SCB:s kommungräns avgör kommunen, inte
postorten (Bromma ligger i Stockholm). `PRIMAT_ICA_CATALOG_FIRST` anger butiker
(`ica:<id>`) eller kommuner som ska bli klara först; sedan 2026-12-30 en butik var i
Solna, Ekerö och Salem, som inte har något annat helt sortiment, och sedan Stockholm. Därefter: färdiga butiker äldre
än 30 dagar, butiker som aldrig lästs klart, och sist den äldsta. Raderna sparas med hämtningstid i
`<PRICE_UNIVERSE_CACHE_ROOT>/primat-ica-catalog/catalog.sqlite`; status i
`reports/operations/primat-ica-catalog.json`. Jobbet rör inte grocery-databasen,
prisunderlagen eller planeraren.

I kommuner som insamlingskön sköter (`"collected_by": "queue"`) blir varje färdigläst
ICA-butik baspriser i kommunens nästa lista, utan någon fråga till Primat
(`backend/app/services/ica_catalogue_base.py`, sedan 2026-12-29):

- Kommunens butiker kommer ur ICA:s eget register, med ICA:s kontonummer. Primat använder
  samma nummer. Ingen butik kopplas på namn eller läge, och en butik som ICA inte har i
  kommunen lämnas utanför.
- Katalogjobbet sparar Primats uppgifter om butiken (`stores.store_json`). Ändras namn,
  adress eller läge efter godkännandet lämnas butiken utanför (`mapping_drift`) tills någon
  har tittat på den, som i Lund och Malmö.
- Priserna är så gamla som butikens äldsta rad, aldrig så nya som butikslistan.
- En ny färdig butik ger en ny lista samma dag. Kommunens körjournal visar vilka butiker som
  är med (`ica_shops`), vilka som lämnats utanför och varför (`ica_left_out`) och senaste fel
  (`ica_failed`). Ett fel i ICA-steget stoppar aldrig de andra kedjornas lista: den byggs med
  de ICA-priser den hade, och efter två misslyckade listor i rad utan ICA:s baspriser.
- Saknar kommunen helt sortiment från andra kedjor räcker en färdig ICA-butik för den
  första listan.

Med `PRIMAT_ICA_CATALOG_SOURCE=true` hämtar nattens Primat-steg ICA-varorna ur
den sparade katalogen i stället för de 148 sökningarna, när en hel runda är
klar och varje butik har minst `PRIMAT_ICA_CATALOG_MIN_PRODUCTS` (1 000)
matvaror med förpackning. Då görs bara butiksupplösningen (1 anrop). Varje vara
behåller sin egen hämtningstid och får vara högst prisåldersgränsen gammal;
erbjudanden som senaste dagliga erbjudandepasset inte längre visade tas bort.

Prisåldersgräns (ägarbeslut 2026-11-23): en inställning för alla kedjor,
`MAX_PRICE_AGE_HOURS` (kodens standard 48 h; produktion 336 h = 14 dygn), och
`PRICE_AGE_WARNING_HOURS` för när ett pris räknas som åldrande. Kampanjers
giltighetsdatum påverkas inte.

Ingen hård prisåldersgräns (ägarbeslut 2026-12-01): "Ta bort 14 dagars gränser
helt. Enbart ha en varning … data där är bättre än ingen data om uppdateringen
skulle hänga sig en period." Produktion sätter `MAX_PRICE_AGE_HOURS=87600`
(10 år, i praktiken ingen gräns) i scheduler och app; `PRICE_AGE_WARNING_HOURS=240`
ger varningen. ICA-katalograder används då oavsett ålder. Kampanjers
giltighetsdatum gäller fortfarande.

Primats verifierade register läses med SQLite `mode=ro` och `query_only`.
En levande databas får ha sparade ändringar i WAL; `immutable=1` används
inte här eftersom det kan dölja både nya kopplingar och återkallade godkännanden.

Kvalificerade baspriser behålls tills en validerad ersättning finns. Varningar
vid 36/48 timmar består, även när åldern är väntad mellan körningarna. Kampanjer
gäller enbart inom sina verkliga källdatum; en lokal datumövergång får byggas
och publiceras mellan insamlingsnätterna. Backup fortsätter dagligen. Separat
dagligt Coop-återförsök stängs av i denna konfiguration.

Se [aktuell serveraktivering och kvarvarande Windowsregistrering](releases/beta-ica-recipes-20261028/ACTIVATED.md).
Versionshanterade standarder ändrar inte i sig en installerad beta eller Windowsuppgift.

## Icas databaskopior sparas tre dygn (2026-12-26)

Varje insamling av Icas erbjudanden kopierar hela den förra databasen, så den
nyaste innehåller all historik. Äldre databaskopior städas efter tre dygn
(`STORAGE_COPY_RETENTION_DAYS`). Den aktuella, de två senaste försöken och allt
som någon källpekare nämner sparas alltid. Rådata och rapporter sparas i 14 dygn
som förut.
