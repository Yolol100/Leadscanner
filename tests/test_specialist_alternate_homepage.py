"""Synthetic-only regressions for the new alternate target, never private data."""
import copy
import unittest
from unittest.mock import Mock, patch
import leads_chat_command as cmd
from specialist_alternate_homepage import (
    alternate_homepage, diagnose, select_alternate, MODE, SEO, UX
)


class AlternateTests(unittest.TestCase):
    def setUp(self):
        self.record = dict(record_key="fixture", company="Fixture",
                           url="https://example.invalid/?unknown=value",
                           alternate="https://example.invalid/",
                           email="info@example.invalid", branch="kappers",
                           suppressed=False, snapshot="fixture")
        self.load = Mock(return_value=self.record)
        self.identity = Mock(return_value={"status": "verified_activity_only"})
        self.seo = Mock(return_value=("BEVESTIGD", {}))
        self.review = Mock(return_value=("NO_TECHNICAL_NEED_PROVEN",))
        self.robots = Mock(return_value=None)
        self.browser = Mock(return_value=[{"key": "fixture"}])
        self.merge = Mock(return_value=[("fixture", "BEVESTIGD", {
            "inspected": "homepage_only_mobile_and_desktop",
            "viewports": {"mobile": {"observed": True}, "desktop": {"observed": True}}})])

    def run_diagnosis(self):
        return diagnose(self.load, self.identity, self.seo, self.review,
                        self.robots, self.browser, self.merge)

    def test_alternate_requires_independent_same_origin_source(self):
        u = self.record["url"]
        self.assertEqual(alternate_homepage(u, "https://example.invalid/contact", lambda x:x),
                         self.record["alternate"])
        for bad in ("https://other.invalid/contact", "http://example.invalid/contact",
                    "https://example.invalid/contact?x=1", "https://example.invalid/",
                    "https://example.invalid/contact#x", "https://u@example.invalid/contact"):
            self.assertIsNone(alternate_homepage(u, bad, lambda x:x))
        self.assertIsNone(alternate_homepage(u, "https://example.invalid/contact",
                                             lambda x:self.record["alternate"]))

    def test_original_never_requested_and_both_new_observations_bound(self):
        result = self.run_diagnosis()
        self.assertFalse(result["original_target_retested"])
        self.assertEqual(result["totals"], {SEO:"BEVESTIGD", UX:"BEVESTIGD"})
        self.identity.assert_called_once_with(dict(company="Fixture",
            website=self.record["alternate"], email="info@example.invalid", branch="kappers"))
        self.seo.assert_called_once_with(self.record["alternate"])
        self.browser.assert_called_once_with([{"key":"fixture","url":self.record["alternate"]}])

    def test_suppression_blocks_all_network(self):
        self.record["suppressed"] = True
        self.assertEqual(self.run_diagnosis()["reason"], "suppressed")
        for m in (self.identity, self.seo, self.robots, self.browser):
            m.assert_not_called()

    def test_failed_identity_blocks_seo_and_ux(self):
        self.identity.return_value = {"status":"needs_manual_check"}
        self.assertEqual(self.run_diagnosis()["totals"], {SEO:"NOT_RUN",UX:"NOT_RUN"})
        self.seo.assert_not_called()
        self.browser.assert_not_called()

    def test_seo_and_robots_denials_block_browser(self):
        self.seo.return_value=("NOT_RUN", {})
        self.assertEqual(self.run_diagnosis()["reason"], "seo_not_confirmed")
        self.seo.return_value=("BEVESTIGD", {})
        self.robots.return_value="robots_disallowed"
        self.assertEqual(self.run_diagnosis()["reason"], "ux_robots_gate")
        self.browser.assert_not_called()

    def test_source_change_blocks_before_network(self):
        changed=dict(self.record, snapshot="changed")
        self.load.side_effect=[self.record, changed]
        with self.assertRaisesRegex(RuntimeError,"alternate_source_changed"):
            self.run_diagnosis()
        self.identity.assert_not_called()

    def test_wrong_browser_binding_blocks(self):
        self.browser.return_value=[{"key":"wrong"}]
        with self.assertRaisesRegex(RuntimeError,"alternate_browser_binding"):
            self.run_diagnosis()

    def test_incomplete_viewports_not_confirmed(self):
        self.merge.return_value=[("fixture","BEVESTIGD",{"viewports":{}})]
        self.assertEqual(self.run_diagnosis()["totals"][UX],"NIET_VERIFIEERBAAR")

    def test_selection_requires_exact_one_unresolved_record(self):
        # Exact source-join and suppression behavior are additionally covered
        # by the existing specialist_retest selection fixtures.
        record=dict(self.record, gaps={SEO:"invalid_origin",UX:"invalid_official_url"})
        with patch("specialist_alternate_homepage.select_gaps",return_value=[record,record]):
            with self.assertRaisesRegex(RuntimeError,"alternate_scope_changed"):
                select_alternate([],[],[],[],lambda x:x)

    def test_new_mode_requires_prior_retest_and_only_once(self):
        event={"action":"created","repository":{"full_name":cmd.REPO},"issue":{"number":cmd.ISSUE},
               "comment":{"id":2,"user":{"login":cmd.OWNER},"body":cmd.PREFIX2+MODE+":r-"+"a"*32}}
        prior=copy.deepcopy(event["comment"])
        prior["id"]=1
        prior["body"]=cmd.PREFIX2+cmd.RETEST_MODE+":r-"+"b"*32
        self.assertFalse(cmd.authorize_once(event,[event["comment"]]))
        self.assertTrue(cmd.authorize_once(event,[prior,event["comment"]]))
        earlier=copy.deepcopy(event["comment"])
        earlier["id"]=1
        earlier["body"]=cmd.PREFIX2+MODE+":r-"+"c"*32
        self.assertFalse(cmd.authorize_once(event,[prior,earlier,event["comment"]]))
        self.assertFalse(cmd.authorize_once(event,[prior,event["comment"]],attempt=2))
        with patch("specialist_alternate_homepage.run_for_owner") as run,patch.object(cmd.subprocess,"run") as sub:
            cmd.execute(MODE,event=event)
            run.assert_called_once_with(event)
            sub.assert_not_called()
