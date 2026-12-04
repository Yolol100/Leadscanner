"""Synthetic tests for the single follow-up and conservative contact identity gate."""
import copy
import unittest
from unittest.mock import Mock, patch

import leads_chat_command as cmd
import email_publication_audit as base
import email_publication_gap_retest as gap
from test_email_publication_audit import fixture
from test_leads_chat_command import versioned_event, history_row

SOURCE = "999991"
EXECUTION = "999992"
EXPECTED = {"PUBLISHED": 1, "BLOCKED": 3, "NOT_OBSERVED": 1, "SUPPRESSED": 1}
REASONS = {"homepage_identity_unverified": 1, "homepage_request_timeout": 1}


class GapTests(unittest.TestCase):
    def setUp(self):
        self.h, self.s, self.a = fixture(6)
        data = [base.result("PUBLISHED", "exact_homepage_address", self.h[1][2], 1),
                base.result("BLOCKED", "homepage_identity_unverified", self.h[2][2], 1),
                base.result("BLOCKED", "homepage_request_timeout", pages=1),
                base.result("BLOCKED", "robots_unavailable"),
                base.result("NOT_OBSERVED", "exact_address_not_observed", self.h[5][4], 2),
                base.result("SUPPRESSED", "historical_suppression")]
        base.run_audit(self.load, self.store, SOURCE, capacity=100, total=6,
                       observe=lambda r: data[r["history_number"]-2],
                       suppression_check=lambda r,s:False)
        self.original = copy.deepcopy(self.a)

    def load(self):
        return copy.deepcopy((self.h, self.s, self.a))

    def store(self, rows):
        self.a.extend(copy.deepcopy(rows))

    def run_gap(self, inspect, **kwargs):
        return gap.run_retest(self.load, self.store, EXECUTION, capacity=100, total=6,
                              source_run=SOURCE, expected=EXPECTED, target_reasons=REASONS,
                              inspect=inspect, suppression_check=kwargs.pop("suppression_check",lambda r,s:False),
                              **kwargs)

    def test_exact_two_no_robots_retry_and_no_duplicate(self):
        inspect=Mock(side_effect=lambda r,p: base.result("PUBLISHED", "exact_contact_address", r["official_url"], 2))
        result=self.run_gap(inspect)
        self.assertEqual(inspect.call_count,2)
        self.assertEqual({x.args[1]["reason"] for x in inspect.call_args_list},set(REASONS))
        self.assertEqual(result["confirmed_publication"],3)
        self.assertEqual(result["totals"],{"PUBLISHED":3,"BLOCKED":1,"NOT_OBSERVED":1,"SUPPRESSED":1})
        self.assertEqual(self.a[:-2],self.original)
        self.assertNotIn("fixture",str(result))
        with self.assertRaisesRegex(RuntimeError,"replay_or_capacity"):
            self.run_gap(inspect)

    def test_new_suppression_never_visits(self):
        worker=Mock()
        result=self.run_gap(worker,suppression_check=lambda r,s:True)
        worker.assert_not_called()
        self.assertEqual(result["retest_totals"],{"SUPPRESSED":2})
        self.assertEqual(result["confirmed_publication"],1)

    def test_incomplete_original_or_wrong_reason_blocks(self):
        self.a.pop()
        worker=Mock()
        with self.assertRaises(RuntimeError):
            self.run_gap(worker)
        worker.assert_not_called()
        self.a=copy.deepcopy(self.original)
        self.a[-1][2]="a"*64
        with self.assertRaises(RuntimeError):
            self.run_gap(worker)
        worker.assert_not_called()

    def test_changed_state_prevents_requests(self):
        changed=copy.deepcopy(self.h)
        changed[1][1]="Changed"
        worker,store=Mock(),Mock()
        with self.assertRaisesRegex(RuntimeError,"source_changed"):
            gap.run_retest(Mock(side_effect=[self.load(),(changed,self.s,self.a)]),store,
                           EXECUTION,capacity=100,total=6,source_run=SOURCE,expected=EXPECTED,
                           target_reasons=REASONS,inspect=worker,suppression_check=lambda r,s:False)
        worker.assert_not_called()
        store.assert_not_called()

    def test_uncertain_append_never_retried(self):
        worker=Mock(side_effect=lambda r,p:base.result("BLOCKED","homepage_request_timeout",pages=1))
        save=Mock(side_effect=TimeoutError)
        with self.assertRaisesRegex(RuntimeError,"append_unconfirmed"):
            gap.run_retest(self.load,save,EXECUTION,capacity=100,total=6,source_run=SOURCE,
                           expected=EXPECTED,target_reasons=REASONS,inspect=worker,
                           suppression_check=lambda r,s:False)
        save.assert_called_once()


class ContactTests(unittest.TestCase):
    def setUp(self):
        self.record=base.scope(fixture(1)[0],1)[0][0]
        self.home=self.record["website"]
        self.contact=self.record["official_url"]

    def run_pages(self, homepage, contact, *, fallback=True):
        pages={self.home:homepage,self.contact:contact}
        def get(url,host,guard,*,diagnostic=None):
            guard.final_url=url
            return pages[url]
        with patch.object(base,"_safe_same_site",return_value=True), \
             patch.object(base,"_robots_policy",return_value=True), \
             patch.object(base,"_get",side_effect=get) as get_mock:
            result=base.inspect(self.record,contact_identity_fallback=fallback)
            return result,get_mock.call_count

    def test_current_link_exact_independent_contact_identity(self):
        home='<p>Welcome</p><a href="/contact">Contact</a>'
        sub='<p>Fixture Brand 0</p><a href="mailto:info@fixture-0.invalid">Email</a>'
        r,calls=self.run_pages(home,sub)
        self.assertEqual((r["status"],r["reason"],calls),("PUBLISHED","exact_contact_address",2))
        r,calls=self.run_pages(home,sub,fallback=False)
        self.assertEqual((r["reason"],calls),("homepage_identity_unverified",1))

    def test_email_tokens_alone_and_wrong_company_fail(self):
        home='<a href="/contact">Contact</a>'
        for sub in ('<p>Wrong company info@fixture-0.invalid</p>',
                    '<p>Fixture Brand 0</p><a href="mailto:info@other.invalid">Email</a>'):
            r,calls=self.run_pages(home,sub)
            self.assertEqual((r["status"],r["reason"],calls),("BLOCKED","contact_identity_address_unconfirmed",2))

    def test_unlinked_old_contact_never_used_after_identity_failure(self):
        r,calls=self.run_pages('<p>Welcome</p>','<p>Fixture Brand 0 info@fixture-0.invalid</p>')
        self.assertEqual((r["reason"],calls),("homepage_identity_unverified",1))

    def test_access_challenge_never_fallback(self):
        r,calls=self.run_pages('<p>Verify you are human</p><a href="/contact">Contact</a>',
                               '<p>Fixture Brand 0 info@fixture-0.invalid</p>')
        self.assertEqual((r["reason"],calls),("access_challenge",1))


class OwnerTests(unittest.TestCase):
    def test_requires_fresh_command_and_exact_once(self):
        prior=versioned_event(cmd.EMAIL_FRESH_MODE,request_id="r-"+"b"*32,comment_id=499)
        event=versioned_event(gap.MODE)
        self.assertFalse(cmd.authorize_once(event,[history_row(event)]))
        history=[history_row(prior),history_row(event)]
        self.assertTrue(cmd.authorize_once(event,history))
        self.assertFalse(cmd.authorize_once(event,history,attempt=2))
        later=versioned_event(gap.MODE,request_id="r-"+"c"*32,comment_id=501)
        self.assertFalse(cmd.authorize_once(later,history+[history_row(later)]))
        with patch("email_publication_gap_retest.run_for_owner") as run, \
             patch.object(cmd.subprocess,"run") as other:
            cmd.execute(gap.MODE,event=event)
            run.assert_called_once_with(event)
            other.assert_not_called()
