import copy
import unittest
from unittest.mock import Mock, patch
from specialist_retest import clean_target, inspect_one, retest, MODE, SEO, UX
import leads_chat_command as cmd


class RetestTests(unittest.TestCase):
    def setUp(self):
        self.record = dict(record_key="fixture", source_sha256="a"*64, company="Fixture",
                           url="https://example.invalid/?utm_source=fixture",
                           email="info@example.invalid", branch="kappers",
                           gaps={SEO:"invalid_origin", UX:"invalid_official_url"}, suppressed=False)
        self.identity = Mock(return_value={"status":"verified_activity_only"})
        self.normalize = Mock(return_value="https://example.invalid/")
        self.seo = Mock(return_value=("BEVESTIGD", {}))
        self.review = Mock(return_value=("NO_TECHNICAL_NEED_PROVEN",))
        self.robots = Mock(return_value=None)
        self.browser = Mock(return_value=[{"key":"fixture"}])
        self.merge = Mock(return_value=[("fixture","BEVESTIGD",{"inspected":
             "homepage_only_mobile_and_desktop","viewports":{
             "mobile":{"observed":True},"desktop":{"observed":True}}})])

    def test_clean_target_requires_fresh_independent_identity(self):
        self.assertEqual(clean_target(self.record,self.identity,self.normalize),
                         "https://example.invalid/")
        self.identity.assert_called_once_with(dict(company="Fixture",website="https://example.invalid/",
                               email="info@example.invalid",branch="kappers"))
        self.identity.return_value={"status":"needs_manual_check"}
        self.assertIsNone(clean_target(self.record,self.identity,self.normalize))

    def test_unknown_parameters_and_suppressed_target_not_requested(self):
        self.normalize.return_value=self.record["url"]
        self.assertIsNone(clean_target(self.record,self.identity,self.normalize))
        self.record["suppressed"]=True
        self.assertIsNone(clean_target(self.record,self.identity,self.normalize))
        self.identity.assert_not_called()

    def test_no_browser_after_robots_or_seo_denial(self):
        self.seo.return_value=("NOT_RUN",{"reason":"robots_disallowed"})
        statuses,ready=inspect_one(self.record,self.identity,self.normalize,self.seo,self.review,self.robots)
        self.assertEqual(statuses,{SEO:"NOT_RUN",UX:"NOT_RUN"})
        self.assertIsNone(ready)
        self.robots.assert_not_called()

    def test_exact_batched_retest_preserves_source(self):
        load=Mock(return_value=[self.record])
        out=retest(load,self.identity,self.normalize,self.seo,self.review,self.robots,self.browser,self.merge)
        self.assertEqual(out[0]["results"],{SEO:{"BEVESTIGD":1},UX:{"BEVESTIGD":1}})
        self.assertEqual(load.call_count,3)
        self.browser.assert_called_once_with([{"key":"fixture","url":"https://example.invalid/"}])

    def test_source_changed_blocks_before_requests(self):
        changed=copy.deepcopy(self.record)
        changed["source_sha256"]="b"*64
        load=Mock(side_effect=[[self.record],[changed]])
        with self.assertRaisesRegex(RuntimeError,"retest_source_changed"):
            retest(load,self.identity,self.normalize,self.seo,self.review,self.robots,self.browser,self.merge)
        self.seo.assert_not_called()
        self.browser.assert_not_called()

    def test_wrong_browser_identity_fails(self):
        self.browser.return_value=[{"key":"other"}]
        with self.assertRaisesRegex(RuntimeError,"retest_browser_binding"):
            retest(Mock(return_value=[self.record]),self.identity,self.normalize,self.seo,
                   self.review,self.robots,self.browser,self.merge)

    def test_retest_only_one_owner_request_even_with_new_id(self):
        event={"action":"created","repository":{"full_name":cmd.REPO},"issue":{"number":cmd.ISSUE},
               "comment":{"id":2,"user":{"login":cmd.OWNER},"body":cmd.PREFIX2+MODE+":r-"+"a"*32}}
        first=copy.deepcopy(event["comment"])
        first["id"]=1
        first["body"]=cmd.PREFIX2+MODE+":r-"+"b"*32
        self.assertFalse(cmd.authorize_once(event,[first,event["comment"]]))
        self.assertTrue(cmd.authorize_once(event,[event["comment"]]))
        self.assertFalse(cmd.authorize_once(event,[event["comment"]],attempt=2))
        event["comment"]["user"]["login"]="not-owner"
        with self.assertRaises(ValueError):
            cmd.authorize_once(event,[event["comment"]])

    def test_mode_has_no_discovery_or_subprocess_dispatch(self):
        with patch("specialist_retest.run_for_owner") as run,patch.object(cmd.subprocess,"run") as other:
            cmd.execute(MODE,event={})
            run.assert_called_once_with({})
            other.assert_not_called()
        with self.assertRaises(ValueError):
            cmd.parse_command(cmd.PREFIX2+"RETEST_SPECIALISTS_999:r-"+"a"*32)


class RetestSelectionTests(unittest.TestCase):
    def fixture(self):
        import json
        from test_private_preparation_readback import sample
        from specialist_retest import RUN_ID
        from dedupe_preflight import candidate_identity
        h,e,a=sample(100,include_design=True)
        for row in h[1:]:
            row[0]=RUN_ID
        for row in a[1:]:
            row[0]=RUN_ID
        for i in range(45):
            seo=a[1+2*i]
            seo[5]="NIET_VERIFIEERBAAR"
            seo[6]=json.dumps({"reason":"robots_cross_origin" if i<38 else "invalid_origin"})
            if i>=38:
                ux=a[2+2*i]
                ux[5]="NOT_RUN"
                ux[6]=json.dumps({"reason":"invalid_official_url"})
        suppression=[dict(source="LeadHistory",row_number=i,first_seen_run=RUN_ID,
                          status="verified_lead",identity=candidate_identity(dict(
                          company=r[1],website=r[2],email=r[3],official_url=r[4])))
                     for i,r in enumerate(h[1:],2)]
        return h,e,a,suppression

    def test_exact_45_targets_52_gaps_and_snapshot(self):
        from specialist_retest import select_gaps
        h,e,a,s=self.fixture()
        selected=select_gaps(h,e,a,s)
        self.assertEqual(len(selected),45)
        self.assertEqual(sum(len(r["gaps"]) for r in selected),52)
        self.assertFalse(any(r["suppressed"] for r in selected))
        self.assertEqual(len({r["snapshot"] for r in selected}),1)
        e[1][9]='{"changed":true}'
        self.assertNotEqual(select_gaps(h,e,a,s),selected)

    def test_missing_binding_or_extra_suppression_fails_closed(self):
        from specialist_retest import select_gaps
        h,e,a,s=self.fixture()
        with self.assertRaisesRegex(RuntimeError,"retest_own_history_missing"):
            select_gaps(h,e,a,s[1:])
        other=dict(s[0],source="Other",status="opt_out")
        targets=select_gaps(h,e,a,s+[other])
        self.assertTrue(targets[0]["suppressed"])
        self.assertFalse(targets[1]["suppressed"])
        a.pop()
        with self.assertRaisesRegex(RuntimeError,"retest_baseline_changed"):
            select_gaps(h,e,a,s)
