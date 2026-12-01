# ICA-erbjudanden mån/tors i katalogjobbet; manuell Lund-uppdatering (Gunnesbo)

Ägarens ja 2026-12-01 09:10 (svensk tid): "Kör den och aktivera #115 på servern."

## Orsak

- Katalogjobbet (`run_primat_ica_catalog.py`, 07:37) läste erbjudandena varje dag:
  6 000–7 800 av 20 000 rader (35–40 %). Rundan som började 2026-11-23 var efter
  8 dygn ungefär 43 % klar (andel av erbjudandevarornas produkt-id under markören
  `2130277`), med 8 500–12 900 rader per butik.
- 2026-11-28 saknas i `runs`; statusfilen skrevs över av 29/11. Servern hade en
  OOM-kill (python, 4,3 GB, uid 10001) 06:07 UTC samma morgon. Orsaken till att
  katalogsteget uteblev går inte att bekräfta i efterhand.
- Ca-varorna (ingefära, purjolök, paprika, vitkål, nötfärs) fanns redan i
  katalogen för Gunnesbo men tolkades med ca-vikt först efter en ny Primat-körning.

## Ändring (PR #115, gren `claude/ica-offers-twice-weekly`, `cb4e518`)

- `PRIMAT_ICA_CATALOG_OFFER_DAYS` (standard `Mon,Thu`): erbjudandepass mån/tors,
  annars bara om förra fullständiga passet är äldre än 84 h eller ett pass som
  kvoten avbröt ska slutföras.
- Senaste misslyckade körning sparas i katalogen (`last_failed_at`,
  `last_failed_error`) och syns i statusfilen även efter nästa lyckade.
- Låset släpps om klienten inte kan skapas.

## Driftsättning

- Paket `smako-source-ops-cb4e518316ce.zip` (`497f189c…`), `build_source_patch.py
  --primat-refresh`, bas `fd07d38` / förälder `9fa7c14`, på aktiv bild
  `sha256:92e50d0b…` (`smako-scheduler:source-ops-fd07d38ff8b8`); runtimefilerna
  i basbilden hade exakt `fd07d38`:s hashar. Bygge utan nätverk:
  `sha256:46751375bf55…`. Bildkonfiguration = `IMAGE-CONFIG.json`, filhashar
  `7c1b51b4…`, `29d5b60b…`, import i `--network none --read-only` OK.
- Override `/opt/smako/overrides/source-ops-cb4e518316ce.json`: image, BUILD_ID,
  `PRIMAT_ICA_CATALOG_PARTIAL=with_searches` (oförändrat),
  `PRIMAT_ICA_CATALOG_OFFER_DAYS=Mon,Thu`. Compose-diff för scheduler: endast
  dessa. Argumentlistan sparad i `/opt/smako/evidence/compose-args-source-ops-cb4e518316ce`.
- Backup `20261201T081427Z` klar 08:24:38 UTC. Scheduler återskapad 08:25:30 UTC,
  inget jobb igång vid bytet; cron har backup, katalog och efterfrågestyrd refresh.

## Manuell Lund-uppdatering

- 08:27 UTC, `manual-lund-primat-20261201.py` (samma som `-20261130b`, plus
  `PRIMAT_ICA_CATALOG_PARTIAL=only`): Primat-steget tvingat förfallet, bara
  katalograderna (1 anrop).
- Första försöket 08:26 stoppades av driftlåset (schedulerns lagringsunderhåll vid
  start); andra 08:27:28 UTC. Primat 1 anrop (28 s), prisbygge 1 191 s.
  Prisunderlag Lund `price-universe:a8f8120c…` aktiverat 08:46:49 UTC
  (2 536 varor, äldsta basobservation 2026-11-23 15:45). Runner `degraded`
  (exit 2): appen svarade inte på omladdningen (`app_unavailable`), men `/ready`
  för 22350 visar därefter samma underlag. Samma utfall som 2026-11-30.
- Underlaget har 2 495 `variable_weight_package`-poster; ingefära, purjolök,
  paprika, vitkål och nötfärs förekommer med uppskattad vikt. Planeringsprov
  gjordes inte (≈ 3 GB ledigt minne på servern).

## Återställning

Compose utan `source-ops-cb4e518316ce.json` ger `source-ops-fd07d38ff8b8`
(`sha256:92e50d0b…`).
