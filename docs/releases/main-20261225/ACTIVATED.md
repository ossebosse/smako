# Betan: Alternativ D, en ruta per måltid, 2026-12-25

Ägaren bad 2026-12-25 om Alternativ D, bad om aktivering ("Och aktivera") och
svarade "Ja" på frågan om att slå ihop och aktivera när CI var grön.

- Main `7909fe8` (PR 133), samma filträd som `20c83db`, vars CI var grön.
  App `app-7909fe8f9fa2-ced6e11d`, image `1ad11e2c4a09`,
  `beta_release.py prepare --whole-files --from-commit 7053a23 --commit 7909fe8`,
  20 filer. Appen kör `main`.
- Aktiverad 2026-12-25 13:50:46 UTC. Planer och konton bevarade (943
  planversioner, 4 konton, 3 kvitton). Schemaläggaren är orörd.
- Kontroll efter bytet: Lund och Malmö svarar ready med nytt `BUILD_ID`,
  `/ui/a`, `/ui/b`, `/ui/c` och `/ui/d` svarar 200, och `core.js`, `mine.js`,
  `map.js` och `d.js` är byte för byte de i `main`.
- Gästprov på `/ui/d` med riktiga priser (22350): fiskförslag, ett recept i
  rutan, inköpen uträknade på cirka 17 sekunder, veckan kvar efter omladdning
  och borta på kartan efter "Börja om".
- Alternativ D väljs i /admin; A är förvalt.
- Kända fel: ett postnummer eller en vara som skrivs in innan kontot har
  laddats försvinner (fanns före släppet). "Fisk och skaldjur" i en ruta ger
  även rätter där fisken bara är fisksås.
- Återställning: föregående app är `app-7053a235256d-f7ee3c8f`.
