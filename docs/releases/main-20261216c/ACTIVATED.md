# Betan: pris per portion på kartans recept, 2026-12-16

Ägaren 2026-12-16: "Ja, bygg det och aktivera på betan" (pris per portion, vad det
kostar att handla och ordningen billigast per portion). Reglerna står i
[STORE-MAP](../../STORE-MAP.md).

## Driftsättning (UTC)

- Main `38aa9ad`, CI grön. App `app-1d47eee39c6f-7ce44d3c` (bild `35427ba24064`),
  gren `release/main-20261216c` (`1d47eee`), samma innehåll som main.
  `--whole-files`, 9 filer, importkontroll utan nätverk. Aktiverad 11:02:24,
  planer och konton bevarade. Schemaläggaren är orörd.

## Jämfört med planeraren

Lokalt, Lunds priser 2026-12-15, 80 kampanjrecept med 2–4 butiker och 2 eller 4
portioner, kartans summa mot en riktig plan med bara det receptet:

- 63 lika på öret.
- 14 högre på kartan, eftersom kampanjen kräver fler förpackningar än receptet.
- 1 skilde 3,30 kr: kartan följde 10-kronorsregeln för en extra butik.
- 2 gick inte att planera (torrjäst saknas) och fick inget pris.

Provet hittade ett fel före aktiveringen: en vara som bara säljs som "2 för 175 kr"
fick en annan butiks pris. Nu räknas paret som ett köp, och går kampanjvaran inte
att köpa visas inget pris.

## Kontrollerat på betan

- `/ready` 22350 och 21120: `ready`. `core.js?v=20261216-pris`. Inga fel i loggen.
- Recepten och priserna var klara inom tio minuter efter starten. Att öppna en
  vara tog oftast 0,5–0,9 s, som längst 3,1 s medan priserna nyss hade laddats.
- 222 25: 12 av 443 recept saknade pris. 223 50 och 211 20: inget av 1 417.
- 222 25 i appen, kycklingbröstfilé på Lidl: ca 29 kr per portion och ca 266 kr att
  handla. Planen blev 266,36 kr, varav 57,21 kr till två portioner.
- Matjessill "4 för 70 kr" på Hemköp: kartan ca 158 kr med fyra förpackningar,
  planen 133,82 kr eftersom den köper så många som receptet behöver.

## Återställning

Föregående app är `app-10fdb01575af-dddd6d67`.
