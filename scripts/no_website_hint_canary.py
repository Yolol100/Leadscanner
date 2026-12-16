"""Owner-only, isolated Google Sheets write canary for NoWebsiteHints.

The target is supplied only by the workflow environment, never by a public
comment. The script accepts only an empty spreadsheet created for this canary.
It writes one synthetic row, verifies it, verifies idempotent replay and
conflict rejection, then removes the row and its dedicated tab.
"""
from __future__ import annotations

import json
import os
from urllib.parse import quote


def _api_code(response):
    return "HTTP_" + str(response.status_code) if response.status_code in {
        400, 401, 403, 404, 409, 429, 500, 502, 503, 504
    } else "HTTP_OTHER"


def run() -> int:
    from private_candidate_handoff import SHEET_ID as PRODUCTION_SHEET_ID
    from no_website_priority import (
        HEADERS, SOURCE, STATUS, _ensure_tab, _read, store_hints,
    )
    from private_candidate_handoff import authorized_writer

    if os.environ.get("GITHUB_RUN_ATTEMPT") != "1":
        raise RuntimeError("canary_attempt_invalid")
    if os.environ.get("GITHUB_REPOSITORY") != "Yolol100/Leadscanner":
        raise RuntimeError("canary_repository_invalid")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if not run_id.isdigit() or len(run_id) > 20:
        raise RuntimeError("canary_run_id_invalid")
    spreadsheet_id = os.environ.get("LEAD_HINT_QA_SPREADSHEET_ID", "")
    if not spreadsheet_id or spreadsheet_id == PRODUCTION_SHEET_ID:
        raise RuntimeError("canary_target_invalid")

    stage = "PREFLIGHT"
    try:
        session = authorized_writer()
        base = "https://sheets.googleapis.com/v4/spreadsheets/" + spreadsheet_id
        meta = session.get(base + "?fields=sheets(properties(sheetId,title,gridProperties))",
                           timeout=20)
        if meta.status_code != 200:
            raise RuntimeError("canary_metadata_" + _api_code(meta))
        sheets = meta.json().get("sheets", [])
        if len(sheets) != 1 or sheets[0].get("properties", {}).get("title") != "Sheet1":
            raise RuntimeError("canary_target_not_empty")
        default_values = session.get(
            base + "/values/" + quote("Sheet1!A1:Z10", safe=""), timeout=20)
        if default_values.status_code != 200:
            raise RuntimeError("canary_blank_check_" + _api_code(default_values))
        if default_values.json().get("values"):
            raise RuntimeError("canary_target_not_empty")
    
    except Exception as exc:
        code = str(exc)
        safe = {"private_handoff_credentials_missing", "private_handoff_auth_invalid",
                "canary_target_not_empty", "canary_target_invalid", "canary_attempt_invalid",
                "canary_repository_invalid", "canary_run_id_invalid"}
        diagnostic = code if code in safe or code.startswith("canary_metadata_HTTP_") or code.startswith("canary_blank_check_HTTP_") else "UNCLASSIFIED_PREFLIGHT"
        print("NO_WEBSITE_HINTS_CANARY=" + json.dumps({"state":"BLOCKED","stage":stage,"diagnostic":diagnostic,"writes":0,"emails_sent":0,"website_requests":0},sort_keys=True,separators=(",",":")))
        raise RuntimeError("canary_preflight_blocked") from None

    tab_id = None
    cleanup_ok = False
    stage = "PREFLIGHT"
    try:
        tab_id = _ensure_tab(session, base)
        candidate = ("QA-CANARY-" + run_id, "Leadscanner QA synthetic canary",
                     "QA-only", "QA-only")
        stage = "FIRST_WRITE"
        added = store_hints(session, base, run_id, [candidate])
        if added != 1:
            raise RuntimeError("canary_first_write_count")
        stage = "READBACK"
        values = _read(session, base, "NoWebsiteHints!A1:H10000")
        matching = [row for row in values[1:] if row[0] == run_id and row[1] == candidate[0]]
        expected_row = matching[0] if len(matching) == 1 else None
        if not expected_row or expected_row[2:7] != [
                candidate[1], candidate[2], candidate[3], SOURCE, STATUS]:
            raise RuntimeError("canary_exact_readback_mismatch")
        stage = "IDENTICAL_REPLAY"
        replay = store_hints(session, base, run_id, [candidate])
        if replay != 0:
            raise RuntimeError("canary_replay_not_noop")
        replay_values = _read(session, base, "NoWebsiteHints!A1:H10000")
        replay_matches = [row for row in replay_values[1:]
                          if row[0] == run_id and row[1] == candidate[0]]
        if len(replay_matches) != 1 or replay_matches[0] != expected_row:
            raise RuntimeError("canary_replay_duplicate")
        stage = "CONFLICT_REJECTION"
        conflict = (candidate[0], "Different synthetic company", "QA-only", "QA-only")
        try:
            store_hints(session, base, run_id, [conflict])
        except RuntimeError as exc:
            if str(exc) != "private_no_site_replay_conflict":
                raise RuntimeError("canary_conflict_wrong_code") from None
        else:
            raise RuntimeError("canary_conflict_not_rejected")
        stage = "CLEANUP"
        current = _read(session, base, "NoWebsiteHints!A1:H10000")
        indexes = [i for i, row in enumerate(current[1:], start=1)
                   if row[0] == run_id and row[1] == candidate[0]]
        if len(indexes) != 1:
            raise RuntimeError("canary_cleanup_target_count")
        result = session.post(base + ":batchUpdate", json={"requests": [{
            "deleteDimension": {"range": {
                "sheetId": tab_id, "dimension": "ROWS",
                "startIndex": indexes[0], "endIndex": indexes[0] + 1}}
        }]}, timeout=30)
        if result.status_code != 200:
            raise RuntimeError("canary_cleanup_" + _api_code(result))
        final_values = _read(session, base, "NoWebsiteHints!A1:H10000")
        if final_values != [list(HEADERS)]:
            raise RuntimeError("canary_cleanup_readback_mismatch")
        # Remove the dedicated test tab; the caller deletes the new test file.
        delete_tab = session.post(base + ":batchUpdate", json={"requests": [
            {"deleteSheet": {"sheetId": tab_id}}
        ]}, timeout=30)
        if delete_tab.status_code != 200:
            raise RuntimeError("canary_tab_cleanup_" + _api_code(delete_tab))
        final_meta = session.get(base + "?fields=sheets(properties(title))", timeout=20)
        if final_meta.status_code != 200 or [
                x.get("properties", {}).get("title")
                for x in final_meta.json().get("sheets", [])] != ["Sheet1"]:
            raise RuntimeError("canary_tab_cleanup_readback")
        cleanup_ok = True
        print("NO_WEBSITE_HINTS_CANARY=" + json.dumps({
            "state": "PASS", "first_write": "PASS", "exact_readback": "PASS",
            "identical_replay": "PASS", "conflict_rejection": "PASS",
            "record_cleanup": "PASS", "tab_cleanup": "PASS",
            "emails_sent": 0, "website_requests": 0, "production_writes": 0,
        }, sort_keys=True, separators=(",", ":")))
        return 0
    except Exception as exc:
        code = str(exc)
        safe_codes = {
            "canary_target_not_empty", "canary_first_write_count",
            "canary_exact_readback_mismatch", "canary_replay_not_noop",
            "canary_replay_duplicate", "canary_conflict_wrong_code",
            "canary_conflict_not_rejected", "canary_cleanup_target_count",
            "canary_cleanup_readback_mismatch", "canary_tab_cleanup_readback",
            "canary_blank_check_HTTP_403", "canary_blank_check_HTTP_404",
            "canary_metadata_HTTP_403", "canary_metadata_HTTP_404",
            "canary_first_write_count", "canary_run_id_invalid",
        }
        print("NO_WEBSITE_HINTS_CANARY=" + json.dumps({
            "state": "BLOCKED", "stage": stage,
            "diagnostic": code if code in safe_codes or code.startswith("canary_")
                          else "UNCLASSIFIED",
            "cleanup": "PENDING", "emails_sent": 0,
            "website_requests": 0, "production_writes": 0,
        }, sort_keys=True, separators=(",", ":")))
        raise
    finally:
        if not cleanup_ok and tab_id is not None:
            # Best-effort fail-safe cleanup only touches this isolated sheet
            # and the synthetic run/row identity created above.
            try:
                current = _read(session, base, "NoWebsiteHints!A1:H10000")
                indexes = [i for i, row in enumerate(current[1:], start=1)
                           if row[0] == run_id and row[1] == "QA-CANARY-" + run_id]
                for index in reversed(indexes):
                    session.post(base + ":batchUpdate", json={"requests": [{
                        "deleteDimension": {"range": {
                            "sheetId": tab_id, "dimension": "ROWS",
                            "startIndex": index, "endIndex": index + 1}}
                    }]}, timeout=30)
                session.post(base + ":batchUpdate", json={"requests": [
                    {"deleteSheet": {"sheetId": tab_id}}
                ]}, timeout=30)
            except Exception:
                print("NO_WEBSITE_HINTS_CANARY_CLEANUP=BLOCKED")


def main() -> int:
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
