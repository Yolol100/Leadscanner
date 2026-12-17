# Evidence-bound commercial fit — offline scoring proposal

Scoring: OFFLINE / REVIEW-ONLY. The scorer and audit adapter read only objects explicitly supplied by their caller. They perform no discovery, persistence, CRM, email, outreach, provider, or production I/O. Human review: STAGING-DEPLOYED / END-TO-END LOGIN NOT YET VERIFIED.

## Service catalogue source

The public Webactueel services page describes webdesign/webdevelopment, WordPress sites, maintenance/hosting, SEO, SEA/Google Ads, social advertising, content marketing, CRO/UX, analytics, tag management, call tracking and linkbuilding:
https://webactueel.nl/diensten/

This catalogue is a public description, not a binding internal delivery-capacity or ideal-customer-profile document. Service availability, margins, capacity and preferred verticals require internal owner confirmation before commercial deployment. No approved internal ICP or capacity source was located in the connected company files searched for this review. No preferred segment is inferred.

## Scoring principle

A score is only a transparent potential service fit derived from recent, verified, identity-bound observations. It is not a lead-quality guarantee, intent signal, contact permission, budget estimate, urgency, statistical confidence, purchase probability or sales priority.

Hard gates:
- Lead must be verified_lead.
- Suppression must be explicitly false; true or unknown blocks scoring.
- Every evidence item must match the same immutable lead identity key.
- Evidence must be verified, sourced from an allowed audit/evidence class, have a public HTTPS source URL, and be no older than 90 days.
- The evidence producer must supply an independence_key identifying the underlying audit run/observation. Multiple references from one run/observation count as one independent evidence item.
- Missing independence keys are rejected. At least two distinct independence keys are required for each service result.
- Duplicate evidence references count once.
- Repeated copies of the same signal code never stack the score. Each signal code contributes its configured weight at most once per service.
- A service requires at least two independent evidence keys and a score of at least 30.
- Unknown, stale, mismatched, duplicate, or weak evidence is rejected and counted, never guessed.

## Existing SEO/UX evidence adapter

scripts/commercial_fit_evidence.py converts only exact, confirmed rows from the existing OpportunityAudits register. It expects the existing seven-column schema: run_id, record_key, source_sha256, checker, checked_at, status, findings_json. It is a pure offline function; it does not read Sheets itself.

The caller must pass the opaque record key, source SHA-256 from the already verified private join, opaque identity key, canonical HTTPS website URL, and explicit successful identity/suppression attestations. The adapter supports both the current SEO receipt format (directly observed blocker/title/meta fields, with optional review_actions for newer rows) and the separately source-bound UX gap-retest envelope; it does not infer signals from warning text, missing fields, or aggregate-only receipts. Unknown, suppressed, non-confirmed, mismatched-hash or duplicate checker receipts cannot produce evidence. The adapter binds each receipt to run_id + record_key + checker; multiple signal labels in one receipt share one independence key.

Only findings explicitly present in current specialist receipts are mapped:
- SEO: non-empty indexability_blockers becomes indexability_blocker; missing title or meta description becomes metadata_missing.
- UX: confirmed mobile horizontal overflow becomes mobile_layout_overflow; confirmed broken images on both viewports becomes broken_images_observed; absence of a contact CTA or booking link on the sampled homepage is retained only as a manual-review warning and is not scored as a service-fit signal.
- NOT_RUN, NIET_VERIFIEERBAAR, incomplete/truncated SEO pages, wrong-host results and malformed payloads do not create signals.

No existing receipt currently proves paid-search/social campaign presence, conversion tracking gaps, analytics implementation, organic visibility, backlink authority, or content gaps. Those service categories remain unsupported by this adapter and must not be inferred from missing data. The adapter is not connected to the production lead workflow.

## Evidence URL boundary

The scorer accepts only HTTPS URLs with a syntactically public hostname. It rejects credentials, localhost/local/internal/test/invalid hostnames, and literal IP addresses that are not globally routable. It deliberately performs no DNS lookup or network request. The upstream evidence producer remains responsible for attesting that the URL host belongs to the evidence receipt; hostname ownership and DNS resolution are not proven by this offline function.

## Initial signal-to-service map

| Service | Evidence signals | Weight |
|---|---|---:|
| Webdesign | Mobile layout overflow, broken images, mobile navigation problem, broken contact path, poor Core Web Vitals | 15–35 |
| SEO | Indexability blocker, missing title/meta description, missing structured data, organic visibility gap, poor Core Web Vitals, content gap | 15–35 |
| SEA | Publicly observed paid search, landing-page conversion issue, missing conversion tracking | 20–35 |
| CRO | Confirmed broken contact path, landing-page issue, mobile navigation problem, missing analytics | 20–35 |
| Analytics | Missing analytics, conversion tracking or call tracking | 20–40 |
| Content marketing | Content gap, organic visibility gap, missing structured data | 10–30 |
| Social advertising | Observed social campaign, campaign/landing mismatch, missing social conversion tracking | 20–30 |
| Linkbuilding | Documented authority gap, organic visibility gap | 15–30 |

Weights are deterministic first-pass rules, not calibrated predictive parameters. A public absence of a social account or advertisement is not evidence of demand. An observed campaign is not permission to contact. Repeated findings of one signal do not increase the score; independent evidence is a qualification gate, not a multiplier.

## Output and controls

- Return only service, fit score, evidence count, signal codes and the neutral evidence_assessment label.
- The scorer does not emit company identity or contact fields; the caller retains the opaque identity binding.
- Do not score Candidates, NoWebsiteHints, suppressed leads or non-verified records.
- Do not merge the commercial score into PUBLISHED, DNS/MX, mailbox verification, or SEO/UX audit statuses.
- POTENTIAL_FIT means only that current evidence aligns with a Webactueel service category.
- INSUFFICIENT_EVIDENCE means no defensible fit can be established.
- No outreach authorization, CRM writes, exports, or automatic prioritization.

## Required gates before integration

1. Internal approval of Webactueel service catalogue, capacity, preferred segments and explicit ICP.
2. Internal owner review of signal definitions and weights against real completed work; no invented conversion labels.
3. Evidence mapping from existing SEO/UX/analytics receipts, including a trustworthy independence key, source, date, identity binding and readback.
4. Offline unit tests and a blind review of false-positive/false-negative examples.
5. Separate privacy/legal review for any use of personal contact data.
6. Human review of every potential fit before any CRM change or outreach.
7. Explicit approval before production integration or any outbound contact.

Until these gates pass, this remains an offline prototype and no commercial scores are added to Leads production records.


## Human review gate

scripts/commercial_fit_review.py builds an explicit REVIEW_REQUIRED packet from a scored result. The packet contains the exact service score, opaque evidence references and a canonical score fingerprint. A human reviewer must submit an explicit approve/reject decision, reviewer identifier, review timestamp, exact fingerprint and complete set of reviewed evidence references. Missing, changed or incomplete evidence blocks the decision. The resulting status is only HUMAN_APPROVED_POTENTIAL_FIT or HUMAN_REJECTED_POTENTIAL_FIT. Even approval never authorizes outreach, CRM writes or email. The pure review module validates a decision; authenticated identity and durable audit persistence are supplied separately by the signed assertion and review ledger module.


## Authenticated human review persistence

`cloudflare/commercial-review/` contains the staging-only review service. It uses the existing `webactueel-central-auth-staging` Worker through a Cloudflare Service Binding and a dedicated OAuth client. The client is pinned to the staging resource, tenant and owner GitHub identity, and requires the exact `sites:read` plus `leads:commercial-review` scope pair. The central OAuth policy remains default-off outside the explicitly configured staging client; no WordPress management permission is granted.

Packet ingestion is restricted to a short-lived GitHub Actions OIDC token. The Worker verifies the JWT signature against GitHub's published JWKS and pins the repository, actor ID, branch, manual workflow, audience, run ID and attempt. No long-lived shared ingestion secret is stored. The companion `.github/workflows/commercial-review-staging.yml` workflow is manual-only and accepts one evidence-bound review packet as an explicit input.

The D1 ledger stores the packet fingerprint, decision, reviewer issuer/subject, session hash, timestamp, opaque evidence references, previous event hash and current event hash. Unique constraints prevent duplicate packets, ingest request replay and duplicate decisions. D1 triggers reject UPDATE/DELETE of packets and review events and enforce a serialized hash-chain head. The verifier checks the complete chain. The service displays the business name, website and exact evidence references to the authenticated reviewer.

### Verified staging state (2026-12-17)

- The `webactueel-commercial-review-staging` Worker is deployed to its `workers.dev` hostname with 100% of configured traffic on the verified deployment.
- The Worker has its D1 binding to `webactueel-commercial-review-staging` and its service binding to `webactueel-central-auth-staging`.
- The D1 database is in the EU jurisdiction. The six application tables and append-only/hash-chain triggers are present.
- The central OAuth staging policy and Leadscanner callback now require the dedicated `leads:commercial-review` permission together with `sites:read`.
- A successful deployment and a passing CI run do not prove a completed human OAuth login. The authenticated browser callback still requires an end-to-end check by the owner.
- At the latest read-only ledger check, there were no ingested review packets, human decisions, OIDC ingest requests or active review sessions.

### Operational limitations

- Staging deployment is not production approval. No production review store, production lead workflow, CRM write, export, email or outreach is enabled.
- No approved internal ICP or delivery-capacity profile has been established in the connected company sources. Service weights remain first-pass rules, not calibrated commercial priorities.
- A real packet may be submitted only after the exact private identity, suppression and audit-source joins are freshly verified. Historical receipts that do not match the current record key and source hash must not be reused.
- The D1 hash chain is tamper-evident, not a tamper-proof external archive; production would additionally need controlled access, backups and externally anchored digests.

## Offline end-to-end pipeline

scripts/commercial_fit_pipeline.py composes the receipt adapter, scorer and human-review packet for one opaque verified lead. It requires the exact private-readback identity/suppression attestations and source-hash binding. A score meeting the rule threshold produces a REVIEW_REQUIRED packet; insufficient or blocked evidence produces no review packet. The returned object explicitly keeps production integration, CRM writes and email disabled. This composition is covered by synthetic end-to-end tests and is not called from the production lead workflow.
