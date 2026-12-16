"""Read-only, anonymous final coverage gate for existing specialist evidence.

Never performs a crawl, creates a lead, interprets commercial intent, or writes
a sheet. An exact private join replaces manual per-company coverage checking.
Profile and website-search evidence remain NOT_RUN without authorized sources.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re

from lead_audit_handoff import _digest, verify_private_batch
from dedupe_preflight import normalize_domain
from leads_chat_command import requested_goal, validate
from chatgpt_followup_receipt import SPECIALIST_GOALS, summary_output_fields

AUDIT_COLUMNS = ("run_id", "record_key", "source_sha256", "checker",
                 "checked_at", "status", "findings_json")
CHECKERS = ("seo-technical-v1", "design-ux-v1")
STATUSES = {"BEVESTIGD", "NIET_VERIFIEERBAAR", "NOT_RUN"}
TECHNICAL_ACTIONS = {"SEO_INDEXABILITY_REVIEW", "SEO_METADATA_REVIEW", "SEO_CANONICAL_REVIEW", "WEBSITE_UX_REVIEW"}
FOLLOWUP_ACTIONS = {"CONTACT_CTA_REVIEW", "BOOKING_ROUTE_REVIEW"}
SEO_ACTIONS = {"SEO_INDEXABILITY_REVIEW", "SEO_METADATA_REVIEW",
               "SEO_CANONICAL_REVIEW", "NEEDS_EVIDENCE", "NO_TECHNICAL_NEED_PROVEN"}
UX_ISSUES = {"mobile_horizontal_overflow_observed", "broken_images_on_both_viewports"}
def _safe_diagnostic(exc, prefix):
    """Map known private failures to fixed non-sensitive diagnostic identifiers."""
    known = {
        "readback_hint_count_invalid": "HINT_COUNT_INVALID",
        "readback_hint_count_mismatch": "HINT_COUNT_MISMATCH",
        "private_no_site_read_failed": "HINT_REGISTER_READ_FAILED",
        "private_no_site_read_invalid": "HINT_REGISTER_READ_INVALID",
        "private_no_site_header_conflict": "HINT_REGISTER_HEADER_CONFLICT",
        "private_no_site_history_invalid": "HINT_REGISTER_HISTORY_INVALID",
        "readback_owner_gate_invalid": "OWNER_GATE_INVALID",
        "readback_audit_unavailable": "AUDIT_REGISTER_UNAVAILABLE",
        "readback_specialist_result_invalid": "SPECIALIST_RESULT_INVALID",
        "readback_specialist_scope_invalid": "SPECIALIST_SCOPE_INVALID",
        "readback_batch_incomplete": "VERIFIED_BATCH_INCOMPLETE",
        "readback_audit_rows_invalid": "AUDIT_ROWS_INVALID",
        "readback_audit_headers_invalid": "AUDIT_HEADERS_INVALID",
        "readback_audit_shape_invalid": "AUDIT_ROW_SHAPE_INVALID",
        "readback_audit_binding_invalid": "AUDIT_BINDING_INVALID",
        "readback_audit_status_invalid": "AUDIT_STATUS_INVALID",
        "readback_audit_payload_invalid": "AUDIT_PAYLOAD_INVALID",
        "readback_timestamp_invalid": "TIMESTAMP_INVALID",
        "readback_confirmed_seo_payload_invalid": "SEO_PAYLOAD_INVALID",
        "readback_review_actions_invalid": "SEO_ACTIONS_INVALID",
        "readback_confirmed_ux_payload_invalid": "UX_PAYLOAD_INVALID",
        "readback_ux_signals_invalid": "UX_SIGNALS_INVALID",
    }
    return prefix + known.get(str(exc), "UNCLASSIFIED")

UX_WARNINGS = {"no_visible_contact_cta_on_sampled_homepage": "CONTACT_CTA_REVIEW",
               "no_visible_booking_link_on_sampled_homepage": "BOOKING_ROUTE_REVIEW"}


def _review_tags(checker, details, site):
    """Count existing specialist evidence labels, never infer sales/claim status."""
    tags = set()
    if checker == CHECKERS[0]:
        if (details.get("http_status") != 200 or
                normalize_domain(details.get("checked_url", "")) != normalize_domain(site) or
                any(type(details.get(k)) is not bool for k in
                    ("title_present", "meta_description_present", "html_truncated"))):
            raise RuntimeError("readback_confirmed_seo_payload_invalid")
        actions = details.get("review_actions")
        if actions is None:
            tags.add("TECHNICAL_REVIEW_NOT_PREPARED")
        elif (not isinstance(actions, list) or not actions or
              any(not isinstance(a, str) or a not in SEO_ACTIONS for a in actions)):
            raise RuntimeError("readback_review_actions_invalid")
        else:
            tags.update(actions)
        if details.get("google_map_link_hint") == "OBSERVED":
            tags.add("GOOGLE_MAP_LINK_HINT")
        if details.get("online_store_markup_hint") == "OBSERVED":
            tags.add("ONLINE_STORE_MARKUP_HINT")
    else:
        views = details.get("viewports")
        if (details.get("inspected") != "homepage_only_mobile_and_desktop"
                or not isinstance(views, dict) or any(
                    not isinstance(views.get(v), dict) or views[v].get("observed") is not True
                    for v in ("mobile", "desktop"))):
            raise RuntimeError("readback_confirmed_ux_payload_invalid")
        issues = details.get("confirmed_render_issues")
        warnings = details.get("potential_improvements_manual_review")
        if (not isinstance(issues, list) or not isinstance(warnings, list) or
                any(not isinstance(i, str) or i not in UX_ISSUES for i in issues) or
                any(not isinstance(i, str) or i not in UX_WARNINGS for i in warnings)):
            raise RuntimeError("readback_ux_signals_invalid")
        if issues:
            tags.add("WEBSITE_UX_REVIEW")
        tags.update(UX_WARNINGS[w] for w in warnings)
        if details.get("public_google_profile") == "LINK_SEEN_NOT_PROFILE_VERIFIED":
            tags.add("GOOGLE_MAP_LINK_HINT")
    return tags



def _stamp(value):
    if not isinstance(value, str):
        raise ValueError("readback_timestamp_invalid")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("readback_timestamp_invalid")
    return result


def coverage(history, evidence, audits, run_id, goal, *, specialist_attempted=True):
    """Verify exact evidence association and count only actual observations."""
    if verify_private_batch(history, evidence, run_id, goal) != goal:
        raise RuntimeError("readback_batch_incomplete")
    if goal not in SPECIALIST_GOALS or not specialist_attempted:
        # An exact research batch is valid at every supported goal. No
        # technical/UX observation is implied by a skipped specialist job.
        return {"state": "PARTIAL", "verified": goal,
                "review_counts": {},
                "review_workload": {"evidence_gap": goal, "technical_review": 0,
                                    "context_review": 0, "no_technical_need_proven": 0},
                "audit_coverage": {checker: {"applicable": False,
                    "confirmed": 0, "uncertain": 0, "not_run": goal, "missing": 0}
                    for checker in CHECKERS},
                "website_search": "NOT_RUN", "google_profile": "NOT_RUN",
                "chatgpt_profile": "NOT_RUN", "service_review": "CONTROLLER_REQUIRED",
                "website_requests": 0, "sheet_writes": 0, "paid_calls": 0,
                "production_acceptance": False}
    proofs = {r[0]: r for r in evidence[1:] if r[1] == "Approved"}
    expected = {}
    for row in history[1:]:
        if row[0] == str(run_id):
            key = "Approved:" + _digest(row[1:4])[:24]
            expected[key] = (proofs[key][3], _stamp(row[7]), row[2])
    if not isinstance(audits, list) or len(audits) > 10000:
        raise ValueError("readback_audit_rows_invalid")
    if audits and audits[0] != list(AUDIT_COLUMNS):
        raise RuntimeError("readback_audit_headers_invalid")
    relevant = {}
    tags = {key: set() for key in expected}
    now = datetime.now(timezone.utc)
    for row in audits[1:]:
        if not isinstance(row, list) or len(row) != len(AUDIT_COLUMNS):
            raise RuntimeError("readback_audit_shape_invalid")
        rid, key, digest, checker, checked, status, raw = row
        if rid != str(run_id) or checker not in CHECKERS:
            continue
        pair = (key, checker)
        if pair in relevant or key not in expected or digest != expected[key][0]:
            raise RuntimeError("readback_audit_binding_invalid")
        if status not in STATUSES or not expected[key][1] <= _stamp(checked) <= now:
            raise RuntimeError("readback_audit_status_invalid")
        if not isinstance(raw, str) or len(raw) > 100000:
            raise RuntimeError("readback_audit_payload_invalid")
        details = json.loads(raw)
        if not isinstance(details, dict) or not details:
            raise RuntimeError("readback_audit_payload_invalid")
        relevant[pair] = status
        if status == "BEVESTIGD":
            tags[key].update(_review_tags(checker, details, expected[key][2]))
    result = {}
    for checker in CHECKERS:
        applicable = goal in SPECIALIST_GOALS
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
    review_counts = dict(Counter(tag for values in tags.values() for tag in values))
    ready = ready and not any(review_counts.get(k) for k in
                              ("NEEDS_EVIDENCE", "TECHNICAL_REVIEW_NOT_PREPARED"))
    # Mutually exclusive routing buckets. A positive observation remains useful
    # even if another applicable audit is incomplete; do not hide that gap.
    work = Counter()
    for key, labels in tags.items():
        missing_evidence = (
            any(relevant.get((key, checker)) != "BEVESTIGD" for checker in CHECKERS)
            or bool(labels & {"NEEDS_EVIDENCE", "TECHNICAL_REVIEW_NOT_PREPARED"}))
        if missing_evidence:
            work["evidence_gap"] += 1
        elif labels & TECHNICAL_ACTIONS:
            work["technical_review"] += 1
        elif labels & FOLLOWUP_ACTIONS:
            work["context_review"] += 1
        else:
            work["no_technical_need_proven"] += 1
    workload = {k: work[k] for k in ("evidence_gap", "technical_review",
                                      "context_review", "no_technical_need_proven")}
    return {"state": "READY" if ready else "PARTIAL", "verified": goal,
            "review_counts": review_counts,
            "review_workload": workload,
            "audit_coverage": result, "website_search": "NOT_RUN",
            "google_profile": "NOT_RUN", "chatgpt_profile": "NOT_RUN",
            "service_review": "CONTROLLER_REQUIRED", "website_requests": 0,
            "sheet_writes": 0, "paid_calls": 0, "production_acceptance": False}


def prepare_hint_summary(rows, registry, run_id, expected_added):
    """Re-use the existing private review selector; no search or private output."""
    from no_website_review import prepare_review
    if type(expected_added) is not int or not 0 <= expected_added <= 25:
        raise ValueError("readback_hint_count_invalid")
    _, summary = prepare_review(rows, registry, run_id, allow_empty=True)
    if summary["hints"] != expected_added:
        raise RuntimeError("readback_hint_count_mismatch")
    return summary


def main():
    try:
        from fast_website_evidence import _read
        from private_candidate_handoff import SHEET_ID
        from registry_readonly import authorized_session, load_discovery_snapshot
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
        # A fresh snapshot for this stage only, shared with the hint review.
        registry, history = load_discovery_snapshot(session=conn, current_run=run_id)
        evidence = _read(conn, "WebsiteEvidence!A1:N2200")
        audits = []
        specialist_results = (os.environ.get("RESULT_TECHNICAL_SEO"),
                              os.environ.get("RESULT_UX_BOOKING"))
        if any(result not in ("success", "failure", "cancelled", "skipped")
               for result in specialist_results):
            raise RuntimeError("readback_specialist_result_invalid")
        if goal not in SPECIALIST_GOALS and specialist_results != ("skipped", "skipped"):
            raise RuntimeError("readback_specialist_scope_invalid")
        # No audit table request on a research-only run.
        specialist_attempted = specialist_results != ("skipped", "skipped")
        if goal in SPECIALIST_GOALS and specialist_attempted:
            response = conn.get(base + "/values/" + quote("OpportunityAudits!A1:G10000", safe=""), timeout=35)
            if response.status_code != 200:
                raise RuntimeError("readback_audit_unavailable")
            audits = response.json().get("values", [])
        receipt = coverage(history, evidence, audits, run_id, goal,
                           specialist_attempted=specialist_attempted)
        # Same existing register, same read-only credential, no new provider.
        # The optional hint step is explicitly partial if its append was uncertain.
        hint_result = os.environ.get("RESULT_NO_WEBSITE_HINTS", "")
        if hint_result in {"success", "partial"}:
            from no_website_priority import _read as read_tab
            try:
                receipt["website_hint_review"] = prepare_hint_summary(
                    read_tab(conn, base, "NoWebsiteHints!A1:H10000"),
                    registry, run_id,
                    int(os.environ.get("EXPECTED_NO_WEBSITE_ADDED", "")))
                receipt["website_hint_review"]["state"] = (
                    "PARTIAL" if hint_result == "partial" else "READY")
                if hint_result == "partial":
                    receipt["state"] = "PARTIAL"
            except Exception as exc:
                receipt["website_hint_review"] = {
                    "state": "BLOCKED",
                    "diagnostic": _safe_diagnostic(exc, "HINT_")}
                receipt["state"] = "PARTIAL"
        else:
            receipt["website_hint_review"] = {"state": "NOT_RUN"}
            receipt["state"] = "PARTIAL"
        # Print aggregate counts only. Never serialize private records or errors.
        fields = summary_output_fields(receipt["review_workload"],
                                       receipt["website_hint_review"], goal, receipt["state"])
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as stream:
                for key, value in fields.items():
                    stream.write(key + "=" + value + "\n")
        print("PRIVATE_PREPARATION_READBACK=" + json.dumps(receipt, sort_keys=True, separators=(",", ":")))
        return 0
    except Exception as exc:
        print("PRIVATE_PREPARATION_READBACK=BLOCKED diagnostic=" +
              _safe_diagnostic(exc, "READBACK_"))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
