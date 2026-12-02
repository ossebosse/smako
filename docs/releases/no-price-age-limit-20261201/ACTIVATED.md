# Ingen hård prisåldersgräns och prislistor upp till 500 MB

Ägarbeslut 2026-12-01 (svensk tid):
- 11:53 "Ta bort 14 dagars gränser helt. Enbart ha en varning. … ha datan där är
  bättre än ingen data om uppdateringen skulle hänga sig en period."
- 12:15 "Dubbla gränsen sedan aktivera" (prislistans storleksgräns 250 → 500 MB;
  Malmö var ~243 MB).

## Ändring (PR #116, gren `claude/no-price-age-limit`)

- `f32d4c4` Dokumentation och test: `MAX_PRICE_AGE_HOURS=87600` (10 år) godtas;
  ICA-katalograder används då oavsett ålder. Ingen kodändring behövs för åldern.
- `d4d7876` `grocery_data/.../prepared_universe_activation.py`: 500 MB (scheduler).
- `131c22a` Appen skickar 500 MB uttryckligen (`price_list_limits.py`), eftersom
  appbildens egen grocery-kopia har 250 MB som standard.
- Appsläppet byggdes från `release/price-limits-20261201` (`a65a79b`) = aktiv app
  `fde5615` + `131c22a`.

## Driftsättning (2026-12-01, UTC)

- Scheduler-paket `smako-source-ops-131c22a47fb1.zip` (`a80eb67d…`), bas `cb4e518`
  (bild `sha256:46751375…`), förälder `9fa7c14`; en fil
  (`prepared_universe_activation.py` `52acd724…`). Bygge utan nätverk
  `sha256:e1cfe9ec…`, bildkonfiguration = `IMAGE-CONFIG.json`, import OK.
  Override `source-ops-131c22a47fb1.json`: image, BUILD_ID, katalogvariablerna
  oförändrade, `MAX_PRICE_AGE_HOURS=87600`, `OWN_GROCERY_MAX_AGE_HOURS=87600`,
  `PRICE_AGE_WARNING_HOURS=240`. Compose-diff: bara dessa. Bytt 12:30:07, inget
  insamlingsjobb igång.
- App `app-a65a79b891dc-1dd59ab4` (paket `1dd59ab4…`, tre filer), `beta_release`
  prepare lokalt, bygge och aktivering på servern (samma arbetskod, frånkopplat),
  underlag `/opt/smako/evidence/app-a65a79b891dc-1dd59ab4{,-run}/`.
  App-override `price-age-none-20261201.json` (samma tre åldersvärden) lades i
  `/opt/smako/compose` före aktiveringen (tidigare wrapper sparad i underlaget).
- Första aktiveringen 11:55–12:04 bytte appen men stoppades i efterkontrollen
  ("environment changed beyond build", eftersom åldersvärdena ändrades samtidigt)
  och rullades tillbaka till `app-fde5615867ba-aa0786d4`, som startade med de nya
  åldersvärdena. Andra aktiveringen (efter en "Planner CPU active"-väntan)
  **aktiverad 12:29**: bara image och BUILD_ID ändrade, mounts och prismanifest
  bevarade, alla rader bevarade, backup `/srv/smako/backups/20261201T121520Z`.
- `/ready` 22350 och 21120: `ready`, `app-a65a79b891dc-1dd59ab4`.

## Kvar

- Malmös prislista stoppades 10:37 med ValueError i kandidatkontrollen (rad 178,
  storlek) trots rapporterade ~243 MB; med 500 MB bör nästa bygge gå igenom. Följ
  nästa Malmö-körning.
- Servern har lite ledigt minne (~3 GB, ingen swap); större prislistor ökar appens
  minne.

## Återställning

App: `/opt/smako/compose` från `compose-wrapper.before-price-age-none` och utan
`app-a65a79b891dc-1dd59ab4.json` ger `app-fde5615867ba-aa0786d4` med 336 h.
Scheduler: compose utan `source-ops-131c22a47fb1.json` ger `source-ops-cb4e518316ce`.
