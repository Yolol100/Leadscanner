"""Compose the four OSS adapters into one synthetic, offline-only handoff.

This module prepares payloads only. It never sends HTTP requests, calls a
provider, dispatches an Activepieces flow, or writes to Twenty CRM.
"""
from __future__ import annotations

import socket
from typing import Any, Iterable
from urllib.parse import urlsplit

from .policy import (
    DEFAULT_POLICY,
    LabPolicy,
    enforce_offline_lab,
    merge_openprospector_waterfall_fixture,
    prepare_activepieces_event,
    prepare_crawl4ai_request,
    prepare_twenty_record,
)


_SYNTHETIC_PUBLIC_IP = "93.184.216.34"


def synthetic_fixture_resolver(host, port, type=socket.SOCK_STREAM):
    """Resolve only reserved .invalid fixtures without using DNS or a socket."""
    if not (host or "").lower().endswith(".invalid"):
        raise OSError("synthetic_fixture_domain_required")
    return [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (_SYNTHETIC_PUBLIC_IP, port))
    ]


def _require_synthetic_website(value: Any) -> str:
    parsed = urlsplit(value if isinstance(value, str) else "")
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or not parsed.hostname.lower().endswith(".invalid")
    ):
        raise ValueError("synthetic_fixture_website_required")
    return value


def _require_synthetic_email(value: Any) -> str:
    if not isinstance(value, str) or "@" not in value:
        raise ValueError("synthetic_fixture_email_required")
    domain = value.rsplit("@", 1)[1].lower()
    if not domain.endswith(".invalid"):
        raise ValueError("synthetic_fixture_email_required")
    return value


def prepare_integrated_pipeline(
    lead: dict[str, Any],
    provider_fixtures: Iterable[dict[str, Any]],
    *,
    essential_fields: tuple[str, ...],
    run_id: str,
    official_site_verified: bool,
    suppressions_checked: bool,
    owner_approved: bool,
    private_readback_sha256: str,
    policy: LabPolicy = DEFAULT_POLICY,
) -> dict[str, Any]:
    """Prepare one synthetic handoff for OpenProspector, Crawl4AI, Activepieces and Twenty."""
    enforce_offline_lab(policy)

    enriched, attempts = merge_openprospector_waterfall_fixture(
        lead,
        provider_fixtures,
        essential_fields=essential_fields,
        policy=policy,
    )
    website = _require_synthetic_website(enriched.get("website"))
    _require_synthetic_email(enriched.get("email"))

    crawl_request = prepare_crawl4ai_request(
        website,
        official_site_verified=official_site_verified,
        suppressions_checked=suppressions_checked,
        resolver=synthetic_fixture_resolver,
        policy=policy,
    )
    workflow_event = prepare_activepieces_event(
        run_id,
        stage="manual_review_required",
        owner_approved=owner_approved,
        policy=policy,
    )
    crm_record = prepare_twenty_record(
        enriched,
        owner_approved=owner_approved,
        private_readback_sha256=private_readback_sha256,
        policy=policy,
    )

    return {
        "mode": "synthetic_offline_only",
        "network_requests": 0,
        "provider_calls": 0,
        "openprospector": {
            "record": enriched,
            "fixture_attempts": attempts,
        },
        "crawl4ai": {
            "request": crawl_request,
            "dispatched": False,
        },
        "activepieces": {
            "event": workflow_event,
            "dispatched": False,
        },
        "twenty": {
            "record": crm_record,
            "written": False,
        },
    }