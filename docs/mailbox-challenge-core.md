# Offline mailbox challenge core — implementation boundary

Status: TEST-ONLY REFERENCE IMPLEMENTATION. No sender, HTTP endpoint, production store, provider, credentials, Google Sheets access, or workflow activation is included.

## Implemented
- 256-bit random opaque challenge tokens.
- HMAC-SHA256 digests for token, immutable lead key and normalized exact mailbox address.
- Only HMAC values and lifecycle metadata are stored in the test-only in-memory store; raw address and token are not stored in the record.
- 24-hour maximum TTL.
- Suppression blocks both challenge preparation and confirmation.
- Duplicate pending challenge prevention in the in-memory store.
- GET/link-scanner preview never consumes or verifies.
- Only an explicit POST-equivalent call can consume the challenge.
- Exact lead and address binding; constant-time digest comparisons.
- One-use semantics represented by the store contract; included in-memory implementation is tests only.

## Critical limits
A prepared token is not proof that an email was delivered. The only output from issue is PREPARED_NOT_SENT. A real VERIFIED status would require an approved delivery adapter and recipient completion, neither of which exists in this branch. The module is not imported by the production Leadscanner command.

The in-memory store is not persistent, distributed, or concurrency-safe across processes. It must never be used for production state. A future production adapter must implement a transactional compare-and-set consume operation and separate access-controlled persistence.

## Required gates before production integration
1. Privacy/legal basis, controller/processor roles, retention, deletion and suppression review.
2. Approved transactional sender/provider, exact sender identity, neutral message copy, DPA/security review and cost approval.
3. Separate dedicated MailboxVerification store; no writes to OpportunityAudits, LeadHistory, Approved, or existing publication/DNS evidence.
4. Persistent transactional one-time consume, race/replay tests, rate limits and abuse controls.
5. GET must be side-effect-free; explicit same-origin POST, CSRF/origin checks and generic response behavior.
6. Provider webhook signature verification and idempotent hard-bounce correlation; no absence-of-bounce inference.
7. Fake-provider integration tests in CI; no real delivery in tests.
8. Explicit production approval before connecting a sender or sending any verification message.

## Status separation
- PUBLISHED: official-site publication evidence only.
- DNS/MX: domain routing evidence only; always mailbox_verified=False.
- PREPARED_NOT_SENT: a challenge was created in a test harness; not mailbox evidence.
- VERIFIED: reserved for a future production flow after a recipient explicitly completes the one-time challenge delivered to that exact address.
- NOT_VERIFIED: DNS-only, pending, expired, replayed, suppressed, failed-delivery and no-response cases.

No status in this offline module changes existing lead records.
