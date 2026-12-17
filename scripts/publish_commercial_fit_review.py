"""Publish one evidence-bound review packet using GitHub Actions OIDC."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from commercial_fit_review import score_fingerprint

STAGING_ENDPOINT = "https://webactueel-commercial-review-staging.andrew-baeten.workers.dev/api/review-packets"
OIDC_AUDIENCE = "webactueel-commercial-review-staging"
EXPECTED_REPOSITORY = "Yolol100/Leadscanner"
EXPECTED_REF = "refs/heads/feature/commercial-fit-evidence-offline"
EXPECTED_WORKFLOW_REF = "Yolol100/Leadscanner/.github/workflows/commercial-review-staging.yml@refs/heads/feature/commercial-fit-evidence-offline"
MAX_BODY_BYTES = 65536


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _staging_open(request, timeout):
    return build_opener(_NoRedirect).open(request, timeout=timeout)


def fetch_github_oidc_token(*, request_url, request_token, opener=_staging_open):
    if not isinstance(request_url, str) or not isinstance(request_token, str) or not request_token:
        raise ValueError("github_oidc_environment_missing")
    parts = urlsplit(request_url)
    if parts.scheme != "https" or parts.hostname != "pipelines.actions.githubusercontent.com" or parts.username or parts.password:
        raise ValueError("github_oidc_endpoint_invalid")
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key != "audience"]
    query.append(("audience", OIDC_AUDIENCE))
    url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
    request = Request(url, headers={"authorization": "Bearer " + request_token, "accept": "application/json"}, method="GET")
    try:
        with opener(request, timeout=10) as response:
            if response.status != 200 or getattr(response, "geturl", lambda: url)() != url:
                raise RuntimeError("github_oidc_token_unavailable")
            data = json.loads(response.read(16384))
    except HTTPError:
        raise RuntimeError("github_oidc_token_http_error") from None
    except URLError:
        raise RuntimeError("github_oidc_token_unavailable") from None
    token = data.get("value") if isinstance(data, dict) else None
    if not isinstance(token, str) or len(token) < 100 or len(token) > 8192:
        raise RuntimeError("github_oidc_token_response_invalid")
    return token


def build_request(packet, *, oidc_token, run_id, run_attempt):
    if not isinstance(oidc_token, str) or len(oidc_token) < 100 or len(oidc_token) > 8192:
        raise ValueError("github_oidc_token_invalid")
    if not isinstance(run_id, str) or not run_id.isdigit() or not 6 <= len(run_id) <= 20:
        raise ValueError("github_run_id_invalid")
    if not isinstance(run_attempt, str) or not run_attempt.isdigit() or not 1 <= len(run_attempt) <= 3:
        raise ValueError("github_run_attempt_invalid")
    if not isinstance(packet, dict) or packet.get("review_status") != "REVIEW_REQUIRED":
        raise ValueError("review_packet_invalid")
    calculated = score_fingerprint(
        {"status": "SCORED", "services": packet.get("services")},
        evidence_items=packet.get("evidence_items"),
        business=packet.get("business"),
    )
    if calculated != packet.get("score_fingerprint"):
        raise ValueError("review_packet_fingerprint_invalid")
    request_id = "gha-" + run_id + "-" + run_attempt
    body = json.dumps({"request_id": request_id, "packet": packet},
        sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_BODY_BYTES:
        raise ValueError("review_packet_too_large")
    return body, request_id, {
        "content-type": "application/json",
        "cache-control": "no-store",
        "authorization": "Bearer " + oidc_token,
    }


def publish_staging_packet(packet, *, oidc_token, run_id, run_attempt, opener=_staging_open):
    body, request_id, headers = build_request(
        packet, oidc_token=oidc_token, run_id=run_id, run_attempt=run_attempt
    )
    request = Request(STAGING_ENDPOINT, data=body, headers=headers, method="POST")
    try:
        with opener(request, timeout=10) as response:
            if getattr(response, "geturl", lambda: STAGING_ENDPOINT)() != STAGING_ENDPOINT:
                raise RuntimeError("review_ingest_redirect_blocked")
            if response.status != 202:
                raise RuntimeError("review_ingest_rejected")
            result = json.loads(response.read(8192))
    except HTTPError as error:
        raise RuntimeError("review_ingest_http_" + str(error.code)) from None
    except URLError:
        raise RuntimeError("review_ingest_unavailable") from None
    if result.get("accepted") is not True or result.get("review_status") != "REVIEW_REQUIRED":
        raise RuntimeError("review_ingest_response_invalid")
    return {"accepted": True, "request_id": request_id, "status": "REVIEW_REQUIRED"}


def main():
    parser = argparse.ArgumentParser(description="Send one evidence-bound packet to the staging review queue.")
    parser.add_argument("--packet", required=True, help="Path to the JSON review packet produced by Leadscanner.")
    parser.add_argument("--confirm-staging", action="store_true", help="Required explicit staging-only guard.")
    args = parser.parse_args()
    if not args.confirm_staging:
        parser.error("--confirm-staging is required; this tool only targets the staging review service.")
    if (os.environ.get("GITHUB_REPOSITORY") != EXPECTED_REPOSITORY or
            os.environ.get("GITHUB_REF") != EXPECTED_REF or
            os.environ.get("GITHUB_WORKFLOW_REF") != EXPECTED_WORKFLOW_REF or
            os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch"):
        parser.error("This publisher only runs from the pinned manual Leadscanner workflow.")
    try:
        token = fetch_github_oidc_token(
            request_url=os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"),
            request_token=os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN"),
        )
        packet = json.loads(Path(args.packet).read_text(encoding="utf-8"))
        result = publish_staging_packet(packet, oidc_token=token,
            run_id=os.environ.get("GITHUB_RUN_ID", ""),
            run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT", ""))
    except (OSError, ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
