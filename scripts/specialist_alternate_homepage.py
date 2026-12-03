"""Separate, owner-authorized alternate-homepage diagnosis; no historical retest.

Only the original unresolved query-bearing root record is eligible. A new
homepage is derived from its independently recorded same-origin source.
The original URL and its results are never modified or requested.
"""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit, urlunsplit

from specialist_retest import RUN_ID, SEO, UX, STATUSES, select_gaps

MODE = "DIAGNOSE_ALTERNATE_HOMEPAGE_" + RUN_ID
PREVIOUS_RUN = "47182430969"
GAPS = {SEO: "invalid_origin", UX: "invalid_official_url"}


def alternate_homepage(original, source, normalize):
    """Reject ambiguous source shapes; never normalize unknown query keys."""
    if not all(isinstance(u, str) and u and
               not any(ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in u)
               for u in (original, source)):
        return None
    try:
        old, src = urlsplit(original), urlsplit(source)
        if (old.scheme not in {"http", "https"} or old.scheme != src.scheme
                or not old.hostname or old.netloc != src.netloc
                or old.username is not None or old.password is not None
                or src.username is not None or src.password is not None
                or old.port not in {None, 443 if old.scheme == "https" else 80}
                or old.path not in {"", "/"} or not old.query
                or "#" in original or normalize(original) != original
                or "?" in source or "#" in source
                or src.path in {"", "/"}):
            return None
        return urlunsplit((src.scheme, src.netloc, "/", "", ""))
    except ValueError:
        return None


def select_alternate(history, evidence, audits, suppressions, normalize):
    from lead_audit_handoff import _digest
    from dedupe_preflight import match_candidate
    records = select_gaps(history, evidence, audits, suppressions)
    candidates = [r for r in records if r["gaps"] == GAPS
                  and normalize(r["url"]) == r["url"]]
    if len(candidates) != 1:
        raise RuntimeError("alternate_scope_changed")
    record = candidates[0]
    bound = [(n, r) for n, r in enumerate(history[1:], 2)
             if r[0] == RUN_ID
             and "Approved:" + _digest(r[1:4])[:24] == record["record_key"]]
    if len(bound) != 1:
        raise RuntimeError("alternate_binding_changed")
    n, row = bound[0]
    candidate = alternate_homepage(record["url"], row[4], normalize)
    if not candidate:
        raise RuntimeError("alternate_source_not_eligible")
    own = [s for s in suppressions if s.get("source") == "LeadHistory"
           and s.get("row_number") == n and s.get("first_seen_run") == RUN_ID
           and s.get("status") == "verified_lead"]
    if len(own) != 1:
        raise RuntimeError("alternate_history_binding")
    blocked = record["suppressed"] or bool(match_candidate(
        dict(company=record["company"], website=candidate,
             email=record["email"], official_url=row[4]),
        [s for s in suppressions if s is not own[0]]))
    return dict(record, alternate=candidate, suppressed=blocked)


def diagnose(load, inspect_identity, seo_probe, review, robots, browser, merge):
    record = load()
    target = record["alternate"]
    result = dict(scope="independent_alternate_homepage",
                  original_target_retested=False, identity="NOT_RUN",
                  totals={SEO: "NOT_RUN", UX: "NOT_RUN"},
                  reason="suppressed")
    def stable():
        if load() != record:
            raise RuntimeError("alternate_source_changed")
    if record["suppressed"]:
        return result
    stable()
    proof = inspect_identity(dict(company=record["company"], website=target,
                                  email=record["email"], branch=record["branch"]))
    stable()
    if proof.get("status") not in {"verified_with_detail", "verified_activity_only"}:
        result["identity"] = "NIET_VERIFIEERBAAR"
        result["reason"] = "identity_not_confirmed"
        return result
    result["identity"] = "BEVESTIGD"
    status, facts = seo_probe(target)
    if status not in STATUSES:
        raise RuntimeError("alternate_unknown_status")
    if status == "BEVESTIGD" and "NEEDS_EVIDENCE" in review(status, facts):
        status = "NIET_VERIFIEERBAAR"
    result["totals"][SEO] = status
    stable()
    if status != "BEVESTIGD":
        result["reason"] = "seo_not_confirmed"
        return result
    denied = robots(target)
    stable()
    if denied is not None:
        result["reason"] = "ux_robots_gate"
        return result
    observed = browser([{"key": record["record_key"], "url": target}])
    if len(observed) != 1 or observed[0].get("key") != record["record_key"]:
        raise RuntimeError("alternate_browser_binding")
    merged = merge([dict(record, url=target)], [None], observed)
    if len(merged) != 1 or merged[0][0] != record["record_key"]:
        raise RuntimeError("alternate_browser_binding")
    _, status, data = merged[0]
    if status not in STATUSES:
        raise RuntimeError("alternate_unknown_status")
    if status == "BEVESTIGD" and (
            data.get("inspected") != "homepage_only_mobile_and_desktop"
            or any(data.get("viewports", {}).get(v, {}).get("observed") is not True
                   for v in ("mobile", "desktop"))):
        status = "NIET_VERIFIEERBAAR"
    result["totals"][UX] = status
    result["reason"] = "alternate_observation_complete"
    stable()
    return result


def run_for_owner(event):
    from leads_chat_command import validate
    if (validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")) != MODE
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("alternate_owner_gate")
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
        return select_alternate(_read_history(conn, base),
            _read(conn, "WebsiteEvidence!A1:N2200"),
            _get(conn, base, "OpportunityAudits!A1:G10000"),
            load_discovery_suppressions(session=conn), _new_verification_url)

    def browser(batch):
        script = Path(os.environ["GITHUB_WORKSPACE"]) / "designchecker/scripts/lead-batch-dom.mjs"
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")
               if k in os.environ}
        run = subprocess.run(["node", str(script)], input=json.dumps(batch),
                             env=env, capture_output=True, text=True, timeout=180, check=False)
        if run.returncode != 0:
            raise RuntimeError("alternate_browser_failed")
        return json.loads(run.stdout)["results"]

    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        result = diagnose(load, inspect, inspect_site, technical_review,
                          robots_gate, browser, merge_reports)
    result.update(source_run=RUN_ID, previous_run=PREVIOUS_RUN,
                  private_writes=0, paid_calls=0, discovery_calls=0,
                  profile_checks="NOT_RUN", production_acceptance=False)
    print("ALTERNATE_HOMEPAGE_DIAGNOSIS=" + json.dumps(result, sort_keys=True,
                                                    separators=(",", ":")))
