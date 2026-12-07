# Prisuppdateringen går först (2026-12-05)

Ägarbeslut 2026-12-05: "Yes go ahead". Appen ska hålla tillbaka sin
uppvärmning och sina extra kärnor medan en prisuppdatering körs, så att
minnet inte tar slut. Själva uppdateringen och schemaläggaren är oförändrade.

## Vad som hände 2026-12-05 (UTC)

- **05:47–07:02:** en schemalagd körning (`run_daily_refresh.py`) höll
  driftlåset. Lund gick 05:47–06:04 och Malmö 06:05–07:02.
  Malmöprocessen (`grocery_data daily-refresh`) växte till 5,9 GB och gick på
  en full kärna.
- **06:05:** appen laddade om Lund (`load_file_and_activate`). Förberedelsen
  av produktfakta efter omladdningen rapporterade aldrig klart.
- **06:10–06:30:** använt minne steg från 8,4 till 13,7 GB, och ledigt minne
  föll till 170 MB (sar). Sidcachen pressades ut: 117 större sidfel per sekund
  och 29 % väntan på disk.
- **06:26–06:38:** loopvakten skrev stopp på 2–39 s. Även att skriva en
  loggrad tog sekunder.
- **06:38:24:** appen avslutades normalt (exitkod 0, inte OOM) och startades
  om av `restart: unless-stopped`. Vad som skickade stoppsignalen syns inte:
  systemjournalen kräver administratörsrättigheter. Både Lund och Malmö var
  uppvärmda 06:45.
- **Tidigare dagar:** ledigt minne under 1 GB också 2 december (07:10–07:30
  CET) och 4 december (06:20–06:40 CET), utan omstart.
- Med 4 GB ledigt fick de extra kärnorna 1–3 av 6 i receptprövningen
  (`planner_workers granted=1..3`), mot 5–6 kvällen före.

## Ändring

Main `8abee9c`, `refresh_activity.py`:
- **Hur appen ser uppdateringen:** appen tar aldrig driftlåset. Den letar
  efter låsfilerna i `/proc/locks`. Okänt räknas som "kör inte".
- **Uppvärmningen** (näring och valen som används) väntar så länge
  uppdateringen kör, högst 3 timmar. Valen som används kontrolleras också
  före varje val.
- **Extra arbetsprocesser** räknar 6 GB som upptagna
  (`SMAKO_REFRESH_RESERVE_MB`). Varje plans egen process påverkas inte.
- **Avstängning:** `SMAKO_REFRESH_AWARE=0`.

Tester: `test_refresh_activity.py` (8), plus processerna, valen som används
och näringen. 60 passerade på Linux, varav ett med ett riktigt `flock`.
Ruff rent.

## Driftsättning

Releasegren `release/plan-stalls-20261204` med `da763f3` (cherry-pick).
Kontroll före aktivering: paketet kördes med `--network none --read-only`
mot serverns riktiga låsmapp. Det svarade "kör inte" (ingen uppdatering
pågick), och för ett lås som kontrollen själv tog svarade det "kör" och
sedan "kör inte".

| Tid | App |
|---|---|
| 07:34:36 | `app-da763f374037-35cb42bc` |

Rader bevarade: 835 planrevisioner, 387 privata tillstånd, 4 konton.
Lagringsstädningen efter aktiveringen: `complete`.

Tillbaka till föregående: `app-698ba2341dea-44d18e50`.

## Kvar

- Nästa morgons uppdatering visar om det räcker. Ledigt minne och omstarter
  följs upp med `sar -r` och appens logg (`refresh_reserve_mb` i
  `planner_workers`).
- Uppdateringsprocessens egna 6 GB är oförändrade. Att minska den är en
  separat ändring i insamlingen.
