# Leadscanner
Volg het zoekcontract, de actuele Leads-skill en live Project Leads. Behoud PDOK/Overture, volledige historische suppressie vóór sitebezoek, officiële e-mailverificatie, atomaire privé-readback en bestaande veiligheidsgrenzen. Wijzig de discovery- en verificatiepaden niet voor commerciële opvolging. Geen prospectdata of secrets in deze repository of openbare Actions-logs. Wijzig via branch/PR met referentiecheck, regressies en rollback; verwijder nooit historische uitsluitingen of noodzakelijke herstelbestanden.

## Tijdelijke, eigenaar-geautoriseerde acquisitie-uitbreiding
Uitsluitend op branch feature/customer-acquisition-workflow-20261215 mag de aparte module scripts/customer_acquisition/ een klantacquisitie-pipeline toevoegen. Deze module:
- leest alleen exact geverifieerde Approved-, LeadHistory- en WebsiteEvidence-resultaten na volledige private readback;
- schrijft nooit naar de bestaande Leads-registers en verandert geen discovery-, suppressie-, SEO- of UX-code;
- bewaart prospects, contactrechten, concepten en suppressies uitsluitend in het afzonderlijke private acquisitiewerkboek;
- behandelt een openbaar info@- of contact@-adres niet als marketingtoestemming;
- vereist bewijs van een geldige contactroute, AVG-grondslag en informatieplicht voordat een berichtconcept kan worden gemaakt;
- maakt uitsluitend individuele Gmail-concepten; bevat geen send-functie, SMTP, bulkcampagne, planning, automatische follow-up of betaalde provider;
- registreert SENT alleen na een echte Gmail-message-ID en een afzonderlijke handmatige verzendbevestiging;
- blijft niet live totdat een aparte PR/release en eigenaaracceptatie zijn afgerond.

Deze branch-uitzondering wijzigt de grenzen van main niet.