"""Offline evidence-bound commercial-fit rules; no discovery, CRM or outreach."""
from __future__ import annotations

import ipaddress
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse


MAX_AGE = timedelta(days=90)
MIN_SCORE = 30
MIN_EVIDENCE = 2
ALLOWED_SOURCES = {
    "SEO_AUDIT", "UX_AUDIT", "WEBSITE_EVIDENCE",
    "PUBLIC_ADS_OBSERVATION", "ANALYTICS_AUDIT",
}
BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".test", ".invalid")


# Transparent rule weights, not probabilities, intent, or calibrated outcomes.
SERVICE_RULES = {
    "WEB_DESIGN": {
        "mobile_navigation_problem": 30,
        "broken_contact_path": 35,
        "core_web_vitals_poor": 25,
    },
    "SEO": {
        "indexability_blocker": 35,
        "structured_data_missing": 20,
        "organic_visibility_gap": 30,
        "core_web_vitals_poor": 20,
        "content_gap": 15,
    },
    "SEA": {
        "paid_search_observed": 20,
        "landing_page_conversion_issue": 30,
        "conversion_tracking_missing": 35,
    },
    "CRO": {
        "broken_contact_path": 35,
        "landing_page_conversion_issue": 30,
        "mobile_navigation_problem": 25,
        "analytics_tracking_missing": 20,
    },
    "ANALYTICS": {
        "analytics_tracking_missing": 40,
        "conversion_tracking_missing": 40,
        "call_tracking_missing": 20,
    },
    "CONTENT_MARKETING": {
        "content_gap": 30,
        "organic_visibility_gap": 15,
        "structured_data_missing": 10,
    },
    "SOCIAL_ADVERTISING": {
        "social_campaign_observed": 20,
        "campaign_landing_mismatch": 30,
        "social_conversion_tracking_missing": 30,
    },
    "LINKBUILDING": {
        "documented_authority_gap": 30,
        "organic_visibility_gap": 15,
    },
}


def _parse_time(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _safe_source_url(value):
    """Syntactic public-URL guard; performs no DNS or network lookup."""
    if not isinstance(value, str):
        return False
    try:
        parsed = urlparse(value)
        host = parsed.hostname
        if parsed.scheme.lower() != "https" or not host:
            return False
        if parsed.username or parsed.password:
            return False
        host = host.rstrip(".").lower()
        if not host or host == "localhost" or host.endswith(BLOCKED_HOST_SUFFIXES):
            return False
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return "." in host
        return address.is_global
    except ValueError:
        return False


def score_commercial_fit(lead, evidence, *, now=None):
    """Score potential service fit from explicit, recent, identity-bound proof.

    Each evidence record must carry an independence_key identifying its
    underlying audit run/observation. Distinct references from one run count
    as one independent item. This function performs no I/O.
    """
    if not isinstance(lead, dict) or lead.get("status") != "verified_lead":
        return {"status": "BLOCKED", "reason": "lead_not_verified", "services": []}
    if lead.get("suppressed") is not False:
        return {"status": "BLOCKED", "reason": "suppressed_or_unknown", "services": []}
    identity = lead.get("identity_key")
    if not isinstance(identity, str) or not identity:
        return {"status": "BLOCKED", "reason": "identity_key_missing", "services": []}
    if not isinstance(evidence, list):
        return {"status": "BLOCKED", "reason": "evidence_shape_invalid", "services": []}

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("timezone_required")
    current = current.astimezone(timezone.utc)

    accepted = []
    rejected = defaultdict(int)
    seen_refs = set()
    for item in evidence:
        if not isinstance(item, dict):
            rejected["invalid_record"] += 1
            continue
        ref = item.get("evidence_ref")
        if not isinstance(ref, str) or not ref or ref in seen_refs:
            rejected["missing_or_duplicate_ref"] += 1
            continue
        seen_refs.add(ref)
        if item.get("identity_key") != identity:
            rejected["identity_mismatch"] += 1
            continue
        if item.get("verified") is not True:
            rejected["not_verified"] += 1
            continue
        if item.get("source_kind") not in ALLOWED_SOURCES:
            rejected["source_not_allowed"] += 1
            continue
        if not _safe_source_url(item.get("source_url")):
            rejected["source_url_invalid"] += 1
            continue
        independence_key = item.get("independence_key")
        if not isinstance(independence_key, str) or not independence_key.strip():
            rejected["independence_key_missing"] += 1
            continue
        observed = _parse_time(item.get("observed_at"))
        if observed is None:
            rejected["timestamp_invalid"] += 1
            continue
        age = current - observed
        if age < timedelta(0) or age > MAX_AGE:
            rejected["stale_or_future"] += 1
            continue
        code = item.get("signal_code")
        if not isinstance(code, str) or not any(code in rules for rules in SERVICE_RULES.values()):
            rejected["signal_unknown"] += 1
            continue
        accepted.append(item)

    scores = {}
    for service, rules in SERVICE_RULES.items():
        matched = [item for item in accepted if item["signal_code"] in rules]
        independent_keys = {item["independence_key"] for item in matched}
        # Repeated observations of one signal never stack. The signal contributes
        # its configured weight once; distinct underlying observations are still
        # required independently for qualification.
        best_weight_per_signal = {
            code: rules[code]
            for code in {item["signal_code"] for item in matched}
        }
        score = min(100, sum(best_weight_per_signal.values()))
        if score >= MIN_SCORE and len(independent_keys) >= MIN_EVIDENCE:
            scores[service] = {
                "fit_score": score,
                "evidence_count": len(independent_keys),
                "signal_codes": sorted(best_weight_per_signal),
                "status": "POTENTIAL_FIT",
                "evidence_assessment": "MINIMUM_CRITERIA_MET",
            }

    ordered = sorted(scores.items(), key=lambda pair: (-pair[1]["fit_score"], pair[0]))
    return {
        "status": "SCORED" if ordered else "INSUFFICIENT_EVIDENCE",
        "services": [{"service": key, **value} for key, value in ordered],
        "accepted_evidence_count": len(accepted),
        "rejected_evidence": dict(sorted(rejected.items())),
        "interpretation": (
            "Potential service fit only; not buying intent, contact permission, "
            "budget, urgency, statistical confidence, or purchase probability."
        ),
        "outreach_authorized": False,
        "crm_writes": 0,
        "emails_sent": 0,
    }
