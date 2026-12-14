"""Offline-only compatibility contracts for the open-source integration lab.

No network client, credential handling, registry access, or persistent writes.
All inputs must be synthetic fixtures until a separate live-test approval.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import Any, Iterable

from url_safety import resolve_public_endpoint


@dataclass(frozen=True)
class LabPolicy:
    network_enabled: bool = False
    production_enabled: bool = False
    registry_write_enabled: bool = False
    outbound_email_enabled: bool = False
    real_prospect_data_enabled: bool = False


DEFAULT_POLICY = LabPolicy()


def enforce_offline_lab(policy: LabPolicy = DEFAULT_POLICY) -> None:
    """Fail closed if any capability outside the synthetic lab is enabled."""
    if any((
        policy.network_enabled,
        policy.production_enabled,
        policy.registry_write_enabled,
        policy.outbound_email_enabled,
        policy.real_prospect_data_enabled,
    )):
        raise RuntimeError("oss_lab_policy_violation")


def prepare_crawl4ai_request(
    url: str,
    *,
    official_site_verified: bool,
    suppressions_checked: bool,
    resolver,
    policy: LabPolicy = DEFAULT_POLICY,
) -> dict[str, Any]:
    """Prepare (but never send) a bounded Crawl4AI /crawl request."""
    enforce_offline_lab(policy)
    if not official_site_verified:
        raise ValueError("official_site_not_verified")
    if not suppressions_checked:
        raise ValueError("historical_suppressions_not_checked")
    endpoint = resolve_public_endpoint(url, resolver=resolver)
    if endpoint is None or endpoint.scheme != "https":
        raise ValueError("crawl_target_not_approved")
    return {"urls": [url], "crawler_config": {}}


def prepare_activepieces_event(
    run_id: str,
    *,
    stage: str,
    owner_approved: bool,
    policy: LabPolicy = DEFAULT_POLICY,
) -> dict[str, Any]:
    """Prepare an idempotent manual-review event; never dispatch a workflow."""
    enforce_offline_lab(policy)
    if not owner_approved:
        raise ValueError("owner_approval_required")
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,80}", run_id or ""):
        raise ValueError("invalid_run_id")
    if stage != "manual_review_required":
        raise ValueError("unsupported_lab_stage")
    event_id = sha256(f"{run_id}:{stage}".encode()).hexdigest()
    return {
        "event_id": event_id,
        "run_id": run_id,
        "stage": stage,
        "requires_manual_approval": True,
        "production_action": False,
    }


def prepare_twenty_record(
    lead: dict[str, Any],
    *,
    owner_approved: bool,
    private_readback_sha256: str,
    policy: LabPolicy = DEFAULT_POLICY,
) -> dict[str, Any]:
    """Prepare a minimal CRM payload; no API call or personal contact fields."""
    enforce_offline_lab(policy)
    if not owner_approved:
        raise ValueError("owner_approval_required")
    if not re.fullmatch(r"[a-f0-9]{64}", private_readback_sha256 or ""):
        raise ValueError("exact_private_readback_required")
    if lead.get("status") != "verified_website_and_email":
        raise ValueError("lead_not_fully_verified")
    required = ("company", "website", "branch")
    if not all(isinstance(lead.get(key), str) and lead[key].strip() for key in required):
        raise ValueError("lead_fields_incomplete")
    payload = {
        "company": lead["company"],
        "website": lead["website"],
        "branch": lead["branch"],
        "lead_status": "verified",
        "evidence_sha256": private_readback_sha256,
    }
    payload["idempotency_key"] = sha256(
        json.dumps(payload, sort_keys=True).encode()
    ).hexdigest()
    return payload


def merge_openprospector_waterfall_fixture(
    initial: dict[str, Any],
    providers: Iterable[dict[str, Any]],
    *,
    essential_fields: tuple[str, ...],
    policy: LabPolicy = DEFAULT_POLICY,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Exercise waterfall gap-filling using fixture results only."""
    enforce_offline_lab(policy)
    record = dict(initial)
    attempts: list[dict[str, Any]] = []
    for provider in providers:
        name = str(provider.get("name") or "")
        covers = tuple(provider.get("covers") or ())
        if not name or not covers:
            raise ValueError("invalid_provider_fixture")
        missing = [field for field in covers if not record.get(field)]
        if not missing:
            attempts.append({"provider": name, "status": "skipped_no_gaps"})
            continue
        result = provider.get("result") or {}
        changed = False
        for field in missing:
            value = result.get(field)
            if value not in (None, "", [], {}):
                record[field] = value
                changed = True
        attempts.append({
            "provider": name,
            "status": "fixture_used" if changed else "fixture_miss",
        })
        if all(record.get(field) for field in essential_fields):
            break
    return record, attempts
