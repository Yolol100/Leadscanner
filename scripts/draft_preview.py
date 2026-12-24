"""Build definitive-template draft previews from private registers, no mail.

Reads Approved + WebsiteEvidence read-only, joins them on company+email and
renders ONLY the definitive template through draft_generator. A record
becomes a concept only when every required field is provable from the
registers themselves:

- company / email / source_url: Approved + WebsiteEvidence (verified rows).
- dienst (singular): derived ONLY when exactly one singular search keyword
  in target_scope maps unambiguously to the record's plural branch leaf.
- plaats: WebsiteEvidence "plaats", captured by fast_website_evidence from
  the same official page as the postcode gate (the place name that directly
  follows the postcode, with the literal excerpt + page URL in
  "plaats_bron"). Both fields must be non-empty; Approved "cluster" is the
  category group number 1-6 (verify_official_lead.CATEGORIES), never a
  place. Records whose evidence predates the plaats fields, or whose scan
  found no unambiguous place, land in needs_manual_check with reason
  "plaats_niet_bewezen_in_registers". Nothing is invented.
- naam: only when Approved "greeting" literally has the form
  "Hoi <Firstname>," (the pattern approved_handoff validates). The current
  producer (verify_official_lead) never writes that form, so naam is
  normally absent and the salutation is "Hallo,".

The owner provided fixed draft copy. Do not read ChatGPTChecks or require
an observation to render it. The fixed claim is not verification evidence;
the original official-site, place, service and contact checks still apply.

Concepts are appended to the private DraftQueue sheet through the same
authorized_writer + readback pattern as approved_handoff, with draft_id
normalized to the register format that registry_readonly validates
("draft-" + 32 hex). Private facts never reach GitHub output: this module
prints only fixed summary counts. There is deliberately no transport,
SMTP or mail integration here.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import date, datetime, timezone
from urllib.parse import quote, urlsplit

import draft_generator

DRAFT_QUEUE_ID = "1AOsEsxkG2He6SOlD92BZpmY2DAj3716Fp953oqgy1jk"
DRAFT_QUEUE_TAB = "DraftQueue"
DRAFT_QUEUE_HEADERS = ["draft_id", "created_at", "company", "email",
                       "source_url", "subject", "body"]
_GREETING_NAME = re.compile(r"Hoi ([A-ZÀ-ÿ][A-Za-zÀ-ÿ-]{1,40}),\Z")
_DRAFT_ID = re.compile(r"draft-[0-9a-f]{32}\Z")


def singular_branch_map():
    """Plural leaf -> singular keyword, only where the mapping is unique.

    Built from target_scope.REQUEST_CATEGORY_ALIASES (singular Dutch search
    keyword -> Overture categories) joined through
    verify_official_lead.CATEGORIES (category -> (cluster, plural leaf)).
    A keyword that maps to more than one leaf proves nothing and is dropped;
    a leaf with more than one remaining keyword is ambiguous and is dropped.
    """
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


def _first_fact(evidence):
    """First facts_json (or feature_mentions_json) item with term + URL."""
    for field in ("facts_json", "feature_mentions_json"):
        try:
            items = json.loads(evidence.get(field) or "[]")
        except (TypeError, ValueError):
            continue
        if isinstance(items, list):
            for item in items:
                if (isinstance(item, dict)
                        and str(item.get("term") or "").strip()
                        and str(item.get("source_url") or "").strip()):
                    return (str(item["term"]).strip(),
                            str(item["source_url"]).strip())
    return None, None


def _observatie_fact(evidence):
    """The literal-sentence fact (kind == "observatie") from facts_json.

    fast_website_evidence prepends it when the scan captured one
    self-describing sentence from the company's own pages. Returns
    (term, source_url) with both non-empty, or (None, None).
    """
    try:
        items = json.loads(evidence.get("facts_json") or "[]")
    except (TypeError, ValueError):
        return None, None
    if isinstance(items, list):
        for item in items:
            if (isinstance(item, dict)
                    and item.get("kind") == "observatie"
                    and str(item.get("term") or "").strip()
                    and str(item.get("source_url") or "").strip()):
                return (str(item["term"]).strip(),
                        str(item["source_url"]).strip())
    return None, None



def _normalized_host(url):
    try:
        parsed = urlsplit(str(url or "").strip())
        if (parsed.scheme.casefold() not in ("http", "https")
                or not parsed.hostname or parsed.username or parsed.password
                or parsed.port not in (None, 80, 443)):
            return ""
        host = parsed.hostname.casefold().rstrip(".")
        return host[4:] if host.startswith("www.") else host
    except (TypeError, ValueError):
        return ""


def _answer_link_matches(row, website):
    answer = str(row.get("antwoord") or "")
    link = str(row.get("link_naar_eigen_site") or "").strip()
    if not link or link not in answer:
        return False
    registered_host = _normalized_host(website)
    link_host = _normalized_host(link)
    return bool(registered_host and link_host and link_host == registered_host)


def _chatgpt_check_fact(rows, company, website):
    """Classify exactly three recent, consistent checks; never infer link/data quality."""
    website_key = str(website or "").strip().rstrip("/").casefold()
    matches = [row for row in rows
               if str(row.get("company") or "").strip() == company
               and str(row.get("website") or "").strip().rstrip("/").casefold()
               == website_key]
    if len(matches) != 3:
        return None
    dates = {str(row.get("datum") or "").strip() for row in matches}
    questions = {str(row.get("vraag") or "").strip() for row in matches}
    if (len(dates) != 1 or not next(iter(dates), "")
            or len(questions) != 1 or not next(iter(questions), "")):
        return None

    for row in matches:
        answer = str(row.get("antwoord") or "").strip()
        named = str(row.get("genoemd") or "").strip().casefold()
        if not answer or named not in ("ja", "nee") or not _has_named_company(answer):
            return None
        if named == "ja" and company.casefold() not in answer.casefold():
            return None

    date_text = next(iter(dates))
    try:
        checked_date = date.fromisoformat(date_text)
    except (TypeError, ValueError):
        return None
    age_days = (datetime.now(timezone.utc).date() - checked_date).days
    if age_days < 0 or age_days > 14:
        return None

    mentioned_count = sum(
        1 for row in matches
        if str(row.get("genoemd") or "").strip().casefold() == "ja")
    linked_correct_count = sum(
        1 for row in matches
        if (str(row.get("genoemd") or "").strip().casefold() == "ja"
            and _answer_link_matches(row, website)
            and str(row.get("link_werkt") or "").strip().casefold() == "ja"
            and str(row.get("gegevens_correct") or "").strip().casefold() == "ja"))
    return {
        "kind": "chatgpt_check",
        "term": "wel genoemd" if mentioned_count >= 2 else "niet genoemd",
        "mentioned_count": mentioned_count,
        "linked_correct_count": linked_correct_count,
        "no_mail_needed": linked_correct_count >= 2,
        "source_url": "chatgpt-check " + date_text,
        "datum": date_text,
    }


def _has_named_company(answer):
    """Require an explicit business list or legal suffix, not generic prose."""
    text = str(answer or "").strip()
    if not text or text.casefold() in {
            "geen", "geen bedrijven genoemd", "geen bedrijven",
            "geen resultaten", "none", "no businesses"}:
        return False
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines:
        if line.startswith(("-", "*", "•")) and line[1:].strip():
            return True
        if (len(line) > 2 and line[0].isdigit()
                and line[1] in (".", ")") and line[2:].strip()):
            return True
    legal_suffixes = {"BV", "VOF", "NV", "BVBA"}
    for token in text.split():
        cleaned = token.strip(".,:;()[]{}").upper()
        if cleaned in legal_suffixes:
            return True
    return False



def build_records(approved_rows, evidence_rows, singular_map=None,
                 chatgpt_rows=()):
    """Join register rows into generator records + manual-check reasons.

    Pure function: rows are dicts keyed by the register column names.
    Returns (records, manual) where manual is a list of
    {"company": ..., "redenen": [...]} with fixed, non-identifying reasons
    beyond the company name (kept private; never printed by run_for_owner).
    Branch variants require a first-party observation and three consistent ChatGPT checks. Missing evidence fails closed.
    """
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
        redenen = []
        match = evidence.get((company, email.casefold()))
        if match is None:
            redenen.append("geen_geverifieerde_evidence_rij")
            manual.append({"company": company, "redenen": redenen})
            continue
        branch = str(match.get("branch") or row.get("branche_meervoud")
                     or "").strip()
        dienst = singular_map.get(branch, "")
        if not dienst:
            redenen.append("dienst_enkelvoud_niet_eenduidig_bewezen")
        # Place counts only with its literal proof next to it; the
        # excerpt-bound rule is unchanged.
        plaats = str(match.get("plaats") or "").strip()
        plaats_bron = str(match.get("plaats_bron") or "").strip()
        if not plaats or not plaats_bron:
            plaats = ""
            redenen.append("plaats_niet_bewezen_in_registers")
        record = {
            "company": company, "email": email,
            "source_url": (str(match.get("email_source_url") or "").strip()
                           or str(row.get("source_url") or "").strip()),
            "plaats": plaats, "dienst": dienst, "branch": branch,
        }
        check = _chatgpt_check_fact(
            chatgpt_rows, company,
            str(row.get("website") or match.get("website") or ""))
        if check is not None and check["no_mail_needed"]:
            record["_no_mail_needed"] = True
            # This lead needs no outreach; template completeness is irrelevant
            # and it must never be routed to DraftQueue or needs_manual_check.
            records.append(record)
            continue
        else:
            from draft_generator import MAIN_BRANCHES, RESTAURANT_BRANCHES
            if branch.casefold() in MAIN_BRANCHES | RESTAURANT_BRANCHES:
                observatie, observatie_url = _observatie_fact(match)
                if not observatie or not observatie_url:
                    redenen.append("observatie_niet_bewezen")
                if check is None:
                    redenen.append("chatgpt_check_niet_bewezen")
                else:
                    record["observatie"] = observatie
                    record["slotvraag"] = ("Zal ik je kort sturen wat ik zag?"
                        if check["term"] == "wel genoemd"
                        else "Zal ik je sturen wie ChatGPT nu aanbeveelt?")
                if observatie and observatie_url:
                    record["observatie_bron"] = observatie_url
        if plaats:
            record["plaats_bron"] = plaats_bron
        naam = _greeting_name(row.get("greeting"))
        if naam:
            record["naam"] = naam
        if redenen:
            manual.append({"company": company, "redenen": redenen,
                           "record": record})
        else:
            records.append(record)
    return records, manual


def render_all(records):
    """Render drafts, manual checks, and no-mail outcomes separately."""
    drafts, manual, no_mail_needed = [], [], 0
    for record in records:
        if record.get("_no_mail_needed") is True:
            no_mail_needed += 1
            continue
        row, reden = draft_generator.render_record(record)
        if row is None:
            manual.append({"company": record.get("company", "?"),
                           "redenen": [reden]})
            continue
        row = dict(row)
        row["draft_id"] = "draft-" + uuid.uuid4().hex
        drafts.append(row)
    return drafts, manual, no_mail_needed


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
    """Read registers, build + render, append concepts. Counts only."""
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
    # Rows written before plaats existed are two cells shorter, and the
    # values API trims trailing empty cells; pad, never reinterpret.
    evidence_rows = [dict(zip(EVIDENCE_COLS,
                              list(row) + [""] * (len(EVIDENCE_COLS) - len(row))))
                     for row in evidence_values[1:]
                     if len(row) <= len(EVIDENCE_COLS)]
    chatgpt_rows = _read_chatgpt_checks(reader)
    records, manual = build_records(approved_rows, evidence_rows, chatgpt_rows=chatgpt_rows)
    drafts, render_manual, no_mail_needed = render_all(records)
    manual.extend(render_manual)
    stored = store_drafts(drafts, session=writer_session) if drafts else 0
    # Aggregate the fixed reason codes only — never prospect data — so the
    # owner output shows WHY records need a manual check, not just how many.
    reason_counts = {}
    for item in manual:
        for code in item.get("redenen") or []:
            reason_counts[code] = reason_counts.get(code, 0) + 1
    return {"drafts": stored, "needs_manual_check": len(manual),
            "no_mail_needed": no_mail_needed, "reason_counts": reason_counts}


def run_for_owner(event=None):
    """Owner-command entrypoint (leads_chat_command mode DRAFT_PREVIEW)."""
    result = run()
    print("DRAFT_PREVIEW=drafts " + str(result["drafts"])
          + " no_mail_needed " + str(result.get("no_mail_needed", 0))
          + " needs_manual_check " + str(result["needs_manual_check"]))
    counts = result.get("reason_counts") or {}
    print("DRAFT_PREVIEW_REASONS=" + " ".join(
        code + ":" + str(counts[code]) for code in sorted(counts)))


def main():
    run_for_owner()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
