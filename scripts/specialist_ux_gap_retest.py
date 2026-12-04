"""Read-only, source-bound follow-up of the five UX gaps in one completed run.

The pinned Designchecker owns the browser observation. Historical audit rows
are never edited, and only aggregate results cross the public log boundary.
"""
from collections import Counter
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import subprocess

from lead_audit_handoff import _digest
from private_preparation_readback import coverage, _review_tags
from dedupe_preflight import match_candidate

RUN_ID = "47232331910"
MODE = "RETEST_UX_" + RUN_ID
GOAL = 100
SEO = "seo-technical-v1"
UX = "design-ux-v1"
BASELINE = {"applicable": True, "confirmed": 95, "uncertain": 2,
            "not_run": 3, "missing": 0}
STATUSES = {"BEVESTIGD", "NIET_VERIFIEERBAAR", "NOT_RUN"}


def select_targets(history, evidence, audits, suppressions):
    summary = coverage(history, evidence, audits, RUN_ID, GOAL)
    if (summary["audit_coverage"][UX] != BASELINE
            or summary["audit_coverage"][SEO] != dict(
                applicable=True, confirmed=GOAL, uncertain=0, not_run=0, missing=0)
            or len(suppressions) < 2):
        raise RuntimeError("ux_retest_baseline_changed")
    cohort = [r for r in history[1:] if r[0] == RUN_ID]
    proofs = {r[0]: r for r in evidence[1:] if r[1] == "Approved"}
    audits_for_run = [r for r in audits[1:] if r[0] == RUN_ID]
    gaps = {r[1]: r[5] for r in audits_for_run
            if r[3] == UX and r[5] != "BEVESTIGD"}
    snapshot = _digest([cohort, [proofs["Approved:" + _digest(r[1:4])[:24]]
                        for r in cohort], audits_for_run])
    targets = []
    for number, row in enumerate(history[1:], 2):
        if row[0] != RUN_ID:
            continue
        key = "Approved:" + _digest(row[1:4])[:24]
        if key not in gaps:
            continue
        own = [s for s in suppressions if s.get("source") == "LeadHistory"
               and s.get("row_number") == number and s.get("first_seen_run") == RUN_ID
               and s.get("status") == "verified_lead"]
        if len(own) != 1:
            raise RuntimeError("ux_retest_own_history_missing")
        suppressed = bool(match_candidate(dict(company=row[1], website=row[2],
                              email=row[3], official_url=row[4]),
                          [s for s in suppressions if s is not own[0]]))
        targets.append(dict(record_key=key, source_sha256=proofs[key][3],
                            url=row[2], previous_status=gaps[key],
                            suppressed=suppressed, snapshot=snapshot))
    if len(targets) != 5 or set(gaps) != {r["record_key"] for r in targets}:
        raise RuntimeError("ux_retest_binding_incomplete")
    return targets


def retest(load, robots, browser, merge):
    records = load()
    if len(records) != 5 or load() != records:
        raise RuntimeError("ux_retest_source_changed")
    gated = ["historical_suppression" if r["suppressed"] else robots(r["url"])
             for r in records]
    ready = [{"key": r["record_key"], "url": r["url"]}
             for r, reason in zip(records, gated) if reason is None]
    if load() != records:
        raise RuntimeError("ux_retest_source_changed")
    observed = browser(ready) if ready else []
    merged = merge(records, gated, observed)
    if [r[0] for r in merged] != [r["record_key"] for r in records]:
        raise RuntimeError("ux_retest_browser_binding")
    counts = Counter()
    for rec, (_, status, data), reason in zip(records, merged, gated):
        if status not in STATUSES or (reason and status != "NOT_RUN"):
            raise RuntimeError("ux_retest_status_invalid")
        if status == "BEVESTIGD":
            _review_tags(UX, data, rec["url"])
        counts[status] += 1
    if load() != records or sum(counts.values()) != 5:
        raise RuntimeError("ux_retest_readback_failed")
    return dict(counts)


def run_for_owner(event):
    from leads_chat_command import validate
    if (validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")) != MODE
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("ux_retest_owner_gate")
    from registry_readonly import authorized_session, load_discovery_snapshot
    from fast_website_evidence import _read
    from lead_batch_design import robots_gate, merge_reports

    conn = authorized_session()

    def load():
        suppressions, history = load_discovery_snapshot(session=conn)
        return select_targets(history, _read(conn, "WebsiteEvidence!A1:N2200"),
                              _read(conn, "OpportunityAudits!A1:G10000"), suppressions)

    def browser(batch):
        script = Path(os.environ["GITHUB_WORKSPACE"]) / "designchecker/scripts/lead-batch-dom.mjs"
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")
               if k in os.environ}
        result = subprocess.run(["node", str(script)], input=json.dumps(batch),
                                env=env, capture_output=True, text=True, timeout=180, check=False)
        if result.returncode:
            raise RuntimeError("ux_retest_browser_failed")
        return json.loads(result.stdout)["results"]

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        counts = retest(load, robots_gate, browser, merge_reports)
    print("UX_GAP_RETEST=" + json.dumps(dict(
          source_run=RUN_ID, scope=5, previous_confirmed=95, totals=counts,
          additional_confirmed=counts.get("BEVESTIGD", 0), private_writes=0,
          paid_calls=0, discovery_calls=0, profile_checks="NOT_RUN",
          production_acceptance=False), sort_keys=True, separators=(",", ":")))
