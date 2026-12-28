# Own VPS mailbox transport

## Architecture

This is a follow-on implementation stacked on the owner-gated SEND PR #1948 branch. The transport uses only the mailbox `info@andrewbaeten.nl` on Andrew's own mail server. There is no external email provider.

- SMTP delivery: Python standard-library `smtplib`, mandatory STARTTLS or implicit TLS.
- Reply polling: Python standard-library `imaplib`, mandatory TLS.
- Persistent send log, reply attribution and stoplist: SQLite at `LEAD_SEND_DB_PATH` (default `/var/lib/leadscanner/send-register.sqlite3`), WAL mode, parent directory 0700 and database file 0600.
- Daily cap: atomic `BEGIN IMMEDIATE` reservation, 450 sends per UTC date across initial and follow-up messages together. A reserved in-flight send consumes capacity until it is marked failed or sent.
- Every send checks the persistent stoplist inside the same transaction that reserves daily capacity.
- Replies are matched by In-Reply-To/References to a sent Message-ID and the exact normalized recipient address. Any attributable reply puts the recipient on the SQLite stoplist and atomically cancels mail 2 through the initial send row's `followup_cancelled_at` field. Only metadata and a stop classification are stored, not reply body text.
- The separate manual IMAP poll is gated by `LEAD_REPLY_POLL_ENABLED` (default `false`). No timer or workflow schedule is installed or enabled. Unknown senders are ignored without changing the register; duplicate Message-IDs are idempotent.
- Variant counters are derived from provider-confirmed sends and matched replies.

## VPS environment

Set these variables in the VPS service environment or a root-owned EnvironmentFile with mode 0600. Never put values in GitHub, source, issue comments, chat, or logs.

SMTP:
- `SMTP_HOST`: actual SMTP hostname for the VPS mailbox (not yet confirmed).
- `SMTP_PORT`: normally 587 for STARTTLS or 465 for implicit TLS (confirm with mailserver administrator).
- `SMTP_USERNAME`: `info@andrewbaeten.nl`.
- `SMTP_PASSWORD`: mailbox password/app password (secret).
- `SMTP_SECURITY`: `starttls` or `ssl`.
- `SMTP_FROM`: fixed to `info@andrewbaeten.nl`.

IMAP:
- `IMAP_HOST`: actual IMAP hostname for the VPS mailbox (not yet confirmed).
- `IMAP_PORT`: normally 993 for implicit TLS (confirm with mailserver administrator).
- `IMAP_USERNAME`: `info@andrewbaeten.nl`.
- `IMAP_PASSWORD`: same mailbox secret unless the server provisions a separate credential.
- `IMAP_SECURITY`: `ssl` (or `starttls` if explicitly supported).
- `LEAD_SEND_DB_PATH`: persistent VPS path, default above.
- `LEAD_SEND_ENABLED`: must remain `false` until a separate owner activation decision.
- `LEAD_REPLY_POLL_ENABLED`: separate reply-poll switch; defaults to `false`. Enable only for a separately approved manual poll. No timer is installed or enabled.

No SMTP/IMAP hostnames, credentials, or VPS mail-service connection details were present in this repository. Do not guess the hostnames or ports.

## Authorization and fail-closed operation

The existing owner command remains necessary: `LEADS_CHAT_V2:SEND:r-<32 lowercase hex>`, posted by Yolol100 to issue #1720. The existing parser, exact owner identity check, comment-history request-ID uniqueness and first-attempt gate are retained.

The GitHub Actions runner is not the owner's VPS. This PR deliberately does not copy mailbox secrets into GitHub Actions. The VPS-side command consumer/service must be installed and wired to receive the authenticated owner event and call the service with `owner_authorized=True`. Until that bridge is deployed, no SEND command can send mail. `LEAD_SEND_ENABLED` remains false.

## Current queue and legal gate

The current DraftQueue schema has only seven columns and no A/B variant, per-recipient legal basis, legal-basis evidence or provider-managed opt-out readiness. The transport refuses to send any lead draft without those fields. This is deliberate; public business contact details alone are not assumed to authorize unsolicited marketing. The follow-up template section A/B is also not yet present in the template file, so follow-up remains blocked until approved copy exists.

## One-time owner test mail

A dedicated test function allows only the explicitly authorized owner address `andrewbaeten11@gmail.com`. It is not called by CI. No test message was sent while building this PR because the repository/Actions environment has no VPS mailbox credentials or connection. A successful fake-server test is not represented as a live delivery.

## Test commands

`python -m unittest discover -s tests -p 'test_outreach_transport.py' -v`
