# Leadscanner

Vind Nederlandse lokale bedrijven voor Webactueel. De scanner zoekt, controleert en bewaart uitsluitend bewezen bedrijven in het bestaande privéregister.

## Standaardfocus

- Installatiebedrijven, inclusief garage-deurinstallateurs
- Bouwbedrijven
- Autogarages en motorreparatiebedrijven

Zonder opgegeven aantal: 15 geverifieerde bedrijven in Nederland. De standaardzoekopdracht accepteert alleen passende primaire broncategorieën; een naamovereenkomst alleen is onvoldoende. Andere branches blijven buiten deze standaardroute.

## Wat telt als lead

Een bedrijf telt pas mee na controle van de officiële website, actuele lokale activiteit en een exact gepubliceerd algemeen zakelijk e-mailadres. Candidates zijn alleen zoekhints. Historische leads, dubbelen, bounces en afmeldingen worden vóór websitebezoek uitgesloten.

Een eventuele websitebeoordeling gebeurt afzonderlijk, uitsluitend op verzoek. Een geverifieerde lead is geen bewezen koopintentie.

## Gebruik

De eigenaar start één opdracht via [issue #1720](https://github.com/Yolol100/Leadscanner/issues/1720). De normale route is `LEADS_CHAT_V2:VERIFIED_GOAL_15:r-<32hex>`. De uitvoering bewaart de resultaten in het bestaande privéregister en controleert de exacte readback.

## Grenzen

Geen tweede CRM of leadlijst, geen scraping van afgeschermde bronnen, geen verzonnen contactgegevens, geen automatische e-mailconcepten of verzending. Een gepubliceerd info@-adres is geen toestemming voor commerciële e-mail.

Technische details: [zoekcontract](docs/lead-only-scope.md), [vervolgworkflow](docs/chatgpt-followup.md), [releasebewijs](docs/release-receipt-contract.md).
