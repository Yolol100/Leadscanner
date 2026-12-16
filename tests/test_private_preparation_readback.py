"""Synthetic coverage tests; no live network, credentials or prospect records."""
import json
import unittest

from test_lead_audit_handoff import rows
from private_preparation_readback import AUDIT_COLUMNS, CHECKERS, coverage, prepare_hint_summary


def sample(n, *, include_design=False):
    history, evidence = rows(n)
    audits = [list(AUDIT_COLUMNS)]
    for proof in evidence[1:]:
        for checker in CHECKERS if include_design else CHECKERS[:1]:
            if checker == CHECKERS[0]:
                facts = {"checked_url": proof[5], "http_status": 200,
                         "title_present": False, "meta_description_present": True,
                         "html_truncated": False, "review_actions": ["SEO_METADATA_REVIEW"],
                         "google_map_link_hint": "OBSERVED"}
            else:
                facts = {"inspected": "homepage_only_mobile_and_desktop",
                         "viewports": {"mobile": {"observed": True}, "desktop": {"observed": True}},
                         "confirmed_render_issues": ["mobile_horizontal_overflow_observed"],
                         "potential_improvements_manual_review": ["no_visible_contact_cta_on_sampled_homepage"],
                         "public_google_profile": "LINK_SEEN_NOT_PROFILE_VERIFIED"}
            audits.append(["1234567", proof[0], proof[3], checker,
                           "2026-11-22T12:01:00+00:00", "BEVESTIGD",
                           json.dumps(facts)])
    return history, evidence, audits


class PreparationReadbackTests(unittest.TestCase):
    def test_private_failures_map_to_fixed_safe_diagnostics(self):
        from private_preparation_readback import _safe_diagnostic
        self.assertEqual(_safe_diagnostic(RuntimeError("readback_hint_count_mismatch"), "HINT_"),
                         "HINT_HINT_COUNT_MISMATCH")
        self.assertEqual(_safe_diagnostic(RuntimeError("secret@example.com"), "READBACK_"),
                         "READBACK_UNCLASSIFIED")

    def test_end_to_end_anonymous_receipt_for_all_specialist_goals(self):
        from test_chatgpt_followup_receipt import environment, event
        from chatgpt_followup_receipt import build_receipt, summary_output_fields
        for goal in (100, 200, 300):
            h, e, a = sample(goal, include_design=True)
            result = coverage(h, e, a, "1234567", goal)
            self.assertEqual(result["state"], "READY")
            hints = {"state": "READY", "hints": 0, "suppressed": 0, "ready": 0}
            fields = summary_output_fields(result["review_workload"], hints, goal, result["state"])
            env = environment(goal, PRIVATE_READBACK_STATE=fields.pop("state"),
                              **{"PRIVATE_" + key.upper(): value for key, value in fields.items()})
            receipt = build_receipt(event(goal), env)
            self.assertEqual(receipt["verified_lead_batch"], "COMPLETE")
            self.assertEqual(receipt["handoff_state"], "READY")
            self.assertFalse(receipt["production_acceptance"])
            self.assertEqual(receipt["google_profile"], "NOT_RUN")
            self.assertEqual(receipt["chatgpt_profile"], "NOT_RUN")
            self.assertNotIn(".invalid", json.dumps(receipt))

    def test_large_and_90_lead_research_runs_do_not_imply_audit_success(self):
        for goal in (90, 500):
            h, e = rows(goal)
            report = coverage(h, e, [], "1234567", goal)
            self.assertEqual(report["state"], "PARTIAL")
            self.assertEqual(report["verified"], goal)
            self.assertEqual(report["review_workload"], {"evidence_gap":goal, "technical_review":0,
                             "context_review":0, "no_technical_need_proven":0})
            for checker in CHECKERS:
                self.assertFalse(report["audit_coverage"][checker]["applicable"])
                self.assertEqual(report["audit_coverage"][checker]["confirmed"], 0)
                self.assertEqual(report["audit_coverage"][checker]["not_run"], goal)
        self.assertEqual(report["website_requests"], 0)
        self.assertEqual(report["sheet_writes"], 0)
        self.assertFalse(report["production_acceptance"])
        self.assertNotIn(".invalid", json.dumps(report))
        self.assertEqual(report["google_profile"], "NOT_RUN")
        self.assertEqual(report["chatgpt_profile"], "NOT_RUN")

    def test_candidate_goal_without_authorized_audits_stays_partial(self):
        h, e = rows(100)
        report = coverage(h, e, [], "1234567", 100, specialist_attempted=False)
        self.assertEqual(report["audit_coverage"][CHECKERS[0]]["not_run"], 100)
        self.assertFalse(report["audit_coverage"][CHECKERS[0]]["applicable"])
        self.assertEqual(report["verified"], 100)
        self.assertEqual(report["state"], "PARTIAL")
        self.assertEqual(report["review_workload"]["evidence_gap"], 100)

    def test_main_research_only_reads_no_opportunity_audit_table(self):
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock, patch
        from test_chatgpt_followup_receipt import event
        from private_preparation_readback import main

        for goal in (90, 100):
            with self.subTest(goal=goal), TemporaryDirectory() as tmp:
                h, e = rows(goal)
                conn = Mock()
                event_path = Path(tmp) / "event.json"
                output_path = Path(tmp) / "output"
                event_path.write_text(json.dumps(event(goal)), encoding="utf-8")
                env = {"GITHUB_EVENT_PATH": str(event_path), "GITHUB_EVENT_NAME": "issue_comment",
                       "GITHUB_RUN_ID": "1234567", "GITHUB_RUN_ATTEMPT": "1",
                       "EXPECTED_LEAD_GOAL": str(goal), "GITHUB_OUTPUT": str(output_path),
                       "RESULT_NO_WEBSITE_HINTS": "success", "EXPECTED_NO_WEBSITE_ADDED": "0",
                       "RESULT_TECHNICAL_SEO": "skipped", "RESULT_UX_BOOKING": "skipped"}
                with patch.dict(os.environ, env), \
                     patch("registry_readonly.authorized_session", return_value=conn), \
                     patch("registry_readonly.load_discovery_snapshot", return_value=([], h)) as snapshot, \
                     patch("fast_website_evidence._read", return_value=e), \
                     patch("no_website_priority._read", return_value=[]), \
                     patch("private_preparation_readback.prepare_hint_summary",
                           return_value={"hints":0,"suppressed":0,"ready":0}):
                    self.assertEqual(main(), 0)
                    snapshot.assert_called_once_with(session=conn, current_run="1234567")
                conn.get.assert_not_called()
                conn.post.assert_not_called()
                output = output_path.read_text(encoding="utf-8")
                self.assertIn("state=PARTIAL", output)
                self.assertIn("review_evidence_gap=" + str(goal) + "\n", output)
                self.assertIn("hint_state=READY\n", output)
                self.assertNotIn("{", output)
                from test_chatgpt_followup_receipt import environment
                from chatgpt_followup_receipt import build_receipt
                fields = dict(line.split("=", 1) for line in output.splitlines())
                receipt_env = environment(goal, RESULT_TECHNICAL_SEO="skipped",
                                          RESULT_UX_BOOKING="skipped",
                                          PRIVATE_READBACK_STATE=fields.pop("state"),
                                          **{"PRIVATE_" + k.upper():v for k,v in fields.items()})
                receipt = build_receipt(event(goal), receipt_env)
                self.assertEqual(receipt["verified_lead_batch"], "COMPLETE")
                self.assertEqual(receipt["preparation"]["website_hint_review"]["hints"], 0)
                self.assertEqual(receipt["preparation"]["review_workload"]["evidence_gap"], goal)

    def test_partial_hint_storage_is_read_back_but_never_marked_ready(self):
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock, patch
        from test_chatgpt_followup_receipt import event
        from private_preparation_readback import main

        with TemporaryDirectory() as tmp:
            h, e = rows(2)
            conn = Mock()
            event_path = Path(tmp) / "event.json"
            output_path = Path(tmp) / "output"
            event_path.write_text(json.dumps(event(2)), encoding="utf-8")
            env = {"GITHUB_EVENT_PATH": str(event_path), "GITHUB_EVENT_NAME": "issue_comment",
                   "GITHUB_RUN_ID": "1234567", "GITHUB_RUN_ATTEMPT": "1",
                   "EXPECTED_LEAD_GOAL": "2", "GITHUB_OUTPUT": str(output_path),
                   "RESULT_NO_WEBSITE_HINTS": "partial", "EXPECTED_NO_WEBSITE_ADDED": "1",
                   "RESULT_TECHNICAL_SEO": "skipped", "RESULT_UX_BOOKING": "skipped"}
            with patch.dict(os.environ, env), \
                 patch("registry_readonly.authorized_session", return_value=conn), \
                 patch("registry_readonly.load_discovery_snapshot", return_value=([], h)), \
                 patch("fast_website_evidence._read", return_value=e), \
                 patch("no_website_priority._read", return_value=[["header"]]), \
                 patch("private_preparation_readback.prepare_hint_summary",
                       return_value={"hints":1,"suppressed":0,"ready":1}):
                self.assertEqual(main(), 0)
            output = output_path.read_text(encoding="utf-8")
            self.assertIn("state=PARTIAL", output)
            self.assertIn("hint_state=PARTIAL", output)
            self.assertNotIn("hint_state=READY", output)
            conn.post.assert_not_called()

    def test_missing_or_uncertain_is_partial(self):
        h, e, a = sample(100, include_design=True)
        a[1][5] = "NIET_VERIFIEERBAAR"
        a.pop()
        report = coverage(h, e, a, "1234567", 100)
        self.assertEqual(report["state"], "PARTIAL")
        self.assertEqual(report["audit_coverage"][CHECKERS[0]]["uncertain"], 1)
        self.assertEqual(report["audit_coverage"][CHECKERS[1]]["missing"], 1)

    def test_both_specialists_complete(self):
        h, e, a = sample(100, include_design=True)
        report = coverage(h, e, a, "1234567", 100)
        self.assertEqual(report["state"], "READY")
        self.assertEqual(report["review_counts"]["GOOGLE_MAP_LINK_HINT"], 100)
        self.assertEqual(report["review_counts"]["SEO_METADATA_REVIEW"], 100)
        self.assertEqual(report["review_counts"]["WEBSITE_UX_REVIEW"], 100)
        self.assertEqual(report["google_profile"], "NOT_RUN")

    def test_unprepared_or_forged_confirmed_evidence_not_ready(self):
        h, e, a = sample(100, include_design=True)
        facts = json.loads(a[1][6])
        del facts["review_actions"]
        a[1][6] = json.dumps(facts)
        self.assertEqual(coverage(h, e, a, "1234567", 100)["state"], "PARTIAL")
        a[1][6] = '{"fixture":true}'
        with self.assertRaisesRegex(RuntimeError, "confirmed_seo_payload"):
            coverage(h, e, a, "1234567", 100)

    def test_workload_prioritizes_gaps_and_never_counts_a_record_twice(self):
        h, e, a = sample(100, include_design=True)
        for index in (1, 3):
            facts = json.loads(a[index][6])
            facts["review_actions"] = ["NO_TECHNICAL_NEED_PROVEN"]
            facts["title_present"] = True
            a[index][6] = json.dumps(facts)
            ux = json.loads(a[index+1][6])
            ux["confirmed_render_issues"] = []
            if index == 3:
                ux["potential_improvements_manual_review"] = []
            a[index+1][6] = json.dumps(ux)
        a[5][5] = "NIET_VERIFIEERBAAR"
        report = coverage(h, e, a, "1234567", 100)
        self.assertEqual(report["review_workload"], {"evidence_gap":1, "technical_review":97,
                         "context_review":1, "no_technical_need_proven":1})
        self.assertEqual(report["state"], "PARTIAL")

    def test_hint_count_readback_and_fresh_suppression(self):
        from test_no_website_review import hint, registry
        from no_website_priority import HEADERS
        from dedupe_preflight import candidate_identity
        reg = registry({"identity":candidate_identity({"lead_id":"old"}),
                        "status":"sent","row_number":4})
        rows = [list(HEADERS), hint("new","New fixture"), hint("old","Old fixture")]
        self.assertEqual(prepare_hint_summary(rows, reg, "123", 2),
                         {"hints":2,"suppressed":1,"ready":1})
        self.assertEqual(prepare_hint_summary([list(HEADERS)], reg, "123", 0),
                         {"hints":0,"suppressed":0,"ready":0})
        with self.assertRaises(RuntimeError):
            prepare_hint_summary(rows, reg, "123", 1)
        with self.assertRaises(ValueError):
            prepare_hint_summary(rows, [], "123", 2)
        with self.assertRaises(ValueError):
            prepare_hint_summary(rows, reg, "123", 26)

    def test_exact_batch_required(self):
        h, e, a = sample(1)
        with self.assertRaisesRegex(RuntimeError, "readback_batch_incomplete"):
            coverage(h, e, a, "1234567", 2)

    def test_wrong_hash_duplicate_unknown_identity_and_stale_date_block(self):
        for column, value in ((2, "wrong"), (1, "Approved:unknown"),
                              (4, "2026-11-21T12:00:00Z"), (5, "invented"),
                              (6, "{}"), (6, "[]")):
            h, e, a = sample(100, include_design=True)
            a[1][column] = value
            with self.subTest(column=column, value=value), self.assertRaises((ValueError, RuntimeError)):
                coverage(h, e, a, "1234567", 100)
        h, e, a = sample(100, include_design=True)
        a.append(list(a[1]))
        with self.assertRaisesRegex(RuntimeError, "readback_audit_binding_invalid"):
            coverage(h, e, a, "1234567", 100)

    def test_other_run_not_counted(self):
        h, e, a = sample(100, include_design=True)
        a[1][0] = "999"
        result = coverage(h, e, a, "1234567", 100)
        self.assertEqual(result["state"], "PARTIAL")
        self.assertEqual(result["audit_coverage"][CHECKERS[0]]["missing"], 1)
