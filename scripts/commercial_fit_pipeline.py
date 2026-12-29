"""Offline end-to-end commercial-fit evaluation pipeline.

Composes the existing private audit receipt adapter, deterministic scorer and
human-review packet. It performs no registry reads, persistence, CRM writes,
email, network requests, or outreach.
"""
from __future__ import annotations

from datetime import date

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
    """Return a score plus a complete review packet for one verified lead."""
    if not isinstance(lead, dict) or lead.get("status") != "verified_lead":
        return {"status": "BLOCKED", "reason": "lead_not_verified", "services": []}
    if (identity_verified is not True or suppression_checked is not True
            or lead.get("suppressed") is not False):
        return {"status": "BLOCKED", "reason": "suppressed_or_identity_unverified", "services": []}
    identity_key = lead.get("identity_key")
    if not isinstance(identity_key, str) or not identity_key:
        return {"status": "BLOCKED", "reason": "identity_key_missing", "services": []}
    business_name = lead.get("company_name") or lead.get("name")
    if not isinstance(business_name, str) or not business_name.strip():
        return {"status": "BLOCKED", "reason": "business_name_missing", "services": []}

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
    review_packet = None
    if scored["status"] == "SCORED":
        used_refs = {ref for service in scored["services"] for ref in service["evidence_refs"]}
        review_evidence = [
            {
                "evidence_ref": item["evidence_ref"],
                "signal_code": item["signal_code"],
                "source_kind": item["source_kind"],
                "source_url": item["source_url"],
                "observed_at": item["observed_at"],
                "independence_key": item["independence_key"],
            }
            for item in evidence if item["evidence_ref"] in used_refs
        ]
        review_packet = build_human_review_packet(
            scored,
            evidence_items=review_evidence,
            business={"name": business_name, "website_url": source_url},
        )
    result = dict(scored)
    result["review_packet"] = review_packet
    result["production_integration"] = False
    result["outreach_authorized"] = False
    result["crm_writes"] = 0
    result["emails_sent"] = 0
    return result


_COHORT_STAGES = (
    "verified_intake", "potential_fit", "conversations", "proposals", "paying_clients",
)


def _nonnegative_or_unknown(value):
    return value is None or (type(value) is int and value >= 0)


def _ratio(numerator, denominator, *, scale=1):
    """Exact source counts plus a two-decimal, half-up display value."""
    if numerator is None or denominator is None or denominator == 0:
        return None
    quotient, remainder = divmod(numerator * scale * 100, denominator)
    if remainder * 2 >= denominator:
        quotient += 1
    whole, decimal = divmod(quotient, 100)
    return {"numerator": numerator, "denominator": denominator,
            "value": f"{whole}.{decimal:02d}"}


def summarize_review_cohort(*, period_start, period_end, counts,
                            effort_minutes, cost_eur_cents):
    """Calculate manual review-only metrics from anonymous, supplied totals.

    The caller supplies unique, confirmed counts from one observation cohort;
    None means unknown or incompletely measured. This function cannot verify
    provenance, uniqueness, permission, or whether the supplied cohort is true.
    No register access, persistence, network, or contact action occurs.
    """
    try:
        start = date.fromisoformat(period_start)
        end = date.fromisoformat(period_end)
        if (period_start != start.isoformat() or period_end != end.isoformat()
                or start > end):
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("cohort_period_invalid") from None
    if (type(counts) is not dict or set(counts) != set(_COHORT_STAGES)
            or not all(_nonnegative_or_unknown(value) for value in counts.values())):
        raise ValueError("cohort_counts_invalid")
    if not all(_nonnegative_or_unknown(value) for value in (effort_minutes, cost_eur_cents)):
        raise ValueError("cohort_effort_or_cost_invalid")

    known = [counts[stage] for stage in _COHORT_STAGES if counts[stage] is not None]
    if any(later > earlier for earlier, later in zip(known, known[1:])):
        raise ValueError("cohort_counts_not_monotonic")

    conversion_percent = {
        f"{earlier}_to_{later}": _ratio(counts[later], counts[earlier], scale=100)
        for earlier, later in zip(_COHORT_STAGES, _COHORT_STAGES[1:])
    }
    effort_and_cost = {
        stage: {
            "minutes_per_result": _ratio(effort_minutes, counts[stage]),
            "eur_cents_per_result": _ratio(cost_eur_cents, counts[stage]),
        }
        for stage in ("verified_intake", "paying_clients")
    }
    return {
        "measurement_basis": "caller_supplied_review_only",
        "period_start": period_start,
        "period_end": period_end,
        "counts": {stage: counts[stage] for stage in _COHORT_STAGES},
        "effort_minutes": effort_minutes,
        "cost_eur_cents": cost_eur_cents,
        "conversion_percent": conversion_percent,
        "effort_and_cost": effort_and_cost,
        "production_integration": False,
        "outreach_authorized": False,
    }
