"""Anonymous, read-only gate between verified lead research and specialist audits.

This module never crawls prospects, writes Sheets, performs SEO/UX analysis,
or exports business identities. An audit may start only after a complete private
history/evidence readback for the exact owner-authorized GitHub run.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re

HISTORY_COLUMNS = ("first_seen_run", "company", "website", "email",
                   "source_url", "status", "draft_id", "recorded_at")
EVIDENCE_COLUMNS = ("record_key", "source_tab", "source_row", "source_sha256",
                    "company", "website", "email", "branch", "email_source_url",
                    "facts_json", "feature_mentions_json", "checked_at", "status", "reason")
CONFIRMED = frozenset({"verified_with_detail", "verified_activity_only"})
RUN_ID = re.compile(r"[0-9]{1,20}\Z")


def _digest(parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True, sort_keys=True).encode()).hexdigest()


def verify_private_batch(history, evidence, run_id, goal):
    """Return verified count; reject missing facts, collisions and schema drift."""
    if not RUN_ID.fullmatch(str(run_id)) or not isinstance(goal, int) or not 1 <= goal <= 1000:
        raise ValueError("handoff_identity_invalid")
    if (not isinstance(history, list) or not history or
            history[0] != list(HISTORY_COLUMNS) or
            not isinstance(evidence, list) or not evidence or
            evidence[0] != list(EVIDENCE_COLUMNS)):
        raise RuntimeError("handoff_headers_invalid")

    official = {}
    for row in evidence[1:]:
        if not isinstance(row, list) or len(row) != len(EVIDENCE_COLUMNS):
            raise RuntimeError("handoff_evidence_shape_invalid")
        if row[1] == "Approved":
            if row[0] in official:
                raise RuntimeError("handoff_evidence_duplicate")
            official[row[0]] = row

    identities = set()
    count = 0
    for row in history[1:]:
        if not isinstance(row, list) or len(row) != len(HISTORY_COLUMNS):
            raise RuntimeError("handoff_history_shape_invalid")
        if row[0] != str(run_id):
            continue
        if row[5] != "verified_lead":
            raise RuntimeError("handoff_history_not_verified")
        company, website, email = row[1:4]
        if not all((company, website, email)) or not row[4] or not row[7]:
            raise RuntimeError("handoff_history_incomplete")
        key = "Approved:" + _digest([company, website, email])[:24]
        if key in identities:
            raise RuntimeError("handoff_duplicate_identity")
        identities.add(key)
        verified = official.get(key)
        if (verified is None or verified[12] not in CONFIRMED or
                verified[4:7] != [company, website, email] or
                not verified[7] or not verified[11] or
                verified[3] != _digest([company, website, email, verified[7]])):
            raise RuntimeError("handoff_evidence_mismatch")
        count += 1
        if count > goal:
            raise RuntimeError("handoff_count_exceeded")
    return count


def main():
    try:
        from approved_handoff import _read_history
        from fast_website_evidence import _read
        from leads_chat_command import requested_goal, validate
        from private_candidate_handoff import SHEET_ID, authorized_writer

        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text("utf-8"))
        mode = validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME"))
        goal = requested_goal(mode)
        if (goal is None or not RUN_ID.fullmatch(os.environ.get("GITHUB_RUN_ID", ""))
                or os.environ.get("GITHUB_RUN_ATTEMPT", "") != "1"):
            raise RuntimeError("handoff_not_owner_goal_run")
        conn = authorized_writer()
        base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
        history = _read_history(conn, base)
        evidence = _read(conn, "WebsiteEvidence!A1:N2200")
        count = verify_private_batch(history, evidence,
                                     os.environ["GITHUB_RUN_ID"], goal)
        ready = count == goal
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as stream:
                stream.write("ready=" + ("true" if ready else "false") + "\n")
                stream.write("goal=" + str(goal) + "\n")
        print("LEAD_AUDIT_HANDOFF=" + ("ready" if ready else "partial") +
              " verified=" + str(count) + " target=" + str(goal))
        return 0
    except Exception:
        # Public GitHub logs contain no prospect data, URLs or credential errors.
        print("LEAD_AUDIT_HANDOFF=blocked")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
