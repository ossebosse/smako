# Betan: släppen 24–28 december 2026

Ägaren godkände varje släpp till och med den 26 december. Samma dag gav ägaren ett stående
godkännande för insamlingsplanen: slå ihop, släppa och starta hämtningar inom planen utan
att fråga för varje steg.

## Appen

Tider i UTC. Schemaläggaren `source-ops-<commit>` byttes i samma omgång där det står.

| Aktiverad | App | Innehåll |
|---|---|---|
| 24 dec 09:38 | `app-6612bec99e98-7f91d2c2` | #127, #129, #130: börja om i Matplan, misslyckade butiker försöks igen, Hemköps kampanjer |
| 24 dec 21:32 | `app-7053a235256d-f7ee3c8f` | #131, #132: Alternativ C fyller veckan med förslag och räknar inköpen en gång |
| 25 dec 13:50 | `app-7909fe8f9fa2-ced6e11d` | #133, se [egen journal](../main-20261225/ACTIVATED.md) |
| 25 dec 21:52 | `app-5e894a82b6ac-13652d18` | #134, se [egen journal](../main-20261225b/ACTIVATED.md) |
| 26 dec 11:34 | `app-42213beb9b59-9e6ce99b` | #135–#140: Alternativ D är standard och A är borta, hämtningskön, uppvärmningen för den gamla sökningen borta. Med schemaläggare |
| 27 dec 10:45 | `app-9fe0be0c0437-e3276a71` | #141–#154: Coop och Hemköp i kön, kampanjer från Coop-butikens egen sida, kort viloperiod. Med schemaläggare |
| 27 dec 12:45 | `app-97d41022f918-640b37d3` | #156: tillfälligt stängda Coop-butiker känns igen. Med schemaläggare |
| 27 dec 18:28 | `app-d89d929c252c-82139b60` | #155, #157–#159: lista med eller utan priser, lika delar av varor sparas en gång, prislistan byggs butik för butik. Med schemaläggare |
| 27 dec 19:41 | `app-cf1ca1f1ee1f-a6b49508` | #160: ICA-filen kontrolleras en vara i taget. Med schemaläggare |
| 28 dec 08:08 | `app-4e311fcfa40f-45052759` | #161–#170: inköpslista för valda recept på någon sekund, listor som fastnade, förslag som inte håller upp andra, X:-tras blad över nyår. Med schemaläggare |
| 28 dec 13:36 | `app-58341c45e0ca-9da4084f` | #171–#177: se nedan. Med schemaläggare |
| 28 dec 16:17 | `app-54e18de8b70f-e87b5d81` | #179, #180, #183–#186: se nedan. Med schemaläggare |
| 28 dec 17:52 | `app-23821b8d08bf-c49da798` | #181, #187–#190: se nedan. Med schemaläggare |

## Bara schemaläggaren

| Aktiverad | Schemaläggare | Innehåll |
|---|---|---|
| 26 dec | `source-ops-c79f2c2bc54c` | #141: Hemköps datum över nyår |
| 26 dec | `source-ops-83c2fad9d190` | #142: mindre nätbutiker godkänns efter uppmätt storlek |
| 26 dec | `source-ops-ba6a66664b8e` | #143–#145: Coop, Willys Hemma och ICA en butik i taget |
| 27 dec | `source-ops-ba640599da1e` | #146: kampanjer först i kön |
| 27 dec | `source-ops-28f108e5127a` | #147: butiker som inte svarat frågas snart igen |
| 27 dec | `source-ops-2ede3748d54a` | #148–#151: kort viloperiod, Coop utan reklamblad |

Hämtningskön startade på prov den 26 december med Stockholms län och hämtar sedan dess
från sex kedjor. Ingen ny kommun visas i appen. Ägaren beslutade 27 december att Stockholm
visas först när ICA:s och Willys ordinarie priser är med.

## Släppet 28 december 13:36

| Ändring | Verkan |
|---|---|
| #171–#174 | Coop: olästa och avstängda reklamblad räknas inte som avvisning eller misslyckad hämtning, och flyttade butikssidor läses. Lidl: en vara som visas två gånger stoppar inte listan |
| #175, #176 | Sidan står inte stilla när Python går igenom prislistorna, och svarar tidigare efter en start |
| #177 | ICA:s nattkopior utan historik som ingen läser |

- Sidan var borta i 17 sekunder (13:35:43–13:36:00 UTC). Före #176 tog det 52 sekunder.
- Bevarat vid bytet: 961 sparade planer, 479 personliga lägen och 4 konton.
- Efter starten fanns inga `event_loop_stall` i loggen. Varornas fakta var klara efter 2,5 minuter.
- Säkerhetskopian före bytet tog 20 minuter. Övervakningen av släppet frågade sidan varannan
  sekund, varje fråga skrev en rad i databasen, och SQLite började då om kopian från början.
  Rättas i #180. Övervakningen frågar sedan dess efter en fil i stället.
- Tillbaka vid behov: app `app-4e311fcfa40f-45052759`, schemaläggare `source-ops-4e311fcfa40f`.

## Släppet 28 december 16:17

| Ändring | Verkan |
|---|---|
| #183 | Prislistorna ligger på disk och appen läser det en plan behöver |
| #179 | Förslagen hittar de bästa butikerna utan att pröva varje grupp |
| #180 | En säkerhetskopia tas en gång, också medan någon skriver |
| #184 | Kön tar emot Willys fulla sortiment från ägarens dator (`willys`, påslagen efter bytet) |
| #185, #186 | Prislistor byggs en tredjedel snabbare, och listor över 300 MB packas på disk |

- Sidan var borta i 8 sekunder (16:17:03–16:17:11 UTC).
- Bevarat vid bytet: 961 sparade planer, 479 personliga lägen och 4 konton.
- Appen använde 1,2 GB minne efter starten, mot 3,1 GB före. Servern hade 11,4 GB ledigt.
- Listorna skrevs medan den gamla versionen svarade, 3 minuter för Lund och 7 för Malmö.
  Innan dess stod skrivningen still i nio minuter. Receptbiblioteket låg kvar i minnet, så
  behållarens 5 GB räckte inte. Gränsen höjdes för hand till 7 GB. Rättas i #189.
- Efter bytet lades Linköping, Västerås, Örebro och Helsingborg till i kön, som nu har 17
  kommuner. Samma dag hade Solna, Täby, Sollentuna och Norrtälje lagts till.
- Ägarens dator hämtar för kön först när dess uppgifter pekar på reläversion `4d50517a65d0`.
- Tillbaka vid behov: app `app-58341c45e0ca-9da4084f`, schemaläggare `source-ops-58341c45e0ca`.

## Släppet 28 december 17:52

| Ändring | Verkan |
|---|---|
| #181 | Alternativ D är startsidan. De gamla sidorna är borttagna; ägaren godkände det samma dag |
| #187 | Lidls rikslista hämtas en gång och delas av kommunerna |
| #188 | Prislistor läses och skrivs snabbare |
| #189 | Släppverktyget lämnar receptbibliotekets minne innan listorna skrivs |

- Sidan var borta i 6 sekunder (17:52:31–17:52:37 UTC).
- Bevarat vid bytet: 961 sparade planer, 479 personliga lägen och 4 konton.
- Appen använde 1,2 GB minne efter starten. Listorna skrevs utan att minnesgränsen höjdes för hand.
- `/personal` och `/klassisk` skickar vidare till startsidan, och `/ui/a` till `/ui/d`.
- Med de gamla sidorna försvann formuläret "Skicka feedback", rapporter om fel pris eller
  saknad vara, sökning på streckkod och den användningsstatistik i /admin som de skickade.
- Alla sju köer startade igen efter bytet.
- Tillbaka vid behov: app `app-54e18de8b70f-e87b5d81`, schemaläggare `source-ops-54e18de8b70f`.

## Släppet 28 december 21:53

| Ändring | Verkan |
|---|---|
| #192 | Butiker hittas i orter på Å, Ä och Ö. En Hemköpsbutik utan varor på nätet räknas som besvarad |
| #193 | Varje kedja i hämtningskön har sitt eget lås, så att Hemköp inte håller upp de andra. Willys efterfrågas inte där ingen butik finns på nätet (Solna) |

- Sidan var borta i ca 5 sekunder (21:52:52–21:52:57 UTC).
- Bevarat vid bytet: 961 sparade planer, 479 personliga lägen och 4 konton.
- Schemaläggaren byttes 22:01 UTC, när servern hade tagit emot Willys i Göteborg från ägarens
  dator. Alla sju köer startade igen.
- 22:13 UTC hämtades fem kedjor samtidigt. 22:28 UTC var Coop (27 av 27), City Gross, Lidl,
  Willys reklamblad och ICA:s erbjudanden hämtade i alla 21 kommuner i kön. Hemköp hade 43 av
  46 butiker och Willys fulla sortiment 2 av 20 kommuner. Servern hade 11,4 GB ledigt.
- Hemköp 4265 i Västerås och Willys i Solna räknas nu som utan varor på nätet.
- Tillbaka vid behov: app `app-23821b8d08bf-c49da798`, schemaläggare `source-ops-23821b8d08bf`.
