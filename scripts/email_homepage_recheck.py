"""Resume the existing private email audit, never rediscover leads.

The original, owner-imported checkpoint is mandatory. Aggregate counts alone
are not a checkpoint. Only its outcome cells may be changed; the permanent
LeadHistory, Approved and WebsiteEvidence tables remain read-only.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
from io import StringIO
import json
import os
import re
from urllib.parse import urlsplit, urlunsplit

from dedupe_preflight import match_candidate, normalize_domain
from lead_audit_handoff import _digest, CONFIRMED, HISTORY_COLUMNS, EVIDENCE_COLUMNS

MODE = "EMAIL_HOME_RECHECK_2097"
TAB = "EmailRecheck20261204"
TOTAL = 2097
FIRST_CONFIRMED = 1051
LIMIT = 100
CHUNK = 10
COLUMNS = ("record_key", "source_sha256", "first_status", "first_checked_at",
           "first_source_url", "homepage_status", "homepage_checked_at",
           "homepage_source_url", "reason")
TERMINAL = {"CONFIRMED_HOME", "NOT_CONFIRMED_HOME", "BLOCKED_HOME", "SUPPRESSED"}


def _stamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None or dt > datetime.now(timezone.utc):
        raise RuntimeError("email_checkpoint_timestamp_invalid")
    return dt


def _same_official(url, website):
    try:
        p = urlsplit(url)
        return (p.scheme in {"http", "https"} and p.hostname and not p.username
                and not p.password and p.port in (None, 80, 443)
                and normalize_domain(url) == normalize_domain(website))
    except (ValueError, TypeError):
        return False


def bind(history, evidence, checkpoint, *, total=TOTAL, first_confirmed=FIRST_CONFIRMED):
    """Exact cohort and evidence join; no network before complete validation."""
    from verify_official_lead import MAIL_RE, GENERAL, BRANCH_PROOF

    if (not history or history[0] != list(HISTORY_COLUMNS)
            or not evidence or evidence[0] != list(EVIDENCE_COLUMNS)
            or len(checkpoint) != total + 1 or checkpoint[0] != list(COLUMNS)):
        raise RuntimeError("email_checkpoint_missing_or_schema_invalid")
    proofs = {}
    for row in evidence[1:]:
        if len(row) != len(EVIDENCE_COLUMNS):
            raise RuntimeError("email_checkpoint_evidence_shape")
        if row[1] == "Approved":
            if row[0] in proofs:
                raise RuntimeError("email_checkpoint_duplicate_evidence")
            proofs[row[0]] = row
    sources = {}
    for number, row in enumerate(history[1:], 2):
        if len(row) != len(HISTORY_COLUMNS):
            raise RuntimeError("email_checkpoint_history_shape")
        if row[5] != "verified_lead":
            continue
        key = "Approved:" + _digest(row[1:4])[:24]
        if key in sources:
            raise RuntimeError("email_checkpoint_duplicate_history")
        sources[key] = (number, row)
    seen = set()
    records = []
    confirmed = 0
    for number, checkpoint_row in enumerate(checkpoint[1:], 2):
        if len(checkpoint_row) != len(COLUMNS) or not all(isinstance(v, str) for v in checkpoint_row):
            raise RuntimeError("email_checkpoint_row_invalid")
        key, digest, first, first_at, first_url, state, checked, url, reason = checkpoint_row
        if key in seen or key not in sources or key not in proofs:
            raise RuntimeError("email_checkpoint_binding_invalid")
        seen.add(key)
        history_number, h = sources[key]
        proof = proofs[key]
        company, website, email = h[1:4]
        if (proof[12] not in CONFIRMED or proof[4:7] != h[1:4]
                or proof[8] != h[4] or proof[3] != digest
                or digest != _digest([company, website, email, proof[7]])
                or not MAIL_RE.fullmatch(email) or email.split("@")[0].casefold() not in GENERAL
                or proof[7] not in BRANCH_PROOF or not _same_official(h[4], website)):
            raise RuntimeError("email_checkpoint_source_conflict")
        at = _stamp(first_at)
        if at < _stamp(h[7]):
            raise RuntimeError("email_checkpoint_precedes_history")
        if first not in {"CONTACT_CONFIRMED", "HOME_PENDING"}:
            raise RuntimeError("email_checkpoint_first_status_invalid")
        if first_url and not _same_official(first_url, website):
            raise RuntimeError("email_checkpoint_first_source_invalid")
        if first == "CONTACT_CONFIRMED":
            confirmed += 1
            if not first_url or any((state, checked, url, reason)):
                raise RuntimeError("email_checkpoint_confirmed_immutable")
        elif state:
            if (state not in TERMINAL or _stamp(checked) < at
                    or not re.fullmatch(r"[a-z0-9_]{1,80}", reason)
                    or (url and not _same_official(url, website))
                    or (state == "CONFIRMED_HOME" and not url)):
                raise RuntimeError("email_checkpoint_home_result_invalid")
        elif any((checked, url, reason)):
            raise RuntimeError("email_checkpoint_partial_row")
        records.append(dict(number=number, history_number=history_number,
                            run_id=h[0], company=company, website=website,
                            email=email, official_url=h[4], branch=proof[7],
                            first=first, state=state))
    if confirmed != first_confirmed:
        raise RuntimeError("email_checkpoint_first_count_mismatch")
    return records


def suppressed(record, suppressions):
    own = [s for s in suppressions if s.get("source") == "LeadHistory"
           and s.get("row_number") == record["history_number"]
           and s.get("first_seen_run") == record["run_id"]
           and s.get("status") == "verified_lead"]
    if len(own) != 1 or len(suppressions) < 2:
        raise RuntimeError("email_checkpoint_suppression_incomplete")
    return bool(match_candidate({k: record[k] for k in
                                 ("company", "website", "email", "official_url")},
                                [s for s in suppressions if s is not own[0]]))


def inspect_homepage(record):
    """One same-site homepage observation, retaining existing robots/SSRF rules."""
    import requests
    from verify_official_lead import (PublicHTML, _robots_policy, _get,
        _safe_same_site, AGENT, norm, CLOSED_NOTICE, identity_words_match,
        BRANCH_PROOF, published_addresses, identity_text_without_contacts, ACCESS_CHALLENGE)

    def result(status, source, reason):
        return [status, datetime.now(timezone.utc).isoformat(), source, reason]

    try:
        p = urlsplit(record["website"])
        if not _same_official(record["website"], record["website"]):
            return result("BLOCKED_HOME", "", "invalid_official_url")
        # Independent homepage evidence only; never replace the stored URL.
        home = urlunsplit((p.scheme, p.netloc, "/", "", ""))
        if not _safe_same_site(home, p.hostname):
            return result("BLOCKED_HOME", "", "url_not_public")
        with requests.Session() as session:
            policy = _robots_policy(home, session)
            if policy is None or (policy is not True and not policy.can_fetch(AGENT, home)):
                return result("BLOCKED_HOME", "", "robots_not_permitted")
            reasons = []
            html = _get(home, p.hostname, session, diagnostic=reasons.append,
                        policy=policy, robots_base=home)
            if html is None:
                return result("BLOCKED_HOME", "", "homepage_unavailable")
        page = PublicHTML()
        page.feed(html)
        visible = " ".join(page.texts)
        content = norm(visible)
        if (CLOSED_NOTICE.search(content) or ACCESS_CHALLENGE.search(content)
                or not identity_words_match(record["company"], identity_text_without_contacts(visible))
                or not any(word in content for word in BRANCH_PROOF[record["branch"]])):
            return result("BLOCKED_HOME", "", "official_identity_or_activity_unconfirmed")
        published = published_addresses(page)
        if record["email"].casefold() in published:
            return result("CONFIRMED_HOME", home, "exact_published_address")
        return result("NOT_CONFIRMED_HOME", home, "exact_address_not_observed")
    except Exception:
        return result("BLOCKED_HOME", "", "bounded_homepage_check_failed")


def baseline_digest(checkpoint):
    """Pin ordered original observations; outcome columns do not change the pin."""
    return _digest([list(row[:5]) for row in checkpoint])


def run_batch(load, save, inspect=inspect_homepage, *, baseline_sha256,
              total=TOTAL, first_confirmed=FIRST_CONFIRMED, limit=LIMIT):
    """Revalidate the whole checkpoint and fresh suppressions between chunks.

    A write is never retried automatically: uncertain writes require exact
    readback. Completed rows and first-pass observations are immutable.
    """
    if type(limit) is not int or not 1 <= limit <= LIMIT:
        raise ValueError("email_checkpoint_batch_limit")
    if not isinstance(baseline_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", baseline_sha256):
        raise RuntimeError("email_checkpoint_baseline_pin_missing")
    original = load()
    history, evidence, suppressions, checkpoint = original
    records = bind(history, evidence, checkpoint, total=total,
                   first_confirmed=first_confirmed)
    if baseline_digest(checkpoint) != baseline_sha256:
        raise RuntimeError("email_checkpoint_baseline_pin_mismatch")
    pending = [r for r in records if r["first"] == "HOME_PENDING" and not r["state"]][:limit]
    processed = 0
    for offset in range(0, len(pending), CHUNK):
        if load() != original:
            raise RuntimeError("email_checkpoint_changed")
        batch = pending[offset:offset+CHUNK]

        # Complete every selected suppression binding before ANY site request.
        blocked = {r["number"]: suppressed(r, original[2]) for r in batch}

        def check(record):
            if blocked[record["number"]]:
                return ["SUPPRESSED", datetime.now(timezone.utc).isoformat(),
                        "", "historical_suppression"]
            return inspect(record)

        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(check, batch))
        expected = [list(row) for row in original[3]]
        updates = {}
        for record, outcome in zip(batch, outcomes):
            if not isinstance(outcome, list) or len(outcome) != 4 or outcome[0] not in TERMINAL:
                raise RuntimeError("email_checkpoint_result_invalid")
            expected[record["number"] - 1][5:9] = outcome
            updates[record["number"]] = outcome
        bind(original[0], original[1], expected, total=total, first_confirmed=first_confirmed)
        if load() != original:
            raise RuntimeError("email_checkpoint_changed_before_write")
        try:
            save(updates)
        except Exception:
            # One readback only; no retry or repair of an uncertain write.
            pass
        readback = load()
        if readback[:3] != original[:3] or readback[3] != expected:
            raise RuntimeError("email_checkpoint_write_unconfirmed")
        original = readback
        processed += len(batch)
    counts = Counter(r[5] or ("FIRST_CONFIRMED" if r[2] == "CONTACT_CONFIRMED"
                              else "PENDING_HOME") for r in original[3][1:])
    if sum(counts.values()) != total:
        raise RuntimeError("email_checkpoint_reconciliation_failed")
    return dict(total=total, first_confirmed=first_confirmed,
                checked_this_run=processed, remaining=counts["PENDING_HOME"],
                totals=dict(counts), confirmed_publication=first_confirmed + counts["CONFIRMED_HOME"],
                scan_state="COMPLETE" if not counts["PENDING_HOME"] else "PARTIAL",
                verification_state="COMPLETE" if first_confirmed + counts["CONFIRMED_HOME"] == total else "PARTIAL",
                discovery_calls=0, paid_calls=0, emails_sent=0,
                permanent_register_writes=0, production_acceptance=False)


def run_for_owner(event):
    from leads_chat_command import validate
    if (validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")) != MODE
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("email_checkpoint_owner_gate")
    from registry_readonly import authorized_session, load_discovery_snapshot
    from fast_website_evidence import _read
    from lead_audit_handoff import private_grid_capacity
    from private_candidate_handoff import SHEET_ID, authorized_writer

    # An owner-approved pin from the authentic private original checkpoint is
    # mandatory across independent invocations. Never print the pin or source.
    baseline = os.environ.get("LEAD_EMAIL_RECHECK_BASELINE_SHA256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", baseline):
        raise RuntimeError("email_checkpoint_baseline_pin_missing")
    conn = authorized_session()
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    capacity = private_grid_capacity(conn, base, {TAB: (2200, len(COLUMNS))})[TAB]
    if capacity < TOTAL + 1:
        raise RuntimeError("email_checkpoint_grid_invalid")

    def load():
        suppression, history = load_discovery_snapshot(session=conn)
        evidence = _read(conn, "WebsiteEvidence!A1:N2200")
        checkpoint = _read(conn, TAB + "!A1:I" + str(capacity))
        padded = [row + [""] * (len(COLUMNS) - len(row)) for row in checkpoint]
        return history, evidence, suppression, padded

    def save(updates):
        # The pre-provisioned private checkpoint alone receives RAW values.
        # No grid creation, no changes to any original evidence or lead row.
        with authorized_writer() as writer:
            response = writer.post(base + "/values:batchUpdate", timeout=35,
                json={"valueInputOption": "RAW", "data": [
                    {"range": TAB + "!F" + str(n) + ":I" + str(n),
                     "values": [values]} for n, values in sorted(updates.items())]})
            if response.status_code != 200:
                raise RuntimeError("email_checkpoint_write_failed")

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        receipt = run_batch(load, save, baseline_sha256=baseline)
    print("EMAIL_HOME_RECHECK=" + json.dumps(receipt, sort_keys=True, separators=(",", ":")))
