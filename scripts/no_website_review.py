"""Local read-only follow-up for existing private NoWebsiteHints.

Searches are performed separately by an authorized reviewer (e.g. ChatGPT).
This module never calls a search provider, visits websites, writes a register,
or converts search evidence into Approved leads or confirmed absence.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import json
import os
import re
import sys
from urllib.parse import urlsplit, urlencode

from dedupe_preflight import match_candidate, normalize_company, domains_match
from lead_audit_handoff import verify_private_batch, RUN_ID
from no_website_priority import HEADERS, STATUS, SOURCE, MAX_HINTS

KINDS = frozenset({"official_site", "social", "platform", "directory", "other"})
THIRD_PARTY = frozenset({
    "facebook.com", "instagram.com", "linkedin.com", "tiktok.com", "x.com",
    "twitter.com", "youtube.com", "youtu.be", "google.com", "google.nl",
    "goo.gl", "business.site", "thuisbezorgd.nl", "ubereats.com",
    "deliveroo.com", "booking.com", "airbnb.com", "airbnb.nl", "tripadvisor.com",
    "tripadvisor.nl", "thefork.nl", "thefork.com", "treatwell.nl",
    "fresha.com", "telefoonboek.nl", "oozo.nl", "openingstijden.nl",
    "cylex.nl", "detelefoongids.nl", "kvk.nl", "linktr.ee",
})
MAX_AGE = timedelta(hours=24)
MAX_SNAPSHOT_AGE = 900  # refresh a local review session before presenting more queries


@dataclass(frozen=True)
class ReviewTask:
    row: int
    run_id: str
    place_id: str
    company: str
    locality: str
    branch: str

    @property
    def reference(self):
        parts = [self.run_id, self.place_id, self.company, self.locality, self.branch]
        return hashlib.sha256(json.dumps(parts, ensure_ascii=True).encode()).hexdigest()

    def identity(self):
        return {"name_hint": self.company, "lead_id": self.place_id}

    def queries(self):
        # Plain search text, not a prompt or executable input. Quotation marks
        # inside source names cannot alter the quoted name/locality query.
        name = self.company.replace('"', " ")
        locality = self.locality.replace('"', " ")
        branch = self.branch.replace('"', " ")
        return (f'"{name}" "{locality}" website', f'"{name}" "{locality}" "{branch}"')

    def private_handoff(self):
        return {
            "reference": self.reference, "source_row": self.row,
            "queries": [{"id": i, "text": q,
                         "manual_search_url": "https://www.google.com/search?" + urlencode({"q": q})}
                        for i, q in enumerate(self.queries(), 1)],
            "status": "NOT_RUN",
        }


def _valid_text(value, max_length):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= max_length
            and all(ord(c) >= 32 and ord(c) != 127 for c in value))


def _stamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("review_date_invalid")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("review_date_timezone_required")
    return dt.astimezone(timezone.utc)


def prepare_review(rows, registry, run_id):
    """Bounded handoff; full current suppression must be loaded by caller."""
    if not RUN_ID.fullmatch(str(run_id)) or not isinstance(registry, list) or len(registry) < 2:
        raise ValueError("review_preflight_invalid")
    if not isinstance(rows, list) or not rows or rows[0] != list(HEADERS) or len(rows) > 10000:
        raise ValueError("review_hint_schema_invalid")
    selected, ids, names = [], set(), set()
    skipped = 0
    for index, row in enumerate(rows[1:], 2):
        if not isinstance(row, list) or len(row) != len(HEADERS):
            raise ValueError("review_hint_row_invalid")
        rid, place, name, locality, branch, source, status, recorded = row
        if not RUN_ID.fullmatch(str(rid)) or not _valid_text(place, 128):
            raise ValueError("review_hint_identity_invalid")
        if place in ids:
            raise ValueError("review_hint_duplicate_id")
        ids.add(place)
        if str(rid) != str(run_id):
            continue
        if (source != SOURCE or status != STATUS or
                not _valid_text(name, 160) or not _valid_text(locality, 100) or
                not _valid_text(branch, 100) or not normalize_company(name)):
            raise ValueError("review_hint_unverified_schema")
        _stamp(recorded)
        key = (normalize_company(name), locality.casefold())
        if key in names:
            raise ValueError("review_hint_duplicate_business")
        names.add(key)
        task = ReviewTask(index, str(rid), place, name, locality, branch)
        if match_candidate(task.identity(), registry):
            skipped += 1
        else:
            selected.append(task)
    count = len(selected) + skipped
    if not 0 < count <= MAX_HINTS:
        raise ValueError("review_hint_count_invalid")
    return selected, {"hints": count, "suppressed": skipped, "ready": len(selected)}


def _host(url):
    # URL is evidence only, never fetched. Reject malformed/local/IP URLs and
    # credentials so a receipt cannot masquerade as a public company website.
    if not _valid_text(url, 2048) or any(c.isspace() for c in url):
        raise ValueError("review_url_invalid")
    p = urlsplit(url)
    host = (p.hostname or "").rstrip(".").lower()
    if (p.scheme not in {"http", "https"} or p.username is not None or
            p.password is not None or p.port not in {None, 80, 443} or
            "." not in host or "\\" in url or
            host.endswith((".local", ".internal", ".localhost")) or
            any(not part or part.startswith("-") or part.endswith("-")
                for part in host.split("."))):
        raise ValueError("review_url_invalid")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("review_url_ip_not_allowed")
    if not re.fullmatch(r"[a-z0-9.-]+", host.encode("idna").decode("ascii")):
        raise ValueError("review_url_invalid")
    return host


def _result(status, classification, kinds=()):
    return {"website_status": status, "classification": classification,
            "observed_kinds": sorted(set(kinds)), "review_required": True,
            "evidence_mode": "REVIEWER_SUPPLIED", "lead_approved": False,
            "confirmed_absence": False, "sales_opportunity": "NIET_BEWEZEN"}


def classify_review(task, receipt, registry, *, now=None):
    """Interpret reviewer observations, not independently authenticated facts."""
    if not isinstance(registry, list) or len(registry) < 2:
        raise ValueError("review_preflight_invalid")
    if match_candidate(task.identity(), registry):
        return _result("NOT_RUN", "SUPPRESSED")
    if receipt is None:
        return _result("NOT_RUN", "NOT_REVIEWED")
    if (not isinstance(receipt, dict) or set(receipt) !=
            {"reference", "checked_at", "completed_queries", "observations"} or
            receipt["reference"] != task.reference):
        raise ValueError("review_receipt_mismatch")
    stamp = _stamp(receipt["checked_at"])
    now = now or datetime.now(timezone.utc)
    if stamp > now or now - stamp > MAX_AGE:
        raise ValueError("review_receipt_stale")
    queries = receipt["completed_queries"]
    if (not isinstance(queries, list) or any(type(q) is not int or q not in {1, 2} for q in queries)
            or len(queries) != len(set(queries))):
        raise ValueError("review_query_scope_invalid")
    observations = receipt["observations"]
    if not isinstance(observations, list) or len(observations) > 12:
        raise ValueError("review_observations_invalid")
    seen, domains, kinds = set(), set(), set()
    uncertain = False
    for item in observations:
        if (not isinstance(item, dict) or set(item) !=
                {"kind", "url", "source_authorized", "page_checked", "exact_match"} or
                not isinstance(item["kind"], str) or item["kind"] not in KINDS or
                any(type(item[k]) is not bool for k in
                    ("source_authorized", "page_checked", "exact_match"))):
            raise ValueError("review_observation_invalid")
        host = _host(item["url"])
        if item["url"] in seen:
            raise ValueError("review_duplicate_observation")
        seen.add(item["url"])
        if not all(item[k] for k in ("source_authorized", "page_checked", "exact_match")):
            # An ambiguous candidate or unvisited snippet is not a negative result.
            uncertain = True
            continue
        kind = item["kind"]
        if kind == "official_site":
            if any(host == h or host.endswith("." + h) for h in THIRD_PARTY):
                uncertain = True
                continue
            if match_candidate({**task.identity(), "website_hint": item["url"]}, registry):
                return _result("NOT_RUN", "SUPPRESSED")
            domains.add(host)
        kinds.add(kind)
    if domains:
        if any(not domains_match(a, b) for a in domains for b in domains):
            return _result("UNKNOWN", "CONFLICTING_OFFICIAL_SITES", kinds)
        return _result("FOUND", "OFFICIAL_SITE_REVIEWED", kinds)
    if uncertain or set(queries) != {1, 2} or not kinds or "other" in kinds:
        return _result("UNKNOWN", "UNRESOLVED", kinds)
    if kinds & {"social", "platform"}:
        return _result("NOT_FOUND", "THIRD_PARTY_ONLY", kinds)
    if kinds == {"directory"}:
        return _result("NOT_FOUND", "DIRECTORY_ONLY", kinds)
    return _result("UNKNOWN", "UNRESOLVED", kinds)


def load_private_review(run_id, goal, *, session=None):
    """Existing private proof and fresh suppression; only read-only Sheets GETs."""
    from approved_handoff import _read_history, COLS, STATUS as APPROVED_STATUS
    from fast_website_evidence import _read as read_evidence
    from no_website_priority import _read
    from private_candidate_handoff import SHEET_ID
    from registry_readonly import authorized_session, load_discovery_suppressions

    conn = session if session is not None else authorized_session()
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    history = _read_history(conn, base)
    evidence = read_evidence(conn, "WebsiteEvidence!A1:N2200")
    if verify_private_batch(history, evidence, str(run_id), goal) != goal:
        raise RuntimeError("review_verified_batch_missing")
    approved = _read(conn, base, "Approved!A1:I101")
    if not approved or approved[0] != list(COLS):
        raise RuntimeError("review_approved_headers_invalid")
    # All currently visible approvals must have their permanent historical
    # match, including later cohorts. Historical review is not re-approval.
    known = {tuple(row[:5]) for row in history[1:] if len(row) == 8}
    current = set()
    for row in approved[1:]:
        if (not isinstance(row, list) or len(row) != len(COLS) or
                row[-1] != APPROVED_STATUS or tuple(row[:5]) not in known or
                tuple(row[1:4]) in current):
            raise RuntimeError("review_approved_history_mismatch")
        current.add(tuple(row[1:4]))
    registry = load_discovery_suppressions(session=conn)
    rows = _read(conn, base, "NoWebsiteHints!A1:H10000")
    tasks, summary = prepare_review(rows, registry, run_id)
    return tasks, registry, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--goal", type=int, required=True)
    parser.add_argument("--private-review", action="store_true",
                        help="interactive private terminal only; no persisted evidence")
    args = parser.parse_args(argv)
    # Never put a review queue or search evidence in GitHub Actions/CI logs.
    if (os.getenv("CI") or os.getenv("GITHUB_ACTIONS") or
            (args.private_review and not (sys.stdin.isatty() and sys.stdout.isatty()))):
        print("NO_WEBSITE_REVIEW=BLOCKED environment")
        return 1
    try:
        from time import monotonic
        tasks, registry, summary = load_private_review(args.run_id, args.goal)
        started = monotonic()
        if not args.private_review:
            print(json.dumps({"status": "REVIEW_READY", **summary,
                              "searches": 0, "sheet_writes": 0, "paid_calls": 0}))
            return 0
        print("Private local review. Do not redirect, record or publish this terminal.")
        print("Use authorized public search only. Check exact identity and actual pages.")
        print("Paste one JSON receipt per candidate, blank to skip; Ctrl-C to stop.")
        counts = Counter()
        for task in tasks:
            if monotonic() - started >= MAX_SNAPSHOT_AGE:
                print("NO_WEBSITE_REVIEW=STOPPED refresh_required")
                break
            print(json.dumps(task.private_handoff(), ensure_ascii=False))
            raw = input("Receipt JSON: ").strip()
            if len(raw) > 32768:
                raise ValueError("review_receipt_oversized")
            if monotonic() - started >= MAX_SNAPSHOT_AGE:
                print("NO_WEBSITE_REVIEW=STOPPED refresh_required")
                break
            result = classify_review(task, json.loads(raw) if raw else None, registry)
            counts[result["classification"]] += 1
            print(json.dumps(result))
        print(json.dumps({"reviewed": sum(counts.values()), "classifications": counts,
                          "sheet_writes": 0, "paid_calls": 0}))
        return 0
    except (Exception, KeyboardInterrupt):
        print("NO_WEBSITE_REVIEW=BLOCKED details_suppressed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
