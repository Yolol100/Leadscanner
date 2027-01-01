"""Create universal-template drafts from every verified LeadHistory row.

LeadHistory is the authoritative input population. WebsiteEvidence may
supply a registered branch and a place with its source excerpt. If evidence
is absent, optional equivalent fields on a history row may be used. The
current LeadHistory schema has no place or branch columns, so absent proof
fails closed to needs_manual_check. No Approved-tab filtering and no
ChatGPTChecks dependency exist in this workflow.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from urllib.parse import quote

import draft_generator
from draft_queue_schema import DRAFT_QUEUE_HEADERS

DRAFT_QUEUE_ID = "1AOsEsxkG2He6SOlD92BZpmY2DAj3716Fp953oqgy1jk"
DRAFT_QUEUE_TAB = "DraftQueue"
_GREETING_NAME = re.compile(r"Hoi ([A-ZÀ-ÿ][A-Za-zÀ-ÿ-]{1,40}),\Z")
_DRAFT_ID = re.compile(r"draft-[0-9a-f]{32}\Z")


def singular_branch_map():
    """Plural branch leaf -> unique plain-language singular service."""
    from target_scope import REQUEST_CATEGORY_ALIASES
    from verify_official_lead import CATEGORIES
    candidates = {}
    for keyword, aliases in REQUEST_CATEGORY_ALIASES.items():
        leaves = {CATEGORIES[alias][1] for alias in aliases
                  if alias in CATEGORIES}
        if len(leaves) != 1:
            continue
        candidates.setdefault(next(iter(leaves)), set()).add(keyword)
    result = {leaf: next(iter(words)) for leaf, words in candidates.items()
               if len(words) == 1}
    # Explicit, reviewed service nouns for exact WebsiteEvidence branch values.
    # All other branches remain fail-closed unless uniquely mapped above.
    result.update({
        "logiesbedrijven": "hotel",
        "sportscholen": "sportschool",
        "hoveniers": "hovenier",
        "kozijnenbedrijven": "kozijnenbedrijf",
        "reparatiebedrijven": "reparatiebedrijf",
        "kappers": "kapper",
        "schoonheidssalons": "schoonheidssalon",
        "woonwinkels": "woonwinkel",
        "fysiotherapiepraktijken": "fysiotherapiepraktijk",
        "autoverzorgingsbedrijven": "autoverzorgingsbedrijf",
        "bakkerijen": "bakkerij",
        "cateringbedrijven": "cateringbedrijf",
        "garages": "garage",
        "optiekzaken": "optiekzaak",
        "schadeherstelbedrijven": "schadeherstelbedrijf",
        "uitvaartbedrijven": "uitvaartbedrijf",
        "wellnessbedrijven": "wellnessbedrijf",
    })
    return result


def _greeting_name(greeting):
    match = _GREETING_NAME.fullmatch(str(greeting or "").strip())
    return match[1] if match else ""


def _key(value):
    return str(value or "").strip().casefold().rstrip("/")


def _unique_nonempty(rows, field):
    values = {str(row.get(field) or "").strip()
              for row in rows if str(row.get(field) or "").strip()}
    return next(iter(values)) if len(values) == 1 else ""


def _verified_evidence_index(evidence_rows):
    """Index all verified evidence sources, not just the rolling Approved tab."""
    index = {}
    for row in evidence_rows:
        if not str(row.get("status") or "").startswith("verified_"):
            continue
        key = (_key(row.get("company")), _key(row.get("email")),
               _key(row.get("website")))
        if all(key):
            index.setdefault(key, []).append(row)
    return index


def build_records(history_rows, evidence_rows, singular_map=None):
    """Return renderable records and manual rows for verified LeadHistory leads."""
    if singular_map is None:
        singular_map = singular_branch_map()
    evidence_index = _verified_evidence_index(evidence_rows)
    records, manual = [], []

    for row in history_rows:
        if str(row.get("status") or "").strip() != "verified_lead":
            continue

        company = str(row.get("company") or "").strip()
        email = str(row.get("email") or "").strip()
        website = str(row.get("website") or "").strip()
        source_url = str(row.get("source_url") or "").strip()
        reasons = []
        if not company:
            reasons.append("bedrijf_ontbreekt")
        if not email:
            reasons.append("email_ontbreekt")
        if not source_url:
            reasons.append("bron_url_ontbreekt")

        key = (_key(company), _key(email), _key(website))
        matches = evidence_index.get(key, [])
        # Optional future history columns are accepted only when present in
        # the row mapping; the current eight-column schema has none of these.
        branch_values = {
            str(item.get("branch") or "").strip()
            for item in matches if str(item.get("branch") or "").strip()
        }
        history_branch = str(row.get("branch") or
                             row.get("branche_meervoud") or "").strip()
        if history_branch:
            branch_values.add(history_branch)
        branch = next(iter(branch_values)) if len(branch_values) == 1 else ""
        if not branch:
            reasons.append("dienst_enkelvoud_niet_eenduidig_bewezen")
        dienst = singular_map.get(branch, "") if branch else ""
        if not dienst and "dienst_enkelvoud_niet_eenduidig_bewezen" not in reasons:
            reasons.append("dienst_enkelvoud_niet_eenduidig_bewezen")

        place_pairs = {
            (str(item.get("plaats") or "").strip(),
             str(item.get("plaats_bron") or "").strip())
            for item in matches
            if str(item.get("plaats") or "").strip()
            and str(item.get("plaats_bron") or "").strip()
        }
        history_place = str(row.get("plaats") or "").strip()
        history_place_source = str(row.get("plaats_bron") or "").strip()
        if history_place and history_place_source:
            place_pairs.add((history_place, history_place_source))
        plaats = ""
        if len(place_pairs) == 1:
            plaats = next(iter(place_pairs))[0]
        else:
            reasons.append("plaats_niet_bewezen_in_registers")

        record = {
            "company": company,
            "email": email,
            "source_url": source_url,
            "dienst": dienst,
            "plaats": plaats,
        }
        naam = _greeting_name(row.get("greeting"))
        if naam:
            record["naam"] = naam

        if reasons:
            manual.append({"company": company or "?", "redenen": reasons})
        else:
            records.append(record)
    return records, manual


def choose_evidence_variant(target, *, read_facts=None, defect_receipt=None, now=None):
    """Review-only selector for the new endset; never render or write drafts.

    The existing owner workflow is intentionally unchanged pending the
    separate verification/release for conversion of the 717 concepts.
    A provider may only be passed by the existing authorized review route.
    """
    from variant_choice import choose_variant
    return choose_variant(target, read_facts=read_facts,
                          defect_receipt=defect_receipt, now=now)


def render_all(records):
    """Render the full valid population using the generator's A/B split."""
    drafts, manual, valid_records = [], [], []
    for record in records:
        missing = next(
            (field for field in draft_generator.REQUIRED
             if not str(record.get(field) or "").strip()),
            None)
        if missing:
            manual.append({
                "company": record.get("company", "?"),
                "redenen": [f"verplicht veld ontbreekt: {missing}"],
            })
        else:
            valid_records.append(record)

    total = len(valid_records)
    for order, record in enumerate(valid_records, start=1):
        variant = draft_generator.variant_for_draft_order(order, total)
        row, reason = draft_generator.render_record(record, variant=variant)
        if row is None:
            manual.append({"company": record.get("company", "?"),
                           "redenen": [reason]})
            continue
        row = dict(row)
        row["draft_id"] = "draft-" + uuid.uuid4().hex
        row["variant"] = variant
        drafts.append(row)
    return drafts, manual


def _sheets_metadata(conn):
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + DRAFT_QUEUE_ID
    resp = conn.get(base + "?fields=sheets(properties(sheetId,title,gridProperties))",
                    timeout=30)
    if resp.status_code != 200:
        raise RuntimeError("draft_queue_metadata_unavailable")
    return [sheet.get("properties", {})
            for sheet in resp.json().get("sheets", [])]


def _queue_tab_id(conn):
    for prop in _sheets_metadata(conn):
        if prop.get("title") == DRAFT_QUEUE_TAB:
            return prop["sheetId"]
    raise RuntimeError("draft_queue_tab_missing")


def _read_tab_values(conn, title):
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + DRAFT_QUEUE_ID
    read = conn.get(base + "/values/" + quote(title + "!A:J", safe=""),
                    timeout=20)
    if read.status_code != 200:
        raise RuntimeError("draft_queue_read_failed")
    return read.json().get("values")


def _string_cells(values):
    """batchUpdate rows payload; empty strings become clearing cells."""
    return [{"values": [
        {"userEnteredValue": {"stringValue": value}} if value else {}
        for value in row]} for row in values]


def _backup_title(existing_titles, now):
    stamp = now.strftime("%Y-%m-%d %H:%M:%S") + " UTC"
    title = "DraftQueue backup " + stamp
    suffix = 2
    while title in existing_titles:
        title = "DraftQueue backup " + stamp + " (" + str(suffix) + ")"
        suffix += 1
    return title


def store_drafts(rows, *, session=None, now=None):
    """Replace DraftQueue with the fresh set; back the old queue up first.

    Self-contained: no manual queue preparation is needed before a run.
    The current queue is read in full and copied verbatim to a new
    timestamped backup tab in the same spreadsheet, then the queue itself
    is overwritten with the header row plus the new drafts (stale trailing
    rows are cleared, so a rerun never duplicates). Both tabs are verified
    by an exact full readback. Raises RuntimeError with a fixed code on
    any mismatch.
    """
    from private_candidate_handoff import authorized_writer
    for row in rows:
        if (list(row) != DRAFT_QUEUE_HEADERS
                or not _DRAFT_ID.fullmatch(str(row["draft_id"]))):
            raise RuntimeError("draft_queue_row_invalid")
    if not rows:
        return 0
    conn = session if session is not None else authorized_writer()
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + DRAFT_QUEUE_ID
    try:
        tab_id = None
        queue_grid = {}
        titles = set()
        for prop in _sheets_metadata(conn):
            titles.add(prop.get("title"))
            if prop.get("title") == DRAFT_QUEUE_TAB:
                tab_id = prop["sheetId"]
                queue_grid = prop.get("gridProperties") or {}
        if tab_id is None:
            raise RuntimeError("draft_queue_tab_missing")
        existing = _read_tab_values(conn, DRAFT_QUEUE_TAB)
        if not existing or existing[0] != DRAFT_QUEUE_HEADERS:
            raise RuntimeError("draft_queue_headers_invalid")

        stamp = now if now is not None else datetime.now(timezone.utc)
        backup_title = _backup_title(titles, stamp)
        response = conn.post(base + ":batchUpdate", json={"requests": [{
            "addSheet": {"properties": {
                "title": backup_title,
                "gridProperties": {
                    "rowCount": max(len(existing), 1),
                    "columnCount": len(DRAFT_QUEUE_HEADERS),
                    "frozenRowCount": 1}}}}]}, timeout=30)
        if response.status_code != 200:
            raise RuntimeError("draft_queue_backup_create_failed")
        backup_id = (response.json()["replies"][0]["addSheet"]
                     ["properties"]["sheetId"])
        def write_chunks(sheet_id, values, error_code):
            for start in range(0, len(values), 150):
                chunk = values[start:start + 150]
                response = conn.post(base + ":batchUpdate", json={"requests": [{
                    "updateCells": {
                        "range": {"sheetId": sheet_id, "startRowIndex": start,
                                  "endRowIndex": start + len(chunk),
                                  "startColumnIndex": 0,
                                  "endColumnIndex": len(DRAFT_QUEUE_HEADERS)},
                        "rows": _string_cells(chunk),
                        "fields": "userEnteredValue"}}]}, timeout=30)
                if response.status_code != 200:
                    raise RuntimeError(error_code)

        write_chunks(backup_id, existing, "draft_queue_backup_write_failed")
        if _read_tab_values(conn, backup_title) != existing:
            raise RuntimeError("draft_queue_backup_readback_failed")

        expected = [list(DRAFT_QUEUE_HEADERS)] + [
            [str(row[col]) for col in DRAFT_QUEUE_HEADERS] for row in rows]
        total = max(len(expected), len(existing))
        padded = expected + [[""] * len(DRAFT_QUEUE_HEADERS)
                             for _ in range(total - len(expected))]
        if (queue_grid.get("rowCount", 0) < total
                or queue_grid.get("columnCount", 0) < len(DRAFT_QUEUE_HEADERS)):
            response = conn.post(base + ":batchUpdate", json={"requests": [{
                "updateSheetProperties": {
                    "properties": {"sheetId": tab_id, "gridProperties": {
                        "rowCount": max(queue_grid.get("rowCount", 0), total),
                        "columnCount": max(queue_grid.get("columnCount", 0),
                                           len(DRAFT_QUEUE_HEADERS)),
                        "frozenRowCount": queue_grid.get("frozenRowCount", 0)}},
                    "fields": "gridProperties"}}]}, timeout=30)
            if response.status_code != 200:
                raise RuntimeError("draft_queue_write_failed")
        write_chunks(tab_id, padded, "draft_queue_write_failed")
        if _read_tab_values(conn, DRAFT_QUEUE_TAB) != expected:
            raise RuntimeError("draft_queue_readback_failed")
        return len(rows)
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError("draft_queue_unverified") from None



def run(*, session=None, writer_session=None):
    """Read every verified LeadHistory row, render drafts, replace queue."""
    from registry_readonly import (LEAD_HISTORY_HEADERS, authorized_session,
                                   read_history_approved)
    from fast_website_evidence import COLUMNS as EVIDENCE_COLS, _read

    reader = session if session is not None else authorized_session()
    history_values, _approved_values = read_history_approved(reader)
    if (not history_values
            or history_values[0] != list(LEAD_HISTORY_HEADERS)):
        raise RuntimeError("lead_history_registry_headers_invalid")

    history_rows = []
    for raw in history_values[1:]:
        if not isinstance(raw, list) or len(raw) > len(LEAD_HISTORY_HEADERS):
            raise RuntimeError("lead_history_registry_row_invalid")
        padded = list(raw) + [""] * (len(LEAD_HISTORY_HEADERS) - len(raw))
        row = dict(zip(LEAD_HISTORY_HEADERS, padded))
        if row.get("status") == "verified_lead":
            history_rows.append(row)

    evidence_values = _read(reader, "WebsiteEvidence!A1:P2200")
    if evidence_values and evidence_values[0] not in (
            list(EVIDENCE_COLS), list(EVIDENCE_COLS[:14])):
        raise RuntimeError("evidence_cache_header_invalid")
    evidence_rows = [
        dict(zip(EVIDENCE_COLS,
                 list(raw) + [""] * (len(EVIDENCE_COLS) - len(raw))))
        for raw in evidence_values[1:] if len(raw) <= len(EVIDENCE_COLS)
    ]

    records, manual = build_records(history_rows, evidence_rows)
    drafts, render_manual = render_all(records)
    manual.extend(render_manual)
    stored = store_drafts(drafts, session=writer_session) if drafts else 0

    reason_counts = {}
    for item in manual:
        for code in item.get("redenen") or []:
            reason_counts[code] = reason_counts.get(code, 0) + 1
    return {
        "input_verified_leads": len(history_rows),
        "drafts": stored,
        "needs_manual_check": len(manual),
        "reason_counts": reason_counts,
    }


def run_for_owner(event=None):
    """Owner-command entrypoint (leads_chat_command mode DRAFT_PREVIEW)."""
    result = run()
    print("DRAFT_PREVIEW=input_verified_leads " +
          str(result["input_verified_leads"]) + " drafts " +
          str(result["drafts"]) + " needs_manual_check " +
          str(result["needs_manual_check"]))
    counts = result.get("reason_counts") or {}
    print("DRAFT_PREVIEW_REASONS=" + " ".join(
        code + ":" + str(counts[code]) for code in sorted(counts)))


def main():
    run_for_owner()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
