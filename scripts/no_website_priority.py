"""Owner-only Overture website-not-listed hints; never count as verified leads.

A missing Overture website property is NOT proof that a business has no
website. Keep unverified hints private and give them research priority only.
Never publish contacts, guess emails, scrape Google Maps or send outreach.
"""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import re
from urllib.parse import quote

TAB = "NoWebsiteHints"
HEADERS = ("run_id", "overture_id", "company", "locality", "branch",
           "source", "status", "recorded_at")
STATUS = "WEBSITE_NOT_LISTED_UNVERIFIED"
SOURCE = "Overture Maps Places"
MAX_HINTS = 25
MAX_REGIONS = 4
MAX_HISTORY = 10000
RUN_ID = re.compile(r"[0-9]{1,20}\Z")


def select_no_website(rows, registry, existing_ids=(), *,
                      existing_names=(), limit=MAX_HINTS):
    """Source-only shortlist; full historical suppression required by caller."""
    from dedupe_preflight import match_candidate, normalize_company
    from target_scope import is_foreign_country_hint
    from verify_official_lead import category

    if not isinstance(rows, list) or not isinstance(registry, list):
        raise ValueError("no_site_source_invalid")
    if not isinstance(limit, int) or not 1 <= limit <= MAX_HINTS:
        raise ValueError("no_site_limit_invalid")
    seen_ids = set(existing_ids)
    seen_companies = set(existing_names)
    selected = []
    for row in rows[:5000]:
        if not isinstance(row, dict):
            continue
        if row.get("website_hint") not in (None, ""):
            continue
        if is_foreign_country_hint(row.get("country_hint")):
            continue
        name = str(row.get("name_hint") or "").strip()
        locality = str(row.get("locality_hint") or "").strip()
        place_id = str(row.get("overture_id") or "").strip()
        group = category(row)
        if (not name or not locality or not place_id or not group
                or len(name) > 160 or len(locality) > 100
                or len(place_id) > 128
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in name + locality + place_id)):
            continue
        identity = normalize_company(name)
        if not identity or match_candidate(
                {"name_hint": name, "lead_id": place_id}, registry):
            continue
        # Do not reuse a place from an earlier unverified shortlist or a
        # same-named business in the current shortlist.
        key = (identity, locality.casefold())
        if place_id in seen_ids or key in seen_companies:
            continue
        seen_ids.add(place_id)
        seen_companies.add(key)
        selected.append((place_id, name, locality, group[1]))
        if len(selected) >= limit:
            break
    return selected


def _read(conn, base, name):
    response = conn.get(base + "/values/" + quote(name, safe=""), timeout=25)
    if response.status_code != 200:
        raise RuntimeError("private_no_site_read_failed")
    data = response.json().get("values", [])
    if not isinstance(data, list):
        raise RuntimeError("private_no_site_read_invalid")
    return data


def _ensure_tab(conn, base):
    response = conn.get(base + "?fields=sheets(properties(sheetId,title))", timeout=20)
    if response.status_code != 200:
        raise RuntimeError("private_no_site_tab_unavailable")
    matches = [x.get("properties", {}).get("sheetId")
               for x in response.json().get("sheets", [])
               if x.get("properties", {}).get("title") == TAB]
    if len(matches) > 1:
        raise RuntimeError("private_no_site_duplicate_tab")
    if matches:
        return matches[0]
    created = conn.post(base + ":batchUpdate", json={"requests": [
        {"addSheet": {"properties": {"title": TAB, "gridProperties": {
            "rowCount": MAX_HISTORY, "columnCount": len(HEADERS),
            "frozenRowCount": 1}}}}
    ]}, timeout=30)
    if created.status_code != 200:
        raise RuntimeError("private_no_site_create_failed")
    result = created.json().get("replies") or []
    if len(result) != 1:
        raise RuntimeError("private_no_site_create_unverified")
    return result[0]["addSheet"]["properties"]["sheetId"]


def _row_cells(rows):
    return [{"values": [
        {"userEnteredValue": {"stringValue": value}}
        for value in row
    ]} for row in rows]


def store_hints(conn, base, run_id, hints):
    """Append-only private writes, no overwriting existing lead/history tabs."""
    if not RUN_ID.fullmatch(str(run_id)) or len(hints) > MAX_HINTS:
        raise ValueError("private_no_site_run_invalid")
    sid = _ensure_tab(conn, base)
    old = _read(conn, base, TAB + "!A1:H10000")
    if old and old[0] != list(HEADERS):
        raise RuntimeError("private_no_site_header_conflict")
    existing = {}
    for row in old[1:]:
        if len(row) != len(HEADERS):
            raise RuntimeError("private_no_site_history_invalid")
        key = (row[0], row[1])
        if key in existing:
            raise RuntimeError("private_no_site_duplicate_history")
        existing[key] = row
    seen_ids = {row[1] for row in old[1:]}
    stamp = datetime.now(timezone.utc).isoformat()
    proposed = []
    for place_id, name, locality, branch in hints:
        if not all((place_id, name, locality, branch)):
            raise ValueError("private_no_site_record_incomplete")
        if place_id in seen_ids:
            continue
        seen_ids.add(place_id)
        proposed.append([str(run_id), place_id, name, locality, branch,
                         SOURCE, STATUS, stamp])
    if len(old) + len(proposed) + (not old) > MAX_HISTORY:
        raise RuntimeError("private_no_site_capacity_exhausted")
    actions = []
    if not old:
        actions.append({"updateCells": {
            "range": {"sheetId": sid, "startRowIndex": 0,
                      "endRowIndex": 1, "startColumnIndex": 0,
                      "endColumnIndex": len(HEADERS)},
            "rows": _row_cells([list(HEADERS)]),
            "fields": "userEnteredValue"}})
    if proposed:
        actions.append({"appendCells": {
            "sheetId": sid, "rows": _row_cells(proposed),
            "fields": "userEnteredValue"}})
    if actions:
        result = conn.post(base + ":batchUpdate", json={"requests": actions},
                           timeout=35)
        if result.status_code != 200:
            raise RuntimeError("private_no_site_append_failed")
    again = _read(conn, base, TAB + "!A1:H10000")
    if not again or again[0] != list(HEADERS):
        raise RuntimeError("private_no_site_readback_invalid")
    actual = {(row[0], row[1]): row for row in again[1:]
              if len(row) == len(HEADERS)}
    if any(actual.get((row[0], row[1])) != row for row in proposed):
        raise RuntimeError("private_no_site_readback_mismatch")
    return len(proposed)


def run(*, session=None, discoverer=None, read_registry=None):
    """Read private sources, discover no-site hints, save only to private tab."""
    from approved_handoff import _read_history
    from fast_website_evidence import _read as evidence_read
    from lead_audit_handoff import verify_private_batch
    from leads_chat_command import NO_WEBSITE_MODE, requested_goal, validate
    from new_leads import NATIONAL_HUBS
    from overture_discovery import discover
    from private_candidate_handoff import SHEET_ID, authorized_writer
    from registry_readonly import load_discovery_suppressions

    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text("utf-8"))
    mode = validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME"))
    goal = requested_goal(mode)
    standalone = mode == NO_WEBSITE_MODE and os.environ.get("STANDALONE_NO_WEBSITE") == "true"
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if (not RUN_ID.fullmatch(run_id) or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"
            or (not standalone and (goal is None or str(goal) != os.environ.get("EXPECTED_LEAD_GOAL")))):
        raise RuntimeError("private_no_site_owner_gate_invalid")
    conn = session or authorized_writer()
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    def verified_batch_gate():
        if not standalone and verify_private_batch(
                _read_history(conn, base), evidence_read(conn, "WebsiteEvidence!A1:N2200"),
                run_id, goal) != goal:
            raise RuntimeError("private_no_site_verified_goal_missing")
    verified_batch_gate()
    registry = (read_registry or load_discovery_suppressions)()
    if not isinstance(registry, list) or len(registry) < 2:
        raise RuntimeError("private_no_site_suppression_unavailable")
    _ensure_tab(conn, base)
    current = _read(conn, base, TAB + "!A1:H10000")
    if current and current[0] != list(HEADERS):
        raise RuntimeError("private_no_site_headers_invalid")
    from dedupe_preflight import normalize_company, match_candidate
    existing_ids, existing_names = set(), set()
    for row in current[1:]:
        if len(row) != len(HEADERS) or row[1] in existing_ids:
            raise RuntimeError("private_no_site_history_invalid")
        existing_ids.add(row[1])
        existing_names.add((normalize_company(row[2]), row[3].casefold()))
    already = {row[1] for row in current[1:] if row[0] == run_id}
    if already:
        return {"hinted": len(already), "added": 0, "status": "already_recorded"}
    collect = []
    failures = 0
    start = int(run_id) % len(NATIONAL_HUBS)
    regions = NATIONAL_HUBS[start:] + NATIONAL_HUBS[:start]
    for region in regions[:MAX_REGIONS]:
        try:
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                result = (discoverer or discover)(
                    region=region, bbox=None, radius_km=25,
                    keywords=["vakbedrijven"], max_results=500,
                    require_website=False, probe_websites=False,
                    no_website_first=True)
        except Exception:
            failures += 1
            continue
        if not isinstance(result, dict) or not isinstance(result.get("candidates"), list):
            raise RuntimeError("private_no_site_discovery_invalid")
        candidates = select_no_website(result["candidates"], registry,
                                      existing_ids=existing_ids | {c[0] for c in collect},
                                      existing_names=existing_names | {(normalize_company(c[1]), c[2].casefold())
                                                      for c in collect},
                                      limit=MAX_HINTS - len(collect))
        collect.extend(candidates)
        if len(collect) == MAX_HINTS:
            break
    if failures == MAX_REGIONS:
        raise RuntimeError("private_no_site_sources_unavailable")
    # Recheck the batch before the only private write.
    verified_batch_gate()
    fresh = (read_registry or load_discovery_suppressions)()
    if not isinstance(fresh, list) or len(fresh) < 2:
        raise RuntimeError("private_no_site_suppression_unavailable")
    collect = [item for item in collect if not match_candidate(
        {"name_hint": item[1], "lead_id": item[0]}, fresh)]
    added = store_hints(conn, base, run_id, collect)
    return {"hinted": added, "added": added,
            "status": "needs_manual_site_confirmation", "sources_failed": failures}


def main():
    try:
        result = run()
        print("PRIVATE_NO_SITE_HINTS=" + result["status"] +
              " unverified=" + str(result["hinted"]) +
              " added=" + str(result["added"]) +
              " ahrefs_units=0 mail_writes=0")
        return 0
    except Exception:
        print("PRIVATE_NO_SITE_HINTS=blocked")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
