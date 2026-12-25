# Leadscanner

Eén zoekopdracht, één bestaande engine, één privéregister. Webactueel Workflow is de enige controller; de Leads-skill bepaalt de inhoudelijke route.

## Normale zoekflow

1. **Opdracht:** neem het gewenste aantal en de bestaande doelgroepregels. Standaard: 15 Nederlandse installatiebedrijven (inclusief garagedeurinstallateurs), bouwbedrijven, autogarages en motorreparatiebedrijven. Alleen passende primaire broncategorieën.
2. **Zoeken en verifiëren:** start één owner-only V2-opdracht via [issue #1720](https://github.com/Yolol100/Leadscanner/issues/1720), met `VERIFIED_GOAL_<aantal>` (1–1000) en één uniek opaque request-ID. De bestaande GitHub Actions-engine leest de volledige historische uitsluitingen vóór websitebezoek, gebruikt PDOK/Overture en verifieert de officiële bedrijfswebsite, actuele lokale activiteit en het letterlijk gepubliceerde algemene zakelijke e-mailadres. Geen losse CHECK vooraf als de engine dezelfde preflight zelf uitvoert.
3. **Registreren:** laat de bestaande engine uitsluitend geverifieerde nieuwe bedrijven atomair registreren in Approved, WebsiteEvidence en LeadHistory. Hergebruik dezelfde run en bestaande readback; hervat geen onzekere write met een nieuwe opdracht.
4. **Concept (alleen op eigenaar-opdracht `DRAFT_PREVIEW`):** de draft-generator maakt met het definitieve sjabloon (templates/definitief-sjabloon.md) concepten in DraftQueue, alleen voor geverifieerde records met bewezen plaats en eenduidige dienst; de vaste observatiezin is geen bewijs; de rest gaat naar needs_manual_check.
5. **SEND (afzonderlijke eigenaar-opdracht):** de voorbereidende SEND-policy is standaard uitgeschakeld en gebruikt `LEADS_CHAT_V2:SEND:<request-id>` via issue #1720. De eigen-mailbox SMTP/IMAP-adapter en SQLite-verzendregister zijn gebouwd, maar verzending blijft geblokkeerd tot de VPS-consumer, mailboxconfiguratie en juridische queuevelden zijn aangesloten. Zie [SEND-ontwerp](docs/send-step-design.md) en [VPS-mailtransport](docs/own-mailbox-transport.md).
6. **Opleveren:** de onafhankelijke privé-eindcontrole en anonieme resultaatrapportage gebruiken één runner met gescheiden stappen. Lees het eindresultaat van dezelfde run. Rapporteer exact het geverifieerde aantal, eventueel tekort en echte blokkades. Candidates en maximaal 25 bestaande NoWebsiteHints zijn afzonderlijke onbewezen hints en tellen niet mee.

## Alleen wanneer nodig

- SEO/UX en commerciële voorbereiding zijn geen onderdeel van de inhoudelijke leadverificatie. De normale `VERIFIED_GOAL_<aantal>`-opdracht start nooit SEO/UX-jobs en leest geen auditcapaciteit. Alleen wanneer de eigenaar uitdrukkelijk bij dezelfde zoekopdracht beide audits verlangt, accepteert de bestaande route voor 100, 200 of 300 `VERIFIED_GOAL_<aantal>_WITH_AUDITS` met dezelfde opaque ID en alle bestaande vrijgavepoorten. Voor een eerder volledig geverifieerde batch van 100, 200 of 300 gebruikt de eigenaar `AUDIT_EXISTING_<bronrun-ID>_<aantal>` via dezelfde V2-route, met een nieuwe opaque request-ID. Deze route controleert de originele historie en het officiële bewijs, hergebruikt bestaande auditrijen, sluit actuele suppressies uit en observeert uitsluitend nog ontbrekende SEO/UX-resultaten. Geen nieuwe discovery, geen herhaling van bestaande onzekere resultaten en geen overschrijving. Zie het bestaande [vervolgcontract](docs/chatgpt-followup.md).
- Gebruik historische diagnose- en herstelcommando's alleen bij een concrete blokkade of onderhoudsopdracht; nooit als standaard zoekstap. Gebruik de bestaande run/evidence in plaats van een tweede scan.

## Grenzen

Geen tweede CRM, scanner of register; geen persoonsverrijking, verzonnen e-mailadressen, scraping van afgeschermde bronnen of automatische verzending. Mailconcepten bestaan uitsluitend via de begrensde DRAFT_PREVIEW-stap hierboven. SEND blijft geblokkeerd zolang provider, readback-opslag, reply-/stoplijst en juridische verzendbasis niet zijn aangesloten. Historische leads, dubbelen, bounces en opt-outs blijven uitgesloten. Een gepubliceerd info@-adres is geen contacttoestemming of koopintentie.

GitHub Actions voert de bestaande engine en CI uit. Muse coördineert (regie en eindcontrole); ChatGPT voert alleen uit op opdracht. Bestaande plugins geven toegang tot de private gegevens. Technische details: [zoekcontract](docs/lead-only-scope.md), [vervolgworkflow](docs/chatgpt-followup.md), [releasebewijs](docs/release-receipt-contract.md).
