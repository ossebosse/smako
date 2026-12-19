# Betan: kartan visar södra Sverige utan postnummer, 2026-12-19

Ägaren beställde 2026-12-19 ("Fixa kartan så när en ny användare kommer in
på den så ser man södra sverige …"), godkände hämtningen av kartfilen ("Ja,
hämta") och svarade "Ja" på frågan om aktivering. Se
[STORE-MAP.md](../../STORE-MAP.md).

- Main `8e321af`, CI grön (run 50486425071). App `app-8e321af5053e-2785f0b3`,
  `beta_release.py prepare --whole-files --from-commit ac9a7e5 --commit 8e321af`,
  sex filer: `store_map.py` och `static/next/` `a.css`, `a.html`, `map.js`,
  `map/README.md`, `map/sodra-sverige-20261214.pmtiles`. Appen kör `main`.
- Aktiverad 2026-12-19 15:08:41 UTC. Planer och konton bevarade (929
  planversioner, 4 konton, 3 kvitton). Schemaläggaren är orörd.
- Kontroll efter bytet: `BUILD_ID` är den nya appen, behållaren är frisk,
  `/api/health` svarar 200, kartfilen svarar på byte-intervall (206), sidan
  har versionen `20261219-sodra` och `/api/store-map/all` ger Lund 30 och
  Malmö 61 butiker (91 totalt).
- Återställning: föregående app är `app-ac9a7e5c966e-00bebab6`.
