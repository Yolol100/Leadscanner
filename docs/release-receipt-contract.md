# Leads — offline releasebewijs en live acceptatie

Status: implementatie-/QA-contract, **geen** toestemming voor live leadscans, berichten, betaalde APIs of Ads-mutaties. Owner `webactueel-workflow`; Leads, SEO en Designchecker behouden hun eigen vakverantwoordelijkheid.

## Vaste velden per anonieme run

Gebruik `scripts/validate_release_receipt.py PRIVATE_RECEIPT.json` lokaal. Sla dat JSON-bestand **nooit** op in deze openbare repository of in openbare Actions-logs. Controleer GitHub- en Drive-bronbewijs zelf; een door de gebruiker ingevulde receipt is geen autorisatie of productieacceptatie.

Verplicht: `workflow_id`, numerieke `run_id`, `mode` (`CHECK`, `SYNTHETIC`, `LIVE`), `source_sha256` en `source_sha256_after` (batchproof), `repository_sha` en `repository_sha_after` (geteste code), `requested_goal`, `verified_count`, `step_results`, `readback_verified` (alleen echt, privé), `safety_checks`, `rollback_reference`, `evidence_refs` en de **drie verschillende** releases: `release_revision` (actieve Skill), `source_set_version` (Skillreferenties) en `project_source_set_version` (actief Drive-manifest). De validator weigert andere velden om bedrijfsidentiteiten buiten het auditreceipt te houden.

`step_results` bevat exact: `execute`, `no_website_hints`, `technical_seo`, `ux_booking`, `private_readback`, `independent_qa`, elk `PASS`, `NO_CHANGE`, `BLOCKED` of `NOT_RUN`.

`NoWebsiteHints` is een aparte, aanvullend onverified-bronstap **na** succesvolle verificatie; bij een geldige run mag die `PASS` of `NO_CHANGE` zijn. Geen websiteveld bewijst geen websiteafwezigheid en levert nooit Approved op. Een optionele mislukking verhindert dat de **hele** E2E als 10/10 wordt opgegeven, maar verandert niet automatisch een geslaagde bedrijfsverificatie in een mislukking. De afzonderlijke SEO-job kan volgens de bestaande workflow doorgaan zonder dat deze optionele stap geslaagd is. Gebruik geen nieuw database- of CRM-register.

## Veiligheidsvelden

`ZERO_CHECKS`: `unverified_counted`, `duplicate_new_leads`, `unauthorized_messages`, `unauthorized_forms`, `unauthorized_bookings`, `paid_ahrefs_units`, `paid_provider_requests`, `public_pii_incidents`. Allemaal exact integer `0`, plus boolean `suppression_checked=true` voor live. Bij onbekend bewijs: geen nul verzinnen maar run blokkeren.

Vastgepinde SEO Checker en Designchecker leveren uitsluitend technische/UX-bewijzen. Project Leads beheert de bronidentiteit en historische suppressies. Privéresultaten blijven in bestaande `Approved`, `WebsiteEvidence`, `LeadHistory`, `NoWebsiteHints` en `OpportunityAudits`. Gebruik alleen **opaque** bewijsreferenties in release-receipts, geen namen, URL's of e-mails.

## Zeven acceptatiefasen

1. **Pre-check:** verifieer de exact geïnstalleerde Skill/versies, Drive-manifest-ID + ACL + actuele hashes, GitHub-commit/pins, accountrechten, uitsluitingshistorie, providerbudget nul en rollback. Bij enig kritisch conflict `BLOCKED`.
2. **Kleine praktijkproef:** 1–5 reeds geverifieerde bedrijven alleen **read-only** bekijken; nooit extra goedkeuren of herregistreren. Dit bewijst niet de volledige UX-GitHub-workflow.
3. **Echte batch (alleen na aparte expliciete toestemming):** eigenaar-verzoek `VERIFIED_GOAL_100`; bewijs officieel bereikbaar bedrijf, Nederlandse lokale activiteit, precies gepubliceerd algemeen zakelijk e-mailadres, vooraf complete historische suppressies en atomaire privéreadback. Exact 100 = mogelijk `complete`, anders eerlijk `partial`/`blocked`.
4. **SEO/UX:** alleen na geverifieerde batch; SEO op vastgepinde SHA, UX uitsluitend bij doel `100/200/300`. Robots-, HTTP- en browserfouten krijgen status in plaats van verzonnen claims; 0 betaalde Ahrefs-units, geen formulier/boeking.
5. **Privé-readback:** match `run_id`, identiteit, `record_key`, `source_sha256` en aantallen in alle vijf tabbladen. Geen nieuwe historische duplicaten. Afwijking: `BLOCKED`, niet met volgende run overschrijven.
6. **Noodstop/herstel:** annuleer nieuwe workers, preserveer historische registers en back-ups, detecteer gedeeltelijke Sheets-writes, reconcilieer dezelfde `run_id`; geen blinde retry. Git revert na review. Test timeout, dubbele trigger, stale hash, quota/403 en authenticatiefouten met gecontroleerde fault-injection vóór echte productieclaims.
7. **Onafhankelijke QA:** specialistische output teruglezen uit canonieke bronnen; controller keurt vrijgave pas na echte, onafhankelijke bewijsinspectie goed. Validator geeft maximaal `REVIEW_REQUIRED`, **nooit automatisch `PASS` of 10/10**. CLI sluit bewust met statuscode `3` bij `REVIEW_REQUIRED`, `1` bij incomplete evidence en `2` bij ongeldige invoer. Er bestaat geen automatische exitcode `0` voor productie-GO.

## Rode tests (verplicht)

Duplicaten en naamgenoten; e-mail alleen op bedrijvengids; offline/CAPTCHA; buitenland; incompleet HMAC/LeadHistory/DraftQueue; gedeeltelijk gecommitte Sheets; groen `CHECK` met specialistjobs `skipped`; SEO onbereikbaar; onbruikbaar UX-bewijs; timeout/retry met dezelfde run-identiteit; veranderde bron- of codehash; ontbrekende browser- of privéreadback; ongeldige afmeldstatus. Simuleer veilig waar echte fault-injection onacceptabel is; onderscheid altijd `SYNTHETIC` van `LIVE`.

## Google Ads: afzonderlijke vrijgavepoort

Leadscanner-prospects zijn nooit automatisch CRM-klanten, Ads-doelgroepen of Ads-conversies. `google-ads-operator` en controller eisen een exact Ads-account, actuele accountrechte/consent/valuta/budget, provider-validatie (indien ondersteund), apart betaal-/spendakkoord, echte resource-readback, QA en bewezen watchdog/noodstop. Zonder dit `NOT_RUN`/`BLOCKED`. Het ChatGPT Ads Manager-product is niet de Google Ads API.

**Statusbetekenis:** synthetische regressies `PASS` bewijzen alleen die scenario's. Een GitHub `success` of groene `CHECK` krijgt alle specialistjobs `NOT_RUN` en is géén live productieacceptatie.
## Paired yield evidence (draft acceptance only)

Use `python scripts/validate_paired_trial.py PRIVATE_PAIR.json` only after the separately authorized read-only comparison from PR #1819. The offline validator reconciles anonymous Delft, Zwolle and Eindhoven aggregates, exact matching ordered hint hashes, 1 km / 250 hint / 15 site-check-per-arm budgets, shared and exclusive approvals, verified cross-region distinctness, complete suppression assertions and independent candidate-only review. `LIVE_READ_ONLY` can only produce `REVIEW_REQUIRED` (exit 3); synthetic input never grants live acceptance. The validator does not authenticate assertions, authorize a runtime, verify private evidence, or write a registry. Keep the actual receipt and every identity private; independently verify both commit SHAs and all source/proof readbacks. No credentials or candidate records in PR jobs.
