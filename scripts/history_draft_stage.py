"""Owner-reviewed preparation of existing historical leads; no discovery or mail.

The existing validated audit ledger selects the candidates; current, bounded
official-site rechecks prove the exact general business inbox, place and service.
This is an isolated candidate: no workflow trigger is registered. Private state
must live on one durable owner-controlled runner, never on GitHub/public logs.
"""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import time

import branch_concepts
import draft_preview
import email_publication_audit as publication
import email_publication_gap_retest as gap
from dedupe_preflight import DomainOverlapIndex, candidate_identity
from fast_website_evidence import _extract_plaats
from registry_readonly import DRAFT_QUEUE_HEADERS, DRAFT_QUEUE_ID
from target_scope import is_blocked_place
from verify_official_lead import BRANCH_PROOF, GENERAL, MAIL_RE, norm

MAX_PLAN = 500
MAX_PINNED_POOL = 2097
BATCHES = (25, 50)
WORKERS = 4
PROOF_TTL = 24 * 3600
ACTION = branch_concepts.ACTION


def utc():
    return datetime.now(timezone.utc).isoformat()


def dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def verified_pool(history, audits):
    """Revalidate both existing immutable audit ledgers, including gap readback."""
    records, cohort, original, pending = gap.select(history, audits)
    retests = gap.readback(records, cohort, original, pending, audits, gap.SOURCE_RUN, None)
    if len(retests) != len(pending):
        raise RuntimeError("publication_retest_incomplete")
    current = dict(original)
    current.update(retests)
    return [r for r in records if current[r["record_key"]]["status"] == "PUBLISHED"]


def read_snapshot():
    """All source reads use the existing read-only auth path and full suppressions."""
    from registry_readonly import authorized_session, load_discovery_snapshot, read_values
    from fast_website_evidence import _read
    reader = authorized_session()
    suppressions, history = load_discovery_snapshot(reader)
    audits = _read(reader, "OpportunityAudits!A:G")
    queue = read_values(reader, DRAFT_QUEUE_ID, "DraftQueue")
    if not queue or queue[0] != DRAFT_QUEUE_HEADERS:
        raise RuntimeError("draft_queue_headers_invalid")
    return verified_pool(history, audits), suppressions, queue


def select_records(records, suppressions, limit, *, suppressed=publication.suppressed):
    if type(limit) is not int or not 1 <= limit <= MAX_PLAN:
        raise ValueError("history_draft_limit_invalid")
    return select_pool(records, suppressions, limit=limit, suppressed=suppressed)


def select_pool(records, suppressions, *, limit=MAX_PINNED_POOL, suppressed=publication.suppressed):
    if type(limit) is not int or not 1 <= limit <= MAX_PINNED_POOL:
        raise ValueError("history_pool_limit_invalid")
    names, emails, domains = set(), set(), DomainOverlapIndex()
    chosen = []
    # Preserve pinned historical order; never discover or switch to another domain.
    for record in records:
        if len(chosen) == limit:
            break
        candidate = candidate_identity(record)
        email = record["email"]
        if (not MAIL_RE.fullmatch(email) or email.split("@")[0].casefold() not in GENERAL
                or not candidate["company"] or not candidate["domains"] or not candidate["emails"]):
            continue
        if (candidate["company"] in names or candidate["emails"] & emails
                or any(domains.matches(d) for d in candidate["domains"])):
            continue
        if suppressed(record, suppressions):
            continue
        chosen.append(record)
        names.add(candidate["company"])
        emails.update(candidate["emails"])
        domains.update(candidate["domains"])
    return chosen


@lru_cache(maxsize=1)
def services():
    return dict(branch_concepts.SERVICE)


def inspect_existing(record, *, inspector=publication.inspect):
    """Exact email witness + place and service from the same actual official page.

    Reuse the existing strict robots/public-target/identity verifier, no extra
    requests. If the published-address page lacks enough evidence, skip rather
    than guessing or scanning the rest of the website.
    """
    pages = []
    def capture(label, _html, parsed):
        pages.append((label, " ".join(parsed.texts)))
    try:
        outcome = inspector(record, evidence_observer=capture)
        publication.validate_result(record, outcome)
    except Exception:
        return None, "official_check_failed"
    if outcome["status"] != "PUBLISHED":
        return None, "address_not_freshly_published"
    wanted = "homepage" if outcome["reason"] == "exact_homepage_address" else "contact"
    matches = [text for label, text in pages if label == wanted]
    if len(matches) != 1 or len(pages) > 2:
        return None, "publication_page_missing"
    sources = [(outcome["source_url"], matches[0])]
    place, place_source = _extract_plaats(sources)
    if not place or not place_source:
        return None, "plaats_not_proved"
    candidates = []
    folded_source = branch_concepts.prepare_source(matches[0])
    for branch, dienst in services().items():
        if branch not in BRANCH_PROOF:
            continue
        if is_blocked_place(norm(record["company"]), norm(dienst),
                            allow_online=branch in ACTION):
            continue
        action = branch_concepts.action_proof(branch, matches[0], outcome["source_url"], folded_source)
        if branch in ACTION and not action:
            continue
        proof = branch_concepts.service_proof(branch, matches[0], outcome["source_url"], folded_source)
        if proof:
            candidates.append((branch, dienst, proof, action))
    if len(candidates) != 1:
        return None, "dienst_not_unique"
    branch, dienst, proof, action = candidates[0]
    return {
        "company": record["company"], "email": record["email"],
        "source_url": outcome["source_url"], "plaats": place,
        "dienst": dienst, "branch": branch, "template_id": branch_concepts.TEMPLATE_ID,
        "naam": "", "checked_at": utc(),
        "place_evidence": place_source, "service_evidence": proof,
        "publication_reason": outcome["reason"], "action_evidence": action,
    }, "ready"


def draft_for(record, evidence):
    if (evidence["company"] != record["company"] or evidence["email"] != record["email"]
            or not evidence.get("place_evidence") or not evidence.get("service_evidence")
            or evidence.get("publication_reason") not in
            {"exact_homepage_address", "exact_contact_address"}):
        raise RuntimeError("draft_proof_binding_invalid")
    publication.validate_result(record, {"status": "PUBLISHED",
        "reason": evidence["publication_reason"], "source_url": evidence.get("source_url"),
        "pages": 1 if evidence["publication_reason"] == "exact_homepage_address" else 2})
    row, reason = branch_concepts.render_history(evidence)
    if reason or not row:
        raise RuntimeError("draft_template_incomplete")
    # Stable ID across reruns/uncertain writes; the timestamp and exact content
    # are committed privately to the ledger before touching the private queue.
    row["draft_id"] = "draft-" + hashlib.sha256(
        ("historical-draft-v1\0" + record["record_key"]).encode()).hexdigest()[:32]
    return row


def valid_saved_draft(record, evidence, row):
    """Rerender exact approved copy before private queue/mailbox handoff."""
    try:
        if row.get("verzendgereed") is not False:
            return False
        expected = draft_for(record, evidence)
        created = datetime.fromisoformat(row["created_at"])
        if created.tzinfo is None or created > datetime.now(timezone.utc):
            return False
        expected["created_at"] = row["created_at"]
        return row == expected
    except (ValueError, TypeError, KeyError, RuntimeError, AttributeError):
        return False


class Ledger:
    """One durable, private sqlite ledger and process lock; no public artifacts."""
    def __init__(self, path):
        self.path = Path(path)
        if self.path.exists():
            info = self.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise RuntimeError("private_ledger_permissions_invalid")
        else:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
        self.db = sqlite3.connect(self.path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS stage (
            position INTEGER PRIMARY KEY, record_key TEXT UNIQUE NOT NULL,
            source TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            reason TEXT NOT NULL DEFAULT '', evidence TEXT, draft TEXT,
            queue_state TEXT NOT NULL DEFAULT 'unwritten')""")
        self.db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self.db.commit()

    @contextmanager
    def lock(self):
        fd = os.open(str(self.path) + ".lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            if os.fstat(fd).st_mode & 0o077:
                raise RuntimeError("private_ledger_lock_permissions_invalid")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)

    def close(self):
        self.db.close()

    def pin(self, records, goal=MAX_PLAN):
        if (type(goal) is not int or not 1 <= goal <= MAX_PLAN
                or not 1 <= len(records) <= MAX_PINNED_POOL):
            raise ValueError("empty_or_oversized_history_plan")
        values = [(i, r["record_key"], dump(r)) for i, r in enumerate(records)]
        with self.lock(), self.db:
            existing = self.db.execute("SELECT position,record_key,source FROM stage ORDER BY position").fetchall()
            if existing:
                if existing != values or int(self.db.execute("SELECT value FROM meta WHERE key='goal'").fetchone()[0]) != goal:
                    raise RuntimeError("pinned_history_plan_changed")
            else:
                self.db.executemany("INSERT INTO stage(position,record_key,source) VALUES(?,?,?)", values)
                self.db.executemany("INSERT INTO meta VALUES(?,?)",
                    [("plan_count",str(len(values))),("goal",str(goal)),
                     ("attempt_budget",str(min(goal,len(values))))])

    def stats(self):
        return dict(self.db.execute("SELECT status,count(*) FROM stage GROUP BY status"))

    def progress(self):
        meta = dict(self.db.execute("SELECT key,value FROM meta"))
        counts = self.stats()
        ready = counts.get("ready", 0)
        checked = ready + counts.get("blocked", 0)
        goal, budget = int(meta["goal"]), int(meta["attempt_budget"])
        state = ("complete" if ready == goal else "pool_exhausted" if not counts.get("pending",0)
                 else "continuation_approval_required" if checked == budget else "partial")
        return dict(goal=goal, ready=ready, checked=checked, attempt_budget=budget,
                    remaining_pinned=counts.get("pending",0), status=state)

    def authorize_continuation(self, additional_checks, *, owner_approved=False):
        """Explicit extra existing-cohort checks, never more than 500 drafts."""
        if (owner_approved is not True or type(additional_checks) is not int
                or additional_checks not in BATCHES):
            raise RuntimeError("history_continuation_not_approved")
        with self.lock(), self.db:
            p = self.progress()
            if p["status"] != "continuation_approval_required":
                raise RuntimeError("history_continuation_not_needed")
            budget = min(p["attempt_budget"] + additional_checks,
                         p["checked"] + p["remaining_pinned"])
            self.db.execute("UPDATE meta SET value=? WHERE key='attempt_budget'", (str(budget),))
            return self.progress()

    def _source_check(self, target, pool, suppressions, suppressed):
        current = {r["record_key"]: r for r in pool}.get(target["record_key"])
        if current != target:
            return "source_snapshot_changed"
        if suppressed(target, suppressions):
            return "historical_suppression"
        return ""

    def check_batch(self, size, *, loader=read_snapshot, inspect=inspect_existing,
                    suppressed=publication.suppressed):
        if type(size) is not int or size not in BATCHES:
            raise ValueError("history_draft_batch_invalid")
        with self.lock():
            p = self.progress()
            allowed = min(size, p["goal"] - p["ready"], p["attempt_budget"] - p["checked"])
            if allowed <= 0:
                return {"attempted": 0, "ready": 0, "duration_ms": 0}
            selected = [json.loads(r[0]) for r in self.db.execute(
                "SELECT source FROM stage WHERE status='pending' ORDER BY position LIMIT ?", (allowed,))]
            if not selected:
                return {"attempted": 0, "ready": 0, "duration_ms": 0}
            start = time.monotonic()
            pool, exclusions, _ = loader()
            denied = {r["record_key"]: self._source_check(r, pool, exclusions, suppressed) for r in selected}
            def run(record):
                reason = denied[record["record_key"]]
                if reason:
                    return None, reason
                return inspect(record)
            # Plan already deduplicates company/parent-domain/email. Only one
            # worker visits any given domain, and only one local writer commits.
            with ThreadPoolExecutor(max_workers=WORKERS) as workers:
                results = list(workers.map(run, selected))
            current_pool, current_exclusions, _ = loader()
            count = 0
            with self.db:
                for record, (evidence, reason) in zip(selected, results):
                    after_reason = self._source_check(record, current_pool, current_exclusions, suppressed)
                    if after_reason:
                        evidence, reason = None, after_reason
                    draft = draft_for(record, evidence) if evidence else None
                    count += int(bool(draft))
                    self.db.execute("UPDATE stage SET status=?, reason=?, evidence=?, draft=? WHERE record_key=?",
                        ("ready" if draft else "blocked", reason, dump(evidence) if evidence else None,
                         dump(draft) if draft else None, record["record_key"]))
            return {"attempted": len(selected), "ready": count,
                    "duration_ms": round((time.monotonic() - start) * 1000)}

    def flush_queue(self, size, *, owner_approved=False, loader=read_snapshot,
                    writer=draft_preview.store_drafts, suppressed=publication.suppressed):
        """Exact bounded private DraftQueue append; unknown outcomes never replay.

        This method is NOT exposed by any workflow/CLI trigger. Authorize only
        after a reviewed benchmark and secure runner + mailbox reconciliation.
        No mailbox functionality is included in Leadscanner.
        """
        if owner_approved is not True or type(size) is not int or size not in BATCHES:
            raise RuntimeError("queue_append_not_owner_approved")
        with self.lock():
            rows = self.db.execute("SELECT record_key,source,evidence,draft,queue_state FROM stage "
                "WHERE status='ready' AND queue_state IN ('unknown','unwritten') ORDER BY position LIMIT ?", (size,)).fetchall()
            pool, exclusions, raw_queue = loader()
            if not raw_queue or raw_queue[0] != DRAFT_QUEUE_HEADERS:
                raise RuntimeError("draft_queue_headers_invalid")
            queue = {}
            for r in raw_queue[1:]:
                if not r or not any(r):
                    continue
                if len(r) != len(DRAFT_QUEUE_HEADERS) or r[0] in queue:
                    raise RuntimeError("draft_queue_ambiguous")
                queue[r[0]] = r
            pending = []
            with self.db:
                for key, source, evidence, draft, state in rows:
                    record, proof, row = json.loads(source), json.loads(evidence), json.loads(draft)
                    if not valid_saved_draft(record, proof, row):
                        raise RuntimeError("draft_review_state_invalid")
                    expected = [row[c] for c in DRAFT_QUEUE_HEADERS]
                    found = queue.get(row["draft_id"])
                    if found is not None:
                        if found != expected:
                            raise RuntimeError("draft_id_collision")
                        self.db.execute("UPDATE stage SET queue_state='confirmed' WHERE record_key=?", (key,))
                    elif state == "unknown":
                        # Absence is not proof an earlier uncertain append cannot arrive.
                        continue
                    elif self._source_check(record, pool, exclusions, suppressed):
                        self.db.execute("UPDATE stage SET queue_state='blocked' WHERE record_key=?", (key,))
                    elif not 0 <= (datetime.now(timezone.utc) - datetime.fromisoformat(proof["checked_at"])).total_seconds() < PROOF_TTL:
                        self.db.execute("UPDATE stage SET queue_state='blocked' WHERE record_key=?", (key,))
                    else:
                        self.db.execute("UPDATE stage SET queue_state='unknown' WHERE record_key=?", (key,))
                        pending.append((key, row))
            if pending:
                try:
                    writer([dict((c, row[c]) for c in DRAFT_QUEUE_HEADERS) for _, row in pending])
                except Exception:
                    pass
                # Always reconcile exact readback, including on exception.
                _, _, actual = loader()
                if actual[:len(raw_queue)] == raw_queue:
                    expected = [[row[c] for c in DRAFT_QUEUE_HEADERS] for _, row in pending]
                    if actual[len(raw_queue):] == expected:
                        with self.db:
                            self.db.executemany("UPDATE stage SET queue_state='confirmed' WHERE record_key=?",
                                                [(key,) for key, _ in pending])
            return dict(self.db.execute("SELECT queue_state,count(*) FROM stage WHERE status='ready' GROUP BY queue_state"))


    def mailbox_row_allowed(self, row, *, loader=read_snapshot,
                            suppressed=publication.suppressed):
        """Revalidate precisely its own confirmed queue row, excluding no other
        suppression. For a separate already-approved Drafts-only adapter.
        No mailbox call takes place in Leadscanner.
        """
        identifier = row.get("draft_id")
        found = [x for x in self.db.execute("SELECT source,evidence,draft FROM stage "
                 "WHERE status='ready' AND queue_state='confirmed'") if json.loads(x[2]).get("draft_id") == identifier]
        if len(found)!=1:
            return False
        source, evidence, saved = map(json.loads,found[0])
        if (not valid_saved_draft(source, evidence, saved)
                or row != {c: saved[c] for c in DRAFT_QUEUE_HEADERS}):
            return False
        if not 0 <= (datetime.now(timezone.utc)-datetime.fromisoformat(evidence["checked_at"])).total_seconds() < PROOF_TTL:
            return False
        pool, exclusions, raw_queue = loader()
        expected = [row[c] for c in DRAFT_QUEUE_HEADERS]
        exact = [i for i,q in enumerate(raw_queue[1:],2) if q and q[0]==identifier]
        if len(exact)!=1 or raw_queue[exact[0]-1]!=expected:
            return False
        own = [x for x in exclusions if x.get("source")=="DraftQueue"
               and x.get("draft_id")==identifier and x.get("row_number")==exact[0]
               and x.get("status")=="draft_queued"]
        if len(own)!=1 or own[0].get("identity")!=candidate_identity(
                dict(company=row["company"],website=row["source_url"],email=row["email"])):
            return False
        return not self._source_check(source,pool,[x for x in exclusions if x is not own[0]],suppressed)

    def private_queue_batch(self, size, *, owner_approved=False, skip_confirmed_ids=(),
                            loader=read_snapshot, suppressed=publication.suppressed):
        """Private, in-process handoff only. Never serialize to stdout/log/artifact."""
        if owner_approved is not True or type(size) is not int or size not in (1,25,50):
            raise RuntimeError("private_queue_handoff_not_approved")
        skip=set(skip_confirmed_ids)
        out=[]
        for (raw,) in self.db.execute("SELECT draft FROM stage WHERE status='ready' AND queue_state='confirmed' ORDER BY position"):
            row=json.loads(raw)
            projected = {c: row[c] for c in DRAFT_QUEUE_HEADERS}
            if row["draft_id"] not in skip and self.mailbox_row_allowed(projected,loader=loader,suppressed=suppressed):
                out.append(projected)
                if len(out)==size:
                    break
        return out


def prepare(path, limit=MAX_PLAN, *, loader=read_snapshot, suppressed=publication.suppressed):
    """Pin current historical cohort; no HTTP site visits / writes to registers."""
    if type(limit) is not int or not 1 <= limit <= MAX_PLAN:
        raise ValueError("history_draft_limit_invalid")
    pool, exclusions, _ = loader()
    selected = select_pool(pool, exclusions, suppressed=suppressed)
    state = Ledger(path)
    state.pin(selected,goal=limit)
    return state
