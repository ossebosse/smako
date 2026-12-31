# Betan: main-20261231c, 31 december 2026 på kvällen

Ägaren godkände i sessionen att #238 slås ihop och aktiveras. Tider i UTC.

| Del | Version | Aktiverad |
|---|---|---|
| App | `app-b36a0ffb2927-e61fe285` | omkring 18:20 |
| Schemaläggare | `source-ops-b36a0ffb2927` | 18:50, för sig |

Kodcommit `b36a0ffb`, image `sha256:71a548d0d3c58cbb982beed7901b6f9bf0cb59ebf8d515215f5683cb700614d3`,
paketerad med `--whole-files` från `fbf10c89d9d0`. Schemaläggaren byttes inte av detta släpp,
utan efteråt av insamlingssessionen inom ägarens stående godkännande (26 december); se sist.

| Ändring | Verkan |
|---|---|
| #238 | I Alternativ D väljs affärer bara på kartan; listan kan ha pris bara på kampanjvaror |
| #236 | Butiker intill en gräns inne i kommunen räknas till kommunen (appens kod; schemaläggaren släpps för sig) |

## Prov

- Alla tester gröna på #238 före sammanslagningen, även WebKit.
- Kandidatbilden startade utan nätverk och hade den nya prisvägen och de nya filerna.
- Efter bytet: Lund och Malmö `ready` med rätt BUILD_ID, inga serverfel i loggen.
- Ny gäst i Edge: valde Coop Gamletull Halmstad, fick förslaget Hemköp Halmstad C och listan med bara
  kampanjpriser. Priser på egna varor kom fram från Halmstads kampanjbutiker.

## Bevarat och återgång

- 1 044 sparade planer, 542 personliga lägen, 4 konton och 3 kvitton. Prislistornas manifest oförändrade.
- Säkerhetskopia `/srv/smako/backups/20261231T175847Z`.
- Tillbaka vid behov: app `app-fbf10c89d9d0-1977f525`.

## Att veta

- Prislistorna för alla kommuner skrevs av den nya bilden före bytet. Det tog ungefär en timme, medan
  den gamla appen svarade. Driftlåset var upptaget hela den tiden.
- `/ready` svarar `not_ready` för postnummer utanför de områden som laddas vid start (till exempel 30232),
  medan butikssökning och priser fungerar där.

## Schemaläggaren

- Den har nu appens version, så att morgonens prislistor byggs för den app som läser dem. Bara version
  och avbild ändrades.
- Med #236 är 18 butiker till med; 17 av dem är kontrollerade mot sina verkliga lägen. Coop Kristinedals
  nätbutik (`075600`) stod först i kön direkt efter bytet. Kön har 63 nätbutiker, 51 lästa.
- Alla sju köer är på, och ingen prislista är nekad.
- Tillbaka vid behov: `source-ops-fbf10c89d9d0`, tillsammans med appen ovan.
