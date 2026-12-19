"""Verify the existing 31-lead cohort; print one anonymous receipt or fail."""
import json
import re

from lead_audit_handoff import EVIDENCE_COLUMNS, HISTORY_COLUMNS, verify_private_batch
from registry_readonly import LEAD_HISTORY_ID, authorized_session

RUN = "50084874460"
COUNT = 31
APPROVED_COLUMNS = ("run_id", "company", "website", "email", "source_url",
                    "cluster", "branche_meervoud", "greeting", "status")
RANGES = (("Approved", "I"), ("LeadHistory", "H"), ("WebsiteEvidence", "N"))
URL = f"https://sheets.googleapis.com/v4/spreadsheets/{LEAD_HISTORY_ID}/values:batchGet"


def read_snapshot(session):
    response = session.get(URL, params={
        "ranges": [f"{tab}!A:{end}" for tab, end in RANGES],
        "majorDimension": "ROWS", "valueRenderOption": "FORMATTED_VALUE",
    }, timeout=20, allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError("read_failed")
    snapshot = response.json()
    ranges = snapshot.get("valueRanges")
    if (snapshot.get("spreadsheetId") != LEAD_HISTORY_ID
            or not isinstance(ranges, list) or len(ranges) != len(RANGES)):
        raise RuntimeError("snapshot_invalid")
    result = []
    for item, (tab, end) in zip(ranges, RANGES):
        if (not isinstance(item, dict) or item.get("majorDimension") != "ROWS"
                or not re.fullmatch(rf"(?:{tab}|'{tab}')!A1?:{end}(?:[1-9][0-9]*)?",
                                    str(item.get("range", "")))
                or not isinstance(item.get("values"), list)):
            raise RuntimeError("snapshot_invalid")
        result.append(item["values"])
    return result


def verify_snapshot(approved, history, evidence):
    if (len(approved) != COUNT + 1 or approved[0] != list(APPROVED_COLUMNS)
            or not history or history[0] != list(HISTORY_COLUMNS)
            or not evidence or evidence[0] != list(EVIDENCE_COLUMNS)):
        raise RuntimeError("cohort_shape_invalid")
    if any(not isinstance(row, list) or len(row) != len(APPROVED_COLUMNS)
           or row[0] != RUN or row[-1] != "verified_website_and_email"
           for row in approved[1:]):
        raise RuntimeError("approved_mismatch")
    if any(not isinstance(row, list) or len(row) != len(HISTORY_COLUMNS)
           for row in history[1:]):
        raise RuntimeError("history_shape_invalid")
    approved_keys = {tuple(row[:5]) for row in approved[1:]}
    # Approved is a rolling view of the final atomic append, not the whole run.
    # The writer records one timestamp for every row in each append.
    if len(history) <= 1 or history[-1][0] != RUN or not history[-1][7]:
        raise RuntimeError("cohort_identity_mismatch")
    timestamp = history[-1][7]
    start = len(history) - 1
    while start > 1 and history[start - 1][0] == RUN and history[start - 1][7] == timestamp:
        start -= 1
    cohort = history[start:]
    # A reused timestamp or approved row elsewhere cannot stand in for this batch.
    if any(row[0] == RUN and (row[7] == timestamp or tuple(row[:5]) in approved_keys)
           for row in history[1:start]):
        raise RuntimeError("cohort_identity_mismatch")
    if len(approved_keys) != COUNT or len(cohort) != COUNT or {
        tuple(row[:5]) for row in cohort
    } != approved_keys:
        raise RuntimeError("cohort_identity_mismatch")
    if verify_private_batch([history[0], *cohort], evidence, RUN, COUNT) != COUNT:
        raise RuntimeError("cohort_evidence_count_invalid")
    return {"status": "PASS", "cohort_run": RUN, "approved": COUNT,
            "history_matched": COUNT, "website_evidence_matched": COUNT,
            "new_searches": 0, "registry_writes": 0, "messages_sent": 0}


def main():
    try:
        result = verify_snapshot(*read_snapshot(authorized_session()))
    except Exception as exc:
        error = str(exc) if isinstance(exc, RuntimeError) else ""
        allowed = {"registry_credentials_missing", "registry_auth_invalid", "read_failed",
                   "snapshot_invalid", "cohort_shape_invalid", "approved_mismatch",
                   "history_shape_invalid", "cohort_identity_mismatch",
                   "cohort_evidence_count_invalid"}
        print(json.dumps({"status": "FAIL", "reason": error if error in allowed
                          else "verification_failed"}, sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
