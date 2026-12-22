# Read-only five-lead trial

The trial compares one versus four **website** workers on the same frozen source
hints and suppression snapshot. The same verification code still checks the
public site, location, published general inbox, DNS route and dedupe. An extra
mailbox-level lookup occurs **after** preflight and final dedupe. The lookup is
serial and is not part of the website worker pool. There is no sender, lead
writer, credential prompt or workflow trigger. The result contains only
aggregate counts, ordered-result parity, and per-run elapsed time; there is no
register write, lead export, or configurable output path.

**Live blocked by design:** no provider is approved or installed. Calling
`compare_trial` with an absent/unknown provider, including any fake or DNS-only
provider, fails before any candidate or register is loaded. A non-false
`SEND_ENABLED` setting also fails before I/O. A future integration requires a
separately reviewed binding with authorized read-only sources, no sending or
mailbox probing, and exact-address evidence of a recipient confirmation or an
authoritative individual mailbox. DNS, catch-all, mismatched, missing,
expired and failed evidence do not count. Trial positives never enter the
live production workflow.

Offline QA:
`PYTHONPATH=scripts PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p test_mailbox_trial.py -v`.
The proof fixture is synthetic; the test uses no real domains, inboxes, register
access, provider, or mail. The fixture proves parity, not a live speedup.
