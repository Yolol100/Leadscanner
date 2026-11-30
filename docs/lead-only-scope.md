# Zoek- en controlecontract

## Kern
1. Zoek Nederlandse lokale vakbedrijven via bestaande PDOK/Overture; wissel regio's/branches. Filter ongeschikte of ontbrekende naam, site, branche/regio vóór HTTP. Eén workerpool, korte batches, in-memory domeindeduplicatie, één officieel websitebezoek; stop bij doel.
2. Vóór elk bezoek volledige historische HMAC/V2, DedupeRegistry, LeadHistory, Approved, bounces, opt-outs, DraftQueue read-only. Onvolledig = blocked; naam/domein/e-mail/ID-match = overslaan.
3. Alleen officiële bereikbare bedrijfswebsite bewijst identiteit, actieve lokale activiteit, regio en exact gepubliceerd algemeen zakelijk e-mailadres. Geen gegokt/persoonlijk/directory-adres. Tijdelijke fout is geen sluitingsbewijs; respecteer robots/403/CAPTCHA.
4. Candidates = hints. Alleen nieuwe bewezen leads atomair privé in Approved, WebsiteEvidence, LeadHistory; overeenkomende readback per batch. Tel uitsluitend verified_with_detail/verified_activity_only; exact doel + readback = complete, anders partial/blocked.
5. Hergebruik alleen bestaande geverifieerde bewijsverwijzing uit eigen geautoriseerde werkstroom (identiteit, eigenaar, bron, datum, status, readback). Geen nieuwe lead of write door hergebruik; geen tweede register of fallback naar andere scope. Oude/onbewezen verwijzing is hint. Geen koopintentie/contacttoestemming afleiden.

## Kandidaatwijzigingen — pas actief na vrijgave
- Overture: behoud een ondersteunde `basic_category`; gebruik alleen bij onbekende basiscategorie een exact ondersteunde `taxonomy.primary`. Geen alternates of willekeurige hierarchy-items. Verschillende expliciet gekoppelde branches blokkeren automatische verificatie van die hint.
- Eén primaire hint per domein. Alleen na onbewezen homepage-identiteit maximaal één anders genaamde hint op hetzelfde domein, met dezelfde historische uitsluiting en binnen het bestaande totale sitecheckbudget. Geen alternatief na robots-, HTTP-, sluitings- of e-mailproblemen. Geen extra crawl of geplande hercontrole.
- Rapporteer anoniem brondekking, prefilter- en site-rejectiontellers, historische uitsluitingen, dubbelen, alternatieve hints en sitecheckbudget. Vergelijk alleen gelijke regio's, branches, bronrelease en budget. Bronclassificatie is geen goedgekeurde lead; alleen echte private readback telt als productieopbrengst.
- De paired-trial-validator is offline en geeft maximaal REVIEW_REQUIRED voor geldige live evidence. De releasevoorwaarden blijven ongewijzigd.

## Gescheiden vervolgstappen
Na exacte geverifieerde owner VERIFIED_GOAL-batch:
- no-website-hints: max 25 aparte privé NoWebsiteHints, WEBSITE_NOT_LISTED_UNVERIFIED; ontbrekend Overture-veld bewijst geen afwezigheid en telt nooit als Approved.
- technical-seo: vastgepinde Yolol100/seochecker, begrensd read-only bewijs in OpportunityAudits.
- ux-booking: vastgepinde Yolol100/Designchecker na geslaagde SEO, alleen doelen 100/200/300; mobiel/desktop/CTA/boekingslink, geen reservering of formulier.
- Controller/SEO/Design/QA beoordelen afzonderlijk profielen, reviews, AI-leesbaarheid en commerciële fit. Geen rangorde-, omzet- of verkoopclaim. Geen audit of score in scanner.
Cherry Picking, Be Prepared, Liquidation Method en AI Trust Audit zijn uitsluitend labels voor deze bestaande controles, geen geverifieerde cursusinhoud.
Rapporteer anoniem hints, sitechecks, dubbelen, historische matches, afwijzingen en readback; vergelijk alleen gelijke budgetten/bronnen. Geen extra netwerkaanvragen, velden of geplande hercontrole zonder bewezen noodzaak.

## Google en ChatGPT Bedrijfsprofiel (releasekandidaat)
`scripts/profile_evidence.py` classificeert uitsluitend offline aangeleverd bewijs; geen live provider, private schemawijziging of geactiveerde caller. SEO controleert per platform actuele officiële toelating (land/type/branche), exact bedrijf/vestiging/domein, toegestane bron, datum en bewijs. Google Search/Maps alleen via geautoriseerde publieke route; geen scraping/paid API. ChatGPT geen Business Hub-extractie; alleen toegestane publieke of eigenaar-geautoriseerde waarneming. Afzonderlijke eligibility: POTENTIALLY_ELIGIBLE / INELIGIBLE / UNKNOWN.
- NOT_RUN: niet gecontroleerd; UNKNOWN: geblokkeerd, conflict, onbewezen match/bron.
- NOT_FOUND: geslaagde begrensde zoekcheck zonder match, geen bewijs afwezigheid.
- FOUND_CLAIM_UNKNOWN: vermelding zonder bewezen claimstatus.
- CLAIM_AVAILABLE: expliciete bedrijfsspecifieke claimactie, geen bewijs ongeclaimd.
- UNCLAIMED: expliciet bevestigd ongeclaimd; CLAIMED: expliciet eigendomsbewijs of ChatGPT blauw verificatievinkje.
AI-vermelding, algemene claimlink, businessStatus, reviews of afwezig vinkje bewijzen geen eigendom. Google vereist in beginsel persoonlijk klantcontact (uitzonderingen toetsen). Stand 30-11-2026: OpenAI ondersteunt geschikte webshops/online diensten buiten VS; lokale winkels/restaurants alleen bestaande Amerikaanse vermeldingen. Hercontroleer beleid; breid doelgroep niet stil uit.
Noteer informatiegaten, onzekerheid, bron en status alleen privé bij bestaand bewijsrecord via compatibel geautoriseerd schema + readback. Controller selecteert kleinste passende dienst; interesse en contactrecht apart. Activeer pas na bewezen bron/provider, budget, schema, begrensde live proef, onafhankelijke controle, regressies en expliciete vrijgave; anders NOT_RUN.
Officieel: https://support.google.com/business/answer/2911778 ; https://support.google.com/business/answer/13763036 ; https://developers.google.com/maps/documentation/places/web-service/data-fields ; https://openai.com/index/introducing-businesses-chatgpt/ ; https://help.openai.com/en/articles/20001635-setting-up-your-business-on-chatgpt ; https://openai.com/policies/businesses-in-chatgpt-terms/ .

## Grenzen
Geen dagelijkse scan, automatische hercontrole, Google Maps als actieve scannerprovider, betaalde SEO/Maps API's (0 units), accountclaim, CRM, prijs, video, mail/draft/IMAP/SMTP, contactautomatisering, reservering, druktechniek of openbare prospectgegevens/secrets. Behoud historie, noodzakelijke terugvalcode en herstelbestanden; wijzig/verwijder pas na referentiecheck en regressies. Alleen echte run met private readback bewijst productie; NOT_RUN is geen PASS.
