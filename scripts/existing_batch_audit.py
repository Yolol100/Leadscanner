"""Owner-requested specialist follow-up on an exact previously verified cohort.

Reuse pinned specialist implementations and append-only audit storage. No
discovery, outreach, new providers, private identities in logs or blind retry.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import time

from lead_audit_handoff import AUDIT_COLUMNS, _digest
from private_preparation_readback import coverage, CHECKERS, STATUSES
from dedupe_preflight import match_candidate

SEO, UX = CHECKERS
BATCH_SIZE = 10


def select_pending(history, evidence, audits, suppressions, source_run, goal):
    """Bind the exact old cohort, validate stored evidence, exclude used leads."""
    summary = coverage(history, evidence, audits, source_run, goal)
    if not audits or audits[0] != list(AUDIT_COLUMNS) or len(suppressions) < 2:
        raise RuntimeError("existing_audit_source_invalid")
    indexed = {}
    for row in audits[1:]:
        if (not isinstance(row, list) or len(row) != len(AUDIT_COLUMNS)
                or any(not isinstance(v, str) or not v for v in row)):
            raise RuntimeError("existing_audit_row_invalid")
        key = (row[0], row[1], row[3])
        if key in indexed:
            raise RuntimeError("existing_audit_duplicate")
        indexed[key] = row
    proofs = {row[0]: row for row in evidence[1:] if row[1] == "Approved"}
    cohort, records = [], []
    suppressed = 0
    for number, row in enumerate(history[1:], 2):
        if row[0] != source_run:
            continue
        key = "Approved:" + _digest(row[1:4])[:24]
        proof = proofs[key]
        cohort.append((row, proof))
        own = [s for s in suppressions if s.get("source") == "LeadHistory"
               and s.get("row_number") == number and s.get("first_seen_run") == source_run
               and s.get("status") == "verified_lead"]
        if len(own) != 1:
            raise RuntimeError("existing_audit_history_binding")
        blocked = match_candidate(dict(company=row[1], website=row[2],
                    email=row[3], official_url=row[4]),
                    [s for s in suppressions if s is not own[0]])
        if blocked:
            suppressed += 1
            continue
        missing = tuple(c for c in CHECKERS if (source_run, key, c) not in indexed)
        if missing:
            seo_row = indexed.get((source_run, key, SEO))
            records.append(dict(record_key=key, source_sha256=proof[3], url=row[2],
                                missing=missing,
                                seo_confirmed=bool(seo_row and seo_row[5] == "BEVESTIGD")))
    return dict(cohort=_digest(cohort), records=records, suppressed=suppressed,
                summary=summary, audit_digest=_digest(audits),
                audit_rows=len(audits), source=(history, evidence, audits, source_run, goal))


def observe(records, source_run, seo_probe, robots, browser, merge):
    """Inspect only missing observations; don't bypass a failed SEO/robots gate."""
    def seo_one(record):
        if SEO not in record["missing"]:
            return None
        result = seo_probe(record["url"])
        if result[0] not in STATUSES or not isinstance(result[1], dict):
            raise RuntimeError("existing_audit_probe_invalid")
        return result

    with ThreadPoolExecutor(max_workers=4) as pool:
        seo_results = list(pool.map(seo_one, records))
    ux_records, reasons = [], []
    for record, result in zip(records, seo_results):
        if UX in record["missing"]:
            ux_records.append(record)
            confirmed = (result[0] == "BEVESTIGD" if result is not None
                         else record["seo_confirmed"])
            reasons.append(robots(record["url"]) if confirmed else "seo_not_confirmed")
    ready = [{"key": r["record_key"], "url": r["url"]}
             for r, reason in zip(ux_records, reasons) if reason is None]
    ux_results = merge(ux_records, reasons, browser(ready) if ready else [])
    if len(ux_results) != len(ux_records):
        raise RuntimeError("existing_audit_browser_incomplete")
    rows = []
    stamp = datetime.now(timezone.utc).isoformat()
    def add(record, checker, status, facts):
        if status not in STATUSES or not isinstance(facts, dict) or not facts:
            raise RuntimeError("existing_audit_result_invalid")
        rows.append([source_run, record["record_key"], record["source_sha256"],
                     checker, stamp, status, json.dumps(facts, ensure_ascii=True,
                     sort_keys=True, separators=(",", ":"))])
    for record, result in zip(records, seo_results):
        if result is not None:
            add(record, SEO, *result)
    for record, (key, status, facts) in zip(ux_records, ux_results):
        if key != record["record_key"]:
            raise RuntimeError("existing_audit_browser_binding")
        add(record, UX, status, facts)
    if len(rows) != sum(len(r["missing"]) for r in records):
        raise RuntimeError("existing_audit_count_mismatch")
    return rows


def audit(load, observe_batch, append, capacity):
    """One bounded pass; exact readback before/after each append. No replays."""
    state = load()
    cohort = state["cohort"]
    added = 0
    initial_pending = sum(len(r["missing"]) for r in state["records"])
    # Preflight all necessary rows before the first website observation.
    if initial_pending:
        capacity(state["audit_rows"] + initial_pending)
    for _ in range((len(state["records"]) + BATCH_SIZE - 1) // BATCH_SIZE):
        if not state["records"]:
            break
        batch = state["records"][:BATCH_SIZE]
        proposals = observe_batch(batch)
        current = load()
        if current != state:
            raise RuntimeError("existing_audit_source_changed")
        history, evidence, audits, source_run, goal = current["source"]
        expected_pairs = {(r["record_key"], r["source_sha256"], checker)
                          for r in batch for checker in r["missing"]}
        if (len(proposals) != len(expected_pairs) or any(r[0] != source_run for r in proposals)
                or {(r[1], r[2], r[3]) for r in proposals} != expected_pairs):
            raise RuntimeError("existing_audit_proposal_binding")
        coverage(history, evidence, audits + proposals, source_run, goal)
        if append(proposals) != len(proposals):
            raise RuntimeError("existing_audit_append_mismatch")
        added += len(proposals)
        previous = state
        state = load()
        if state["cohort"] != cohort or state["audit_rows"] != previous["audit_rows"] + len(proposals):
            raise RuntimeError("existing_audit_readback_mismatch")
        expected = {r["record_key"] for r in batch}
        if any(r["record_key"] in expected for r in state["records"]):
            raise RuntimeError("existing_audit_readback_incomplete")
    if state["records"]:
        raise RuntimeError("existing_audit_incomplete")
    return dict(added=added, suppressed=state["suppressed"],
                verified=state["summary"]["verified"],
                audit_coverage=state["summary"]["audit_coverage"],
                state=state["summary"]["state"],
                discovery_calls=0, paid_calls=0, mail_writes=0,
                production_acceptance=False)


def run_for_owner(event):
    from leads_chat_command import validate, existing_audit_scope
    scope = existing_audit_scope(validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")))
    if not scope or os.environ.get("GITHUB_RUN_ATTEMPT") != "1":
        raise RuntimeError("existing_audit_owner_gate")
    source_run, goal = scope
    if source_run == os.environ.get("GITHUB_RUN_ID"):
        raise RuntimeError("existing_audit_not_prior_run")
    from registry_readonly import authorized_session, load_discovery_snapshot
    from private_candidate_handoff import SHEET_ID, authorized_writer
    from fast_website_evidence import _read
    from lead_batch_technical import inspect_site, _get, _tab_id, store_private_evidence
    from lead_batch_design import robots_gate, merge_reports

    reader = authorized_session()
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    last_snapshot = None

    def load():
        nonlocal last_snapshot
        # Keep Sheets reads below the existing per-minute quota, including
        # writer readbacks. No automatic HTTP retries.
        if last_snapshot is not None:
            time.sleep(max(0, 25 - (time.monotonic() - last_snapshot)))
        last_snapshot = time.monotonic()
        suppressions, history = load_discovery_snapshot(session=reader)
        evidence = _read(reader, "WebsiteEvidence!A1:N2200")
        audits = _get(reader, base, "OpportunityAudits!A1:G10000")
        return select_pending(history, evidence, audits, suppressions, source_run, goal)

    writer = None
    def capacity(needed):
        nonlocal writer
        writer = authorized_writer()
        _, available = _tab_id(writer, base)
        if needed > available:
            raise RuntimeError("existing_audit_capacity")

    def browser(batch):
        script = Path(os.environ["GITHUB_WORKSPACE"]) / "designchecker/scripts/lead-batch-dom.mjs"
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")
               if k in os.environ}
        result = subprocess.run(["node", str(script)], input=json.dumps(batch),
                                env=env, capture_output=True, text=True, timeout=600, check=False)
        if result.returncode != 0:
            raise RuntimeError("existing_audit_browser_failed")
        return json.loads(result.stdout)["results"]

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        result = audit(load, lambda records: observe(records, source_run, inspect_site,
                       robots_gate, browser, merge_reports),
                       lambda rows: store_private_evidence(writer, base, rows), capacity)
    print("EXISTING_BATCH_AUDIT=" + json.dumps(result, sort_keys=True, separators=(",", ":")))
