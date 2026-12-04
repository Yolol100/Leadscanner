"""Final bounded diagnosis of the two source-bound, unresolved UX records.

No discovery, new lead, original evidence mutation, access bypass or repeated
attempt after this observation. Only append two private audit evidence rows.
"""
from collections import Counter
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import subprocess

from specialist_ux_gap_retest import RUN_ID, UX, select_targets
from specialist_ux_gap_evidence import (
    _audit_index, _run_id, _timestamp, read_private_evidence,
    GATE_REASONS, BROWSER_REASONS
)
from private_preparation_readback import _review_tags

MODE = "FINAL_UX_DIAG_" + RUN_ID
RECOVERY_RUN = "47286570807"
CHECKER = "design-ux-final-" + RUN_ID + "-v1"
DESIGN_PIN = "291294c0fd80e1f282ec6f2cbbe58565e3fac65b"
NAVIGATION_REASONS = {
    "browser_no_response", "http_401", "http_403", "http_429", "http_4xx",
    "http_5xx", "http_other_status", "cross_origin",
    "final_url_query_or_fragment", "final_url_invalid"
}
REASONS = (BROWSER_REASONS - {"http_or_cross_origin"}) | NAVIGATION_REASONS


def select_remaining(records, audits):
    counts, reasons, pending = read_private_evidence(records, audits, RECOVERY_RUN)
    if (counts != {"BEVESTIGD": 3, "NIET_VERIFIEERBAAR": 2}
            or reasons != {"http_or_cross_origin": 2}
            or len(pending) != 2):
        raise RuntimeError("final_ux_prior_evidence_mismatch")
    return pending


def reason_for(record, status, facts, gate):
    if not isinstance(facts, dict) or facts.get("paid_ahrefs_units", 0) != 0:
        raise RuntimeError("final_ux_payload_invalid")
    if gate is not None:
        if gate not in GATE_REASONS or status != "NOT_RUN" or facts.get("reason") != gate:
            raise RuntimeError("final_ux_gate_mismatch")
        return gate
    if record["suppressed"]:
        raise RuntimeError("final_ux_suppression_mismatch")
    if status == "BEVESTIGD":
        _review_tags(UX, facts, record["url"])
        return "both_viewports_observed"
    if status != "NIET_VERIFIEERBAAR" or facts.get("reason") not in REASONS:
        raise RuntimeError("final_ux_reason_invalid")
    return facts["reason"]


def diagnose(load, robots, browser, merge, store, run_id, *, capacity):
    _run_id(run_id)
    if run_id == RECOVERY_RUN:
        raise RuntimeError("final_ux_run_invalid")
    original = load()
    records, audits = original
    pending = select_remaining(records, audits)
    indexed = _audit_index(audits)
    if (type(capacity) is not int or not len(audits)+2 <= capacity <= 10000
            or any(r[0] == run_id or r[3] == CHECKER for r in indexed.values())):
        raise RuntimeError("final_ux_replay_or_capacity")

    def locked_load():
        if load() != original:
            raise RuntimeError("final_ux_source_changed")

    locked_load()
    gated = ["historical_suppression" if r["suppressed"] else robots(r["url"])
             for r in pending]
    if any(g is not None and g not in GATE_REASONS for g in gated):
        raise RuntimeError("final_ux_unknown_gate")
    ready = [{"key": r["record_key"], "url": r["url"]}
             for r, gate in zip(pending, gated) if gate is None]
    locked_load()
    observed = browser(ready) if ready else []
    combined = merge(pending, gated, observed)
    if ([r[0] for r in combined] != [r["record_key"] for r in pending]
            or len(combined) != 2):
        raise RuntimeError("final_ux_binding_invalid")
    rows = []
    counts, failures = Counter(), Counter()
    stamp = datetime.now(timezone.utc).isoformat()
    _timestamp(stamp)
    for record, (key, status, facts), gate in zip(pending, combined, gated):
        reason = reason_for(record, status, facts, gate)
        counts[status] += 1
        if status != "BEVESTIGD":
            failures[reason] += 1
        payload = dict(source_run=RUN_ID, recovery_run=RECOVERY_RUN,
                       source_snapshot=record["snapshot"], reason=reason,
                       observations=facts)
        rows.append([run_id, key, record["source_sha256"], CHECKER, stamp,
                     status, json.dumps(payload, sort_keys=True,
                                        ensure_ascii=True, separators=(",", ":"))])
    locked_load()
    try:
        store(rows)
    except Exception:
        # Never retry an uncertain append; exact readback is the oracle.
        pass
    after_records, after_audits = load()
    if after_records != records or after_audits != audits + rows:
        raise RuntimeError("final_ux_append_unconfirmed")
    # Bind the original recovery cohort again after the append.
    if select_remaining(after_records, after_audits) != pending:
        raise RuntimeError("final_ux_readback_binding")
    confirmed = counts.get("BEVESTIGD", 0)
    return dict(source_run=RUN_ID, recovery_run=RECOVERY_RUN, scope=2,
                totals=dict(counts), reasons=dict(failures), remaining=2-confirmed,
                current_confirmed=98+confirmed, stored_rows=2, private_readback="PASS",
                closure="COMPLETE" if confirmed == 2 else "EXTERNAL_OR_ACCESS_GAPS",
                discovery_calls=0, paid_calls=0, permanent_lead_writes=0,
                profile_checks="NOT_RUN", production_acceptance=False)


def run_for_owner(event):
    from leads_chat_command import validate
    if (validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")) != MODE
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("final_ux_owner_gate")
    run_id = _run_id(os.environ.get("GITHUB_RUN_ID", ""))
    from registry_readonly import authorized_session, load_discovery_snapshot
    from fast_website_evidence import _read
    from lead_audit_handoff import private_grid_capacity
    from private_candidate_handoff import SHEET_ID, authorized_writer
    from lead_batch_design import robots_gate, merge_reports
    from lead_batch_technical import store_private_evidence

    conn = authorized_session()
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID

    def load():
        suppressions, history = load_discovery_snapshot(session=conn)
        evidence = _read(conn, "WebsiteEvidence!A1:N2200")
        audits = _read(conn, "OpportunityAudits!A1:G10000")
        return select_targets(history, evidence, audits, suppressions), audits

    def browser(batch):
        folder = Path(os.environ["GITHUB_WORKSPACE"]) / "designchecker"
        script = folder / "scripts/lead-batch-dom.mjs"
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")
               if k in os.environ}
        pin = subprocess.run(["git", "-C", str(folder), "rev-parse", "HEAD"],
                             env=env, capture_output=True, text=True, timeout=10)
        if pin.returncode != 0 or pin.stdout.strip() != DESIGN_PIN:
            raise RuntimeError("final_ux_design_pin_invalid")
        result = subprocess.run(["node", str(script), "--diagnose-navigation"],
                                input=json.dumps(batch), env=env, capture_output=True,
                                text=True, timeout=180, check=False)
        if result.returncode:
            raise RuntimeError("final_ux_browser_failed")
        return json.loads(result.stdout)["results"]

    def store(rows):
        with authorized_writer() as writer:
            return store_private_evidence(writer, base, rows)

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        capacity = private_grid_capacity(conn, base, {"OpportunityAudits": (10000, 7)})["OpportunityAudits"]
        result = diagnose(load, robots_gate, browser, merge_reports, store, run_id,
                          capacity=capacity)
    print("FINAL_UX_DIAGNOSTIC=" + json.dumps(result, sort_keys=True, separators=(",", ":")))
