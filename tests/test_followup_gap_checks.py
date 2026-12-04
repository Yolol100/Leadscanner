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

    def test_confirmation_requires_both_observed_viewports_and_bound_results(self):
        h, e, a, s = self.fixture()
        targets = ux.select_targets(h, e, a, s)
        robots = Mock(return_value=None)
        browser = Mock(side_effect=lambda ready: [{"key": r["key"]} for r in ready])
        details = dict(inspected="homepage_only_mobile_and_desktop",
                       viewports={"desktop":{"observed":True},"mobile":{"observed":True}},
                       confirmed_render_issues=[], potential_improvements_manual_review=[])
        merge = Mock(return_value=[(r["record_key"], "BEVESTIGD", details) for r in targets])
        self.assertEqual(ux.retest(lambda: targets, robots, browser, merge), {"BEVESTIGD":5})
        self.assertEqual(len(browser.call_args.args[0]), 5)
        details["viewports"]["mobile"]["observed"] = False
        with self.assertRaises(RuntimeError):
            ux.retest(lambda: targets, robots, browser, merge)
        merge.return_value = [("wrong", "NOT_RUN", {}) for _ in targets]
        with self.assertRaisesRegex(RuntimeError, "browser_binding"):
            ux.retest(lambda: targets, robots, browser, merge)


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
        first = email.run_batch(load, save, worker, baseline_sha256=email.baseline_digest(cp), total=3, first_confirmed=1, limit=1)
        self.assertEqual((first["remaining"], first["checked_this_run"]), (1, 1))
        second = email.run_batch(load, save, worker, baseline_sha256=email.baseline_digest(cp), total=3, first_confirmed=1)
        self.assertEqual(second["confirmed_publication"], 3)
        self.assertEqual(second["remaining"], 0)
        third = email.run_batch(load, save, worker, baseline_sha256=email.baseline_digest(cp), total=3, first_confirmed=1)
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
                            baseline_sha256=email.baseline_digest(cp), total=3, first_confirmed=1)
        self.assertEqual(save.call_count, 1)

    def test_missing_checkpoint_no_site_visits(self):
        h, e, s, cp = self.fixture()
        worker, save = Mock(), Mock()
        with self.assertRaises(RuntimeError):
            email.run_batch(lambda: (h, e, s, []), save, worker,
                            baseline_sha256=email.baseline_digest(cp), total=3, first_confirmed=1)
        worker.assert_not_called()
        save.assert_not_called()

    def test_baseline_pin_change_and_incomplete_suppression_block_before_http(self):
        h, e, s, cp = self.fixture()
        pin = email.baseline_digest(cp)
        altered = copy.deepcopy(cp)
        altered[2][4] = "https://test-1.invalid/another-contact"
        worker, save = Mock(), Mock()
        with self.assertRaisesRegex(RuntimeError, "baseline_pin_mismatch"):
            email.run_batch(lambda: (h, e, s, altered), save, worker,
                            baseline_sha256=pin, total=3, first_confirmed=1)
        with self.assertRaisesRegex(RuntimeError, "suppression_incomplete"):
            email.run_batch(lambda: (h, e, s[:-1], cp), save, worker,
                            baseline_sha256=pin, total=3, first_confirmed=1)
        worker.assert_not_called()
        save.assert_not_called()

    def test_scan_complete_is_not_verification_complete(self):
        h, e, s, cp = self.fixture()
        pin = email.baseline_digest(cp)
        state = copy.deepcopy(cp)

        def save(updates):
            for number, outcome in updates.items():
                state[number-1][5:9] = outcome

        def inspect(record):
            return ["NOT_CONFIRMED_HOME", "2026-11-22T12:03:00+00:00",
                    record["website"], "exact_address_not_observed"]

        report = email.run_batch(lambda: (h, e, s, copy.deepcopy(state)),
                                 save, inspect, baseline_sha256=pin,
                                 total=3, first_confirmed=1)
        self.assertEqual(report["scan_state"], "COMPLETE")
        self.assertEqual(report["verification_state"], "PARTIAL")
        self.assertEqual(report["confirmed_publication"], 1)

    def test_homepage_exact_address_and_robots_boundary(self):
        record = dict(company="Test bedrijf", website="https://test.invalid/contact",
                      email="info@test.invalid", branch="kappers")
        with patch("verify_official_lead._safe_same_site", return_value=True), \
             patch("verify_official_lead.identity_words_match", return_value=True), \
             patch("verify_official_lead.BRANCH_PROOF", {"kappers": ["kapper"]}), \
             patch("verify_official_lead._robots_policy", return_value=True) as robots, \
             patch("verify_official_lead._get", return_value=
                   '<p>Test bedrijf kapper</p><a href="mailto:info@test.invalid">Contact</a>') as get:
            result = email.inspect_homepage(record)
            self.assertEqual(result[0], "CONFIRMED_HOME")
            self.assertEqual(result[2], "https://test.invalid/")
            get.assert_called_once()
            self.assertEqual(get.call_args.args[0], "https://test.invalid/")
            get.reset_mock()
            get.return_value = "<p>Test bedrijf kapper info@test.invalid.other</p>"
            self.assertEqual(email.inspect_homepage(record)[0], "NOT_CONFIRMED_HOME")
            get.reset_mock()
            robots.return_value = None
            self.assertEqual(email.inspect_homepage(record)[0], "BLOCKED_HOME")
            get.assert_not_called()

    def test_wrong_identity_cannot_confirm_published_address(self):
        record = dict(company="Test bedrijf", website="https://test.invalid/",
                      email="info@test.invalid", branch="kappers")
        with patch("verify_official_lead._safe_same_site", return_value=True), \
             patch("verify_official_lead._robots_policy", return_value=True), \
             patch("verify_official_lead._get", return_value="<p>info@test.invalid</p>"), \
             patch("verify_official_lead.identity_words_match", return_value=False):
            self.assertEqual(email.inspect_homepage(record)[0], "BLOCKED_HOME")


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
