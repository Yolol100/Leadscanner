"""One-time owner-authorized recovery of missing per-record UX retest evidence.

The previous aggregate-only receipt cannot identify its two successes. This
separate observation of the original five gaps does not reconstruct those
outcomes. Append to the existing private audit table; preserve old evidence.
"""
from collections import Counter
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import re
import subprocess

from lead_audit_handoff import AUDIT_COLUMNS
from private_preparation_readback import _review_tags
from specialist_ux_gap_retest import RUN_ID, UX, STATUSES, select_targets, retest

MODE = "CAPTURE_UX_EVIDENCE_" + RUN_ID
CHECKER = "design-ux-retest-" + RUN_ID + "-v1"
PRIOR_AGGREGATE_RUN = "47283025302"
EARLIEST = datetime.fromisoformat("2026-12-04T06:41:39+00:00")
GATE_REASONS = {"historical_suppression", "invalid_official_url",
                "robots_cross_origin", "robots_unavailable", "robots_disallowed"}
BROWSER_REASONS = {"invalid_official_url", "dns_or_public_url_unavailable",
                   "http_or_cross_origin", "challenge", "browser_runtime_unavailable",
                   "browser_observation_unavailable", "both_viewports_not_observed"}


def _timestamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None or not EARLIEST <= result <= datetime.now(timezone.utc):
        raise RuntimeError("ux_evidence_timestamp_invalid")
    return result


def _reason(record, status, facts):
    if not isinstance(facts, dict) or status not in STATUSES:
        raise RuntimeError("ux_evidence_status_invalid")
    if facts.get("paid_ahrefs_units", 0) != 0:
        raise RuntimeError("ux_evidence_paid_api_invalid")
    if record["suppressed"] and status != "NOT_RUN":
        raise RuntimeError("ux_evidence_suppressed_result")
    if status == "BEVESTIGD":
        _review_tags(UX, facts, record["url"])
        return "both_viewports_observed"
    reason = facts.get("reason")
    if (not isinstance(reason, str) or
            reason not in (GATE_REASONS if status == "NOT_RUN" else BROWSER_REASONS)):
        raise RuntimeError("ux_evidence_unknown_reason")
    return reason


def _audit_index(audits):
    if (not isinstance(audits, list) or not audits or len(audits) > 10000
            or audits[0] != list(AUDIT_COLUMNS)):
        raise RuntimeError("ux_evidence_audit_schema_invalid")
    result = {}
    for row in audits[1:]:
        if (not isinstance(row, list) or len(row) != len(AUDIT_COLUMNS)
                or any(not isinstance(x, str) or not x for x in row)):
            raise RuntimeError("ux_evidence_audit_row_invalid")
        key = (row[0], row[1], row[3])
        if key in result:
            raise RuntimeError("ux_evidence_duplicate_audit")
        result[key] = row
    return result


def _records_index(records):
    result = {r["record_key"]: r for r in records}
    if len(records) != 5 or len(result) != 5:
        raise RuntimeError("ux_evidence_scope_invalid")
    return result


def _run_id(value):
    if (not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value)
            or value in {RUN_ID, PRIOR_AGGREGATE_RUN}):
        raise RuntimeError("ux_evidence_run_invalid")
    return value


def evidence_rows(records, combined, run_id, checked_at):
    _run_id(run_id)
    _timestamp(checked_at)
    expected = _records_index(records)
    if len(combined) != 5 or [r[0] for r in combined] != [r["record_key"] for r in records]:
        raise RuntimeError("ux_evidence_binding_invalid")
    rows = []
    for key, status, facts in combined:
        record = expected[key]
        reason = _reason(record, status, facts)
        payload = dict(source_run=RUN_ID, previous_aggregate_run=PRIOR_AGGREGATE_RUN,
                       source_snapshot=record["snapshot"], reason=reason,
                       observations=facts)
        rows.append([run_id, key, record["source_sha256"], CHECKER,
                     checked_at, status, json.dumps(payload, sort_keys=True,
                     ensure_ascii=True, separators=(",", ":"))])
    return rows


def read_private_evidence(records, audits, run_id):
    """Exact five-row receipt; returns anonymous counts and private remaining targets.

    This function can be reused by a future owner-approved gap-only route.
    A later suppression change does not erase an earlier observation, but
    the returned targets carry the CURRENT suppression state.
    """
    _run_id(run_id)
    expected = _records_index(records)
    indexed = _audit_index(audits)
    relevant = [r for r in indexed.values() if r[3] == CHECKER]
    if (len(relevant) != 5 or {r[0] for r in relevant} != {run_id}
            or {r[1] for r in relevant} != set(expected)):
        raise RuntimeError("ux_evidence_readback_incomplete")
    counts, reasons = Counter(), Counter()
    pending = []
    for row in relevant:
        _, key, digest, _, stamp, status, raw = row
        record = expected[key]
        _timestamp(stamp)
        data = json.loads(raw)
        if (not isinstance(data, dict) or set(data) != {
                "source_run", "previous_aggregate_run", "source_snapshot", "reason", "observations"}
                or data["source_run"] != RUN_ID
                or data["previous_aggregate_run"] != PRIOR_AGGREGATE_RUN
                or data["source_snapshot"] != record["snapshot"]
                or digest != record["source_sha256"]):
            raise RuntimeError("ux_evidence_readback_binding")
        # Observation is historical; current suppressions are carried separately.
        historical = dict(record, suppressed=(data["reason"] == "historical_suppression"))
        if data["reason"] != _reason(historical, status, data["observations"]):
            raise RuntimeError("ux_evidence_readback_reason")
        counts[status] += 1
        if status != "BEVESTIGD":
            reasons[data["reason"]] += 1
            pending.append(dict(record, last_status=status, last_reason=data["reason"]))
    return dict(counts), dict(reasons), pending


def capture(load, robots, browser, merge, store, run_id, *, capacity):
    """One bounded observation, immutable append, exact independent readback."""
    _run_id(run_id)
    original = load()
    records, audits = original
    _records_index(records)
    indexed = _audit_index(audits)
    if (type(capacity) is not int or not len(audits) + 5 <= capacity <= 10000
            or any(r[0] == run_id or r[3] == CHECKER for r in indexed.values())):
        raise RuntimeError("ux_evidence_replay_or_capacity")
    captured = []

    def locked_load():
        if load() != original:
            raise RuntimeError("ux_evidence_source_changed")
        return records

    def capture_merge(items, gated, observed):
        result = merge(items, gated, observed)
        captured.extend(result)
        return result

    counts = retest(locked_load, robots, browser, capture_merge)
    rows = evidence_rows(records, captured, run_id, datetime.now(timezone.utc).isoformat())
    # No public identifiers or raw observations. Only the existing table is written.
    locked_load()
    try:
        store(rows)
    except Exception:
        # An uncertain write is read back once, never automatically retried.
        pass
    after_records, after_audits = load()
    if after_records != records or after_audits != audits + rows:
        raise RuntimeError("ux_evidence_append_unconfirmed")
    read_counts, reasons, pending = read_private_evidence(after_records, after_audits, run_id)
    if counts != read_counts or sum(read_counts.values()) != 5:
        raise RuntimeError("ux_evidence_count_mismatch")
    return dict(source_run=RUN_ID, prior_aggregate_run=PRIOR_AGGREGATE_RUN,
                scope=5, totals=read_counts, reasons=reasons, remaining=len(pending),
                current_confirmed=95 + read_counts.get("BEVESTIGD", 0),
                stored_rows=5, private_readback="PASS", permanent_lead_writes=0,
                paid_calls=0, discovery_calls=0, profile_checks="NOT_RUN",
                production_acceptance=False)


def run_for_owner(event):
    from leads_chat_command import validate
    if (validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")) != MODE
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("ux_evidence_owner_gate")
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
        script = Path(os.environ["GITHUB_WORKSPACE"]) / "designchecker/scripts/lead-batch-dom.mjs"
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")
               if k in os.environ}
        result = subprocess.run(["node", str(script)], input=json.dumps(batch),
                                env=env, capture_output=True, text=True, timeout=180, check=False)
        if result.returncode:
            raise RuntimeError("ux_evidence_browser_failed")
        return json.loads(result.stdout)["results"]

    def store(rows):
        with authorized_writer() as writer:
            return store_private_evidence(writer, base, rows)

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        capacity = private_grid_capacity(conn, base, {"OpportunityAudits": (10000, 7)})["OpportunityAudits"]
        receipt = capture(load, robots_gate, browser, merge_reports, store, run_id,
                          capacity=capacity)
    print("UX_PRIVATE_EVIDENCE=" + json.dumps(receipt, sort_keys=True, separators=(",", ":")))
