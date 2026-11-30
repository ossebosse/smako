# En Hemköp = en butik; tydligare stoppmeddelanden (app) + manuell Lund-uppdatering

Ägarens ja 2026-11-30 17:07 (svensk tid): "aktivera, släpp och kör gunnesbo".

## Orsak
- Hemköp Karhögstorg ensam (1 butik, nötfärs i egna varor): varje meny stoppades
  i butikstaket. Hemköps nätkatalog och butikens egna kampanjer är två
  priskontexter för samma butik; nötfärs var billigast i kampanjen och taket 1
  räknade kontexterna som två butiker. Felet visades som "Vi saknar
  näringsuppgifter …".
- Övriga kedjor har en kontext per butik (genomgång av 76 butiker i Lund/Malmö);
  bara Hemköps sex butiker med både katalog och kampanj berörs.

## Ändring (gren `release/one-shop-20261130` på `fded9fa7`)
- `82bad17` (= `2b83e80` på `claude/one-shop-one-store`): när alla valda butiker
  ryms under taket täcker taket alla deras priskontexter.
- `ba6c201` felmeddelanden: "Vi hittar inte varor till recepten …" (från `25cbf48`)
  och nytt "Vi kan inte handla allt du behöver i de valda butikerna …" för
  butikstaket.
- Tester: `test_stora_coop_stand_in.py`, `test_plain_blocked_messages.py`,
  `test_personal_planning_v2.py` gröna; nya testet rött utan rättningen.

## Driftsättning
- Paket `app-ba6c201662cb-0d5629f0`, en fil (`personal_planner.py`), bas
  `sha256:04d0b887…` = aktiv app; kandidat `sha256:469c5deba474…`, 1 490
  övriga runtimefiler oförändrade, importkontroll OK.
- Första `activate` från klienten (16:40 UTC): klientanslutningen bröts efter
  bytet; arbetsprocessen rullade själv tillbaka till `app-fded9fa7277b` (klar
  17:07 UTC, inga data ändrade, backup `20261130T164047Z`). Den nya appen tog
  15 min att stoppa vid återställningen.
- Andra `activate` kördes på servern (`setsid`, samma kod som
  `beta_release.py activate`, CONFIG från review.json + build.json) med
  retention före/efter. Första serverförsöket 17:12 stoppades före bytet
  ("Planner CPU active", appen värmdes efter återställningen); andra
  försöket **aktiverat 2026-11-30 17:33:47 UTC**: endast app-image och
  BUILD_ID ändrade, mounts och prismanifest bevarade, alla tidigare rader
  bevarade (bl.a. 778 planrevisioner, 334 profiler, 4 konton), backup
  `/srv/smako/backups/20261130T172237Z`, retention efter OK. Underlag:
  `/opt/smako/evidence/app-ba6c201662cb-0d5629f0{,-activate-run}/`.
- Lund och Malmö `/ready`: `app-ba6c201662cb-0d5629f0`.

## Prov efter aktivering (gäst, 1 middag)
- Bara Hemköp Karhögstorg, tak 1, nötfärs 350 g i egna varor: plan 141,42 kr,
  allt på Hemköp Lund Karhögstorg (före: "Vi saknar näringsuppgifter …").
- Bara Hemköp Dalby: "Vi hittar inte varor till recepten i de valda butikerna
  (till exempel ströbröd, g). Välj fler butiker. … Vi har bara kampanjpriser …"

## Kvar
- Grenarna `release/one-shop-20261130`, `claude/one-shop-one-store` och
  `claude/ica-partial-catalog` är inte sammanslagna med main.
- Nästa apprelease: basera på `ba6c201` (aktiv app).
- Appen tog 15 min att stoppa vid återställningen och ~3,5 min till ready
  efter start; `activate` väntar 240 s per stad på ready.

## Manuell Lund-uppdatering (Gunnesbo)
- 16:07 UTC, Primat-steget tvingat förfallet, `PRIMAT_ICA_CATALOG_PARTIAL=only`
  (1 anrop; dagens kvot förbrukad av katalogjobbet). Cache aktiverad 16:09
  (Gunnesbo, tid 2026-11-23 15:45), prisunderlag Lund aktiverat 16:27 UTC
  (bygge 1 199 s). Prov: bara Maxi ICA Gunnesbo, gäst 3 middagar: 192,50 kr.
