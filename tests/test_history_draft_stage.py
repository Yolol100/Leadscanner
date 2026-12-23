"""Synthetic-only stage tests; no network, Sheets writes or real identities."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import history_draft_stage as h
from registry_readonly import DRAFT_QUEUE_HEADERS


def record(i):
    return {"record_key": f"History:{i:024x}", "source_sha256": f"{i:064x}",
            "history_number": i+2, "run_id": "12345678",
            "company": f"Examplebedrijf {i}", "website": f"https://example{i}.example/",
            "email": f"info@example{i}.example", "official_url": f"https://example{i}.example/contact",
            "recorded_at": "2026-01-01T00:00:00Z"}


def fake_proof(r):
    return ({"company": r["company"], "email": r["email"],
             "source_url": r["official_url"], "plaats": "Rotterdam", "dienst": "restaurant",
             "branch": "restaurants", "template_id": h.branch_concepts.TEMPLATE_ID,
             "naam": "", "checked_at": h.utc(), "place_evidence": "1234 AB Rotterdam | "+r["official_url"],
             "service_evidence": {"term": "restaurant", "excerpt": "Ons restaurant",
                                  "source_url": r["official_url"]},
             "publication_reason": "exact_contact_address"}, "ready")


def fixture(n=4):
    pool = [record(i) for i in range(n)]
    queue = [list(DRAFT_QUEUE_HEADERS)]
    return pool, queue, lambda: (pool, ["complete suppression fixture"], deepcopy(queue))


def never_suppressed(*args):
    return False


class HistoryDraftStage(unittest.TestCase):
    def test_existing_audits_require_complete_retest(self):
        r = record(1)
        p = record(2)
        with patch.object(h.gap, "select", return_value=([r, p], "cohort",
                  {r["record_key"]: {"status": "PUBLISHED"}, p["record_key"]: {"status": "BLOCKED"}}, [p])):
            with patch.object(h.gap, "readback", return_value={}):
                with self.assertRaisesRegex(RuntimeError, "publication_retest_incomplete"):
                    h.verified_pool([], [])
            with patch.object(h.gap, "readback", return_value={p["record_key"]: {"status": "PUBLISHED"}}):
                self.assertEqual(h.verified_pool([], []), [r, p])

    def test_plan_dedup_parent_domain_and_suppression(self):
        a, b, c, d = (record(i) for i in range(4))
        b["website"] = "https://child.example0.example/"
        b["official_url"] = b["website"] + "contact"
        c["email"] = "somebody@example2.example"
        selected = h.select_records([a,b,c,d], [], 500,
                                    suppressed=lambda r, _: r == d)
        self.assertEqual(selected, [a])
        with self.assertRaises(ValueError):
            h.select_records([a], [], 501, suppressed=never_suppressed)

    def test_exact_publication_page_and_service_place(self):
        r = record(1)
        def inspector(record, evidence_observer):
            evidence_observer("homepage", "", SimpleNamespace(texts=["Ons restaurant. 1234 AB Rotterdam. info@example1.example"]))
            return {"status":"PUBLISHED","reason":"exact_homepage_address","source_url":record["website"],"pages":1}
        with patch.object(h, "services", return_value={"restaurants": "restaurant"}):
            evidence, reason = h.inspect_existing(r, inspector=inspector)
        self.assertEqual(reason, "ready")
        self.assertEqual(evidence["plaats"], "Rotterdam")
        self.assertEqual(evidence["dienst"], "restaurant")
        self.assertTrue(evidence["place_evidence"].endswith(r["website"]))
        row = h.draft_for(r,evidence)
        self.assertEqual(row["subject"], "Beveelt ChatGPT jouw bedrijf aan?")
        self.assertIs(row["verzendgereed"],False)
        self.assertTrue(row["body"].startswith("Hallo,\n"))
        self.assertIn("een restaurant in Rotterdam", row["body"])
        self.assertEqual(row["draft_id"], h.draft_for(r,evidence)["draft_id"])

    def test_no_guess_place_or_service_and_no_other_page_mix(self):
        r=record(2)
        def fake(text, source="homepage"):
            def f(record, evidence_observer):
                if source=="contact":
                    evidence_observer("homepage","",SimpleNamespace(texts=["Ons restaurant. 1234 AB Rotterdam."]))
                evidence_observer(source,"",SimpleNamespace(texts=[text]))
                return {"status":"PUBLISHED","reason":"exact_homepage_address" if source=="homepage" else "exact_contact_address",
                        "source_url":record["website"] if source=="homepage" else record["official_url"],
                        "pages":1 if source=="homepage" else 2}
            return f
        with patch.object(h,"services", return_value={"restaurants":"restaurant","bloemisten":"bloemist"}):
            self.assertEqual(h.inspect_existing(r,inspector=fake("Ons restaurant."))[1],"plaats_not_proved")
            self.assertEqual(h.inspect_existing(r,inspector=fake("Ons restaurant. 1234 AB Rotterdam. Onze bloemist."))[1],"dienst_not_unique")
            self.assertEqual(h.inspect_existing(r,inspector=fake("Contact info@example2.example", "contact"))[1],"plaats_not_proved")

    def test_active_missing_default_branches_exact_page(self):
        r = record(3)
        for branch, dienst, own in (("bakkerijen","bakkerij","Onze bakkerij"),
                                   ("slagerijen","slagerij","Onze slagerij"),
                                   ("woonwinkels","meubelwinkel","Onze meubelwinkel")):
            with self.subTest(branch=branch):
                def inspector(record, evidence_observer):
                    evidence_observer("homepage","",SimpleNamespace(texts=[own+". 1234 AB Rotterdam."]))
                    return {"status":"PUBLISHED","reason":"exact_homepage_address","source_url":record["website"],"pages":1}
                with patch.object(h.branch_concepts, "prepare_source", wraps=h.branch_concepts.prepare_source) as fold:
                    evidence, reason = h.inspect_existing(r, inspector=inspector)
                self.assertEqual(fold.call_count, 1)
                self.assertEqual(reason,"ready")
                self.assertEqual((evidence["branch"],evidence["dienst"]),(branch,dienst))
                row = h.draft_for(r,evidence)
                self.assertIn("een "+dienst+" in Rotterdam,", row["body"])
                self.assertIs(row["verzendgereed"], False)
                self.assertNotIn("[",row["body"])

    def test_saved_draft_exact_copy_flag_and_source_binding(self):
        r=record(1)
        evidence,_=fake_proof(r)
        draft=h.draft_for(r,evidence)
        self.assertTrue(h.valid_saved_draft(r,evidence,draft))
        self.assertFalse(h.valid_saved_draft(r,evidence,dict(draft,verzendgereed=True)))
        self.assertFalse(h.valid_saved_draft(r,evidence,dict(draft,body="unapproved")))
        unflagged=dict(draft); del unflagged["verzendgereed"]
        self.assertFalse(h.valid_saved_draft(r,evidence,unflagged))
        other=dict(evidence,source_url="https://unrelated.example/contact",
                   place_evidence="1234 AB Rotterdam | https://unrelated.example/contact",
                   service_evidence=dict(evidence["service_evidence"],source_url="https://unrelated.example/contact"))
        with self.assertRaisesRegex(RuntimeError,"fresh_email_result_conflict"):
            h.draft_for(r,other)

    def test_batch_post_read_suppression_change(self):
        pool, queue, _ = fixture(2)
        calls = 0
        def loader():
            nonlocal calls
            calls += 1
            return pool, [] if calls<3 else [pool[0]["record_key"]], deepcopy(queue)
        with tempfile.TemporaryDirectory() as d:
            ledger = h.prepare(Path(d)/"plan.db",2,loader=loader,
                               suppressed=lambda r,s:r["record_key"] in s)
            result=ledger.check_batch(25,loader=loader,inspect=fake_proof,
                                      suppressed=lambda r,s:r["record_key"] in s)
            self.assertEqual((result["attempted"],result["ready"]),(2,1))
            self.assertEqual(ledger.stats(),{"blocked":1,"ready":1})
            ledger.close()

    def test_500_benchmark_batches_and_restart(self):
        pool, queue, loader = fixture(505)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"plan.db"
            ledger = h.prepare(path,500,loader=loader,suppressed=never_suppressed)
            self.assertEqual(ledger.stats(),{"pending":505})
            self.assertEqual(os.stat(path).st_mode & 0o777,0o600)
            a=ledger.check_batch(25,loader=loader,inspect=fake_proof,suppressed=never_suppressed)
            b=ledger.check_batch(50,loader=loader,inspect=fake_proof,suppressed=never_suppressed)
            self.assertEqual((a["attempted"],a["ready"],b["attempted"],b["ready"]),(25,25,50,50))
            ledger.close()
            ledger=h.Ledger(path)
            self.assertEqual(ledger.stats(),{"pending":430,"ready":75})
            while ledger.check_batch(50,loader=loader,inspect=fake_proof,suppressed=never_suppressed)["attempted"]:
                pass
            self.assertEqual(ledger.stats(),{"pending":5,"ready":500})
            self.assertEqual(ledger.progress()["status"],"complete")
            ledger.close()
            print(f"SYNTHETIC_BENCHMARK 25={a['duration_ms']}ms 50={b['duration_ms']}ms stage=500/500 real_visits=0")

    def test_approved_continuation_stops_at_accepted_goal_not_attempt_goal(self):
        pool, queue, loader = fixture(80)
        with tempfile.TemporaryDirectory() as d:
            ledger = h.prepare(Path(d)/"plan.db",25,loader=loader,suppressed=never_suppressed)
            def inspect(record):
                return fake_proof(record) if record["history_number"] % 2 == 0 else (None,"plaats_not_proved")
            first=ledger.check_batch(25,loader=loader,inspect=inspect,suppressed=never_suppressed)
            self.assertEqual((first["attempted"],first["ready"]),(25,13))
            self.assertEqual(ledger.progress()["status"],"continuation_approval_required")
            self.assertEqual(ledger.check_batch(25,loader=loader,inspect=inspect,suppressed=never_suppressed)["attempted"],0)
            with self.assertRaises(RuntimeError):ledger.authorize_continuation(25)
            ledger.authorize_continuation(25,owner_approved=True)
            while ledger.check_batch(25,loader=loader,inspect=inspect,suppressed=never_suppressed)["attempted"]:pass
            p=ledger.progress()
            self.assertEqual(p["ready"],25);self.assertEqual(p["checked"],49);self.assertEqual(p["status"],"complete")
            ledger.close()

    def test_private_handoff_checks_exact_own_queue_row_and_new_suppression(self):
        pool, queue, _ = fixture(2)
        add_extra=False
        def loader():
            excl=[]
            for n,q in enumerate(queue[1:],2):
                r=dict(zip(DRAFT_QUEUE_HEADERS,q))
                excl.append({"identity":h.candidate_identity(dict(company=r["company"],website=r["source_url"],email=r["email"])),
                             "source":"DraftQueue","draft_id":r["draft_id"],"row_number":n,"status":"draft_queued"})
            if add_extra:excl.append({"source":"external","company":pool[0]["company"]})
            return pool,excl,deepcopy(queue)
        def suppressed(r,s):
            return any(x.get("company")==r["company"] or x.get("identity",{}).get("company")==h.candidate_identity(r)["company"] for x in s)
        with tempfile.TemporaryDirectory() as d:
            ledger=h.prepare(Path(d)/"plan.db",2,loader=loader,suppressed=suppressed)
            ledger.check_batch(25,loader=loader,inspect=fake_proof,suppressed=suppressed)
            def append(rows):queue.extend([[r[c] for c in DRAFT_QUEUE_HEADERS] for r in rows])
            self.assertEqual(ledger.flush_queue(25,owner_approved=True,loader=loader,writer=append,suppressed=suppressed),{"confirmed":2})
            with self.assertRaises(RuntimeError):ledger.private_queue_batch(1,loader=loader,suppressed=suppressed)
            got=ledger.private_queue_batch(1,owner_approved=True,loader=loader,suppressed=suppressed)
            self.assertEqual(len(got),1);self.assertTrue(ledger.mailbox_row_allowed(got[0],loader=loader,suppressed=suppressed))
            later=ledger.private_queue_batch(25,owner_approved=True,skip_confirmed_ids=[got[0]["draft_id"]],loader=loader,suppressed=suppressed)
            self.assertEqual(len(later),1)
            add_extra=True
            self.assertFalse(ledger.mailbox_row_allowed(got[0],loader=loader,suppressed=suppressed))
            modified=dict(later[0],body="tampered")
            self.assertFalse(ledger.mailbox_row_allowed(modified,loader=loader,suppressed=suppressed))
            ledger.close()

    def test_queue_unknown_no_retry_and_exact_reconcile(self):
        pool, queue, loader = fixture(2)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"plan.db"
            ledger=h.prepare(path,2,loader=loader,suppressed=never_suppressed)
            ledger.check_batch(25,loader=loader,inspect=fake_proof,suppressed=never_suppressed)
            seen=[]
            def unknown(rows):
                seen.extend(rows)
                raise TimeoutError()
            with self.assertRaises(RuntimeError):
                ledger.flush_queue(25,loader=loader,writer=unknown,suppressed=never_suppressed)
            result=ledger.flush_queue(25,owner_approved=True,loader=loader,writer=unknown,suppressed=never_suppressed)
            self.assertEqual(result,{"unknown":2})
            self.assertEqual(len(seen),2)
            ledger.close()
            ledger=h.Ledger(path)
            result=ledger.flush_queue(25,owner_approved=True,loader=loader,writer=unknown,suppressed=never_suppressed)
            self.assertEqual(result,{"unknown":2})
            self.assertEqual(len(seen),2)
            queue.extend([[r[c] for c in DRAFT_QUEUE_HEADERS] for r in seen])
            result=ledger.flush_queue(25,owner_approved=True,loader=loader,writer=unknown,suppressed=never_suppressed)
            self.assertEqual(result,{"confirmed":2})
            self.assertEqual(len(seen),2)
            ledger.close()

    def test_queue_append_lost_ack_reconciled(self):
        pool, queue, loader=fixture(2)
        with tempfile.TemporaryDirectory() as d:
            ledger=h.prepare(Path(d)/"plan.db", 2,loader=loader,suppressed=never_suppressed)
            ledger.check_batch(25,loader=loader,inspect=fake_proof,suppressed=never_suppressed)
            def append(rows):
                queue.extend([[r[c] for c in DRAFT_QUEUE_HEADERS] for r in rows])
                raise TimeoutError()
            out=ledger.flush_queue(25,owner_approved=True,loader=loader,writer=append,suppressed=never_suppressed)
            self.assertEqual(out,{"confirmed":2})
            self.assertEqual(len(queue),3)
            ledger.close()

if __name__=="__main__":
    unittest.main()
