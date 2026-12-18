# Betan: rättelser efter kartans QA och Kampanjkarta-knappen, 2026-12-18

Ägaren godkände 2026-12-18 ("Ja gör punkt 1-6 …" och därefter "Ja" på
frågan om aktivering) rättelserna efter QA av kartan och knappen
"Kampanjkarta" i toppen. Se [STORE-MAP.md](../../STORE-MAP.md).

- Main `ac9a7e5`, CI grön (run 50395226007). App `app-ac9a7e5c966e-00bebab6`,
  `beta_release.py prepare --whole-files --from-commit 54248cb --commit ac9a7e5`,
  nio filer: `campaign_recipes.py`, `personal_policy.py`,
  `recipe_link_import.py`, `store_map.py` och `static/next/` `a.css`,
  `a.html`, `a.js`, `core.js`, `map.js`. Appen kör `main`.
- Aktiverad 2026-12-18 22:46:01 UTC. Planer och konton bevarade (929
  planversioner, 4 konton, 3 kvitton). Schemaläggaren är orörd.
- Kontroll efter bytet: `BUILD_ID` är den nya appen, behållaren kör utan
  omstarter, `/api/health` svarar 200 och sidan visar "Kampanjkarta".
- Inte med: punkt 7 (vispgrädde mot matlagningsgrädde 10 %) är ägarens beslut.
- Återställning: föregående app är `app-54248cb34a65-3978eae2`.
