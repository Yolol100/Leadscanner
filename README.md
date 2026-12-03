# Leadscanner
Zoek unieke Nederlandse lokale bedrijven via PDOK/Overture, verifieer officiële algemene zakelijke e-mail en registreer uitsluitend bewezen leads privé.

## Gebruik
Alleen repository-eigenaar, via [issue #1720](https://github.com/Yolol100/Leadscanner/issues/1720):
- `LEADS_CHAT_V1:CHECK`: uitsluitingen read-only; geen scan/write.
- `LEADS_CHAT_V1:CHECK_SPECIALISTS`: één bestaande, geverifieerde website read-only testen; geen nieuwe lead of auditwrite.
- `LEADS_CHAT_V2:VERIFIED_GOAL_<1..1000>:r-<32hex>`: enige normale productiezoekroute; begrensde verificatie en exacte private readback.
- [Fresh Leads](.github/workflows/fresh-leads.yml): uitsluitend CI en anonieme bronproef; geen handmatige discovery of dagelijkse planning.
- Historische zoekalias-syntax blijft alleen voor idempotency/historische compatibiliteit parseerbaar. Productie weigert deze aliassen. Bestaande owner-onderhoudscommando's blijven apart beschikbaar voor expliciet herstel. De eigenaar-wachtrij omvat de volledige lead-, specialist- en readbackketen; capaciteit wordt vóór discovery en vóór beide audits gereserveerd.

Lokale vervolgcontrole van bestaande websitehints (geen nieuwe account/provider): `python scripts/no_website_review.py --run-id <run> --goal <exact-doel>`. Optioneel `--private-review` voor afgeschermde handmatige/ChatGPT-zoekhulp; zie bewijscontract hieronder. Geen zoekopdracht of write vanuit het script.

**Eén opdracht via ChatGPT:** zie [native vervolgworkflow](docs/chatgpt-followup.md). Na een eigenaar-run levert GitHub anonieme vervolgmetadata; ChatGPT voert de toegestane openbare zoek- en bewijscontroles uit, zonder extra zoekprovider. Geen automatische wake-up of nieuwe registratie.

[Zoekcontract](docs/lead-only-scope.md) | [Releasebewijs](docs/release-receipt-contract.md).
Actief Project Leads en privéregisters zijn bronwaarheid. Leads verifieert; controller coördineert; SEO/Design/QA beoordelen afzonderlijk. PREFLIGHT=green bewijst alleen suppressielezen; GitHub success alleen technische uitvoering. Exact doel + overeenkomende privé-readback = complete; anders partial/blocked. Geen blinde retries of openbare prospectdata.
