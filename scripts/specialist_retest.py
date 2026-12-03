"""One-off read-only retest of unresolved specialist observations from one completed run.

Use the existing exact source join, suppression gates and pinned specialist tools.
No discovery, writes, new provider, raw URLs, identifiers or private findings in logs.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import subprocess

RUN_ID = "47144650987"
MODE = "RETEST_SPECIALISTS_" + RUN_ID
GOAL = 100
SEO = "seo-technical-v1"
UX = "design-ux-v1"
EXPECTED = {(SEO, "robots_cross_origin"): 38, (SEO, "invalid_origin"): 7,
            (UX, "invalid_official_url"): 7}
STATUSES = {"BEVESTIGD", "NIET_VERIFIEERBAAR", "NOT_RUN"}


def select_gaps(history, evidence, audits, suppressions):
    from private_preparation_readback import coverage
    from lead_audit_handoff import _digest
    from dedupe_preflight import match_candidate

    summary = coverage(history, evidence, audits, RUN_ID, GOAL)
    for checker, confirmed in ((SEO, 55), (UX, 93)):
        c = summary["audit_coverage"][checker]
        if c["confirmed"] != confirmed or c["missing"] != 0:
            raise RuntimeError("retest_baseline_changed")
    proofs = {r[0]: r for r in evidence[1:] if r[1] == "Approved"}
    gaps = {}
    counts = Counter()
    for row in audits[1:]:
        if row[0] != RUN_ID or row[3] not in (SEO, UX) or row[5] == "BEVESTIGD":
            continue
        reason = json.loads(row[6]).get("reason")
        key = (row[3], reason)
        if key not in EXPECTED:
            raise RuntimeError("retest_unexpected_gap")
        counts[key] += 1
        gaps.setdefault(row[1], {})[row[3]] = reason
    if (counts != EXPECTED or len(gaps) != 45 or any(
            v not in ({SEO: "robots_cross_origin"},
                      {SEO: "invalid_origin", UX: "invalid_official_url"})
            for v in gaps.values())):
        raise RuntimeError("retest_scope_changed")
    cohort_rows = [r for r in history[1:] if r[0] == RUN_ID]
    cohort_keys = {"Approved:" + _digest(r[1:4])[:24] for r in cohort_rows}
    snapshot = _digest([cohort_rows, [r for r in evidence[1:] if r[0] in cohort_keys],
                        [r for r in audits[1:] if r[0] == RUN_ID]])
    if len(suppressions) < 2:
        raise RuntimeError("retest_suppressions_incomplete")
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
            raise RuntimeError("retest_own_history_missing")
        blocked = bool(match_candidate(dict(company=row[1], website=row[2],
                       email=row[3], official_url=row[4]),
                       [s for s in suppressions if s is not own[0]]))
        proof = proofs[key]
        targets.append(dict(record_key=key, source_sha256=proof[3], company=row[1],
                            url=row[2], email=row[3], branch=proof[7],
                            gaps=gaps[key], suppressed=blocked, snapshot=snapshot))
    if len(targets) != 45:
        raise RuntimeError("retest_binding_incomplete")
    return targets


def clean_target(record, inspect_identity, normalize):
    if record["suppressed"]:
        return None
    original = record["url"]
    if record["gaps"].get(SEO) != "invalid_origin":
        return original
    cleaned = normalize(original)
    # A changed historical URL never becomes trusted merely by stripping text.
    # Independently verify the exact clean address and same public inbox.
    if cleaned == original:
        return None
    proof = inspect_identity(dict(company=record["company"], website=cleaned,
                                  email=record["email"], branch=record["branch"]))
    if proof.get("status") not in {"verified_with_detail", "verified_activity_only"}:
        return None
    return cleaned


def inspect_one(record, inspect_identity, normalize, seo_probe, review, robots):
    target = clean_target(record, inspect_identity, normalize)
    result = {checker: "NOT_RUN" for checker in record["gaps"]}
    ready = None
    if target is None:
        return result, ready
    if SEO in result:
        status, facts = seo_probe(target)
        if status not in STATUSES:
            raise RuntimeError("retest_unknown_status")
        if status == "BEVESTIGD" and "NEEDS_EVIDENCE" in review(status, facts):
            status = "NIET_VERIFIEERBAAR"
        result[SEO] = status
    # Respect SEO denial/uncertainty; only proceed to originally missing UX
    # after clean official identity and positive technical proof.
    if UX in result and result.get(SEO) == "BEVESTIGD" and robots(target) is None:
        ready = {"key": record["record_key"], "url": target}
    return result, ready


def retest(load, inspect_identity, normalize, seo_probe, review, robots, browser, merge):
    original = load()
    batches = []
    for offset in range(0, len(original), 10):
        current = load()
        if current != original:
            raise RuntimeError("retest_source_changed")
        batch = current[offset:offset+10]
        with ThreadPoolExecutor(max_workers=4) as pool:
            checks = list(pool.map(lambda r: inspect_one(r, inspect_identity, normalize,
                         seo_probe, review, robots), batch))
        ready = [item for _, item in checks if item is not None]
        observed = browser(ready) if ready else []
        expected = {r["key"] for r in ready}
        actual = {}
        for row in observed:
            if row.get("key") not in expected or row["key"] in actual:
                raise RuntimeError("retest_browser_binding")
            actual[row["key"]] = row
        if set(actual) != expected:
            raise RuntimeError("retest_browser_incomplete")
        for record, (statuses, target) in zip(batch, checks):
            if target is None:
                continue
            browser_record = dict(record, url=target["url"])
            merged = merge([browser_record], [None], [actual[target["key"]]])
            if len(merged) != 1 or merged[0][0] != record["record_key"]:
                raise RuntimeError("retest_browser_binding")
            _, status, data = merged[0]
            if status not in STATUSES:
                raise RuntimeError("retest_unknown_status")
            if status == "BEVESTIGD" and (
                data.get("inspected") != "homepage_only_mobile_and_desktop"
                or any(data.get("viewports", {}).get(v, {}).get("observed") is not True
                       for v in ("mobile", "desktop"))):
                status = "NIET_VERIFIEERBAAR"
            statuses[UX] = status
        if load() != original:
            raise RuntimeError("retest_source_changed")
        counts = {checker: dict(Counter(statuses[checker] for statuses, _ in checks
                                         if checker in statuses)) for checker in (SEO, UX)}
        batches.append(dict(batch=offset//10+1, websites=len(batch), results=counts))
    return batches


def run_for_owner(event):
    from leads_chat_command import validate
    if (validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")) != MODE
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("retest_owner_gate")
    from registry_readonly import authorized_session, load_discovery_suppressions
    from approved_handoff import _read_history
    from fast_website_evidence import _read, inspect
    from private_candidate_handoff import SHEET_ID
    from lead_batch_technical import inspect_site, technical_review, _get
    from lead_batch_design import robots_gate, merge_reports
    from verify_official_lead import _new_verification_url

    conn = authorized_session()
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID

    def load():
        return select_gaps(_read_history(conn, base),
                           _read(conn, "WebsiteEvidence!A1:N2200"),
                           _get(conn, base, "OpportunityAudits!A1:G10000"),
                           load_discovery_suppressions(session=conn))

    def browser(batch):
        script = Path(os.environ["GITHUB_WORKSPACE"]) / "designchecker/scripts/lead-batch-dom.mjs"
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")
               if k in os.environ}
        result = subprocess.run(["node", str(script)], input=json.dumps(batch),
                                env=env, capture_output=True, text=True, timeout=180, check=False)
        if result.returncode != 0:
            raise RuntimeError("retest_browser_failed")
        return json.loads(result.stdout)["results"]

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        batches = retest(load, inspect, _new_verification_url, inspect_site,
                         technical_review, robots_gate, browser, merge_reports)
    totals = {checker: dict(sum((Counter(b["results"][checker]) for b in batches),
                                Counter())) for checker in (SEO, UX)}
    if sum(totals[SEO].values()) != 45 or sum(totals[UX].values()) != 7:
        raise RuntimeError("retest_totals_mismatch")
    print("SPECIALIST_RETEST=" + json.dumps(dict(source_run=RUN_ID, websites=45,
          checks=52, batches=batches, totals=totals, private_writes=0,
          paid_calls=0, discovery_calls=0, profile_checks="NOT_RUN",
          production_acceptance=False), sort_keys=True, separators=(",", ":")))
