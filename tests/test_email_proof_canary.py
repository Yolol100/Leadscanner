"""No-network tests of private read-only proof sample and command gates."""
import copy
import unittest
from unittest.mock import Mock, patch
import email_proof_canary as proof
import email_publication_audit as base
import leads_chat_command as cmd
from test_leads_chat_command import versioned_event, history_row


def record(i):
    return dict(record_key="fixture"+str(i),company="Fixture Brand",
                website="https://fixture.invalid/",email="info@fixture.invalid",
                official_url="https://fixture.invalid/contact")


class CanaryTests(unittest.TestCase):
    def setUp(self):
        self.sample=[record(i) for i in range(5)]
        self.state=([["fixture"]],[{"fixture":True}],[["audit"]])
        self.load=lambda:copy.deepcopy(self.state)
        self.browser=Mock(side_effect=lambda batch:[
            {name:dict(observed=True,textVisible=True,linkVisible=False,visible=True)
             for name in ("mobile","desktop")} for _ in batch])

    def observation(self,r,*,contact_identity_fallback,evidence_observer):
        self.assertTrue(contact_identity_fallback)
        html='<meta property="og:site_name" content="Fixture Brand"><img class="logo" alt="Fixture Brand"><a href="mailto:info@fixture.invalid">Mail</a>'
        page=base.PublicationHTML()
        page.feed(html)
        evidence_observer("homepage",html,page)
        return base.result("PUBLISHED","exact_homepage_address",r["website"],1)

    def test_exact_five_current_suppressions_and_readonly(self):
        worker=Mock(side_effect=self.observation)
        before=copy.deepcopy(self.state)
        with patch.object(proof,"select_sample",return_value=self.sample):
            out=proof.run_sample(self.load,self.browser,observe=worker,
                    suppression_check=lambda r,s:r["record_key"]=="fixture0")
        self.assertEqual(worker.call_count,4)
        self.assertEqual(out["scope"],5)
        self.assertEqual(out["outcomes"],{"PUBLISHED":4,"SUPPRESSED":1})
        self.assertEqual(out["extra_metadata_identity_observations"],4)
        self.assertEqual(out["inline_visible_both"],4)
        self.assertEqual(out["private_writes"],0)
        self.assertEqual(self.state,before)
        self.assertNotIn("fixture",str(out))

    def test_changed_source_before_request(self):
        worker=Mock()
        with patch.object(proof,"select_sample",return_value=self.sample):
            with self.assertRaisesRegex(RuntimeError,"source_changed"):
                proof.run_sample(Mock(side_effect=[self.load(),([],[],[])]),self.browser,
                                 observe=worker,suppression_check=lambda r,s:False)
        worker.assert_not_called()
        self.browser.assert_not_called()

    def test_incomplete_or_inconsistent_browser_result_fails_closed(self):
        with patch.object(proof,"select_sample",return_value=self.sample):
            with self.assertRaisesRegex(RuntimeError,"browser_count"):
                proof.run_sample(self.load,Mock(return_value=[]),observe=self.observation,
                                 suppression_check=lambda r,s:False)
        with self.assertRaises(RuntimeError):
            proof.validate_view(dict(observed=False,textVisible=True,linkVisible=False,visible=True))

    def test_owner_requires_prior_completed_audit_commands_and_no_replay(self):
        fresh=versioned_event(cmd.EMAIL_FRESH_MODE,request_id="r-"+"b"*32,comment_id=497)
        gap=versioned_event(cmd.EMAIL_GAP_MODE,request_id="r-"+"c"*32,comment_id=498)
        event=versioned_event(proof.MODE)
        self.assertFalse(cmd.authorize_once(event,[history_row(event)]))
        history=[history_row(fresh),history_row(gap),history_row(event)]
        self.assertTrue(cmd.authorize_once(event,history))
        self.assertFalse(cmd.authorize_once(event,history,attempt=2))
        later=versioned_event(proof.MODE,request_id="r-"+"d"*32,comment_id=501)
        self.assertFalse(cmd.authorize_once(later,history+[history_row(later)]))
        with patch("email_proof_canary.run_for_owner") as run:
            cmd.execute(proof.MODE,event=event)
            run.assert_called_once_with(event)
