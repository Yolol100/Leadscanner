# Leadscanner — Nederlandse bedrijfsleads

De Leadscanner zoekt nieuwe Nederlandse lokale bedrijven via **PDOK en Overture Maps**, controleert het exacte algemene zakelijke e-mailadres op de officiële bedrijfswebsite en slaat alleen unieke, bewezen leads veilig op in privéregisters.

**Alle zoekregels, uitsluitingen, vier prospectonderzoeksthema's en grenzen voor vervolgchecks staan op één plek:** [docs/lead-only-scope.md](docs/lead-only-scope.md).

## Uitvoering
- `LEADS_CHAT_V1:CHECK`: controleer de bestaande historische uitsluitingen.
- `LEADS_CHAT_V2:HINTS_10/30/50/100:r-<32hex>`: verzamel bronhints in privé.
- `LEADS_CHAT_V2:VERIFIED_100:r-<32hex>` en `VERIFIED_GOAL_<1..1000>`: verifieer en sla begrensde aantallen op.

Na een volledig geverifieerde eigenaar-opdracht zoekt de aparte `no-website-hints`-stap maximaal 25 aanvullende Overture-vermeldingen zonder opgegeven website. Deze krijgen **onderzoeksvoorrang** in de privé `NoWebsiteHints`-tab, met status `WEBSITE_NOT_LISTED_UNVERIFIED`. Een ontbrekend bronveld bewijst niet dat een bedrijf geen website heeft. Deze hints worden **niet** meegeteld als Approved/verified lead, en er worden geen e-mails of telefoonnummers verzonnen of opgehaald. Onafhankelijke commerciële/UX-beoordeling blijft bij de controller en de specialisten.

De bestaande bronproviders, verificatie, atomair opslaan en readback blijven intact. Leadscanner verricht zelf geen SEO/UX-audit of commerciële selectie. Na een afgeronde eigenaar-opdracht kunnen de **aparte, vastgepinde** SEO- en Designchecker-workflows technische en read-only UX-/boekingsbevindingen in het privéregister vastleggen. Reviews, GBP en daadwerkelijke verkoopkansen zijn daarmee **niet automatisch geverifieerd**. Geen dagelijkse scan, betaalde Ahrefs-requests, e-mails, drafts, video of abonnementen. Historische uitsluitingen blijven bewaard.

## Team: wie doet wat?

| Onderdeel | Eigen taak | Bron van waarheid |
| --- | --- | --- |
| **Leads-skill** | Onderzoeksregels en bewijsgrenzen | Actueel **Project Leads** in privé-Drive |
| **Leadscanner-repository** | Beperkte zoek- en controlecode | [Zoekcontract](docs/lead-only-scope.md) |
| **Privéregisters** | Historische uitsluiting en controleerbare leadrecords | De bestaande privé-Google Sheets |
| **Webactueel Workflow** | Handoffs, voortgang en eindcontrole | De centrale controller, geen tweede leadregister |

## Snel beslissen

- **Alleen controleren:** plaats als repository-eigenaar `LEADS_CHAT_V1:CHECK` op [het vaste opdrachtissue](https://github.com/Yolol100/Leadscanner/issues/1720). Deze route installeert alleen de lichte, bestaande evidence-afhankelijkheden en voert geen zoek-/schrijfactie uit.
- **Nieuwe bedrijven vinden:** gebruik een geldige begrensde `LEADS_CHAT_V2`-opdracht. Hints zijn *geen* goedgekeurde leads. Volg de actuele commandoparser en de Skills; wijzig geen doelen op basis van deze README.
- **Uitsluitend op verzoek:** [Fresh Leads](.github/workflows/fresh-leads.yml) ondersteunt handmatige preflight/discovery; de dagelijkse planning is uitgeschakeld. Een V2-commando van de repository-eigenaar kan begrensd geverifieerde leads zoeken. Andere domeinen (SEO/UX/verkoop) blijven bij hun eigen specialist en de controller.
- **Status lezen:** `GitHub success` betekent dat de taak technisch slaagde. `PREFLIGHT=green` betekent dat alle vereiste uitsluitingsbronnen konden worden gelezen. Alleen de overeenkomende `Approved` + `WebsiteEvidence` + `LeadHistory`-readback bewijst een **nieuwe** geverifieerde lead. `partial` of `goal_reached` is geen nieuw resultaat.

**Bij blokkade:** behoud bestaande data en rechten. Controleer eigenaar/opdracht, de privé-brontoegang en de anonieme jobstatus. Stop bij ontbrekende HMAC-/historische uitsluiting of mislukte private readback; onderzoek gericht en start niet blind opnieuw. Geen e-mails, klantgegevens of tokens in GitHub. Voor alle inhoudelijke regels blijft [het ene zoekcontract](docs/lead-only-scope.md) leidend.
