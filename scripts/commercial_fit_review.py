"""Evidence-bound human review packet validation.

This module prepares an immutable review payload and validates a supplied
human decision. Authentication and durable persistence are handled by the
separate Cloudflare commercial-review staging Worker.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from urllib.parse import urlparse

from commercial_fit import _safe_source_url


ALLOWED_DECISIONS = {"APPROVE_POTENTIAL_FIT", "REJECT_POTENTIAL_FIT"}
EVIDENCE_FIELDS = (
    "evidence_ref", "signal_code", "source_kind",
    "source_url", "observed_at", "independence_key",
)


def _canonical_services(result):
    if not isinstance(result, dict) or result.get("status") != "SCORED":
        raise ValueError("review_result_not_scored")
    services = result.get("services")
    if not isinstance(services, list) or not services:
        raise ValueError("review_services_missing")
    normalized = []
    for item in services:
        if not isinstance(item, dict):
            raise ValueError("review_service_invalid")
        refs, codes = item.get("evidence_refs"), item.get("signal_codes")
        if (not isinstance(item.get("service"), str) or not item["service"]
                or type(item.get("fit_score")) is not int
                or not 0 <= item["fit_score"] <= 100
                or type(item.get("evidence_count")) is not int or item["evidence_count"] < 2
                or not isinstance(refs, list) or not refs
                or any(not isinstance(ref, str) or not ref for ref in refs)
                or len(set(refs)) != len(refs)
                or not isinstance(codes, list)
                or any(not isinstance(code, str) or not code for code in codes)):
            raise ValueError("review_service_invalid")
        normalized.append({
            "service": item["service"],
            "fit_score": item["fit_score"],
            "evidence_count": item["evidence_count"],
            "signal_codes": sorted(codes),
            "evidence_refs": sorted(refs),
            "status": item.get("status"),
            "evidence_assessment": item.get("evidence_assessment"),
        })
    return sorted(normalized, key=lambda item: item["service"])


def _canonical_evidence(evidence_items):
    if not isinstance(evidence_items, list) or not evidence_items:
        raise ValueError("review_evidence_missing")
    normalized = []
    for item in evidence_items:
        if not isinstance(item, dict) or set(item) != set(EVIDENCE_FIELDS):
            raise ValueError("review_evidence_invalid")
        if any(not isinstance(item[key], str) or not item[key] for key in EVIDENCE_FIELDS):
            raise ValueError("review_evidence_invalid")
        if not _safe_source_url(item["source_url"]):
            raise ValueError("review_evidence_url_invalid")
        normalized.append({key: item[key] for key in EVIDENCE_FIELDS})
    normalized.sort(key=lambda item: item["evidence_ref"])
    refs = [item["evidence_ref"] for item in normalized]
    if len(set(refs)) != len(refs):
        raise ValueError("review_evidence_duplicate")
    return normalized


def _canonical_business(business):
    if not isinstance(business, dict) or set(business) != {"name", "website_url"}:
        raise ValueError("review_business_invalid")
    name, website = business.get("name"), business.get("website_url")
    if not isinstance(name, str) or not name.strip() or not isinstance(website, str):
        raise ValueError("review_business_invalid")
    if not _safe_source_url(website):
        raise ValueError("review_business_url_invalid")
    return {"name": name.strip(), "website_url": website}


def _fingerprint_payload(services, evidence_items, business):
    return {
        "services": services,
        "evidence_items": evidence_items,
        "business": business,
    }


def score_fingerprint(result, *, evidence_items=None, business=None):
    services = _canonical_services(result)
    evidence = _canonical_evidence(evidence_items or [])
    identity = _canonical_business(business or {})
    raw = json.dumps(
        _fingerprint_payload(services, evidence, identity),
        sort_keys=True, ensure_ascii=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def build_human_review_packet(result, *, evidence_items, business):
    """Create a review-required packet with the exact source observations."""
    services = _canonical_services(result)
    evidence = _canonical_evidence(evidence_items)
    identity = _canonical_business(business)
    required_refs = sorted({ref for item in services for ref in item["evidence_refs"]})
    evidence_refs = [item["evidence_ref"] for item in evidence]
    if required_refs != evidence_refs:
        raise ValueError("review_evidence_binding_invalid")
    fingerprint = score_fingerprint(result, evidence_items=evidence, business=identity)
    return {
        "review_status": "REVIEW_REQUIRED",
        "score_fingerprint": fingerprint,
        "business": identity,
        "services": services,
        "evidence_items": evidence,
        "required_evidence_refs": required_refs,
        "decision": None,
        "reviewer_id": None,
        "reviewed_at": None,
        "outreach_authorized": False,
        "crm_writes": 0,
        "emails_sent": 0,
    }


def finalize_human_review(packet, *, reviewer_id, decision,
                          reviewed_evidence_refs, score_fingerprint_value,
                          reviewed_at, now=None):
    """Validate a human decision against the exact score and evidence packet."""
    if not isinstance(packet, dict) or packet.get("review_status") != "REVIEW_REQUIRED":
        raise ValueError("review_packet_invalid")
    if not isinstance(reviewer_id, str) or not reviewer_id.strip():
        raise ValueError("reviewer_identity_required")
    if decision not in ALLOWED_DECISIONS:
        raise ValueError("human_decision_required")
    try:
        packet_services = _canonical_services({"status": "SCORED", "services": packet.get("services")})
        packet_evidence = _canonical_evidence(packet.get("evidence_items"))
        packet_business = _canonical_business(packet.get("business"))
    except ValueError:
        raise ValueError("review_packet_invalid") from None
    packet_refs = sorted({ref for item in packet_services for ref in item["evidence_refs"]})
    evidence_refs = [item["evidence_ref"] for item in packet_evidence]
    if (packet_refs != packet.get("required_evidence_refs")
            or packet_refs != evidence_refs):
        raise ValueError("review_packet_tampered")
    fingerprint_input = {"status": "SCORED", "services": packet_services}
    expected_fingerprint = score_fingerprint(
        fingerprint_input, evidence_items=packet_evidence, business=packet_business
    )
    if expected_fingerprint != packet.get("score_fingerprint"):
        raise ValueError("review_packet_tampered")
    if score_fingerprint_value != packet.get("score_fingerprint"):
        raise ValueError("review_score_changed")
    if (not isinstance(reviewed_evidence_refs, list)
            or any(not isinstance(ref, str) for ref in reviewed_evidence_refs)
            or sorted(set(reviewed_evidence_refs)) != packet_refs
            or len(reviewed_evidence_refs) != len(set(reviewed_evidence_refs))):
        raise ValueError("review_evidence_incomplete")
    try:
        stamp = datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        raise ValueError("review_timestamp_invalid") from None
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("review_timestamp_invalid")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("review_clock_timezone_required")
    stamp = stamp.astimezone(timezone.utc)
    if stamp > current.astimezone(timezone.utc):
        raise ValueError("review_timestamp_future")
    result = dict(packet)
    result.update({
        "review_status": "HUMAN_APPROVED_POTENTIAL_FIT" if decision == "APPROVE_POTENTIAL_FIT" else "HUMAN_REJECTED_POTENTIAL_FIT",
        "decision": decision,
        "reviewer_id": reviewer_id.strip(),
        "reviewed_at": stamp.isoformat(),
        "reviewed_evidence_refs": sorted(reviewed_evidence_refs),
        "outreach_authorized": False,
        "crm_writes": 0,
        "emails_sent": 0,
    })
    return result
