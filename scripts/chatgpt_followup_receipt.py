"""Anonymous continuation receipt for the existing owner-requested lead run.

No provider, credentials, prospect data, Sheets writes or new lead trigger.
A receipt is a routing hint, not independent private readback or release proof.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

from leads_chat_command import requested_goal, specialists_requested, validate

STAGES = ("execute", "no_website_hints", "technical_seo", "ux_booking", "private_readback")
RESULTS = frozenset({"success", "failure", "cancelled", "skipped"})
SPECIALIST_GOALS = frozenset({15, 100, 200, 300})


WORKLOAD_KEYS = ("evidence_gap", "technical_review", "context_review",
                 "no_technical_need_proven")
HINT_KEYS = ("hints", "suppressed", "ready")


def validate_summary(workload, hints, goal, readback):
    """Accept only anonymous, exact counts and closed status values."""
    if (type(goal) is not int or not 1 <= goal <= 1000
            or readback not in {"READY", "PARTIAL"}
            or not isinstance(workload, dict) or set(workload) != set(WORKLOAD_KEYS)
            or any(type(n) is not int or not 0 <= n <= goal for n in workload.values())
            or sum(workload.values()) != goal):
        raise ValueError("handoff_workload_invalid")
    if not isinstance(hints, dict):
        raise ValueError("handoff_hint_review_invalid")
    if hints.get("state") in {"READY", "PARTIAL"}:
        if (set(hints) != {"state", *HINT_KEYS} or
                any(type(hints[k]) is not int or not 0 <= hints[k] <= 25
                    for k in HINT_KEYS) or
                hints["ready"] + hints["suppressed"] != hints["hints"]):
            raise ValueError("handoff_hint_review_invalid")
    elif set(hints) != {"state"} or hints["state"] not in {"BLOCKED", "NOT_RUN"}:
        raise ValueError("handoff_hint_review_invalid")
    if readback == "READY" and (workload["evidence_gap"] or hints["state"] != "READY"):
        raise ValueError("handoff_preparation_conflict")


def summary_output_fields(workload, hints, goal, readback):
    # No arbitrary strings, JSON blobs, secrets or identity fields leave the
    # readback job. Never disable or work around GitHub's secret masking.
    validate_summary(workload, hints, goal, readback)
    fields = {"state": readback}
    fields.update(("review_" + k, str(workload[k])) for k in WORKLOAD_KEYS)
    fields["hint_state"] = hints["state"]
    if hints["state"] in {"READY", "PARTIAL"}:
        fields.update(("hint_" + k, str(hints[k])) for k in HINT_KEYS)
    return fields


def _count(value):
    if not isinstance(value, str) or not re.fullmatch(r"0|[1-9][0-9]{0,3}", value):
        raise ValueError("handoff_count_invalid")
    return int(value)


def preparation_summary(env, goal, readback):
    workload = {k: _count(env.get("PRIVATE_REVIEW_" + k.upper(), ""))
                for k in WORKLOAD_KEYS}
    hints = {"state": env.get("PRIVATE_HINT_STATE", "")}
    if hints["state"] in {"READY", "PARTIAL"}:
        hints.update((k, _count(env.get("PRIVATE_HINT_" + k.upper(), "")))
                     for k in HINT_KEYS)
    elif any(env.get("PRIVATE_HINT_" + k.upper(), "") != "" for k in HINT_KEYS):
        raise ValueError("handoff_hint_review_invalid")
    validate_summary(workload, hints, goal, readback)
    eligible = goal in SPECIALIST_GOALS
    audit_skipped = (env.get("RESULT_TECHNICAL_SEO") == "skipped" and
                     env.get("RESULT_UX_BOOKING") == "skipped")
    if (not eligible or audit_skipped) and (workload["evidence_gap"] != goal or readback != "PARTIAL"):
        raise ValueError("handoff_unperformed_audit_claim")
    return {"review_workload": workload, "website_hint_review": hints,
            "technical_evidence_source": "OpportunityAudits" if eligible and not audit_skipped else "NOT_RUN",
            "activity_evidence_source": "WebsiteEvidence",
            "website_hint_source": "NoWebsiteHints",
            "reuse_existing_evidence": True,
            "profile_review": "AUTHORIZED_SOURCE_REQUIRED",
            "commercial_selection": "CONTROLLER_REQUIRED"}


def build_receipt(event, env):
    mode = validate(event, event_name=env.get("GITHUB_EVENT_NAME", ""))
    goal = requested_goal(mode)
    run_id, sha = env.get("GITHUB_RUN_ID", ""), env.get("GITHUB_SHA", "")
    attempt = env.get("GITHUB_RUN_ATTEMPT", "")
    if (goal is None or not re.fullmatch(r"[1-9][0-9]{0,19}", run_id)
            or not re.fullmatch(r"[0-9a-f]{40}", sha)
            or not re.fullmatch(r"[1-9][0-9]{0,8}", attempt)):
        raise ValueError("handoff_identity_invalid")
    results = {k: env.get("RESULT_" + k.upper(), "") for k in STAGES}
    if any(v not in (RESULTS | {"partial"} if k == "no_website_hints" else RESULTS)
           for k, v in results.items()):
        raise ValueError("handoff_stage_invalid")
    ready = (attempt == "1" and results["execute"] == "success"
             and env.get("VERIFIED_BATCH_READY") == "true"
             and env.get("VERIFIED_BATCH_GOAL") == str(goal))
    readback = env.get("PRIVATE_READBACK_STATE", "")
    if readback not in {"", "READY", "PARTIAL"}:
        raise ValueError("handoff_private_readback_invalid")
    verified_readback = results["private_readback"] == "success" and readback in {"READY", "PARTIAL"}
    preparation = preparation_summary(env, goal, readback) if ready and verified_readback else None
    eligible = specialists_requested(mode)
    if ready and not eligible and any(results[k] != "skipped"
                                     for k in ("technical_seo", "ux_booking")):
        raise ValueError("handoff_specialist_scope_invalid")
    complete_audits = (
        eligible and verified_readback and readback == "READY"
        and results["no_website_hints"] == "success"
        and results["technical_seo"] == "success"
        and results["ux_booking"] == "success")
    return {
        "schema": "chatgpt-continuation-v2",
        "preparation": preparation,
        "workflow_id": "lead-run-" + run_id,
        "run_id": run_id,
        "repository_sha": sha,
        "run_attempt": int(attempt),
        "requested_goal": goal,
        "job_results": results,
        "seo_applicable": eligible,
        "ux_applicable": eligible,
        "verified_lead_batch": "COMPLETE" if ready and verified_readback else "NOT_CONFIRMED",
        "private_preparation_readback": readback if verified_readback else "NOT_CONFIRMED",
        "handoff_state": ("READY" if complete_audits else "PARTIAL") if ready and verified_readback else "BLOCKED",
        "next_action": "READBACK_AND_CONTINUE" if ready and verified_readback else "RECONCILE_EXISTING_RUN",
        "return_to": "webactueel-workflow",
        "private_readback_required": True,
        "fresh_suppression_required": True,
        "website_search": "NOT_RUN",
        "google_profile": "NOT_RUN",
        "chatgpt_profile": "NOT_RUN",
        "service_review": "NOT_RUN",
        "external_provider_calls": 0,
        "automatic_chatgpt_wakeup": False,
        "production_acceptance": False,
    }


def main():
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text("utf-8"))
        receipt = build_receipt(event, os.environ)
        print("CHATGPT_CONTINUATION=" + json.dumps(receipt, sort_keys=True,
                                                    separators=(",", ":")))
        # A blocked/partial receipt is useful metadata, not a successful
        # specialist check. Existing job failures remain visible in GitHub.
        return 0
    except Exception:
        print("CHATGPT_CONTINUATION=BLOCKED invalid_receipt")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
