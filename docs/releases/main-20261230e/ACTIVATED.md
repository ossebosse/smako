# Betan: main-20261230e, 30 december 2026

Inom ägarens stående godkännande för insamlingsplanen (26 december). Tider i UTC.

| Del | Version | Aktiverad |
|---|---|---|
| App | `app-575c7fc4b7fe-20313ebd` | 14:31 |
| Schemaläggare | `source-ops-575c7fc4b7fe` | 14:35 |

| Ändring | Verkan |
|---|---|
| #222 | Kommuner där en kedja saknar butik frågas en gång per morgon i stället för en gång i kvarten |
| #224 | En nätbutik utan varor upptäcks innan den hämtas. Coop Gamlestaden i Göteborg visas bara med kampanjer |
| #225 | Ett svar utan nyheter gör inte att prislistan byggs om |

- Bytet gick igenom på första försöket. Sidan svarade direkt efteråt (0,14 s).
- Bevarat: 1 044 sparade planer, 542 personliga lägen, 4 konton och 3 kvitton.
- Alla sju hämtningar i kön är på igen, och ingen enhet misslyckas.
- Tillbaka vid behov: app `app-4be96267598e-b22a3919`, schemaläggare `source-ops-4be96267598e`.

## Coops nätbutiker

57 nya nätbutiker hämtas en i taget. Alla utom Gamlestaden svarar på sökningen "mjölk". Sex eller sju är
så små att de troligen har färre än 8 000 varor: Jörn, Byske, Lövånger, Burträsk, Västerhaninge,
Träkvista och kanske Kolla Parkstad. De behöver var sin granskad gräns när de är hämtade.

## Utrymmet

77 GB av 387 GB var lediga efter bytet. Kön hade vuxit till 35 GB, varav City Gross 9,5 GB. City Gross
kampanjer finns bara i det fullständiga sortimentet, så 19 kommuner sparar drygt 3 GB varje morgon.
Med den takten når City Gross sin gräns på 15 GB runt nyår.

En hämtning som ingen prislista använder packas därför efter ett dygn. En City Gross-hämtning på 152 MB
blev 14 MB. Allt sparas lika länge som förut. Ändringen följer med nästa släpp.
