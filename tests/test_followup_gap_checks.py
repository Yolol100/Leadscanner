"""Synthetic-only tests for the owner follow-up routes."""
import copy
import json
import unittest
from unittest.mock import Mock, patch

import leads_chat_command as cmd
import specialist_ux_gap_retest as ux
import email_homepage_recheck as email
from test_private_preparation_readback import sample
from dedupe_preflight import candidate_identity


def fixtures(n):
    h, e, a = sample(n, include_design=True)
    s = [dict(source="LeadHistory", row_number=i, first_seen_run=r[0],
              status="verified_lead", identity=candidate_identity(dict(
              company=r[1], website=r[2], email=r[3], official_url=r[4])))
         for i, r in enumerate(h[1:], 2)]
    return h, e, a, s


class UXGapTests(unittest.TestCase):
    def fixture(self):
        h, e, a, s = fixtures(100)
        for row in h[1:]:
            row[0] = ux.RUN_ID
        for row in a[1:]:
            row[0] = ux.RUN_ID
        for row in s:
            row["first_seen_run"] = ux.RUN_ID
        for i in range(5):
            row = a[2+2*i]
            row[5] = "NIET_VERIFIEERBAAR" if i < 2 else "NOT_RUN"
            row[6] = json.dumps({"reason": "fixture_gap"})
        return h, e, a, s

    def test_only_exact_five_gaps(self):
        h, e, a, s = self.fixture()
        targets = ux.select_targets(h, e, a, s)
        self.assertEqual(len(targets), 5)
        self.assertFalse(any(r["suppressed"] for r in targets))
        self.assertEqual({r["record_key"] for r in targets}, {a[2+2*i][1] for i in range(5)})

    def test_changed_coverage_or_missing_own_row_blocks(self):
        h, e, a, s = self.fixture()
        with self.assertRaises(RuntimeError):
            ux.select_targets(h, e, a, s[1:])
        a.pop()
        with self.assertRaises(RuntimeError):
            ux.select_targets(h, e, a, s)

    def test_suppressed_does_not_visit_and_no_partial_success(self):
        def merge_reports(records, gated, browser_results):
            self.assertEqual(browser_results, [])
            return [(r["record_key"], "NOT_RUN", {"reason": reason})
                    for r, reason in zip(records, gated)]
        h, e, a, s = self.fixture()
        other = dict(s[0], source="Other", status="opt_out")
        targets = ux.select_targets(h, e, a, s+[other])
        robots = Mock(return_value="robots_disallowed")
        browser = Mock()
        result = ux.retest(lambda: targets, robots, browser, merge_reports)
        self.assertEqual(result, {"NOT_RUN": 5})
        self.assertEqual(robots.call_count, 4)
        browser.assert_not_called()

    def test_changed_source_before_browser_stops(self):
        h, e, a, s = self.fixture()
        targets = ux.select_targets(h, e, a, s)
        changed = copy.deepcopy(targets)
        changed[0]["snapshot"] = "changed"
        browser = Mock()
        robots = Mock()
        with self.assertRaises(RuntimeError):
            ux.retest(Mock(side_effect=[targets, changed]), robots, browser, Mock())
        robots.assert_not_called()
        browser.assert_not_called()


class EmailCheckpointTests(unittest.TestCase):
    def fixture(self):
        h, e, _, s = fixtures(3)
        cp = [list(email.COLUMNS)]
        for i, proof in enumerate(e[1:]):
            cp.append([proof[0], proof[3],
                       "CONTACT_CONFIRMED" if i == 0 else "HOME_PENDING",
                       "2026-11-22T12:02:00+00:00", proof[8], "", "", "", ""])
        return h, e, s, cp

    def test_complete_source_and_exact_first_count(self):
        h, e, s, cp = self.fixture()
        self.assertEqual(len(email.bind(h, e, cp, total=3, first_confirmed=1)), 3)
        with self.assertRaises(RuntimeError):
            email.bind(h, e, cp, total=3, first_confirmed=2)
        cp[2][1] = "wrong"
        with self.assertRaises(RuntimeError):
            email.bind(h, e, cp, total=3, first_confirmed=1)

    def test_resume_only_pending_and_readback(self):
        h, e, s, cp = self.fixture()
        state = [h, e, s, cp]

        def load():
            return tuple(copy.deepcopy(state))

        def save(updates):
            for number, outcome in updates.items():
                state[3][number-1][5:9] = outcome

        def inspect(record):
            return ["CONFIRMED_HOME", "2026-11-22T12:03:00+00:00",
                    record["website"], "exact_published_address"]

        worker = Mock(side_effect=inspect)
        first = email.run_batch(load, save, worker, total=3, first_confirmed=1, limit=1)
        self.assertEqual((first["remaining"], first["checked_this_run"]), (1, 1))
        second = email.run_batch(load, save, worker, total=3, first_confirmed=1)
        self.assertEqual(second["confirmed_publication"], 3)
        self.assertEqual(second["remaining"], 0)
        third = email.run_batch(load, save, worker, total=3, first_confirmed=1)
        self.assertEqual(third["checked_this_run"], 0)
        self.assertEqual(worker.call_count, 2)
        self.assertEqual(state[3][1], cp[1])

    def test_no_retry_after_unconfirmed_write(self):
        h, e, s, cp = self.fixture()
        worker = Mock(side_effect=lambda r: ["CONFIRMED_HOME",
             "2026-11-22T12:03:00+00:00", r["website"], "exact_published_address"])
        save = Mock(side_effect=TimeoutError)
        with self.assertRaisesRegex(RuntimeError, "write_unconfirmed"):
            email.run_batch(lambda: (h, e, s, cp), save, worker,
                            total=3, first_confirmed=1)
        self.assertEqual(save.call_count, 1)

    def test_missing_checkpoint_no_site_visits(self):
        h, e, s, cp = self.fixture()
        worker, save = Mock(), Mock()
        with self.assertRaises(RuntimeError):
            email.run_batch(lambda: (h, e, s, []), save, worker,
                            total=3, first_confirmed=1)
        worker.assert_not_called()
        save.assert_not_called()


class OwnerModeTests(unittest.TestCase):
    def test_fixed_modes_and_no_discovery(self):
        for mode, module in [(ux.MODE, "specialist_ux_gap_retest"),
                             (email.MODE, "email_homepage_recheck")]:
            raw = cmd.PREFIX2 + mode + ":r-" + "a"*32
            self.assertEqual(cmd.parse_command(raw)[0], mode)
            with self.assertRaises(ValueError):
                cmd.parse_command(cmd.PREFIX + mode)
            with patch(module+".run_for_owner") as run, patch.object(cmd.subprocess, "run") as other:
                cmd.execute(mode, event={})
                run.assert_called_once_with({})
                other.assert_not_called()
        with self.assertRaises(ValueError):
            cmd.parse_command(cmd.PREFIX2+"RETEST_UX_999:r-"+"a"*32)
