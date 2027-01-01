# Ersättare för råvaror som inte säljs (2027-01-01)

Ägaren godkände sex av förslagen i
[granskningen av blockerade ingredienser](../blocked-ingredients-20270101/README.md). De är skrivna
som nya receptversioner. Namn, steg och ingredienslista säger vad som används, så inget byts tyst.
De gamla versionerna finns kvar i historiken.

| Säljs inte | Ersätts av | Rätt (varianter) | Vad som ändras |
|---|---|---|---|
| bittergurka | zucchini, samma vikt | Shukto (3) | skärs tjockare; mildare smak |
| bittergurka | zucchini, samma vikt | "Bharwa – fylld zucchini med linsris", förut fylld bittergurka (3) | det urgröpta går i fyllningen; bräseras 15 i stället för 25 minuter |
| mungbönsstärkelse | potatismjöl, samma vikt | "Kalla nudlar av potatismjöl med kyckling och krispiga grönsaker", förut glasnudlar (3) | skärs bredare; nudlarna är mjukare |
| sattu | kikärtsmjöl, samma vikt | "Litti chokha – brödbollar med rostat kikärtsmjöl och tomatmos" (3) | mjölet rostas i torr panna först |
| fjälster | inget, korvarna formas för hand | "Sai ua – thailändsk örtkorv utan skinn, med ris och limekål" (3) | bryns först och sjuds sedan med lite vatten; minst 72 °C som förut |
| mangold | fryst hackad grönkål, 450 g mot 550 g | "Ångade kikärtsrullar med grönkål och vita bönor", förut Patra-rullar (3) | kålen blandas i smeten, eftersom hackad kål inte går att rulla |
| rensad rökt makrill | hel varmrökt makrill, 90 g mot 70 g | Havrerisotto med rökt makrill och ärtor (2) | receptet rensar fisken |

## Resultat

18 av de 20 varianterna får en hel, prissatt inköpslista i den låsta täckningsreferensen (Malmös
priser från 2026-10-23, uppskattade mängder). De två makrillrecepten gör det inte, eftersom fisken
inte finns där. På betan säljs den 1 januari bara i Coop Daglivs i Stockholm, så de recepten
hjälper nästan ingen förrän fler butiker har den.

Tillsammans med de blockerade ingredienserna går 3 460 av 3 533 varianter att handla i referensen,
mot 3 403 på `main` (täckningsmätningen i CI, körning 53187701367). Inget recept är förlorat och
inget pris är ändrat.

Vattnet i stegen räknas om med portionerna (`scalable_amounts`). När ett steg får ny text
registrerar skriptet dess vatten på nytt med samma regel som för ett nytt recept.

## Källor och osäkerhet

- **Inte provlagat.** Mängder och tider är uppskattningar (`cooking_test: not_cooked`).
- Potatismjöl: källorna är oense. [China Sichuan Food](https://www.chinasichuanfood.com/liangfen-chinese-jelly-noodles/)
  anger en del stärkelse till fem delar vatten för en fast gelé och att potatisstärkelse duger men är
  mindre spänstig. Andra avråder från den. Receptet har 220 g till 1 100 ml, alltså en till fem.
  Den här rätten bör provlagas först.
- Sattu: [Veg Recipes of India](https://www.vegrecipesofindia.com/litti-chokha-recipe/) och andra
  föredrar malda rostade kikärtor. Torrostat kikärtsmjöl fungerar men smakar inte likadant.
- Makrill: ätlig andel för rökt makrill är 80 % i Matvaretabellen (04.024), så 90 g hel fisk ger
  ungefär 70 g. Talet styr bara mängden i receptet. Näringen räknas inte, eftersom fisken vägs med
  skinn och ben. Bara Coop säljer den (Håveruds, cirka 400 g, makrill och salt), efter ungefärlig
  vikt. Kryddade filéer räknas inte.

## Filer

- `recipe-review.json`: varje ny version, namn och tider före och efter.
- `scripts/recipe_layer/substitute_unsold_ingredients_20270101.py`: `--prepare` och `--publish`.
- Registerraden för hel varmrökt makrill finns i `backend/app/data/ingredients/blocked-20270101.json`.
