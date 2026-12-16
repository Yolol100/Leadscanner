"""Anonymous gate between verified lead research and specialist audits.

No crawling or exported identities. Only the same owner-authorized run may
append captured hints after the exact verified cohort passes private readback.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
from datetime import datetime
from urllib.parse import quote, urlsplit

from dedupe_preflight import normalize_company, normalize_domain, normalize_email, DomainOverlapIndex, match_candidate

HISTORY_COLUMNS = ("first_seen_run", "company", "website", "email",
                   "source_url", "status", "draft_id", "recorded_at")
EVIDENCE_COLUMNS = ("record_key", "source_tab", "source_row", "source_sha256",
                    "company", "website", "email", "branch", "email_source_url",
                    "facts_json", "feature_mentions_json", "checked_at", "status", "reason")
CONFIRMED = frozenset({"verified_with_detail", "verified_activity_only"})
SPECIALIST_GOALS = frozenset({100, 200, 300})
AUDIT_COLUMNS = ("run_id", "record_key", "source_sha256", "checker",
                 "checked_at", "status", "findings_json")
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

    # Check individual identities across runs, not just a combined digest.
    seen_names, seen_domains, seen_emails = set(), DomainOverlapIndex(), set()
    identities = set()
    count = 0
    for row in history[1:]:
        if not isinstance(row, list) or len(row) != len(HISTORY_COLUMNS):
            raise RuntimeError("handoff_history_shape_invalid")
        if row[5] == "verified_lead":
            name = normalize_company(row[1])
            domain = normalize_domain(row[2])
            mail = normalize_email(row[3])
            if not all((name, domain, mail)):
                raise RuntimeError("handoff_history_incomplete")
            if (name in seen_names or mail in seen_emails or
                    seen_domains.matches(domain)):
                raise RuntimeError("handoff_duplicate_identity")
            seen_names.add(name)
            seen_domains.add(domain)
            seen_emails.add(mail)
        if row[0] != str(run_id):
            continue
        if row[5] != "verified_lead":
            raise RuntimeError("handoff_history_not_verified")
        company, website, email = row[1:4]
        if not all((company, website, email)) or not row[4] or not row[7]:
            raise RuntimeError("handoff_history_incomplete")
        if email.split("@")[0].casefold() not in {"info", "contact"}:
            raise RuntimeError("handoff_not_general_inbox")
        try:
            timestamp = datetime.fromisoformat(row[7].replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                raise ValueError
            source = urlsplit(row[4])
            if (source.scheme not in {"http", "https"} or
                    normalize_domain(row[4]) != normalize_domain(website)):
                raise ValueError
        except (ValueError, TypeError):
            raise RuntimeError("handoff_source_or_date_invalid") from None
        key = "Approved:" + _digest([company, website, email])[:24]
        if key in identities:
            raise RuntimeError("handoff_duplicate_identity")
        identities.add(key)
        verified = official.get(key)
        if (verified is None or verified[12] not in CONFIRMED or
                verified[4:7] != [company, website, email] or
                not verified[7] or not verified[11] or
                verified[8] != row[4] or
                verified[3] != _digest([company, website, email, verified[7]])):
            raise RuntimeError("handoff_evidence_mismatch")
        try:
            checked = datetime.fromisoformat(verified[11].replace("Z", "+00:00"))
            if checked.tzinfo is None:
                raise ValueError
            for value in (verified[9], verified[10]):
                if not isinstance(json.loads(value), (list, dict)):
                    raise ValueError
        except (ValueError, TypeError):
            raise RuntimeError("handoff_evidence_format_invalid") from None
        count += 1
        if count > goal:
            raise RuntimeError("handoff_count_exceeded")
    return count


def private_grid_capacity(conn, base, specifications):
    """Read existing grids, never create/expand them; reject out-of-bound reads."""
    response = conn.get(base + "?fields=sheets(properties(title,gridProperties(rowCount,columnCount)))",
                        timeout=20)
    if response.status_code != 200:
        raise RuntimeError("private_grid_unavailable")
    grids = {}
    for item in response.json().get("sheets", []):
        prop = item.get("properties", {})
        title = prop.get("title")
        if title not in specifications:
            continue
        if title in grids:
            raise RuntimeError("private_grid_duplicate")
        max_rows, columns = specifications[title]
        grid = prop.get("gridProperties", {})
        count = grid.get("rowCount")
        if (type(count) is not int or not 1 <= count <= max_rows
                or grid.get("columnCount") != columns):
            raise RuntimeError("private_grid_incompatible")
        grids[title] = count
    if set(grids) != set(specifications):
        raise RuntimeError("private_grid_missing")
    return grids


def specialist_schema_ready(conn, base, *, ready, goal):
    """Reserve room for both specialist reports on the existing audit schema."""
    if not ready or goal not in SPECIALIST_GOALS:
        return False
    try:
        capacity = private_grid_capacity(conn, base, {"OpportunityAudits": (10000, 7)})
        response = conn.get(base + "/values/" +
                            quote("OpportunityAudits!A1:G10000", safe=""), timeout=35)
        if response.status_code != 200:
            return False
        rows = response.json().get("values")
        if (not isinstance(rows, list) or not rows or rows[0] != list(AUDIT_COLUMNS)
                or len(rows) + 2 * goal > capacity["OpportunityAudits"]):
            return False
        keys = set()
        for row in rows[1:]:
            if (not isinstance(row, list) or len(row) != len(AUDIT_COLUMNS) or
                    any(not isinstance(value, str) or not value for value in row)):
                return False
            key = (row[0], row[1], row[3])
            if key in keys:
                return False
            keys.add(key)
        return True
    except Exception:
        return False


def owner_goal():
    from leads_chat_command import requested_goal, validate
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text("utf-8"))
    goal = requested_goal(validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME")))
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if (goal is None or not RUN_ID.fullmatch(run_id)
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("handoff_not_owner_goal_run")
    return run_id, goal


def main(hint_pool=None):
    try:
        from fast_website_evidence import _read
        from private_candidate_handoff import SHEET_ID
        from registry_readonly import authorized_session, load_discovery_snapshot

        run_id, goal = owner_goal()
        conn = authorized_session()
        base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
        # One fresh suppression/history snapshot, including the latest Approved
        # subbatch. Do not match this run against itself.
        all_suppressions, history = load_discovery_snapshot(session=conn, current_run=run_id)
        evidence = _read(conn, "WebsiteEvidence!A1:N2200")
        previous = [r for r in all_suppressions if not (
            r.get("source") == "LeadHistory" and
            r.get("first_seen_run") == os.environ["GITHUB_RUN_ID"] and
            r.get("status") == "verified_lead")]
        for row in history[1:]:
            if len(row) == len(HISTORY_COLUMNS) and row[0] == os.environ["GITHUB_RUN_ID"]:
                if match_candidate({"company": row[1], "website": row[2],
                                    "email": row[3], "official_url": row[4]},
                                   previous):
                    raise RuntimeError("handoff_historical_conflict")
        count = verify_private_batch(history, evidence,
                                     os.environ["GITHUB_RUN_ID"], goal)
        ready = count == goal
        audit_ready = (os.environ.get("LEAD_SPECIALISTS_REQUESTED") == "1"
                       and specialist_schema_ready(conn, base, ready=ready, goal=goal))
        hint_result = "skipped"
        added = 0
        hint_diagnostic = "NOT_APPLICABLE"
        if ready:
            hint_result = "failure"
            hint_diagnostic = "HINT_POOL_UNAVAILABLE"
            if hint_pool is not None:
                try:
                    added = hint_pool.save_after_verified_readback(run_id, all_suppressions)
                    incomplete_sources = getattr(hint_pool, "incomplete_sources", 0)
                    incomplete_sources = (incomplete_sources if type(incomplete_sources) is int
                                           and incomplete_sources > 0 else 0)
                    hint_result = "partial" if incomplete_sources else "success"
                    hint_diagnostic = ("SOURCE_CROSSCHECK_INCOMPLETE"
                                       if incomplete_sources else "NONE")
                except Exception as exc:
                    # Never expose exception text, credentials, identities or URLs.
                    safe = {
                        "private_no_site_collection_failed": "HINT_COLLECTION_FAILED",
                        "private_no_site_suppression_unavailable": "HINT_SUPPRESSION_UNAVAILABLE",
                        "private_no_site_run_invalid": "HINT_RUN_INVALID",
                        "private_no_site_record_incomplete": "HINT_RECORD_INVALID",
                        "private_no_site_capacity_exhausted": "HINT_CAPACITY_EXHAUSTED",
                        "private_no_site_tab_unavailable": "HINT_TAB_METADATA_FAILED",
                        "private_no_site_duplicate_tab": "HINT_DUPLICATE_TAB",
                        "private_no_site_create_failed": "HINT_TAB_CREATE_FAILED",
                        "private_no_site_create_unverified": "HINT_TAB_CREATE_UNVERIFIED",
                        "private_no_site_read_failed": "HINT_REGISTER_READ_FAILED",
                        "private_no_site_read_invalid": "HINT_REGISTER_READ_INVALID",
                        "private_no_site_header_conflict": "HINT_REGISTER_HEADER_CONFLICT",
                        "private_no_site_history_invalid": "HINT_REGISTER_HISTORY_INVALID",
                        "private_no_site_append_failed": "HINT_APPEND_FAILED",
                        "private_no_site_readback_invalid": "HINT_READBACK_INVALID",
                        "private_no_site_readback_mismatch": "HINT_READBACK_MISMATCH",
                    }
                    hint_diagnostic = safe.get(str(exc), "HINT_STORAGE_UNCLASSIFIED")
        print("PRIVATE_NO_SITE_HINTS=" + hint_result + " added=" + str(added)
              + " verified=0 extra_discovery_calls=0 diagnostic=" + hint_diagnostic
              + " incomplete_sources=" + str(
                  getattr(hint_pool, "incomplete_sources", 0)
                  if type(getattr(hint_pool, "incomplete_sources", 0)) is int else 0))
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as stream:
                stream.write("ready=" + ("true" if ready else "false") + "\n")
                stream.write("goal=" + str(goal) + "\n")
                stream.write("specialist_schema_ready=" + ("true" if audit_ready else "false") + "\n")
                stream.write("no_website_result=" + hint_result + "\n")
                stream.write("no_website_added=" + str(added) + "\n")
        print("LEAD_AUDIT_HANDOFF=" + ("ready" if ready else "partial") +
              " verified=" + str(count) + " target=" + str(goal))
        return 0
    except Exception as exc:
        # Keep private exception details out of Actions logs; expose only a
        # fixed diagnostic code for known fail-closed gates.
        safe = {
            "handoff_not_owner_goal_run": "OWNER_GATE_INVALID",
            "handoff_headers_invalid": "REGISTER_HEADERS_INVALID",
            "handoff_evidence_shape_invalid": "EVIDENCE_SHAPE_INVALID",
            "handoff_evidence_duplicate": "EVIDENCE_DUPLICATE",
            "handoff_history_shape_invalid": "HISTORY_SHAPE_INVALID",
            "handoff_history_incomplete": "HISTORY_INCOMPLETE",
            "handoff_duplicate_identity": "HISTORICAL_DUPLICATE",
            "handoff_history_not_verified": "HISTORY_NOT_VERIFIED",
            "handoff_not_general_inbox": "CONTACT_TYPE_INVALID",
            "handoff_source_or_date_invalid": "SOURCE_BINDING_INVALID",
            "handoff_evidence_mismatch": "EVIDENCE_BINDING_INVALID",
            "handoff_evidence_format_invalid": "EVIDENCE_PAYLOAD_INVALID",
            "handoff_historical_conflict": "HISTORICAL_SUPPRESSION_CONFLICT",
            "private_grid_unavailable": "REGISTER_METADATA_UNAVAILABLE",
            "private_grid_duplicate": "REGISTER_DUPLICATE_TAB",
            "private_grid_incompatible": "REGISTER_SCHEMA_INCOMPATIBLE",
            "private_grid_missing": "REGISTER_TAB_MISSING",
        }
        print("LEAD_AUDIT_HANDOFF=blocked diagnostic=" +
              safe.get(str(exc), "HANDOFF_UNCLASSIFIED"))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
