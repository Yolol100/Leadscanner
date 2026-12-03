"""One owner-authorized, read-only specialist rehearsal on existing proof.

No discovery, Sheets writer, mail, profile lookup, target override or public
identity output. Production specialist jobs stay disabled.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess

MODE = "CHECK_SPECIALISTS"


def choose_record(approved, history, evidence, suppressions):
    from registry_readonly import validate_approved_snapshot
    from lead_batch_technical import select_verified
    from lead_audit_handoff import _digest
    from dedupe_preflight import match_candidate

    validate_approved_snapshot(approved, history)
    if len(approved) < 2 or len(suppressions) < 2:
        raise RuntimeError("canary_source_empty")
    runs = {r[0] for r in approved[1:]}
    if len(runs) != 1:
        raise RuntimeError("canary_mixed_snapshot")
    run_id = next(iter(runs))
    cohorts = {}
    for number, row in enumerate(history[1:], 2):
        cohorts.setdefault(row[0], []).append((number, row))

    def corporate(row):
        # Preserve the original narrow B.V. name gate for this rehearsal.
        return bool(re.search(r"\bB\.?\s?V\.?(?:\s|$)", row[1], re.I))

    def choose_from(cohort_id, source_rows):
        cohort = cohorts.get(cohort_id, [])
        proofs = {r["record_key"]: r for r in
                  select_verified(history, evidence, cohort_id, len(cohort))}
        for row in source_rows:
            if not corporate(row):
                continue
            matches = [(i, r) for i, r in cohort if r[:5] == row[:5]]
            if len(matches) != 1:
                raise RuntimeError("canary_identity_mismatch")
            own_row, _ = matches[0]
            own = [s for s in suppressions if s.get("source") == "LeadHistory"
                   and s.get("row_number") == own_row
                   and s.get("first_seen_run") == cohort_id
                   and s.get("status") == "verified_lead"]
            if len(own) != 1:
                raise RuntimeError("canary_history_missing")
            other = [s for s in suppressions if s is not own[0]]
            if match_candidate(dict(company=row[1], website=row[2], email=row[3],
                                    official_url=row[4]), other):
                continue
            key = "Approved:" + _digest(row[1:4])[:24]
            if key not in proofs or proofs[key]["url"] != row[2]:
                raise RuntimeError("canary_proof_mismatch")
            return proofs[key]
        return None

    # Validate the current Approved cohort even when it has no eligible B.V.
    record = choose_from(run_id, approved[1:])
    if record is not None:
        return record

    # Approved is a rolling view, not the only durable verified source.
    # Historical cohorts are eligible only with complete existing exact
    # website proof and the same corporate and suppression gates. No new
    # leads, no fabricated Approved rows, no exception-based bypass.
    confirmed = {tuple(r[4:7]) + (r[8],) for r in evidence[1:]
                 if len(r) == 14 and r[1] == "Approved"
                 and r[12] in {"verified_with_detail", "verified_activity_only"}}
    for cohort_id, cohort in reversed(list(cohorts.items())):
        if (cohort_id == run_id or not re.fullmatch(r"[0-9]{1,20}", cohort_id)
                or not 1 <= len(cohort) <= 1000):
            continue
        rows = [r for _, r in cohort]
        if not any(corporate(r) for r in rows):
            continue
        if any(r[5] != "verified_lead" or tuple(r[1:5]) not in confirmed for r in rows):
            continue
        record = choose_from(cohort_id, rows)
        if record is not None:
            return record
    raise RuntimeError("canary_no_eligible_record")


def rehearse(load, inspect, robots, browser, merge, review):
    record = load()
    seo, facts = inspect(record["url"])
    ux = "NOT_RUN"
    if seo == "BEVESTIGD" and "NEEDS_EVIDENCE" not in review(seo, facts):
        reason = robots(record["url"])
        ready = [{"key": record["record_key"], "url": record["url"]}] if reason is None else []
        results = browser(ready) if ready else []
        combined = merge([record], [reason], results)
        if len(combined) != 1 or combined[0][0] != record["record_key"]:
            raise RuntimeError("canary_browser_binding")
        _, ux, data = combined[0]
        if ux == "BEVESTIGD" and (data.get("inspected") != "homepage_only_mobile_and_desktop"
                or any(data.get("viewports", {}).get(v, {}).get("observed") is not True
                       for v in ("mobile", "desktop"))):
            ux = "NIET_VERIFIEERBAAR"
    elif seo == "BEVESTIGD":
        seo = "NIET_VERIFIEERBAAR"
    if load() != record:
        raise RuntimeError("canary_source_changed")
    allowed = {"BEVESTIGD", "NIET_VERIFIEERBAAR", "NOT_RUN"}
    if seo not in allowed or ux not in allowed:
        raise RuntimeError("canary_status_invalid")
    return seo, ux


def run_for_owner(event):
    from leads_chat_command import validate
    if (validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")) != MODE
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("canary_owner_gate")
    from registry_readonly import authorized_session, load_discovery_suppressions
    from approved_handoff import _read_history
    from fast_website_evidence import _read
    from private_candidate_handoff import SHEET_ID
    from lead_batch_technical import inspect_site, technical_review, _get
    from lead_batch_design import robots_gate, merge_reports

    conn = authorized_session()  # spreadsheets.readonly only
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID

    def load():
        return choose_record(_get(conn, base, "Approved!A1:I101"),
                             _read_history(conn, base),
                             _read(conn, "WebsiteEvidence!A1:N2200"),
                             load_discovery_suppressions(session=conn))

    def browser(batch):
        script = Path(os.environ["GITHUB_WORKSPACE"]) / "designchecker/scripts/lead-batch-dom.mjs"
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")
               if k in os.environ}
        result = subprocess.run(["node", str(script)], input=json.dumps(batch),
                                env=env, capture_output=True, text=True, timeout=180, check=False)
        if result.returncode != 0:
            raise RuntimeError("canary_browser_failed")
        return json.loads(result.stdout)["results"]

    try:
        seo, ux = rehearse(load, inspect_site, robots_gate, browser, merge_reports, technical_review)
    except RuntimeError as exc:
        allowed_reasons = {"canary_no_eligible_record", "canary_source_empty",
                           "canary_mixed_snapshot", "canary_identity_mismatch",
                           "canary_history_missing", "canary_proof_mismatch",
                           "canary_source_changed", "canary_browser_failed",
                           "canary_browser_binding", "canary_status_invalid"}
        reason = str(exc) if str(exc) in allowed_reasons else "private_gate_failed"
        print("SPECIALIST_CANARY=BLOCKED reason=" + reason +
              " private_writes=0 profile_checks=NOT_RUN paid_calls=0")
        raise
    # Fixed values only: never print a site, record key, private payload or exception.
    print("SPECIALIST_CANARY source_readback=PASS sample=1 seo=" + seo + " ux=" + ux +
          " private_writes=0 profile_checks=NOT_RUN paid_calls=0")
    if (seo, ux) != ("BEVESTIGD", "BEVESTIGD"):
        raise RuntimeError("canary_not_confirmed")
