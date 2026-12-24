"""Create universal-template draft previews from verified register rows only.

Approved and WebsiteEvidence are read-only inputs. Every concept requires
company, email, official source URL, an evidenced place, and an unambiguous
plain-language singular service derived from the registered branch. A real
name is used only when Approved.greeting contains the validated "Hoi Name,"
form; otherwise the greeting is exactly "Hallo,".

No ChatGPTChecks, observation, branch-specific copy, link classification,
or no-mail logic is used. Missing required evidence goes to needs_manual_check.
Drafts are appended to the private DraftQueue using authorized_writer and
verified readback. There is no mail transport or sending code.
"""
from __future__ import annotations

import re
import uuid
from urllib.parse import quote

import draft_generator

DRAFT_QUEUE_ID = "1AOsEsxkG2He6SOlD92BZpmY2DAj3716Fp953oqgy1jk"
DRAFT_QUEUE_TAB = "DraftQueue"
DRAFT_QUEUE_HEADERS = ["draft_id", "created_at", "company", "email",
                       "source_url", "subject", "body"]
_GREETING_NAME = re.compile(r"Hoi ([A-ZÀ-ÿ][A-Za-zÀ-ÿ-]{1,40}),\\Z")
_DRAFT_ID = re.compile(r"draft-[0-9a-f]{32}\\Z")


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
    return {leaf: next(iter(words)) for leaf, words in candidates.items()
            if len(words) == 1}


def _greeting_name(greeting):
    match = _GREETING_NAME.fullmatch(str(greeting or "").strip())
    return match[1] if match else ""


def build_records(approved_rows, evidence_rows, singular_map=None):
    """Join verified register rows; return (renderable_records, manual_rows)."""
    if singular_map is None:
        singular_map = singular_branch_map()
    evidence = {}
    for row in evidence_rows:
        if (str(row.get("source_tab") or "") != "Approved"
                or not str(row.get("status") or "").startswith("verified_")):
            continue
        key = (str(row.get("company") or "").strip(),
               str(row.get("email") or "").strip().casefold())
        if all(key):
            evidence[key] = row

    records, manual = [], []
    for row in approved_rows:
        company = str(row.get("company") or "").strip()
        email = str(row.get("email") or "").strip()
        reasons = []
        match = evidence.get((company, email.casefold()))
        if match is None:
            manual.append({"company": company or "?", "redenen":
                           ["geen_geverifieerde_evidence_rij"]})
            continue

        branch = str(match.get("branch") or row.get("branche_meervoud")
                     or "").strip()
        dienst = singular_map.get(branch, "")
        if not dienst:
            reasons.append("dienst_enkelvoud_niet_eenduidig_bewezen")

        plaats = str(match.get("plaats") or "").strip()
        plaats_bron = str(match.get("plaats_bron") or "").strip()
        if not plaats or not plaats_bron:
            plaats = ""
            reasons.append("plaats_niet_bewezen_in_registers")

        source_url = (str(match.get("email_source_url") or "").strip()
                      or str(row.get("source_url") or "").strip())
        if not company:
            reasons.append("bedrijf_ontbreekt")
        if not email:
            reasons.append("email_ontbreekt")
        if not source_url:
            reasons.append("bron_url_ontbreekt")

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


def render_all(records):
    """Render only the universal template; return (drafts, manual)."""
    drafts, manual = [], []
    for record in records:
        row, reason = draft_generator.render_record(record)
        if row is None:
            manual.append({"company": record.get("company", "?"),
                           "redenen": [reason]})
            continue
        row = dict(row)
        row["draft_id"] = "draft-" + uuid.uuid4().hex
        drafts.append(row)
    return drafts, manual


def _queue_tab_id(conn):
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + DRAFT_QUEUE_ID
    resp = conn.get(base + "?fields=sheets(properties(sheetId,title))",
                    timeout=30)
    if resp.status_code != 200:
        raise RuntimeError("draft_queue_metadata_unavailable")
    for sheet in resp.json().get("sheets", []):
        prop = sheet.get("properties", {})
        if prop.get("title") == DRAFT_QUEUE_TAB:
            return prop["sheetId"]
    raise RuntimeError("draft_queue_tab_missing")


def store_drafts(rows, *, session=None):
    """Append concept rows to private DraftQueue; verify exact readback.

    Same shape as approved_handoff: authorized_writer session, appendCells
    with stringValue cells only, then a full read whose tail must equal the
    appended rows. Raises RuntimeError with a fixed code on any mismatch.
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
        tab_id = _queue_tab_id(conn)
        read = conn.get(base + "/values/" + quote(
            DRAFT_QUEUE_TAB + "!A:J", safe=""), timeout=20)
        if read.status_code != 200:
            raise RuntimeError("draft_queue_read_failed")
        existing = read.json().get("values")
        if not existing or existing[0] != DRAFT_QUEUE_HEADERS:
            raise RuntimeError("draft_queue_headers_invalid")
        payload = [{"values": [
            {"userEnteredValue": {"stringValue": value}} if value else {}
            for value in values]} for values in
            [[str(row[col]) for col in DRAFT_QUEUE_HEADERS] for row in rows]]
        response = conn.post(base + ":batchUpdate", json={"requests": [{
            "appendCells": {"sheetId": tab_id, "rows": payload,
                            "fields": "userEnteredValue"}}]}, timeout=30)
        if response.status_code != 200:
            raise RuntimeError("draft_queue_write_failed")
        readback = conn.get(base + "/values/" + quote(
            DRAFT_QUEUE_TAB + "!A:J", safe=""), timeout=20)
        if readback.status_code != 200:
            raise RuntimeError("draft_queue_read_failed")
        values = readback.json().get("values")
        expected_tail = [[str(row[col]) for col in DRAFT_QUEUE_HEADERS]
                         for row in rows]
        if (not isinstance(values, list)
                or values[:len(existing)] != existing
                or values[len(existing):] != expected_tail):
            raise RuntimeError("draft_queue_readback_failed")
        return len(rows)
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError("draft_queue_unverified") from None



def _read_chatgpt_checks(reader):
    """Read optional ChatGPTChecks tab; confirmed absence means no facts."""
    from private_candidate_handoff import SHEET_ID
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    response = reader.get(base + "?fields=sheets(properties(title))", timeout=30)
    if response.status_code != 200:
        raise RuntimeError("chatgpt_checks_metadata_unavailable")
    sheets = response.json().get("sheets", [])
    if not any(item.get("properties", {}).get("title") == "ChatGPTChecks"
               for item in sheets):
        return []
    from fast_website_evidence import _read
    values = _read(reader, "ChatGPTChecks!A1:K2201")
    legacy_headers = ["company", "website", "datum", "vraag", "antwoord",
                      "genoemd", "model", "zoekmodus"]
    headers = legacy_headers + ["link_naar_eigen_site", "link_werkt",
                                "gegevens_correct"]
    if not values:
        return []
    if values[0] not in (legacy_headers, headers):
        raise RuntimeError("chatgpt_checks_headers_invalid")
    return [dict(zip(headers, list(row) + [""] * (len(headers) - len(row))))
            for row in values[1:] if len(row) <= len(headers)]


def run(*, session=None, writer_session=None):
    """Read verified registers, render universal drafts, append and verify."""
    from registry_readonly import authorized_session, read_history_approved
    from approved_handoff import COLS as APPROVED_COLS
    from fast_website_evidence import COLUMNS as EVIDENCE_COLS, _read

    reader = session if session is not None else authorized_session()
    _, approved_values = read_history_approved(reader)
    if not approved_values or approved_values[0] != list(APPROVED_COLS):
        raise RuntimeError("approved_registry_headers_invalid")
    approved_rows = [dict(zip(APPROVED_COLS, row))
                     for row in approved_values[1:]
                     if len(row) == len(APPROVED_COLS)]
    evidence_values = _read(reader, "WebsiteEvidence!A1:P2200")
    if evidence_values and evidence_values[0] not in (
            list(EVIDENCE_COLS), list(EVIDENCE_COLS[:14])):
        raise RuntimeError("evidence_cache_header_invalid")
    evidence_rows = [
        dict(zip(EVIDENCE_COLS,
                 list(row) + [""] * (len(EVIDENCE_COLS) - len(row))))
        for row in evidence_values[1:] if len(row) <= len(EVIDENCE_COLS)
    ]
    records, manual = build_records(approved_rows, evidence_rows)
    drafts, render_manual = render_all(records)
    manual.extend(render_manual)
    stored = store_drafts(drafts, session=writer_session) if drafts else 0
    reason_counts = {}
    for item in manual:
        for code in item.get("redenen") or []:
            reason_counts[code] = reason_counts.get(code, 0) + 1
    return {"drafts": stored, "needs_manual_check": len(manual),
            "reason_counts": reason_counts}


def run_for_owner(event=None):
    """Owner-command entrypoint (leads_chat_command mode DRAFT_PREVIEW)."""
    result = run()
    print("DRAFT_PREVIEW=drafts " + str(result["drafts"])
          + " needs_manual_check " + str(result["needs_manual_check"]))
    counts = result.get("reason_counts") or {}
    print("DRAFT_PREVIEW_REASONS=" + " ".join(
        code + ":" + str(counts[code]) for code in sorted(counts)))


def main():
    run_for_owner()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
