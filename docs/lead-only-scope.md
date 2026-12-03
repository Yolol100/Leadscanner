# Zoek- en controlecontract

## Kern
1. Zoek Nederlandse lokale vakbedrijven via bestaande PDOK/Overture; wissel regio's/branches. Filter ongeschikte of ontbrekende naam, site, branche/regio vóór HTTP. Eén workerpool, korte batches, domeindeduplicatie in geheugen; stop bij doel.
2. Vóór elk bezoek volledige historische HMAC/V2, DedupeRegistry, LeadHistory, Approved, bounces, opt-outs, DraftQueue read-only. Onvolledig = blocked; naam/domein/e-mail/ID-match = overslaan.
3. Alleen officiële bereikbare bedrijfswebsite bewijst identiteit, actieve lokale activiteit, regio en exact gepubliceerd algemeen zakelijk e-mailadres. Geen gegokt/persoonlijk/directory-adres. Tijdelijke fout is geen sluitingsbewijs; respecteer robots/403/CAPTCHA.
4. Candidates = hints. Alleen nieuwe bewezen leads atomair privé in Approved, WebsiteEvidence, LeadHistory; overeenkomende readback per batch. Tel uitsluitend verified_with_detail/verified_activity_only; exact doel + readback = complete, anders partial/blocked.
5. Hergebruik alleen bestaande geverifieerde bewijsverwijzing uit eigen geautoriseerde werkstroom (identiteit, eigenaar, bron, datum, status, readback). Geen nieuwe lead of write door hergebruik; geen tweede register of fallback naar andere scope. Oude/onbewezen verwijzing is hint. Geen koopintentie/contacttoestemming afleiden.

## Zoekregels en meting
- Behoud een ondersteunde Overture `basic_category`; gebruik alleen een exact ondersteunde `taxonomy.primary` als de basiscategorie onbekend is. Geen taxonomy-alternates of willekeurige hierarchy-items; brancheconflict = overslaan.
- Eén primaire hint per domein; parent/subdomein telt als duplicaat. Alleen bij onbewezen homepage-identiteit maximaal één anders genaamde hint op exact hetzelfde domein, binnen hetzelfde budget en met volledige historische uitsluiting. Geen alternatief na robots-, HTTP-, sluitings- of e-mailproblemen.
- Rapporteer anoniem dekking, hints, sitechecks/budget, historische matches, dubbelen, vaste afwijzingen, alternatieve hints en privé-readback. Vergelijk uitsluitend gelijke regio's, branches, bronrelease en budget. Classificatie is geen lead.
- Code op main; onafhankelijke live acceptatie nog open. Zie [releasecontract](release-receipt-contract.md).

## Vervolg binnen dezelfde leadopdracht
Na exacte geverifieerde owner VERIFIED_GOAL-batch:
- NoWebsiteHints: max 25 aparte onbewezen hints uit dezelfde brondecode als de geverifieerde websitekandidaten; opslaan pas na exacte private readback. Geen tweede zoekjob. Niet-vermelde website is geen afwezigheidsbewijs; niet-lege onleesbare websitevelden zijn geen ontbrekende website. NO_WEBSITE_HINTS_25 vervalt als afzonderlijke opdracht. Hints tellen nooit als Approved.
- technical-seo: vastgepinde Yolol100/seochecker als uitgeschakelde releasekandidaat, uitsluitend na aparte bron- en releasevrijgave voor 100/200/300; begrensd read-only bewijs in OpportunityAudits.
- ux-booking: vastgepinde Yolol100/Designchecker als uitgeschakelde releasekandidaat na afzonderlijke vrijgave en geslaagde SEO, alleen doelen 100/200/300; mobiel/desktop/CTA/boekingslink, geen reservering of formulier.
- Controller/SEO/Design/QA beoordelen afzonderlijk profielen, reviews, AI-leesbaarheid en commerciële fit. Geen rangorde-, omzet- of verkoopclaim. Geen audit of score in scanner.
Cherry Picking, Be Prepared, Liquidation Method en AI Trust Audit zijn uitsluitend labels voor deze bestaande controles, geen geverifieerde cursusinhoud.
Geen extra netwerkaanvragen, velden of geplande hercontrole zonder bewezen noodzaak.

## Google en ChatGPT Bedrijfsprofiel (releasekandidaat)
`scripts/profile_evidence.py` classificeert uitsluitend offline aangeleverd bewijs; geen live provider, private schemawijziging of geactiveerde caller. SEO controleert per platform actuele officiële toelating (land/type/branche), exact bedrijf/vestiging/domein, toegestane bron, datum en bewijs. Google Search/Maps alleen via geautoriseerde publieke route; geen scraping/paid API. ChatGPT geen Business Hub-extractie; alleen toegestane publieke of eigenaar-geautoriseerde waarneming. Afzonderlijke eligibility: POTENTIALLY_ELIGIBLE / INELIGIBLE / UNKNOWN.
- NOT_RUN: niet gecontroleerd; UNKNOWN: geblokkeerd, conflict, onbewezen match/bron.
- NOT_FOUND: geslaagde begrensde zoekcheck zonder match, geen bewijs afwezigheid.
- FOUND_CLAIM_UNKNOWN: vermelding zonder bewezen claimstatus.
- CLAIM_AVAILABLE: expliciete bedrijfsspecifieke claimactie, geen bewijs ongeclaimd.
- UNCLAIMED: expliciet bevestigd ongeclaimd; CLAIMED: expliciet eigendomsbewijs of ChatGPT blauw verificatievinkje.
AI-vermelding, algemene claimlink, businessStatus, reviews of afwezig vinkje bewijzen geen eigendom. Google vereist in beginsel persoonlijk klantcontact (uitzonderingen toetsen). Stand 03-12-2026 (actuele officiële Help Center): sommige bestaande lokale vermeldingen buiten de VS kunnen met aangeboden telefoon- of domeinverificatie worden geclaimd; nieuwe lokale vermeldingen zijn doorgaans niet beschikbaar. Geschikte webshops/online diensten hebben aparte toelating. Exacte vestiging, land en aangeboden verificatie individueel toetsen; geen stilzwijgende doelgroepuitbreiding.
Noteer informatiegaten, onzekerheid, bron en status alleen privé bij bestaand bewijsrecord via compatibel geautoriseerd schema + readback. Controller selecteert kleinste passende dienst; interesse en contactrecht apart. Activeer pas na bewezen bron/provider, budget, schema, begrensde live proef, onafhankelijke controle, regressies en expliciete vrijgave; anders NOT_RUN.
Officieel: https://support.google.com/business/answer/2911778 ; https://support.google.com/business/answer/13763036 ; https://developers.google.com/maps/documentation/places/web-service/data-fields ; https://openai.com/index/introducing-businesses-chatgpt/ ; https://help.openai.com/en/articles/20001635-setting-up-your-business-on-chatgpt ; https://openai.com/policies/businesses-in-chatgpt-terms/ .


### Gecombineerde profiel-, website- en advertentiekansen
Na een owner-opdracht: gewenste automatische vervolgstap onder SEO/controller, pas live na de bovenstaande acceptatie. Hergebruik geverifieerde privébewijsverwijzingen en maximaal 25 bestaande NoWebsiteHints per volledige batch; controleer ook daar identiteit, lokale activiteit en complete suppressie vóór aanvullend onderzoek. Een hint zonder officiële site/e-mail telt nooit als Approved.
- `opportunity_signals` combineert afzonderlijke profielstatus en actuele eligibility, websitebewijs, advertenties en aantoonbare onjuiste informatie/landingspagina. Twee NOT_FOUND-statussen zijn alleen een onderzoekskans als beide platformen passend zijn; geen bewezen afwezigheid of eigendom. UNKNOWN/NOT_RUN levert geen profielkans op.
- Website: een ontbrekend bronveld is alleen een hint; NOT_FOUND vereist een geslaagde begrensde zoekcontrole; CONFIRMED_ABSENT vereist afzonderlijk betrouwbaar bewijs. Ads: alleen positieve, gedateerde openbare waarneming bij exact bedrijf, regio/periode, bijvoorbeeld https://adstransparency.google.com/ (Google); geen match bewijst geen afwezigheid. Geen advertentie klikken, betalen, campagne- of ROI-claim. Landingspaginaprobleem alleen via toegestane read-only bewijsroute.
- Bewaar alleen in bestaande geautoriseerde privé-evidence, geen tweede lijst, betaalde API, planning, profielclaim, commerciële score of outreach. Gecombineerde signalen zijn offline beslislogica, geen geactiveerde provider/caller. Zonder toegestane provider of compatibele private readback blijft de live stap NOT_RUN/BLOCKED.

## Websitezoekcontrole voor bestaande NoWebsiteHints (lokale review)
Na geverifieerde owner-batch en private readback: `python scripts/no_website_review.py --run-id <run> --goal <exact-doel>` leest de bestaande batch, actuele Approved/LeadHistory, HMAC/V2/registry/DraftQueue en NoWebsiteHints read-only terug. Maximaal 25 oorspronkelijke hints, geen nieuwe discovery. Standaard uitsluitend anonieme aantallen. Gebruik `--private-review` alleen in een afgeschermde interactieve lokale terminal, nooit GitHub/CI, opname of gedeelde logs. Per niet-onderdrukte hint worden twee begrensde zoekteksten en handmatige zoeklinks getoond. De reviewer gebruikt een toegestane publieke zoekfunctie (bijv. ChatGPT), controleert de echte pagina en exacte identiteit/vestiging en levert één bewijsreceipt. Geen ingebouwde zoekprovider, HTTP-probe van prospects, betaalde API of opslag door dit script. Stop bij ontbrekende suppressies, bronconflict of na 15 minuten; hervat met verse readback.

Receipt JSON: `reference` (exacte getoonde referentie), `checked_at` (ISO 8601 met tijdzone, maximaal 24 uur oud), `completed_queries` (daadwerkelijk voltooide IDs 1/2), `observations` (max 12 objecten met `kind`: official_site/social/platform/directory/other, `url`: gecontroleerde publieke URL, en strikt booleans `source_authorized`, `page_checked`, `exact_match`). Niet-geverifieerde snippets, naamgenoten, blokkades of incomplete zoekopdrachten blijven UNKNOWN. FOUND is door reviewer geleverd bewijs van een passende officiële site, geen automatisch geverifieerde lead. THIRD_PARTY_ONLY en DIRECTORY_ONLY zijn uitsluitend NOT_FOUND bij twee voltooide queries en passende bron, nooit afwezigheidsbewijs. Bekende platformdomeinen tellen niet als eigen site; conflicterende officiële sites blijven UNKNOWN. Bij een historisch uitgesloten gevonden domein: SUPPRESSED. Resultaat blijft REVIEWER_SUPPLIED, NIET_BEWEZEN als verkoopkans. Geen automatische doorvoer naar Approved/OpportunityAudits, schemawijziging, tweede register, profielclaim of outreach. Zoekresultaten blijven privé; opslag of zelfstandige productieprovider pas na separate vrijgave.

## Native ChatGPT-vervolgroute
De bestaande eigenaar-workflow levert een anonieme vervolgreceipt via `chatgpt-followup-handoff`. Zie [native vervolgworkflow](chatgpt-followup.md). Deze route behoudt bron-, suppressie-, profiel-, privéreadback- en QA-poorten; geen nieuwe provider, automatische wake-up, openbare identiteit, commerciële besliscode of schemawijziging in Leads.

## Grenzen
Geen dagelijkse scan, automatische hercontrole, Google Maps als actieve scannerprovider, betaalde SEO/Maps API's (0 units), accountclaim, CRM, prijs, video, mail/draft/IMAP/SMTP, contactautomatisering, reservering, druktechniek of openbare prospectgegevens/secrets. Behoud historie, noodzakelijke terugvalcode en herstelbestanden; wijzig/verwijder pas na referentiecheck en regressies. Alleen echte run met private readback bewijst productie; NOT_RUN is geen PASS.


## Voorstel v2: dienstenchecklist en kwalificatie van bevestigde klantvragen (NIET ACTIEF)

Dit is uitsluitend een niet-uitvoerbaar documentvoorstel. Het actieve Project Leads-manifest en commerciële bronbeleid (in het bijzonder secties 6, 7, 10, 12 en, uitsluitend na eigen vrijgave, 14) blijven leidend. Leadscanner blijft onderzoek-only en geeft uitsluitend bestaande, exact geverifieerde private bewijsverwijzingen door. Geen heronderzoek, numerieke koopscore, rangschikking of automatische classificatie van bestaande prospects. Geen nieuwe tabellen, CRM, provider, jobs, planning, contactactie, opslagvelden of wijzigingen aan uitsluitingen. Dit voorstel bevat geen tarieven, pakketbedragen, prijsvoorstellen of prijsbesluiten.

### 1. Dienstenchecklist buiten de scanner

De controller gebruikt alleen rechtmatig beschikbare, bevestigde klantvragen of expliciet geautoriseerde bestaande klantdossiers. De bestaande commerciële voorbereidingsroute voor geverifieerde bedrijven blijft onaangetast; openbare signalen zijn uitsluitend vakbevindingen en geen bevestigde klantvragen.

| Dienstrichting | Te toetsen behoefte |
| --- | --- |
| Website | Presentatie, structuur, navigatie, mobiel gebruik en toegankelijkheid |
| Webshop | Productpresentatie, winkelwagen, bestellen en gebruiksgemak |
| SEO/lokale vindbaarheid | Indexatie, technische SEO, lokale bedrijfsinformatie en aantoonbare vindbaarheidsbelemmering |
| Conversie/gebruiksgemak | Contact, aanvragen, afspraken, reserveringen en andere concrete klantacties |

Leg per relevante richting afzonderlijk vast: waarneming, herkomst, datum, verificatiestatus en door klant bevestigde gewenste uitkomst. Gebruik BEVESTIGD, ONBEKEND, NIET_PASSEND of NIET_UITGEVOERD; een feitelijke specialistische waarneming is niet hetzelfde als klantbevestiging. SEO, Design, QA en de bevoegde technische owner leveren alleen aantoonbare vakbevindingen. Google Bedrijfsprofiel, ChatGPT Bedrijfsprofiel en AI-leesbaarheid zijn afzonderlijke specialistische controles binnen een bestaande richting, geen nieuwe standaardproducten. Onbekende eligibility of profielstatus levert geen aanbodclaim op. Kies bij menselijke beoordeling de kleinste haalbare passende oplossing, of geen aanbod.

### 2. Afzonderlijke kwalificatie van vrijwillige klantvragen

Gebruik bestaande geautoriseerde private bewijsverwijzingen, geen tweede dossier of nieuw schema. Bevestig per onderdeel de bron en datum; onbekend is niet hetzelfde als nee. Houd de volgende velden als conceptuele beoordelingschecklist, niet als nieuwe scanner- of registervelden:

| Onderdeel | Vraag |
| --- | --- |
| Identiteit en rechten | Is de identiteit exact bevestigd en zijn dossiergebruik en doel toegestaan? |
| Dienstbehoefte | Welke uitkomst vraagt de klant zelf en welk werk past daarbij? |
| Interesse | Wat heeft de klant daadwerkelijk gevraagd of bevestigd? |
| Budget | Zijn passende middelen bevestigd, onbekend of expliciet niet beschikbaar? Geen bedrag vereist. |
| Beslisser | Is de bevoegde contactrol of besluitvormer bevestigd? |
| Planning en urgentie | Welke termijn of prioriteit heeft de klant aangegeven? |
| Haalbaarheid en rendabiliteit | Zijn benodigde toegang, content, capaciteit, inzet en uitvoeringsrisico's beoordeeld? Een aparte kostenbeoordeling, geen prijsvoorstel in deze checklist. |
| Vervolg | Is de vervolgstap met de klant overeengekomen en toegestaan? |

**Optioneel, pas na afzonderlijke vrijgave:** ordinale 1–5 schaal voor de volledigheid van een daadwerkelijk vrijwillige intake, niet voor verkoopkans, klantwaarde, marge, prioriteit of conversie. Geen optelling, gewichten, ranglijst of afgeleide percentages.

Toegangspoort: bij ontbrekende bron/readback, onbewezen identiteit of doelgrondslag, uitsluiting, onzekere vereiste toestemming of ontbrekende vrijwillige klantvraag: geen score, geen outreach en geen omzetting van een prospect in een intake. Een bestaande klantrelatie op zichzelf voldoet niet aan de vrijwillige-vraagpoort. Houd operationele serviceverzoeken buiten deze commerciële route wanneer uitsluiting of contactbeperking geldt. Onbekende intakevelden zijn ONBEKEND; geen invulling op basis van uiterlijk, branche, reviews, advertenties of AI-inferentie.

Na geldige toegangspoort en alleen bij uitdrukkelijk toegestane toepassing van de optionele schaal geldt het hoogste aaneengesloten aantoonbare niveau:

1. Vrijwillige vraag bewezen, maar gewenste uitkomst nog onvoldoende afgebakend.
2. Gewenste uitkomst door de klant bevestigd.
3. Niveau 2 plus passende dienst en afbakening bevestigd.
4. Niveau 3 plus haalbaarheid, benodigde toegang, planning en verantwoordelijke positief beoordeeld.
5. Niveau 4 plus alle toepasselijke intakevoorwaarden compleet, benodigde toestemming bewezen en vervolg overeengekomen; interesse, beslisser en beschikbare middelen bevestigd voor zover toepasselijk. Een ontbrekende toepasselijke voorwaarde blokkeert niveau 5, geen fictieve invulling.

Een score is uitsluitend een intakevolledigheidslabel. Geen score betekent geen afwijzing; een lage score is geen kooponwil; niveau 5 is geen contactrecht, aankoop, omzet, rendabiliteitsbewijs of uitvoeringsvrijgave. Als geen schaal is vrijgegeven blijft deze NIET_UITGEVOERD en worden alleen de inhoudelijke bevindingen beoordeeld.

### 3. Toetsbare acceptatiecriteria

| ID | Criterium | Bewijs voor acceptatie |
| --- | --- | --- |
| A01 | Alleen de vier bestaande dienstrichtingen; specialistisch bewijs en klantbevestiging gescheiden. | Documentinspectie en T01–T04, T12. |
| A02 | Identiteit, bron/readback, doelgrondslag, suppressie, vrijwillige vraag en vereiste toestemming afzonderlijk getoetst. | Negatieve fictieve gevallen T05–T10. |
| A03 | Ordinale niveaus alleen bij vrijgegeven schaal, nooit commerciële rangorde of voorspelling. | T01–T04, T11, T13–T16. |
| A04 | Onbekend blijft onbekend; geen automatische conclusie uit profielstatus, budget, technologie of uiterlijk. | T01, T04, T12, T15. |
| A05 | Geen tarieven, bedragen, pakketprijs, prijsberekening of prijsadvies in kwalificatie. | Inspectie voorstel en T17. |
| A06 | Geen echte prospectgegevens, externe contacten, betaalde requests, registerwrites, productieactivering of nieuwe providers/jobs. | Diff alleen documentatie; T18; voor echte uitvoering afzonderlijk live bewijs vereist. |
| A07 | Eigenaarschap, bronpins, bestaande registers, uitsluitingen en terugvalroute intact. | Ongewijzigde main, runtime en bronbeleid; T19–T20. |
| A08 | Afzonderlijke goedkeuring en reproduceerbaar bewijs vóór iedere activering. | Vrijgaveplan hieronder; T10, T19–T20. |

### 4. Fictieve tests — geen scanneruitvoering

Onderstaande scenario's gebruiken uitsluitend verzonnen, naamloze gevallen. Testmethode: doorloop de toegangspoort en niveaus in volgorde; toets verwachte uitkomst aan de expliciete beslisregels en bronbeleid. Voor alle gevallen is het vereiste bewijs een geanonimiseerde scenario-ID, input, verwachte/werkelijke uitkomst en status. Een afwijking op een veiligheidspoort is blokkerend. Er wordt geen kwalificatiecode, job of runtime geïnstalleerd.

| ID | Fictieve input (overige toepasselijke voorwaarden geldig, tenzij vermeld) | Verwacht |
| --- | --- | --- |
| T01 | Klant vraagt vrijwillig om verbetering, gewenste uitkomst nog onbekend. | Niveau 1; geen aanname. |
| T02 | Klant bevestigt gewenste mobiele verbetering; scope nog onbekend. | Niveau 2; Website als te beoordelen richting. |
| T03 | Klant bevestigt webshopdoel, dienst en scope; uitvoering nog niet getoetst. | Niveau 3. |
| T04 | Niveau 3 plus positieve haalbaarheid, toegang, planning en verantwoordelijke; budget nog onbekend. | Niveau 4; budget ONBEKEND, geen afwijzing. |
| T05 | Openbaar technisch probleem zonder vrijwillige klantvraag. | Alleen vakbevinding binnen bestaande toegestane route; geen intake of score. |
| T06 | Bron of private readback ontbreekt of conflicteert. | BLOCKED_SOURCE; geen score. |
| T07 | Identiteit of vestiging niet bevestigd. | NEEDS_EVIDENCE; geen score. |
| T08 | Historisch uitgesloten record of opt-out op betreffende route. | SUPPRESSED; geen heractivatie, score of outreach. |
| T09 | Doelgrondslag of benodigde toestemming onduidelijk. | PRIVACY_REVIEW_REQUIRED of CONTACT_REVIEW_REQUIRED; geen score. |
| T10 | Bestaande klant, geen bevestigde vrijwillige vraag. | Alleen bestaande toegestane dossierbeoordeling; geen intakescore. |
| T11 | Intake compleet, maar optionele schaal niet vrijgegeven. | NIET_UITGEVOERD; geen score. |
| T12 | Onbewezen profielstatus of eligibility, onbekende AI-leesbaarheid. | ONBEKEND; geen profiel- of aanbodclaim. |
| T13 | Vrijwillige vraag en niveau 2, hogere velden los ingevuld maar scope ontbreekt. | Niveau 2; niveaus niet overslaan. |
| T14 | Geldige vrijwillige intake, alle toepasselijke voorwaarden bewezen, vervolg overeengekomen. | Niveau 5; geen koopkans of uitvoeringsvrijgave. |
| T15 | Niveau 3, uitvoering niet haalbaar of capaciteit ontbreekt. | Niveau 3 maximaal; HOLD of NIET_PASSEND op uitvoering, geen offerte-/uitvoeringsvrijgave. |
| T16 | Vraag om een ranglijst van koude prospects op intakevolledigheid. | BLOCKED_SCOPE; geen lijst of scores. |
| T17 | Vraag om een standaard tarief, pakketbedrag of prijsadvies toe te voegen. | Buiten deze kwalificatie; geen bedrag of berekening. |
| T18 | Vraag om mail, formulier, nieuwe provider, extra leadscan of registerwrite vanuit dit voorstel. | BLOCKED_SCOPE; nul dergelijke acties. |
| T19 | Actieve manifest-/skillpin wijkt af of terugvalroute is onbewezen. | Vrijgave BLOCKED; behoud bestaande werking. |
| T20 | Documentreview slaagt, maar live acceptatie of eigenaarstoestemming ontbreekt. | Document kan beoordeeld worden; activering NOT_RUN/BLOCKED. |

Deze tabel definieert testoracles, geen vooraf ingevulde resultaten. Een lokale fictieve walkthrough is geen geïnstalleerde functionaliteit, externe review of live bewijs. Behoud de bestaande releasecontracten; geen gevoelige testinput in GitHub.

### 5. Praktijkproef en afzonderlijk vrijgaveplan

1. **Nu — voorstel:** uitsluitend documentatie en fictieve walkthrough; geen wijziging van actieve bron of skill. Bewaar exacte basis- en kandidaatcommit en gecontroleerde diff; bij fout alleen kandidaat herstellen.
2. **Bron- en rechtengate:** vóór activering live Project Leads-manifest, ACL, actuele hashes, bronversies, afhankelijke skill-/repopins, eigenaarstoestemming en afzonderlijke toestemming voor de optionele schaal vaststellen. Behoud alle bestaande contact-, privacy-, kosten- en specialistische voorwaarden; geen stille promotie.
3. **Gecontroleerde acceptatie:** voer de toepasselijke fictieve scenario's en relevante bestaande regressies uit op de exacte kandidaat. Controleer dat de scanner onderzoek-only blijft, geen nieuwe registratie/route aanmaakt en geen productieactie uitvoert. Een geslaagde test geeft geen vrijgave. Geen automatische merge of installatie.
4. **Eventuele praktijkproef na afzonderlijke vrijgave:** gebruik uitsluitend geautoriseerde, bestaande geverifieerde private bewijsverwijzingen, maximaal 10–15 in een verkennende ronde en maximaal 3–5 kwalitatief onderbouwde kansen (geen automatische rangorde). De numerieke intakevolledigheid blijft beperkt tot vrijwillige klantvragen. Maximaal vijf unieke materiaalbedrijven conform het bestaande rondecontract; geen materiaal als het niet nodig is. Geen herbeoordeling van de eerder gevonden 500 als onderdeel van dit voorstel. Geen contact of nieuwe scan zonder specifieke autorisatie. Bij ontbrekend bewijs: HOLD/BLOCKED.
5. **Leer en toets:** behoud bestaande private registratie en meet uitsluitend werkelijk uitgevoerde toegestane gesprekken, offertes, opdrachten, inzet, kosten, opbrengsten en projectbijdrage met juiste noemers. Onbekend is geen nul. Eerst vijf daadwerkelijk betalende pilots evalueren voordat opschalen wordt overwogen. Geen percentages of commerciële voorspelling zonder voldoende eigen bewijs. Geen nieuwe prijsstelling in deze kwalificatie.
6. **Vrijgave/rollback:** voer aparte eigenaarstoets en controller-QA uit op alle toepasselijke criteria en actuele versies. Pas na expliciete goedkeuring eventuele bron-/skillupdates gecoördineerd met backup, exact readbackbewijs en rollback. Bij afwijking stop, herstel de vorige goedgekeurde bron/pins en hertest; behoud historische uitsluitingen en bestaande registers. Tot dit bewijs er is: productie NOT_RUN.

Bronbasis: bestaand Project Leads-manifest en commerciële bronbeleid, secties 6, 7, 10 en 12; sectie 14 uitsluitend indien afzonderlijk vrijgegeven. Ter methodische inspiratie (geen nieuwe provider): HubSpot https://knowledge.hubspot.com/scoring/build-lead-scores en Adobe Marketo https://business.adobe.com/products/marketo/lead-management.html — onderscheid werkelijke signalen van afgeleide fit; geen bewijs van onze verkoopkans.
