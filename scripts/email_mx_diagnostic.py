"""Owner-only DNS mail-routing diagnostics for the unresolved historical cohort.

This checks domain routing only. It never verifies individual mailboxes, sends
messages, visits websites, changes original classifications, or promotes leads.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path

import dns.exception
import dns.resolver

import email_publication_audit as base
import email_publication_gap_retest as gap

MODE = "EMAIL_MX_DIAGNOSTIC_2097"
CHECKER = "email-domain-mx-diagnostic-2097-v1"
SOURCE_RUN = "47295920100"
TOTAL = 2097
EXPECTED_GAP = 122
EXPECTED_UNRESOLVED = 210
EXPECTED_FINAL = {"PUBLISHED": 1566, "BLOCKED": 203, "NOT_OBSERVED": 7, "SUPPRESSED": 321}
ALLOWED = {"MX_PRESENT", "IMPLICIT_MX", "NULL_MX", "NO_MAIL_ROUTE",
           "MX_UNUSABLE", "DOMAIN_NXDOMAIN", "DNS_TEMPORARY", "SUPPRESSED"}
DOMAIN_RE = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?))*\.?$", re.I)


def _has_address(resolver, host):
    for kind in ("A", "AAAA"):
        try:
            answer = resolver.resolve(host, kind, lifetime=3)
            if answer:
                return True
        except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
            continue
        except (dns.exception.Timeout, dns.resolver.NoNameservers):
            continue
    return False


def classify_domain(domain, resolver=None):
    """Return DNS routing evidence; never infer mailbox existence."""
    if not isinstance(domain, str) or not DOMAIN_RE.fullmatch(domain):
        return "DNS_TEMPORARY"
    resolver = resolver or dns.resolver.Resolver(configure=True)
    try:
        answer = resolver.resolve(domain.rstrip("."), "MX", lifetime=3)
    except dns.resolver.NXDOMAIN:
        return "DOMAIN_NXDOMAIN"
    except dns.resolver.NoAnswer:
        return "IMPLICIT_MX" if _has_address(resolver, domain.rstrip(".")) else "NO_MAIL_ROUTE"
    except (dns.exception.Timeout, dns.resolver.NoNameservers):
        return "DNS_TEMPORARY"
    except Exception:
        return "DNS_TEMPORARY"

    exchanges = [str(row.exchange).rstrip(".").casefold() for row in answer]
    if exchanges == [""]:
        return "NULL_MX"
    if "." in exchanges:
        return "NULL_MX" if len(exchanges) == 1 else "MX_UNUSABLE"
    for host in exchanges:
        if _has_address(resolver, host):
            return "MX_PRESENT"
    return "MX_UNUSABLE"


def _now():
    return datetime.now(timezone.utc).isoformat()


def _record_map(history, audits):
    records, cohort, run, original = base.ledger(history, audits, TOTAL)
    if run != SOURCE_RUN or len(original) != TOTAL:
        raise RuntimeError("mx_source_audit_incomplete")
    selected, selected_cohort, original_again, pending_gap = gap.select(
        history, audits, total=TOTAL, source_run=SOURCE_RUN)
    if selected_cohort != cohort or original_again != original or len(pending_gap) != EXPECTED_GAP:
        raise RuntimeError("mx_gap_binding_invalid")
    gap_results = gap.readback(records, cohort, original, pending_gap,
                               audits, SOURCE_RUN, None)
    if len(gap_results) != EXPECTED_GAP:
        raise RuntimeError("mx_gap_readback_incomplete")
    final = dict(original)
    final.update(gap_results)
    counts = Counter(item["status"] for item in final.values())
    if dict(counts) != EXPECTED_FINAL:
        raise RuntimeError("mx_final_status_mismatch")
    unresolved = [r for r in records
                  if final[r["record_key"]]["status"] in {"BLOCKED", "NOT_OBSERVED"}]
    if len(unresolved) != EXPECTED_UNRESOLVED:
        raise RuntimeError("mx_unresolved_scope_mismatch")
    return records, cohort, final, unresolved


def _existing_mx(audits, records_by_key, cohort, final):
    found = {}
    for row in audits[1:]:
        if not isinstance(row, list) or len(row) != 7 or row[3] != CHECKER:
            continue
        execution, key, digest, _, checked, status, raw = row
        record = records_by_key.get(key)
        payload = json.loads(raw)
        prior = final.get(key)
        if (record is None or prior is None or key in found or digest != record["source_sha256"]
                or status not in ALLOWED or not isinstance(payload, dict)
                or set(payload) != {"source_run", "cohort", "prior_status", "prior_reason",
                                    "status", "method", "mailbox_verified", "checked_at"}
                or payload["source_run"] != SOURCE_RUN or payload["cohort"] != cohort
                or payload["prior_status"] != prior["status"]
                or payload["prior_reason"] != prior["reason"]
                or payload["status"] != status or payload["method"] != "DNS_MX_A_AAAA"
                or payload["mailbox_verified"] is not False or payload["checked_at"] != checked):
            raise RuntimeError("mx_existing_evidence_invalid")
        found[key] = status
    return found


def run_diagnostic(load, store, execution, *, capacity, resolver_factory=dns.resolver.Resolver):
    base.valid_run(execution)
    state = load()
    history, suppressions, audits = state
    records, cohort, final, unresolved = _record_map(history, audits)
    records_by_key = {r["record_key"]: r for r in records}
    existing = _existing_mx(audits, records_by_key, cohort, final)
    if type(capacity) is not int or len(audits) + len(unresolved) - len(existing) > capacity:
        raise RuntimeError("mx_audit_capacity_insufficient")

    pending = [r for r in unresolved if r["record_key"] not in existing]
    suppressed_keys = set()
    domains = {}
    for record in pending:
        if base.suppressed(record, suppressions):
            suppressed_keys.add(record["record_key"])
            continue
        domain = record["email"].rsplit("@", 1)[-1].rstrip(".").casefold()
        domains.setdefault(domain, None)

    def check(domain):
        try:
            return domain, classify_domain(domain, resolver_factory(configure=True))
        except Exception:
            return domain, "DNS_TEMPORARY"

    with ThreadPoolExecutor(max_workers=8) as pool:
        domains.update(dict(pool.map(check, sorted(domains))))

    rows = []
    for record in pending:
        key = record["record_key"]
        prior = final[key]
        status = "SUPPRESSED" if key in suppressed_keys else domains.get(
            record["email"].rsplit("@", 1)[-1].rstrip(".").casefold(), "DNS_TEMPORARY")
        if status not in ALLOWED:
            raise RuntimeError("mx_status_invalid")
        checked = _now()
        payload = dict(source_run=SOURCE_RUN, cohort=cohort,
                       prior_status=prior["status"], prior_reason=prior["reason"],
                       status=status, method="DNS_MX_A_AAAA",
                       mailbox_verified=False, checked_at=checked)
        rows.append([execution, key, record["source_sha256"], CHECKER,
                     checked, status, json.dumps(payload, sort_keys=True, separators=(",", ":"))])

    if load() != state:
        raise RuntimeError("mx_source_changed")
    if rows:
        store(rows)
    after = load()
    if after != (history, suppressions, audits + rows):
        raise RuntimeError("mx_append_readback_failed")

    observed = dict(existing)
    for row in rows:
        observed[row[1]] = row[5]
    if len(observed) != EXPECTED_UNRESOLVED:
        raise RuntimeError("mx_result_readback_incomplete")
    counts = Counter(observed.values())
    return dict(source_run=SOURCE_RUN, total=TOTAL, unresolved=EXPECTED_UNRESOLVED,
                processed=len(observed), dns_results=dict(counts),
                original_statuses={"PUBLISHED": EXPECTED_FINAL["PUBLISHED"],
                                    "BLOCKED": EXPECTED_FINAL["BLOCKED"],
                                    "NOT_OBSERVED": EXPECTED_FINAL["NOT_OBSERVED"],
                                    "SUPPRESSED": EXPECTED_FINAL["SUPPRESSED"]},
                mailbox_verified=0, candidate_promotions=0,
                emails_sent=0, paid_calls=0, website_requests=0,
                permanent_register_writes=0, private_readback="PASS",
                diagnostic_state="COMPLETE")


def run_for_owner(event):
    from leads_chat_command import validate
    if (validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")) != MODE
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("mx_owner_gate")
    execution = base.valid_run(os.environ.get("GITHUB_RUN_ID", ""))
    from registry_readonly import authorized_session, load_discovery_snapshot
    from fast_website_evidence import _read
    from lead_audit_handoff import private_grid_capacity
    from private_candidate_handoff import SHEET_ID, authorized_writer
    from lead_batch_technical import store_private_evidence
    conn = authorized_session()
    root = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID

    def load():
        suppressions, history = load_discovery_snapshot(session=conn)
        return history, suppressions, _read(conn, "OpportunityAudits!A1:G10000")

    def store(rows):
        with authorized_writer() as writer:
            return store_private_evidence(writer, root, rows)

    import sys
    stream = sys.stdout

    def report(data):
        stream.write("EMAIL_MX_DIAGNOSTIC=" + json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n")
        stream.flush()

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        capacity = private_grid_capacity(conn, root, {"OpportunityAudits": (10000, 7)})["OpportunityAudits"]
        result = run_diagnostic(load, store, execution, capacity=capacity)
    print("EMAIL_MX_DIAGNOSTIC=" + json.dumps(result, sort_keys=True, separators=(",", ":")))
