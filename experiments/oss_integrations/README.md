# Open-source integration lab

This experiment lives only on `experiment/open-source-integrations`, based on `main`. It does not change production or the existing Leadscanner data model.

## Selected projects

| Project | Pinned source | Intended role | Decision |
|---|---|---|---|
| OpenProspector | [MIT source](https://github.com/clawnify/OpenProspector) at `f5998b4` | Lead import and optional enrichment | Reuse as a separate service or borrow safe import/evidence patterns. Sourcing depends on Clawnify; enrichment providers need their own credentials. |
| Crawl4AI | [Docker release](https://github.com/unclecode/crawl4ai) `0.9.6` | Website crawling and evidence extraction | Best first runtime component. Keep it separate and call it only after Leadscanner's existing suppression and site-eligibility checks. |
| Activepieces | [Community release](https://github.com/activepieces/activepieces) `0.95.0` | Workflow orchestration and approvals | Can run self-hosted. The documented API-key management is limited to Platform/Enterprise; Community flow setup is through its UI. |
| Twenty | [Self-hosted release](https://github.com/twentyhq/twenty) `twenty/v2.70.0` | CRM and sales pipeline | Can run self-hosted. API access requires authentication; no account, API key or CRM write was created in this lab. |

Do not copy all four codebases into Leadscanner. Keep them as optional, isolated services. This avoids replacing the existing lead discovery, historical suppression, verification and private-register logic.

## Runtime proof

Final GitHub Actions run: [49293560661](https://github.com/Yolol100/Leadscanner/actions/runs/49293560661).

| Test | Result |
|---|---|
| OpenProspector upstream tests and typecheck | Passed: 465 tests; 90 skipped |
| Crawl4AI container and healthcheck | Passed |
| Crawl4AI to OpenProspector | Passed: one request to the reserved `https://example.com/` page; 5,143 characters extracted |
| OpenProspector import and readback | Passed: one synthetic `.invalid` record; zero configured providers |
| Activepieces Community | Passed: app, worker, PostgreSQL and Redis running; healthcheck passed; worker connected |
| Twenty | Passed: server, worker, database and Redis running; healthcheck passed; unauthenticated REST request denied with HTTP 403 |
| Cleanup | Passed: temporary containers and database volumes removed |

The Crawl4AI-to-OpenProspector test uses a synthetic Leadscanner-shaped fixture. It proves those two services can exchange evidence; it does not yet call the production Leadscanner application.


## Offline four-stage handoff contract

`pipeline.py` composes the four adapter contracts into one synthetic bundle. It does not send requests or write to any service:

1. **OpenProspector:** merges fake provider responses into a `.invalid` fixture and records fixture attempts only.
2. **Crawl4AI:** prepares one bounded HTTPS request only after official-site verification and historical-suppression checks. The synthetic resolver never performs DNS or network I/O.
3. **Activepieces:** prepares an idempotent manual-review event; it does not dispatch a flow or create a schedule.
4. **Twenty:** prepares a minimal CRM payload only after owner approval and an exact SHA-256 readback. Email and phone are deliberately excluded; no CRM write occurs.

The returned bundle explicitly reports `network_requests=0`, `provider_calls=0`, `dispatched=false` and `written=false`. This is an end-to-end **contract test**, not proof of a live four-service workflow.

Run it through the existing offline suite:

```bash
PYTHONPATH=scripts python3 -m unittest discover -s tests -p 'test_oss_integrations_lab.py' -v
```

## What is not yet integrated

- Leadscanner's experimental code does not yet call the external services in a normal lead workflow.
- No Activepieces flow or webhook has been created.
- No authenticated Twenty CRM write/readback has been performed.
- There is no complete four-service chain yet.
- No real provider enrichment has been tested. This remains intentionally disabled.

OpenProspector's private-destination protections must not be weakened to push data directly to a local webhook. Use a narrow internal bridge or a secured, explicitly allowlisted destination instead.

## Safety and test rules

- All runtime services run on temporary GitHub-hosted runners. Activepieces and Twenty use internal-only container networks.
- Crawl4AI may fetch only `https://example.com/` in this test. No other external crawl target is allowed.
- OpenProspector receives only one synthetic `.invalid` record in its disposable local D1 database. No provider keys or Clawnify agent credentials are configured.
- Activepieces and Twenty are only started and checked. No account, flow, webhook, API key, CRM record, email or schedule is created.
- No access to Leadscanner's private registers; no changes to `main`, production, the existing lead schema or existing workflows.
- Keep `LIVE_PROVIDER_CHECK` unset. The upstream test suite treats any non-empty value, including `0`, as permission to call live vendor endpoints.
- Runtime tokens and database passwords are generated temporarily and are not persisted. The final run masks the Crawl4AI token in Actions logs. One early run printed that temporary token; its container was removed immediately afterward, so no service remains that accepts it.

One earlier run accidentally set `LIVE_PROVIDER_CHECK=0`, which enabled upstream vendor probes with invalid fixture keys; two probes timed out. No valid provider credentials were configured. That run is superseded. The final passing run unsets the flag and skips the live provider tests.

## How to run

The offline contract suite is in `tests/test_oss_integrations_lab.py` and workflow `.github/workflows/oss-integration-lab.yml`.

The isolated runtime suite is in `experiments/oss_integrations/runtime_smoke.py` and workflow `.github/workflows/oss-integration-runtime.yml`. It pins upstream versions, uses disposable services, and cleans up after each run.

## Next gates

1. Add a narrow Leadscanner adapter for Crawl4AI, without changing the existing suppression or verification order.
2. Create and test one temporary Activepieces webhook flow if Community UI setup is acceptable; do not bypass its API-key/licensing boundary.
3. Create a temporary Twenty API key and test one synthetic CRM record only after explicitly enabling that isolated write.
4. Run the complete chain on the experiment branch; keep `main` untouched until separately reviewed.