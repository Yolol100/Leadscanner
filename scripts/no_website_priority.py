"""Owner-only Overture website-not-listed hints; never count as verified leads.

A missing Overture website property is NOT proof that a business has no
website. Keep unverified hints private and give them research priority only.
Never publish contacts, guess emails, scrape Google Maps or send outreach.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re
from urllib.parse import quote

TAB = "NoWebsiteHints"
HEADERS = ("run_id", "overture_id", "company", "locality", "branch",
           "source", "status", "recorded_at")
STATUS = "WEBSITE_NOT_LISTED_UNVERIFIED"
SOURCE = "Overture Maps Places"
MAX_HINTS = 25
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
                {"name_hint": name, "lead_id": place_id,
                 "emails": [c.get("email", "") for c in
                            (row.get("discovery_email_candidates") or [])
                            if isinstance(c, dict)]}, registry):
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


def _hint_keys(rows):
    """Existing private hint register is the only durable hint history."""
    from dedupe_preflight import normalize_company
    if rows and rows[0] != list(HEADERS):
        raise RuntimeError("private_no_site_header_conflict")
    ids, names = set(), set()
    for row in rows[1:]:
        name_key = (normalize_company(row[2]), row[3].casefold()) if len(row) == len(HEADERS) else ("", "")
        if (len(row) != len(HEADERS) or not row[0] or not row[1]
                or not name_key[0] or not row[3] or row[1] in ids
                or name_key in names or row[5:7] != [SOURCE, STATUS]):
            raise RuntimeError("private_no_site_history_invalid")
        ids.add(row[1])
        names.add(name_key)
    return ids, names


class HintPool:
    """At most 25 source hints in memory, from the normal verified scan.

    Neither this class nor the finalizer performs discovery or site requests.
    Persist only after the exact owner cohort has passed private readback.
    """
    def __init__(self, rows):
        self.ids, self.names = _hint_keys(rows)
        self.items = []
        self.identities = {}
        self.failed = False
        self.failure_code = ""
        self.incomplete_sources = 0

    @classmethod
    def load(cls):
        from registry_readonly import authorized_session
        from private_candidate_handoff import SHEET_ID
        base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
        return cls(_read(authorized_session(), base, TAB + "!A1:H10000"))

    @property
    def needs_more(self):
        return not self.failed and len(self.items) < MAX_HINTS

    def capture(self, rows, registry):
        from dedupe_preflight import normalize_company
        if not self.needs_more:
            return
        if not isinstance(registry, list) or len(registry) < 2:
            raise RuntimeError("private_no_site_suppression_unavailable")
        selected = select_no_website(rows, registry, self.ids,
                                     existing_names=self.names,
                                     limit=MAX_HINTS - len(self.items))
        selected_ids = {item[0] for item in selected}
        for row in rows:
            if not isinstance(row, dict):
                continue
            place = str(row.get("overture_id") or "").strip()
            if place in selected_ids:
                identity = self.identities.setdefault(place, {"lead_id": place, "emails": []})
                identity["emails"].extend(c.get("email", "") for c in
                    (row.get("discovery_email_candidates") or []) if isinstance(c, dict))
        self.items.extend(selected)
        self.ids.update(item[0] for item in selected)
        self.names.update((normalize_company(item[1]), item[2].casefold())
                          for item in selected)

    def save_after_verified_readback(self, run_id, fresh_registry):
        from dedupe_preflight import match_candidate
        from private_candidate_handoff import SHEET_ID, authorized_writer
        if self.failed:
            raise RuntimeError(self.failure_code or "private_no_site_collection_failed")
        if not isinstance(fresh_registry, list) or len(fresh_registry) < 2:
            raise RuntimeError("private_no_site_suppression_unavailable")
        hints = [item for item in self.items if not match_candidate(
            {**self.identities[item[0]], "name_hint": item[1]}, fresh_registry)]
        if not hints:
            return 0
        base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
        return store_hints(authorized_writer(), base, run_id, hints)


def store_hints(conn, base, run_id, hints):
    """Append-only private writes and exact readback; no extra discovery."""
    from dedupe_preflight import normalize_company
    if not RUN_ID.fullmatch(str(run_id)) or len(hints) > MAX_HINTS:
        raise ValueError("private_no_site_run_invalid")
    sid = _ensure_tab(conn, base)
    old = _read(conn, base, TAB + "!A1:H10000")
    seen_ids, seen_names = _hint_keys(old)
    existing_run = [row for row in old[1:] if row[0] == str(run_id)]
    # Build the deterministic expected set excluding this run's own rows.
    # A replay after an uncertain network response is a no-op only if the
    # existing append exactly matches the same request; a partial/conflicting
    # prior append must fail closed instead of silently claiming success.
    prior_ids, prior_names = set(), set()
    for row in old[1:]:
        if row[0] == str(run_id):
            continue
        prior_ids.add(row[1])
        prior_names.add((normalize_company(row[2]), row[3].casefold()))
    stamp = datetime.now(timezone.utc).isoformat()
    proposed = []
    for place_id, name, locality, branch in hints:
        if not all((place_id, name, locality, branch)) or not normalize_company(name):
            raise ValueError("private_no_site_record_incomplete")
        key = (normalize_company(name), locality.casefold())
        if place_id in prior_ids or key in prior_names:
            continue
        prior_ids.add(place_id)
        prior_names.add(key)
        proposed.append([str(run_id), place_id, name, locality, branch,
                         SOURCE, STATUS, stamp])
    if existing_run:
        expected = {(row[1], normalize_company(row[2]), row[3].casefold(), row[4])
                    for row in proposed}
        actual = {(row[1], normalize_company(row[2]), row[3].casefold(), row[4])
                  for row in existing_run}
        if len(actual) != len(existing_run) or actual != expected:
            raise RuntimeError("private_no_site_replay_conflict")
        # Exact existing rows were verified below; never append them again.
        proposed = []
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
    _hint_keys(again)
    actual = {(row[0], row[1]): row for row in again[1:]}
    if any(actual.get((row[0], row[1])) != row for row in proposed):
        raise RuntimeError("private_no_site_readback_mismatch")
    return len(proposed)
