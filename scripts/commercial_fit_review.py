"""Explicit human review gate for offline commercial-fit results.

This module prepares a review packet and records a supplied human decision.
It does not persist decisions, authorize outreach, write CRM data, or send mail.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone


ALLOWED_DECISIONS = {"APPROVE_POTENTIAL_FIT", "REJECT_POTENTIAL_FIT"}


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
        refs = item.get("evidence_refs")
        codes = item.get("signal_codes")
        if (not isinstance(item.get("service"), str)
                or type(item.get("fit_score")) is not int
                or not isinstance(refs, list) or not refs
                or any(not isinstance(ref, str) or not ref for ref in refs)
                or len(set(refs)) != len(refs)
                or not isinstance(codes, list)
                or any(not isinstance(code, str) for code in codes)):
            raise ValueError("review_service_invalid")
        normalized.append({
            "service": item["service"],
            "fit_score": item["fit_score"],
            "evidence_count": item.get("evidence_count"),
            "signal_codes": sorted(codes),
            "evidence_refs": sorted(refs),
            "status": item.get("status"),
            "evidence_assessment": item.get("evidence_assessment"),
        })
    return sorted(normalized, key=lambda item: item["service"])


def score_fingerprint(result):
    normalized = _canonical_services(result)
    raw = json.dumps(normalized, sort_keys=True, ensure_ascii=True,
                     separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def build_human_review_packet(result):
    """Create a review-required packet; never approve automatically."""
    services = _canonical_services(result)
    refs = sorted({ref for item in services for ref in item["evidence_refs"]})
    return {
        "review_status": "REVIEW_REQUIRED",
        "score_fingerprint": score_fingerprint(result),
        "services": services,
        "required_evidence_refs": refs,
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
    """Validate a human's explicit decision against the exact review packet."""
    if not isinstance(packet, dict) or packet.get("review_status") != "REVIEW_REQUIRED":
        raise ValueError("review_packet_invalid")
    if not isinstance(reviewer_id, str) or not reviewer_id.strip():
        raise ValueError("reviewer_identity_required")
    if decision not in ALLOWED_DECISIONS:
        raise ValueError("human_decision_required")
    try:
        packet_services = _canonical_services({"status": "SCORED", "services": packet.get("services")})
    except ValueError:
        raise ValueError("review_packet_invalid") from None
    packet_refs = sorted({ref for item in packet_services for ref in item["evidence_refs"]})
    fingerprint_input = {"status": "SCORED", "services": packet_services}
    if (packet_refs != packet.get("required_evidence_refs")
            or score_fingerprint(fingerprint_input) != packet.get("score_fingerprint")):
        raise ValueError("review_packet_tampered")
    if score_fingerprint_value != packet.get("score_fingerprint"):
        raise ValueError("review_score_changed")
    required = packet.get("required_evidence_refs")
    if (not isinstance(required, list) or not required
            or not isinstance(reviewed_evidence_refs, list)
            or any(not isinstance(ref, str) for ref in reviewed_evidence_refs)
            or sorted(set(reviewed_evidence_refs)) != required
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
