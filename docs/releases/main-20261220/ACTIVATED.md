# Betan: laddningssidan kan avbrytas och procenten följer stegen, 2026-12-20

Ägaren bad 2026-12-20 om en bättre laddningssida ("Man ska kunna avbryta,
och procenten ska räknas bättre") och svarade "Ja" på frågan om aktivering
när CI var grön.

- Main `c195a22`, CI grön (run 50600938949). App `app-c195a22d5bd9-e060e1fd`,
  `beta_release.py prepare --whole-files --from-commit cb7e07c --commit c195a22`,
  fem filer i `static/next/`: `core.js`, `base.css`, `a.html`, `b.html`,
  `c.html`. Appen kör `main`.
- Aktiverad 2026-12-20 09:17:46 UTC. Planer och konton bevarade (930
  planversioner, 4 konton, 3 kvitton). Schemaläggaren är orörd.
- Kontroll efter bytet: `BUILD_ID` är den nya appen, behållaren är frisk,
  `/api/health` svarar 200, `/ui/a` och `/ui/c` har versionen
  `20261220-avbryt` och `core.js` har knappen Avbryt.
- Återställning: föregående app är `app-cb7e07cbd763-90d4ae9c`.
