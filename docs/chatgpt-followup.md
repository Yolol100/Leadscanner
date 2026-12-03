# Eén compacte leadworkflow (releasekandidaat)

Controller: webactueel-workflow. Gebruik het bestaande privéregister, de live Project Leads-bronnen en de gepinde specialistimplementaties. Geen extra CRM, crawler, planning, provider, prijs-, verkoop- of mailengine.

## Eén normale zoekopdracht

- VERIFIED_GOAL_1..1000: één eigenaar-opdracht, exact geverifieerd doel per run. Dezelfde PDOK/Overture-download levert websitekandidaten én maximaal 25 onbewezen websitehints. Volledige historische preflight vóór discovery, opnieuw uitsluiten en bestaande privé-hints pas opslaan na exacte verified readback. Geen tweede discovery-job of zelfstandige websitehint-opdracht. De bestaande technische onderhoudscommando's blijven buiten de normale route en delen dezelfde schrijfwachtrij. De verse privévoortgang wordt tussen batches één keer gelezen en hergebruikt; alle historische uitsluitingen blijven vóór websitebezoeken verplicht. Binnen één eigenaar-opdracht worden dezelfde begrensde bronresultaten en exact eerder afgewezen bronrijen alleen in het geheugen hergebruikt. Geen nieuwe opslag of permanente afwijzing. Nieuwe opdracht begint schoon; elke batch leest de volledige uitsluitingen opnieuw. De anonieme tellers onderscheiden echte downloads/sitechecks van hergebruik.
- SEO/UX blijven buiten de research-only Leads-stap: de afzonderlijke specialistische vervolgroute volgt de vrijgegeven commerciële bron, uitsluitend voor expliciet aangevraagde en volledig geverifieerde doelen 100/200/300. Een exacte bronreadback en bestaande auditkolommen zijn verplicht. Geen heruitvoering of onvolledige batch. Een volledig geverifieerde batch (ook 90) krijgt `verified_lead_batch=COMPLETE` na exacte private readback; niet-uitgevoerde analyses blijven NOT_RUN/PARTIAL. Geen OpportunityAudits-read wanneer beide specialistjobs zijn overgeslagen. Een geslaagde één-record-proef bewijst geen volledige batchacceptatie.
- Afzonderlijke specialistische bewijsroute: SEOchecker legt tijdens de bestaande HTML-parse technische review-acties en first-party Maps-/markup-hints vast in bestaande OpportunityAudits JSON; Designchecker levert eigen bevestigde browserissues en waarschuwingen. Geen extra discovery of dubbele classificatie; specialistische browser- en SEO-metingen behouden hun eigen bewijsgrenzen. Geen commerciële score.
- De read-only private preparation gate controleert run/key/SHA/tijd/status/werkelijke payload, telt unieke evidence-tags en dekking, en geeft anonieme READY/PARTIAL/BLOCKED door. Geen nieuwe provider of leadidentiteit in GitHub-log. READY is alleen voor toepasselijk bewijs, geen verkoop- of productie-Go.

## Voorbereiding vanuit de bestaande eindcontrole

De readback geeft uitsluitend gevalideerde gehele aantallen en vaste statuswaarden door tussen jobs; geen JSON-blobs of willekeurige tekst. GitHub-secretmaskering blijft actief. Ontbrekende of inconsistente uitvoer blokkeert de receipt. Herstel een mislukte historische receipt uit bestaande gecontroleerde privé-evidence en stage-statussen; start daarvoor nooit de zoekopdracht opnieuw.

De anonieme `CHATGPT_CONTINUATION` bevat één gecontroleerde werklastverdeling: bewijs ontbreekt, technisch reviewpunt, contextreview of geen technische noodzaak aangetoond. Iedere geverifieerde lead telt één keer. Dezelfde readback controleert het exacte aantal opgeslagen websitehints en de actuele historische uitsluitingen; nul hints is geldig, ontbrekend bewijs blijft PARTIAL/BLOCKED. De controller zoekt uitsluitend relevante bestaande bewijsrijen in OpportunityAudits, WebsiteEvidence en NoWebsiteHints. Geen nieuwe audit, zoekronde, register of commerciële score. Profiel- en websitezoekbewijs blijft NOT_RUN zonder toegestane bron; geen claim of verzending.

## Wat ChatGPT nog doet

Lees exact dezelfde run/receipt en bestaande private bewijsverwijzingen; gebruik de voorbereide review-acties. Controleer uitsluitend onzekerheden met toegestane openbare bronnen, actuele eligibility, volledige suppressies en exacte bedrijfsidentiteit. Websitezoekcontrole en echte Google/ChatGPT-profielstatus blijven NOT_RUN zonder bewezen provider en rechten. Eerste-partij Maps-link is alleen een hint; ontbrekend Overture-websiteveld bewijst geen afwezigheid. Geen Google Maps scraping, Tavily voor ongewenste acquisitie, Business Hub extractie, betaalde API of profielclaim. Zie [zoekcontract](lead-only-scope.md).

Kies per bedrijf de kleinste passende dienst; interesse, budget, beslisser en contactrecht zijn nooit automatisch bewezen. Persoonlijke auditvideo/offerte via de bestaande controller (max vijf per voorbereidingsronde), niets verzenden. Geen tweede register of extra commerciële score.

## Vrijgave en herstel

Exacte kandidaat-CI, bronmanifest, rechten, schema, kleine echte praktijkproef en rollback zijn afzonderlijke releasepoorten. De normale bron- en doelgrenzen blijven gelijk; geen promotie van het zelfstandige bronvoorstel. Bij blokkade behoud dezelfde run en rapporteer tekort; nooit opnieuw dispatchen als herstel van een onzekere write. GitHub kan native ChatGPT niet automatisch aanroepen. Geen automatische wake-up; handoff is geen achtergrondbelofte.
