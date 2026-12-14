"""Import only fully verified private lead records into the sales pipeline."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from approved_handoff import COLS as APPROVED_COLUMNS
from dedupe_preflight import match_candidate, normalize_domain
from lead_audit_handoff import (
    CONFIRMED, EVIDENCE_COLUMNS, HISTORY_COLUMNS, _digest, verify_private_batch,
)
from registry_readonly import require_current_approved_batch, validate_approved_snapshot
from new_leads import safe_hint

from .sheets_schema import PIPELINE_HEADERS, SERVICES

HEX_64 = re.compile(r"[0-9a-f]{64}\Z")


def _stamp(value: object):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def make_lead_id(company: str, website: str, email: str) -> str:
    payload = json.dumps([company.strip(), website.strip(), email.strip().casefold()],
                         ensure_ascii=True, separators=(",", ":"))
    return "lead-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _rows(values, headers, label):
    if not isinstance(values, list) or not values or values[0] != list(headers):
        raise RuntimeError(label + "_HEADERS_INVALID")
    output = []
    for row in values[1:]:
        if not isinstance(row, list) or len(row) != len(headers):
            raise RuntimeError(label + "_ROW_INVALID")
        output.append(dict(zip(headers, row)))
    return output


def _safe_official_source(website, source_url):
    site = safe_hint(website)
    source = safe_hint(source_url)
    if not site or not source:
        return False
    if urlsplit(site).scheme != "https" or urlsplit(source).scheme != "https":
        return False
    return normalize_domain(site) == normalize_domain(source)


def prepare_pipeline_records(*, approved_values, history_values, evidence_values,
                             run_id, goal, suppressions, suppression_snapshot_complete,
                             existing_records=(), now=None):
    """Build idempotent pipeline rows from an exact verified owner-run.

    The suppression snapshot must include DedupeRegistry and HMAC state plus
    historical LeadHistory/DraftQueue rows, with only this run's own
    verified_lead rows excluded. A missing source blocks the import.
    """
    if not suppression_snapshot_complete or not isinstance(suppressions, list):
        raise RuntimeError("ACQUISITION_SUPPRESSION_SNAPSHOT_REQUIRED")
    if not re.fullmatch(r"[1-9][0-9]{0,19}", str(run_id)) or type(goal) is not int or not 1 <= goal <= 1000:
        raise ValueError("ACQUISITION_RUN_SCOPE_INVALID")

    _rows(approved_values, APPROVED_COLUMNS, "APPROVED")
    history = _rows(history_values, HISTORY_COLUMNS, "HISTORY")
    evidence = _rows(evidence_values, EVIDENCE_COLUMNS, "EVIDENCE")

    validate_approved_snapshot(approved_values, history_values)
    require_current_approved_batch(approved_values, history_values, str(run_id))
    if verify_private_batch(history_values, evidence_values, str(run_id), goal) != goal:
        raise RuntimeError("ACQUISITION_VERIFIED_COHORT_INCOMPLETE")

    history_by_identity = {}
    for row in history:
        if row["first_seen_run"] != str(run_id):
            continue
        key = (row["company"], row["website"], row["email"], row["source_url"])
        if key in history_by_identity:
            raise RuntimeError("ACQUISITION_HISTORY_DUPLICATE")
        history_by_identity[key] = row

    evidence_by_key = {}
    for row in evidence:
        if row["source_tab"] != "Approved":
            continue
        if row["record_key"] in evidence_by_key:
            raise RuntimeError("ACQUISITION_EVIDENCE_DUPLICATE")
        evidence_by_key[row["record_key"]] = row

    existing = {str(row.get("lead_id")) for row in existing_records if isinstance(row, dict)}
    clock = now or datetime.now(timezone.utc)
    if not isinstance(clock, datetime) or clock.tzinfo is None:
        raise ValueError("ACQUISITION_CLOCK_INVALID")
    timestamp = clock.astimezone(timezone.utc).isoformat()
    prepared = []
    for row in history:
        if row["first_seen_run"] != str(run_id) or row["status"] != "verified_lead":
            continue
        identity = (row["company"], row["website"], row["email"], row["source_url"])
        if identity not in history_by_identity:
            raise RuntimeError("ACQUISITION_HISTORY_LINK_MISSING")
        if (not _safe_official_source(row["website"], row["source_url"])
                or row["email"].split("@", 1)[0].casefold() not in {"info", "contact"}
                or _stamp(row["recorded_at"]) is None):
            raise RuntimeError("ACQUISITION_OFFICIAL_LEAD_INVALID")
        record_key = "Approved:" + _digest([row["company"], row["website"], row["email"]])[:24]
        proof = evidence_by_key.get(record_key)
        if (proof is None or proof["status"] not in CONFIRMED
                or proof["company"] != row["company"] or proof["website"] != row["website"]
                or proof["email"] != row["email"] or proof["email_source_url"] != row["source_url"]
                or not HEX_64.fullmatch(proof["source_sha256"])
                or _stamp(proof["checked_at"]) is None):
            raise RuntimeError("ACQUISITION_OFFICIAL_EVIDENCE_MISMATCH")
        for field in ("facts_json", "feature_mentions_json"):
            parsed = json.loads(proof[field])
            if not isinstance(parsed, (list, dict)):
                raise RuntimeError("ACQUISITION_EVIDENCE_JSON_INVALID")
        lead_id = make_lead_id(row["company"], row["website"], row["email"])
        if lead_id in existing:
            continue
        candidate = {"company": row["company"], "website": row["website"],
                     "email": row["email"], "lead_id": lead_id}
        suppression = match_candidate(candidate, suppressions)
        if suppression:
            pipeline_status = "SUPPRESSED"
            contact_status = "SUPPRESSED"
            next_action = "Geen contact; behoud de bestaande uitsluiting."
            reason = str(suppression.get("status") or "HISTORICAL_SUPPRESSION")
        else:
            pipeline_status = "OPPORTUNITY_REVIEW_REQUIRED"
            contact_status = "NOT_REVIEWED"
            next_action = "Controleer een concrete kans en beoordeel contactrechten afzonderlijk."
            reason = ""
        prepared.append({
            "lead_id": lead_id,
            "source_run_id": str(run_id),
            "company": row["company"],
            "website": row["website"],
            "general_email": row["email"],
            "branch": proof["branch"],
            "source_url": row["source_url"],
            "evidence_record_key": record_key,
            "evidence_sha256": proof["source_sha256"],
            "verified_at": proof["checked_at"],
            "pipeline_status": pipeline_status,
            "opportunity_status": "NEEDS_EVIDENCE",
            "service": "NONE",
            "opportunity_id": "",
            "permission_id": "",
            "contact_status": contact_status,
            "next_action": next_action,
            "created_at": timestamp,
            "updated_at": timestamp,
            "last_contact_at": "",
            "response_status": "NONE",
            "outcome": "OPEN",
            "owner_notes": reason,
            "verification_status": "verified_website_and_email",
        })
        existing.add(lead_id)

    return prepared


def to_contact_lead(record: dict) -> dict:
    """Map a private pipeline row to the exact contact-gate input shape."""
    if not isinstance(record, dict):
        raise ValueError("PIPELINE_RECORD_INVALID")
    pipeline_status = str(record.get("pipeline_status") or "").upper()
    contact_status = str(record.get("contact_status") or "").upper()
    response_status = str(record.get("response_status") or "").upper()
    suppression = ""
    if pipeline_status == "SUPPRESSED" or contact_status in {"SUPPRESSED", "WITHDRAWN"}:
        suppression = "SUPPRESSED"
    elif pipeline_status == "OPTED_OUT" or response_status == "OPTED_OUT":
        suppression = "OPT_OUT"
    elif pipeline_status == "BOUNCED" or response_status == "BOUNCED":
        suppression = "BOUNCE"
    elif pipeline_status in {"DRAFT_READY", "DRAFT_CREATED", "SENT", "REPLIED", "WON", "LOST", "HOLD"}:
        suppression = "DO_NOT_CONTACT"
    return {
        "lead_id": str(record.get("lead_id") or ""),
        "status": str(record.get("verification_status") or ""),
        "company": str(record.get("company") or ""),
        "website": str(record.get("website") or ""),
        "email": str(record.get("general_email") or ""),
        "email_source_url": str(record.get("source_url") or ""),
        "permission_id": str(record.get("permission_id") or ""),
        "pipeline_status": pipeline_status,
        "contact_status": contact_status,
        "response_status": response_status,
        "suppression_status": suppression,
    }


def validate_opportunity_review(lead: dict, review: dict, *, now=None) -> dict:
    """Accept only an owner-confirmed, same-site, source-bound finding."""
    if not isinstance(lead, dict) or not isinstance(review, dict):
        raise ValueError("OPPORTUNITY_INPUT_INVALID")
    current = now or datetime.now(timezone.utc)
    observed = _stamp(review.get("observed_at"))
    reviewed = _stamp(review.get("reviewed_at"))
    if (str(review.get("review_status") or "").upper() != "CONFIRMED"
            or not review.get("reviewed_by") or reviewed is None or reviewed > current
            or observed is None or observed > current):
        raise RuntimeError("OPPORTUNITY_NOT_OWNER_CONFIRMED")
    service = str(review.get("service") or "").upper()
    if service not in SERVICES - {"NONE"}:
        raise RuntimeError("OPPORTUNITY_SERVICE_INVALID")
    summary = str(review.get("finding_summary") or "").strip()
    excerpt = str(review.get("exact_excerpt") or "").strip()
    source_url = str(review.get("source_url") or "").strip()
    digest = str(review.get("evidence_sha256") or "").strip()
    if (not summary or len(summary) > 240 or not excerpt or len(excerpt) > 240
            or not _safe_official_source(lead.get("website", ""), source_url)
            or not HEX_64.fullmatch(digest)):
        raise RuntimeError("OPPORTUNITY_EVIDENCE_INVALID")
    return {
        "opportunity_id": str(review.get("opportunity_id") or ""),
        "lead_id": str(lead.get("lead_id") or ""),
        "service": service,
        "finding_summary": summary,
        "exact_excerpt": excerpt,
        "source_url": source_url,
        "evidence_sha256": digest,
        "reviewed_by": str(review["reviewed_by"]),
        "reviewed_at": reviewed.isoformat(),
        "review_status": "CONFIRMED",
    }


def to_sheet_row(record: dict, headers=PIPELINE_HEADERS) -> list[str]:
    if not isinstance(record, dict):
        raise ValueError("PIPELINE_RECORD_INVALID")
    return [str(record.get(column, "") or "") for column in headers]
