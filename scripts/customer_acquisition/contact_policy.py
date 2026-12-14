"""Fail-closed contact-rights gate for Dutch B2B email outreach.

A published general inbox is identity evidence, not marketing permission.
This module never sends or creates messages; it only decides whether a
separately reviewed draft may be prepared.
"""
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlsplit

from business_contacts import valid_general_email
from dedupe_preflight import normalize_domain

PURPOSE = "DIRECT_MARKETING_WEBACTUEEL"
ALLOWED_ROUTES = frozenset({
    "EXPLICIT_CONSENT",
    "EXISTING_CUSTOMER_SIMILAR_SERVICE",
    "DESIGNATED_BUSINESS_ADDRESS",
})
BLOCKING_STATES = frozenset({
    "BOUNCE", "BOUNCED", "COMPLAINT", "DO_NOT_CONTACT", "OPT_OUT",
    "OPTED_OUT", "UNSUBSCRIBED", "WITHDRAWN", "OBJECTED", "SUPPRESSED",
})
ALREADY_CONTACTED = frozenset({
    "DRAFT_READY", "DRAFT_CREATED", "SENT", "REPLIED", "WON", "LOST",
    "OPTED_OUT", "BOUNCED", "SUPPRESSED", "HOLD",
})


def _timestamp(value: object):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _https_url(value: object) -> bool:
    if not isinstance(value, str) or len(value) > 2048:
        return False
    try:
        parsed = urlsplit(value)
        return (parsed.scheme == "https" and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None)
    except ValueError:
        return False


def _true(value: object) -> bool:
    return value is True or (isinstance(value, str) and value.strip().casefold() in {"true", "1", "yes", "ja"})


def _scopes(value: object) -> set[str]:
    if isinstance(value, str):
        return {part.strip().upper() for part in value.replace(",", ";").split(";") if part.strip()}
    if isinstance(value, (list, tuple, set)):
        return {str(part).strip().upper() for part in value if str(part).strip()}
    return set()


def _blocked(reason: str, route: str = "") -> dict:
    return {"eligible": False, "decision": "CONTACT_BLOCKED", "reason": reason,
            "route": route or None}


def evaluate_contact_rights(lead: dict, permission: dict, *, now=None) -> dict:
    """Evaluate email permission independently from company/email verification.

    Supported routes are prior explicit consent, the narrow existing-customer
    exception, or a legal-entity address demonstrably designated for unsolicited
    commercial email and separately passed by legal review. A public info@ or
    contact@ address alone never satisfies this gate.
    """
    if not isinstance(lead, dict) or not isinstance(permission, dict):
        return _blocked("INPUT_INVALID")
    lead_id = str(lead.get("lead_id") or "").strip()
    if not lead_id or str(permission.get("lead_id") or "").strip() != lead_id:
        return _blocked("LEAD_PERMISSION_BINDING_MISMATCH")
    if not permission.get("permission_id"):
        return _blocked("PERMISSION_ID_MISSING")
    if (lead.get("permission_id") and
            str(lead.get("permission_id")) != str(permission.get("permission_id"))):
        return _blocked("PERMISSION_REFERENCE_MISMATCH")

    current = now or datetime.now(timezone.utc)
    if not isinstance(current, datetime) or current.tzinfo is None:
        return _blocked("CLOCK_INVALID")
    current = current.astimezone(timezone.utc)

    if lead.get("status") != "verified_website_and_email":
        return _blocked("OFFICIAL_EMAIL_NOT_VERIFIED")
    pipeline_status = str(lead.get("pipeline_status") or "").strip().upper()
    contact_status = str(lead.get("contact_status") or "").strip().upper()
    if pipeline_status and pipeline_status != "CONTACT_ELIGIBLE":
        return _blocked("PIPELINE_STATE_NOT_CONTACT_ELIGIBLE")
    if contact_status and contact_status != "CONTACT_ELIGIBLE":
        return _blocked("CONTACT_STATE_NOT_ELIGIBLE")
    if pipeline_status in ALREADY_CONTACTED:
        return _blocked("LEAD_ALREADY_IN_OUTREACH_FLOW")

    email = str(lead.get("email") or "").strip()
    if not valid_general_email(email) or email.split("@", 1)[0].casefold() not in {"info", "contact"}:
        return _blocked("GENERAL_BUSINESS_INBOX_REQUIRED")
    website = str(lead.get("website") or "").strip()
    email_source = str(lead.get("email_source_url") or lead.get("source_url") or "").strip()
    if not _https_url(website) or not _https_url(email_source):
        return _blocked("OFFICIAL_HTTPS_SOURCE_REQUIRED")
    if normalize_domain(website) != normalize_domain(email_source):
        return _blocked("EMAIL_SOURCE_DOMAIN_MISMATCH")

    suppression = str(lead.get("suppression_status") or "").strip().upper()
    if (suppression in BLOCKING_STATES or _true(lead.get("suppressed"))
            or _true(lead.get("opt_out")) or _true(lead.get("bounced"))
            or _true(lead.get("complaint"))
            or str(lead.get("response_status") or "").strip().upper() in {"OPTED_OUT", "BOUNCED"}):
        return _blocked("SUPPRESSED_OR_OBJECTED")

    route = str(permission.get("route") or "").strip().upper()
    if route not in ALLOWED_ROUTES:
        return _blocked("NO_SUPPORTED_CONTACT_ROUTE", route)
    if str(permission.get("channel") or "").strip().upper() != "EMAIL":
        return _blocked("CHANNEL_NOT_APPROVED", route)
    if str(permission.get("purpose") or "").strip().upper() != PURPOSE:
        return _blocked("PURPOSE_NOT_APPROVED", route)
    if not permission.get("proof_id") or not _https_url(permission.get("proof_url")):
        return _blocked("CONTACT_PROOF_MISSING", route)
    excerpt = str(permission.get("proof_excerpt") or "").strip()
    if len(excerpt) < 12 or len(excerpt) > 1000:
        return _blocked("CONTACT_PROOF_EXCERPT_INVALID", route)
    if str(permission.get("objection_status") or "UNKNOWN").strip().upper() != "NONE":
        return _blocked("OBJECTION_OR_UNKNOWN_STATUS", route)
    if str(permission.get("consent_status") or "").strip().upper() == "WITHDRAWN":
        return _blocked("CONSENT_WITHDRAWN", route)

    reviewed_at = _timestamp(permission.get("reviewed_at"))
    if (not permission.get("reviewed_by") or reviewed_at is None
            or reviewed_at > current):
        return _blocked("OWNER_REVIEW_MISSING", route)
    if str(permission.get("decision") or "").strip().upper() != "CONTACT_ELIGIBLE":
        return _blocked("OWNER_DECISION_NOT_ELIGIBLE", route)

    valid_until = permission.get("valid_until")
    if valid_until:
        expiry = _timestamp(valid_until)
        if expiry is None or expiry < current:
            return _blocked("CONTACT_PERMISSION_EXPIRED", route)

    recipient_type = str(permission.get("recipient_type") or "UNKNOWN").strip().upper()
    if route == "EXPLICIT_CONSENT":
        consent_at = _timestamp(permission.get("consent_at"))
        if (str(permission.get("consent_status") or "").strip().upper() != "GRANTED"
                or consent_at is None or consent_at > current
                or not {"EMAIL", "DIRECT_MARKETING"}.issubset(_scopes(permission.get("consent_scope")))
                or str(permission.get("consent_sender") or "").strip().casefold() != "webactueel"):
            return _blocked("EXPLICIT_MARKETING_CONSENT_NOT_PROVEN", route)
    elif route == "EXISTING_CUSTOMER_SIMILAR_SERVICE":
        customer_since = _timestamp(permission.get("customer_since"))
        if (customer_since is None or customer_since > current
                or not _true(permission.get("similar_service_verified"))
                or not _true(permission.get("opt_out_offered_at_collection"))
                or str(permission.get("customer_scope") or "").strip().upper() != "OWN_SIMILAR_SERVICE"):
            return _blocked("CUSTOMER_EXCEPTION_NOT_PROVEN", route)
    elif route == "DESIGNATED_BUSINESS_ADDRESS":
        if (recipient_type != "LEGAL_ENTITY"
                or str(permission.get("legal_review_status") or "").strip().upper() != "PASS"
                or str(permission.get("designation_status") or "").strip().upper() != "VERIFIED"):
            return _blocked("DESIGNATED_BUSINESS_ADDRESS_NOT_LEGALLY_VERIFIED", route)

    personal_data = _true(permission.get("personal_data"))
    basis = str(permission.get("processing_basis") or "UNKNOWN").strip().upper()
    if personal_data:
        notice = str(permission.get("privacy_notice_status") or "").strip().upper()
        if notice == "PROVIDED":
            if not _https_url(permission.get("privacy_notice_url")):
                return _blocked("PRIVACY_NOTICE_PROOF_MISSING", route)
        elif notice == "EXCEPTION_APPROVED":
            if not permission.get("privacy_exception_ref"):
                return _blocked("PRIVACY_NOTICE_EXCEPTION_NOT_DOCUMENTED", route)
        else:
            return _blocked("PRIVACY_NOTICE_NOT_CONFIRMED", route)
        if basis == "LEGITIMATE_INTEREST":
            if (not permission.get("lia_ref")
                    or str(permission.get("lia_status") or "").strip().upper() != "PASS"):
                return _blocked("LEGITIMATE_INTEREST_ASSESSMENT_MISSING", route)
        elif basis == "CONSENT":
            if str(permission.get("consent_status") or "").strip().upper() != "GRANTED":
                return _blocked("GDPR_CONSENT_NOT_PROVEN", route)
        else:
            return _blocked("GDPR_BASIS_NOT_CONFIRMED", route)
    else:
        if (basis != "NOT_PERSONAL_DATA"
                or str(permission.get("legal_review_status") or "").strip().upper() != "PASS"):
            return _blocked("PERSONAL_DATA_ASSESSMENT_NOT_CONFIRMED", route)

    return {
        "eligible": True,
        "decision": "CONTACT_ELIGIBLE",
        "reason": "CONTACT_ROUTE_AND_PRIVACY_REVIEW_PASSED",
        "route": route,
        "channel": "EMAIL",
        "permission_id": str(permission["permission_id"]),
        "reviewed_at": reviewed_at.isoformat(),
    }
