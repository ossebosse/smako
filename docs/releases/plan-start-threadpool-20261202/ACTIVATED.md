# Planstartens förberedelse i en tråd (2026-12-02)

Ägarbeslut 2026-12-02 18:18 (svensk tid): "Yes go ahead" (nästa steg i QA-rapporten)
och lov att slå ihop till main.

## Ändring

`a01adc1` (main) / `d7e8507` (release): `backend/app/api/plan.py`. Förberedelsen av en
planstart (`_production_consumer_request`, `_prepare_complete_request`,
`_consumer_request`, `_assert_offline_ready`) och `_job_request_key` körs med
`asyncio.to_thread` i stället för i händelseloopen. Nytt test i
`test_plan_jobs.py`: en annan förfrågan svarar medan en start förbereds (väntade
hela 5 s utan rättningen).

`test_plan_jobs.py::test_async_plan_returns_before_work_finishes_and_preserves_failure`
faller redan på main ('estimated' == 'exact', ägarbeslutet 2026-11-25).

## Main

Main snabbspolad 9fa7c14 → 80f5ddf (sammanslagning av `claude/ica-offers-twice-weekly`,
`claude/no-price-age-limit` och `claude/qa-fixes-20261202`, som alla redan körs på
betan) → a01adc1. `grocery_data/tests`: samma 5 fel före och efter (kräver riktiga
källfiler).

## Driftsättning (UTC)

App `app-d7e85078e138-3e9d3ec8` från `release/plan-start-threadpool-20261202`
(= aktiva `6cf13ea` + plan.py), en fil (före = Git-blob på `6cf13ea`). Bygge utan
nätverk `sha256:1fedda35…`, import OK. Aktiverad 17:57:53, backup
`20261202T174355Z`, bara image och BUILD_ID ändrade, rader bevarade (799
planrevisioner, 351 privata tillstånd, 4 konton). `/ready` Lund och Malmö `ready`.
Arbetarna kördes frånkopplade på servern som i `docs/releases/qa-fixes-20261202`.

## Mätning efteråt (gäst, Malmö, 3 middagar × 2, blandat, asynkron start)

| Läge | Klara | Total | Motor (kvalificering / veckosökning) | POST | Sidladdning under planer |
|---|---|---|---|---|---|
| En i taget, 4 planer | 4/4 | 23–29 s | 16–17 s (15 / 5) | 1,0 s | median 0,40 s, p95 0,45 s |
| En till, senare | 1/1 | 36 s | 27 s (22 / 12) | 2,6 s | max 0,49 s |
| Tre samtidigt, 2 omgångar | 2/6 | 43–73 s | 29–43 s för de klara | 1,0–5,9 s | median 0,56 s, p95 2,4 s, max 7,9 s |

Före (QA-passet på morgonen): 36–57 s för de klara, 3 av 5 misslyckade, POST 3,5 s,
sidladdningar 3,5–9,4 s och en timeout på 30 s under planer.

Vid tre samtidiga planer beviljas varje plan 0–2 kvalificeringsprocesser
(`planner_workers ... granted=0..1`, 2,5–4 GB ledigt minne). En omgång direkt
efter en sådan körning gav också tre starter som inte svarade på 90 s; det
upprepades inte i nästa omgång och orsaken är okänd (ingen profilering).

## Kvar

Samtidiga planer: minne och kärnor räcker inte för tre nya gästplaner i Malmö
inom 60 s. Alternativ: mer minne, eller prov med `SMAKO_WARM_PLAN_PROCESSES=0`
(miljöändring, kräver ett eget byte; appflödet ändrar bara image och BUILD_ID).
