"""Synthetic exact-scope final diagnostic tests; no real website or register."""
import copy
from datetime import datetime, timezone
import json
import unittest
from unittest.mock import Mock, patch

import leads_chat_command as cmd
import specialist_ux_final_diagnostic as final
from specialist_ux_gap_evidence import evidence_rows
from lead_audit_handoff import AUDIT_COLUMNS
from test_ux_gap_evidence import fixture
from test_leads_chat_command import versioned_event, history_row

RUN = "99999998"


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.records, observed = fixture()
        observed[2] = (self.records[2]["record_key"], "BEVESTIGD",
                       copy.deepcopy(observed[0][2]))
        self.audits = [list(AUDIT_COLUMNS)] + evidence_rows(
            self.records, observed, final.RECOVERY_RUN, datetime.now(timezone.utc).isoformat())
        self.before = copy.deepcopy(self.audits)
        self.pending = self.records[3:]

    def load(self):
        return copy.deepcopy((self.records, self.audits))

    def store(self, rows):
        self.audits.extend(copy.deepcopy(rows))

    def test_exact_two_current_results_and_no_double_count(self):
        _, observations = fixture()
        results = [(self.pending[0]["record_key"], "BEVESTIGD", observations[0][2]),
                   (self.pending[1]["record_key"], "NIET_VERIFIEERBAAR", {"reason": "http_403"})]
        browser, robots = Mock(return_value=[]), Mock(return_value=None)
        receipt = final.diagnose(self.load, robots, browser, Mock(return_value=results),
                                 self.store, RUN, capacity=100)
        self.assertEqual(receipt["current_confirmed"], 99)
        self.assertEqual(receipt["remaining"], 1)
        self.assertEqual(receipt["reasons"], {"http_403": 1})
        self.assertEqual(receipt["private_readback"], "PASS")
        self.assertEqual(self.audits[:-2], self.before)
        self.assertEqual(len(browser.call_args.args[0]), 2)
        self.assertEqual({x["key"] for x in browser.call_args.args[0]},
                         {r["record_key"] for r in self.pending})
        self.assertEqual(robots.call_count, 2)
        self.assertNotIn("fixture", json.dumps(receipt))
        with self.assertRaisesRegex(RuntimeError, "replay_or_capacity"):
            final.diagnose(self.load, robots, browser, Mock(), self.store, RUN, capacity=100)

    def test_current_suppression_and_robots_gate_never_visit_browser(self):
        self.records[3]["suppressed"] = True
        robots, browser = Mock(return_value="robots_disallowed"), Mock()
        observations = [(self.pending[0]["record_key"], "NOT_RUN",
                         {"reason": "historical_suppression"}),
                        (self.pending[1]["record_key"], "NOT_RUN",
                         {"reason": "robots_disallowed"})]
        receipt = final.diagnose(self.load, robots, browser, Mock(return_value=observations),
                                 self.store, RUN, capacity=100)
        self.assertEqual(receipt["current_confirmed"], 98)
        self.assertEqual(receipt["remaining"], 2)
        robots.assert_called_once()
        browser.assert_not_called()

    def test_incomplete_or_changed_source_blocks_before_requests(self):
        robots, browser, store = Mock(), Mock(), Mock()
        self.audits.pop()
        with self.assertRaises(RuntimeError):
            final.diagnose(self.load, robots, browser, Mock(), store, RUN, capacity=100)
        self.audits = copy.deepcopy(self.before)
        changed = copy.deepcopy(self.records)
        changed[0]["source_sha256"] = "c"*64
        with self.assertRaisesRegex(RuntimeError, "source_changed"):
            final.diagnose(Mock(side_effect=[self.load(), (changed, self.audits)]),
                           robots, browser, Mock(), store, RUN, capacity=100)
        robots.assert_not_called()
        browser.assert_not_called()
        store.assert_not_called()

    def test_legacy_or_arbitrary_failure_cannot_be_accepted(self):
        for reason in ("http_or_cross_origin", "https://private.invalid"):
            obs = [(r["record_key"], "NIET_VERIFIEERBAAR", {"reason": reason})
                   for r in self.pending]
            save = Mock()
            with self.assertRaisesRegex(RuntimeError, "reason_invalid"):
                final.diagnose(self.load, Mock(return_value=None), Mock(return_value=[]),
                               Mock(return_value=obs), save, RUN, capacity=100)
            save.assert_not_called()

    def test_uncertain_append_is_not_retried(self):
        obs = [(r["record_key"], "NIET_VERIFIEERBAAR", {"reason": "cross_origin"})
               for r in self.pending]
        save = Mock(side_effect=TimeoutError)
        with self.assertRaisesRegex(RuntimeError, "append_unconfirmed"):
            final.diagnose(self.load, Mock(return_value=None), Mock(return_value=[]),
                           Mock(return_value=obs), save, RUN, capacity=100)
        save.assert_called_once()


class OwnerTests(unittest.TestCase):
    def test_exact_once_after_retest_and_private_evidence_capture(self):
        original = versioned_event(cmd.UX_GAP_MODE, request_id="r-"+"b"*32, comment_id=498)
        recovery = versioned_event(cmd.UX_EVIDENCE_MODE, request_id="r-"+"c"*32, comment_id=499)
        event = versioned_event(final.MODE)
        self.assertFalse(cmd.authorize_once(event,[history_row(event)]))
        history = [history_row(original), history_row(recovery), history_row(event)]
        self.assertTrue(cmd.authorize_once(event,history))
        self.assertFalse(cmd.authorize_once(event,history,attempt=2))
        later=versioned_event(final.MODE,request_id="r-"+"d"*32,comment_id=501)
        self.assertFalse(cmd.authorize_once(later,history+[history_row(later)]))
        with patch("specialist_ux_final_diagnostic.run_for_owner") as run, \
             patch.object(cmd.subprocess, "run") as other:
            cmd.execute(final.MODE,event=event)
            run.assert_called_once_with(event)
            other.assert_not_called()
