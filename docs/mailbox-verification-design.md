# Individual mailbox verification — separate design proposal

Status: PROPOSAL ONLY. This document does not enable a verifier, send a message, create credentials, or change any production register.

## Preserve the three evidence layers

Never merge or overwrite these meanings:

1. PUBLISHED: the exact general-purpose address was observed on the independently identified official website/contact page. This is publication evidence, not mailbox existence.
2. DNS/MX: the domain has an advertised or implicit mail route, or a classified DNS failure. Every DNS record remains domain-level evidence and must retain mailbox_verified=false.
3. Individual mailbox verification: a future, separate proof that the address holder completed a one-time challenge. It must not promote or rewrite PUBLISHED or DNS/MX results.

## Proposed method: one-time confirmation link

Preferred method is a one-time, address-bound confirmation challenge delivered through a dedicated transactional sender only after a separate owner authorization and legal/privacy review.

- Send only a neutral verification request, never a marketing message, offer, tracking pixel, or sales follow-up.
- Use an opaque cryptographically random token with at least 128 bits of entropy. Store only a keyed digest (HMAC) of the token; never log the token or full address.
- Bind the challenge to an immutable lead key, HMAC of the exact normalized address, purpose, issue time, expiry, and verifier version.
- Expire quickly (suggested 24 hours), consume once, rate-limit per address/domain/IP, and prevent challenge re-issue from bypassing suppression.
- A link scanner's GET request must not verify the mailbox. Show a minimal confirmation page and consume the token only on an explicit same-origin POST.
- Reject expired, reused, mismatched, revoked, suppressed, or malformed challenges. Return only fixed non-identifying reason codes.
- Keep provider credentials in a dedicated secret scope. Verify provider webhooks cryptographically before interpreting hard bounces; a timeout or absent bounce is never positive evidence.
- Do not use SMTP VRFY/RCPT probing as the primary method. Providers commonly suppress, defer, accept catch-all recipients, or deliberately obscure recipient existence; such responses are not reliable proof that a person controls a mailbox.

## Separate evidence store — never OpportunityAudits

If separately approved, create a dedicated, access-restricted MailboxVerification store. Do not put challenge tokens, addresses, provider payloads, or mailbox states into OpportunityAudits.

Suggested fields:

- verification_id: opaque unique identifier.
- lead_key_hmac: keyed pseudonymous reference to the immutable lead.
- address_hmac: keyed HMAC of the exact normalized mailbox address.
- method_version, purpose, status.
- issued_at, expires_at, confirmed_at, revoked_at.
- provider_message_ref_hmac: optional keyed reference, never raw provider payload.
- evidence_digest: digest of the minimal verification receipt.
- reason_code: fixed allowlisted code.

Keep retention short and documented. Restrict access to the minimum service identity. Never store raw challenge tokens, message bodies, or unnecessary IP/device fingerprints. Define deletion, revocation, and data-subject request handling before release.

## Status model and proof band

Keep status dimensions separate:

| Dimension | Allowed values | Meaning |
|---|---|---|
| Publication | PUBLISHED, NOT_OBSERVED, BLOCKED, SUPPRESSED | Existing website publication result; unchanged |
| Domain route | Existing DNS/MX values | Domain-level routing only; unchanged |
| Individual mailbox | NOT_REQUESTED, PENDING, VERIFIED, EXPIRED, REVOKED, BOUNCE_CONFIRMED, BLOCKED, UNKNOWN | Separate challenge evidence |

VERIFIED means the recipient completed the one-time challenge for that exact address. It does not prove inbox placement, future deliverability, legal permission to market, or continued control. BOUNCE_CONFIRMED requires an authenticated hard-bounce event correlated to the exact transactional message. Soft bounces, provider timeouts, catch-all results, no response, and DNS-only evidence remain UNKNOWN or NOT_VERIFIED.

Each proof receipt should expose only: opaque verification ID, lead/address HMACs, method version, fixed status/reason, timestamps, expiry, evidence digest, and readback status. No raw email address or challenge token in logs.

## Release gates

All gates are mandatory and separate:

1. Threat model, privacy/legal basis, retention and suppression review.
2. Provider selection and data-processing/security review; no paid provider without explicit cost approval.
3. Unit tests for token entropy/expiry/one-use, replay, address mismatch, suppression, link-scanner GET, explicit POST, rate limits, webhook signature and duplicate events.
4. Integration tests with a local fake provider only; no real email during CI.
5. Dedicated isolated store and least-privilege credentials; no OpportunityAudits writes.
6. Read-after-write and revocation tests in a dedicated QA store.
7. Explicit owner approval of exact sender, copy, recipient scope, provider, cost and production activation before any real challenge is sent.

Until every gate is passed, individual mailbox verification remains NOT_VERIFIED. No implementation or activation is implied by this proposal.
