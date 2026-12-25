# SEND step — owner-gated design and current blockers

## Route

The existing owner-only issue-comment workflow on issue #1720 is the selected command route. The new exact command is:

`LEADS_CHAT_V2:SEND:r-<32 lowercase hex characters>`

It is accepted only from Yolol100, on issue #1720 (not a pull request), through the existing immutable-history/request-ID/replay checks. A GitHub Actions rerun is a no-op.

## Hard gates

- `LEAD_SEND_ENABLED` defaults to `false`; only the literal value `true` opens the software switch.
- The owner command is independently required. Enabling the variable alone cannot start a send.
- This PR contains no mail transport implementation, credentials, SMTP/IMAP imports, HTTP mail-provider call, or sender adapter. The command therefore always reports `transport_unconfigured` if the switch is enabled. It never reads or changes DraftQueue.
- Draft rows must carry an explicit A/B variant and auditable legal-send basis. A generic published `info@` address is not assumed to be intended for commercial messages.
- No message body or template is modified to add an unsubscribe sentence. A future provider must supply an out-of-body opt-out mechanism (for example provider-managed unsubscribe headers) before the send gate can be released.

## Policy engine included

- Initial sends share a hard maximum of 450 provider-confirmed sends per UTC day; follow-ups consume the same daily capacity.
- Follow-up eligibility begins at 96 hours after a provider-confirmed initial send (day 4), requires the same thread/message identifiers, and is blocked by any reply, bounce, opt-out, or stop-list match.
- Explicit Dutch no/stop replies are added to a persistent stop-list by the future storage adapter. Any reply blocks the follow-up.
- A/B counters are derived only from provider-confirmed sends and observed replies.
- The planner is pure and no-network; it does not deliver mail or persist events.

## Missing before real delivery

1. A reviewed, configured provider adapter and dedicated credentials/secret scope.
2. Persistent, access-controlled SendLog, reply/stop-list and variant-attribution storage with readback and idempotency.
3. A read-only reply/bounce/opt-out source and reliable threading metadata (Message-ID, In-Reply-To, References).
4. DraftQueue schema/readback containing the variant and legal-basis evidence. Current seven-column DraftQueue has no variant, send status, thread, or legal-basis columns. Step 2's generator integration is still blocked and is deliberately not changed by this PR.
5. The current `templates/definitief-sjabloon.md` has no A/B-test section or variant-specific follow-up text. The loader fails closed; no follow-up wording is invented here.
6. Compliance review of each recipient's legal basis and the provider's out-of-body opt-out mechanism. Current LeadHistory's published general business addresses alone do not prove permission to send.

## Scope

No DRAFT_PREVIEW command, no regeneration, no provider connection, no queue mutation, no mail send, and no merge are part of this PR.
