"""Read deduplication and independent HMAC suppression without writes."""
import json
import os
import re
from urllib.parse import quote

from dedupe_preflight import load_registry_values, candidate_identity, DomainOverlapIndex
from historical_v2 import read_production_state

REGISTRY_ID = "1p4vZnCdcex9zpTAV-ssebXqZcBS2TU6KfXwS-4d2iSI"
REGISTRY_TAB = "DedupeRegistry"
_ID = re.compile(r"^[A-Za-z0-9_-]{15,128}$")
_TAB = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,40}$")


def authorized_session():
    raw = (os.getenv("LEAD_REGISTRY_SERVICE_ACCOUNT_JSON", "").strip()
           or os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip())
    if not raw:
        raise RuntimeError("registry_credentials_missing")
    try:
        info = json.loads(raw)
        if not isinstance(info, dict) or info.get("type") != "service_account":
            raise ValueError("invalid credential")
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account
        cred = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
        return AuthorizedSession(cred)
    except Exception:
        raise RuntimeError("registry_auth_invalid") from None


def read_values(session, spreadsheet_id, tab):
    if not _ID.fullmatch(spreadsheet_id) or not _TAB.fullmatch(tab):
        raise RuntimeError("registry_location_invalid")
    url = ("https://sheets.googleapis.com/v4/spreadsheets/"
           + spreadsheet_id + "/values/" + quote(tab + "!A:J", safe=""))
    try:
        response = session.get(url, timeout=20)
        if response.status_code != 200:
            raise RuntimeError("read_failed")
        values = response.json().get("values")
        if not isinstance(values, list):
            raise RuntimeError("missing_values")
        return values
    except Exception:
        raise RuntimeError("registry_read_failed") from None


def load_suppressions(session=None):
    session = session if session is not None else authorized_session()
    ordinary = load_registry_values(read_values(session, REGISTRY_ID, REGISTRY_TAB))
    historic = read_production_state(session, read_values, REGISTRY_ID)
    if historic.get("status") != "historical_v2_suppression":
        raise RuntimeError("historical_suppression_unavailable")
    return ordinary + [historic]


# Private append-only discoveries are suppressed for NEW SEARCHES only.
# Do not add them to load_suppressions(): a lead still needs its first draft.
LEAD_HISTORY_ID = "13dLUKiX3mWjPWly_UPJFYolOcLc2JBD7Cxv2QBHXRGM"
LEAD_HISTORY_TAB = "LeadHistory"
DRAFT_QUEUE_ID = "1AOsEsxkG2He6SOlD92BZpmY2DAj3716Fp953oqgy1jk"
DRAFT_QUEUE_HEADERS = ["draft_id", "created_at", "company", "email", "source_url", "subject", "body"]
LEAD_HISTORY_HEADERS = [
    "first_seen_run", "company", "website", "email", "source_url",
    "status", "draft_id", "recorded_at",
]


def validate_approved_snapshot(approved, history):
    """A current Approved row must already have its permanent verified history."""
    from approved_handoff import COLS, STATUS
    if not approved or approved[0] != list(COLS):
        raise RuntimeError("approved_registry_headers_invalid")
    known = {tuple(row[:5]) for row in history[1:]
             if len(row) == len(LEAD_HISTORY_HEADERS) and row[5] == "verified_lead"}
    seen = set()
    for row in approved[1:]:
        if (not isinstance(row, list) or len(row) != len(COLS) or
                row[-1] != STATUS or tuple(row[:5]) not in known or
                tuple(row[1:4]) in seen):
            raise RuntimeError("approved_registry_history_mismatch")
        seen.add(tuple(row[1:4]))


def require_current_approved_batch(approved, history, run_id):
    """Require the last atomic subbatch, not the cumulative owner-run total.

    Only use during the current serialized owner run; historical reads must
    not compare against a later replacement of the rolling Approved view.
    Inputs are already validated by load_discovery_snapshot.
    """
    from approved_handoff import MAX
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9]{1,20}", run_id):
        raise RuntimeError("approved_snapshot_run_invalid")
    if not any(row[0] == run_id for row in history[1:]):
        return 0
    last = history[-1]
    if last[0] != run_id or last[5] != "verified_lead" or not last[7]:
        raise RuntimeError("approved_snapshot_not_current")
    start = len(history) - 1
    while (start > 1 and history[start - 1][0] == run_id
           and history[start - 1][7] == last[7]):
        start -= 1
    expected = history[start:]
    if (not 1 <= len(expected) <= MAX
            or any(row[5] != "verified_lead" for row in expected)
            or [row[:5] for row in approved[1:]] != [row[:5] for row in expected]):
        raise RuntimeError("approved_latest_batch_mismatch")
    return len(expected)


def read_history_approved(session):
    """One read-only batchGet for the same full columns as the two old GETs."""
    if not _ID.fullmatch(LEAD_HISTORY_ID):
        raise RuntimeError("registry_location_invalid")
    tabs = (LEAD_HISTORY_TAB, "Approved")
    url = ("https://sheets.googleapis.com/v4/spreadsheets/"
           + LEAD_HISTORY_ID + "/values:batchGet")
    try:
        response = session.get(
            url, params={"ranges": [tab + "!A:J" for tab in tabs],
                         "majorDimension": "ROWS", "valueRenderOption": "FORMATTED_VALUE"},
            timeout=20)
        if response.status_code != 200:
            raise RuntimeError("read_failed")
        data = response.json()
        if not isinstance(data, dict) or data.get("spreadsheetId") != LEAD_HISTORY_ID:
            raise RuntimeError("wrong_spreadsheet")
        ranges = data.get("valueRanges")
        if not isinstance(ranges, list) or len(ranges) != len(tabs):
            raise RuntimeError("missing_ranges")
        results = []
        for tab, value_range in zip(tabs, ranges):
            # Sheets clamps A:J to the actual grid width. The live history
            # grid ends at H and Approved ends at I. Still require all schema
            # columns, the same tab and a range starting at row 1; retain
            # wider responses through J to detect unexpected populated cells.
            end_columns = "[HIJ]" if tab == LEAD_HISTORY_TAB else "[IJ]"
            expected = (r"(?:'" + re.escape(tab) + r"'|" + re.escape(tab)
                        + r")!A(?:1)?:" + end_columns + r"(?:[1-9][0-9]*)?")
            if (not isinstance(value_range, dict)
                    or not isinstance(value_range.get("range"), str)
                    or not re.fullmatch(expected, value_range["range"])
                    or value_range.get("majorDimension") != "ROWS"
                    or not isinstance(value_range.get("values"), list)):
                raise RuntimeError("invalid_range")
            results.append(value_range["values"])
        return tuple(results)
    except Exception:
        # Preserve the old fail-closed read contract: never fall back to a
        # partial snapshot, a different spreadsheet, or an automatic retry.
        raise RuntimeError("registry_read_failed") from None


def load_discovery_snapshot(session=None, *, current_run=None):
    """Read complete suppression state and its exact history once per stage."""
    session = session if session is not None else authorized_session()
    baseline = load_suppressions(session=session)
    values, approved = read_history_approved(session)
    if not values or values[0] != LEAD_HISTORY_HEADERS:
        raise RuntimeError("lead_history_headers_invalid")
    if len(values) <= 1:
        raise RuntimeError("lead_history_empty_suppression")
    history = []
    names, domains, emails = set(), DomainOverlapIndex(), set()
    for number, raw in enumerate(values[1:], start=2):
        if not isinstance(raw, list) or len(raw) > len(LEAD_HISTORY_HEADERS):
            raise RuntimeError("lead_history_invalid_row")
        if not any(str(x).strip() for x in raw):
            raise RuntimeError("lead_history_blank_row")
        padded = [str(x or "").strip() for x in raw] + [""] * (len(LEAD_HISTORY_HEADERS) - len(raw))
        run_id, company, website, email, source, status, draft_id, created = padded
        if (not company or not email or not source or status not in {"verified_lead", "draft_queued", "draft_saved"}):
            raise RuntimeError("lead_history_incomplete")
        identity = candidate_identity({"company": company, "website": website,
                                       "email": email, "official_url": source})
        if not identity["domains"] or not identity["emails"] or not identity["company"]:
            raise RuntimeError("lead_history_identity_missing")
        if (identity["company"] in names or email.casefold() in emails or
                any(domains.matches(d) for d in identity["domains"])):
            raise RuntimeError("lead_history_duplicate_identity")
        names.add(identity["company"])
        domains.update(identity["domains"])
        emails.add(email.casefold())
        history.append({"identity": identity, "status": status, "row_number": number,
                        "source": "LeadHistory", "first_seen_run": run_id})

    validate_approved_snapshot(approved, values)
    if current_run is not None:
        require_current_approved_batch(approved, values, current_run)

    # DraftQueue is another persistent private source of used businesses.
    # Important for manually prepared drafts not yet in LeadHistory.
    queue = read_values(session, DRAFT_QUEUE_ID, "DraftQueue")
    if not queue or queue[0] != DRAFT_QUEUE_HEADERS:
        raise RuntimeError("draft_queue_registry_headers_invalid")
    # A header-only DraftQueue is a legitimate state, not a read failure:
    # the owner emptied the queue on 2026-12-22 (all concept drafts removed).
    # It simply contributes zero suppressions. A missing or mis-headed
    # queue above still fails closed.
    seen_ids = set()
    for number, raw in enumerate(queue[1:], start=2):
        if not isinstance(raw, list) or len(raw) > len(DRAFT_QUEUE_HEADERS):
            raise RuntimeError("draft_queue_registry_invalid_row")
        if not any(str(value).strip() for value in raw):
            continue
        padded = [str(value or "").strip() for value in raw] + [""] * (len(DRAFT_QUEUE_HEADERS) - len(raw))
        draft_id, created, company, email, source, subject, body = padded
        if (not re.fullmatch(r"draft-[0-9a-f]{32}", draft_id) or
                draft_id in seen_ids or not company or
                not email or email.count("@") != 1 or not source or
                not source.startswith(("https://", "http://"))):
            raise RuntimeError("draft_queue_registry_invalid_identity")
        seen_ids.add(draft_id)
        identity = candidate_identity({"company": company, "website": source, "email": email})
        if not identity["company"] or not identity["domains"] or not identity["emails"]:
            raise RuntimeError("draft_queue_registry_identity_missing")
        history.append({"identity": identity, "status": "draft_queued", "row_number": number,
                        "source": "DraftQueue", "draft_id": draft_id})
    return baseline + history, values



def _read_light_columns(session, spreadsheet_id, tab, columns):
    """Read only identity columns; reject absent, truncated or malformed ranges."""
    if not _ID.fullmatch(spreadsheet_id) or not _TAB.fullmatch(tab):
        raise RuntimeError("registry_location_invalid")
    url = ("https://sheets.googleapis.com/v4/spreadsheets/"
           + spreadsheet_id + "/values:batchGet")
    ranges = [tab + "!" + col for col in columns]
    try:
        response = session.get(url, params={"ranges": ranges,
            "majorDimension": "ROWS", "valueRenderOption": "FORMATTED_VALUE"}, timeout=20)
        if response.status_code != 200:
            raise ValueError("http_error")
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("spreadsheetId") != spreadsheet_id:
            raise ValueError("wrong_sheet")
        results = payload.get("valueRanges")
        if not isinstance(results, list) or len(results) != len(columns):
            raise ValueError("missing_ranges")
        out = []
        for column, item in zip(columns, results):
            if not isinstance(item, dict) or item.get("majorDimension") != "ROWS":
                raise ValueError("invalid_dimension")
            actual = item.get("range", "")
            # Sheets may append row numbers and clamp the end row.
            if not re.fullmatch(re.escape(tab) + "!" + re.escape(column.split(":")[0])
                                + r"(?:1)?:"
                                + re.escape(column.split(":")[-1]) + r"[1-9][0-9]*",
                                actual):
                raise ValueError("invalid_range")
            values = item.get("values")
            if not isinstance(values, list) or not values:
                raise ValueError("empty_range")
            out.append(values)
        return out
    except Exception:
        raise RuntimeError("registry_read_failed") from None


def load_light_scan_suppressions(session=None):
    """Complete scan-only suppression identities, without audit row validation.

    Keep the historical HMAC/registry gate intact. Do not reuse this reader for
    CHECK/audit, which also require approved-batch and row-integrity proofs.
    """
    from dedupe_preflight import candidate_identity
    session = session if session is not None else authorized_session()
    baseline = load_suppressions(session=session)
    history_identity, history_status = _read_light_columns(
        session, LEAD_HISTORY_ID, LEAD_HISTORY_TAB, ("B:D", "F:F"))
    if (history_identity[0] != ["company", "website", "email"]
            or history_status[0] != ["status"]
            or len(history_identity) <= 1
            or len(history_identity) != len(history_status)):
        raise RuntimeError("lead_history_light_incomplete")
    result = list(baseline)
    for index, (fields, status_row) in enumerate(
            zip(history_identity[1:], history_status[1:]), start=2):
        if (not isinstance(fields, list) or len(fields) != 3
                or not isinstance(status_row, list) or len(status_row) != 1
                or status_row[0] not in {"verified_lead", "draft_queued", "draft_saved"}):
            raise RuntimeError("lead_history_light_incomplete")
        company, website, email = fields
        identity = candidate_identity({"company": company, "website": website, "email": email})
        if not identity["company"] or not identity["domains"] or not identity["emails"]:
            raise RuntimeError("lead_history_light_incomplete")
        # Scan suppresses by domain/email only; names alone can collide.
        identity["company"] = ""
        result.append({"identity": identity, "status": status_row[0],
                       "row_number": index})

    (queue_identity,) = _read_light_columns(
        session, DRAFT_QUEUE_ID, "DraftQueue", ("C:E",))
    if queue_identity[0] != ["company", "email", "source_url"]:
        raise RuntimeError("draft_queue_light_incomplete")
    for index, fields in enumerate(queue_identity[1:], start=2):
        if not isinstance(fields, list) or len(fields) != 3:
            raise RuntimeError("draft_queue_light_incomplete")
        company, email, source = fields
        identity = candidate_identity({"company": company, "website": source, "email": email})
        if not identity["company"] or not identity["domains"] or not identity["emails"]:
            raise RuntimeError("draft_queue_light_incomplete")
        # Scan suppresses by domain/email only; names alone can collide.
        identity["company"] = ""
        result.append({"identity": identity, "status": "draft_queued",
                       "row_number": index})
    return result

def load_discovery_suppressions(session=None):
    # Preserve the existing discovery/historical review interface.
    return load_discovery_snapshot(session=session)[0]


def anonymous_hmac_audit(identities, session=None, *, clock=None):
    """Read-only V2 comparison; aggregate counts only, never identities or keys.

    Legacy HistoricalHmac uses a separate legacy key/reader and is deliberately
    not counted as V2 proof. Fail closed without the authorized private vault.
    """
    from datetime import datetime, timezone
    from historical_v2 import match, parse_rows, TAB_NAME
    session = session if session is not None else authorized_session()
    record = read_production_state(session, read_values, REGISTRY_ID)
    public = read_values(session, REGISTRY_ID, TAB_NAME)
    parsed = parse_rows(public, record['v2_key'], complete=True)
    counts = {'compared': 0, 'hits': 0}
    for identity in identities:
        if not isinstance(identity, dict) or not all(
                isinstance(identity.get(k), set) for k in ('emails', 'domains')):
            raise RuntimeError('hmac_audit_identity_invalid')
        counts['compared'] += 1
        counts['hits'] += bool(match(identity, record))
    now = clock() if clock is not None else datetime.now(timezone.utc)
    return {'register': 'HistoricalHmacV2', 'register_records': parsed['count'],
            **counts, 'checked_at': now.isoformat(), 'legacy_register': 'NOT_VERIFIED'}


def anonymous_legacy_hmac_audit(identities, *, session=None):
    """Use restored historical V1 key derivation; strict read-only verification."""
    from historical_suppression import (TAB_NAME, hmac_key, validate_rows,
                                        suppression_row, email_or_domain_is_suppressed)
    session = session if session is not None else authorized_session()
    key = hmac_key()
    parsed = validate_rows(read_values(session, REGISTRY_ID, TAB_NAME), key, complete=True)
    record = suppression_row(parsed, key)
    hits = 0
    for identity in identities:
        if not isinstance(identity, dict) or not all(
                isinstance(identity.get(k), set) for k in ('emails', 'domains')):
            raise RuntimeError('hmac_audit_identity_invalid')
        hits += bool(email_or_domain_is_suppressed(identity, record))
    return {'register_records': parsed['count'], 'compared': len(identities), 'hits': hits}


def anonymous_dual_hmac_audit(identities, *, legacy_reader=None, session=None, clock=None):
    """Aggregate both HMAC registers, fail closed if legacy protected reader absent.

    Legacy reader must independently validate its key, register completeness and
    match logic. This adapter never prints or returns raw identities or tokens.
    """
    if legacy_reader is None:
        legacy_reader = lambda identities, session=None: anonymous_legacy_hmac_audit(
            identities, session=session)
    # Do not claim success for V2 alone: both readers must complete first.
    try:
        v2 = anonymous_hmac_audit(identities, session=session, clock=clock)
    except Exception:
        raise RuntimeError('audit_stage_v2_blocked') from None
    try:
        legacy = legacy_reader(identities, session=session)
    except Exception as exc:
        safe = {'historical_suppression_hash_or_key_mismatch',
                'historical_suppression_service_account_missing',
                'historical_suppression_private_key_unavailable',
                'historical_suppression_incomplete', 'registry_read_failed'}
        reason = str(exc) if str(exc) in safe else 'legacy_unknown'
        raise RuntimeError('audit_stage_v1_' + reason) from None
    if (not isinstance(legacy, dict) or legacy.get('register_records') != 1128
            or legacy.get('compared') != v2['compared']
            or type(legacy.get('hits')) is not int
            or not 0 <= legacy['hits'] <= v2['compared']):
        raise RuntimeError('historical_legacy_audit_incomplete')
    return {'checked_at': v2['checked_at'], 'leads_checked': v2['compared'],
            'HistoricalHmac': {'records': legacy['register_records'],
                               'compared': legacy['compared'], 'hits': legacy['hits']},
            'HistoricalHmacV2': {'records': v2['register_records'],
                                 'compared': v2['compared'], 'hits': v2['hits']},
            'total_hit_events': legacy['hits'] + v2['hits']}
