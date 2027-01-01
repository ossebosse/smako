# Plan: Smako i Sveriges 40 största kommuner

Förslag 2026-12-25 för 20 kommuner. Ägaren valde 40 den 26 december. Planen ändrar
hur priser lagras och hämtas. Den ändrar inte vad användaren kan välja.

## Samla in först, visa sedan (2026-12-26)

Det som begränsar är att bygga prislistor och ha dem i appens minne, inte att hämta.
Därför finns en separat hämtningskö (`collection_queue.py`) för kommuner som inte är
i drift. Den är avstängd tills ägaren startar den.

- Varje kedja har en egen mapp med egen databas, butikslista och lås. Kedjorna går
  samtidigt, och ingen väntar på att en annan ska bli klar. Inget i Lund och Malmö läses eller ändras, och ingen prislista byggs.
- En butik i taget per kedja, i kedjans vanliga takt. Varje butik hämtas en gång i
  veckan, utspritt över dygnen.
- Kön står still när Lund och Malmö hämtas: 02.30–06.45 natten till måndag (alla
  baspriser) och 05.00–06.00 övriga nätter (kampanjer). Den stannar också när
  mindre än 60 GB disk är ledigt eller när en kedjas mapp når 30 GB. Gränsen var 15 GB
  till den 1 januari 2027. ICA:s mapp nådde den då före klockan 7, med en kommun kvar.
  Varje omgång i ICA:s mapp har en egen databas med en veckas kampanjer, och de växer
  tills veckan är full. Äldre omgångar delas nu mellan kön och driften i stället för att
  kopieras, och en delad fil räknas en gång.
- En hämtning som ingen prislista använder packas efter ett dygn, och de två senaste
  lämnas som de är. Den sparas i 14 dagar som förut (se `storage-maintenance.md`).
- Misslyckas en butik försöker kön igen efter 15 minuter, sedan glesare. Säger
  kedjans webbplats nej vilar hela kedjan ett dygn.
- Står det på Coop-butikens egen sida att den är tillfälligt stängd räknas det som ett
  svar. Butiken får då inga priser eller kampanjer. Den frågas de vanliga mornarna och
  kommer tillbaka när meddelandet är borta.
- En kommun som sätts i drift lämnar kön och hämtas som Lund och Malmö.

Listan med de 40 kommunerna kommer från SCB, folkmängd 30 september 2026
(`fixtures/largest_municipalities_2026.json`).

| Kedja | Vad kön hämtar | Vad som saknas |
|---|---|---|
| Hemköp | Butiker, kampanjer och fullt sortiment per nätbutik | Nätbutiker under 8 000 varor godkänns i kön när två fullständiga hämtningar visar samma storlek. Före drift läggs gränsen in i koden efter granskning. En butik som Hemköp själv säger saknar varor på nätet (Västerås C, 28 december) räknas som svarad och frågas igen nästa vecka; `status` visar den under `no_online_catalog` |
| Coop, X:-tra | Butiker och kampanjer. Fullt sortiment för varje Stora Coops nätbutik (ägarbeslut 2026-12-30, 51 nätbutiker, [underlag](sources/coop.md)) | Mindre butiker med egen nätbutik (nio) ingår inte |
| City Gross | Butiker och det kedjan publicerar per butik | – |
| Lidl | Butiker | Rikslistan och reklambladet: en hämtning delas av alla kommuner samma dag, i högst fyra timmar |
| Willys | Kampanjblad. Fullt sortiment tas emot från ägarens dator (`willys`) | Datorn måste vara igång |
| ICA | Butiker och erbjudanden | Fullt sortiment kräver en större Primat-nivå |

Willys fulla sortiment (2026-12-28) hämtas av samma relä på ägarens dator som Lunds
och Malmös. Servern frågar aldrig Willys själv.

- Reläet frågar servern vilka kommuner som väntar (`municipal_cli relay-scopes --queued`).
  Listan är tom tills `willys` är påslagen i kön. En kommun där Willys egen butikslista
  inte har någon nätbutik (Solna, 28 december) står inte med. `status` visar den under
  `no_online_catalog`. Kampanjbladet hämtas ändå, och det är den hämtningen som håller
  butikslistan aktuell.
- Kommuner i drift hämtas alltid först. Säger Willys nej till datorn vilar kön till nästa
  natt. Kön startar inte när en kommun i drift snart ska försöka igen, eller när hämtningen
  skulle bli klar under nattens tysta timmar.
- En leverans är en hel kommun. Den kontrolleras på nytt på servern och sparas i köns
  egen mapp. Filen går via en egen inkorg (`source-inbox/queued`), eftersom nattens jobb
  läser den vanliga. Ingen prislista byggs och betan påverkas inte. Går något fel ligger den
  förra leveransen kvar och datorn skickar samma fil igen.
- Ett äldre relä ser bara kommunerna i drift. Släpp därför servern först, sedan reläet.

Kommandon, i schemaläggarens container:

```
python -m grocery_data.collection_queue_cli enable --largest 40 --lane hemkop
python -m grocery_data.collection_queue_cli status
python -m grocery_data.collection_queue_cli pause --lane hemkop
```

Dessutom krävs `MUNICIPAL_QUEUE_ENABLED=true` i schemaläggarens inställningar. Börja
med en kedja och några kommuner, och läs av disk och tid i `status` innan fler läggs
till.

`status` visar också `lists_not_built`: kommuner i drift vars senaste prislista inte gick
igenom kontrollerna, så att en äldre visas (2026-12-31). Kön kan se frisk ut ändå. Listan
provas igen efter 15 minuter, sedan med dubbelt så lång väntan, högst 6 timmar. Orsaken står i
`reports/operations/pipeline-incidents.json`.

## Alla 40 största och Stockholms län i drift (ägarens beslut 2026-12-29)

De 40 största kommunerna och hela Stockholms län sätts i drift nu, utan att vänta på ICA:s
sortiment. Det ersätter beslutet från 27 december att vänta med att visa dem. Ägaren
uppgraderar Primat när de är i drift, och sedan fylls ICA på.

**Kön fortsätter hämta, driften bygger bara.** Att hämta 53 kommuner en i taget under
driftens lås skulle ta runt 6 timmar varje morgon och 12 timmar till på måndagar. Därför
registreras de med `--collected-by queue`:

- Köns arbetare, en per kedja, hämtar kampanjerna varje morgon och hela sortiment från
  natten till måndag, i samma takt som Lund och Malmö.
- När en kommuns kampanjer är hämtade lägger arbetaren en färdig kopia i `ready` i köns mapp.
- Den vanliga uppdateringen tar in kopian och nya sortiment under sitt lås, bygger listan
  och publicerar den. Den frågar ingen butik. Lund och Malmö går alltid först, och ett pass
  börjar inga nya listor efter 30 minuter eller under Lunds och Malmös nätter. Finns det
  listor kvar börjar nästa pass efter 20 sekunder, med låset fritt emellan. (1 januari 2027
  väntade det på nästa kvart, och 13–14 minuter gick bort efter varje halvtimme.)
- Listan väntar högst 3 timmar på morgonens övriga kedjor. Ett sortiment som inte klarar
  spärrarna lämnas utanför och provas igen efter 6 timmar.
- En kommun utan något helt sortiment (bara erbjudanden) får ingen lista. Spärren kräver en
  komplett matkasse. Den väntar tills Willys eller ICA har levererat, och under tiden får de som
  bor där butikerna inom en mil i grannkommunen.
  Kapacitetsunderlaget för en sådan kommun säger `waits_for_catalogue` och räknar med bygget
  i en större, uppmätt kommun (`bounds_from`).

**Byggets databas.** Varje bygge kopierade hela databasen på 7 GB. Nu kopieras bara kommunens
egna varurader, och alla andra tabeller hela (`build_input.py`). På servern tog Stockholms
kopia 34 sekunder i stället för 337, och den är 0,6 GB.

**Appens listor.** Varje lista skrivs till disk av en egen process, 1,5–3 minuter för en
vanlig kommun. Ett släpp skriver upp till fyra samtidigt innan sidan byts, så räkna med
ungefär 40 minuters förberedelse med alla kommuner. En kölista utan fil läses aldrig in i minnet
vid start. Kommunen är borta tills filen är skriven.

## Coops nätbutiker i en ny kommun (ägarbeslut 2026-12-30)

En Coop-butik med egen nätbutik får grundpriser från den. En Stora Coop utan egen får
områdets. Därför tas detta reda på för varje ny kommun, innan den sätts i drift:

1. Slå på kommunen i kön. Kön läser Coops butikslista tillsammans med kampanjerna.
2. Fråga Coop, i schemaläggarens container. Kommandot ställer en fråga per ort och en per
   nätbutik, högst en varannan sekund, och ändrar ingenting:
   ```
   python -m grocery_data.municipal_cli coop-webshops --municipality 1480 > forslag.json
   ```
3. Läs förslaget. `shops` är butikerna med nätbutik, och `without` de som inte har någon.
   `look_at` är varje Stora Coop som ingen nätbutik hittades för. Ta reda på varför innan
   du går vidare, och fråga ägaren. Hus & Trädgård i Skellefteå har Sörböles priser efter
   ägarens beslut. En sådan rad har `owner_decision` och ligger kvar när kommunen kontrolleras igen.
   `empty` betyder att Coop listar butiken som hämtställe men att nätbutiken saknar varor, som
   Coop Gamlestaden i Göteborg. `milk_hits` är antalet träffar på "mjölk" och följer butikens
   storlek. Hagastaden hade 172 träffar och 6 567 varor, Spånga 242 och 11 488. En nätbutik med
   färre än 8 000 varor godkänns först när den har en egen gräns i `verified_context_minimum_products`,
   satt efter en hel hämtning där alla kategorier och sidor stämmer.
4. Skriv in det i tabellen (`services/fixtures/coop_webshops.json`), i en gren:
   ```
   python -m grocery_data.municipal_cli coop-webshops --accept forslag.json
   ```
5. Slå ihop och släpp. Sedan hämtar kön nätbutikerna, ungefär en halvtimme var och en gång
   i veckan.

Primats butiksregister (`GET /stores`, kostar ingen kvot) säger vilka butiker som har hela
sortimentet där (`tier: full`) och går att jämföra med. Den 31 december hittade det Coop
Kristinedal i Jönköping. För en Coop som bara är hämtställe visar Primat ortens Stora Coops priser:
25 av 25 varor var lika i tre av tre stickprov. Det är alltså inte butikens egna. Holmsund och
Hörnefors svarar med egna varor, men utan en enda kampanj, medan nätbutiker i drift har 10–13 på
samma sökningar. Coop pekar dem till Avion i Umeå. De används inte.

`municipal_cli add` säger nej (`coop_shops_not_reviewed`) så länge en Coop-butik i
kommunen inte är kontrollerad. Köns `status` visar samma sak under `coop_shops_not_reviewed`,
även när en ny Coop öppnar i en kommun som redan är i drift.

## Sätta en kommun i drift (2026-12-29)

Det kön redan har hämtat flyttas till driften. Inget hämtas en gång till. Kör i
schemaläggarens container:

```
python -m grocery_data.collection_queue_cli pause --lane hemkop --lane coop --lane citygross --lane lidl --lane willys_flyer --lane ica_offers --lane willys
python -m grocery_data.municipal_cli handover --municipality 0180
python -m grocery_data.municipal_cli handover --municipality 0180 --apply
python -m grocery_data.municipal_cli add --municipality 0180 --postal-code <köns postnummer> --collected-by queue --capacity-evidence /reviewed/pilot.json
python -m grocery_data.collection_queue_cli enable --lane hemkop --lane coop --lane citygross --lane lidl --lane willys_flyer --lane ica_offers --lane willys
```

- Utan `--collected-by queue` hämtar driften själv kommunens priser, som för Lund och Malmö.
  Då måste Coops nätbutiker i `coop_shops_not_allowed` läggas till i `COOP_ONLINE_CONTEXT_IDS` före
  `add`, annars förnyas de aldrig. Kommuner som kön hämtar åt behöver inte det.
- Utan `--apply` visas bara vad som skulle flyttas och vad som saknas. Läs det först.
- Med `--apply` tas driftens lås och varje kedjas lås. Svaret `a_collection_is_running`
  betyder att något hämtas just nu: vänta och kör samma kommando igen.
- Varje sortiment granskas på nytt med driftens vanliga spärrar och behåller den tid då
  priserna lästes. Ett sortiment som inte klarar dem flyttas inte. Priser i drift byts
  aldrig mot äldre. Kommandot kan köras flera gånger.
- Köns egna filer ligger kvar, så en kommun kan tas tillbaka till kön.
- Den första prislistan byggs vid nästa ordinarie kvartspass och byggs om när kampanjerna
  och sortimenten som saknas har hämtats.
- ICA:s sortiment via Primat ligger i en fil som kön och driften delar och behöver inte flyttas.

**Provat 29 december** på servern med en kopia av driftens databas och Stockholms riktiga
uppgifter ur kön, utan nät:

| Mätt | Resultat |
|---|---|
| Flyttat | 12 sortiment: 5 Hemköp, 6 Coop, 5 Willysbutiker i ett. 173 089 priser, 3,5 minuter |
| Lund och Malmö | Samma aktiva sortiment och hälsouppgifter före och efter |
| Körd en gång till | 6 sekunder, inget ändrat |
| Disk | 0,8 GB kampanjmappar och 0,5 GB rådata. Databasen fick plats i sitt lediga utrymme |
| Första prislistan | 10 minuter, 0,9 GB minne som mest. 179 392 priser i 151 priskällor, fil på 38 MB |
| Laddad i appens kod | Färsk, och alla 16 sortiment som krävs finns med |

Listan byggdes utan ICA:s sortiment. Lidl hade inga giltiga kampanjer, eftersom köns blad gick ut
den 27 december, och City Gross har ingen butik i Stockholms kommun. I skarpt läge hämtar första
passet veckans kampanjer i kedjornas vanliga takt, så räkna med någon timme innan listan är klar.
Under den tiden väntar Lunds och Malmös hämtningar.

Resten av dokumentet är ombyggnaden som krävs innan kommunerna kan visas i appen.
Siffror för 20 kommuner är kvar från den första versionen.

## Kort svar

Prislistorna ligger på disk sedan 2026-12-28 och appen läser bara det ett besök behöver.
Minnet följer därför antalet samtidiga användare, inte antalet kommuner. Kvar är att
bygga listorna snabbare: Smako bygger fortfarande en komplett prislista per kommun.
Förslaget är att tolka varje vara en gång för hela landet och spara priser per butik.

Största enskilda beslutet är Primat: med dagens kvot är ICA omöjligt i 20 kommuner,
oavsett hur bra vi bygger.

## Vad vi vet

Mätt 2026-12-25 om inget annat står.

| Vad | Värde |
|---|---|
| Prisrader, Lund + Malmö | 222 287, i 89 butiker |
| Olika varor bakom raderna | ca 51 700, alltså en fjärdedel |
| Lunds varor som också finns i Malmö | 97 % |
| Appens minne i drift | 8,5 GB av serverns 16 |
| Varav prislistor, varufakta och kampanjrecept (mätt 22 dec) | 1,9 GB |
| Bygge av Lund, bara själva bygget | 17 min, 8,5 min med nya koden (ej släppt) |
| ICA:s sparade nattkopior för två kommuner | 56 GB, av 155 GB ledigt |
| Provbygge av Stockholm: 6 Coop, 5 Hemköp, 120 000 rader | 2,1 GB minne, 13 min på utvecklingsdatorn |
| ICA-varor som har samma pris i alla hämtade butiker | 22 % |

Slutsatser:

- **Varorna är nästan desamma överallt.** Arbetet att tolka dem görs om i onödan.
- **Priserna är butikens egna, särskilt hos ICA.** De måste hämtas per butik. Vi
  kan inte låna en annan butiks pris.
- **Det mesta av minnet är inte prislistorna.** Resten är uppvärmning och sådant som
  samlas när den gamla planeraren används.

Uppskattat, inte mätt: 20 kommuner ger 800–1 200 butiker och 2–3 miljoner prisrader.
Det är litet för en databas men omöjligt som färdiga prislistor i minnet. Antalet
butiker per kommun måste räknas innan steg 5.

## Så ska det fungera

1. **Ett varuregister för hela landet.** Varje vara tolkas en gång: vad den är,
   förpackning och vilka recept den passar. Den tolkas om bara när varan eller
   reglerna ändras.
2. **Priser per butik.** Pris, kampanj, källa och hämtningstid. En butik byts för sig.
   Misslyckas den behålls dess senaste godkända priser.
3. **Appen läser bara det den behöver från disk** (byggt 2026-12-28, se
   [PLANNING-ARCHITECTURE.md](PLANNING-ARCHITECTURE.md), "Prislistan ligger på disk").
   Det senast lästa ligger kvar i minnet upp till en fast gräns. Minnet följer då antalet
   aktiva användare, inte kommunerna.
4. **Hämtning per kedja.** Kedjorna hämtas samtidigt, var och en i sin egen takt.
   Basen hämtas natten mot måndag och kampanjer varje morgon, som i dag.

Detta gäller oförändrat: spärrar för kvalitet och färskhet, senaste godkända priser
vid fel, exakt butik för varje pris och separata medlemspriser. Det nya ersätter
dagens prislista per kommun. Två system ska inte leva sida vid sida efter bytet.

## ICA och Primat

Vi har 20 000 rader per dygn, varav jobbet använder 19 000. De fem färdighämtade
ICA-butikerna har 12 600–21 200 rader var, i snitt 17 400. Primat ger fullt sortiment
för bara en del av ICA-butikerna; i Stockholm hämtas 15 av minst 46. Med 100 fulla
ICA-butiker i 20 kommuner (gissning) tar ett varv ca 90 dagar.

**Räknat 2026-12-26 mot kommungränserna:** de 40 största kommunerna har 522 ICA-butiker
hos Primat, varav ca 147 med fullt sortiment (Stockholm 24, Uppsala 7, Göteborg 6, Malmö 4,
Lund 2). Övriga har bara erbjudanden där, oavsett nivå. Med 17 400 rader per butik är ett
varv 2,5 miljoner rader: ca 130 dagar med dagens kvot, 25 med Basic, 8 med Plus och
3 med Pro. Ägaren uppgraderar när hämtningen fungerar för alla kommuner som är med.

Primats publicerade nivåer, exklusive moms ([primat.nu/data](https://primat.nu/data),
läst 2026-12-25):

| Nivå | Pris per månad | Rader per dygn | Varv för 100 fulla ICA-butiker |
|---|---|---|---|
| Vår nuvarande | 0 kr | 20 000 | ca 90 dagar |
| Basic | 249 kr | 100 000 | ca 18 dagar |
| Plus | 799 kr | 300 000 | ca 6 dagar |
| Pro | 1 999 kr | 1 000 000 | ca 2 dagar, eller synk av hela databasen |

Pro innehåller en synk av alla butiker och därefter bara ändringar. Den räknas inte
mot kvoten. Primat uppger 2 758 butiker i ICA, Coop, Willys, Hemköp, Lidl och City
Gross. Då kan Pro på sikt ersätta en stor del av vår egen hämtning.

Att reda ut innan köp:

- **Vår nuvarande kvot.** Nya gratiskonton får bara 2 000 rader. Fråga om vi får
  tillbaka 20 000 om vi provar en betald nivå och sedan säger upp den.
- **Hur många ICA-butiker som har fullt sortiment i de 20 kommunerna.** Det står inte
  på sidorna och avgör både kvot och kostnad.
- **Villkoren.** Kommersiell användning är tillåten, men data får inte spridas som ett
  eget pris-API. Fråga om appens egna anrop är i sin ordning.
- **Kvaliteten.** Jämför med våra egna priser i Lund och Malmö innan något byts.

Vår egen hämtning behålls som reserv tills jämförelsen är godkänd. Att bli beroende
av en enda leverantör är en risk även därefter.

## Bygget butik för butik (mätt 2026-12-27)

Provet är Stockholms kommun utan ICA:s och Willys fulla sortiment: 132 510 rader i 161
butiker. Mätt på utvecklingsdatorn. Filen är byte för byte densamma, utom byggtiden.

| | Före | Efter |
|---|---|---|
| Minnestopp vid bygget | 2 444 MB | 821 MB |
| Laddad lista i appen | 1 054 MB | 579 MB |
| Koppling till medlemspriser | 264 MB | 6 MB |

På servern ger Lund och Malmö byte för byte samma listor som förut. Toppen gick från
1 447 till 579 MB i Lund och från 3 015 till 961 MB i Malmö.

**Tid (2026-12-28).** Stockholms lista ur hämtningskön, 122 670 rader i 91 butiker, byggd
med gammal och ny kod samtidigt på utvecklingsdatorn: 553 s blev 360 s, med samma innehåll
rad för rad. Det som togs bort var arbete som gjordes om i onödan: samma butikssökning,
kommungräns och varutolkning gång på gång, extra kopior av varje pris och räknare som
kostade mer än det de räknade. En färdig fil som redan är godkänd läses inte igenom en
andra och tredje gång vid publiceringen.

**Med Willys (2026-12-28).** När Stockholms fem nätbutiker hos Willys hade kommit in från
ägarens dator byggdes listan med dem: 174 398 rader i 97 butiker. Toppen blev 787 MB och
filen 35 MB. Bygget tog 590 s, varav en fjärdedel var samma fråga 1 446 gånger: när
hämtningens äldsta pris sågs. Willys levererar alla butiker i en enda hämtning, så varje
sida varor gick igenom alla 52 082 priser. Ett bygge läser en databas som inte kan ändras
och frågar nu en gång per hämtning. Det tog 402 s, med samma innehåll rad för rad.

ICA-filen kontrolleras en vara i taget och skrivs butik för butik. Gränsen 15 butiker per
kommun gäller bara sökningarna; en större kommun kräver att alla dess butiker är hämtade i
ICA-katalogen.

**Storlek (2026-12-28).** En publicerad lista får vara högst 500 MB. Hela Stockholm med ICA
och Willys skulle bli ca 1,5 GB, eftersom varje butik upprepar samma varor. Listor över
300 MB packas därför på disk. Stockholms 246 MB blev 26 MB på 1,4 sekunder. Mindre listor
skrivs som förut, så att en äldre version kan läsa dem om ett släpp tas tillbaka.

Kvar till 40 kommuner: varje kommun byggs om i sin helhet. Uppskattningarna nedan är från
före detta.

## Ryms Stockholm i dag?

**I appen: ja** (2026-12-28). Stockholms lista från hämtningskön (132 510 rader) är 187 MB på
disk, öppnas på 10 ms och appens process stannar på 119 MB efter några sökningar. Med
prislistan i minnet krävdes 1 054 MB.

**Att bygga och skriva den: ja, provat i full storlek på servern** (2026-12-29). Provlistan är
gjord av Malmös riktiga butiker, kopierade med egna butiksnummer och priser till Stockholms
antal: 24 fulla ICA, 6 Coop, 6 Hemköp, 5 Willys och 1 City Gross, och 153 butiker med bara
erbjudanden. Det blev 448 000 rader i 195 butiker. Provet kördes i en egen behållare med
skrivskyddade data, 1,5 kärna och lägsta prioritet, medan hämtningskön arbetade.

| | Tid | Minnestopp | Fil |
|---|---|---|---|
| Bygga listan | 4 min | 1,5 GB | 87 MB (packad) |
| Skriva den till disk, före | 14 min | 6,5 GB | 998 MB |
| Skriva den till disk, efter | 13 min | 3,8 GB | 998 MB |

Toppen före kom av en JSON-kopia av alla varufakta till en äldre mellanlagring som tar högst
128 MB. Kopian blev alltid för stor och slängdes; på betan hade inget sparats där sedan 11
oktober. Med färdiga prislistor på disk görs den inte längre. Alla 2,46 miljoner värden i de
två filerna är lika. Skrivningen börjar nu när 4,5 GB är ledigt och får ta 40 minuter.

Provet räknar inte tiden för att läsa ICA:s och de andra kedjornas databaser. Varufakta för
butikerna är desamma som i Malmö, så en verklig lista kan ha fler olika varor.

En full ICA-butik ger 9 500–11 300 rader i listan. Av Primats 17 400 rader per butik tas bara mat
med kända förpackningsuppgifter med (`catalog_products`). Uppskattningarna 600 000–650 000 rader nedan är därför för höga: hela
Stockholm blir ungefär 420 000–450 000.

**Räkna ut fem valda recept: 1–5 sekunder i vanliga fall** (2026-12-29). Mätt på samma provlista
i en avskild kopia av appen på servern, nystartad för varje rad. Planeraren läste förut varje
vara i hela kommunen och sorterade sedan bort butiker som ingen valt. Nu hoppas de över först.
Sidan väljer från början butikerna inom 3 km.

| Valda butiker | Första veckan före | Efter | Andra veckan före | Efter |
|---|---|---|---|---|
| 45, slumpade | 14,3 s | 5,2 s | 8,4 s | 2,6 s |
| Alla 195 | 22,6 s | 20,5 s | 11,7 s | 12,3 s |

Senare veckor med 45 butiker tog 1,1–1,6 s och med alla butiker 5–7 s. Summorna var lika före och
efter. Sex användare samtidigt, med 45 egna butiker var, fick svar på 2–10 s, och sidans andra
anrop tog 6–111 ms under tiden. Förslag tog 0,3 s, och 2–3 s för sex samtidigt.

Kvar: hela Stockholms kommun som butiksval är långsamt första gången. 84 % av raderna som prövas
för en ingrediens avvisas, så nästa steg är att spara vilka varor som aldrig passar.

Resten av avsnittet beskriver läget före det, med listorna i minnet.

Nej, inte hela. Uppskattat från Lund, Malmö och provbygget (ca 16 kB per rad):

| | Rader | Minne vid bygget | Extra minne i appen |
|---|---|---|---|
| Provet: 6 Coop och 5 Hemköp | 120 000 | 2,1 GB (mätt) | ca 1 GB |
| Hela: även 15 fulla ICA och 5–10 Willys | ca 320 000–370 000 | ca 5,5–6,5 GB | ca 3–4 GB |

**Mätt 2026-12-27** på de priser som hämtningskön samlat in, byggt på
utvecklingsdatorn med dagens kod:

| | Rader | Minne vid bygget | Extra minne i appen | Tid |
|---|---|---|---|---|
| Coop och Hemköp, fullt sortiment, och erbjudanden från Coop, Hemköp, ICA, Lidl och Willys (161 butiker, mätt) | 132 510 | 2,4 GB | 1,1 GB | 11 min |
| Hela, med 24 fulla ICA och 5–10 Willys (uppskattat rakt av) | ca 600 000–650 000 | ca 11 GB | ca 5 GB | ca 50 min |

Uppskattningen räknar 17 400 rader per ICA-butik och ca 10 000 per Willysbutik, som i
Malmö. Tabellen före räknade med 15 ICA-butiker, men kommunen har 24 med fullt sortiment.
Hela Stockholm ryms alltså inte på 16 GB med en färdig prislista per kommun, även sedan
den gamla planeraren är borta. Varuregistret och priserna per butik (steg 2–4) behövs
före ICA:s och Willys fulla sortiment. Coop, Hemköp och erbjudandena ryms i dag.

Servern hade ca 4 GB ledigt när vägarna nedan skrevs, och drygt 8 GB den 27 december:

1. **Ta bort gamla sökningen och uppvärmningen först.** Det frigör minst 2 GB, troligen
   mer. Det kräver att Alternativ C är godkänt. Hela Stockholm kan rymmas efter det, men
   det måste mätas.
2. **Börja med Coop och Hemköp.** De ryms, men marginalen är liten.
3. **Större server tillfälligt.** Snabbast, men kostar varje månad.

## Steg

Varje steg går att släppa för sig. Nästa börjar när kravet är uppfyllt.

| Steg | Arbete | Klart när | Storlek |
|---|---|---|---|
| 0. Stockholms kommun | Släpp snabbare bygge och färre omtag. Prova med ICA i full storlek. Fyll på butiker. | Stockholm går en måndagsnatt utan att betan påverkas | Liten |
| 1. Städa disken | Spara ICA:s oförändrade nattkopior en gång | Lagringen per natt följer ändringarna, och återställning är provad | Liten |
| 2. Varuregister | Tolka varje vara en gång, delat mellan kommuner | Lund och Malmö ger samma prislistor som i dag | Medel |
| 3. Priser per butik | Lagra och aktivera en butik i taget | Samma recept, varor och summor som i dag i Lund och Malmö | Stor |
| 4. Appen läser det den behöver | Prislistorna på disk (byggt 2026-12-28), uppvärmningen borttagen | Minnet håller sig under en fast gräns när fler kommuner läggs till | Stor |
| 5. Hämtning per kedja | En arbetare per kedja, och Primat enligt beslutet | En hel måndagsnatt för Stockholm, Malmö och Lund ryms i fönstret | Medel |
| 6. Fler kommuner | Resten av länet, sedan övriga i omgångar om 3–5 | Varje omgång har godkända priser i en vecka | Löpande |

**Steg 1 (2026-12-28):** varje hämtning av ICA:s erbjudanden börjar med en kopia av
databasen från gången före. Kopian tar inte längre med historik som ingen läser
(`ica_offer_copy.py`). Kvar är de aktiva kampanjerna, den senaste veckan och det
nyaste ordinarie priset per butik och streckkod. Kopian jämförs med källan innan den
används, och vid minsta skillnad kopieras hela databasen som förut. Uppgifterna om
varje hämtning och de hämtade sidorna finns kvar. Mätt på serverns egna databaser:

| | Lund (12 butiker) | Malmö (24 butiker) |
|---|---|---|
| Databasen före | 1 468 MB | 2 813 MB |
| Databasen efter | 226 MB | 441 MB |
| Första kopian, som rensar all gammal historik | 3 min | 6 min |
| Kopian natten efter | 2 s | 7 s |

Aktiva kampanjer och ordinarie priser (1 831 i Lund och 3 453 i Malmö) var desamma i dag
och efter 1, 7, 13, 30 och 59 dagar.

Steg 1 och 2 kan göras samtidigt.

Steg 4 gjordes före steg 2 och 3, eftersom det var minnet i appen som stoppade fler
kommuner. Steg 2 och 3 avgör hur länge en natt med många kommuner tar att bygga.

## Så byter vi utan risk

- Nytt och gammalt räknar samma recept i Lund och Malmö. Varje skillnad förklaras.
- Lund byter först, sedan Malmö och Stockholm.
- Den gamla prislistan sparas under bytet, så att vi kan gå tillbaka direkt.

## Kostnad

- **Primat:** 0–1 999 kr per månad plus moms, enligt tabellen.
- **Server:** appens minne växer inte längre med kommunerna, så nuvarande 16 GB räcker
  för att visa dem. Det som kan kräva mer är många samtidiga användare och att bygga
  om stora kommuner samma natt. Priset för en större server är inte undersökt.
- **Disk för prislistorna:** ca 2,5 kB per prisrad, plus lika mycket medan en ny version
  skrivs. 40 kommuner med 2–3 miljoner rader blir 5–7 GB, tillfälligt det dubbla.
- **Disk:** utan steg 1 skulle 20 kommuner kräva ungefär 500 GB bara för ICA:s
  nattkopior, räknat rakt av från dagens två kommuner.

## Beslut som behövs

1. **Är inriktningen rätt?** Rekommendation: ja. Godkänn Alternativ C så att den
   gamla sökningen kan tas bort, sedan Stockholms kommun, sedan ombyggnaden.
2. **Primat.** Rekommendation: ställ frågorna ovan nu. Välj Basic om Stockholm ska
   bli klart snabbare. Välj Pro först när jämförelsen är godkänd.
3. **Vilka kommuner efter Stockholm?** Rekommendation: resten av länet före andra
   storstäder, enligt den tidigare planen.
