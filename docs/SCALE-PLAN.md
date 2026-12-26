# Plan: Smako i Sveriges 20 största kommuner

Förslag 2026-12-25. Inget här är beslutat eller byggt. Planen ändrar hur priser
lagras och hämtas. Den ändrar inte vad användaren kan välja.

## Kort svar

Dagens lösning bygger en komplett prislista per kommun. Hela Stockholms kommun ryms
inte på dagens server förrän appen använder mindre minne. Förslaget är att spara varje vara en
gång för hela landet, spara priser per butik och bara läsa in användarens butiker.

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
3. **Appen läser bara valda butiker.** Ofta använda butiker ligger kvar i minnet upp
   till en fast gräns. Minnet följer då antalet aktiva användare, inte kommunerna.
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

## Ryms Stockholm i dag?

Nej, inte hela. Uppskattat från Lund, Malmö och provbygget (ca 16 kB per rad):

| | Rader | Minne vid bygget | Extra minne i appen |
|---|---|---|---|
| Provet: 6 Coop och 5 Hemköp | 120 000 | 2,1 GB (mätt) | ca 1 GB |
| Hela: även 15 fulla ICA och 5–10 Willys | ca 320 000–370 000 | ca 5,5–6,5 GB | ca 3–4 GB |

Servern har ca 4 GB ledigt. Tre vägar framåt:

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
| 4. Appen läser valda butiker | Ta bort gamla sökningen och uppvärmningen | Minnet håller sig under en fast gräns när fler kommuner läggs till | Stor |
| 5. Hämtning per kedja | En arbetare per kedja, och Primat enligt beslutet | En hel måndagsnatt för Stockholm, Malmö och Lund ryms i fönstret | Medel |
| 6. Fler kommuner | Resten av länet, sedan övriga i omgångar om 3–5 | Varje omgång har godkända priser i en vecka | Löpande |

Steg 1 och 2 kan göras samtidigt. Steg 4 väntar också på att Alternativ C är provat
och godkänt, eftersom den gamla sökningen tas bort där.

Hela Stockholm ryms inte ännu. Borttagningen av den gamla sökningen flyttas därför
från steg 4 till före steg 0. Räcker det inte går steg 2–4 före hela Stockholm.

## Så byter vi utan risk

- Nytt och gammalt räknar samma recept i Lund och Malmö. Varje skillnad förklaras.
- Lund byter först, sedan Malmö och Stockholm.
- Den gamla prislistan sparas under bytet, så att vi kan gå tillbaka direkt.

## Kostnad

- **Primat:** 0–1 999 kr per månad plus moms, enligt tabellen.
- **Server:** målet är att klara fler kommuner på nuvarande 16 GB. Det kan lovas
  först efter mätningen i steg 4. Priset för en större server är inte undersökt.
- **Disk:** utan steg 1 skulle 20 kommuner kräva ungefär 500 GB bara för ICA:s
  nattkopior, räknat rakt av från dagens två kommuner.

## Beslut som behövs

1. **Är inriktningen rätt?** Rekommendation: ja. Godkänn Alternativ C så att den
   gamla sökningen kan tas bort, sedan Stockholms kommun, sedan ombyggnaden.
2. **Primat.** Rekommendation: ställ frågorna ovan nu. Välj Basic om Stockholm ska
   bli klart snabbare. Välj Pro först när jämförelsen är godkänd.
3. **Vilka kommuner efter Stockholm?** Rekommendation: resten av länet före andra
   storstäder, enligt den tidigare planen.
