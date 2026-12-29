# Betan: släppet 29 december 2026

Inom ägarens stående godkännande för insamlingsplanen (26 december). Tider i UTC.

| Aktiverad | App | Schemaläggare |
|---|---|---|
| 06:23 | `app-9cc6a73f8ba4-a30dbbf5` | `source-ops-9cc6a73f8ba4` (06:26) |

| Ändring | Verkan |
|---|---|
| #194 | Prislistor med Willys byggs en tredjedel snabbare, med samma innehåll |
| #196 | En prislista i Stockholms storlek skrivs med 3,8 GB minne i stället för 6,5 |
| #197 | Varor från andra butiker än de valda sorteras bort innan de läses. Fem valda recept räknas snabbare, se [SCALE-PLAN](../../SCALE-PLAN.md) |

- Sidan var borta i 7 sekunder (06:23:23–06:23:30).
- Bevarat vid bytet: 961 sparade planer, 479 personliga lägen, 4 konton och 3 kvitton.
- Appen använde 1,2 GB minne efter starten. Servern hade 11,5 GB ledigt.
- Steget som skriver listorna i förväg stod stilla i omkring tio minuter. Behållarens 5 GB
  räckte inte till kravet på 4,5 GB ledigt, eftersom filcache från Lunds lista räknades som
  upptaget minne. Gränsen höjdes för hand till 7 GB. Rättas i #199.
- Alla sju köer startade igen efter bytet.
- Tillbaka vid behov: app `app-596f015dc0c9-1c9df06f`, schemaläggare `source-ops-596f015dc0c9`.
