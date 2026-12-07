# QA 2026-12-02: start som aldrig svarar, okända varor, Lunds prisbygge

Ägarbeslut 2026-12-02 15:01 (svensk tid): "Yes do it" (aktivera rättningarna från
QA-rapporten, projektdokumentet `claude/qa-beta-20261202.md`).

## Ändringar

- `8050e99` (gren `claude/qa-fixes-20261202`):
  - `backend/app/static/next/core.js`: starten av en plan ger upp efter 20 s och
    varje avläsning efter 15 s. Starten skickar `X-Request-ID`; vid timeout frågar
    sidan `/api/plan-job-requests/{id}` innan den visar "Smako svarar inte just nu".
    Rutan "Hittade ingen vara för …" läser `S.plan.plan.personal` (läste fel sökväg
    och syntes aldrig). Ett ord utan generisk vara, produkt eller vanlig mängd ger
    "Vi hittar ingen vara som heter ”…” i butikerna".
  - `backend/app/services/production_price_universe_build.py` (scheduler):
    `_load_external_cache` lämnar ute en behörig Primat-butik som senast sågs före
    cachens fångsttid och som cachen aldrig haft (loggas). En butik som setts efter
    fångsten stoppar fortfarande bygget.
- `88eab1f`: `core.js?v=20261202` i `a.html` och `b.html`, så att webbläsare hämtar
  den nya filen (statiska filer har bara ETag/Last-Modified).

Tester: 6 nya browsertester (A och B) och 1 nytt byggtest; alla faller utan sin
rättning. `test_trial_interfaces_browser.py`, `test_trial_interfaces.py`,
`test_production_primat_refresh.py`, `test_production_price_universe_build.py`
och `test_price_max_age_setting.py` gröna. `test_ui_language.py` faller redan på
main ("giltig" i `mine.js`).

## Orsak till Lunds fel

Sedan `MAX_PRICE_AGE_HOURS=87600` (2026-12-01) är ICA 1004409 (senast sedd
2026-09-23) behörig i Lund, men Primat-cachen (fångad 2026-11-23 15:45) har bara
1088004. Varje daily_refresh från 2026-12-01 12:50 UTC stoppade på
"external cache does not equal the complete eligible context scope" (incident
`pipeline-c8a55587…`, 74 gånger till 11:37 UTC). Refreshen startades om var
15:e minut och tog en kärna i 5–7 min varje gång. Lund planerade på underlaget
från 2026-12-01 08:46.

## Driftsättning (2026-12-02, UTC)

Körd från ägarens dator (Claude, device-skal), arbetare frånkopplade på servern
eftersom skalets anrop stoppas efter 3 min.

- **Scheduler** `source-ops-8050e99d07b4`: `build_source_patch.py --primat-refresh`,
  bas `131c22a` (bild `sha256:e1cfe9ec…`, runtimefilen hade exakt Git-hashen
  `8caf00ad…`), förälder `9fa7c14`. Paket `cb48c76a…`, en fil (`5dac32a1…`). Bygge
  utan nätverk `sha256:75d03088…`; bildkonfiguration = `IMAGE-CONFIG.json`, import
  i `--network none --read-only` OK. Override `source-ops-8050e99d07b4.json`: kopia
  av `source-ops-131c22a47fb1.json` med ny image och BUILD_ID (övriga variabler
  oförändrade). Compose-diff: bara image och BUILD_ID. Argumentlista
  `/opt/smako/evidence/compose-args-source-ops-8050e99d07b4`. Bytt 14:45:30, inget
  jobb igång (backup `20261202T142607Z` från appaktiveringen strax före).
- **App 1** `app-4e4869089dfd-6bc576c8` (gren `release/qa-fixes-20261202` = aktiv
  `a65a79b` + core.js), en fil (`04577063…` → `788748ca…`). Aktiverad 14:38:29,
  backup `20261202T142607Z`, bara image och BUILD_ID ändrade, rader bevarade
  (796 planrevisioner, 349 privata tillstånd, 4 konton).
- **App 2** `app-6cf13eacd2ce-02b3ab2b` (`6cf13ea`, a.html/b.html). Behövdes eftersom
  webbläsaren fortsatte använda `core.js?v=20261125b` från cache. Aktiverad
  15:05:30, backup `20261202T145653Z`, samma kontroller.
- `/ready` 22350 och 21120: `ready`, `app-6cf13eacd2ce-02b3ab2b`.
- Lagringsunderhåll före/efter båda appstegen: `complete`.

Not: `build` från `beta_release.py` avbröts lokalt av skalets tidsgräns medan
servern byggde vidare; `build.json` togs från serverns `candidates.json` (samma
objekt som arbetaren skriver ut). Aktiveringen kördes med samma kod som
`beta_release.py activate` genererar (`CONFIG` + arbetarfilerna), startad med
nohup på servern; lagringsunderhållet kördes lokalt före och efter.

## Kontroll efteråt

- Live i UI A: "xyzqq" ger "Vi hittar ingen vara som heter ”xyzqq” i butikerna";
  en lista med xyzqq visar "Hittade ingen vara för xyzqq. Resten av listan är
  räknad." i Handla. Testvarorna togs bort ur gästlistan efteråt.
- Lunds refresh 15:17: loggen visar "left out 1 eligible Primat context(s) …
  primat:ica:1004409" och bygget gick förbi punkten där det tidigare stoppade.
  Refreshen blev klar 15:37:07 med exit 0 (`complete`, ett bygge, 1 169 s).
  Nytt underlag Lund `price-universe:…d64d8954610e` (byggt 15:22, aktiverat
  15:35:51, 2 535 varor, 24 butiker); `/ready` 22350 visar det. Därmed slutar
  omstarterna var 15:e minut.
- Planprov via API efteråt (gäst, 3 middagar, 2 portioner, blandat): Lund 56 s och
  Malmö 51 s, båda klara.

## Kvar

- Planer ligger fortfarande nära 60-sekundersgränsen i Malmö (se QA-rapporten:
  minne för parallella kontrollprocesser, starten som blockerar händelseloopen,
  kvalificeringscachen). Inget av det ändrades här.
- ICA 1004409 i Lund kommer med först när Primat-cachen fångas om med den butiken.

## Återställning

App: wrappern utan `app-6cf13eacd2ce-02b3ab2b.json` ger `app-4e4869089dfd-6bc576c8`;
utan även `app-4e4869089dfd-6bc576c8.json` ger `app-a65a79b891dc-1dd59ab4`
(underlag `/opt/smako/evidence/<release>/compose-wrapper.before`).
Scheduler: argumentlistan `compose-args-source-ops-131c22a47fb1` ger
`source-ops-131c22a47fb1` (`sha256:e1cfe9ec…`).
