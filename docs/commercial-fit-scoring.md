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

## Research context and review decision (2026-12-29)

These are channel hypotheses for owner review, not new scanner targets, score weights, outreach permissions or sales forecasts. Compare the original questions and populations; do not average percentages across sources.

- [20i Web Designer Survey (2026)](https://www.20i.com/blog/2026-web-designer-survey/): 500 US web-design professionals (including employees) named their primary source; social 18%, SEO and marketplaces each 17%, former-client referrals 15%, AI-chatbot referrals 10%. These rounded, partial categories are not a Dutch solo-agency distribution.
- [Freelancing.eu / Freelance Business (2023)](https://freelancing.eu/news/report-where-freelancers-find-customers/): 434 freelancers in 58 countries; existing/former clients 54%, network recommendations 45%, social 35%, own site/presentation 20%, direct pitches 17%, platforms 15%. Multiple sources could count; authors explicitly disclaim representativeness.
- [freelancermap Freelancer Study 2025, p. 14](https://www.freelancermap.com/files/survey/freelancer-study-2025.pdf#page=14): best acquisition channel, platforms 33%, personal networks 23%, recruiters 16%, recommendations 14%, social 7%, own site 4%, cold calls 2%, fairs/events 1%. The international, predominantly European sample is weighted toward technical/consulting specialists; report introduction gives 3,571 respondents, the profile introduction says 3,751. Do not infer a precise denominator for this question.
- [Mighty Marketer (2025)](https://themightymarketer.com/marketing-survey/): 267 freelancers, mainly writers/editors; 77% reported receiving at least 51% of work from repeat clients. Relevant to retention, not a web-design conversion benchmark.
- [Promethean Research digital-agency benchmarks](https://prometheanresearch.com/digital-agency-industry-report/): about 7% of revenue on sales/marketing on average; not a budget prescription. [Haus Advisors (2026), p. 23](https://www.hausadvisors.com/the-hardest-job-to-hand-off): 55 independent agencies; among those who tried each measure, disappointment was 83% for marketing agency/consultant, 79% for cold email/calling, 69% for paid ads, and 68% each for first sales hire and outsourced lead generation. Those are self-reported, measure-specific denominators, not failure rates for all agencies.
- Qualitative/context only: [GoDaddy's 2025 interviews](https://www.godaddy.com/resources/news/what-we-learned-from-talking-to-hundreds-of-web-designers-and-developers) mention platforms, referrals, networks, agency work, SEO and social; vendor interviews are not a representative survey. [Northwestern EPICS](https://epics.soc.northwestern.edu/wp-content/uploads/2025/01/Freelancing-101.pdf) gives educational networking advice, not conversion data. [Eric Dingler's 2023 interview](https://joshhall.co/270-getting-at-least-16-web-design-leads-per-month-with-eric-dingler/) reports one agency's four weekly leads target and 25–35% close rate on qualified leads; [Will Ray's own site](https://heywillray.com/) discusses local relationships and demonstrations as personal experience. Neither validates a general rate or permission to contact; community anecdotes are not population evidence.

### Quality-first internal review

- Owner review order (Andrew, 2026-12-30): first review existing `NoWebsiteHints` where a business may have no own website; verify the business and check independent official/public evidence before describing the website as not found. A missing directory field or an unsuccessful search is not proof that no website exists. Next review verified businesses with concrete website problems; give lower attention to businesses without a demonstrated need. This is a manual review priority, not a score, automatic outreach trigger, or change to scanner sources or eligibility. NoWebsiteHints remain separate from Approved and verified intake; do not invent email addresses, count unverified hints as leads, or relax suppression or contact requirements. If contact is separately authorized and lawful, the owner may consider a personal website offer through the existing route; SEND remains false.
- Reuse only a verified, non-suppressed lead and current exact source-bound specialist evidence under the hard gates above. An observed website issue plus a distinct independent observation may support a service-fit review; a missing provider field, generic warning or unsupported screenshot alone cannot. A single observed issue can warrant further owner review but does not satisfy the existing two-evidence fit gate.
- Record the concrete observed issue, the public business function it affects and the relevant service in the existing private evidence/review packet. Say what was measured, not that customers or revenue were lost. Where business effect or capability is uncertain, leave it unproven. Fit is not demand, willingness to pay, urgency or budget; do not invent intent or predictive scores.
- The owner chooses a segment/service hypothesis using confirmed delivery capability and previously completed work. Compare only the same criteria and existing verified cohort; do not adjust search taxonomy, scorer weights, thresholds, sources or approved target profiles based on the studies.
- Separate route A (new verified evidence review via the existing Leadscanner/OpportunityAudits and human-review route) from route B (owner's existing client/referral/partner relationship or opted-in inbound demand). The latter is not a new scanner lead, does not bypass cross-channel suppression and is not counted in Approved. A referral should be based on a genuine introduction, not harvesting another party's contacts.
- For channel planning, test a small owner-approved segment/service offer first: repeat work and appropriate referrals; complementary partnerships; public portfolio/case studies and useful inbound search content; relevant professional communities/projects when permitted. Compare outcomes before adding more channels, new tooling or spend. No address harvesting, automated outreach, follow-up scheduler, personal enrichment, or spending from this plan.
- Follow-up only if separately owner-authorized, channel-appropriate lawful permission is evidenced, and the current suppression and opt-out controls pass. Public business email, fit approval or a recommendation alone is not permission. Keep SEND disabled; use [official Dutch advertising guidance](https://business.gov.nl/regulations/advertising/) for the legal boundary and obtain applicable review before any separate contact decision. This document does not create such a decision.

### Channel operating model (owner review only)

| Route | Benefit | Risk / boundary |
|---|---|---|
| Owner-led outbound | Direct technical qualification and personal accountability | Time-intensive; contact requires separately evidenced lawful permission and owner approval. No automated messages. |
| Inbound / network | Case studies, local SEO, communities, genuine referrals and complementary partners | Slower and less predictable; do not infer consent or harvest partner contacts. |
| Hybrid (preferred hypothesis) | Existing research/verification tools assist; maker retains technical review, trust and human relationship | Review quality and actual conversion before scaling. Internal micro-audit or video only through an existing approved specialist workflow. |
| Outsourced research / verification | Can reduce manual research time | Must retain existing evidence, data and suppression boundaries; no delegated contact, no new provider or spend from this proposal. |

For a small maker, the hybrid route is a practical hypothesis, not evidence that most solo web designers work this way. No representative comparison of self-acquisition versus outsourced acquisition, or streamer-specific figures, was established. Use relevant complementary relationships (copywriting, photography, marketing and agencies without build capacity), helpful public case studies and local SEO for inbound; platforms are optional, with possible price competition. Increase volume only after the owner confirms segment, quality, follow-up capacity and comparable observed conversion, time and cost.

### Outcome measurement contract (manual, review-only)

Use the existing verified run and aggregate counters for intake; use only already lawful, owner-confirmed private outcomes for later stages. No new register or CRM, production change, identity export, event-tracking setup, or automatic prospect activity. Report an anonymized cohort summary during an owner-requested review, never schedule collection from this document.

| Stage / metric | Count or calculation | Evidence / limit |
|---|---|---|
| Verified intake | Unique verified identities (exact LeadHistory/WebsiteEvidence join) | Existing `lead_campaign_counter.py`; Approved is a last-batch snapshot, not cumulative. Existing clients and introductions are excluded from new scanner intake. |
| Potential fit | Unique reviewed records with the existing gate and human approval | Existing offline commercial review; count only approved results, not candidate hints or duplicate service scores. |
| Conversations | Unique opportunities with a real two-way discussion | Owner-confirmed event; delivery/open/click or a draft is not a conversation. |
| Proposals | Unique opportunities with an actual proposal delivered | Owner-confirmed stage; not an internal concept and not an instruction to send. |
| Paying clients | Unique opportunities with confirmed payment for work | Owner's existing payment evidence; a promise, acceptance or invoice alone is not a payment. |
| Conversion | Next-stage unique outcomes / eligible preceding-stage cohort | Explicit period, units, numerator/denominator and missing coverage; do not divide by zero or compare different periods/cohorts. |
| Effort and cost | Recorded minutes and actual permitted acquisition spend / verified results or paying clients | Keep time and currency distinct. No cost estimate or forecast from missing inputs; show unknown or not applicable. |

For the existing-client/referral/partner/inbound routes, use the first evidenced acquisition channel per opportunity for attribution, else unknown; distinguish new from repeat work. Do not count the same opportunity twice if more than one channel or service contributed. For a channel/segment review, report paid outcomes, recorded time and spend, and the observed funnel only within the same defined cohort/observation window. Use unknown for unmeasured outcomes; zero only for a complete observed zero. The owner can retain, adjust or stop a hypothesis based on actual evidence, not survey percentages. No automatic ranking, changed scoring, new data writes or rollout follows from the summary.

The offline helper `summarize_review_cohort` in `scripts/commercial_fit_pipeline.py` accepts five exact anonymous count keys, two ISO calendar dates for the same observation window, recorded effort in whole minutes and actual acquisition spend in integer EUR cents (or `None` for unknown measurements). Counts cannot increase across known stages. Ratios retain their exact numerator/denominator plus a two-decimal display value; unknown or zero denominators produce `None`. Values are caller-supplied and are not verified against private records. The helper has no caller in production, no register read/write, no contact or authorization behavior; do not infer observed business results from its synthetic tests.

### Acceptance checklist (review-only; record PASS / FAIL / UNPROVEN per row)

| Check | PASS requires |
|---|---|
| Scope and fit | Owner-confirmed target/service capability; concrete source-bound website need; no unsupported commercial score or demand claim. |
| Identity and route | Existing verified lead, duplicate/suppression controls, existing private register and specialist workflow only. |
| Evidence | Current exact identity/source/hash match; existing two independent confirmed observations for fit; insufficient evidence stays unproven. |
| Internal preparation | Personal micro-audit/concept only in the existing approved route; later human contact needs separate authorization and legal permission. SEND remains false. |
| Channels | Referrals, partners and inbound are separate, lawful owner-led hypotheses; no automated email. |
| Measurement | Comparable anonymous cohort, verified outcomes from intake through conversations/proposals/payment, time and actual permitted cost; unknown is not zero, no extra spend/tooling. |
| Exclusions | Do not reopen cancelled changes or alter existing queued concepts, live registers, delivery, scoring gates, source scope or security. No competing generator or paid tool. |
| Change proof | Exact current source, narrow reviewed diff, relevant existing test or documentation consistency evidence, readback, independent review and explicit unresolved gaps. |

Document checks demonstrate policy intent only. Actual segment approval, authenticated review and observed funnel data remain UNPROVEN until their owner provides the corresponding evidence. Do not turn this into a new production checklist gate.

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
