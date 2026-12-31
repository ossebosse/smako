# Betan: main-20261231, 31 december 2026

Inom ägarens stående godkännande för insamlingsplanen (26 december). Tider i UTC.

| Del | Version | Aktiverad |
|---|---|---|
| App | `app-9cab64c8dd3b-5655b6a8` | 08:06 |
| Schemaläggare | `source-ops-9cab64c8dd3b` | 08:20 |

| Ändring | Verkan |
|---|---|
| #226 | En hämtning som ingen prislista använder packas efter ett dygn |
| #227, #228 | Recepten hittar sina varor i de nya kommunerna |
| #229 | En prislista som inte godkänns sparar orsaken, försöker igen och syns i köns status |
| #230 | Coop Västerhaninge har en egen granskad gräns för hur få varor som godtas |

- Sidan svarade direkt efteråt (0,11 s).
- Bevarat: 1 044 sparade planer, 542 personliga lägen, 4 konton och 3 kvitton.
- Tillbaka vid behov: app `app-575c7fc4b7fe-20313ebd`, schemaläggare `source-ops-575c7fc4b7fe`.

## Efter bytet

- Jönköping och Eskilstuna, vars listor nekades den 30 december, fick nya listor 08:58 och 09:41.
- 35 hämtningar packades och gav 4,9 GB.
- City Gross stod still tills listbyggena gav plats, eftersom mappen var full och städades först efter
  en hämtning. #231 städar innan en kedja ställs att vänta.

## Morgonen, uppmätt

Ägarens mål är att dagens priser som regel finns klockan 9–10. Den 31 december blev det mitt på dagen.

| Orsak | Mätning | Åtgärd |
|---|---|---|
| Släppet pausade hämtningarna | två timmar | Släpp görs på eftermiddagen, när dagens listor är klara |
| Lidls lista över landets 214 butiker lästes en gång per kommun, måndagar och torsdagar | 208 minuter, klart 10:42 | #234 läser listan en gång |
| Listor byggdes och lästes in en i taget | 4–7 minuter per kommun, 51 kommuner | #232 bygger nästa medan den förra läses in |

Ett bygge tog högst 0,65 GB minne, och inläsningen 1,8–2,1 GB i de kommuner som mättes.
