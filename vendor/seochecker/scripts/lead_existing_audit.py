"""Private missing-only audit writer shared by the two specialist workflows.

The Leadscanner caller supplies a validated historical cohort reference.
This module does not discover leads or render pages; each specialist owns its
own observation callback. Only the established private audit schema is used.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import time

from lead_audit_handoff import AUDIT_COLUMNS, _digest
from private_preparation_readback import coverage, CHECKERS, STATUSES
from dedupe_preflight import match_candidate

SEO, UX = CHECKERS
BATCH_SIZE = 10


def select_pending(history, evidence, audits, suppressions, source_run, goal, checker):
    """Bind the exact old cohort, validate stored evidence, exclude used leads."""
    if checker not in CHECKERS:
        raise ValueError("existing_audit_checker_invalid")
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
        missing = (checker,) if (source_run, key, checker) not in indexed else ()
        if missing:
            seo_row = indexed.get((source_run, key, SEO))
            if checker == UX and seo_row is None:
                raise RuntimeError("existing_audit_seo_missing")
            records.append(dict(record_key=key, source_sha256=proof[3], url=row[2],
                                missing=missing,
                                seo_confirmed=bool(seo_row and seo_row[5] == "BEVESTIGD")))
    return dict(cohort=_digest(cohort), records=records, suppressed=suppressed,
                summary=summary, audit_digest=_digest(audits),
                audit_rows=len(audits), source=(history, evidence, audits, source_run, goal))


def observation_row(record, source_run, checker, status, facts):
    if status not in STATUSES or not isinstance(facts, dict) or not facts:
        raise RuntimeError("existing_audit_result_invalid")
    return [source_run, record["record_key"], record["source_sha256"], checker,
            datetime.now(timezone.utc).isoformat(), status,
            json.dumps(facts, ensure_ascii=True, sort_keys=True, separators=(",", ":"))]


def observe_seo(records, source_run, probe):
    def one(record):
        status, facts = probe(record["url"])
        return observation_row(record, source_run, SEO, status, facts)
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(one, records))


def audit(load, observe_batch, append, capacity):
    """One bounded pass; exact readback before/after each append. No replays."""
    state = load()
    cohort = state["cohort"]
    added = 0
    initial_pending = sum(len(r["missing"]) for r in state["records"])
    # Preflight all necessary rows before the first website observation.
    if initial_pending:
        capacity(state["audit_rows"] + initial_pending)
    for _ in range((state["summary"]["verified"] + BATCH_SIZE - 1) // BATCH_SIZE):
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
        if (state["cohort"] != cohort or state["source"][2] != previous["source"][2] + proposals
                or state["audit_rows"] != previous["audit_rows"] + len(proposals)):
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


def run_existing(checker, observe_batch):
    from leads_chat_command import validate, existing_audit_scope
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text("utf-8"))
    scope = existing_audit_scope(validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")))
    if (not scope or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"
            or scope != (os.environ.get("EXPECTED_SOURCE_RUN"),
                          int(os.environ.get("EXPECTED_LEAD_GOAL", "0")))
            or scope[0] == os.environ.get("GITHUB_RUN_ID")):
        raise RuntimeError("existing_audit_owner_gate")
    source_run, goal = scope
    from registry_readonly import authorized_session, load_discovery_snapshot
    from private_candidate_handoff import SHEET_ID, authorized_writer
    from fast_website_evidence import _read
    from lead_batch_technical import _get, _tab_id, store_private_evidence

    reader = authorized_session()
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    last_snapshot = None

    def load():
        nonlocal last_snapshot
        if last_snapshot is not None:
            time.sleep(max(0, 25 - (time.monotonic() - last_snapshot)))
        last_snapshot = time.monotonic()
        suppressions, history = load_discovery_snapshot(session=reader)
        evidence = _read(reader, "WebsiteEvidence!A1:N2200")
        audits = _get(reader, base, "OpportunityAudits!A1:G10000")
        return select_pending(history, evidence, audits, suppressions, source_run, goal, checker)

    writer = None
    def capacity(needed):
        nonlocal writer
        writer = authorized_writer()
        _, available = _tab_id(writer, base)
        if needed > available:
            raise RuntimeError("existing_audit_capacity")

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        result = audit(load, lambda records: observe_batch(records, source_run),
                       lambda rows: store_private_evidence(writer, base, rows), capacity)
    print("EXISTING_BATCH_AUDIT=" + json.dumps(result, sort_keys=True, separators=(",", ":")))


def main():
    try:
        from lead_batch_technical import inspect_site
        run_existing(SEO, lambda records, source_run: observe_seo(records, source_run, inspect_site))
        return 0
    except Exception:
        print("EXISTING_TECH_AUDIT=blocked")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
