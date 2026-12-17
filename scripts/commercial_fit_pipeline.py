"""Offline end-to-end commercial-fit evaluation pipeline.

Composes the existing private audit receipt adapter, deterministic scorer and
human-review packet. It performs no registry reads, persistence, CRM writes,
email, network requests, or outreach.
"""
from __future__ import annotations

from commercial_fit import score_commercial_fit
from commercial_fit_evidence import build_commercial_fit_evidence
from commercial_fit_review import build_human_review_packet


def evaluate_commercial_fit(
    lead,
    audits,
    *,
    record_key,
    source_sha256,
    source_url,
    identity_verified,
    suppression_checked,
    now=None,
):
    """Return a score plus review-required packet for one exact verified lead.

    lead must be the opaque private-readback object for this one identity.
    The two attestations must come from the existing private readback gate.
    No lead identifiers or contact details are copied into the returned result.
    """
    if not isinstance(lead, dict) or lead.get("status") != "verified_lead":
        return {"status": "BLOCKED", "reason": "lead_not_verified", "services": []}
    if (identity_verified is not True or suppression_checked is not True
            or lead.get("suppressed") is not False):
        return {"status": "BLOCKED", "reason": "suppressed_or_identity_unverified", "services": []}
    identity_key = lead.get("identity_key")
    if not isinstance(identity_key, str) or not identity_key:
        return {"status": "BLOCKED", "reason": "identity_key_missing", "services": []}

    evidence = build_commercial_fit_evidence(
        audits,
        record_key=record_key,
        source_sha256=source_sha256,
        identity_key=identity_key,
        source_url=source_url,
        identity_verified=identity_verified,
        suppression_checked=suppression_checked,
        suppressed=lead["suppressed"],
        now=now,
    )
    scored = score_commercial_fit(lead, evidence, now=now)
    result = dict(scored)
    result["review_packet"] = (
        build_human_review_packet(scored) if scored["status"] == "SCORED" else None
    )
    result["production_integration"] = False
    result["outreach_authorized"] = False
    result["crm_writes"] = 0
    result["emails_sent"] = 0
    return result
