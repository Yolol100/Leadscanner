"""Synthetic, network-free regression coverage for historical publication audit."""
import copy
from datetime import datetime, timezone
import json
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import leads_chat_command as cmd
import email_publication_audit as audit
from lead_audit_handoff import HISTORY_COLUMNS, AUDIT_COLUMNS
from test_leads_chat_command import versioned_event, history_row


def fixture(n=3):
    history = [list(HISTORY_COLUMNS)]
    for i in range(n):
        host = f"fixture-{i}.invalid"
        history.append(["123456", f"Fixture Brand {i}", f"https://{host}/",
                        f"info@{host}", f"https://{host}/contact", "verified_lead",
                        "", "2026-11-22T12:00:00+00:00"])
    return history, [{"fixture": 1}], [list(AUDIT_COLUMNS)]


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.h, self.s, self.a = fixture()

    def load(self):
        return copy.deepcopy((self.h, self.s, self.a))

    def store(self, rows):
        self.a.extend(copy.deepcopy(rows))

    def observe(self, r):
        return audit.result("PUBLISHED", "exact_contact_address", r["official_url"], 2)

    def run_it(self, run="99999997", **kw):
        return audit.run_audit(self.load, self.store, run, capacity=100, total=3,
                               observe=self.observe, suppression_check=lambda r,s:False, **kw)

    def test_exact_new_audit_and_resume_no_duplicate_sites(self):
        r = self.run_it()
        self.assertEqual(r["processed"], 3)
        self.assertEqual(r["confirmed_publication"], 3)
        self.assertEqual(r["prior_confirmations_reused"], 0)
        self.assertEqual(r["scan_state"], "COMPLETE")
        self.assertEqual(len(self.a), 5)
        self.assertEqual(self.a[1][1], audit.MARKER)
        after = copy.deepcopy(self.a)
        r = self.run_it("99999996")
        self.assertEqual(r["processed_this_run"], 0)
        self.assertEqual(self.a, after)

    def test_pin_and_capacity_fail_closed(self):
        with self.assertRaisesRegex(RuntimeError, "capacity"):
            audit.run_audit(self.load, self.store, "99999997", capacity=4, total=3)
        self.run_it()
        self.h[1][2] = "https://other.invalid/"
        with self.assertRaisesRegex(RuntimeError, "ledger_binding|cohort_pin_mismatch"):
            self.run_it("99999996")

    def test_suppression_not_visited_and_scan_vs_verification(self):
        worker = Mock(side_effect=self.observe)
        r = audit.run_audit(self.load, self.store, "99999997", capacity=100,
                            total=3, observe=worker,
                            suppression_check=lambda r,s:r["history_number"]==2)
        self.assertEqual(worker.call_count, 2)
        self.assertEqual(r["totals"], {"PUBLISHED": 2, "SUPPRESSED": 1})
        self.assertEqual(r["scan_state"], "COMPLETE")
        self.assertEqual(r["verification_state"], "PARTIAL")
        self.assertEqual(r["remaining"], 0)

    def test_stopping_before_deadline_preserves_pin_and_resume(self):
        r = self.run_it(deadline=time.monotonic())
        self.assertEqual(r["processed"], 0)
        self.assertEqual(r["remaining"], 3)
        self.assertEqual(len(self.a), 2)
        r = self.run_it("99999996")
        self.assertEqual(r["processed"], 3)
        self.assertEqual(len(self.a), 5)

    def test_uncertain_write_no_retry_and_no_website_request(self):
        save, worker = Mock(side_effect=TimeoutError), Mock()
        with self.assertRaisesRegex(RuntimeError, "append_unconfirmed"):
            audit.run_audit(self.load, save, "99999997", capacity=100, total=3, observe=worker)
        save.assert_called_once()
        worker.assert_not_called()

    def test_source_change_before_website_requests(self):
        changed = copy.deepcopy(self.h)
        changed[1][1] = "Changed"
        loads = Mock(side_effect=[self.load(), (changed,self.s,self.a)])
        worker, store = Mock(), Mock()
        with self.assertRaisesRegex(RuntimeError, "source_changed"):
            audit.run_audit(loads, store, "99999997", capacity=100, total=3, observe=worker)
        worker.assert_not_called()
        store.assert_not_called()

    def test_outcome_cannot_fabricate_confirmed_or_reuse_private_url(self):
        rec = audit.scope(self.h, 3)[0][0]
        for bad in [audit.result("PUBLISHED", "exact_homepage_address", "", 1),
                    audit.result("PUBLISHED", "exact_contact_address", "https://other.invalid/contact", 2),
                    audit.result("PUBLISHED", "exact_contact_address", rec["official_url"]+"?token=x", 2)]:
            with self.assertRaises(RuntimeError):
                audit.validate_result(rec, bad)

    def test_unknown_or_changed_row_not_accepted(self):
        self.run_it()
        self.a[2][2] = "b"*64
        with self.assertRaisesRegex(RuntimeError, "ledger_binding"):
            self.run_it("99999996")

    def test_completed_historical_cohort_survives_later_history_appends(self):
        self.run_it()
        later = ["123457", "Later Fixture", "https://later.invalid/",
                 "info@later.invalid", "https://later.invalid/contact",
                 "verified_lead", "", "2026-12-16T12:00:00+00:00"]
        self.h.append(later)
        records, cohort, run, completed = audit.ledger(self.h, self.a, total=3)
        self.assertEqual(len(records), 3)
        self.assertEqual(run, "99999997")
        self.assertEqual(len(completed), 3)
        self.assertNotIn("History:" + audit._digest(later[1:4])[:24],
                         {r["record_key"] for r in records})
        self.assertEqual(audit.receipt(completed, 3, 0)["scan_state"], "COMPLETE")


class WebsiteTests(unittest.TestCase):
    def setUp(self):
        self.record = audit.scope(fixture(1)[0], 1)[0][0]

    def fake_page(self, html):
        def get(url, host, guard, *, diagnostic=None):
            guard.final_url = url
            return html[url]
        return get

    def test_exact_home_fast_path_and_contact_path(self):
        r=self.record
        home, contact=r["website"],r["official_url"]
        with patch.object(audit,"_safe_same_site",return_value=True), \
             patch.object(audit,"_robots_policy",return_value=True), \
             patch.object(audit,"_get",side_effect=self.fake_page({
                 home:"<p>Fixture Brand 0 info@fixture-0.invalid</p>",
                 contact:"<p>not needed</p>"})) as get:
            self.assertEqual(audit.inspect(r)["status"],"PUBLISHED")
            self.assertEqual(get.call_count,1)
        with patch.object(audit,"_safe_same_site",return_value=True), \
             patch.object(audit,"_robots_policy",return_value=True), \
             patch.object(audit,"_get",side_effect=self.fake_page({
                 home:"<p>Fixture Brand 0 info@fixture-0.invalid.other</p>",
                 contact:'<a href="mailto:info@fixture-0.invalid">Contact</a>'})) as get:
            data=audit.inspect(r)
            self.assertEqual((data["status"],data["reason"],data["pages"]),("PUBLISHED","exact_contact_address",2))
            self.assertEqual(get.call_count,2)

    def test_denied_robots_and_http_not_retried(self):
        with patch.object(audit,"_safe_same_site",return_value=True), \
             patch.object(audit,"_robots_policy",return_value=None), \
             patch.object(audit,"_get") as get:
            self.assertEqual(audit.inspect(self.record)["reason"],"robots_unavailable")
            get.assert_not_called()
        def denied(url,host,guard,*,diagnostic):
            diagnostic("http_access_denied")
            return None
        with patch.object(audit,"_safe_same_site",return_value=True), \
             patch.object(audit,"_robots_policy",return_value=True), \
             patch.object(audit,"_get",side_effect=denied) as get:
            self.assertEqual(audit.inspect(self.record)["reason"],"homepage_http_access_denied")
            get.assert_called_once()

    def test_redirect_policy_blocks_before_request(self):
        import requests
        session = Mock()
        policy = Mock()
        policy.can_fetch.return_value=False
        guard = audit.GuardedSession(session, policy, "fixture-0.invalid")
        with self.assertRaises(requests.RequestException):
            guard.get("https://fixture-0.invalid/private")
        session.get.assert_not_called()
        self.assertTrue(guard.blocked)

    def test_no_contact_or_wrong_identity_not_confirmed(self):
        r=self.record
        r["official_url"]=r["website"]
        home=r["website"]
        with patch.object(audit,"_safe_same_site",return_value=True), \
             patch.object(audit,"_robots_policy",return_value=True), \
             patch.object(audit,"_get",side_effect=self.fake_page({
                 home:"<p>Fixture Brand 0 info@fixture-0.invalid.other</p>"})):
            self.assertEqual(audit.inspect(r)["status"],"NOT_OBSERVED")
        with patch.object(audit,"_safe_same_site",return_value=True), \
             patch.object(audit,"_robots_policy",return_value=True), \
             patch.object(audit,"_get",side_effect=self.fake_page({
                 home:"<p>Wrong brand info@fixture-0.invalid</p>"})):
            self.assertEqual(audit.inspect(r)["reason"],"homepage_identity_unverified")


class OwnerTests(unittest.TestCase):
    def test_explicit_versioned_mode_never_routes_to_discovery(self):
        event=versioned_event(audit.MODE)
        self.assertTrue(cmd.authorize_once(event,[history_row(event)]))
        self.assertFalse(cmd.authorize_once(event,[history_row(event)],attempt=2))
        with self.assertRaises(ValueError):
            cmd.parse_command(cmd.PREFIX+audit.MODE)
        with patch("email_publication_audit.run_for_owner") as run, patch.object(cmd.subprocess,"run") as other:
            cmd.execute(audit.MODE,event=event)
            run.assert_called_once_with(event)
            other.assert_not_called()
