# Existing-history draft preparation (isolated candidate)
No existing workflow changes; this module is not deployed or automatically
invoked. No lead discovery, no email delivery, no mailbox connection. Preserve
the separate MyHost mailbox boundary (the Leadscanner repo excludes IMAP/SMTP).
The proven historical publication cohort is selected from the existing pinned
OpportunityAudits ledgers using both their original and gap-retest validators.
One bounded target (max 500 accepted) pins the existing audited pool (max 2097 candidates), and excludes existing historical suppressions, drafts,
normalized company/email/parent-domain overlaps, and non-general addresses.
Every 25/50-record batch refreshes full suppressions before and after the
bounded read-only website verification, at most four distinct domains in
parallel. No alternate site or page discovery is added. Exact email publication
is verified through the existing official-publication checker, with the place
and unambiguous service separately proved on the actual publication page. A
partial result is valid and must not be presented as 500 complete. This strict
first candidate skips when the publication page lacks one of the proofs; the
synthetic benchmark does not establish the live acceptance rate.
Initial website-check budget equals the selected goal, not the entire pinned pool. If rejects leave the goal unfilled, a new explicit owner-approved 25/50 continuation can add only already-pinned, unvisited records; no retries, new discovery or more than 500 accepted. Stop when the accepted goal is reached, the budget is exhausted, or the pool runs out.
Use the same owner-controlled, durable, private (0600) ledger to resume;
`prepare` pins a fresh plan, `Ledger(existing_path)` resumes a pinned plan.
Only the definitive 23 December template is approved for new concepts. Prior review-only branch copies are not reused; an explicit grammar-checked map selects an evidenced singular service phrase for every one of the 48 supported branches. Historical rows have no proven contact name, so keep exact 'Hallo,'. Both literal place and service evidence must belong to the exact publication page; invalid, ambiguous or unresolved placeholders block. The fixed observation remains unchanged and is not verified per business or send-ready. The local draft row explicitly persists `verzendgereed=false`; a missing review flag blocks queue and mailbox handoff. The existing seven-column private queue stays unchanged. Exact first-party ownership wording and specific service terms are required; ambiguous and third-party mentions are not sufficient. The separate mailbox adapter can mark this at MIME-header level without changing the approved body or subject; neither flag nor draft storage enables sending.
The existing template renders each concept. Stable draft IDs and exact rendered
rows are persisted before the separate owner-approved private DraftQueue
append. Its unknown write state can only reconcile by matching exact existing
IDs/contents, never by replaying a missing row. No actual append was run. After exact queue confirmation, `private_queue_batch` returns only matching private rows to an independently authorized adapter **in-process** (1-draft canary supported), never stdout, file exports or shared artifacts. `mailbox_row_allowed` refreshes the complete guard and excludes only its own exact tagged queue row, never other suppression records. The separate adapter must verify actual mailbox duplicates before selection where available and again before APPEND; any skipped duplicate reduces the actual result rather than creating another copy.
The caller must serialize the full private register write path with all other
owners. Do not invoke during an active lead-discovery command. Do not store
live data in GitHub, artifacts or shared logs.
Benchmarks: run 25, then 50 on a future separately approved real read-only
scope, report measured seconds/sites accepted/rejected, then inspect whether
500 is achievable under proof/skip rules. The offline synthetic suite exercises
a 500-record plan, restart and bounded batches; it never access a live site.
