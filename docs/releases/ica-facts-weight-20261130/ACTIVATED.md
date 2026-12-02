# Innehållsuppgifter via streckkod utan tidsgräns, ICA:s hyllnamn, "ca"-vikter

Ägarbeslut 2026-11-30 20:10 (svensk tid), efter genomgång av Gunnesbos blockerare
(61 av 2 979 recept kvalificerade med bara Maxi ICA Gunnesbo):
1. Låna innehållsuppgifter via streckkod; ingen tidsgräns (innehåll, inte priser).
2. Uppskattad vikt för "ca"-varor ska gälla alla varor i alla kedjor.
3. Godta ICA:s namnord; KRAV är ekologiskt.

## Ändringar
- Scheduler `source-ops-fd07d38ff8b8` (gren `claude/ica-partial-catalog`, `fd07d38`):
  Primat-rader med "ca"/"cirka" och kilopris × angiven vikt = pris blir
  `variable_weight_package` med uppskattad mängd (som Axfood/Coop/City Gross).
  Lund hade ~270, Malmö ~240 sådana ICA-varor utan mängd. Aktiverad 2026-11-30
  19:41 UTC; verkan vid nästa Primat-körning (Lund tor 2026-12-03 02:17 UTC,
  eller manuell körning med ägarens ja).
- App `app-081bb216a43c-fdd9cd01` (gren `release/ica-facts-weight-20261130`, `081bb21`,
  på aktiv `ba6c201`; primat.py följer med oanvänd i appen):
  - Ingen tidsgräns när uppgifter lånas via GTIN+förpackning, från Coops katalog
    eller granskade ingredienser (tidigare 7 dygn).
  - Märke som står i den andra varans namn räknas som samma tillverkare
    (Primat: "Svenskt smör", ICA-namn "… 82% Arla", Coop: "Arla"); annan
    märkesskillnad stoppar fortfarande (Milda/Milda Culinesse).
  - Receptidentiteter godtar ca, finmald, nyskördade, N-p, märke/ICA-etikett sist,
    KRAV/eko på baslivsmedel.
- Tester: test_ica_shelf_names_20261130 (nytt), test_ica_identity_regressions,
  test_coop_nutrition_facts, test_fishfree_meals (tidsregeln ändrad enligt beslut),
  test_personal_source_facts, test_primat_provider (nytt ca-test, rött utan ändring).
  test_complete_scope_incumbents: 2 fel fanns redan före ändringen.

## Mätning före släpp (aktivt Lund-underlag, bara Gunnesbo, gäst 3 middagar)
- Varor med innehållsuppgifter i Gunnesbo: 1 637 → 1 739 av 6 238.
- Kvalificerade recept: 61 → 63 (utan ca-vikterna, som kräver ny Primat-körning).
- Kvarvarande stopp: ICA:s egna märkesvaror utan förteckning (citronjuice,
  olivolja, spiskummin, tofu …), ingredienser med egna namnregler (smör
  "82% Arla"), ca-varor (nötfärs, purjolök, vitkål, paprika, ingefära) tills
  ny Primat-körning, linser m.fl. som katalogrundan inte nått.

## Driftsättning
Bygge och aktivering på servern (`/tmp/rel2/build.sh`, `activate.sh`; samma kod som
`beta_release.py`), underlag `/opt/smako/evidence/app-081bb216a43c-fdd9cd01{,-run}/`.
- Aktiverad 2026-11-30 19:59:58 UTC: bara appen bytt, prismanifest, monteringar och
  användardata bevarade (backup `/srv/smako/backups/20261130T194905Z`).
- `/ready` för 22350 och 21120 visar `app-081bb216a43c-fdd9cd01`.
- Livetest (gäst, bara Maxi ICA Gunnesbo, 3 middagar): plan skapad, 192,25 kr,
  en butik; Bakpotatis med svamp och feta, Raggmunk med varm kikärtsröra,
  Ugnsfalukorv med potatis och senap.
