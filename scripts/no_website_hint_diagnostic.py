"""Read-only diagnosis of the optional NoWebsiteHints storage path.

No discovery, website requests, writes, mailbox checks or lead mutations.
Only fixed status codes and aggregate counts are printed.
"""
import json
import os
from urllib.parse import quote

RUN_ID = "49899389486"
GOAL = 15
TAB = "NoWebsiteHints"
HEADERS = ["run_id", "overture_id", "company", "locality", "branch",
           "source", "status", "recorded_at"]


def _http_code(response):
    return "HTTP_" + str(response.status_code) if response.status_code in {
        400, 401, 403, 404, 409, 429, 500, 502, 503, 504
    } else "HTTP_OTHER"


def run():
    from registry_readonly import authorized_session, load_discovery_snapshot
    from private_candidate_handoff import SHEET_ID, authorized_writer
    from fast_website_evidence import _read
    from lead_audit_handoff import verify_private_batch

    reader = authorized_session()
    writer_ready = False
    writer_diagnostic = "NONE"
    try:
        authorized_writer()
        writer_ready = True
    except Exception as exc:
        writer_diagnostic = {
            "private_handoff_credentials_missing": "WRITER_CREDENTIALS_MISSING",
            "private_handoff_auth_invalid": "WRITER_AUTH_INVALID",
        }.get(str(exc), "WRITER_AUTH_UNCLASSIFIED")

    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    meta = reader.get(base + "?fields=sheets(properties(sheetId,title,gridProperties))",
                      timeout=20)
    if meta.status_code != 200:
        return {"state": "BLOCKED", "stage": "SHEET_METADATA", "reason": _http_code(meta),
                "writer_credentials_constructed": writer_ready, "live_write_verified": False,
                "lead_readback": "NOT_CHECKED"}
    sheets = meta.json().get("sheets")
    if not isinstance(sheets, list):
        return {"state": "BLOCKED", "stage": "SHEET_METADATA", "reason": "INVALID_RESPONSE",
                "writer_credentials_constructed": writer_ready, "live_write_verified": False,
                "lead_readback": "NOT_CHECKED"}
    matches = [s.get("properties", {}) for s in sheets
               if s.get("properties", {}).get("title") == TAB]
    tab_capacity, tab_id_present = None, False
    if len(matches) > 1:
        tab_state, tab_reason = "BLOCKED", "DUPLICATE_TAB"
        rows = []
    elif not matches:
        tab_state, tab_reason = "MISSING", "TAB_ABSENT"
        rows = []
    else:
        tab_id = matches[0].get("sheetId")
        grid = matches[0].get("gridProperties", {})
        response = reader.get(base + "/values/" + quote(TAB + "!A1:H10000", safe=""),
                              timeout=25)
        if response.status_code != 200:
            tab_state, tab_reason, rows = "BLOCKED", _http_code(response), []
        else:
            rows = response.json().get("values", [])
            if not isinstance(rows, list):
                tab_state, tab_reason = "BLOCKED", "INVALID_VALUES"
            elif not rows:
                tab_state, tab_reason = "EMPTY", "NO_HEADER"
            elif rows[0] != HEADERS:
                tab_state, tab_reason = "BLOCKED", "HEADER_MISMATCH"
            else:
                from no_website_priority import _hint_keys
                try:
                    _hint_keys(rows)
                    tab_state, tab_reason = "READY", "SCHEMA_OK"
                except Exception:
                    tab_state, tab_reason = "BLOCKED", "ROW_SHAPE_OR_DUPLICATE"
        tab_capacity = grid.get("rowCount")
        tab_id_present = isinstance(tab_id, int)
    lead_diagnostic = "NONE"
    try:
        _, history = load_discovery_snapshot(session=reader, current_run=RUN_ID)
        evidence = _read(reader, "WebsiteEvidence!A1:N2200")
        lead_count = verify_private_batch(history, evidence, RUN_ID, GOAL)
        lead_state = "PASS" if lead_count == GOAL else "MISMATCH"
    except Exception as exc:
        lead_count, lead_state = 0, "BLOCKED"
        lead_diagnostic = {
            "private_no_site_read_failed": "LEAD_EVIDENCE_READ_FAILED",
            "readback_batch_incomplete": "LEAD_BATCH_INCOMPLETE",
        }.get(str(exc), "LEAD_READBACK_UNCLASSIFIED")
    return {
        "state": "PREFLIGHT_READY" if tab_state == "READY" and writer_ready and lead_state == "PASS" else "PARTIAL",
        "tab_state": tab_state, "tab_reason": tab_reason,
        "tab_rows": max(0, len(rows) - 1) if rows and rows[0] == HEADERS else 0,
        "tab_capacity": tab_capacity if matches else None,
        "tab_id_present": tab_id_present if matches else False,
        "writer_credentials_constructed": writer_ready,
        "writer_diagnostic": writer_diagnostic,
        "live_write_verified": False,
        "lead_readback": lead_state, "lead_readback_diagnostic": lead_diagnostic,
        "lead_verified": lead_count,
        "emails_sent": 0, "website_requests": 0, "sheet_writes": 0,
    }


def main():
    if os.environ.get("GITHUB_RUN_ATTEMPT") != "1":
        raise SystemExit(1)
    try:
        result = run()
        print("NO_WEBSITE_HINTS_DIAGNOSTIC=" +
              json.dumps(result, sort_keys=True, separators=(",", ":")))
        return 0 if result["state"] == "PREFLIGHT_READY" else 2
    except Exception:
        print("NO_WEBSITE_HINTS_DIAGNOSTIC=" +
              json.dumps({"state": "BLOCKED", "reason": "UNCLASSIFIED_READ_FAILURE",
                          "emails_sent": 0, "website_requests": 0, "sheet_writes": 0},
                         sort_keys=True, separators=(",", ":")))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
