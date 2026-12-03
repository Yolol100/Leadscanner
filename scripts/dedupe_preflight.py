#!/usr/bin/env python3
"""Fast fail-closed dedupe gate for cold-lead candidates.

The registry is historical suppression state only. It must never be used as
prospect research or as a source for new outreach claims.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

TRUE_VALUES = {"1", "true", "yes", "y", "ja"}
REQUIRED_REGISTRY_HEADERS = {
    "company",
    "website",
    "domain",
    "emails",
    "status",
    "lead_ids",
    "exclude_from_new_leads",
}

COMPANY_FIELDS = ("company", "name", "name_hint")
DOMAIN_FIELDS = (
    "domain",
    "official_domain",
    "official_domain_hint",
    "website",
    "website_hint",
    "official_url",
)
EMAIL_FIELDS = ("email", "emails")
LEAD_ID_FIELDS = ("lead_id", "lead_ids")


def _text(value: object) -> str:
    return str(value or "").strip()


def normalize_company(value: object) -> str:
    text = unicodedata.normalize("NFKD", _text(value)).casefold()
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", text)


def normalize_email(value: object) -> str:
    email = _text(value).casefold().strip(" <>\"'.,;:")
    return email if email.count("@") == 1 else ""


def normalize_domain(value: object) -> str:
    raw = _text(value).casefold()
    if not raw:
        return ""
    candidate = raw if "://" in raw else f"//{raw}"
    # Malformed untrusted hosts must return no identity, not crash a batch.
    try:
        parsed = urlparse(candidate)
        host = (parsed.hostname or "").rstrip(".")
    except ValueError:
        return ""
    if host.startswith("www."):
        host = host[4:]
    return host


def domains_match(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return left == right or left.endswith("." + right) or right.endswith("." + left)


class DomainOverlapIndex:
    """Index the existing exact/parent/subdomain relation for validation only.

    Sibling hosts remain distinct. No public suffix heuristics, URL rewriting,
    additional normalization or changes to first-match/HMAC discovery logic.
    """
    def __init__(self):
        self._exact = set()
        self._ancestors = set()

    @staticmethod
    def _suffixes(domain):
        yield domain
        for i, character in enumerate(domain):
            if character == "." and i + 1 < len(domain):
                yield domain[i + 1:]

    def matches(self, domain):
        return bool(domain) and (
            domain in self._ancestors or
            any(suffix in self._exact for suffix in self._suffixes(domain)))

    def add(self, domain):
        if domain:
            self._exact.add(domain)
            self._ancestors.update(self._suffixes(domain))

    def update(self, domains):
        for domain in domains:
            self.add(domain)


def split_values(value: object) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        raw = [str(item) for item in value]
    else:
        raw = re.split(r"[;,\n]+", _text(value))
    return [item.strip() for item in raw if item and item.strip()]


def first_value(candidate: dict, fields: Iterable[str]) -> str:
    for field in fields:
        value = _text(candidate.get(field))
        if value:
            return value
    return ""


def candidate_identity(candidate: dict) -> dict:
    company = normalize_company(first_value(candidate, COMPANY_FIELDS))

    domains: set[str] = set()
    for field in DOMAIN_FIELDS:
        for value in split_values(candidate.get(field)):
            domain = normalize_domain(value)
            if domain:
                domains.add(domain)

    emails: set[str] = set()
    for field in EMAIL_FIELDS:
        for value in split_values(candidate.get(field)):
            email = normalize_email(value)
            if email:
                emails.add(email)

    lead_ids: set[str] = set()
    for field in LEAD_ID_FIELDS:
        for value in split_values(candidate.get(field)):
            lead_id = _text(value).casefold()
            if lead_id:
                lead_ids.add(lead_id)

    return {
        "company": company,
        "domains": domains,
        "emails": emails,
        "lead_ids": lead_ids,
    }


def _parse_registry(fieldnames: object, records) -> list[dict]:
    """Validate historical suppression independently of the transport."""
    if not isinstance(fieldnames, (list, tuple)):
        raise ValueError("registry_headers_missing")
    names = [str(header) for header in fieldnames]
    if len(names) != len(set(names)):
        raise ValueError("registry_duplicate_headers")
    missing = REQUIRED_REGISTRY_HEADERS - set(names)
    if missing:
        raise ValueError("registry_missing_headers:" + ",".join(sorted(missing)))

    rows = []
    for row_number, row in enumerate(records, start=2):
        if not isinstance(row, dict):
            raise ValueError("registry_invalid_row")
        # Explicit prior contact states are permanent suppressions even if a
        # stale exclusion flag was accidentally cleared.
        status = _text(row.get("status")).casefold().replace("-", "_").replace(" ", "_")
        historical_contact = status in {
            "concept", "draft", "review_draft", "sent", "replied", "reply",
            "bounce", "bounced", "opt_out", "optout", "unsubscribed",
            "suppressed", "do_not_contact",
        }
        if not historical_contact and _text(row.get("exclude_from_new_leads")).casefold() not in TRUE_VALUES:
            continue
        identity = candidate_identity({
            "company": row.get("company"),
            "website": row.get("website"),
            "domain": row.get("domain"),
            "emails": row.get("emails"),
            "lead_ids": row.get("lead_ids"),
        })
        if not any((identity["company"], identity["domains"], identity["emails"], identity["lead_ids"])):
            raise ValueError(f"registry_row_without_identity:{row_number}")
        rows.append({
            "identity": identity,
            "status": _text(row.get("status")),
            "row_number": row_number,
        })
    if not rows:
        raise ValueError("registry_has_no_active_exclusions")
    return rows


def load_registry(path: Path) -> list[dict]:
    """Local CSV input only for controlled tests and offline inspection."""
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return _parse_registry(reader.fieldnames, reader)


def load_registry_values(values: list[list[object]]) -> list[dict]:
    """Load authorized Sheets values in memory; never export the live registry."""
    if not isinstance(values, list) or not 1 < len(values) <= 100_001:
        raise ValueError("registry_values_empty_or_oversized")
    headers = values[0]
    if not isinstance(headers, list) or not all(isinstance(k, str) for k in headers):
        raise ValueError("registry_headers_invalid")
    if len(headers) > 30:
        raise ValueError("registry_headers_exceed_bound")
    records = []
    for raw in values[1:]:
        if not isinstance(raw, list) or len(raw) > len(headers):
            raise ValueError("registry_row_width_invalid")
        if not any(str(value).strip() for value in raw):
            continue
        records.append(dict(zip(headers, (str(value) if value is not None else "" for value in raw))))
    return _parse_registry(headers, records)

def match_candidate(candidate: dict, registry_rows: list[dict]) -> dict | None:
    identity = candidate_identity(candidate)
    if not any((identity["company"], identity["domains"], identity["emails"], identity["lead_ids"])):
        raise ValueError("candidate_without_identity")

    for row in registry_rows:
        stored = row["identity"]
        matched_by: list[str] = []

        if "hmac_key" in row:
            from historical_suppression import email_or_domain_is_suppressed
            matched_by.extend(email_or_domain_is_suppressed(identity, row))
        if "v2_key" in row:
            from historical_v2 import match as match_historical_v2
            matched_by.extend(match_historical_v2(identity, row))
        if identity["lead_ids"] & stored["lead_ids"]:
            matched_by.append("lead_id")
        if identity["emails"] & stored["emails"]:
            matched_by.append("email")
        if any(domains_match(a, b) for a in identity["domains"] for b in stored["domains"]):
            matched_by.append("domain")
        if identity["company"] and identity["company"] == stored["company"]:
            matched_by.append("company")

        if matched_by:
            return {
                "matched_by": matched_by,
                "registry_row": row["row_number"],
                "registry_status": row["status"],
            }
    return None


def run(registry_csv: Path, candidates_json: Path, output: Path) -> dict:
    registry_rows = load_registry(registry_csv)
    candidates = json.loads(candidates_json.read_text(encoding="utf-8"))
    if not isinstance(candidates, list):
        raise ValueError("candidates_json_must_be_array")
    if len(candidates) > 5000:
        raise ValueError("candidate_limit_exceeded")

    kept: list[dict] = []
    excluded: list[dict] = []
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            raise ValueError(f"candidate_must_be_object:{index}")
        match = match_candidate(candidate, registry_rows)
        if match:
            excluded.append({"candidate": candidate, "dedupe_match": match})
        else:
            kept.append(candidate)

    result = {
        "status": "green",
        "registry_exclusion_count": len(registry_rows),
        "input_count": len(candidates),
        "excluded_count": len(excluded),
        "kept_count": len(kept),
        "excluded": excluded,
        "kept": kept,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry-csv", type=Path, required=True)
    parser.add_argument("--candidates-json", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    result = run(args.registry_csv, args.candidates_json, args.output)
    print(
        "DEDUPE_PREFLIGHT=green "
        f"registry={result['registry_exclusion_count']} "
        f"input={result['input_count']} excluded={result['excluded_count']} kept={result['kept_count']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
