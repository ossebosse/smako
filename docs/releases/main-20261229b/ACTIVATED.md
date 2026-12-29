# Betan: släppen 29 december 2026 på dagen, och de nya kommunerna

Inom ägarens stående godkännande för insamlingsplanen (26 december) och ägarens beslut
29 december: de 40 största kommunerna och hela Stockholms län ska i drift nu, utan att vänta
på ICA:s sortiment. Det ersätter beslutet från 27 december om att vänta. Tider i UTC.

| Aktiverad | App | Schemaläggare |
|---|---|---|
| 09:59 | `app-dbe69a8b0a2d-34c49e5a` | `source-ops-dbe69a8b0a2d` (10:04) |
| 11:42 | `app-d473b425b817-09b86758` | `source-ops-d473b425b817` (11:45) |
| 15:49 | `app-5f0402865123-551d642a` | `source-ops-5f0402865123` (15:53) |
| 18:17 | `app-85466370924f-452da662` | `source-ops-85466370924f` (18:21) |
| 20:42 | `app-dad4ed2d5f81-6d02aebf` | `source-ops-dad4ed2d5f81` (20:46) |

| Ändring | Verkan |
|---|---|
| #198 | Texter och karta nämner de kommuner som är i drift, inte en fast lista |
| #199 | Filcache räknas som ledigt minne, så listor skrivs i förväg utan att stå stilla |
| #201 | Det som kön redan har hämtat flyttas in i driften i stället för att hämtas igen |
| #202 | Kommuner i drift kan få sina priser av kön. En kommun utan helt sortiment väntar i stället för att visa fel |
| #203 | ICA:s hela sortiment kan användas i de nya kommunerna. Primats dagskvot följer abonnemanget |
| #204 | Kontrollen av receptens varor har en tidsgräns och tar Lund och Malmö först |
| #205 | ICA-butiker utan kommunnamn placeras efter läge. Stockholm får 33 butiker till, Göteborg 5 |
| #206 | Stora sortiment ryms: SQLite arbetar inte längre i schemaläggarens lilla `/tmp` |
| #207 | "Nära mig" når alltid fram till en butik som har alla varor |
| #208 | Kartan över alla butiker svarar på en sekund i stället för en halv minut |
| #209 | Varje sparad sida läses en gång för kampanjbilderna, inte en gång per kommun |
| #211 | Kartans svar delas i en minut mellan besökare som inte har gjort egna val |
| #212 | Kartan täcker hela Sverige, och orter som ligger tätt delar en markör |

- Säkerhetskopian före varje byte tar åtta till fjorton minuter. Sidan svarar under tiden.
- Bevarat vid det senaste bytet: 1 023 sparade planer, 528 personliga lägen och 4 konton.
  Omkring 50 av planerna är egna prov från gästläget.
- Tillbaka vid behov: app `app-85466370924f-452da662`, schemaläggare `source-ops-85466370924f`.
  Äldre än det här dygnets släpp: `app-9cc6a73f8ba4-a30dbbf5` och `source-ops-9cc6a73f8ba4`. Den schemaläggaren känner inte till att kön hämtar åt de nya kommunerna och skulle
  själv börja hämta allt. Sätt därför först `"enabled": false` på dem i
  `municipal-collection-scopes.json`. Lund och Malmö rörs inte.

## Kommunerna

1. Kön hämtar varje kommuns butiker i egna databaser (sedan 26 december).
2. 29 december 10:06–11:20 UTC flyttades allt godkänt in i driftens databas: 53 kommuner,
   omkring 700 000 varor. Flytten syns inte för besökare.
3. Stockholm registrerades först, 10:11 UTC. Listan byggdes 11:03 och
   syntes på sidan 11:18: 164 butiker, 184 000 varor. En inköpslista med tre recept tar
   1–2 sekunder med 62 butiker, som i Lund.
4. Övriga 52 registrerades 11:48–11:50 UTC i ett svep, så att det räcker med en
   säkerhetskopia. Listorna byggdes en i taget, och 15:57 UTC var 34 kommuner i drift med
   1 015 butiker: Lund, Malmö, Stockholm, Göteborg, Uppsala, Borås, Botkyrka, Danderyd,
   Eskilstuna, Falun, Gävle, Halmstad, Haninge, Helsingborg, Huddinge, Järfälla, Jönköping,
   Kalmar, Karlskrona, Karlstad, Kristianstad, Kungsbacka, Linköping, Nacka, Norrköping,
   Norrtälje, Sollentuna, Sundsvall, Södertälje, Varberg, Värmdö, Västerås, Växjö och Örebro.
5. Luleå, Skellefteå, Mölndal och Östersund kom i drift på kvällen, när Willys varor hade
   kommit. 20:56 UTC var 38 kommuner i drift med 1 095 butiker.
6. 17 registrerade kommuner väntar på varor och blir synliga av sig själva när de kommer:
   - 12 på Willys, som hämtas från ägarens dator: Umeå, Gotland, Lidingö, Nynäshamn,
     Sigtuna, Sundbyberg, Tyresö, Täby, Upplands Väsby, Upplands-Bro, Vallentuna och
     Österåker.
   - 5 har ingen egen butik med helt sortiment än: Ekerö, Nykvarn, Salem, Solna och Vaxholm.
   Den som bor där får grannkommunens butiker om de ligger inom en mil.

Underlaget för minne, disk och tid finns per kommun på servern i
`reports/operations/capacity-20261229/`. 33 kommuners listor byggdes på en kopia först.

### Felet på vägen: "database or disk is full"

Servern hade 121 GB ledigt, men schemaläggarens `/tmp` är 128 MB. SQLite lägger sina
sorteringar och ångersidor där. Göteborgs och Stockholms Willys har 52 000 varor och fick
inte plats. Först stoppade flytten, sedan listbygget. Inget blev halvt: varje sortiment
flyttas helt eller inte alls.

- 10:42 UTC fick schemaläggaren `SQLITE_TMPDIR=/srv/app/var/grocery`
  (`/opt/smako/overrides/sqlite-work-area.json`, sedan #206 även i `deploy/compose.yaml`).
- Flytten i sig använder inte längre arbetsytan alls (#206).

### Fel som märktes först med 34 kommuner

- Kista, Angered och Ekerö fick inget svar på inköpslistan: ingen butik med alla varor låg
  inom det valda avståndet. Sedan #207 räknas den närmaste sådana butiken alltid med, och
  sidan säger varför avståndet blev längre.
- Kartan utan postnummer tog 26–31 sekunder och 2,5 GB minne. Varje besök räknade igenom alla
  kommuners kampanjer. Sedan #208 räknas siffrorna ut när listan skrivs.
- Kampanjbilderna hade plats för sex kommuner. Varje besök på kartan startade upp till 28
  bildregister samtidigt. Sedan #208 får alla plats, och högst två byggs åt gången.
  Varje register läste ändå om alla kommuners sidor, över en minut styck. Sedan #209 läses
  varje sida en gång. På en kopia tog det första registret 82 sekunder och de följande 3–8.
- Kartan slutade norr om Örnsköldsvik, så Luleå gick inte att visa, och ortsnamnen låg på
  varandra. Sedan #212 finns hela landet. Kartfilen är 42 MB, men ett besök hämtar
  0,2–0,3 MB av den.

### Prov

- 33 adresser i de nya kommunerna: förslag på 0,4–2,7 sekunder och inköpslista med tre recept
  på 0,3–1,9 sekunder. Alla gav en lista.
- Kartan över alla butiker, 1 038 i 35 kommuner: 1,4 sekunder i drift, 2–3 sekunder medan
  servern också bygger bildregister. Andra besökares svar tog under tiden 0,1 sekund,
  som mest 0,7. Efter bytet 20:42 UTC: 0,04–0,13 sekunder när svaret redan är delat, annars
  2–3 sekunder för den första besökaren.
- Efter samma byte: inköpslista i Mölndal, Östersund, Luleå, Skellefteå, Lund och Stockholm
  på högst 0,9 sekunder. Kartan öppnad i mobil- och datorstorlek ända upp till Luleå.
  Kampanjbilder visas för Willys, ICA, Hemköp, Lidl och City Gross. Coop har ingen bildkälla.
- Inte prövat i drift än: det snabbare bildregistret (#209). Prislistorna var oförändrade, så
  deras gamla register gällde. Det används första gången en ny lista visas på kartan.
- Med bara en eller två butiker nära kan enstaka recept sakna en vara, till exempel
  äppelcidervinäger. Det blir bättre när ICA:s hela sortiment är hämtat.
