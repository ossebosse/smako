# Betan: släppet natten till 30 december 2026

Inom ägarens stående godkännande för insamlingsplanen (26 december). Tider i UTC.

| Aktiverad | App | Schemaläggare |
|---|---|---|
| 02:50 | `app-08fd4e00ac96-7e1fd930` | `source-ops-08fd4e00ac96` (02:54) |

| Ändring | Verkan |
|---|---|
| #214 | Ordinarie priser som Hemköp visar i en kampanj sparas och visas när kampanjen är slut, tills en riktig källa ger ett pris (ägarens beslut 29 december) |
| #215 | Coops kafé i Karlstad räknas inte som matbutik. Det gav ett fel i varje runda |
| Inställning | `PRIMAT_ICA_CATALOG_FIRST=ica:1003380,ica:1003876,ica:1004689,0180`: en ICA-butik var i Solna, Ekerö och Salem läses först. Det räcker för kommunens första lista |

- Ett första försök (`bf26936`, bara #214) stoppades 00:38 av spärren mot byten medan någon
  använder planeraren: ett anrop var till elva adresser, troligen en robot. Inget ändrades.
  Släppskriptet väntar numera tre minuter och försöker igen.
- Alla prislistor skrevs om före bytet. Säkerhetskopian tog 16 minuter. Sidan svarade under tiden.
- Bevarat: 1 029 sparade planer, 534 personliga lägen, 4 konton och 3 kvitton.
- Alla sju hämtningar i kön är på igen.
- Tillbaka vid behov: app `app-dad4ed2d5f81-6d02aebf`, schemaläggare `source-ops-dad4ed2d5f81`.

## Kommunerna

47 av 55 registrerade kommuner är i drift, mot 38 kvällen före. Nya under natten: Gotland,
Sundbyberg, Tyresö, Täby, Umeå, Upplands Väsby, Upplands-Bro, Vallentuna och Österåker.

Åtta väntar:

- Lidingö, Nynäshamn och Sigtuna på Willys, som hämtas från ägarens dator.
- Solna, Ekerö och Salem på sin första ICA-butik (se ovan).
- Nykvarn och Vaxholm har ingen butik med ett sortiment som Smako kan hämta. Den som bor där
  får grannkommunens butiker om de ligger inom en mil.
