# Leadscanner
Volg [zoekcontract](docs/lead-only-scope.md), actuele Leads-skill en live Project Leads. Behoud PDOK/Overture, volledige historische suppressie vóór sitebezoek, officiële e-mailverificatie, atomaire privé-readback en veiligheidsgrenzen. Geen sales-, audit- of mailcode, ongeautoriseerde provider, claims, betaalde API's, prospectdata of secrets. Wijzig via branch/PR met referentiecheck, regressies en rollback; verwijder nooit historische uitsluitingen of noodzakelijke herstelbestanden.

## Tijdelijke uitzondering: open-source integratielab
Uitsluitend op branch `experiment/open-source-integrations` mogen de vier externe projecten worden onderzocht en met synthetische fixtures worden getest.
- Houd alle labcode onder `experiments/oss_integrations/`; tests onder `tests/test_oss_integrations_lab.py`; CI uitsluitend in `.github/workflows/oss-integration-lab.yml`.
- Gebruik alleen fictieve `.invalid`-gegevens. Geen toegang tot private registers, klantgegevens, secrets, tokens of productie.
- Geen echte netwerkverzoeken, API-aanroepen, providerkosten, e-mail, planning, CRM-schrijfacties of wijzigingen aan bestaande workflows.
- Geen nieuwe productie-afhankelijkheden, wijzigingen aan bestaande scripts of lead-schema's.
- Bestaande PDOK/Overture-, suppressie-, verificatie- en readbackregels blijven ongewijzigd.
- Deze uitzondering geldt niet voor `main`. Samenvoegen of live activeren vereist een afzonderlijke beoordeling en expliciete toestemming.
