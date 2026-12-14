# Leadscanner
Volg [zoekcontract](docs/lead-only-scope.md), actuele Leads-skill en live Project Leads. Behoud PDOK/Overture, volledige historische suppressie vóór sitebezoek, officiële e-mailverificatie, atomaire privé-readback en veiligheidsgrenzen. Geen sales-, audit- of mailcode, ongeautoriseerde provider, claims, betaalde API's, prospectdata of secrets. Wijzig via branch/PR met referentiecheck, regressies en rollback; verwijder nooit historische uitsluitingen of noodzakelijke herstelbestanden.

## Tijdelijke uitzondering: open-source integratielab
Uitsluitend op branch `experiment/open-source-integrations` mogen de vier externe projecten worden onderzocht en in een geïsoleerde runtime worden getest.
- Houd labcode onder `experiments/oss_integrations/`; tests onder `tests/test_oss_integrations_lab.py`.
- CI mag uitsluitend bestaan uit `.github/workflows/oss-integration-lab.yml` (offline contracttests) en `.github/workflows/oss-integration-runtime.yml` (tijdelijke runtimeproeven).
- Runtimeproeven draaien alleen op tijdelijke GitHub-hosted runners. Gebruik vastgepinde upstream versies/commits en verwijder containers, volumes en tijdelijke databases na afloop.
- Toegestaan netwerk: downloads van de vastgepinde openbare GitHub-repositories en container-images; HTTP-verkeer naar lokale testservices op 127.0.0.1; Crawl4AI mag uitsluitend één keer per run `https://example.com/` ophalen als gereserveerde testpagina. Geen andere externe bestemmingen.
- OpenProspector mag uitsluitend één synthetische `.invalid`-testlead opslaan in zijn tijdelijke lokale D1-database. Geen providerkeys, enrichment, Clawnify-agent, echte leads of providerverzoeken. Laat `LIVE_PROVIDER_CHECK` altijd unset; ook de waarde `0` activeert de upstream live-vendorproeven.
- Activepieces mag alleen starten en zijn lokale healthcheck doorstaan. Maak geen account, flow, webhook, planning of actie aan.
- Twenty mag alleen starten en zijn lokale healthcheck en API-authenticatie controleren. Maak geen account, API-key of CRM-record aan.
- Geen toegang tot Approved, LeadHistory, WebsiteEvidence, DedupeRegistry of andere private registers. Geen wijzigingen aan productie, bestaande workflows of het leads-schema.
- Geen betaalde API's, e-mail, campagnes, echte prospectdata, klantgegevens of secrets. Runtime-tokens en databasewachtwoorden worden willekeurig gegenereerd en alleen binnen de tijdelijke runner gebruikt.
- Bestaande PDOK/Overture-, suppressie-, verificatie- en readbackregels blijven ongewijzigd.
- Deze uitzondering geldt niet voor `main`. Samenvoegen of live activeren vereist een afzonderlijke beoordeling en expliciete toestemming.