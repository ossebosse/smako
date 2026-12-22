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
