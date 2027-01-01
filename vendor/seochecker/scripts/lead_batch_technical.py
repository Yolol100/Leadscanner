"""Private technical SEO facts for a completed, owner-requested lead batch.

No Ahrefs, pricing, outreach, client lists in GitHub, or sales conclusions.
Called only after Leadscanner verified its complete immutable run cohort.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
import re
from urllib.parse import quote, urlsplit
from urllib.robotparser import RobotFileParser

TAB = "OpportunityAudits"
CHECKER = "seo-technical-v1"
HEADERS = ("run_id", "record_key", "source_sha256", "checker", "checked_at",
           "status", "findings_json")
BOT = "WebactueelSEOChecker"
MAX_GOAL = 1000
MAX_WORKERS = 4
ALLOWED_STATUS = frozenset({"BEVESTIGD", "NIET_VERIFIEERBAAR", "NOT_RUN"})


def select_verified(history, evidence, run_id, goal):
    """Join by privately verified identity; no raw lead data in public output."""
    from lead_audit_handoff import _digest, verify_private_batch
    if verify_private_batch(history, evidence, run_id, goal) != goal:
        raise RuntimeError("source_batch_incomplete")
    official = {r[0]: r for r in evidence[1:] if r[1] == "Approved"}
    records = []
    for row in history[1:]:
        if row[0] != run_id:
            continue
        company, website, email = row[1:4]
        key = "Approved:" + _digest([company, website, email])[:24]
        proof = official[key]
        records.append({"record_key": key, "source_sha256": proof[3],
                        "url": website})
    return sorted(records, key=lambda r: r["record_key"])


def technical_review(status, facts):
    if (status != "BEVESTIGD" or not isinstance(facts, dict) or
            type(facts.get("http_status")) is not int or facts["http_status"] != 200
            or facts.get("html_truncated") is not False or
            type(facts.get("title_present")) is not bool or
            type(facts.get("meta_description_present")) is not bool or
            not isinstance(facts.get("indexability_blockers"), list) or
            not isinstance(facts.get("technical_warnings"), list)):
        return ("NEEDS_EVIDENCE",)
    if any(not isinstance(v, str) for v in
           facts["indexability_blockers"] + facts["technical_warnings"]):
        return ("NEEDS_EVIDENCE",)
    actions = []
    if facts["indexability_blockers"]:
        actions.append("SEO_INDEXABILITY_REVIEW")
    if not facts["title_present"] or not facts["meta_description_present"]:
        actions.append("SEO_METADATA_REVIEW")
    if "canonical wijst niet naar de uiteindelijke pagina-URL" in facts["technical_warnings"]:
        actions.append("SEO_CANONICAL_REVIEW")
    # Missing structured data or static tracking is not by itself a problem.
    # A canonical may be intentional; review is not an instruction to change it.
    return tuple(actions) or ("NO_TECHNICAL_NEED_PROVEN",)


def inspect_site(url, *, fetch=None, analyze=None):
    """Bounded, robots-respecting, SSRF-pinned public HTML proof."""
    if fetch is None:
        from safe_http import fetch_text
        fetch = fetch_text
    if analyze is None:
        from seo_basic_check import analyze_html
        analyze = analyze_html
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return "NIET_VERIFIEERBAAR", {"reason": "invalid_origin"}
        if (parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.port not in (None, 80, 443)):
            return "NIET_VERIFIEERBAAR", {"reason": "invalid_origin"}
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        robots = fetch(robots_url, timeout=12, max_bytes=100_000,
                       headers={"User-Agent": BOT})
        # Align the private SEO gate with the existing UX www-alias policy.
        # RFC 9309 applies a redirected robots policy to the initial authority.
        # Never accept an unrelated host, credentialed URL or unusual port.
        final_robots = urlsplit(robots.url)
        if (final_robots.scheme not in {"http", "https"} or not final_robots.hostname
                or final_robots.username or final_robots.password
                or final_robots.port not in (None, 80, 443)
                or final_robots.hostname.removeprefix("www.") !=
                   parsed.hostname.removeprefix("www.")):
            return "NIET_VERIFIEERBAAR", {"reason": "robots_cross_origin"}
        if robots.status == 200:
            robot_parser = RobotFileParser()
            robot_parser.parse(str(robots.body).splitlines())
            if not robot_parser.can_fetch(BOT, url):
                return "NOT_RUN", {"reason": "robots_disallowed"}
        elif robots.status != 404:
            return "NIET_VERIFIEERBAAR", {"reason": "robots_unavailable"}
        page = fetch(url, timeout=16, max_bytes=2_000_000, allow_truncate=True,
                     headers={"User-Agent": BOT, "Accept": "text/html",
                              "Accept-Encoding": "identity"})
        final = urlsplit(page.url)
        if not (page.status == 200 and final.hostname and
                final.hostname.removeprefix("www.") == parsed.hostname.removeprefix("www.")
                and "text/html" in (page.headers.get("Content-Type", "").lower())):
            return "NIET_VERIFIEERBAAR", {"reason": "site_not_same_origin_html"}
        facts = analyze(page.body, page.url)
        # Reuse the same HTML; no requests to advertising or tracking endpoints.
        tracking = facts.get("advertising_tag_evidence") or {}
        if page.truncated:
            tracking = dict(tracking, scope="static_html_prefix")
            if tracking.get("status") == "NOT_OBSERVED":
                tracking["status"] = "UNKNOWN"
        blockers = list(facts.get("indexability_blockers") or [])
        xr = page.headers.get("X-Robots-Tag", "")
        if "noindex" in xr.lower():
            blockers.append("X-Robots-Tag bevat noindex")
        details = {
            "checked_url": page.url,
            "http_status": page.status,
            "title_present": bool(facts.get("title")),
            "meta_description_present": bool(facts.get("meta_descriptions")),
            "h1_count": int(facts.get("h1_count") or 0),
            "canonical_present": bool(facts.get("canonical")),
            "structured_data_types": list(facts.get("jsonld_types") or [])[:12],
            "indexability_blockers": blockers[:12],
            "technical_warnings": list(facts.get("warnings") or [])[:12],
            "html_truncated": bool(page.truncated),
            "rendered_ux": "NOT_RUN",
            "booking_conversion": "NOT_RUN",
            "advertising_tag_evidence": tracking or {"status": "NOT_RUN"},
            "google_map_link_hint": ("OBSERVED" if facts.get("google_map_link_seen") is True else
                                     "UNKNOWN" if page.truncated or facts.get("google_map_link_seen") is not False
                                     else "NOT_OBSERVED"),
            "localbusiness_schema_fields": list(facts.get("jsonld_localbusiness_fields_present") or [])[:8],
            "online_store_markup_hint": ("OBSERVED" if "OnlineStore" in (facts.get("jsonld_types") or []) else
                                         "UNKNOWN" if page.truncated else "NOT_OBSERVED"),
            "google_business_profile": "NOT_RUN",
            "chatgpt_business_profile": "NOT_RUN",
            "public_reviews": "NOT_RUN",
            "ahrefs_paid_api_units": 0,
            "sales_opportunity": "NIET_BEWEZEN",
        }
        details["review_actions"] = list(technical_review("BEVESTIGD", details))
        return "BEVESTIGD", details
    except Exception:
        # Never log customer URL, site HTML, DNS or credential exception text.
        return "NIET_VERIFIEERBAAR", {"reason": "public_probe_failed"}


def _get(conn, base, name):
    response = conn.get(base + "/values/" + quote(name, safe=""), timeout=35)
    if response.status_code != 200:
        raise RuntimeError("private_read_failed")
    return response.json().get("values") or []


def _tab_id(conn, base):
    response = conn.get(base + "?fields=sheets(properties(sheetId,title,gridProperties(rowCount,columnCount)))", timeout=20)
    if response.status_code != 200:
        raise RuntimeError("private_tab_metadata_failed")
    tabs = [t["properties"] for t in response.json().get("sheets", [])]
    found = [t for t in tabs if t["title"] == TAB]
    if len(found) != 1:
        raise RuntimeError("private_audit_tab_missing_or_duplicate")
    tab = found[0]
    grid = tab.get("gridProperties", {})
    rows = grid.get("rowCount")
    if (type(tab.get("sheetId")) is not int or type(rows) is not int or
            not 1 <= rows <= 10000 or grid.get("columnCount") != len(HEADERS)):
        raise RuntimeError("private_audit_grid_invalid")
    return tab["sheetId"], rows


def _cells(rows):
    return [{"values": [{"userEnteredValue": {"stringValue": str(x)}}
                        for x in row]} for row in rows]


def _index_audit_rows(rows):
    if not isinstance(rows, list):
        raise RuntimeError("private_audit_rows_invalid")
    indexed = {}
    for row in rows:
        if (not isinstance(row, (list, tuple)) or len(row) != len(HEADERS)
                or any(not isinstance(value, str) or not value for value in row)):
            raise RuntimeError("private_audit_row_invalid")
        key = (row[0], row[1], row[3])
        if key in indexed:
            raise RuntimeError("private_audit_duplicate")
        indexed[key] = list(row)
    return indexed


def store_private_evidence(conn, base, proposed):
    """Append-only exact readback on the existing authorized audit schema."""
    if not isinstance(proposed, list) or not proposed or len(proposed) > MAX_GOAL:
        raise ValueError("private_audit_rows_invalid")
    desired = _index_audit_rows(proposed)
    sid, capacity = _tab_id(conn, base)
    current = _get(conn, base, TAB + "!A1:G10000")
    if not current or current[0] != list(HEADERS):
        raise RuntimeError("private_audit_headers_invalid")
    existing = _index_audit_rows(current[1:])
    for key, row in desired.items():
        if key in existing and existing[key] != row:
            raise RuntimeError("private_audit_conflicting_replay")
    expected = dict(existing)
    expected.update(desired)
    if len(expected) + 1 > capacity:
        raise RuntimeError("private_audit_capacity_exceeded")
    to_append = [row for key, row in desired.items() if key not in existing]
    if to_append:
        response = conn.post(base + ":batchUpdate", json={"requests": [
            {"appendCells": {"sheetId": sid, "rows": _cells(to_append),
                             "fields": "userEnteredValue"}}]}, timeout=45)
        if response.status_code != 200:
            raise RuntimeError("private_audit_write_failed")
    got = _get(conn, base, TAB + "!A1:G10000")
    if not got or got[0] != list(HEADERS):
        raise RuntimeError("private_audit_readback_headers_invalid")
    if _index_audit_rows(got[1:]) != expected:
        raise RuntimeError("private_audit_readback_failed")
    return len(to_append)


def run(*, session=None, fetch=None, analyze=None):
    """Complete source gate; scan public sites; private-only result commit."""
    from approved_handoff import _read_history
    from fast_website_evidence import _read
    from leads_chat_command import requested_goal, validate
    from private_candidate_handoff import SHEET_ID, authorized_writer
    from pathlib import Path

    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text("utf-8"))
    goal = requested_goal(validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME")))
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if (goal is None or str(goal) != os.environ.get("EXPECTED_LEAD_GOAL") or
            not re.fullmatch(r"[0-9]{1,20}", run_id) or
            os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("private_owner_gate_invalid")
    conn = session or authorized_writer()
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    history = _read_history(conn, base)
    evidence = _read(conn, "WebsiteEvidence!A1:N2200")
    records = select_verified(history, evidence, run_id, goal)
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        results = list(pool.map(lambda item: inspect_site(item["url"], fetch=fetch, analyze=analyze), records))
    again = select_verified(_read_history(conn, base),
                            _read(conn, "WebsiteEvidence!A1:N2200"), run_id, goal)
    if records != again:
        raise RuntimeError("private_source_changed_during_probe")
    stamp = datetime.now(timezone.utc).isoformat()
    proposals = []
    for item, (status, details) in zip(records, results):
        if status not in ALLOWED_STATUS:
            raise RuntimeError("invalid_probe_status")
        proposals.append([run_id, item["record_key"], item["source_sha256"],
                          CHECKER, stamp, status,
                          json.dumps(details, ensure_ascii=True, sort_keys=True, separators=(",", ":"))])
    written = store_private_evidence(conn, base, proposals)
    return {"verified":len(records), "audited":len(proposals), "added":written,
            "unverified":sum(status!="BEVESTIGD" for status,_ in results),
            "ahrefs_units":0, "mail_writes":0}


def main():
    try:
        summary = run()
        # Never emit public names, domain lists or raw site error messages.
        print("PRIVATE_TECH_AUDIT=complete verified=" + str(summary["verified"]) +
              " inspected=" + str(summary["audited"]) +
              " added=" + str(summary["added"]) +
              " uncertain=" + str(summary["unverified"]) +
              " ahrefs_units=0")
        return 0
    except Exception:
        print("PRIVATE_TECH_AUDIT=blocked")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
