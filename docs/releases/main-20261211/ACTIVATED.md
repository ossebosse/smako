# Betan kör main: rätt varor i egna recept (2026-12-11)

Ägaren 2026-12-11: "Gör ett släpp till smakos beta från main."

## Ändringar

Main `02ad261` (grenen `link-import-own-products`). Se
[LINK-IMPORT.md](../../recipes/LINK-IMPORT.md) och ägarbesluten 2026-12-10 i
AGENTS.md.

- Egna recept köper inte smörblandningar, växtbaserade mejerivaror,
  färdigrätter eller snacks.
- Rått kött och rå fisk använder bibliotekets egen lista för livsmedlet.
- Granskade namn för länkade recept, rödlök som gul löks vikt och en bit färsk
  ört som en minsta förpackning.

Endast tre filer i appen skiljer från den aktiva `df0efdd`:
`personal_planner.py`, `recipe_link_import.py` och
`data/link_import/name-aliases.json`. Inga skriptversioner behövde höjas
(ingen JS/HTML ändrad).

## Driftsättning (UTC)

- Releasegren `release/main-20261211` (`080221f`), sammanslagning av main i
  `df0efdd`. Mappen `backend` och `grocery_data` är identiska med main.
- `prepare --whole-files`, kandidat `app-080221fd6b87-fabe4b56`, paket
  `fabe4b56…`.
- Första byggförsöket 06:4x stoppades säkert: morgonens prisuppdatering för
  Malmö höll driftlåset (`operation_lock_held`). Ingen fil ändrades. Bygget
  kördes om efter uppdateringen (klar ca 07:44).
- Bild `sha256:c52f5528…`, 1 512 oförändrade runtimefiler, endast granskade
  filer ändrade.
- Importkontroll utan nätverk av kandidatbilden: appen, `personal_planner` och
  `recipe_link_import` laddar.
- Aktiverad 08:05:52, backup `20261211T075107Z`. Retentionen efteråt är klar.
- Bevarat: 847 planrevisioner, 392 privata tillstånd, 4 konton, 3 kvitton.

Ingen prisuppdatering kördes av releasen. SSH med ägarens nyckel via omslagsfil.

## Kontroll

- `/ready` för 22350 och 21120 svarar `ready` med `app-080221fd6b87-fabe4b56`
  och dagens prisunderlag (Lund byggt 06:05, Malmö 06:27).
- Prov med bibliotekets lasagner som gäst (2 portioner) i Lund och Malmö,
  se nedan.

## Prov: lasagne per kedja och kommun

Lasagne al forno (`smako-italian-lasagne-bolognese:1.1.0:standard`) och
Lasagne alla bolognese med bechamel (`smako-italian-lasagne-al-ragu`).
Varje kedja (ICA, Coop, Willys, Hemköp) fick alla sina butiker i kommunen och
högst en butik.

- Ingen kedja klarar någon av lasagnerna ensam, i någon av kommunerna:
  - lasagneplattor: den granskade listan har bara Hemköps Barilla (12 länkar),
    fast ICA, Coop och Willys har torra plattor;
  - parmesan: bara Hemköp och Willys;
  - smör (`intake_butter`): bara ICA:s namn passar;
  - rött matlagningsvin: saknas hos ICA och Coop.
- Med alla fyra kedjorna och två butiker: Lasagne al forno 208,05 kr i Lund
  (Hemköp Karhögstorg + Maxi Gunnesbo) och 201,10 kr i Malmö (Hemköp Värnhem +
  ICA Kvantum Malmborgs Caroli). Al ragù 300,05 kr respektive 302,27 kr.
- ICA:s lösvikt "ca …" prissätts för lågt: gul lök 0,35 kr (jämförpris
  10,89 kr/kg, styckpris 1,96 kr märkt per kg och gånger 0,18 kg igen),
  morötter 0,14 kr i stället för ca 1,41 kr.
- Receptets rader som inköpslista: Hemköp Lund föreslår "Smör Havssalt
  Majskakor" (riskakor) för smör. En ICA-butik ensam ger det engelska felet
  "No complete basket can be built with the selected stores." utan orsak.

## Återställning

Wrappern utan den senaste override-filen ger föregående app. Kedjan är
`app-080221fd6b87-fabe4b56` → `app-df0efddfc9f8-0f0534dd` → `app-8b04cee8c530-8b236869`.
