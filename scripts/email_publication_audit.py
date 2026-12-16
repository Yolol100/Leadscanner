"""Fresh, owner-approved exact-address publication audit of 2,097 historical leads.

No new leads, mail, paid providers, source repairs, or legacy confirmations.
Use immutable private OpportunityAudits rows, including one cohort pin.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
from io import StringIO
import json
import os
import re
import time
from urllib.parse import urljoin, urlsplit, urlunsplit

from lead_audit_handoff import _digest, HISTORY_COLUMNS
from specialist_ux_gap_evidence import _audit_index
from email_homepage_recheck import suppressed
from verify_official_lead import (
    AGENT, GENERAL, MAIL_RE, CLOSED_NOTICE, PublicHTML, identity_words_match, ROBOTS_FAILURES,
    norm, _get, _robots_policy, _safe_same_site, _same_site_shape,
    robots_allows, published_addresses, identity_text_without_contacts,
    public_get,
)

MODE = "EMAIL_FRESH_AUDIT_2097"
CHECKER = "email-publication-recheck-2097-v1"
MARKER = "cohort-v1"
TOTAL = 2097
CHUNK = 50
CANARY = 10
WORKERS = 8
MIN_CHECKPOINT_INTERVAL = 45
DEADLINE = 320 * 60
STATUS = {"PUBLISHED", "NOT_OBSERVED", "BLOCKED", "SUPPRESSED"}
REASONS = {
    "exact_homepage_address", "exact_contact_address",
    "homepage_only_no_contact_link", "exact_address_not_observed",
    "historical_suppression", "input_not_allowed", "source_domain_conflict",
    "url_not_public", "robots_unavailable", "robots_disallowed",
    "homepage_unavailable", "contact_unavailable", "official_closure_notice",
    "homepage_identity_unverified", "access_challenge", "html_parse_unavailable",
    "contact_identity_address_unconfirmed",
}
GET_REASONS = {"url_not_public", "redirect_rejected", "http_access_denied",
               "http_rate_limited", "http_server_error", "http_not_found",
               "http_unavailable", "non_html", "size_limit", "request_timeout",
               "network_unavailable", "redirect_limit"}
REASONS |= {prefix + reason for prefix in ("homepage_", "contact_") for reason in GET_REASONS}
REASONS |= {"homepage_redirect_policy_blocked", "contact_redirect_policy_blocked"}
REASONS |= {"robots_" + reason for reason in ROBOTS_FAILURES}
CONTACT = re.compile(r"contact|over[-_]?ons|about", re.I)


def now():
    return datetime.now(timezone.utc).isoformat()


def stamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None or result > datetime.now(timezone.utc):
        raise RuntimeError("fresh_email_timestamp_invalid")
    return result


def valid_run(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value):
        raise RuntimeError("fresh_email_run_invalid")
    return value


def site_shape(url, host):
    try:
        p = urlsplit(url)
        return (bool(host) and _same_site_shape(url, host)
                and not p.query and not p.fragment and len(url) <= 512)
    except (TypeError, ValueError):
        return False


def scope(history, total=TOTAL):
    if not history or history[0] != list(HISTORY_COLUMNS):
        raise RuntimeError("fresh_email_history_schema_invalid")
    records = []
    seen = set()
    for number, row in enumerate(history[1:], 2):
        if not isinstance(row, list) or len(row) != len(HISTORY_COLUMNS):
            raise RuntimeError("fresh_email_history_row_invalid")
        if row[5] != "verified_lead":
            continue
        key = "History:" + _digest(row[1:4])[:24]
        if key in seen:
            raise RuntimeError("fresh_email_history_duplicate")
        seen.add(key)
        stamp(row[7])
        records.append(dict(record_key=key, source_sha256=_digest([number, row]),
                            history_number=number, run_id=row[0],
                            company=row[1], website=row[2], email=row[3],
                            official_url=row[4], recorded_at=row[7]))
    if total is not None and len(records) != total:
        raise RuntimeError("fresh_email_exact_cohort_changed")
    return records, _digest([[r["record_key"], r["source_sha256"]] for r in records])


def result(status, reason, source="", pages=0):
    return dict(status=status, reason=reason, source_url=source, pages=pages)


def address_observed(page, email):
    return email.casefold() in published_addresses(page)


class GuardedSession:
    """Enforce robots for every redirected page, not only the initial path."""
    def __init__(self, session, policy, host, robots_base=None):
        self.session = session
        self.policy = policy
        self.host = host
        self.robots_base = robots_base or "https://" + host + "/"
        self.final_url = ""
        self.blocked = False

    def get(self, url, **kwargs):
        import requests
        if (not site_shape(url, self.host)
                or not robots_allows(self.policy, self.robots_base, url)):
            self.blocked = True
            raise requests.RequestException("audit_page_policy_blocked")
        response = public_get(self.session, url, **kwargs)
        if response.status_code == 200:
            self.final_url = url
        return response


def contact_target(page, home, stored, host):
    # The existing source is preferred only when it is a permitted contact-like
    # URL. Otherwise use at most one currently linked official contact page.
    links = []
    for href in page.links[:2000]:
        try:
            dest = urljoin(home, href)
            p = urlsplit(dest)
            dest = urlunsplit((p.scheme, p.netloc, p.path or "/", p.query, ""))
            if (site_shape(dest, host) and CONTACT.search(p.path)
                    and dest != home and dest not in links):
                links.append(dest)
        except (ValueError, TypeError):
            continue
    if site_shape(stored, host) and CONTACT.search(urlsplit(stored).path) and stored != home:
        return stored
    links.sort(key=lambda u: 0 if "contact" in urlsplit(u).path.casefold() else 1)
    return links[0] if links else None


class PublicationHTML(PublicHTML):
    """Keep explicit brand labels separate from the text/email proof."""
    def __init__(self):
        super().__init__()
        self.site_names = []
        self.logo_names = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        # Do not turn embedded script/style or arbitrary metadata into proof.
        if not self._ignore and not self._hidden_element(tag, fields):
            if tag == "meta" and (fields.get("property") or "").casefold() == "og:site_name":
                value = (fields.get("content") or "").strip()
                if value and len(value) <= 200 and len(self.site_names) < 16:
                    self.site_names.append(value)
            if tag == "img":
                alt = (fields.get("alt") or "").strip()
                marks = " ".join(fields.get(k) or "" for k in ("class", "id", "src"))
                if (alt and len(alt) <= 200 and len(self.logo_names) < 16
                        and re.search(r"(?<![a-z0-9])logo(?![a-z0-9])", marks, re.I)):
                    self.logo_names.append(alt)
        super().handle_starttag(tag, attrs)


def _brand_name(value, *, logo=False):
    # Full-name equality, not a fuzzy similarity or domain/email token match.
    if not isinstance(value, str) or not value or "@" in value or re.search(
            r"(?:https?://|www\.)", value, re.I):
        return ""
    text = norm(value)
    if logo:
        text = re.sub(r"\s+logo$", "", text).strip()
    text = re.sub(r"\s+(?:b v|bv|v o f|vof)$", "", text).strip()
    return text


def independent_identity(page, company):
    identity_text = identity_text_without_contacts(" ".join(page.texts))
    if identity_words_match(company, identity_text):
        return True
    # Conservative extra evidence: exact full registered brand (minus legal
    # suffix), corroborated by two separate first-party brand declarations.
    # A single meta tag, alt label, fuzzy name, generic company or conflicting
    # label is insufficient. The existing publication test remains separate.
    target = _brand_name(company)
    if not target or not identity_words_match(target, target):
        return False
    site = {_brand_name(v) for v in getattr(page, "site_names", [])}
    logos = {_brand_name(v, logo=True) for v in getattr(page, "logo_names", [])}
    return site == {target} and logos == {target}


def inspect(record, *, session_factory=None, contact_identity_fallback=False, evidence_observer=None):
    """Public HTML observation only. No SMTP, alternate domain, or identity search."""
    import requests
    email = record["email"]
    if not MAIL_RE.fullmatch(email) or email.split("@")[0].casefold() not in GENERAL:
        return result("BLOCKED", "input_not_allowed")
    try:
        p = urlsplit(record["website"])
        host = p.hostname
        home = urlunsplit((p.scheme, p.netloc, "/", "", ""))
        if (not site_shape(home, host)
                or not _same_site_shape(record["website"], host)
                or not _same_site_shape(record["official_url"], host)):
            return result("BLOCKED", "source_domain_conflict")
        if not _safe_same_site(home, host):
            return result("BLOCKED", "url_not_public")
    except (ValueError, TypeError):
        return result("BLOCKED", "input_not_allowed")
    with (session_factory or requests.Session)() as session:
        session.trust_env = False
        robot_reasons = []
        policy = _robots_policy(home, session, diagnostic=robot_reasons.append)
        if policy is None:
            reason = robot_reasons[-1] if robot_reasons and robot_reasons[-1] in ROBOTS_FAILURES else "unavailable"
            return result("BLOCKED", "robots_" + reason)
        if policy is not True and not policy.can_fetch(AGENT, home):
            return result("BLOCKED", "robots_disallowed")
        guarded = GuardedSession(session, policy, host, home)

        def page_at(url, label):
            guarded.final_url = ""
            guarded.blocked = False
            why = []
            html = _get(url, host, guarded, diagnostic=why.append)
            if html is None:
                reason = ("redirect_policy_blocked" if guarded.blocked
                          else why[-1] if why and why[-1] in GET_REASONS else "unavailable")
                return None, "", label + "_" + reason
            if not guarded.final_url or not site_shape(guarded.final_url, host):
                return None, "", label + "_redirect_rejected"
            page = PublicationHTML()
            try:
                page.feed(html)
            except (ValueError, AssertionError):
                return None, "", "html_parse_unavailable"
            if evidence_observer is not None:
                evidence_observer(label, html, page)
            return page, guarded.final_url, ""

        page, actual, failure = page_at(home, "homepage")
        if failure:
            return result("BLOCKED", failure, pages=1)
        content = norm(" ".join(page.texts))
        if CLOSED_NOTICE.search(content):
            return result("BLOCKED", "official_closure_notice", actual, 1)
        if re.search(r"\b(?:verify you are human|checking your browser|just a moment|access denied)\b", content):
            return result("BLOCKED", "access_challenge", actual, 1)
        home_identity = independent_identity(page, record["company"])
        if not home_identity and not contact_identity_fallback:
            return result("BLOCKED", "homepage_identity_unverified", actual, 1)
        if home_identity and address_observed(page, email):
            return result("PUBLISHED", "exact_homepage_address", actual, 1)
        # An unverified homepage may only supply a currently linked contact
        # page, never an unlinked historical URL or an alternative company.
        stored = record["official_url"] if home_identity else ""
        dest = contact_target(page, actual, stored, host)
        if not dest:
            if not home_identity:
                return result("BLOCKED", "homepage_identity_unverified", actual, 1)
            return result("NOT_OBSERVED", "homepage_only_no_contact_link", actual, 1)
        if policy is not True and not policy.can_fetch(AGENT, dest):
            return result("BLOCKED", "robots_disallowed", actual, 1)
        sub, source, failure = page_at(dest, "contact")
        if failure:
            return result("BLOCKED", failure, actual, 2)
        content = norm(" ".join(sub.texts))
        if CLOSED_NOTICE.search(content):
            return result("BLOCKED", "official_closure_notice", source, 2)
        if re.search(r"\b(?:verify you are human|checking your browser|just a moment|access denied)\b", content):
            return result("BLOCKED", "access_challenge", source, 2)
        if not home_identity and not (independent_identity(sub, record["company"])
                                      and address_observed(sub, email)):
            return result("BLOCKED", "contact_identity_address_unconfirmed", source, 2)
        if address_observed(sub, email):
            return result("PUBLISHED", "exact_contact_address", source, 2)
        return result("NOT_OBSERVED", "exact_address_not_observed", source, 2)


def validate_result(record, data):
    if (not isinstance(data, dict) or set(data) != {"status", "reason", "source_url", "pages"}
            or data["status"] not in STATUS or data["reason"] not in REASONS
            or type(data["pages"]) is not int or not 0 <= data["pages"] <= 2):
        raise RuntimeError("fresh_email_result_invalid")
    status, reason, source, pages = (data[k] for k in ("status", "reason", "source_url", "pages"))
    if (not isinstance(source, str) or (source and not site_shape(source, urlsplit(record["website"]).hostname))
            or (status == "PUBLISHED" and
                (not source or (reason, pages) not in {("exact_homepage_address", 1), ("exact_contact_address", 2)}))
            or (status == "NOT_OBSERVED" and
                (not source or (reason, pages) not in {("homepage_only_no_contact_link", 1),
                                                       ("exact_address_not_observed", 2)}))
            or (status == "SUPPRESSED" and (reason, source, pages) != ("historical_suppression", "", 0))
            or (status == "BLOCKED" and reason in {"exact_homepage_address", "exact_contact_address",
                    "homepage_only_no_contact_link", "exact_address_not_observed", "historical_suppression"})):
        raise RuntimeError("fresh_email_result_conflict")


def pack(run, record, data, cohort, execution):
    validate_result(record, data)
    payload = dict(cohort=cohort, execution_run=valid_run(execution), **data)
    return [run, record["record_key"], record["source_sha256"], CHECKER,
            now(), data["status"], json.dumps(payload, sort_keys=True, separators=(",", ":"))]


def ledger(history, audits, total=TOTAL):
    # A completed audit is pinned to its original immutable cohort. Later
    # verified leads may be appended to LeadHistory; they must not invalidate
    # or expand the historical audit being resumed.
    all_records, _ = scope(history, None)
    all_by_key = {r["record_key"]: r for r in all_records}
    indexed = _audit_index(audits)
    relevant = [r for r in indexed.values() if r[3] == CHECKER]
    if not relevant:
        if len(all_records) != total:
            raise RuntimeError("fresh_email_exact_cohort_changed")
        cohort = _digest([[r["record_key"], r["source_sha256"]] for r in all_records])
        return all_records, cohort, None, {}
    markers = [r for r in relevant if r[1] == MARKER]
    if len(markers) != 1:
        raise RuntimeError("fresh_email_marker_missing")
    marker = markers[0]
    started = stamp(marker[4])
    run = valid_run(marker[0])
    result_rows = [r for r in relevant if r is not marker]
    if len(result_rows) == total:
        selected = {}
        for row in result_rows:
            key, digest = row[1], row[2]
            rec = all_by_key.get(key)
            if rec is None or digest != rec["source_sha256"] or key in selected:
                raise RuntimeError("fresh_email_ledger_binding_invalid")
            selected[key] = rec
        records = sorted(selected.values(), key=lambda r: r["history_number"])
    else:
        # Partial first-run ledgers are resumable only while the original
        # history still has the exact cohort size; never guess missing keys.
        if len(all_records) != total:
            raise RuntimeError("fresh_email_exact_cohort_changed")
        records = all_records
    cohort = _digest([[r["record_key"], r["source_sha256"]] for r in records])
    if (len(records) != total or marker[2] != cohort or marker[5] != "COHORT_PINNED"
            or json.loads(marker[6]) != {"total": total, "method": CHECKER}):
        raise RuntimeError("fresh_email_cohort_pin_mismatch")
    by_key = {r["record_key"]: r for r in records}
    completed = {}
    for row in result_rows:
        rid, key, digest, _, checked, state, raw = row
        rec = by_key.get(key)
        data = json.loads(raw)
        if (rid != run or rec is None or key in completed or digest != rec["source_sha256"]
                or not isinstance(data, dict) or data.get("cohort") != cohort
                or data.get("status") != state or stamp(checked) < max(started, stamp(rec["recorded_at"]))):
            raise RuntimeError("fresh_email_ledger_binding_invalid")
        valid_run(data.get("execution_run"))
        if set(data) != {"cohort", "execution_run", "status", "reason", "source_url", "pages"}:
            raise RuntimeError("fresh_email_ledger_payload_invalid")
        validate_result(rec, {k: data[k] for k in ("status", "reason", "source_url", "pages")})
        completed[key] = data
    return records, cohort, run, completed


def receipt(completed, total, checked_this_run):
    counts = Counter(r["status"] for r in completed.values())
    reasons = Counter(r["reason"] for r in completed.values())
    remaining = total - len(completed)
    if remaining < 0 or sum(counts.values()) != len(completed):
        raise RuntimeError("fresh_email_reconciliation_failed")
    return dict(total=total, processed=len(completed), processed_this_run=checked_this_run,
                remaining=remaining, confirmed_publication=counts["PUBLISHED"],
                totals=dict(counts), reasons=dict(reasons),
                logical_page_attempts=sum(r["pages"] for r in completed.values()),
                scan_state="COMPLETE" if not remaining else "PARTIAL",
                verification_state="COMPLETE" if counts["PUBLISHED"] == total else "PARTIAL",
                prior_confirmations_reused=0, discovery_calls=0, paid_calls=0,
                emails_sent=0, permanent_register_writes=0, private_readback="PASS")


def run_audit(load, store, execution, *, capacity, total=TOTAL,
              observe=inspect, suppression_check=suppressed, deadline=None, report=None,
              checkpoint_interval=0):
    valid_run(execution)
    deadline = deadline if deadline is not None else time.monotonic() + DEADLINE
    original = load()
    history, suppressions, audits = original
    records, cohort, run, completed = ledger(history, audits, total)
    initial_count = len(completed)
    if (type(capacity) is not int or capacity > 10000
            or len(audits) + total - initial_count + (run is None) > capacity):
        raise RuntimeError("fresh_email_capacity_insufficient")

    def locked():
        if load() != original:
            raise RuntimeError("fresh_email_source_changed")

    def append(rows):
        nonlocal original, history, suppressions, audits
        locked()
        try:
            store(rows)
        except Exception:
            # Uncertain writes are never retried without exact readback.
            pass
        actual = load()
        if actual != (history, suppressions, audits + rows):
            raise RuntimeError("fresh_email_append_unconfirmed")
        original = actual
        history, suppressions, audits = actual

    if run is None:
        run = execution
        marker = [run, MARKER, cohort, CHECKER, now(), "COHORT_PINNED",
                  json.dumps({"total": total, "method": CHECKER}, sort_keys=True)]
        append([marker])
        ledger(history, audits, total)
    pending = [r for r in records if r["record_key"] not in completed]
    while pending:
        if time.monotonic() + 120 >= deadline:
            break
        checkpoint_start = time.monotonic()
        locked()
        size = CANARY if not completed else CHUNK
        batch = pending[:size]
        # Every selected record must be bound to the exact historical row.
        # Only its own verified history entry may be excluded; all other
        # suppression matches remain hard no-visit outcomes.
        denied = {r["record_key"]: suppression_check(r, suppressions) for r in batch}

        def check(record):
            if denied[record["record_key"]]:
                return result("SUPPRESSED", "historical_suppression")
            return observe(record)

        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            outcomes = list(pool.map(check, batch))
        rows = [pack(run, r, data, cohort, execution) for r, data in zip(batch, outcomes)]
        append(rows)
        _, _, actual_run, completed = ledger(history, audits, total)
        if actual_run != run or any(r["record_key"] not in completed for r in batch):
            raise RuntimeError("fresh_email_readback_invalid")
        pending = pending[len(batch):]
        if report is not None:
            report(receipt(completed, total, len(completed)-initial_count))
        # Bound Sheets API read/write pressure even when all sites are suppressed.
        if pending and checkpoint_interval > 0:
            delay = max(0, checkpoint_interval - (time.monotonic() - checkpoint_start))
            if time.monotonic() + delay + 120 >= deadline:
                break
            time.sleep(delay)
    return receipt(completed, total, len(completed)-initial_count)


def run_for_owner(event):
    from leads_chat_command import validate
    if (validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")) != MODE
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("fresh_email_owner_gate")
    run = valid_run(os.environ.get("GITHUB_RUN_ID", ""))
    from registry_readonly import authorized_session, load_discovery_snapshot
    from fast_website_evidence import _read
    from lead_audit_handoff import private_grid_capacity
    from private_candidate_handoff import SHEET_ID, authorized_writer
    from lead_batch_technical import store_private_evidence

    conn = authorized_session()
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID

    def load():
        suppressions, history = load_discovery_snapshot(session=conn)
        audits = _read(conn, "OpportunityAudits!A1:G10000")
        return history, suppressions, audits

    def store(rows):
        with authorized_writer() as writer:
            return store_private_evidence(writer, base, rows)

    # Only scalar, fixed-category checkpoint receipts are emitted publicly.
    import sys
    stream = sys.stdout

    def report(data):
        stream.write("EMAIL_FRESH_CHECKPOINT=" + json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n")
        stream.flush()

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        capacity = private_grid_capacity(conn, base, {"OpportunityAudits": (10000, 7)})["OpportunityAudits"]
        summary = run_audit(load, store, run, capacity=capacity, report=report,
                            checkpoint_interval=MIN_CHECKPOINT_INTERVAL)
    print("EMAIL_FRESH_AUDIT=" + json.dumps(summary, sort_keys=True, separators=(",", ":")))
