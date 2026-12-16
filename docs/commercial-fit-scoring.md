# Evidence-bound commercial fit — offline scoring proposal

Status: OFFLINE / REVIEW-ONLY. No lead rows are read or changed by this module. No CRM, email, outreach, provider, or production integration is included.

## Service catalogue source

The public Webactueel services page describes webdesign/webdevelopment, WordPress sites, maintenance/hosting, SEO, SEA/Google Ads, social advertising, content marketing, CRO/UX, analytics, tag management, call tracking and linkbuilding:
https://webactueel.nl/diensten/

This catalogue is a public description, not a binding internal delivery-capacity or ideal-customer-profile document. Service availability, margins, capacity and preferred verticals require internal owner confirmation before commercial deployment.

## Scoring principle

A score is only a transparent **potential service fit** derived from recent, verified, identity-bound observations. It is not a lead-quality guarantee, intent signal, contact permission, budget estimate, urgency, purchase probability or sales priority.

Hard gates:
- Lead must be `verified_lead`.
- Suppression must be explicitly false; true or unknown blocks scoring.
- Every evidence item must match the same immutable lead identity key.
- Evidence must be verified, sourced from an allowed audit/evidence class, have a public HTTPS source URL, and be no older than 90 days.
- Duplicate evidence references count once.
- One observation alone never creates a potential-fit result; at least two independent evidence references and a service score of at least 30 are required.
- Unknown, stale, mismatched or weak evidence is rejected and counted, never guessed.

## Initial signal-to-service map

| Service | Evidence signals | Weight |
|---|---|---:|
| Webdesign | Mobile navigation problem, broken contact path, poor Core Web Vitals | 25–35 |
| SEO | Indexability blocker, missing structured data, organic visibility gap, poor Core Web Vitals, content gap | 15–35 |
| SEA | Publicly observed paid search, landing-page conversion issue, missing conversion tracking | 20–35 |
| CRO | Broken contact path, landing-page issue, mobile navigation problem, missing analytics | 20–35 |
| Analytics | Missing analytics, conversion tracking or call tracking | 20–40 |
| Content marketing | Content gap, organic visibility gap, missing structured data | 10–30 |
| Social advertising | Observed social campaign, campaign/landing mismatch, missing social conversion tracking | 20–30 |
| Linkbuilding | Documented authority gap, organic visibility gap | 15–30 |

Weights are a first transparent heuristic, not a calibrated predictive model. A public absence of a social account or advertisement is not evidence of demand. An observed campaign is not permission to contact.

## Output and controls

- Return only service, fit score, evidence count, signal codes and confidence label.
- No company identity or contact fields are emitted by the scoring function; the caller binds the opaque identity key.
- Do not score Candidates, NoWebsiteHints, suppressed leads or non-verified records.
- Do not merge the commercial score into PUBLISHED, DNS/MX, mailbox verification, or SEO/UX audit statuses.
- `POTENTIAL_FIT` means only that current evidence aligns with a Webactueel service category.
- `INSUFFICIENT_EVIDENCE` means no defensible fit can be established.
- No outreach authorization, CRM writes, exports, or automatic prioritization.

## Required gates before integration

1. Internal approval of Webactueel service catalogue, capacity, preferred segments and explicit ICP.
2. Internal owner review of signal definitions and weights against real completed work; no invented conversion labels.
3. Evidence mapping from existing SEO/UX/analytics receipts, with source, date, identity binding and readback.
4. Offline unit tests and a blind review of false-positive/false-negative examples.
5. Separate privacy/legal review for any use of personal contact data.
6. Human review of every potential fit before any CRM change or outreach.
7. Explicit approval before production integration or any outbound contact.

Until these gates pass, this remains an offline prototype and no commercial scores are added to Leads production records.
