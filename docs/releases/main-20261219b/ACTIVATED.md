# Betan: Alternativ C (kartan och matplanen ihop) och vispgrädde, 2026-12-19

Ägaren beställde Alternativ C 2026-12-19 ("Ja gör detta förslaget. Men i
separat sida. Så det som finns idag sparas") och vispgrädde-regeln samma dag
("Kräv vispgrädde där det uttryckligen skrivs vispgrädde"). På frågan om båda
skulle aktiveras svarade ägaren "Ja gör det". Se
[STORE-MAP.md](../../STORE-MAP.md) och [LINK-IMPORT.md](../../recipes/LINK-IMPORT.md).

- Main `cb7e07c`, CI grön (run 50535241904). App `app-cb7e07cbd763-90d4ae9c`,
  `beta_release.py prepare --whole-files --from-commit 8e321af --commit cb7e07c`,
  17 filer: `api/personal.py`, `models/personal.py`, `main.py`,
  `ingredient_normalizer.py`, `personal_planner.py`,
  `link_import/name-aliases.json`, `admin.html`, `admin.js`, `personal.html`
  och `static/next/` `a.html`, `b.html`, `c.css`, `c.html`, `c.js`,
  `choice.js`, `core.js`, `map.js`. Appen kör `main`.
- Aktiverad 2026-12-19 21:47:48 UTC. Planer och konton bevarade (929
  planversioner, 4 konton, 3 kvitton). Schemaläggaren är orörd
  (`source-ops-ac571f531bfc`).
- Kontroll efter bytet: `BUILD_ID` är den nya appen, behållaren är frisk,
  `/api/health` svarar 200, `/ui/c` svarar 200 med versionen `20261219-c`,
  `/personal` laddar `choice.js` med samma version och /admin visar
  "Alternativ C". Alternativ A är fortfarande förvalt.
- Återställning: föregående app är `app-8e321af5053e-2785f0b3`.
