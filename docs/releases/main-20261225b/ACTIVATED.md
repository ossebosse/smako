# Betan: rättningar i Alternativ D efter ägarens test, 2026-12-25 kväll

Ägaren svarade "Ja" på frågan om att slå ihop PR 134 och aktivera när CI var grön.

- Main `5e894a8` (PR 134), samma filträd som `694e592`, vars CI var grön.
  App `app-5e894a82b6ac-13652d18`, image `164c4b36be5b`,
  `beta_release.py prepare --whole-files --from-commit 7909fe8 --commit 5e894a8`,
  14 filer. Appen kör `main`.
- Aktiverad 2026-12-25 21:52:16 UTC. Planer och konton bevarade (945
  planversioner, 4 konton, 3 kvitton). Schemaläggaren är orörd.
- Kontroll efter bytet: Lund och Malmö svarar ready, `/ui/a`–`/ui/d` svarar
  200, och `core.js`, `base.css`, `d.css` och `a.js`–`d.js` är de i `main`.
- Gästprov på `/ui/d` (22350): tidigt skrivet postnummer kvar, länken till
  postnumret, procent medan priserna räknades fram efter omstarten (62 % efter
  en minut), sidan bakom står still, 18 fiskförslag med fisk eller skaldjur i.
  Recept från Coop Mårtenstorget (bara kampanjpriser): beskedet visades, och
  resten köptes på Willys Lund, ca 281 kr, cirka 12 sekunder.
- De två kända felen i [förra journalen](../main-20261225/ACTIVATED.md) är rättade.
- Återställning: föregående app är `app-7909fe8f9fa2-ced6e11d`.
