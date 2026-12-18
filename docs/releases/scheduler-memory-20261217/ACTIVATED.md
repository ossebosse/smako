# Schemaläggaren: prisbygget håller mindre i minnet, 2026-12-17

Ägaren godkände 2026-12-17 ("Ja till allt"): main, provbygge på servern och
byte av schemaläggaren. Bara schemaläggaren är bytt; appen är fortfarande
`app-40ee629b00ff-18b2fc72`.

| Bild | Main | Aktiverad (UTC) |
|---|---|---|
| `source-ops-b64ab2fabc8e` (`sha256:134ce06b…`) | `b64ab2f` | 2026-12-17 23:28 |

Paketet utgår från de filer som faktiskt körs i `source-ops-49ba8c99102d`
(basgren `release/scheduler-base-20261217b`, `526458d`). Sju filer ändrade,
`--build-memory`. CI grön för `b64ab2f` (run 50164682319).

## Varför

Kärnan stoppade en Python-process nästan varje dag sedan 8 december. Den
17 december stoppades Malmöbygget fyra gånger (16:59, 18:13, 20:00, 21:58),
varje gång vid ca 6,9 GB, och Malmö kunde inte publiceras. Orsaker och
rättning: docs/PLANNING-ARCHITECTURE.md, "Prisbygget håller mindre i minnet".

## Provbygge före bytet

Malmö i en egen behållare med den nya bilden: 4 GB tak, inget nätverk, data
skrivskyddad, driftlåset hållet, publicering bara i en provmapp.

| | Före (17 dec 14:45) | Prov |
|---|---|---|
| Högsta minne | ca 6,9 GB (stoppades flera gånger) | 2,9 GB |
| Varor / fil | 153 872 / 326 MB | 153 664 / 326 MB |
| Tid | 67 min | 48 min bygge + 4 min publicering |
| Kontrollkorg | 284,05 kr | 284,05 kr, 13/13 |

Ett första prov utan ICA:s sparade katalog (fel i provskriptet) räknas inte.

## Efter bytet

- 17 dec 23:35 UTC: första riktiga Malmöbygget med den nya bilden, publicerat
  00:36 UTC och inläst i appen. 153 640 varor, 325 MB. Stora Coop Stadion och
  Coop Forum Jägersro har 11 632 varor var med ordinarie priser.
- Inga minnesstopp i kärnans logg sedan bytet (kontrollerat 18 dec 01:33 UTC).
  Lund byggdes 01:04 och körningen 01:32 avslutades med kod 0.
- Lund och Malmö får kod 2 ("degraded") eftersom en del ordinarie priser är
  äldre än 36 timmar ("aging"). Så har det varit i varje rapport sedan
  december; priserna behålls enligt prisreglerna. Raden "primary unavailable"
  för Lidl gäller den externa källan, som aldrig har haft Lidl. Lidls egen
  hämtning lyckades och publicerades 18 dec för Lund och Malmö.
- Appen skrev en stackdump från sin bevakning av långsamma anrop när den frös
  minnet efter att ha läst in Malmö (10,5 s). Det är appens befintliga
  beteende, och appen är inte ändrad.

Återställning: `smako-scheduler:source-ops-49ba8c99102d` med
`/opt/smako/evidence/compose-args-source-ops-49ba8c99102d`.
