"""Read-only, anonymous final coverage gate for existing specialist evidence.

Never performs a crawl, creates a lead, interprets commercial intent, or writes
a sheet. An exact private join replaces manual per-company coverage checking.
Profile and website-search evidence remain NOT_RUN without authorized sources.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import re

from lead_audit_handoff import _digest, verify_private_batch
from leads_chat_command import requested_goal, validate
from chatgpt_followup_receipt import UX_GOALS

AUDIT_COLUMNS = ("run_id", "record_key", "source_sha256", "checker",
                 "checked_at", "status", "findings_json")
CHECKERS = ("seo-technical-v1", "design-ux-v1")
STATUSES = {"BEVESTIGD", "NIET_VERIFIEERBAAR", "NOT_RUN"}


def _stamp(value):
    if not isinstance(value, str):
        raise ValueError("readback_timestamp_invalid")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("readback_timestamp_invalid")
    return result


def coverage(history, evidence, audits, run_id, goal):
    """Verify exact evidence association and count only actual observations."""
    if verify_private_batch(history, evidence, run_id, goal) != goal:
        raise RuntimeError("readback_batch_incomplete")
    proofs = {r[0]: r for r in evidence[1:] if r[1] == "Approved"}
    expected = {}
    for row in history[1:]:
        if row[0] == str(run_id):
            key = "Approved:" + _digest(row[1:4])[:24]
            expected[key] = (proofs[key][3], _stamp(row[7]))
    if not isinstance(audits, list) or len(audits) > 10000:
        raise ValueError("readback_audit_rows_invalid")
    if audits and audits[0] != list(AUDIT_COLUMNS):
        raise RuntimeError("readback_audit_headers_invalid")
    relevant = {}
    for row in audits[1:]:
        if not isinstance(row, list) or len(row) != len(AUDIT_COLUMNS):
            raise RuntimeError("readback_audit_shape_invalid")
        rid, key, digest, checker, checked, status, raw = row
        if rid != str(run_id) or checker not in CHECKERS:
            continue
        pair = (key, checker)
        if pair in relevant or key not in expected or digest != expected[key][0]:
            raise RuntimeError("readback_audit_binding_invalid")
        if status not in STATUSES or _stamp(checked) < expected[key][1]:
            raise RuntimeError("readback_audit_status_invalid")
        if not isinstance(raw, str) or len(raw) > 100000:
            raise RuntimeError("readback_audit_payload_invalid")
        details = json.loads(raw)
        if not isinstance(details, dict) or not details:
            raise RuntimeError("readback_audit_payload_invalid")
        relevant[pair] = status
    result = {}
    for checker in CHECKERS:
        applicable = checker == CHECKERS[0] or goal in UX_GOALS
        counts = Counter(relevant.get((key, checker), "MISSING") for key in expected)
        result[checker] = {
            "applicable": applicable,
            "confirmed": counts["BEVESTIGD"],
            "uncertain": counts["NIET_VERIFIEERBAAR"],
            "not_run": counts["NOT_RUN"],
            "missing": counts["MISSING"] if applicable else 0,
        }
    ready = all(not values["applicable"] or
                (values["confirmed"] == goal and not values["missing"])
                for values in result.values())
    return {"state": "READY" if ready else "PARTIAL", "verified": goal,
            "audit_coverage": result, "website_search": "NOT_RUN",
            "google_profile": "NOT_RUN", "chatgpt_profile": "NOT_RUN",
            "service_review": "NOT_RUN", "website_requests": 0,
            "sheet_writes": 0, "paid_calls": 0, "production_acceptance": False}


def main():
    try:
        from approved_handoff import _read_history
        from fast_website_evidence import _read
        from private_candidate_handoff import SHEET_ID
        from registry_readonly import authorized_session
        from urllib.parse import quote

        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text("utf-8"))
        goal = requested_goal(validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME")))
        run_id = os.environ.get("GITHUB_RUN_ID", "")
        if (goal is None or str(goal) != os.environ.get("EXPECTED_LEAD_GOAL")
                or not re.fullmatch(r"[1-9][0-9]{0,19}", run_id)
                or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
            raise RuntimeError("readback_owner_gate_invalid")
        conn = authorized_session()
        base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
        history = _read_history(conn, base)
        evidence = _read(conn, "WebsiteEvidence!A1:N2200")
        response = conn.get(base + "/values/" + quote("OpportunityAudits!A1:G10000", safe=""), timeout=35)
        if response.status_code != 200:
            raise RuntimeError("readback_audit_unavailable")
        audits = response.json().get("values", [])
        receipt = coverage(history, evidence, audits, run_id, goal)
        # Print aggregate counts only. Never serialize private records or errors.
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as stream:
                stream.write("state=" + receipt["state"] + "\\n")
        print("PRIVATE_PREPARATION_READBACK=" + json.dumps(receipt, sort_keys=True, separators=(",", ":")))
        return 0
    except Exception:
        print("PRIVATE_PREPARATION_READBACK=BLOCKED")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
