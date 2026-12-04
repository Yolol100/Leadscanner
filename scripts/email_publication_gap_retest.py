"""One explicitly owner-approved gap-only recheck of the finished historical audit."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
import time

import email_publication_audit as base
from lead_audit_handoff import _digest

MODE = "EMAIL_GAP_RETEST_2097"
RESUME_MODE = "EMAIL_GAP_RESUME_2097"
CHECKER = "email-publication-gap-retest-2097-v1"
SOURCE_RUN = "47295920100"
TOTAL = 2097
EXPECTED_TOTALS = {"PUBLISHED": 1557, "BLOCKED": 212, "NOT_OBSERVED": 7, "SUPPRESSED": 321}
TARGET_REASONS = {"homepage_identity_unverified": 114,
                  "homepage_network_unavailable": 5, "homepage_request_timeout": 3}
MAX_SCOPE = 122


def select(history, audits, *, total=TOTAL, source_run=SOURCE_RUN,
           expected=EXPECTED_TOTALS, target_reasons=TARGET_REASONS):
    records, cohort, run, original = base.ledger(history, audits, total)
    if (run != source_run or len(original) != total
            or Counter(d["status"] for d in original.values()) != expected):
        raise RuntimeError("email_gap_original_incomplete")
    pending = [r for r in records if original[r["record_key"]]["status"] == "BLOCKED"
               and original[r["record_key"]]["reason"] in target_reasons]
    if (not 0 < len(pending) <= MAX_SCOPE
            or Counter(original[r["record_key"]]["reason"] for r in pending) != target_reasons):
        raise RuntimeError("email_gap_exact_scope_changed")
    return records, cohort, original, pending


def observe(record, prior):
    # One fresh attempt, same host, same robots/public-URL gates, never bypass.
    # The identity fallback is enabled only for the previously proven identity gap.
    return base.inspect(record, contact_identity_fallback=
                        prior["reason"] == "homepage_identity_unverified")


def pack(execution, record, data, prior, cohort, source_run):
    base.validate_result(record, data)
    payload = dict(source_run=source_run, cohort=cohort,
                   prior_reason=prior["reason"], prior_digest=_digest(prior),
                   **data)
    return [execution, record["record_key"], record["source_sha256"], CHECKER,
            base.now(), data["status"], json.dumps(payload, sort_keys=True, separators=(",", ":"))]


def readback(records, cohort, original, pending, audits, source_run, execution):
    expected = {r["record_key"]: r for r in pending}
    indexed = base._audit_index(audits)
    observed = {}
    for row in indexed.values():
        if row[3] != CHECKER:
            continue
        run, key, digest, _, checked, status, raw = row
        record = expected.get(key)
        data = json.loads(raw)
        base.valid_run(run)
        if ((execution is not None and run != execution) or run == source_run
                or record is None or key in observed
                or digest != record["source_sha256"]
                or not isinstance(data, dict)
                or set(data) != {"source_run", "cohort", "prior_reason", "prior_digest",
                                "status", "reason", "source_url", "pages"}
                or data["source_run"] != source_run or data["cohort"] != cohort
                or data["prior_reason"] != original[key]["reason"]
                or data["prior_digest"] != _digest(original[key])
                or data["status"] != status
                or base.stamp(checked) < base.stamp(record["recorded_at"])):
            raise RuntimeError("email_gap_result_binding_invalid")
        outcome = {k: data[k] for k in ("status", "reason", "source_url", "pages")}
        base.validate_result(record, outcome)
        observed[key] = outcome
    return observed


def summary(original, observed, total, scope, source_run):
    effective = dict(original)
    effective.update(observed)
    counts = Counter(r["status"] for r in effective.values())
    followup = Counter(r["status"] for r in observed.values())
    reasons = Counter(r["reason"] for r in observed.values())
    if len(effective) != total or sum(counts.values()) != total:
        raise RuntimeError("email_gap_reconciliation_failed")
    return dict(source_run=source_run, total=total, scope=scope,
                processed=len(observed), remaining_retest=scope-len(observed),
                additional_confirmed=followup["PUBLISHED"],
                confirmed_publication=counts["PUBLISHED"],
                totals=dict(counts), retest_totals=dict(followup), retest_reasons=dict(reasons),
                unresolved_not_suppressed=counts["BLOCKED"]+counts["NOT_OBSERVED"],
                logical_page_attempts=sum(r["pages"] for r in observed.values()),
                scan_state="COMPLETE" if len(observed)==scope else "PARTIAL",
                verification_state="COMPLETE" if counts["PUBLISHED"]==total else "PARTIAL",
                private_readback="PASS", discovery_calls=0, paid_calls=0,
                emails_sent=0, permanent_register_writes=0)


def run_retest(load, store, execution, *, capacity, total=TOTAL, source_run=SOURCE_RUN,
               expected=EXPECTED_TOTALS, target_reasons=TARGET_REASONS, inspect=observe,
               suppression_check=base.suppressed, checkpoint_interval=0, report=None,
               resume=False, max_batches=None):
    base.valid_run(execution)
    if execution == source_run:
        raise RuntimeError("email_gap_execution_invalid")
    state = load()
    history, suppressions, audits = state
    records, cohort, original, pending = select(
        history, audits, total=total, source_run=source_run,
        expected=expected, target_reasons=target_reasons)
    existing = readback(records, cohort, original, pending, audits, source_run, None)
    if (type(capacity) is not int
            or not len(audits)+len(pending)-len(existing) <= capacity <= 10000
            or (existing and not resume)):
        raise RuntimeError("email_gap_replay_or_capacity")
    if max_batches is not None and (type(max_batches) is not int or max_batches < 0):
        raise RuntimeError("email_gap_batch_bound_invalid")
    initial_count = len(existing)

    def locked():
        if load() != state:
            raise RuntimeError("email_gap_source_changed")

    observed = existing
    batches = 0
    while len(observed) < len(pending):
        if max_batches is not None and batches >= max_batches:
            break
        started = time.monotonic()
        locked()
        batch = [r for r in pending if r["record_key"] not in observed][:10 if not observed else 50]
        denied = {r["record_key"]: suppression_check(r, suppressions) for r in batch}

        def check(record):
            if denied[record["record_key"]]:
                return base.result("SUPPRESSED", "historical_suppression")
            return inspect(record, original[record["record_key"]])

        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(check, batch))
        rows = [pack(execution, r, data, original[r["record_key"]], cohort, source_run)
                for r, data in zip(batch, outcomes)]
        locked()
        try:
            store(rows)
        except Exception:
            # Uncertain append: read back exactly once; never retry blindly.
            pass
        after = load()
        if after != (history, suppressions, audits + rows):
            raise RuntimeError("email_gap_append_unconfirmed")
        state = after
        history, suppressions, audits = state
        _, actual_cohort, original_read, pending_read = select(
            history, audits, total=total, source_run=source_run,
            expected=expected, target_reasons=target_reasons)
        if actual_cohort != cohort or original_read != original or pending_read != pending:
            raise RuntimeError("email_gap_original_changed")
        observed = readback(records, cohort, original, pending, audits, source_run,
                            None if resume else execution)
        batches += 1
        if any(r["record_key"] not in observed for r in batch):
            raise RuntimeError("email_gap_batch_readback_missing")
        if report is not None:
            report(dict(summary(original, observed, total, len(pending), source_run),
                        processed_this_run=len(observed)-initial_count,
                        resumed_records=initial_count))
        if len(observed) < len(pending) and checkpoint_interval > 0:
            time.sleep(max(0, checkpoint_interval-(time.monotonic()-started)))
    return dict(summary(original, observed, total, len(pending), source_run),
                processed_this_run=len(observed)-initial_count, resumed_records=initial_count)


def run_for_owner(event):
    from leads_chat_command import validate
    mode = validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", ""))
    if (mode not in {MODE, RESUME_MODE} or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("email_gap_owner_gate")
    execution = base.valid_run(os.environ.get("GITHUB_RUN_ID", ""))
    from registry_readonly import authorized_session, load_discovery_snapshot
    from fast_website_evidence import _read
    from lead_audit_handoff import private_grid_capacity
    from private_candidate_handoff import SHEET_ID, authorized_writer
    from lead_batch_technical import store_private_evidence
    conn = authorized_session()
    root = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID

    def load():
        suppressions, history = load_discovery_snapshot(session=conn)
        return history, suppressions, _read(conn, "OpportunityAudits!A1:G10000")

    def store(rows):
        with authorized_writer() as writer:
            return store_private_evidence(writer, root, rows)

    import sys
    stream = sys.stdout

    def report(data):
        stream.write("EMAIL_GAP_CHECKPOINT=" + json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n")
        stream.flush()

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        capacity = private_grid_capacity(conn, root, {"OpportunityAudits": (10000, 7)})["OpportunityAudits"]
        result = run_retest(load, store, execution, capacity=capacity,
                            checkpoint_interval=base.MIN_CHECKPOINT_INTERVAL, report=report,
                            resume=mode == RESUME_MODE)
    print("EMAIL_GAP_RETEST=" + json.dumps(result, sort_keys=True, separators=(",", ":")))
