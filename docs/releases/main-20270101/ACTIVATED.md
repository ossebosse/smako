# Betan: main-20270101, 1 januari 2027

Insamlingsdelen inom ägarens stående godkännande (26 december). Rättens storlekar (#243) kommer från
sessionen om butikskartan och följde med efter överenskommelse. Tider i UTC.

| Del | Version | Aktiverad |
|---|---|---|
| App | `app-098dbcb1477e-45898fef` | 10:35 |
| Schemaläggare | `source-ops-098dbcb1477e` | 10:40 |

Kodcommit `098dbcb1`, från `b36a0ffb2927`.

| Ändring | Verkan |
|---|---|
| #240, #241 | Granskade gränser för hur få varor som godtas i Coop Träkvista (`016195`) och Kristinedal (`075600`) |
| #242 | ICA-kön delar sparade omgångar i stället för att kopiera dem; kön får använda 30 GB i stället för 15 |
| #243 | Personen väljer rättens storlek, Enkel, Lagom eller Med allt, och ser priset för varje |
| #244 | Nästa omgång prislistor byggs direkt i stället för att vänta på nästa kvart |
| #245 | Ett Hemköpssortiment som lästes innan veckans nya kampanjer låg ute läses om samma dag |
| #246 | Gamla filer packas efter prislistorna, inte före |

- Släppet började när dagens 52 prislistor var klara (09:19), så ingen morgonhämtning stod still.
- Ekerö fick sin första prislista samma morgon och är kommun nummer 52, med 7 butiker på kartan.

## Prov

- De fem kontrollerna på #246 var gröna, och `main` hade samma innehåll som den provade grenen.
- Efter bytet: Lund, Malmö och Ekerö `ready`, rätt BUILD_ID, inga serverfel i loggen.
- Alla sju köer är på, ingen prislista är nekad och inga Coopbutiker väntar på granskning.
- Hemköp i Lund lästes om av sig självt direkt efter släppet, och Lunds lista byggdes om (11:17). Karhögstorg
  gick från 654 till 763 varor med kampanj och Brunnshög från 566 till 696, med veckans slutdatum 3 januari.

## Bevarat och återgång

- 1 047 sparade planer, 543 personliga lägen och 4 konton.
- Säkerhetskopia `/srv/smako/backups/20270101T101910Z`.
- Tillbaka vid behov: app `app-b36a0ffb2927-e61fe285`, schemaläggare `source-ops-b36a0ffb2927`.

## Att följa upp

- Den 2 januari mäts när prislistorna är klara med #244 och #246. Den 1 januari var de klara 10:19 svensk
  tid. Ägarens mål är klockan 9–10.
- Träkvista och Kristinedal provas igen av kön.
- Salem får sin första prislista när ICA-butiken `1004689` är färdigläst, omkring 2–3 januari.
