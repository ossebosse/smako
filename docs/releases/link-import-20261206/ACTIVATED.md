# Recept från en länk (2026-12-06)

Ägarbeslut 2026-12-06: "make every recipe pass through Smako when added even
tho not every ingredient is resolved. Just list them in the shop list as
unknown price etc. And have a note on it so user know it right after
importing a recipe to Smako. Merge and push and activate".

## Ändringar

PR #117 (`recipe-link-import`), main `fcdf746`. Se
[LINK-IMPORT.md](../../recipes/LINK-IMPORT.md).

- Ett recept från en tillåten receptsida (ICA, Arla, Köket, Coop, Tasteline,
  Recepten.se, Zeta, Mathem) läses in i dialogen **Redigera recept**: namn,
  portioner och ingredienser. Tillagningen länkas till sidan.
- Granskade namn, omräkning från dl/msk/tsk/st till gram och åtta granskade
  omgångar varor som ägaren godkänt
  (`owner-approved-products-20261205.json`).
- **Okänt pris.** Ett recept från en länk läggs alltid till. Rader utan
  mängd sparas i `Recipe.unpriced`. En vara som ingen vald butik säljer hoppas
  över i stället för att stoppa planen. Båda står på planens kort direkt
  efter sparandet ("Okänt pris: …") och sist i inköpslistan under
  **Okänt pris – köp själv**. Totalen räknas utan dem. Kost, allergi och Ät
  inte stoppar som förut, och egna recept utan länk är oförändrade.
- Receptcachens nyckel tar med länken och raderna med okänt pris (`8b64e5b`).
  Nya versioner av personal.js/css och next/core.js, service worker
  `shell-v50`.

## Driftsättning (UTC)

Releasegren `release/link-import-20261206` är den aktiva `da763f3` plus PR:ns
appändringar (`12780f8`, utan konflikter) och cachenyckeln (`fd419d6`). Main
har 118 commits som inte är aktiva (bland annat grocery- och deploy-ändringar).
De ingår inte här.

- `prepare --from-commit da763f3`: 19 appfiler, alla identiska med Git.
- Bygge utan nätverk `sha256:2ba2b36f…`. Importkontroll med
  `--network none --read-only`: appen, radtolkningen, cachenyckeln och
  `refresh_activity`.
- Ingen prisuppdatering kördes. Aktiverad 16:08:55 som
  `app-fd419d636e1b-f25d22e3`. Rader bevarade: 835 planrevisioner, 387 privata
  tillstånd, 4 konton.
- SSH med ägarens nyckel i `D:\Keys\smako-claude` via omslagsfilen, som för
  [minnessläppet](../memory-20261203/ACTIVATED.md).

## Kontroll efteråt

- `/ready` för 22350 och 21120: `ready`, build `app-fd419d636e1b-f25d22e3`.
- Beta serverar `personal.js?v=20261206-link` med "Okänt pris – köp själv"
  och service worker `shell-v50`.
- `POST /api/personal/recipe-from-link` på betan med en Köket-länk
  (Blodpudding med kål …): 49 rader, 31 med mängd.

Tester: release-grenen 274 passerade (länkimport, cachenyckel, PWA).
PR:ns CI har samma fel som main (referensen till täckningsöversikten och
äldre tester). Inga nya fel.

## Kvar

- Följ den första riktiga planen med ett länkat recept och okänt pris på betan.
- Main:s egna CI-fel (bland annat `KeyError` i `coverage_reference.py`) är
  oförändrade och behöver en egen rättning.

## Återställning

Wrappern utan `app-fd419d636e1b-f25d22e3.json` ger `app-da763f374037-35cb42bc`.
