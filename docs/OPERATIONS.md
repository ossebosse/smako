# 2026-11-01: Uppvärmda prov och samordnad faktaläsning/GC aktiverat

[PR 59](https://github.com/ossebosse/smako/pull/59), main `b47e07febe6e`.
App **app-b7c8d0506e23-c18e4ba9**, scheduler source-ops-8a53beb80e43.
[Mätning](reviews/warm-facts-gc-20261101/REPORT.md) och
[aktiveringsjournal](releases/warm-facts-gc-20261101/ACTIVATED.md).

Varma prov kräver nu `/ready/preparation`: färdigt bibliotek och båda aktuella
kommunerna, rätt bygge och pris-ID:n. Gemensam uppvärmning är fortsatt på.
Normaljobb efter primning: median 24,226 → 21,694 s; faktaladdning
7,112 → 6,682 s; planerarens städning 4,722 → 2,401 s. Tre fulla GC blir två
plus generation 1. Minnestoppar i praktiken oförändrade; alla 20 menyprov godkända,
med identiska motsvarande korgar och samtliga 150 513 fakta över Lund/Malmö.
Det större fallet kvar på 51,3 s; uppvärmningen tog 85,0 → 92,6 s, ingen starttidsvinst.
Publikt efter uttrycklig uppvärmningsgrind: **28.469 och 25.203 s**,
båda verifierade/sparade, 110,55 kr. PR-/main-CI gröna (4 442 pass, 63 skip).
Full backup `/srv/smako/backups/20261101T064110Z`; tidigare användarrader, miljö, mountar och
prismanifest bevarade. Retention complete. Se rapportens omfattning och begränsningar.

---

# 2026-11-01: Varma menyprov kontrollerade; uppvärmning kvar på

Betan ligger kvar på `app-327fa573eb3f-0541cf49`. Ingen runtimeaktivering.
`SOURCE_FACTS_PREWARM_ENABLED=true` och V2:s begränsade uppvärmning behålls:
varm upprepning 22,358 → 21,648 s; första efter färdig uppvärmning
27,334 → 24,629 s. Tre nya val hade 0,145–1,016 s högre medeltid;
ingen generell tidsvinst påstås. 20/20 audit/sparning/ägd återläsning godkända,
identiska motsvarande recept, varukorgar och faktaversioner.
Det tidigare publika 53,500 s-provet överlappade förberedelsen; vanlig
`/ready` intygar inte att denna är färdig. Dagens publika prov: 32,391 och 28,359 s,
båda verifierade, 110,55 kr. Skäl till på/av, mätgränser och alla observationer:
[uppföljning](reviews/warm-prewarm-20261101/REPORT.md).

---

# 2026-10-31: Mindre uppvärmning och färre filkontroller aktiverat

[PR 57](https://github.com/ossebosse/smako/pull/57), main `3eb21dc7feaf`.
App `app-327fa573eb3f-0541cf49`; scheduler source-ops-8a53beb80e43.
[Mätning](reviews/prewarm-detail-reads-20261031/REPORT.md) och
[aktiveringsjournal](releases/prewarm-detail-reads-20261031/ACTIVATED.md).
Aktuella recept värms utan äldre historik; gamla planer valideras vid behov.
Anropslokala kataloglistor minskar säkra negativa filuppslag. Ändringar,
korruption och återkallelser går fortsatt genom ordinarie kontroller.
Fem jämförda menyer snabbare med identiska recept/korgar/priser och alla
54 515 fakta/versionen identiska. Kallt 56,118 → 49,688 s; nya svenska och
grekiska val cirka 26–27 → 22 s. Receptuppvärmning 31,946 → 17,203 s,
cirka 67 MiB lägre toppminne. Minnesstädningens skydd består.
Första publika menyprovet levererade på **53.500 s**, med passerad checkout, pris 110.55 kr och identisk sparad återläsning. Inga JavaScriptfel. 60-sekundersmålet klarades i detta prov. Föregående versions engångsprov var 43,547 s; det nya publika provet var alltså långsammare. Ingen publik latensvinst är visad av dessa två separata körningar, och orsaken till skillnaden är inte fastställd.
Enstaka fall, ingen p95-/samtidighets-/fullvalsgaranti. 131 lokala riktade
fall och PR-/main-CI gröna (4 417 pass, 63 skip). Två runtimefiler ändrade,
1009 andra bevarade. Full backup /srv/smako/backups/20261031T213203Z; tidigare användarrader,
miljö, mountar och priser verifierade. Retention complete; inga schemaändringar.

---

# 2026-10-31: Mindre dubbelarbete i faktaladdningen aktiverat

[PR 56](https://github.com/ossebosse/smako/pull/56), main `86cbd41efcf6`.
App `app-b05b953576b7-fc1840af`; scheduler source-ops-8a53beb80e43.
[Mätning](reviews/menu-work-reduction-20261031/REPORT.md) och
[aktiveringsjournal](releases/menu-work-reduction-20261031/ACTIVATED.md).
Onödig djupkopiering/återställning borttagen, deklarationer söks via anropslokala
index med samma exakta kontroller. Alla 54 515 faktaposter/versionen identiska.
Kallt isolerat prov: tidigare timeout 60,024 s, nu verifierad/sparad meny 55,273 s.
Varmt: 26,905 → 24,947 s. Lyckade prov: 110,55 kr.
Första publika menyprovet levererade på **43,547 s**, med passerad checkout, pris 110,55 kr och identisk sparad återläsning. Inga JavaScriptfel. 60-sekundersmålet klarades i detta prov.
Enstaka prov, ingen p95-/samtidighets-/fullvalsgaranti. Prisåterställning cirka
92 s separat. 134 riktade fall, Ruff/compileall och PR-/main-CI gröna
(4 405 pass, 63 skip). Två runtimefiler ändrade, 1009 andra bevarade.
Full backup /srv/smako/backups/20261031T201056Z; tidigare användarrader, miljö, mountar och priser
verifierade. Retention complete; inga schemaändringar.

---

# 2026-10-31: Menytimeout utredd, mindre faktarbete aktiverat

[PR 55](https://github.com/ossebosse/smako/pull/55), main `c5fdd5f91172`.
App `app-cd15469e50f9-fa1f8fd2`; scheduler source-ops-8a53beb80e43.
[Utredning](reviews/menu-timeout-20261031/REPORT.md) och
[aktiveringsjournal](releases/menu-facts-deadline-20261031/ACTIVATED.md).
Två bortkastade faktahashningar tas bort; samtliga 54 515 faktaposter och
slutversionen identiska. Varmt isolerat prov 33,372 → 25,910 s, samma verifierade
110,55 kr. Kallt prov fortfarande timeout 60,017 s; kallstart är inte löst.
De två äldre felreferensernas exakta steg är okända. Första publika provet: **63,032 s**,
110,55 kr, passerad checkout och identisk sparad återläsning. Ny gäst, samma typ av menyval;
ingen omkörning. Inga JavaScriptfel. **Tidsmålet 60 s missades**, även om menyn levererades
och funktionskontrollerna passerade.
140 riktade fall, Ruff/compileall, PR- och main-CI gröna (4 402 pass, 63 skip).
En runtimefil ändrad, 1010 andra oförändrade. Full releasebackup
/srv/smako/backups/20261031T152015Z, tidigare användarrader, mountar och prismanifest verifierade.
Retention complete; ingen schema-/schedulerändring.

---

# Gemensam driftstatus och avgränsad reparation

Senaste appaktivering: [läsbar planinformation](releases/plan-notice-contrast-20261031/ACTIVATED.md).
App `app-2d2181aabfb4-a98bfc56`; scheduler source-ops-8a53beb80e43.
Tre statiska filer; Lund/Malmö ready, användarrader och prismanifest bevarade.
Ny verifierad backup, retention complete. Den tidigare kapacitetsvarningen är borta vid efterkontrollen.

Föregående appaktivering: [förloppspanel, planvy och inköpslista](releases/plan-shopping-ui-20261031/ACTIVATED.md).
App `app-56caf4ab5f6e-d90dabe8`; scheduler `source-ops-8a53beb80e43`.
Lund/Malmö ready; användarrader, mountar och prismanifest verifierade.
Ny verifierad releasebackup; retention complete. Kapacitetsvarningen och
ordinarie backupens tidigare lagringsfel kvarstår. Backend och scheman består.

Föregående appaktivering: [mobilmeny och Översikt, 31 oktober](releases/mobile-overview-20261031/ACTIVATED.md).
App `app-bbf62d741a99-320a0495`; scheduler `source-ops-8a53beb80e43`.
Lund/Malmö ready, tidigare användarrader och prismanifest verifierade.
Ny verifierad releasebackup; retention complete. Den konservativa
kapacitetsvarningen kvarstår. Backend och scheman består.

Föregående appaktivering: [mobilkonfigurator och egna varor, 30 oktober](releases/mobile-configurator-20261030/ACTIVATED.md).
App `app-562afbb53344-92f00d23`; scheduler `source-ops-8a53beb80e43`.
Båda kommunernas readiness, tidigare användarrader och oförändrade
prismanifest verifierades. Retention complete; installerad backup-/schema-
policy består. Den konservativa kapacitetsvarningen och prisernas
åldersvarningar ska fortsatt följas. Nedan följer källaktiveringens belägg.

Se [aktiveringen](releases/stora-coop-syd-base-20261029/ACTIVATED.md).
Stora Coop Lund (2696), Forum Jägersro (3850) och Stadion (3853) har vardera
11237 baspriser från Online Syd och 454 egna kampanjposter. Mindre Coop/X:-tra
är oförändrade. Butiksvalens källmärkning och verklig varusökning är verifierade.
App och scheduler `source-ops-8a53beb80e43`; PR47–49 och slutlig main-CI gröna.
Faktaläsaren följer samma exakta källprodukt för ingredienser och näring.
Versionspolicyn ger distinkta laddade pris-ID:n i båda kommunerna.
Backup `20261029T211156Z`, tidigare användarrader och mountar verifierade.
Recept-/checkoutregler och tvånattspolicy består. Äldre journaler är historiska.

[Senaste Coop-källrättning](releases/coop-remaining-sources-20261029/ACTIVATED.md)
verifierar fyra tomma Malmö-källor och ny kvalificerad/laddad Online Syd-katalog i Lund.
Malmös befintliga butiksscope består. Okända kampanjvillkor ger baspris. Äldre rapporter
nedan är historiska; Windowsregistreringen återstår fortsatt med administratör.

[Coops insamlingsfält rättat 29 oktober](releases/coop-environmental-code-20261029/ACTIVATED.md)
bekräftar de tio tidigare uppdaterade butikerna. De separata Coop-fel som
återstod då är åtgärdade i den senaste källrättningen ovan.

Senaste [samlade betaaktivering](releases/beta-ica-recipes-20261028/ACTIVATED.md)
omfattar ICA-baspriser, hela recept-/beräkningsarbetet och serverhämtning
måndag/torsdag 03:17 svensk tid. Windowsreläets befintliga uppgiftsregistrering
kräver fortfarande administratör; serverstatus bevisar inte dess veckoschema.

[Driftkontroll och dashboardrättning 28 oktober](releases/dashboard-operations-20261028/ACTIVATED.md)
bekräftar ICA-baspriser, återställd Malmö-Willyskvittens och Willys reklamblads-
historik. Journalen skiljer de dåvarande Coop-felen från användbara äldre
priser och från Windowsuppgiftens registrering.

## Prispolicy från 2026-10-15

Kvalificerade baspriser behålls tills en validerad ersättning finns, för alla
kedjor och kommuner. Ålder 36/48 timmar är fortsatt en driftvarning och grund
för återförsök, men spärrar inte i sig butikssökning, beräkning eller publicering.
Kampanjer gäller enbart inom sina källbelagda datum, inklusive sista dagen i
Europe/Stockholm. Vid utgång används produktens baspris om det finns; annars
utesluts erbjudandet. Ordinarie kampanjhämtning och dess återförsök fortsätter.
Rabatter utan slutdatum får inte ärva basprisernas obegränsade giltighet: deras
tidigare 48-timmarsgräns behålls konservativt på inköpsdagsnivå.
Alla källtider, identitetskontroller, kvalitetskrav och insamlingsfel bevaras.
`base_prices_usable` skiljs från `freshness`; STALE betyder inte raderad data.
Se [implementation och verifiering](reports/base-price-retention-20261015.md)
för aktuell aktiveringsstatus.

Kör i `D:\Projects\Smako`. Kräver befintlig SSH-administratörsåtkomst till
`smako`; ingen publik diagnostikendpoint, ny notifieringstjänst eller timer.

```powershell
.venv\Scripts\python.exe -X utf8 scripts\smako_ops.py status
.venv\Scripts\python.exe -X utf8 scripts\smako_ops.py municipalities
.venv\Scripts\python.exe -X utf8 scripts\smako_ops.py incidents
.venv\Scripts\python.exe -X utf8 scripts\smako_ops.py app-incident --request-id 9e96c548-6414-467b-ab7e-3d5e4fe6d779
```

Status läser aktuell Windowsuppgift, senaste relähändelser, kö/kvitto, C:/D:,
serverkapacitet, aktuella baskällor, publicerat/laddat manifest och readiness.
`municipalities` visar samma kedja per registrerad kommun, dess butiksplanering,
väntande laddning och exakt motsvarande lokala reläkvitto. Kommunernas
turordningsjournal redovisas separat; saknad observation är fortfarande unknown.
Inga pris- eller menyanrop, imagebyggen, tester eller full arkivgenomsökning.
Status inkluderar nu även appens senaste 20 HTTP 5xx-metriker inom ett dygn.
`app-incident --request-id ...` läser en exakt referens även utanför detta fönster.
Det lokala verktyget skickar en granskad läsare över befintlig administratörs-SSH;
ingen installation, schemastart eller publik endpoint behövs. SQL är läsande.
Metrikens `created_at` är lagringstid, inte garanterad svarstid. Jämför klientens
`reference` i transportloggen med metrikens `request_id`, inte bara närliggande tider.

Historiska dd12 saknade beständiga exceptionkedjor. Saknat underlag visas som
`unavailable`, även när HTTP-metriken finns. Sedan 2026-10-08 17:02 UTC är
[app-incident-293fc6c49400 aktiverad](releases/app-status-incident-20261008/ACTIVATED.md).
Den versionen
skriver `app-incidents.json` bredvid privat PlanStore, högst 64 incidenter/512 kB,
atomiskt och med skyddat filmode. Där finns start-/statusreferens, ägarkontrollerat
jobb, steg, jobbutfall, kodställen och exceptionkedja utan meddelanden eller lokaler.
Upprepade läsningar räknas som felanrop, **inte** som flera beräkningar.
Pris-ID anges uttryckligen vid HTTP-anropets början; det påstås inte bevisa
beräkningsunderlaget för ett äldre jobb om ett manifest har bytts däremellan.
Indexet är bounded evidence, inte full historik: senaste åtta requestreferenser
och första referensen per incident bevaras. Frånvaro är inte bevis för noll fel.
Skrivfel ger `app_incident_write_failed` med enbart feltyp i skyddad applogg;
ursprungligt HTTP-fel ändras inte. Oavlästa bakgrundsfel har inte fått en ny
jobbjournal i denna etapp. Kontrollerade felprov är inte historisk orsaksbevisning.
Otillgängliga delar är **unknown** med observationstid; senaste framgång är
inte bevis för aktuell drift. Ett importerat Willys-paket kan uttryckligen
vänta på andra obligatoriska källor före publicering och kvittens.

**Ingredienser utan pris i recept från andra sidor** (ägarbeslut 2026-12-16):
`scripts\smako_ops.py missing-prices` visar vilka som saknats oftast, varför och
senast vilken dag. Appen skriver `missing-prices.json` bredvid PlanStore när någon
trycker på Visa ingredienser och pris. Där finns bara ingrediensens namn och antal,
aldrig vem som frågade, vilket recept, plats eller matval.

På servern är samma ingång `python -m grocery_data.ops`. Det lokala verktyget
kör den som UID/GID 10001 genom befintlig SSH/Docker-väg. Windowskontrollen
är läsande; inga uppgifter registreras eller startas av statuskommandot.
Använd `--host`, `--workspace` och `--pwsh` före underkommandot för andra
redan auktoriserade miljöer. Ingen ny rättighet följer av ett CLI-kommando.

## Belägg och reproduktion

```powershell
.venv\Scripts\python.exe -X utf8 scripts\smako_ops.py reproduce --snapshot-id b662192bf600405e9b70476f8d44f667
.venv\Scripts\python.exe -X utf8 scripts\smako_ops.py reproduce --snapshot-id 927a801e126847a184f0515cffc36283
```

Reproduce verifierar ursprungliga råhashar/tider och extraherar Hemköps
butiksfält eller faktiska motstridiga kommersiella poster. Det hämtar inget
och promoverar inget. Högst 32 MB råmaterial läses per reproduktion. Större
fall stoppas tydligt för avgränsad separat granskning, inte som lyckade prov.
Alla kedjor använder samma snapshot-/råreferensväg; källspecifik extraktion
finns där ett konkret kontrakt är känt. Saknade fakta är okända.

Reducerade autentiska regressioner:

```powershell
.venv\Scripts\python.exe -m pytest grocery_data\tests\test_hemkop_picking_contract.py grocery_data\tests\test_operations_diagnostics.py -q
```

Schemafälten heter båda `hasPickingBaseStore`, på två JSON-sökvägar. Parsern
accepterar endast belagd explicit false, bevarar saknat fält och stoppar true,
null eller fel typ. Kampanjkonflikten är källevidens, inte ett trasigt
medlemspris-ID. Två stabilt återgivna skilda erbjudanden tillåts redan.

Hemköp byter kampanjer någon gång natten till måndag. Den 28 december 2026 lästes
Lunds två nätbutiker 03:17–03:43 och fick förra veckans kampanjer, som redan var slut;
Malmös lästes från 04:11 och fick de nya. Ett sortiment som lästs före klockan sex och
där mer än en tiondel av kampanjerna med slutdatum redan var slut läses därför om, tidigast
en timme senare (`read_again_for_the_new_week`).

Hemköps `hemkop-parser-v1.4-delegated-context` bevarar från 2026-10-18 de
ursprungliga butikskontextdokumenten även när en katalogsida delegeras till
den gemensamma Axfood-parsern. Komplett hämtning följd av noll parsade produkter
och `price_context_unverified` kan annars vara adapterfelet från v1.3, trots
att både katalog och butik har korrekt bindning. Kontrollera de faktiska
parserfelen; det generella incidentnamnet `SOURCE_QUALIFICATION_FAILED` räcker
inte för att fastställa orsaken. Se [rättning och driftbevis](releases/source-recovery-20261018/REPORT.md).

Willys har sedan 2026-10-15 en separat verifierad motsvarighet:
`willys-parser-v6-picking-contract` granskar exakt butik och explicit false i
både butikskatalog och aktiv butikskontext. Serverns parserrättning är aktiv;
installerat Windows-paket och faktisk schemaversion redovisas separat i
[aktiveringsrapporten](releases/willys-picking-20261015/ACTIVATED.md).
Gamla godkända v3/v4/v5-paket kan omkvalificeras utan nya observationstider.
Använd ordinarie reläåterleverans för ett komplett väntande paket så att även
kommunal inventering och slutligt publiceringskvitto följer med.

Ett 422-fel för en vald priskontext kan gälla en separat fysisk erbjudandekanal
trots readiness 200 för de obligatoriska baskällorna. Kontrollera därför just
den valda kontexten och dess adapter mot aktuellt manifest. Vid källbyte provas
också ett tidigare sparat, godkänt butiksurval; byt inte automatiskt till en
annan butik eller priskanal. Stortorgets följdfel berodde på äldre härledda
registermetadata, inte utgångna kampanjer. Se
[rättningen för sparade reklambladsregister](releases/willys-flyer-inventory-20261015/REPORT.md).

## Aktuellt incidentindex och varningar

Befintlig `run_daily_refresh.py` uppdaterar under operationslåset
`reports/operations/source-incidents.json` och `drift-indicators.json`.
Den senaste skyddade `refresh-runner-status.json` visar eventuellt indexfel.
Max 128 incidenter och 2 MB index, atomisk ersättning; stora råfiler refereras.
Indexformat v2 skiljer kommersiella incidenter efter verklig produkt och
motstridiga villkor. Vid övergång bevaras ett litet v1-index, varefter aktuellt
index byggs om från oförändrade snapshots. Inga råarkiv dupliceras.
Första körningen granskar högst senaste 100 snapshots; äldre historik är inte
automatiskt återräknad. Därefter inkrementellt med återbesök av pågående jobb.
Samma signatur slås samman och räknar nya jobb, inte statuspollningar.
Källåterhämtning markeras separat från lyckad publicering/laddning/kvittens.
Historisk runtime utan bevis visas som unknown; parserversion kommer från DB.

Varningar omfattar obligatorisk felkälla, försenad publicering, diskmarginal
och färskhetsrisk. 75 minuter är en konservativ behandlingsuppskattning från
den uppmätta återhämtningen på cirka 65 minuter, ingen garanti eller ny
giltighetstid. Fördröjd publicering varnas efter samma 75 minuter. Reläaktivitet
varnas lokalt efter 10 timmar (ordinarie åtta timmars intervall plus marginal).
Servern kan inte bevisa Windowsaktivitet när datorn inte är nåbar.

Ingen extern notifiering är konfigurerad av verktyget. Statusfilerna är
skyddade driftindikatorer; inget mejl/larm påstås skickat. Repetition uppdaterar
last_seen, återhämtning och återkomst är separata övergångar.

## Tillåtna åtgärdsklasser

Vid utrymmesbrist: läs [lagringsrapport och säker arkivering](storage-maintenance.md).
Den skiljer aktiv data från kalla testkopior och delad Dockerlagring, dokumenterar
backupens rättade åtkomstfel och innehåller återställningsanvisningar. Följ samma
driftlås; en historisk cleanup-plan får inte köras om utan ny referensgranskning.

Willys checkpoints från `84b2de8` använder verifierad gränsgeometri och
källmetadata som identitet. SCB:s WFS-`timeStamp` och yttre `observed_at`
ändrar inte identiteten; originalets råhash kontrolleras ändå och bevaras.
Identitetsschema 1 återanvänds inte av schema 2. Ett första försök efter
uppgradering kan därför behöva hämta butiker igen. En checkpoint är enbart
hämtstöd: ordinarie insamling, artefaktvalidering, import, publicering och
beständig kvittens krävs fortfarande. Se [verifieringen](releases/source-recovery-20261018/REPORT.md).

Från `2464596` reserverar reläet 45 minuter för import/publicering och använder
samma gräns för SSH-svaret, inom oförändrat totalt körfönster. En förlorad
transportrespons är fortfarande ett okänt utfall: kontrollera serverjobbet och
driftlåset innan återleverans. Den befintliga importvägen kan kvittera en exakt
redan publicerad och laddad artefakt utan att bygga om eller förnya källtider.

| Klass | Åtgärd |
| --- | --- |
| A, rutin | Giltig artefakt återlevereras genom ordinarie relä; publicering återupptas; transport återförsöks begränsat. |
| B, kod | Reproduktion, avgränsad granskad diff, negativa prov, versionsbundet källpaket och kontrollerad aktivering. |
| C, extern motsägelse | Behåll spärren; ett nytt helt sammanhängande försök, aldrig välja första/sista/billigaste raden. |
| D, operatör | Nya rättigheter, kapacitet eller policybeslut; verktyget kringgår inget. |

`repair` kräver incident-ID och full signatur från aktuell diagnos samt exakt
granskad `--runtime`. Förhandskontrollen är standard; `--apply` krävs för
skrivning. Den tar befintligt kernel-lås, kontrollerar tillstånd igen och
vägrar om källan, incidenten eller runtime ändrats. Exakta argument finns i:

```powershell
.venv\Scripts\python.exe -X utf8 scripts\smako_ops.py repair --help
```

Välj `--action replay` för färska sparade schemafel efter verifierat ändrad
parser, `retry` för understött avgränsat Hemköp-kontextförsök eller `publish`
när samtliga obligatoriska baskällor är kvalificerade och användbara. Ingen generell
retry-adapter fabriceras för andra kedjor: deras befintliga driftjobb används.
Resultatet journalförs; samma incident/snapshot/åtgärd/runtime startas högst en
gång. Ett avbrott med kvarstående running-post ska granskas mot verkligt jobb,
inte repareras genom att radera journalen. Globala backoffhistoriken raderas
inte. Källans retry-deadline och hastighetsgränser gäller fortsatt.

Den levande gemensamma källdatabasen ska använda SQLite WAL med FULL-durabilitet.
Managed refresh och guarded replay säkerställer läget under operationslåset,
även efter återställning. Detta låter konsumenterna läsa committade produktfakta
under insamling/import. Ändra aldrig journalformatet på slutna hashbundna arkiv,
godkända kommunala källdatabaser eller byggkopior. Använd befintlig SQLite-backup
för en konsistent kopia inklusive committad WAL, inte en filkopiering av enbart
huvudfilen. SQLite beskriver beteendet i [WAL-dokumentationen](https://sqlite.org/wal.html).
Diagnostikens rågränser är 32 MB per fil och 128 MB per katalog; varje hash och
ursprunglig observationstid måste fortfarande verifieras före replay.

Öppna deterministiska schemafel begränsar berörda onlinekontexter i de verifierade
Hemköp-/Coop-adaptrarna tills granskad reparation/återhämtning. Andra tillåtna
butiker i samma kedja bevaras. Fysiska erbjudandefel blockerar inte onlinebasen.
Övriga adaptrar behåller sina befintliga återförsök och tydlig incidentrapport;
inget nytt generellt hämtkontrakt antas. Ett hold är aldrig ett
färskhetsgodkännande; åldersvarningarna vid 36/48 timmar gäller fortfarande.

Efter varje åtgärd: status → alla fem verkliga observationer → samma aktiva och
laddade manifest → `/ready` → beständigt reläkvitto → publik/personlig meny,
audit och sparad GET under separata verifieringsidentiteter. Bevara gamla
revisioner; byt aldrig tillbaka till en äldre databas.
