"""One read-only, five-record proof canary of already-audited identity gaps.

No new lead, register write, website discovery, additional browser requests or
approval. A static inline-render diagnostic is not full live browser evidence.
"""
from collections import Counter
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import subprocess

import email_publication_audit as base
import email_publication_gap_retest as gap
from verify_official_lead import identity_words_match, identity_text_without_contacts

MODE = "EMAIL_PROOF_CANARY_2097"
EXPECTED = {"PUBLISHED": 1566, "BLOCKED": 203, "NOT_OBSERVED": 7, "SUPPRESSED": 321}
REASONS = {"contact_identity_address_unconfirmed": 89, "homepage_identity_unverified": 18}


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


def run_sample(load, browser, *, observe=base.inspect, suppression_check=base.suppressed):
    initial = load()
    history, suppressions, audits = initial
    sample = select_sample(history, audits)
    if len(sample) != 5 or len({r["record_key"] for r in sample}) != 5:
        raise RuntimeError("proof_canary_sample_invalid")

    def locked():
        if load() != initial:
            raise RuntimeError("proof_canary_source_changed")

    # Preflight all current suppressions before any network observation.
    locked()
    denied = [suppression_check(r,suppressions) for r in sample]
    counts = Counter()
    snapshots = []
    observed_records = 0
    metadata_evidence = 0
    logical_pages = 0
    for record, blocked in zip(sample, denied):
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
        result = observe(record, contact_identity_fallback=True, evidence_observer=capture)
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
        locked()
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
    if (validate(event,event_name=os.environ.get("GITHUB_EVENT_NAME",""))!=MODE
            or os.environ.get("GITHUB_RUN_ATTEMPT")!="1"):
        raise RuntimeError("proof_canary_owner_gate")
    from registry_readonly import authorized_session, load_discovery_snapshot
    from fast_website_evidence import _read
    conn=authorized_session()

    def load():
        suppressions, history=load_discovery_snapshot(session=conn)
        return history,suppressions,_read(conn,"OpportunityAudits!A1:G10000")

    def browser(batch):
        workspace=Path(os.environ["GITHUB_WORKSPACE"])
        env={k:os.environ[k] for k in ("PATH","HOME","TMPDIR","PLAYWRIGHT_BROWSERS_PATH")
             if k in os.environ}
        result=subprocess.run(["node",str(workspace/"scripts/publication_visibility.mjs"),
                               "--stdin",str(workspace/"designchecker")],
                              input=json.dumps(batch,ensure_ascii=False),text=True,
                              capture_output=True,env=env,timeout=180,check=False)
        if result.returncode:
            raise RuntimeError("proof_canary_browser_unavailable")
        return json.loads(result.stdout)

    # All exception details, HTML and private data remain suppressed.
    try:
        with redirect_stdout(StringIO()),redirect_stderr(StringIO()):
            receipt=run_sample(load,browser)
    except Exception:
        raise RuntimeError("proof_canary_failed") from None
    print("EMAIL_PROOF_CANARY="+json.dumps(receipt,sort_keys=True,separators=(",",":")))
