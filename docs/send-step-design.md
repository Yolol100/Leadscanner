# SEND step — owner-gated design and current blockers

## Route

The existing owner-only issue-comment workflow on issue #1720 is the selected command route. The new exact command is:

`LEADS_CHAT_V2:SEND:r-<32 lowercase hex characters>`

It is accepted only from Yolol100, on issue #1720 (not a pull request), through the existing immutable-history/request-ID/replay checks. A GitHub Actions rerun is a no-op.

## Hard gates

- `LEAD_SEND_ENABLED` defaults to `false`; only the literal value `true` opens the software switch.
- The owner command is independently required. Enabling the variable alone cannot start a send.
- The follow-on transport implementation uses only the owner's own `info@andrewbaeten.nl` mailbox via Python standard-library SMTP/IMAP. No external provider or credential is included in the repository.
- The GitHub Actions runner is not the VPS and receives no SMTP/IMAP secrets. It fails closed with `vps_runtime_required` / `vps_queue_consumer_not_connected`. A VPS-side command consumer must call the transport's `execute_owner_batch()` after the existing owner/request-ID checks.
- Draft rows must carry an explicit A/B variant and auditable legal-send basis. A generic published `info@` address is not assumed to be intended for commercial messages.
- No message body or template is modified to add an unsubscribe sentence. A future provider must supply an out-of-body opt-out mechanism (for example provider-managed unsubscribe headers) before the send gate can be released.

## Policy engine included

- Initial sends share a hard maximum of 450 provider-confirmed sends per UTC day; follow-ups consume the same daily capacity.
- Follow-up eligibility begins at 96 hours after a provider-confirmed initial send (day 4), requires the same thread/message identifiers, and is blocked by any reply, bounce, opt-out, or stop-list match.
- Explicit Dutch no/stop replies are added to a persistent SQLite stoplist. Any reply blocks the follow-up.
- A/B counters are derived only from provider-confirmed sends and observed replies.
- SQLite persists send reservations, provider-confirmed sends, reply attribution and stoplist entries. The SMTP/IMAP adapters have local fake-server tests.

## Missing before real delivery

1. VPS-side owner-comment consumer/service wiring; the existing Actions route intentionally cannot send from its hosted runner.
2. Actual SMTP/IMAP hostnames, ports and secret environment values configured server-side. No hostnames or credentials are present in repo or available from the read-only host inventory.
3. A scheduled/continuous IMAP polling service calling `process_imap_replies()`.
4. DraftQueue schema/readback containing the variant and legal-basis evidence. Current seven-column DraftQueue has no variant or per-recipient legal-basis fields. The transport refuses lead sends until these fields are present.
5. The current `templates/definitief-sjabloon.md` has no A/B-test section or variant-specific follow-up text. The loader fails closed; no follow-up wording is invented here.
6. Compliance review of each recipient's legal basis and an out-of-body opt-out mechanism. Current LeadHistory's published general business addresses alone do not prove permission to send.

## Scope

No DRAFT_PREVIEW command, no regeneration, no queue mutation, no lead mail send, and no merge are part of this PR. The owner test-mail helper is not called by CI; no live test message has been sent.
