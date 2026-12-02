# ICA Gunnesbo: katalograderna används före hel runda; Lunds Primat-steg går igen

Aktiverad 2026-11-29 07:22–08:00 UTC (scheduler). Ägarens begäran samma morgon:
"Titta om de flesta grundläggande varor finns i Gunnesbo, och om det löses så
att matplaneraren kan använda dem."

## Orsaker

- Bara ICA i Lund (Gunnesbo inräknad) gav ingen matplan: 2–3 av 2 979 recept
  kvalificerade (kyckling, salt, morot, lax, fläskfärs … "hittas inte").
- Gunnesbos priser kom från nattens 148 Primat-sökningar; ~1 400 av 3 416
  varor saknade förpackningsstorlek. Den dagliga ICA-katalogen hade redan
  5 782 matvaror med förpackning för Gunnesbo men användes först när en hel
  runda över alla fem butiker är klar.
- Lunds Primat-steg har fallerat sedan 2026-11-26: Clemenstorget förlorade full
  katalog och lämnades ute (`lkg_expired`) 11-24; nästa körning krävde att
  föregående cache täckte den och stoppade ("LKG does not cover every failed
  exact context"). Gunnesbos priser (2026-11-24) hade fallit bort 2026-12-08.
- Katalogradernas visningsnamn bär storlek och varumärke ("Kycklingfilé Fryst
  1kg Kronfågel"); receptmatchningen läser hyllnamnet ("Kycklingfilé Fryst").

## Ändring (gren `claude/ica-partial-catalog`, ej sammanslagen med main)

- `f254743` `PRIMAT_ICA_CATALOG_PARTIAL=with_searches`: katalograder inom
  prisåldern läggs till sökningarna före hel runda; katalograden ersätter den
  sökta kopian av samma vara. `only`: bara katalogen (manuell körning).
- `cfcfe35` En misslyckad Primat-butik som förra cachen redan lämnat ute och
  vars identitet är äldre än gränsen förblir ute i stället för att stoppa staden.
- `b13dbce`, `34d6395` Katalograden tolkas med fullt namn (storleken är
  förpackningsbevis) och får sedan hyllnamnet från produktuppslaget.

## Driftsättning

Scheduler `source-ops-34d6395f4833` (`sha256:0743470e3ff8…`) via
`source-ops-f254743cbc2a`, `-cfcfe3595662`, `-b13dbce7c397`; varje steg med
`build_source_patch.py --primat-refresh` på föregående aktiva bild, bygge utan
nätverk, filhashar och import kontrollerade, compose-diff endast image/BUILD_ID
(+ `PRIMAT_ICA_CATALOG_PARTIAL=with_searches` i första), inget jobb igång vid byte.
Overrides `/opt/smako/overrides/source-ops-{f254743cbc2a,cfcfe3595662,b13dbce7c397,34d6395f4833}.json`.

## Prov (torrkörning, inget aktiverat)

- Lund Primat, katalogläge, mot aktiv LKG: PASS, 1 anrop, Gunnesbo 5 782 varor
  (4 790 med storlek i g/ml), Clemenstorget `lkg_expired`.
- Planeraren (appens kod, bara Gunnesbo, gäst 2 portioner): 57 recept
  kvalificerade (tidigare 2); 3 middagar 207,02 kr, 5 middagar 335,12 kr.

## Effekt

Nästa schemalagda Primat-körning för Lund 2026-11-30 02:17 UTC (sökningar +
katalograder), därefter nytt prisunderlag. Appens rättade felmeddelande
("Vi hittar inte varor … Välj fler butiker") följer med nästa appsläpp.

## Återställning

Compose utan de fyra overrides ovan ger `source-ops-00e68d1aa835`.
