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


## Voorstel: dienstenchecklist en kwalificatie van bevestigde klantvragen (NIET ACTIEF)

Dit is een niet-uitvoerbaar wijzigingsvoorstel. Het huidige Project Leads-manifest en commerciële bronbeleid, secties 6, 12 en 14, blijven leidend. Leadscanner blijft beperkt tot onderzoek en geverifieerde private readback; bestaande leadgegevens, uitsluitingen, jobs, bronpins en providerrechten worden niet gewijzigd. Geen numerieke koopscore, commerciële ranking of automatische classificatie van de gevonden prospectlijst. Geen nieuwe tabel, CRM, provider, planning, persoonsgegevens of contactactie.

### Dienstenchecklist buiten de scanner

Gebruik uitsluitend rechtmatig beschikbare, bevestigde klantvragen of expliciet geautoriseerde bestaande klantdossiers via webactueel-workflow. Beoordeel per dienstrichting: BEVESTIGD, ONBEKEND, NIET_PASSEND of NIET_UITGEVOERD, met bron/datum en korte zakelijke toelichting. Een publiek signaal bewijst geen klantvraag.

| Bestaande dienstrichting | Bevestigde klantvraag / bestaande vakbevinding |
| --- | --- |
| Website | Gewenste verbetering van presentatie, structuur of mobiel gebruik |
| Webshop | Gewenste verbetering van product-, winkelwagen- of bestelervaring |
| SEO/lokale vindbaarheid | Bevestigde behoefte aan vindbaarheid; onderbouwde SEO- of profielbevinding |
| Conversie/gebruiksgemak | Gewenste verbetering van contact, aanvragen, afspraken of reserveringen |

Bedrijfsprofielen en AI-vindbaarheid zijn geen nieuwe standaardproducten. Gebruik alleen afzonderlijk toegestane specialistische bevindingen. Onbekende profielstatus of platformtoelating blijft ONBEKEND/NIET_UITGEVOERD. Kies na menselijke beoordeling de kleinste haalbare dienst of geen aanbod. Prijzen, tijd, kosten en contracten blijven afzonderlijk onder de bestaande commerciële bron.

### Optionele 1–5 beoordelingsschaal voor intakevolledigheid (concept)

Deze schaal meet uitsluitend hoe volledig een vrijwillige klantvraag is onderbouwd, niet kans op verkoop, verwachte omzet of commerciële waarde van een ongevraagd prospect. De niveaus zijn ordinaal; niet optellen, omrekenen naar conversiepercentages of gebruiken om koude bedrijven te rangschikken.

1. Vraag nog onvoldoende afgebakend.
2. Gewenste uitkomst door klant bevestigd.
3. Beoogde dienst en afbakening bevestigd.
4. Ook haalbaarheid, benodigde toegang, planning en verantwoordelijke beoordeeld.
5. Alle toepasselijke intakevoorwaarden aantoonbaar compleet, inclusief overeengekomen vervolg en benodigde toestemming.

ONBEKEND blijft apart; geen score bij ontbrekende rechtmatige grondslag of onbevestigde identiteit. Een lage score is geen afwijzing. Een hoge score is geen koopkans, omzetvoorspelling, contactrecht of uitvoeringsvrijgave.

### Route en vrijgave

Leadscanner -> bestaande exacte private readback -> controller ontvangt bestaande bewijsverwijzing -> eventuele afzonderlijke, geautoriseerde klantintake en specialistische beoordeling. Geen automatisch vervolgonderzoek of scorejob in Leadscanner. Een ongevraagde prospect, onbewezen websitehint, uitgesloten record of onzekere toestemming wordt nooit omgezet in een gekwalificeerde intake. De 500 reeds gevonden bedrijven worden niet opnieuw onderzocht of gescoord door dit voorstel.

Bronnen: actieve commerciële bron (secties 6 en 14), https://drive.google.com/file/d/1gb_ThUS2nkKmTO-bn8UFRz2kTzfIu5cE/view ; HubSpot, https://knowledge.hubspot.com/scoring/build-lead-scores (fit versus werkelijk engagement, geen bewezen conversiepercentage uit een score); Adobe Marketo, https://business.adobe.com/products/marketo/lead-management.html (gedrag en bedrijfskenmerken zijn afzonderlijke input, geen bewijs voor onze conversiekans). Geen provider wordt toegevoegd.

Acceptatie van een eventuele toekomstige uitbreiding: afzonderlijk besluit over scope en grondslag; versievaste, gecoördineerde bron- en skillreview; aantoonbare rechten; uitsluitend fictieve tests voor onzekerheden, ontbrekende bron, uitgesloten records en nul outreach/writes; behoud huidige workflow en rollback. Een test of voorstel is geen productieactivering. Geen merge of wijziging van actieve bronnen op basis van dit document.
