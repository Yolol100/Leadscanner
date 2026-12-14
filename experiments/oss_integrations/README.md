# Open-source integration lab

This experiment lives only on `experiment/open-source-integrations`, based on `main`. It does not change production, the normal Leadscanner workflow, private registers or the existing lead data model.

## Selected projects

| Project | Pinned source | Intended role | Decision |
|---|---|---|---|
| OpenProspector | [MIT source](https://github.com/clawnify/OpenProspector) at `f5998b4` | Lead import and optional enrichment | Tested as an isolated service. Provider enrichment remains disabled; the lab imports only synthetic `.invalid` data. |
| Crawl4AI | [Docker release](https://github.com/unclecode/crawl4ai) `0.9.6` | Website crawling and evidence extraction | Tested only against the reserved `https://example.com/` fixture. A real Leadscanner site-eligibility adapter is not connected. |
| Activepieces | [Community source](https://github.com/activepieces/activepieces) at `a352bbd` | Workflow orchestration | The lab locally builds the pinned webhook and Data Mapper pieces and proves one temporary Community flow. No persistent flow or schedule remains. |
| Twenty | [Self-hosted release](https://github.com/twentyhq/twenty) `twenty/v2.70.0` | CRM and sales pipeline | One temporary authenticated CRM write/readback was proven in a disposable seeded workspace. No CRM data remains. |

Do not copy all four codebases into Leadscanner. Keep them as optional, isolated services. This avoids replacing the existing lead discovery, historical suppression, verification and private-register logic.

## Completed runtime proof

- Full four-service runtime: [GitHub Actions run 49350079271](https://github.com/Yolol100/Leadscanner/actions/runs/49350079271), on commit `9d283718f64ce3aa9c77e1dd9590108852d0999c`.
- Offline contract suite: [GitHub Actions run 49350079425](https://github.com/Yolol100/Leadscanner/actions/runs/49350079425).

| Test | Verified result |
|---|---|
| OpenProspector upstream suite | 465 passed, 90 skipped; typecheck passed. The live-provider tests were skipped. |
| OpenProspector runtime | One synthetic `.invalid` lead imported and read back; zero configured providers. |
| Crawl4AI runtime | The reserved `https://example.com/` page was fetched; 5,143 characters extracted. The integrated run recorded SHA-256 `a323684798b8084828da379d4de649a0849d76445641f594ac25cf7e2f15a1b3`. |
| Activepieces | A temporary Community account and webhook/Data Mapper flow were created, enabled, invoked once and verified through the synchronous webhook response. |
| Twenty CRM | The disposable Apple development workspace was used. One temporary API key with a 20-minute expiry was created; one synthetic company with domain `fixture.invalid` was created and read back. |
| Cleanup | The Activepieces flow was deleted; the Twenty company was deleted; the API key was revoked and revocation checked. Temporary accounts, containers, databases and volumes were removed. |

The integrated runtime log explicitly reported:
- `real_provider_calls=0`
- `outbound_emails=0`
- `production_access=false`
- `synthetic_domain=fixture.invalid`

The separate OpenProspector/Crawl4AI smoke job and the integrated four-service job each use their own temporary runner and one fixed fixture crawl. No customer website was requested.

## What this proves — and what it does not

The runtime proves that the four pinned projects can communicate in one disposable test chain:

1. OpenProspector accepts and returns one synthetic lead.
2. Crawl4AI retrieves the reserved example page and produces evidence text plus a digest.
3. Activepieces receives the synthetic lead and crawl result, maps the company, domain, evidence digest and character count, and returns the mapped payload.
4. Twenty accepts a temporary authenticated company write and returns the exact company on readback.

This is a real runtime integration test, not merely an offline contract test. However, it is **not yet an integration into the normal Leadscanner application**:

- OpenProspector enrichment providers were not configured or called.
- Crawl4AI was not used on a real prospect website and was not connected to Leadscanner's private site-eligibility or historical-suppression registers.
- The Activepieces flow was temporary and used only a webhook plus Data Mapper; no external action, schedule or email was configured.
- The Twenty record stored only the synthetic company name and `.invalid` domain. The full crawl text was not persisted in CRM; only its digest and character count passed through the mapper.
- No real prospect, customer, private register, production endpoint, paid provider or existing Leadscanner workflow was used.

## Offline four-stage handoff contract

`pipeline.py` separately composes the four adapter contracts into a synthetic bundle. It does not send requests or write to any service:

1. **OpenProspector:** merges fake provider responses into a `.invalid` fixture and records fixture attempts only.
2. **Crawl4AI:** prepares one bounded HTTPS request only after official-site verification and historical-suppression checks. The synthetic resolver performs no DNS or network I/O.
3. **Activepieces:** prepares an idempotent manual-review event; it does not dispatch a flow or create a schedule.
4. **Twenty:** prepares a minimal CRM payload only after owner approval and an exact SHA-256 readback. Email and phone are deliberately excluded; no CRM write occurs in this offline contract.

The returned bundle explicitly reports `network_requests=0`, `provider_calls=0`, `dispatched=false` and `written=false`.

Run the offline suite:

```bash
PYTHONPATH=scripts python3 -m unittest discover -s tests -p 'test_oss_integrations_lab.py' -v
```

## Safety and execution controls

- Lab code stays under `experiments/oss_integrations/`; lab tests stay under `tests/test_oss_integrations_lab.py`.
- CI is limited to `.github/workflows/oss-integration-lab.yml` and `.github/workflows/oss-integration-runtime.yml`.
- Runtime services use temporary GitHub-hosted runners. Activepieces and Twenty data networks are internal; host API ports are loopback-only.
- Crawl4AI is restricted by the test code to the reserved `https://example.com/` fixture. No other crawl target is approved.
- OpenProspector receives only synthetic `.invalid` data in its temporary local database. No provider keys or Clawnify agent credentials are configured.
- Keep `LIVE_PROVIDER_CHECK` unset. The upstream test suite treats any non-empty value, including `0`, as permission to call live vendor endpoints.
- Runtime tokens and database passwords are generated temporarily. The current successful run masked the Crawl4AI token in Actions logs.
- One earlier, superseded run printed a temporary Crawl4AI token and accidentally set `LIVE_PROVIDER_CHECK=0`; two provider probes timed out with invalid fixture keys. No valid provider credentials were configured, and the temporary service was removed. Do not repeat that configuration.

The one-time write-authorized `integrated-chain` run was consumed by run 49350079271. The workflow is now pinned to that exact approved commit and first attempt. New branch pushes will not recreate the Activepieces flow or Twenty CRM record. The remaining runtime smoke jobs use disposable synthetic fixtures and clean up their temporary services.

## Remaining gates

1. A narrow adapter into the normal Leadscanner application has **not** been built or tested. The current `AGENTS.md` prohibits access to private registers, changes to existing workflows and production/data-model changes. A disposable Leadscanner test copy with synthetic data would need separate approval before that work.
2. Real website crawling requires a separately reviewed adapter that preserves official-site verification and historical suppression before any request.
3. Real provider enrichment requires separate approval for the provider, credentials, costs, terms and data handling. It remains disabled.
4. Any real prospect data, persistent CRM workflow, production activation, PR release or merge requires separate review and explicit approval.

`main` remains unchanged. This branch is an isolated feasibility proof, not production acceptance.
