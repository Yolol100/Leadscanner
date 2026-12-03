# Eén compacte vervolgworkflow (releasekandidaat)

Controller: webactueel-workflow. Gebruik het bestaande privéregister, de live Project Leads-bronnen en de gepinde specialistimplementaties. Geen extra CRM, crawler, planning, provider, prijs-, verkoop- of mailengine.

## Eén opdracht per zoekdoel

- VERIFIED_GOAL_1..1000: zoek exact gevraagde geverifieerde bedrijven; volledige historische preflight inclusief huidige Approved. Na private readback: bestaande NoWebsiteHints (max 25), SEOchecker en Designchecker (UX bij 100/200/300).
- NO_WEBSITE_HINTS_25: kandidaat voor zelfstandige eigenaar-opdracht via dezelfde V2 issue #1720 en opaque ID; dezelfde geserialiseerde hintjob en privéregister, max 4 roterende regio's en 25 onbewezen hints, nieuwe suppressiecheck vóór append. Geen Approved, mail of nieuwe websiteverificatieclaim. Alleen na bron- en runtimevrijgave. Beide opdrachten blijven idempotent.
- SEOchecker legt tijdens de bestaande HTML-parse technische review-acties en first-party Maps-/markup-hints vast in bestaande OpportunityAudits JSON; Designchecker levert eigen bevestigde browserissues en waarschuwingen. Geen tweede crawl of commerciële score.
- De read-only private preparation gate controleert run/key/SHA/tijd/status/werkelijke payload, telt unieke evidence-tags en dekking, en geeft anonieme READY/PARTIAL/BLOCKED door. Geen nieuwe provider of leadidentiteit in GitHub-log. READY is alleen voor toepasselijk bewijs, geen verkoop- of productie-Go.

## Wat ChatGPT nog doet

Lees exact dezelfde run/receipt en bestaande private bewijsverwijzingen; gebruik de voorbereide review-acties. Controleer uitsluitend onzekerheden met toegestane openbare bronnen, actuele eligibility, volledige suppressies en exacte bedrijfsidentiteit. Websitezoekcontrole en echte Google/ChatGPT-profielstatus blijven NOT_RUN zonder bewezen provider en rechten. Eerste-partij Maps-link is alleen een hint; ontbrekend Overture-websiteveld bewijst geen afwezigheid. Geen Google Maps scraping, Tavily voor ongewenste acquisitie, Business Hub extractie, betaalde API of profielclaim. Zie [zoekcontract](lead-only-scope.md).

Kies per bedrijf de kleinste passende dienst; interesse, budget, beslisser en contactrecht zijn nooit automatisch bewezen. Persoonlijke auditvideo/offerte via de bestaande controller (max vijf per voorbereidingsronde), niets verzenden. Geen tweede register of extra commerciële score.

## Vrijgave en herstel

Main en actieve bronpins blijven ongewijzigd totdat exacte kandidaat-CI, bronmanifest, rechten, schema, een kleine echte read-only praktijkproef en rollback zijn gevalideerd. Bij blokkade behoud dezelfde run en rapporteer tekort; nooit opnieuw dispatchen als herstel van een onzekere write. GitHub kan native ChatGPT niet automatisch aanroepen. Geen automatische wake-up; handoff is geen achtergrondbelofte.
