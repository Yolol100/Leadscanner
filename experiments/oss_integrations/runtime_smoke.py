#!/usr/bin/env python3
"""One-shot runtime bridge: Crawl4AI -> OpenProspector, synthetic data only.

This script is intentionally narrow:
- both service base URLs must be loopback HTTP endpoints;
- the only crawl target is https://example.com/;
- OpenProspector must report zero configured providers;
- the only write is one synthetic .invalid record in its disposable local DB.
"""
from __future__ import annotations

import json
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

CRAWL_TARGET = "https://example.com/"
FIXTURE_NAME = "Leadscanner Runtime Fixture"
FIXTURE_DOMAIN = "fixture.invalid"
MAX_EVIDENCE_CHARS = 500


def local_base(name: str) -> str:
    raw = os.environ.get(name, "").strip()
    parsed = urlparse(raw)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError(f"{name}_must_be_loopback_http")
    return raw.rstrip("/")


def request_json(method: str, url: str, *, payload=None, headers=None, timeout=30):
    request_headers = {"Accept": "application/json"}
    if headers:
        request_headers.update(headers)
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    request = Request(url, data=body, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return response.status, json.loads(raw.decode("utf-8") or "{}")
    except HTTPError as exc:
        detail = exc.read(2048).decode("utf-8", errors="replace")
        raise RuntimeError(f"http_{exc.code}:{url}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"request_failed:{url}:{exc.reason}") from exc


def wait_for(url: str, *, headers=None, timeout_seconds=120):
    deadline = time.monotonic() + timeout_seconds
    last_error = "not_ready"
    while time.monotonic() < deadline:
        try:
            status, body = request_json("GET", url, headers=headers, timeout=5)
            if 200 <= status < 300:
                return body
            last_error = f"http_{status}"
        except Exception as exc:
            last_error = str(exc)
        time.sleep(2)
    raise RuntimeError(f"service_not_ready:{url}:{last_error}")


def main() -> int:
    crawl_base = local_base("CRAWL4AI_API_URL")
    prospect_base = local_base("OPENPROSPECTOR_API_URL")
    token = os.environ.get("CRAWL4AI_API_TOKEN", "").strip()
    if len(token) < 32:
        raise RuntimeError("crawl4ai_test_token_missing")

    wait_for(f"{crawl_base}/health")
    providers = wait_for(f"{prospect_base}/api/providers")
    provider_rows = providers.get("providers", [])
    configured = [p.get("id", "unknown") for p in provider_rows if p.get("configured")]
    if configured:
        raise RuntimeError("provider_keys_must_be_absent")

    crawl_status, crawl = request_json(
        "POST",
        f"{crawl_base}/crawl",
        payload={"urls": [CRAWL_TARGET], "crawler_config": {"cache_mode": "bypass"}},
        headers={"Authorization": f"Bearer {token}"},
        timeout=120,
    )
    if crawl_status != 200 or crawl.get("success") is False:
        raise RuntimeError("crawl4ai_crawl_failed")
    results = crawl.get("results") or []
    if isinstance(results, dict):
        results = [results]
    if not results:
        raise RuntimeError("crawl4ai_returned_no_results")
    page = next((item for item in results if item.get("success", True)), None)
    if page is None:
        raise RuntimeError("crawl4ai_page_failed")
    extracted = "\n".join(
        str(page.get(key) or "")
        for key in ("markdown", "cleaned_html", "html", "text")
    )
    if "Example Domain" not in extracted:
        raise RuntimeError("crawl4ai_fixture_content_not_found")

    evidence = extracted[:MAX_EVIDENCE_CHARS]
    imported_status, imported = request_json(
        "POST",
        f"{prospect_base}/api/leads",
        payload={
            "leads": [
                {
                    "full_name": FIXTURE_NAME,
                    "title": "Synthetic runtime test",
                    "company": "Open-source Lab Fixture",
                    "domain": FIXTURE_DOMAIN,
                    "source": "leadscanner-runtime-lab",
                    "source_url": CRAWL_TARGET,
                    "evidence": evidence,
                }
            ]
        },
        timeout=30,
    )
    if imported_status != 201 or imported.get("imported") != 1:
        raise RuntimeError("openprospector_fixture_import_failed")

    query = urlencode({"search": FIXTURE_NAME, "limit": "10"})
    readback = wait_for(f"{prospect_base}/api/leads?{query}")
    leads = readback.get("leads", [])
    match = next(
        (
            lead for lead in leads
            if lead.get("full_name") == FIXTURE_NAME
            and lead.get("domain") == FIXTURE_DOMAIN
            and lead.get("source") == "leadscanner-runtime-lab"
        ),
        None,
    )
    if match is None:
        raise RuntimeError("openprospector_readback_mismatch")

    print(json.dumps({
        "crawl4ai": "passed",
        "crawl_target": CRAWL_TARGET,
        "extracted_characters": len(extracted),
        "openprospector_import": "passed",
        "imported_synthetic_records": imported["imported"],
        "readback": "passed",
        "configured_provider_count": len(configured),
        "persistent_lead_data_used": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"RUNTIME_SMOKE_FAILED: {exc}", file=sys.stderr)
        raise SystemExit(1)
