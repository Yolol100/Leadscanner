"""One read-only, five-record proof canary of already-audited identity gaps.

No new lead, register write, website discovery, additional browser requests or
approval. A static inline-render diagnostic is not full live browser evidence.
"""
from collections import Counter, deque
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.request import Request, urlopen

import requests

import email_publication_audit as base
import email_publication_gap_retest as gap
from verify_official_lead import identity_words_match, identity_text_without_contacts

MODE = "EMAIL_PROOF_CANARY_2097"
RECOVERY_MODE = "EMAIL_PROOF_RECOVERY_2097"
FAILED_RUN = 47325420254
DUPLICATE_RUN = 47325422158
PREVIOUS_SHA = "aa34e21d2a5b927959b19931b94a24376746d020"
EXPECTED = {"PUBLISHED": 1566, "BLOCKED": 203, "NOT_OBSERVED": 7, "SUPPRESSED": 321}
REASONS = {"contact_identity_address_unconfirmed": 89, "homepage_identity_unverified": 18}



# Source freshness is checked just as often as before, but every actual
# Sheets read is paced. The previous path could perform 13 * 7 = 91 reads
# within one minute; Google's default per-user read quota is 60/minute.
# This is a bounded preventative correction, not proof of the old HTTP status.
class PacedRegistrySession:
    LIMIT = 35
    WINDOW = 65.0
    MIN_GAP = 1.05

    def __init__(self, session, *, clock=time.monotonic, sleep=time.sleep):
        self.session = session
        self.clock = clock
        self.sleep = sleep
        self.starts = deque()
        self.last_start = None
        self.requests = 0
        self.peak_window = 0
        self.error = None

    def get(self, url, **kwargs):
        while True:
            current = self.clock()
            while self.starts and current - self.starts[0] >= self.WINDOW:
                self.starts.popleft()
            delay = (max(0.0, self.MIN_GAP-(current-self.last_start))
                     if self.last_start is not None else 0.0)
            if len(self.starts) >= self.LIMIT:
                delay = max(delay, self.WINDOW-(current-self.starts[0]))
            if delay <= 1e-6:
                break
            self.sleep(delay + 0.001)
        current = self.clock()
        self.starts.append(current)
        self.last_start = current
        self.requests += 1
        self.peak_window = max(self.peak_window, len(self.starts))
        try:
            response = self.session.get(url, **kwargs)
        except requests.Timeout:
            self.error = "registry_request_timeout"
            raise
        except Exception:
            self.error = "registry_request_failed"
            raise
        code = response.status_code
        if code != 200:
            self.error = ("registry_rate_limited" if code == 429 else
                          "registry_access_denied" if code in {401,403} else
                          "registry_server_error" if 500 <= code <= 599 else
                          "registry_http_error")
        return response


SAFE_FAILURES = frozenset({
    "proof_canary_source_changed", "proof_canary_scope_changed",
    "proof_canary_incomplete_followup", "proof_canary_sample_invalid",
    "proof_canary_capture_invalid", "proof_canary_browser_shape",
    "proof_canary_browser_count", "proof_canary_browser_unavailable",
    "proof_canary_browser_timeout", "proof_canary_browser_json",
    "proof_canary_recovery_history", "proof_canary_browser_preflight",
    "registry_credentials_missing", "registry_auth_invalid",
    "registry_read_failed", "private_evidence_sheet_read_failed",
    "private_evidence_sheet_shape_invalid", "email_gap_original_incomplete",
    "email_gap_exact_scope_changed", "email_gap_result_binding_invalid",
    "fresh_email_result_invalid", "fresh_email_result_conflict",
    "fresh_email_cohort_pin_mismatch", "fresh_email_ledger_binding_invalid",
})


def failure_code(error):
    # Match only known, fixed internal tokens; never emit an exception's
    # arbitrary text, a URL, identity, payload, or stack trace.
    if type(error) is RuntimeError and len(error.args) == 1:
        value = error.args[0]
        if isinstance(value, str) and value in SAFE_FAILURES:
            return value
    if isinstance(error, subprocess.TimeoutExpired):
        return "proof_canary_browser_timeout"
    return "proof_canary_unclassified"


def verify_failed_source(fetch):
    # Exactly one explicit recovery of this failed practice run, never a
    # generic bypass of the existing once-only command or GitHub rerun gate.
    for run, conclusion in ((FAILED_RUN, "failure"), (DUPLICATE_RUN, "success")):
        receipt = fetch(run)
        if (not isinstance(receipt, dict) or receipt.get("id") != run
                or receipt.get("head_sha") != PREVIOUS_SHA
                or receipt.get("event") != "issue_comment"
                or receipt.get("run_attempt") != 1
                or receipt.get("status") != "completed"
                or receipt.get("conclusion") != conclusion):
            raise RuntimeError("proof_canary_recovery_history")


def fetch_run(run):
    if run not in {FAILED_RUN, DUPLICATE_RUN}:
        raise RuntimeError("proof_canary_recovery_history")
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        raise RuntimeError("proof_canary_recovery_history")
    try:
        request = Request("https://api.github.com/repos/Yolol100/Leadscanner/actions/runs/"+str(run),
                          headers={"Authorization":"Bearer "+token,
                                   "Accept":"application/vnd.github+json",
                                   "X-GitHub-Api-Version":"2022-11-28"})
        with urlopen(request, timeout=20) as response:
            if response.status != 200:
                raise ValueError("history")
            return json.load(response)
    except Exception:
        raise RuntimeError("proof_canary_recovery_history") from None


def unobserved_view():
    return {name: dict(observed=False, textVisible=False, linkVisible=False, visible=False)
            for name in ("mobile", "desktop")}


def render_browser(batch, workspace, designchecker, *, launch=subprocess.run):
    """Use the actual stdin contract; keep larger/invalid pages unobserved."""
    if not isinstance(batch, list) or len(batch) > 5:
        raise RuntimeError("proof_canary_browser_shape")
    groups, current, indices = [], [], []
    views = [unobserved_view() for _ in batch]
    skipped = 0
    for index, item in enumerate(batch):
        # A decoded replacement character may expand the original bounded
        # bytes. Do not relax the browser's UTF-8 size bound or abort all cases.
        if (not isinstance(item, dict) or set(item) != {"html", "email"}
                or not isinstance(item["html"], str) or not isinstance(item["email"], str)
                or len(item["email"]) > 254 or len(item["html"].encode("utf-8")) > 1_000_000):
            skipped += 1
            continue
        candidate = json.dumps(current+[item], ensure_ascii=False, separators=(",",":"))
        if len(candidate.encode("utf-8")) > 6_500_000:
            if not current:
                skipped += 1
                continue
            groups.append((current, indices))
            current, indices = [], []
        current.append(item)
        indices.append(index)
    if current:
        groups.append((current, indices))
    env = {k:os.environ[k] for k in ("PATH","HOME","TMPDIR","PLAYWRIGHT_BROWSERS_PATH")
           if k in os.environ}
    for items, positions in groups:
        payload = json.dumps(items, ensure_ascii=False, separators=(",",":"))
        if len(payload.encode("utf-8")) > 6_500_000:
            raise RuntimeError("proof_canary_browser_shape")
        try:
            process = launch(["node",str(Path(workspace)/"scripts/publication_visibility.mjs"),
                              "--stdin",str(designchecker)], input=payload, text=True,
                             encoding="utf-8", capture_output=True, env=env, timeout=180,
                             check=False)
        except subprocess.TimeoutExpired:
            raise RuntimeError("proof_canary_browser_timeout") from None
        except OSError:
            raise RuntimeError("proof_canary_browser_unavailable") from None
        if process.returncode:
            raise RuntimeError("proof_canary_browser_unavailable")
        try:
            result = json.loads(process.stdout)
        except (ValueError, TypeError):
            raise RuntimeError("proof_canary_browser_json") from None
        if not isinstance(result,list) or len(result)!=len(items):
            raise RuntimeError("proof_canary_browser_count")
        for index, item in zip(positions, result):
            views[index] = item
    return views, skipped


def browser_preflight(workspace, designchecker):
    sample = {"html":"<p>Voorbeeld café info@fixture.invalid</p>","email":"info@fixture.invalid"}
    views, skipped = render_browser([sample], workspace, designchecker)
    if (skipped or len(views)!=1 or any(not v["observed"] or not v["visible"]
                                        for v in views[0].values())):
        raise RuntimeError("proof_canary_browser_preflight")
    for view in views[0].values():
        validate_view(view)


def choose_sample(records, original, follow):
    effective = dict(original)
    effective.update(follow)
    if len(records) != 2097 or len(effective) != 2097 or Counter(
            x["status"] for x in effective.values()) != EXPECTED:
        raise RuntimeError("proof_canary_source_changed")
    eligible = {reason: [r for r in records
                         if effective[r["record_key"]]["status"] == "BLOCKED"
                         and effective[r["record_key"]]["reason"] == reason]
                for reason in REASONS}
    if {reason: len(items) for reason, items in eligible.items()} != REASONS:
        raise RuntimeError("proof_canary_scope_changed")
    return (eligible["contact_identity_address_unconfirmed"][:3]
            + eligible["homepage_identity_unverified"][:2])


def select_sample(history, audits):
    records, cohort, original, pending = gap.select(history, audits)
    follow = gap.readback(records, cohort, original, pending, audits, gap.SOURCE_RUN, None)
    if len(follow) != gap.MAX_SCOPE:
        raise RuntimeError("proof_canary_incomplete_followup")
    return choose_sample(records, original, follow)


def validate_view(view):
    if (not isinstance(view, dict) or set(view) != {"observed","textVisible","linkVisible","visible"}
            or any(type(v) is not bool for v in view.values())
            or view["visible"] != (view["textVisible"] or view["linkVisible"])
            or (not view["observed"] and view["visible"])):
        raise RuntimeError("proof_canary_browser_shape")


def run_sample(load, browser, *, observe=base.inspect, suppression_check=base.suppressed,
               progress=lambda stage, started, completed: None):
    progress("source_preflight",0,0)
    initial = load()
    history, suppressions, audits = initial
    sample = select_sample(history, audits)
    if len(sample) != 5 or len({r["record_key"] for r in sample}) != 5:
        raise RuntimeError("proof_canary_sample_invalid")

    def locked():
        if load() != initial:
            raise RuntimeError("proof_canary_source_changed")

    # Preflight all current suppressions before any network observation.
    progress("suppression_preflight",0,0)
    locked()
    denied = [suppression_check(r,suppressions) for r in sample]
    counts = Counter()
    snapshots = []
    observed_records = 0
    metadata_evidence = 0
    logical_pages = 0
    for record, blocked in zip(sample, denied):
        progress("source_readback",observed_records,observed_records)
        locked()
        if blocked:
            counts["SUPPRESSED"] += 1
            continue
        captured = {}
        def capture(label, html, page):
            if label not in {"homepage","contact"} or label in captured:
                raise RuntimeError("proof_canary_capture_invalid")
            text_only = identity_words_match(record["company"],
                        identity_text_without_contacts(" ".join(page.texts)))
            identity = base.independent_identity(page,record["company"])
            address = base.address_observed(page,record["email"])
            captured[label] = (html if address else "", text_only, identity, address)
        progress("site_observation",observed_records+1,observed_records)
        result = observe(record, contact_identity_fallback=True, evidence_observer=capture)
        progress("site_result_validation",observed_records+1,observed_records)
        base.validate_result(record,result)
        counts[result["status"]] += 1
        observed_records += 1
        logical_pages += result["pages"]
        if any(identity and not text for _,text,identity,_ in captured.values()):
            metadata_evidence += 1
        # One captured page per record; prefer the published source if proven,
        # otherwise use a captured page containing the same exact address.
        labels = (["contact","homepage"] if result["reason"]=="exact_contact_address"
                  else ["homepage","contact"])
        for label in labels:
            entry = captured.get(label)
            if entry is not None and entry[3]:
                snapshots.append(dict(html=entry[0], email=record["email"]))
                break
        progress("source_readback",observed_records,observed_records)
        locked()
    progress("browser_observation",observed_records,observed_records)
    views = browser(snapshots) if snapshots else []
    if not isinstance(views,list) or len(views)!=len(snapshots):
        raise RuntimeError("proof_canary_browser_count")
    both = one = neither = unobserved = 0
    for item in views:
        if not isinstance(item,dict) or set(item)!={"mobile","desktop"}:
            raise RuntimeError("proof_canary_browser_shape")
        for view in item.values():
            validate_view(view)
        m,d=item["mobile"],item["desktop"]
        if not (m["observed"] and d["observed"]):
            unobserved+=1
        elif m["visible"] and d["visible"]:
            both+=1
        elif m["visible"] or d["visible"]:
            one+=1
        else:
            neither+=1
    progress("final_readback",observed_records,observed_records)
    locked()
    return dict(scope=5, inspected=observed_records, outcomes=dict(counts),
                extra_metadata_identity_observations=metadata_evidence,
                logical_page_attempts=logical_pages, snapshot_pages=len(snapshots),
                inline_visible_both=both, inline_visible_one=one,
                inline_visible_neither=neither, inline_unobserved=unobserved,
                browser_mode="ISOLATED_INLINE_RENDER_NOT_FULL_LIVE_PAGE",
                discovery_calls=0, paid_calls=0, emails_sent=0,
                private_writes=0, production_acceptance=False,
                source_readback="PASS")


def run_for_owner(event):
    from leads_chat_command import validate
    mode = validate(event,event_name=os.environ.get("GITHUB_EVENT_NAME",""))
    if mode not in {MODE, RECOVERY_MODE} or os.environ.get("GITHUB_RUN_ATTEMPT")!="1":
        raise RuntimeError("proof_canary_owner_gate")
    from registry_readonly import authorized_session, load_discovery_snapshot
    from fast_website_evidence import _read
    state = dict(stage="recovery_history", started=0, completed=0)
    conn = None
    snapshot_skips = 0

    def progress(stage, started, completed):
        state.update(stage=stage,started=started,completed=completed)

    def load():
        suppressions, history=load_discovery_snapshot(session=conn)
        return history,suppressions,_read(conn,"OpportunityAudits!A1:G10000")

    def browser(batch):
        nonlocal snapshot_skips
        views, skipped = render_browser(batch, workspace, workspace/"designchecker")
        snapshot_skips = skipped
        return views

    try:
        with redirect_stdout(StringIO()),redirect_stderr(StringIO()):
            if mode == RECOVERY_MODE:
                verify_failed_source(fetch_run)
            progress("browser_preflight",0,0)
            workspace=Path(os.environ["GITHUB_WORKSPACE"])
            browser_preflight(workspace, workspace/"designchecker")
            progress("registry_auth",0,0)
            conn=PacedRegistrySession(authorized_session())
            receipt=run_sample(load,browser,progress=progress)
            receipt.update(registry_reads=conn.requests,
                           registry_peak_65_seconds=conn.peak_window,
                           snapshot_size_skips=snapshot_skips,
                           recovered_failed_run=(FAILED_RUN if mode==RECOVERY_MODE else None))
    except Exception as error:
        # Fixed stages, numeric counters and an allowlisted reason only.
        reason = conn.error if conn is not None and conn.error else failure_code(error)
        print("EMAIL_PROOF_FAILURE="+json.dumps(dict(state,reason=reason,
              registry_reads=conn.requests if conn is not None else 0,
              registry_peak_65_seconds=conn.peak_window if conn is not None else 0,
              private_writes=0),sort_keys=True,separators=(",",":")))
        raise RuntimeError("proof_canary_failed") from None
    print("EMAIL_PROOF_CANARY="+json.dumps(receipt,sort_keys=True,separators=(",",":")))
