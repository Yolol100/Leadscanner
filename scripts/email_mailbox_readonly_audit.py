"""Strict read-only DNS/mailbox evidence audit for the existing historical cohort.

Reads the existing private source/evidence registers and performs DNS MX/A/AAAA
lookups only. It never writes Google Sheets, sends mail, probes SMTP/IMAP,
visits websites, invokes providers, or changes lead classifications.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os

import email_mx_diagnostic as mx

MODE = "EMAIL_MAILBOX_READONLY_AUDIT_2097"


def run_readonly(load, *, resolver_factory=None):
    """Read the complete pinned cohort, refresh DNS evidence, and prove no writes.

    load must return the exact (LeadHistory, suppressions, OpportunityAudits)
    snapshot. It is called again after DNS resolution; any change blocks the
    receipt. There is deliberately no store/writer argument in this API.
    """
    from dns import resolver

    factory = resolver_factory or resolver.Resolver
    before = load()
    if not isinstance(before, tuple) or len(before) != 3:
        raise RuntimeError("readonly_source_shape_invalid")
    history, suppressions, audits = before
    records, cohort, final, unresolved = mx._record_map(history, audits)
    records_by_key = {record["record_key"]: record for record in records}
    existing = mx._existing_mx(audits, records_by_key, cohort, final)

    suppressed_keys = set()
    domains = set()
    for record in unresolved:
        key = record["record_key"]
        if mx.base.suppressed(record, suppressions):
            suppressed_keys.add(key)
        else:
            domains.add(record["email"].rsplit("@", 1)[-1].rstrip(".").casefold())

    def check(domain):
        try:
            return domain, mx.classify_domain(domain, factory(configure=True))
        except Exception:
            return domain, "DNS_TEMPORARY"

    with ThreadPoolExecutor(max_workers=8) as pool:
        dns_by_domain = dict(pool.map(check, sorted(domains)))

    outcomes = {}
    for record in unresolved:
        key = record["record_key"]
        if key in suppressed_keys:
            outcomes[key] = "SUPPRESSED"
        else:
            domain = record["email"].rsplit("@", 1)[-1].rstrip(".").casefold()
            outcomes[key] = dns_by_domain.get(domain, "DNS_TEMPORARY")

    after = load()
    if after != before:
        raise RuntimeError("readonly_source_changed")
    if len(outcomes) != mx.EXPECTED_UNRESOLVED:
        raise RuntimeError("readonly_result_incomplete")

    return {
        "mode": MODE,
        "source_run": mx.SOURCE_RUN,
        "cohort_records": mx.TOTAL,
        "unresolved_records": mx.EXPECTED_UNRESOLVED,
        "dns_observed_records": len(outcomes),
        "dns_results": dict(Counter(outcomes.values())),
        "original_publication_statuses": {
            "PUBLISHED": mx.EXPECTED_FINAL["PUBLISHED"],
            "BLOCKED": mx.EXPECTED_FINAL["BLOCKED"],
            "NOT_OBSERVED": mx.EXPECTED_FINAL["NOT_OBSERVED"],
            "SUPPRESSED": mx.EXPECTED_FINAL["SUPPRESSED"],
        },
        "existing_mx_evidence_rows": len(existing),
        "mailbox_verified": 0,
        "mailbox_verification_status": "NOT_VERIFIED",
        "source_readback": "PASS",
        "source_unchanged_after_dns": "PASS",
        "opportunity_audits_writes": 0,
        "emails_sent": 0,
        "smtp_connections": 0,
        "imap_connections": 0,
        "website_requests": 0,
        "paid_provider_calls": 0,
        "diagnostic_state": "COMPLETE",
    }


def run_for_owner(event):
    from leads_chat_command import validate
    if (validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")) != MODE
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("mailbox_readonly_owner_gate")

    from registry_readonly import authorized_session, load_discovery_snapshot
    from fast_website_evidence import _read
    from private_candidate_handoff import SHEET_ID

    execution = mx.base.valid_run(os.environ.get("GITHUB_RUN_ID", ""))
    session = authorized_session()

    def load():
        suppressions, history = load_discovery_snapshot(session=session)
        audits = _read(
            session,
            "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID,
            "OpportunityAudits!A1:G10000",
        )
        return history, suppressions, audits

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        result = run_readonly(load)

    result["execution_run"] = execution
    print("EMAIL_MAILBOX_READONLY_AUDIT=" + json.dumps(
        result, sort_keys=True, separators=(",", ":")))
