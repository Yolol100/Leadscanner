# Open-source integration lab (experimental)

**Branch:** `experiment/open-source-integrations`  
**Base:** `main` at `5367747156fc7c79c4da0701a25069d60424d579`

This lab compares four projects with Leadscanner and tests their integration contracts using synthetic fixtures only. It does not connect to live services.

## Short result

| Project | Useful part | Fit | Decision |
|---|---|---:|---|
| [OpenProspector](https://github.com/clawnify/OpenProspector) | Provider waterfall, field-level enrichment, cost attribution, evidence and deduplication | High | Reuse design patterns; do not install its Clawnify-dependent app |
| [Crawl4AI](https://github.com/unclecode/crawl4ai) | Self-hosted website crawling and structured extraction | High | Best first technical adapter; keep it behind existing verification and suppression gates |
| [Activepieces](https://github.com/activepieces/activepieces) | Visual workflow orchestration, retries and human approval | Medium | Possible separate orchestrator; do not let it own discovery or private lead registers |
| [Twenty](https://github.com/twentyhq/twenty) | CRM objects, opportunities and sales pipeline | Medium | Optional later CRM; separate from Leadscanner's source-of-truth registers |

Scores are architectural fit, not a claim of successful live integration.

## Compatibility findings

### 1. OpenProspector
- Repository license: MIT.
- The app is React + Hono + SQLite and uses Clawnify packages and an Agents API for sourcing tasks.
- Its most reusable idea is a configurable provider waterfall: fill missing fields, skip providers whose fields are already complete, track provider cost, and stop when essential fields are filled.
- This lab tests that pure merge behavior with fake provider responses.
- Do not import its app wholesale: the runtime has platform dependencies and would duplicate Leadscanner's private registers.

### 2. Crawl4AI
- Repository license: Apache-2.0.
- The self-hosted Docker service exposes `/health` and `POST /crawl`; the request schema accepts a bounded `urls` list and crawler configuration.
- The container documents API-token configuration through `CRAWL4AI_API_TOKEN`.
- Best candidate for deeper read-only inspection of an already verified official website.
- It must not discover prospects or bypass robots, URL safety, official-site verification or historical suppressions. The existing Leadscanner checks remain authoritative.
- This lab only prepares the request body. It does not contact a crawler.

### 3. Activepieces
- Community code outside the enterprise directories is MIT; enterprise directories have separate commercial terms.
- Strong workflow UI, integration catalogue, human-in-the-loop and MCP support.
- It is an orchestrator, not a lead verifier. A future flow could receive an approved, minimal event and request a human review.
- No schedule, discovery trigger, private-register write or outbound action is enabled in this lab.

### 4. Twenty
- Core is mostly AGPLv3; some clearly marked files are commercial, and specified SDK/UI packages are MIT. The repository includes an application exception for separate apps using published interfaces.
- It supports self-hosting, custom objects, APIs and MCP.
- Technically useful for a later sales pipeline, but it would introduce a second data store. Keep Leadscanner's private registers authoritative and export only explicitly approved, verified records with exact evidence readback.
- This lab prepares a minimal synthetic payload only. No CRM instance or API is contacted.

## Safety contract

- No network calls, provider credentials, paid API requests or real prospect data.
- No writes to Approved, LeadHistory, WebsiteEvidence, DedupeRegistry or any other private register.
- No email sending, campaign, automatic scheduling, production changes or existing workflow changes.
- All examples use `.invalid` synthetic identities.
- Crawl preparation requires an officially verified site and a completed historical-suppression check.
- CRM export preparation requires owner approval and a 64-character SHA-256 readback.
- Workflow events require owner approval and remain manual-review-only.
- Any attempt to enable network, production, registry writes, email or real prospect data fails closed.

## Run the offline tests

```bash
PYTHONPATH=scripts python3 -m unittest discover -s tests -p 'test_oss_integrations_lab.py' -v
```

The test workflow runs only on this experiment branch and on pull requests targeting `main`. It installs no new package and uses no secrets.

## What is not yet proven

- No live Crawl4AI container was deployed or called.
- No Activepieces instance or flow was created.
- No Twenty CRM instance was deployed or written to.
- No OpenProspector providers or Clawnify agent were called.
- No performance, data-quality or commercial uplift is claimed.

A separate approval and isolated test environment are required before any live integration.
