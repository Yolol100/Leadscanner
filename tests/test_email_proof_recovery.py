"""Exact recovery gate, rate budget, privacy, and actual stdin contract fixtures."""
import json
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from collections import Counter
import email_proof_canary as proof
import leads_chat_command as cmd
from test_leads_chat_command import versioned_event, history_row
from test_email_proof_canary import record


class ReadBudgetTests(unittest.TestCase):
    def test_91_reads_stay_below_per_user_quota(self):
        now=[0.0]
        starts=[]
        def sleep(value):
            self.assertGreater(value,0)
            now[0]+=value
        def get(*args,**kwargs):
            starts.append(now[0])
            return Mock(status_code=200)
        session=Mock()
        session.get.side_effect=get
        conn=proof.PacedRegistrySession(session,clock=lambda:now[0],sleep=sleep)
        for _ in range(13*7):
            conn.get("https://fixture.invalid/read")
        self.assertEqual(conn.requests,91)
        self.assertEqual(session.get.call_count,91)
        self.assertLessEqual(conn.peak_window,35)
        for t in starts:
            self.assertLessEqual(sum(t-65<x<=t for x in starts),35)
        self.assertGreaterEqual(min(b-a for a,b in zip(starts,starts[1:])),1.049)
        self.assertIsNone(conn.error)

    def test_429_is_diagnostic_not_automatic_retry(self):
        session=Mock()
        session.get.return_value=Mock(status_code=429)
        conn=proof.PacedRegistrySession(session)
        self.assertEqual(conn.get("https://fixture.invalid/").status_code,429)
        self.assertEqual(conn.error,"registry_rate_limited")
        session.get.assert_called_once()


class RecoveryTests(unittest.TestCase):
    def receipt(self,run):
        return dict(id=run,head_sha=proof.PREVIOUS_SHA,event="issue_comment",
                    run_attempt=1,status="completed",
                    conclusion="failure" if run==proof.FAILED_RUN else "success")

    def test_only_failed_original_and_completed_duplicate(self):
        fetch=Mock(side_effect=self.receipt)
        proof.verify_failed_source(fetch)
        self.assertEqual([c.args[0] for c in fetch.call_args_list],
                         [proof.FAILED_RUN,proof.DUPLICATE_RUN])
        for update in ({"conclusion":"success"},{"status":"in_progress"},
                       {"run_attempt":2},{"head_sha":"a"*40}):
            def bad(run):
                r=self.receipt(run)
                if run==proof.FAILED_RUN:
                    r.update(update)
                return r
            with self.assertRaisesRegex(RuntimeError,"recovery_history"):
                proof.verify_failed_source(bad)

    def test_recovery_mode_exact_once_with_required_history(self):
        fresh=versioned_event(cmd.EMAIL_FRESH_MODE,request_id="r-"+"a"*32,comment_id=495)
        gap=versioned_event(cmd.EMAIL_GAP_MODE,request_id="r-"+"b"*32,comment_id=496)
        prior=versioned_event(proof.MODE,request_id="r-"+"c"*32,comment_id=497)
        event=versioned_event(proof.RECOVERY_MODE,request_id="r-"+"d"*32)
        self.assertFalse(cmd.authorize_once(event,[history_row(x) for x in (fresh,gap,event)]))
        history=[history_row(x) for x in (fresh,gap,prior,event)]
        self.assertTrue(cmd.authorize_once(event,history))
        self.assertFalse(cmd.authorize_once(event,history,attempt=2))
        later=versioned_event(proof.RECOVERY_MODE,request_id="r-"+"e"*32,comment_id=501)
        self.assertFalse(cmd.authorize_once(later,history+[history_row(later)]))
        with patch("email_proof_canary.run_for_owner") as run:
            cmd.execute(proof.RECOVERY_MODE,event=event)
            run.assert_called_once_with(event)

    def test_fixed_diagnoses_never_log_private_exception_payload(self):
        for error in (ValueError("private name info@fixture.invalid"),
                      RuntimeError("private name info@fixture.invalid")):
            self.assertEqual(proof.failure_code(error),"proof_canary_unclassified")
        self.assertEqual(proof.failure_code(RuntimeError("proof_canary_browser_count")),
                         "proof_canary_browser_count")

    def test_oversized_decoding_does_not_lose_other_browser_observations(self):
        good={"html":"<p>café info@fixture.invalid</p>","email":"info@fixture.invalid"}
        bad={"html":"\ufffd"*400000,"email":"info@fixture.invalid"}
        visible={name:dict(observed=True,textVisible=True,linkVisible=False,visible=True)
                 for name in ("mobile","desktop")}
        launch=Mock(return_value=Mock(returncode=0,stdout=json.dumps([visible])))
        views, skipped=proof.render_browser([bad,good],Path("/fixture"),Path("/fixture/browser"),launch=launch)
        self.assertEqual(skipped,1)
        self.assertEqual(views,[proof.unobserved_view(),visible])
        self.assertEqual(json.loads(launch.call_args.kwargs["input"]),[good])
        self.assertEqual(launch.call_args.kwargs["encoding"],"utf-8")
        self.assertNotIn("GITHUB_TOKEN",launch.call_args.kwargs["env"])
        self.assertNotIn("GOOGLE_SERVICE_ACCOUNT_JSON",launch.call_args.kwargs["env"])
        launch.assert_called_once()

    def test_progress_distinguishes_source_failure_and_observation_failure(self):
        sample=[record(i) for i in range(5)]
        state=(["history"],["suppressions"],["audits"])
        progress=Mock()
        with patch.object(proof,"select_sample",return_value=sample):
            with self.assertRaisesRegex(RuntimeError,"source_changed"):
                proof.run_sample(Mock(side_effect=[state,([],[],[])]),Mock(),progress=progress,
                                 observe=Mock(),suppression_check=lambda r,s:False)
        self.assertEqual(progress.call_args.args,("suppression_preflight",0,0))
        progress.reset_mock()
        with patch.object(proof,"select_sample",return_value=sample):
            with self.assertRaises(ValueError):
                proof.run_sample(lambda:state,Mock(),progress=progress,
                                 observe=Mock(side_effect=ValueError("private")),suppression_check=lambda r,s:False)
        self.assertEqual(progress.call_args.args,("site_observation",1,0))
