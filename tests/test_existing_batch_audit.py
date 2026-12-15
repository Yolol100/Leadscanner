"""Synthetic regressions: no websites, credentials, real register or paid calls."""
import copy
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from test_lead_audit_handoff import rows
from lead_audit_handoff import AUDIT_COLUMNS
from existing_batch_audit import SEO, UX, select_pending, observe, audit

RUN = "1234567"
GOAL = 100


def fixture():
    history, evidence = rows(GOAL, RUN)
    suppressions = [dict(source="LeadHistory", row_number=i, first_seen_run=RUN,
                         status="verified_lead") for i in range(2, GOAL + 2)]
    return history, evidence, [list(AUDIT_COLUMNS)], suppressions


def stored(proof, checker, status="NOT_RUN"):
    return [RUN, proof[0], proof[3], checker, datetime.now(timezone.utc).isoformat(),
            status, '{"reason":"fixture"}']


class ExistingBatchAuditTests(unittest.TestCase):
    @patch("existing_batch_audit.match_candidate", return_value=False)
    def test_exact_cohort_reuses_stored_and_never_retries_uncertain(self, match):
        h, e, a, s = fixture()
        a.extend([stored(e[1], SEO), stored(e[1], UX), stored(e[2], SEO)])
        state = select_pending(h, e, a, s, RUN, GOAL)
        self.assertEqual(len(state["records"]), 99)
        self.assertEqual(state["records"][0]["missing"], (UX,))
        self.assertFalse(state["records"][0]["seo_confirmed"])
        self.assertEqual(match.call_count, 100)
        # Only the current historical record is exempted.
        self.assertEqual(len(match.call_args.args[1]), 99)

    @patch("existing_batch_audit.match_candidate", return_value=True)
    def test_suppressed_batch_is_no_site_no_write(self, match):
        h, e, a, s = fixture()
        load = lambda: select_pending(h, e, a, s, RUN, GOAL)
        observer, writer, capacity = Mock(), Mock(), Mock()
        result = audit(load, observer, writer, capacity)
        self.assertEqual(result["suppressed"], GOAL)
        self.assertEqual(result["added"], 0)
        for fn in (observer, writer, capacity):
            fn.assert_not_called()

    @patch("existing_batch_audit.match_candidate", return_value=False)
    def test_incomplete_history_or_tampered_audit_blocks(self, match):
        h, e, a, s = fixture()
        for history, evidence in ((h[:-1], e), (h, e[:-1])):
            with self.assertRaises(RuntimeError):
                select_pending(history, evidence, a, s, RUN, GOAL)
        bad = stored(e[1], SEO)
        bad[2] = "wrong"
        with self.assertRaises(RuntimeError):
            select_pending(h, e, a + [bad], s, RUN, GOAL)
        with self.assertRaises(RuntimeError):
            select_pending(h, e, a, s[1:], RUN, GOAL)

    @patch("existing_batch_audit.match_candidate", return_value=False)
    def test_missing_rows_only_and_noop_after_completion(self, match):
        h, e, a, s = fixture()
        for proof in e[2:]:
            a.extend([stored(proof, SEO), stored(proof, UX)])
        def load():
            return select_pending(h, e, copy.deepcopy(a), s, RUN, GOAL)
        def observe_batch(batch):
            self.assertEqual(len(batch), 1)
            self.assertEqual(batch[0]["missing"], (SEO, UX))
            return [stored(e[1], SEO), stored(e[1], UX)]
        def append(proposals):
            a.extend(copy.deepcopy(proposals))
            return len(proposals)
        observer, writer, capacity = Mock(side_effect=observe_batch), Mock(side_effect=append), Mock()
        result = audit(load, observer, writer, capacity)
        self.assertEqual(result["added"], 2)
        self.assertEqual(result["state"], "PARTIAL")
        observer.assert_called_once()
        writer.assert_called_once()
        capacity.assert_called_once_with(201)
        result = audit(load, observer, writer, capacity)
        self.assertEqual(result["added"], 0)
        observer.assert_called_once()
        writer.assert_called_once()

    @patch("existing_batch_audit.match_candidate", return_value=False)
    def test_change_during_observation_stops_before_append(self, match):
        h, e, a, s = fixture()
        load = Mock(side_effect=lambda: select_pending(h, e, copy.deepcopy(a), s, RUN, GOAL))
        def observe_batch(batch):
            a.append(stored(e[1], SEO))
            return []
        writer = Mock()
        with self.assertRaisesRegex(RuntimeError, "source_changed"):
            audit(load, observe_batch, writer, Mock())
        writer.assert_not_called()

    def test_failed_seo_does_not_trigger_robots_or_browser(self):
        record = dict(record_key="key", source_sha256="hash", url="https://fixture.invalid/",
                      missing=(SEO, UX), seo_confirmed=False)
        seo = Mock(return_value=("NIET_VERIFIEERBAAR", {"reason": "fixture"}))
        robots, browser = Mock(), Mock()
        def merge(records, reasons, observed):
            self.assertEqual(reasons, ["seo_not_confirmed"])
            self.assertEqual(observed, [])
            return [("key", "NOT_RUN", {"reason": reasons[0]})]
        result = observe([record], RUN, seo, robots, browser, merge)
        self.assertEqual([r[5] for r in result], ["NIET_VERIFIEERBAAR", "NOT_RUN"])
        robots.assert_not_called()
        browser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
