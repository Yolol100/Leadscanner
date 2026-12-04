"""Regression and recovery fixtures for publication audit improvements."""
import copy
import unittest
from unittest.mock import Mock, patch
import requests

import email_publication_audit as base
import email_publication_gap_retest as gap
import leads_chat_command as cmd
import verify_official_lead as verify
from test_leads_chat_command import versioned_event, history_row


class IdentityTests(unittest.TestCase):
    def page(self, raw):
        page = base.PublicationHTML()
        page.feed(raw)
        return page

    def test_exact_full_brand_requires_both_labels(self):
        meta = '<meta property="og:site_name" content="Fixture Brand BV">'
        logo = '<img class="site-logo" alt="Fixture Brand logo" src="/logo.svg">'
        self.assertTrue(base.independent_identity(self.page(meta+logo), "Fixture Brand B.V."))
        for html in (meta, logo, meta+'<img alt="Fixture Brand" src="/portrait.jpg">',
                     meta+logo+'<meta property="og:site_name" content="Other Company">',
                     meta+'<img class="logo" alt="Other Brand">',
                     '<meta property="og:site_name" content="info@fixture.invalid">'+logo):
            self.assertFalse(base.independent_identity(self.page(html), "Fixture Brand B.V."))

    def test_no_generic_or_numeric_conflict(self):
        for name, label in (("Kapper", "Kapper"), ("Fixture Brand 2", "Fixture Brand 3"),
                            ("Fixture Brand", "Fixture Other")):
            html = f'<meta property="og:site_name" content="{label}"><img class="logo" alt="{label}">'
            self.assertFalse(base.independent_identity(self.page(html), name))

    def test_existing_text_match_and_address_independent(self):
        self.assertTrue(base.independent_identity(self.page("<h1>Fixture Brand</h1>"), "Fixture Brand"))
        self.assertFalse(base.independent_identity(self.page("<p>info@fixture-brand.invalid</p>"), "Fixture Brand"))


class RobotsTests(unittest.TestCase):
    def response(self, status, content=b"", location=None):
        response = Mock(status_code=status)
        response.headers = {"Location": location} if location else {}
        response.iter_content.return_value = [content]
        return response

    def run_case(self, response=None, error=None):
        session = Mock()
        if error is not None:
            session.get.side_effect = error
        else:
            session.get.return_value = response
        codes = []
        with patch.object(verify, "_safe_same_site", return_value=True):
            policy = verify._robots_policy("https://fixture.invalid/", session, diagnostic=codes.append)
        return policy,codes,session

    def test_fixed_http_and_network_diagnoses(self):
        for status, reason in [(401,"http_access_denied"),(403,"http_access_denied"),
                               (429,"http_rate_limited"),(500,"http_server_error"),
                               (503,"http_server_error"),(410,"http_unavailable")]:
            policy,codes,session=self.run_case(self.response(status))
            self.assertIsNone(policy)
            self.assertEqual(codes,[reason])
            session.get.assert_called_once()
        for error,reason in [(requests.Timeout("private"),"request_timeout"),
                             (requests.ConnectionError("private"),"network_unavailable")]:
            policy,codes,session=self.run_case(error=error)
            self.assertIsNone(policy)
            self.assertEqual(codes,[reason])

    def test_200_html_or_invalid_bytes_never_allow(self):
        for data in [b"<!DOCTYPE html><html>Access denied</html>",
                     b"Verify you are human", b"Access: denied", b"User-agent:", b"Disallow: /", b"\xff", b"User-agent: *\x00"]:
            policy,codes,_=self.run_case(self.response(200,data))
            self.assertIsNone(policy)
            self.assertEqual(codes,["malformed"])
        policy,codes,_=self.run_case(self.response(200,b"x"*100001))
        self.assertIsNone(policy)
        self.assertEqual(codes,["size_limit"])

    def test_404_and_valid_denial_keep_existing_semantics(self):
        policy,codes,_=self.run_case(self.response(404))
        self.assertIs(policy,True)
        self.assertEqual(codes,[])
        policy,codes,_=self.run_case(self.response(200,b"User-agent: *\nDisallow: /\n"))
        self.assertFalse(policy.can_fetch(verify.AGENT,"https://fixture.invalid/"))
        self.assertEqual(codes,[])
        policy,codes,_=self.run_case(self.response(200,b"# empty rules"))
        self.assertTrue(policy.can_fetch(verify.AGENT,"https://fixture.invalid/"))

    def test_redirects_still_fail_closed(self):
        policy,codes,session=self.run_case(self.response(302,location="https://fixture.invalid/?x=1"))
        self.assertIsNone(policy)
        self.assertEqual(codes,["redirect_rejected"])
        session.get.assert_called_once()


class ResumeTests(unittest.TestCase):
    def test_partial_checkpoint_resume_skips_committed_and_finished_noop(self):
        from test_email_publication_audit import fixture
        h,s,a = fixture(25)
        # A real partial checkpoint of ten, then fifteen missing results.
        def load():
            return copy.deepcopy((h,s,a))
        def store(rows):
            a.extend(copy.deepcopy(rows))
        base.run_audit(load,store,"991",capacity=100,total=25,
                       observe=lambda r: base.result("BLOCKED","homepage_identity_unverified",r["website"],1),
                       suppression_check=lambda r,s:False)
        worker=Mock(side_effect=lambda r,p:base.result("PUBLISHED","exact_contact_address",r["official_url"],2))
        kwargs=dict(capacity=100,total=25,source_run="991",expected={"BLOCKED":25},
                    target_reasons={"homepage_identity_unverified":25},
                    inspect=worker,suppression_check=lambda r,s:False)
        first=gap.run_retest(load,store,"992",max_batches=1,**kwargs)
        self.assertEqual(first["processed"],10)
        self.assertEqual(first["remaining_retest"],15)
        committed={x.args[0]["record_key"] for x in worker.call_args_list}
        worker.reset_mock()
        second=gap.run_retest(load,store,"993",resume=True,**kwargs)
        self.assertEqual(second["resumed_records"],10)
        self.assertEqual(second["processed_this_run"],15)
        self.assertEqual(second["confirmed_publication"],25)
        self.assertTrue(committed.isdisjoint(x.args[0]["record_key"] for x in worker.call_args_list))
        worker.reset_mock()
        after=copy.deepcopy(a)
        last=gap.run_retest(load,store,"994",resume=True,**kwargs)
        self.assertEqual(last["processed_this_run"],0)
        self.assertEqual(last["remaining_retest"],0)
        worker.assert_not_called()
        self.assertEqual(a,after)

    def test_resume_must_have_prior_commands_and_new_nonce(self):
        fresh=versioned_event(cmd.EMAIL_FRESH_MODE,request_id="r-"+"a"*32,comment_id=497)
        first=versioned_event(cmd.EMAIL_GAP_MODE,request_id="r-"+"b"*32,comment_id=498)
        event=versioned_event(gap.RESUME_MODE,request_id="r-"+"c"*32)
        self.assertFalse(cmd.authorize_once(event,[history_row(fresh),history_row(event)]))
        rows=[history_row(fresh),history_row(first),history_row(event)]
        self.assertTrue(cmd.authorize_once(event,rows))
        self.assertFalse(cmd.authorize_once(event,rows,attempt=2))
        with patch("email_publication_gap_retest.run_for_owner") as run:
            cmd.execute(gap.RESUME_MODE,event=event)
            run.assert_called_once_with(event)
