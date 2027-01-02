# Blockerade ingredienser i Smakos egna recept (2027-01-01)

Ägarens beställning 2027-01-01: "Innan vi aktiverar kan vi lägga till på grenen
lösningar till de blockerade ingredienserna." Arbetssättet är ägarens från
2026-11-20: leta upp varan och se varför den stoppas, säg till när den inte säljs,
föreslå ett alternativ och byt aldrig tyst.

Utgångsläge: 130 av 3 533 skrivna varianter (52 rätter) gick inte att handla i
täckningsreferensen, som är Malmös priser från 2026-10-23. Referensen är låst och
äldre än betan. Den saknar de flesta innehållsförteckningar och en del varor.

## Resultat i samma låsta referens

39 av de 130 varianterna går nu att handla, så 3 442 av 3 533 fungerar mot 3 403 före. Utan
uppskattade mängder är det 30 fler. Inget annat recept har förlorats eller fått andra varor
eller ett annat pris (`scripts/coverage_overview.py`, hela korgar, samma låsta underlag). Recepten har fått nya versioner där
butikerna bara säljer råvaran rå eller torr. De gamla versionerna finns kvar i historiken.

| Ingrediens | Varianter | Vad som var fel | Lösning |
|---|---|---|---|
| tortillas | 8 | Willys och Hemköp visar ingen förteckning | Santa Marias och Garants "Tortilla Original" är vetetortillas också utan förteckning. Andra märken kräver sin förteckning. |
| gröna mungbönor | 6 | receptet ville ha kokta, butikerna säljer torra | receptet kokar 320 g torra bönor |
| svarta linser | 3 | samma sak | receptet kokar 320 g torra belugalinser |
| kokta ägg och ägg | 5 | receptet ville ha kokta ägg | receptet kokar äggen |
| runda risnudlar | 3 | finns inte som egen vara | receptet använder risvermicelli |
| kaffe | 2 | receptet ville ha färdigt kaffe | receptet brygger malet bryggkaffe |
| apelsinskal | 2 | säljs inte löst | receptet använder en hel apelsin, skalet kanderas och köttet serveras |
| vattenmelon | 2 | hela meloner väger med skal | vikten gånger 46 % (Matvaretabellen 06.543) |
| grön matbanan | 2 | heter kokbanan i butik och väger med skal | vikten gånger 65 % (Matvaretabellen 06.623) |
| filmjölk | 2 | gram mot ml | 1 dl väger 100 g (Matvaretabellen 01.083), uppskattat |
| kokosolja | 2 | ml mot gram | 1 dl väger 90 g (Matvaretabellen 08.249), uppskattat |
| padrónpaprika | 2 | granskad vara saknades | namnregel |

En variant av "Kastanjsträngar på vispad grädde" vill också ha färdigbryggt kaffe. Den är
inte ändrad, eftersom den ändå stoppas av kastanjerna.

## Regler som inte syns i den låsta referensen

Varorna finns på betan men inte i referensen. Reglerna är prövade med butikernas namn,
hyllor och förteckningar i `backend/tests/test_blocked_ingredients_20270101.py`.

- **Hirs** (2 varianter): skalade hela korn.
- **Musslor med skal** (3 varianter av "Ångkokta blåmusslor"): färska blåmusslor från hyllan
  för färsk fisk. Förpackningen säger inte "levande". Frysta och kokta musslor räknas inte.
- **Fläsklever** (3): heter grislever i butik och säljs efter ungefärlig vikt.

Rispapper (11), råa räkor (3), de kokta musslorna i "Hoi tod" (3) och Coops tortillas
fungerade redan på betan. De stod som blockerade bara för att referensen är gammal.

## Inte löst: säljs inte som receptet kräver

Ägaren godkände 2027-01-01 sex av förslagen (20 varianter): bittergurka, mungbönsstärkelse,
sattu, fjälster, mangold och rökt makrill. De är gjorda som egna receptversioner, se
[granskningen av ersättarna](../unsold-substitutes-20270101/README.md). Resten är inte bytt.

| Ingrediens | Varianter | Vad som finns | Förslag |
|---|---|---|---|
| klibbigt rismjöl | 10 | vanligt rismjöl | inget; degen blir inte seg med vanligt rismjöl |
| tapiokapärlor | 10 | inget | inget |
| uradlinser | 8 | torra belugalinser | inget; belugalinser kokar inte sönder och ger en annan rätt |
| bittergurka | 6 | inget | **gjort**: zucchini, mildare smak |
| mungbönsstärkelse | 3 | majsstärkelse, potatismjöl | **gjort**: potatismjöl; nudlarna blir mjukare |
| bläckfisk, hel | 3 | ringar | inget; ringar går inte att fylla |
| kalvlägg med ben | 3 | inget | inget; högrev blir en annan rätt |
| fläsksida med svål | 3 | färskt sidfläsk utan uppgift om svål; rimmat med svål | vänta tills en butik anger svål |
| vetegluten | 3 | inget | fast tofu, men rätten är hemgjord seitan |
| sattu | 3 | kikärtsmjöl | **gjort**: kikärtsmjöl rostat i torr panna |
| fjälster | 3 | Coop säljer 5 m utan vikt | **gjort**: korvarna formas utan skinn |
| mangold | 3 | frö och salladsmix | **gjort**: fryst hackad grönkål i smeten |
| risflingor | 2 | inget | inget |
| rökt makrill | 2 | hel varmrökt makrill hos Coop | **gjort**: receptet rensar en hel makrill, som i dag bara finns i Coop Daglivs |
| kastanjer | 2 | färska i skal hos Coop, säsongsvara | receptet kokar och skalar dem när de säljs |
| pektin | 2 | pektinpulver utan uppgift om typ | vänta tills typen är känd |

## Kokning och vikter

- 320 g torra ersätter 800 g kokta, alltså 2,5 gånger. Matvaretabellens gröna linser ger 2,6
  (protein 20,5 g torra, 06.104, mot 7,8 g kokta, 06.105). Tabellen har inga kokta mungbönor
  eller belugalinser, så samma förhållande används för dem.
- Mungbönor: [Tænk](https://taenk.dk/forbrugerliv/mad-og-indkoeb/det-skal-du-vide-om-mungboenner)
  anger 20–40 minuter utan blötläggning. Receptet kokar kraftigt i tio minuter och sjuder
  sedan cirka 30 minuter, och hänvisar till förpackningen när den säger något annat.
- Belugalinser: [Hurbra](https://hurbra.se/?p=51475) anger 20–25 minuter utan blötläggning.
- Torra baljväxter utan förteckning godtas bara i påsar från 450 g, eftersom färdigkokta
  linser säljs under samma namn i kartonger om 380–400 g.
- Recepten är skrivna och granskade i text men inte provlagade (`cooking_test: not_cooked`).

## Filer

- `recipe-review.json`: varje ny version, det som ändrades och tiderna före och efter.
- `scripts/recipe_layer/amend_blocked_ingredients_20270101.py`: `--prepare` och `--publish`.
- `backend/app/data/ingredients/blocked-20270101.json`: de tre nya torra råvarorna.
- `backend/app/data/nutrition/volume-mass-20270101.json`: vikt per deciliter med källa.
