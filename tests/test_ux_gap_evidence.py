"""Synthetic recovery tests, no network, mailbox, or private register access."""
import copy
from datetime import datetime, timezone
import json
import unittest
from unittest.mock import Mock, patch

import leads_chat_command as cmd
import specialist_ux_gap_evidence as ux
from lead_audit_handoff import AUDIT_COLUMNS
from test_leads_chat_command import versioned_event, history_row

RUN = "99999999"


def fixture():
    records = [dict(record_key="fixture-"+str(i), source_sha256="a"*64,
                    snapshot="b"*64, url="https://fixture.invalid/",
                    suppressed=False) for i in range(5)]
    confirmed = {"inspected": "homepage_only_mobile_and_desktop",
                 "viewports": {"mobile": {"observed": True}, "desktop": {"observed": True}},
                 "confirmed_render_issues": [],
                 "potential_improvements_manual_review": [], "paid_ahrefs_units": 0}
    observations = [(r["record_key"], "BEVESTIGD" if i < 2 else "NIET_VERIFIEERBAAR",
                     copy.deepcopy(confirmed) if i < 2 else {"reason": "http_or_cross_origin"})
                    for i, r in enumerate(records)]
    return records, observations


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.records, self.observations = fixture()
        self.audits = [list(AUDIT_COLUMNS)]
        self.now = datetime.now(timezone.utc).isoformat()

    def rows(self):
        return ux.evidence_rows(self.records, self.observations, RUN, self.now)

    def test_exact_private_binding_and_pending(self):
        rows = self.rows()
        counts, reasons, pending = ux.read_private_evidence(self.records, self.audits+rows, RUN)
        self.assertEqual(counts, {"BEVESTIGD": 2, "NIET_VERIFIEERBAAR": 3})
        self.assertEqual(reasons, {"http_or_cross_origin": 3})
        self.assertEqual([x["record_key"] for x in pending],
                         [r["record_key"] for r in self.records[2:]])
        self.records[2]["suppressed"] = True
        self.assertTrue(ux.read_private_evidence(self.records, self.audits+rows, RUN)[2][0]["suppressed"])

    def test_incomplete_duplicate_changed_digest_or_source_rejected(self):
        rows = self.rows()
        for bad in (rows[:-1], rows+[rows[0]]):
            with self.assertRaises(RuntimeError):
                ux.read_private_evidence(self.records, self.audits+bad, RUN)
        changed = copy.deepcopy(rows)
        changed[0][2] = "c"*64
        with self.assertRaises(RuntimeError):
            ux.read_private_evidence(self.records, self.audits+changed, RUN)
        changed = copy.deepcopy(rows)
        facts = json.loads(changed[0][6])
        facts["source_snapshot"] = "c"*64
        changed[0][6] = json.dumps(facts)
        with self.assertRaises(RuntimeError):
            ux.read_private_evidence(self.records, self.audits+changed, RUN)

    def test_unknown_reason_and_unobserved_viewport_fail(self):
        self.observations[2][2]["reason"] = "https://unexpected.invalid"
        with self.assertRaises(RuntimeError):
            self.rows()
        self.observations[2][2]["reason"] = "http_or_cross_origin"
        self.observations[0][2]["viewports"]["mobile"]["observed"] = False
        with self.assertRaises(RuntimeError):
            self.rows()

    def test_capture_appends_only_and_counts_match(self):
        before = copy.deepcopy(self.audits)
        def load():
            return copy.deepcopy((self.records, self.audits))
        def save(rows):
            self.audits.extend(copy.deepcopy(rows))
        browser = Mock(return_value=[])
        merge = Mock(return_value=self.observations)
        receipt = ux.capture(load, Mock(return_value=None), browser, merge, save, RUN, capacity=100)
        self.assertEqual(receipt["current_confirmed"], 97)
        self.assertEqual(receipt["remaining"], 3)
        self.assertEqual(receipt["stored_rows"], 5)
        self.assertEqual(receipt["private_readback"], "PASS")
        self.assertEqual(self.audits[:len(before)], before)
        self.assertNotIn("fixture", json.dumps(receipt))
        blocked = Mock()
        with self.assertRaisesRegex(RuntimeError, "replay_or_capacity"):
            ux.capture(load, blocked, blocked, blocked, blocked, RUN, capacity=100)
        blocked.assert_not_called()

    def test_uncertain_append_readback_never_retries(self):
        load = lambda: copy.deepcopy((self.records, self.audits))
        save = Mock(side_effect=TimeoutError)
        with self.assertRaisesRegex(RuntimeError, "append_unconfirmed"):
            ux.capture(load, Mock(return_value=None), Mock(return_value=[]),
                       Mock(return_value=self.observations), save, RUN, capacity=100)
        save.assert_called_once()

    def test_no_requests_before_capacity_or_changed_source(self):
        robots, browser, store = Mock(), Mock(), Mock()
        with self.assertRaisesRegex(RuntimeError, "replay_or_capacity"):
            ux.capture(lambda:(self.records, self.audits), robots, browser,
                       Mock(), store, RUN, capacity=5)
        changed = copy.deepcopy(self.records)
        changed[0]["source_sha256"] = "c"*64
        with self.assertRaisesRegex(RuntimeError, "source_changed"):
            ux.capture(Mock(side_effect=[(self.records,self.audits),(changed,self.audits)]),
                       robots, browser, Mock(), store, RUN, capacity=100)
        robots.assert_not_called()
        browser.assert_not_called()
        store.assert_not_called()

    def test_suppression_and_robot_reason_preserved(self):
        self.records[0]["suppressed"] = True
        self.observations[0] = (self.records[0]["record_key"], "NOT_RUN",
                                {"reason": "historical_suppression"})
        self.observations[1] = (self.records[1]["record_key"], "NOT_RUN",
                                {"reason": "robots_unavailable"})
        rows = self.rows()
        counts, reasons, pending = ux.read_private_evidence(self.records, self.audits+rows, RUN)
        self.assertEqual(counts["NOT_RUN"], 2)
        self.assertEqual(reasons["historical_suppression"], 1)
        self.assertEqual(reasons["robots_unavailable"], 1)
        self.assertEqual(len(pending), 5)


class OwnerTests(unittest.TestCase):
    def test_once_after_original_retest_only(self):
        prior = versioned_event(cmd.UX_GAP_MODE, request_id="r-"+"b"*32, comment_id=499)
        event = versioned_event(ux.MODE)
        self.assertFalse(cmd.authorize_once(event, [history_row(event)]))
        history = [history_row(prior), history_row(event)]
        self.assertTrue(cmd.authorize_once(event, history))
        self.assertFalse(cmd.authorize_once(event, history, attempt=2))
        later = versioned_event(ux.MODE, request_id="r-"+"c"*32, comment_id=501)
        self.assertFalse(cmd.authorize_once(later, history+[history_row(later)]))
        with patch("specialist_ux_gap_evidence.run_for_owner") as run, \
             patch.object(cmd.subprocess, "run") as other:
            cmd.execute(ux.MODE, event=event)
            run.assert_called_once_with(event)
            other.assert_not_called()
