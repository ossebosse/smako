# Betan: alla kampanjer syns på kartan, 2026-12-22

Ägaren godkände 2026-12-22 att #123 slås ihop och släpps, och 2026-12-21 att
#121 och #122 släpps till betan.

- Main `99877f8`, CI grön för #123 (run 51057322924). App
  `app-99877f86fef7-76841765` (`sha256:dad81e5e…`), `beta_release.py prepare
  --whole-files --from-commit c195a22`, 22 filer. Appen kör `main`.
- Aktiverad 2026-12-22 13:47:16 UTC. 930 planversioner, 4 konton och 3 kvitton
  bevarade.
- Schemaläggaren är orörd (`source-ops-ac571f531bfc`). Den har ännu inte koden från
  #121 och #122. Coops tillåtna nätbutiker är fortfarande bara 730400.
- Första aktiveringsförsöket avbröts under säkerhetskopian, eftersom det lokala
  kommandot hade en tidsgräns på 560 s. Serverns jobb stoppades ordnat före bytet,
  låset släpptes och ingenting ändrades. Kör aktiveringen utan tidsgräns:
  säkerhetskopian tar ca 15 minuter.

## Kontroll efter bytet

- Båda kommunerna `ready` med rätt BUILD_ID, `map.js?v=20261222-kampanjer`.
- Hemköp Brunnshög 643 kampanjer och alla skickade (tidigare högst 80 utan
  recept), ICA Clemenstorget 99 och alla på kartnålen (tidigare 1).
- Kampanjernas recept var klara ca 7 minuter efter bytet: 271 i Lund, 575 i Malmö.
- Appen använde 5,1 GB efter 10 minuter (7,4 GB före bytet, efter två dygn).

Återställning: `app-c195a22d5bd9-e060e1fd`.

## Samma dag

- 2026-12-21 19:43 UTC: ICA-katalogjobbet hämtar bara butiker med postort Stockholm,
  utan Primats erbjudandepass (`overrides/ica-stockholm-catalog-20261221.json`,
  ägarbeslut). Första körningen 22 dec: 18 800 rader i 15 butiker. Återställning:
  schemaläggaren utan den filen.
- Reläversion `00e09e1d77af` är installerad. Uppgiften pekar kvar på
  `e4b4cc219317` tills ägaren kör bytet som administratör.

## Kväll: förslag i Matplan (Alternativ C) och ny schemaläggare

| Del | Bygge | Main | Aktiverad (UTC) |
|---|---|---|---|
| App | `app-6ee147a9477c-b6296b8d` (`sha256:f71f8aaa…`) | `6ee147a` (#124) | 14:47 |
| Schemaläggare | `source-ops-6ee147a9477c` (`sha256:45896ae9…`) | `6ee147a` på `source-ops-ac571f531bfc` | ca 15:27 |

- Förslagen prövade på betan i Lund: tre rätter tillagda, ca-priset lika med
  planens exakta pris på öret (51,61, 62,88 och 41,61 kr). Ett tillägg nådde
  tidsgränsen medan appen värmde upp efter omstarten; samma rätt gick sedan på
  högst 10 s.
- Schemaläggaren: 16 filer, `--coop-syd-base`, bas
  `release/scheduler-base-20261222` (serverns egna två providerfiler).
  Paketeraren tar nu med `own.py` och utelämnar `.ps1` (gren
  `scheduler-package-webshops`).
- Provbygge av Lund med den nya bilden (4 GB tak, inget nätverk, skrivskyddade
  data): exakt samma pris-ID som den aktiva listan (`79b0514e…`), 64 940 varor,
  1,4 GB, 24 min.
- Compose-skillnad: bara bild, BUILD_ID och `PRICE_BASE_COLLECTION_DAYS=Mon,Thu`.
  Måndagsrytmen är **inte** påslagen, se nedan.
- Återställning: appen `app-99877f86fef7-76841765`; schemaläggaren
  `compose-args-ica-stockholm-catalog-20261221`.

## Öppet: Hemköp Karhögstorg utan veckans kampanjer

Måndagens hämtning av 4123 avbröts efter 85 anrop (`ConnectorFetchError`, inget
felsvar sparat). Omförsöket var satt till 04:00 UTC men Malmö höll driftlåset
tills fönstret var slut. Listan är från 17 december och dess vanliga kampanjer
gick ut den 20:e. Hemköps och de stora Willys-butikernas kampanjer ligger i
sortimentet, så med bas bara på måndag blir en misslyckad måndag en hel vecka
utan kampanjer. Väntar på ägarens beslut om omförsök natten mot torsdag.
