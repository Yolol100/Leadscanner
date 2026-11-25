# Leadscanner: een zoek- en controlecontract

Dit is de enige actuele werkwijze voor de repository. README en de Leads-skill verwijzen hiernaar. Historische bron- en suppressiedata blijven behouden.

## Zoekregels
1. Gebruik de bestaande **PDOK + Overture Maps**-discovery. Wissel toegestane Nederlandse branches en regio's af. Een bronhint is nog geen goedgekeurde lead.
2. Lees **voor elk websitebezoek** het complete historische HMAC/V2-, DedupeRegistry-, LeadHistory-, Approved-, bounce-, opt-out- en DraftQueue-uitsluitingsbeeld read-only. Onvolledig = blocked. Sla bestaande bedrijven op naam, domein, e-mail of ID over.
3. Filter ontbrekende bedrijfsnaam, officiële website, passende branche of regio al **voor** HTTP-verificatie. Dedupliceer dezelfde domeinen in geheugen en controleer bedrijven met de bestaande begrensde parallelle workers.
4. Bezoek uitsluitend de officiële site voor bewijs van actieve lokale activiteit en het **exact gepubliceerde algemene zakelijke e-mailadres**. Geen gegokte of persoonlijke e-mails. Een tijdelijke websitefout betekent niet dat een bedrijf gesloten is.
5. Sla alleen nieuwe, bewezen leads **atomair** in privé `Approved`, `WebsiteEvidence` en `LeadHistory` op. Lees terug en tel uitsluitend `verified_with_detail` of `verified_activity_only`. Geen publieke bedrijfsidentiteiten in GitHub.
6. Geef `complete` alleen bij het gevraagde aantal én succesvolle privé-readback; anders `partial` of `blocked` met reden. Geen e-mails, drafts, video, website-audits of abonnementen.

## Hergebruik van bewijs door een afgebakende aanroeper

De actieve scanner, bronproviders en privéregisters blijven bij Project Leads. Deze sectie voegt geen runtime-invoer, opslagroute of tweede eigenaar toe. Een afzonderlijke werkstroom gebruikt niet stilzwijgend de Project Leads-bronnen, uitsluitingen, toegangsrechten of registraties.

- Gebruik uitsluitend bestaande bewijsverwijzingen uit de **eigen geautoriseerde scope**. Controleer read-only de eigenaar en werkstroom, de exacte bedrijfsidentiteit, officiële bron en datum, verificatiestatus en de eerdere succesvolle privé-readback. Een oude of onbewezen verwijzing is hooguit een hint. Ontbrekende scopebepaling, toegang of bewijs blokkeert het hergebruik; raadpleeg niet het register van een andere werkstroom als terugval.
- Hergebruik van een verwijzing is geen nieuwe goedkeuring, geen nieuw resultaat en geen wijziging van `Approved`, `WebsiteEvidence`, `LeadHistory`, historische uitsluitingen, bronconfiguratie of registratie-eigenaarschap. Inhoud en identiteiten blijven privé; deel geen ruwe bewijsrijen, referenties naar privédossiers of persoonsgegevens via GitHub of Actions.
- Geef geen kwalificatie als warme relatie, koopintentie of contacttoestemming af. Dienstkeuze, video, prijs, concept en verzending blijven buiten deze repository. Bij onvoldoende actueel bewijs blijft alleen expliciete nieuwe verificatie mogelijk volgens de eigen bron- en toegangsregels; geen automatische hercontrole.

## Vier onderzoeksthema's: alleen controlepunten, geen overgenomen cursusinhoud

De aangeleverde screenshots tonen alleen les**titels**: *Cherry Picking Prospecting*, *Be Prepared*, *Liquidation Method* en *AI Trust Audit*. Dit is geen bewijs van de lesinhoud, een formule voor omzet of contacttoestemming. Gebruik de titels uitsluitend als een begrijpelijke route naar bestaande bewijsregels:

| Thema | Wat Leadscanner mag doen | Wie commerciële betekenis vaststelt |
| --- | --- | --- |
| **Cherry Picking** | Binnen het bestaande Nederlandse lokale brancheprofiel op zoek naar unieke, actieve bedrijven. Controleer officiële bedrijfsidentiteit, activiteit, website en exact gepubliceerd algemeen zakelijk e-mailadres. Geen kwaliteits- of koopscore. | `webactueel-workflow` met SEO/Design/QA na privé-readback. |
| **Be Prepared** | Voer vóór bezoek de volledige HMAC/V2-, historische dedupe-, bounce-, opt-out- en DraftQueue-controle uit; leg bron, datum, site en verificatiestatus privé vast. | Contact- of verkoopbesluiten vallen buiten Leads. |
| **Liquidation Method** | Gebruik na een afgeronde eigenaar-opdracht maximaal 25 extra Overture-hints zonder vermeld websiteveld in privé `NoWebsiteHints`, status `WEBSITE_NOT_LISTED_UNVERIFIED`. Deze tellen **niet** mee als geverifieerde e-mailleads. | Controller controleert onafhankelijk of er daadwerkelijk geen website is, of er een behoefte is, en welk klein voorstel passend zou zijn. Geen verzonnen al-gebouwde of gratis website. |
| **AI Trust Audit** | Draag alleen geverifieerde bewijsverwijzingen over; geen SEO/UX- of AI-score in Leadscanner. | Bestaande `Yolol100/seochecker`, `Yolol100/Designchecker` en onafhankelijke QA mogen bewijs verzamelen over techniek, mobiel/desktop, contact-/boekingsroute en AI-leesbaarheid. GBP, reviews en zichtbaarheid alleen met officiële actuele bron, anders `NOT_RUN`. |

Het doel `VERIFIED_GOAL_100/200/300` betekent exact zoveel geverifieerde **e-mailleads**. Niet-geverifieerde `NoWebsiteHints` zijn aanvullend onderzoek, **niet** een tweede lijst met goedgekeurde leads. De gebruiker kiest zelf of een aantoonbare kans tot een opdracht, concept of contact leidt. Geen automatische communicatie, druktechniek, onware schaarste of claims over gemiste omzet. Betaalde Ahrefs-requests maken geen deel uit van dit onderzoek; standaard **0 betaalde API-units**.

## Snelheid zonder kwaliteitsverlies
- Behoud de bestaande bronproviders, één workerpool, in-memory domeinfilter, branche-rotatie, korte batches, websitebewijs uit één bezoek en vroeg stoppen bij doel.
- Vermijd dubbel classificeren van dezelfde bronhint. Houd bestaande veiligheids- en verificatiestappen intact; voeg geen nieuwe meetvelden of netwerkverzoeken toe.
- Voeg **geen per-bedrijf kwaliteitsscore** of geplande hercontrole toe: beide zijn buiten scope en een score zou extra berekeningen/risico op verkeerde afwijzing toevoegen. Bestaande verificatiestatus is de kwaliteitsgrens.
- Het bestaande anonieme resultaat telt bronhints, bezochte sites, dubbelen, eerder gebruikte leads, onbewezen leads en goedgekeurde leads. Dit is het overzicht van **hoe leads worden gevonden**, niet Google Maps-data.
- Verwijder historische registers of compatibiliteitscode nooit alleen vanwege de naam; eerst aantonen dat de huidige code en tests ze niet nodig hebben.

## Gescheiden specialistische vervolgcontroles en niet-actieve acties

`Leadscanner` doet zelf **geen** website-audit, scoring, GBP/reviewcontrole of verkoopselectie. De bestaande *on-demand GitHub-workflow* heeft wel na een volledig geverifieerde `VERIFIED_GOAL`-batch aparte, vastgepinde specialistische vervolg-jobs:
- `no-website-hints`: maximum 25 **onbewezen** Overture-hints in `NoWebsiteHints`, alleen de privéregisters, zonder dat een website-afwezigheidsclaim wordt gemaakt.
- `technical-seo`: `Yolol100/seochecker` voor begrensd read-only technisch bewijs in privé `OpportunityAudits`, geen betaalde Ahrefs-aanvraag.
- `ux-booking`: `Yolol100/Designchecker` uitsluitend na geslaagde technische stap, voor afgeronde doelen 100/200/300; observeert mobiel/desktop, CTA en boekingslinks read-only, maar **boekt niets**. Een zichtbare link is geen werkende reservering of bewezen verkoopverlies.

Deze jobs zijn **geen automatische commerciële beoordeling**. Google Bedrijfsprofiel/reviews en concrete verkoopkansen vereisen aparte onderbouwde specialistische/menselijke beoordeling via `webactueel-workflow`. `NOT_RUN` of onbewezen bewijs wordt geen `PASS`. Alleen een echte run met private readback bewijst dat de volledige keten technisch uitgevoerd is; groene CI is codebewijs.

**Niet actief:** dagelijkse monitor, een extra hercontrole-crawl, video-handoff vanuit Leads, prijs-/abonnementenlogica, e-mailconcepten, verzending, formulierinzendingen, reserveringen, betaalde SEO/Maps-API's en contactautomatisering. Historische privégeschiedenis, terugvalcode en uitsluitingen blijven behouden. Google Maps is geen geverifieerde actieve Leads-provider; PDOK en Overture Maps blijven de bestaande onderzoeksbronnen.
