# Betan: main-20261231b, 31 december 2026 på eftermiddagen

Inom ägarens stående godkännande för insamlingsplanen (26 december). Tider i UTC.

| Del | Version | Aktiverad |
|---|---|---|
| App | `app-fbf10c89d9d0-1977f525` | 14:41 |
| Schemaläggare | `source-ops-fbf10c89d9d0` | 14:46 |

| Ändring | Verkan |
|---|---|
| #231 | En full mapp städas innan kedjan ställs att vänta |
| #232 | Nästa prislista byggs medan den förra läses in |
| #233 | En ICA-butik som saknades i ICA:s register provas igen när den finns där |
| #234 | Lidls butikslista läses en gång i stället för en gång per kommun |
| #231, #235 | Granskade gränser för hur få varor som godtas i Kolla, Byske, Burträsk, Jörn och Lövånger |

- Släppet gjordes när dagens 51 prislistor var klara, så ingen morgonhämtning stod still.
- Sidan var borta under en halv minut vid bytet och svarade sedan på 0,08–0,15 s.
- Bevarat: 1 044 sparade planer, 542 personliga lägen, 4 konton och 3 kvitton.
- Alla sju köer är på, och ingen prislista är nekad.
- Tillbaka vid behov: app `app-9cab64c8dd3b-5655b6a8`, schemaläggare `source-ops-9cab64c8dd3b`.

## Att följa upp

- Den 1 januari mäts när dagens hämtningar och prislistor är klara. Ägarens mål är klockan 9–10.
- Västerhaninge, Kolla, Byske, Burträsk, Jörn och Lövånger provas igen efter de Coop-nätbutiker som
  ännu inte har lästs en första gång.
- #236 (butiker intill en gräns inne i kommunen) slogs ihop efter bygget och följer med nästa släpp.
