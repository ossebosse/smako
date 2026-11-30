# ICA:s egna märkesvaror och citroner till citronjuice (2026-11-30)

Ägarbeslut 2026-11-30:
- Claude får själv godkänna varor som saknar publicerad innehållsförteckning
  (ICA:s egna märkesvaror m.fl.) och redovisa vad som godkänts.
- Recept som kräver citronjuice får använda hela citroner.

## Ändring
- `backend/app/data/ingredients/owner-approved-products-20261130.json`: 26 godkännanden,
  123 varor. Varje vara binds till en ingrediens och form med GTIN, namn, märke och
  förpackning (lösvikt: kedja och namn).
- `owner_product_approvals.py`: godkänd vara klarar identitets- och formkontrollen och
  hittas även om namnet inte innehåller ingrediensordet. Allergi-, kost-, eko- och
  näringskontroller läser fortfarande varans egna uppgifter.
- Hela citroner räknas som ca 0,35 ml saft per gram (lime 0,40), uppskattad mängd.
  Näring för pressad citronjuice: Livsmedelsverket 645.

## Mätning (aktivt Lund-underlag, bara Maxi ICA Gunnesbo, gäst 3 middagar)
- Kvalificerade recept: 63 → 326 (164 av dem med citronjuice).
- Testplan före släpp: 154,89 kr, citronjuice köps som "Citron ca Klass 1" (6,90 kr, ~70 ml).

## Driftsättning
- App `app-fde5615867ba-aa0786d4` (gren `claude/ica-own-brands-20261130`, `fde5615`, på
  aktiv `27ea2fe`), byggd och aktiverad på servern med ägarens ja 2026-11-30 22:18.
- Aktiverad 2026-11-30 22:06:21 UTC; `/ready` för 22350 och 21120 visar bygget.
- Livetest: bara Gunnesbo 150,03 kr och 154,89 kr; alla ICA i Lund 152,01 kr; alla kedjor
  119,86 kr. De två första Gunnesbo-försöken direkt efter omstart gav "Vi hann inte hitta en
  fungerande lista" (kall cache, 326 recept); därefter stabilt.
- main: sammanslagen (`f74d88e`) med ICA-katalog, en-butik-regeln, felmeddelanden,
  streckkodslån utan tidsgräns, ca-vikter och detta släpp.
