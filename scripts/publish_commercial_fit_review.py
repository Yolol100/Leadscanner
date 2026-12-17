"""Publish one completed commercial-fit review packet to staging only."""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from commercial_fit_review import score_fingerprint


STAGING_ENDPOINT = "https://webactueel-commercial-review-staging.andrew-baeten.workers.dev/api/review-packets"
MAX_BODY_BYTES = 65536


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _staging_open(request, timeout):
    return build_opener(_NoRedirect).open(request, timeout=timeout)


def build_signed_request(packet, *, secret, request_id, timestamp):
    if not isinstance(secret, str) or len(secret.encode("utf-8")) < 32:
        raise ValueError("review_ingest_secret_invalid")
    if not isinstance(request_id, str) or not 16 <= len(request_id) <= 128:
        raise ValueError("review_request_id_invalid")
    if type(timestamp) is not int or timestamp <= 0:
        raise ValueError("review_timestamp_invalid")
    if not isinstance(packet, dict) or packet.get("review_status") != "REVIEW_REQUIRED":
        raise ValueError("review_packet_invalid")
    calculated = score_fingerprint(
        {"status": "SCORED", "services": packet.get("services")},
        evidence_items=packet.get("evidence_items"),
        business=packet.get("business"),
    )
    if calculated != packet.get("score_fingerprint"):
        raise ValueError("review_packet_fingerprint_invalid")
    body = json.dumps(
        {"request_id": request_id, "packet": packet},
        sort_keys=True, ensure_ascii=True, separators=(",", ":")
    ).encode("utf-8")
    if len(body) > MAX_BODY_BYTES:
        raise ValueError("review_packet_too_large")
    message = str(timestamp).encode("ascii") + b"." + request_id.encode("ascii") + b"." + body
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).digest()
    signature = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return body, {
        "content-type": "application/json",
        "cache-control": "no-store",
        "x-webactueel-review-timestamp": str(timestamp),
        "x-webactueel-review-signature": signature,
    }


def publish_staging_packet(packet, *, secret, request_id=None, timestamp=None, opener=_staging_open):
    request_id = request_id or secrets.token_urlsafe(24)
    timestamp = int(time.time()) if timestamp is None else timestamp
    body, headers = build_signed_request(
        packet, secret=secret, request_id=request_id, timestamp=timestamp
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
    secret = os.environ.get("WEBACTUEEL_REVIEW_INGEST_SECRET")
    if not secret:
        parser.error("WEBACTUEEL_REVIEW_INGEST_SECRET is not configured.")
    try:
        packet = json.loads(Path(args.packet).read_text(encoding="utf-8"))
        result = publish_staging_packet(packet, secret=secret)
    except (OSError, ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
