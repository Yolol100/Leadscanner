import copy
import unittest
from unittest.mock import Mock
from specialist_canary import rehearse


class SpecialistCanaryTests(unittest.TestCase):
    def setUp(self):
        self.record = {"record_key": "opaque-fixture", "source_sha256": "a" * 64,
                       "url": "https://example.com/"}
        self.load = Mock(return_value=self.record)
        self.seo = Mock(return_value=("BEVESTIGD", {"fixture": True}))
        self.robots = Mock(return_value=None)
        self.browser = Mock(return_value=[{"key": "opaque-fixture"}])
        self.data = {"inspected": "homepage_only_mobile_and_desktop", "viewports":
                     {"mobile": {"observed": True}, "desktop": {"observed": True}}}
        self.merge = Mock(return_value=[("opaque-fixture", "BEVESTIGD", self.data)])
        self.review = Mock(return_value=("NO_TECHNICAL_NEED_PROVEN",))

    def run_probe(self):
        return rehearse(self.load, self.seo, self.robots, self.browser, self.merge, self.review)

    def test_complete_exact_readback(self):
        self.assertEqual(self.run_probe(), ("BEVESTIGD", "BEVESTIGD"))
        self.assertEqual(self.load.call_count, 2)
        self.browser.assert_called_once_with([{"key": "opaque-fixture", "url": "https://example.com/"}])

    def test_seo_failure_never_opens_browser(self):
        for status in ("NOT_RUN", "NIET_VERIFIEERBAAR"):
            self.seo.return_value = (status, {})
            self.assertEqual(self.run_probe(), (status, "NOT_RUN"))
        self.robots.assert_not_called()
        self.browser.assert_not_called()

    def test_incomplete_technical_evidence_is_not_success(self):
        self.review.return_value = ("NEEDS_EVIDENCE",)
        self.assertEqual(self.run_probe(), ("NIET_VERIFIEERBAAR", "NOT_RUN"))
        self.browser.assert_not_called()

    def test_robots_denial_never_opens_browser(self):
        self.robots.return_value = "robots_disallowed"
        self.merge.return_value = [("opaque-fixture", "NOT_RUN", {})]
        self.assertEqual(self.run_probe(), ("BEVESTIGD", "NOT_RUN"))
        self.browser.assert_not_called()

    def test_missing_viewport_is_not_success(self):
        self.data["viewports"].pop("desktop")
        self.assertEqual(self.run_probe(), ("BEVESTIGD", "NIET_VERIFIEERBAAR"))

    def test_changed_private_proof_fails(self):
        changed = copy.deepcopy(self.record)
        changed["source_sha256"] = "b" * 64
        self.load.side_effect = [self.record, changed]
        with self.assertRaisesRegex(RuntimeError, "canary_source_changed"):
            self.run_probe()

    def test_foreign_browser_identity_fails(self):
        self.merge.return_value = [("foreign-fixture", "BEVESTIGD", self.data)]
        with self.assertRaisesRegex(RuntimeError, "canary_browser_binding"):
            self.run_probe()

    def test_invalid_status_fails(self):
        self.seo.return_value = ("invented", {})
        with self.assertRaisesRegex(RuntimeError, "canary_status_invalid"):
            self.run_probe()


class CanarySelectionTests(unittest.TestCase):
    def setUp(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from specialist_canary import choose_record
        self.choose = choose_record
        self.row = ["123", "Fixture B.V.", "https://example.com/", "info@example.com",
                    "https://example.com/contact/", "1", "bedrijven", "Goedendag,", "verified_website_and_email"]
        self.approved = [["header"], self.row]
        self.history = [["header"], self.row[:5] + ["verified_lead", "", "2026-12-03T00:00:00Z"]]
        self.proof = {"record_key": "Approved:" + "a" * 24,
                      "source_sha256": "b" * 64, "url": self.row[2]}
        self.self_entry = {"source": "LeadHistory", "row_number": 2,
                           "first_seen_run": "123", "status": "verified_lead"}
        self.other_entry = {"source": "fixture_suppression"}
        self.suppressions = [self.self_entry, self.other_entry]
        self.snapshot = Mock()
        self.select = Mock(return_value=[self.proof])
        self.match = Mock(return_value=None)
        modules = {"registry_readonly": SimpleNamespace(validate_approved_snapshot=self.snapshot),
                   "lead_batch_technical": SimpleNamespace(select_verified=self.select),
                   "lead_audit_handoff": SimpleNamespace(_digest=lambda _: "a" * 64),
                   "dedupe_preflight": SimpleNamespace(match_candidate=self.match)}
        self.patch = patch.dict(sys.modules, modules)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def select_record(self):
        return self.choose(self.approved, self.history, [], self.suppressions)

    def test_only_own_exact_history_row_removed_from_suppression(self):
        self.assertEqual(self.select_record(), self.proof)
        self.assertEqual(self.match.call_args.args[1], [self.other_entry])
        self.select.assert_called_once_with(self.history, [], "123", 1)

    def older_cohort(self, *, confirmed=True):
        self.row[1] = "Fixture current shop"
        self.history[1][1] = self.row[1]
        old = ["122", "Fixture older B.V.", "https://older.invalid/", "info@older.invalid",
               "https://older.invalid/contact/", "verified_lead", "", "2026-11-01T00:00:00Z"]
        self.history.insert(1, old)
        self.self_entry["row_number"] = 3
        self.older_entry = {"source": "LeadHistory", "row_number": 2,
                            "first_seen_run": "122", "status": "verified_lead"}
        self.suppressions.append(self.older_entry)
        self.older_proof = {**self.proof, "url": old[2]}
        self.select.side_effect = lambda h, e, rid, n: [
            self.older_proof if rid == "122" else self.proof]
        evidence = ["opaque", "Approved", "2", "a" * 64, *old[1:4],
                    "bakery", old[4], "{}", "[]", old[7],
                    "verified_with_detail" if confirmed else "unknown", ""]
        return [["header"], evidence]

    def test_complete_older_cohort_preserves_corporate_gate(self):
        evidence = self.older_cohort()
        self.assertEqual(self.choose(self.approved, self.history, evidence, self.suppressions),
                         self.older_proof)
        self.assertEqual([x.args[2] for x in self.select.call_args_list], ["123", "122"])
        self.assertIn(self.self_entry, self.match.call_args.args[1])
        self.assertNotIn(self.older_entry, self.match.call_args.args[1])

    def test_unconfirmed_older_evidence_never_becomes_canary(self):
        evidence = self.older_cohort(confirmed=False)
        with self.assertRaisesRegex(RuntimeError, "canary_no_eligible_record"):
            self.choose(self.approved, self.history, evidence, self.suppressions)
        self.select.assert_called_once()
        self.match.assert_not_called()

    def test_other_suppression_blocks_historical_fallback(self):
        evidence = self.older_cohort()
        self.match.return_value = {"matched_by": ["domain"]}
        with self.assertRaisesRegex(RuntimeError, "canary_no_eligible_record"):
            self.choose(self.approved, self.history, evidence, self.suppressions)
        self.assertEqual(self.select.call_count, 2)

    def test_corrupt_current_proof_never_falls_back(self):
        evidence = self.older_cohort()
        self.select.side_effect = RuntimeError("source_batch_incomplete")
        with self.assertRaisesRegex(RuntimeError, "source_batch_incomplete"):
            self.choose(self.approved, self.history, evidence, self.suppressions)
        self.select.assert_called_once()
        self.match.assert_not_called()

    def test_other_suppression_blocks(self):
        self.match.return_value = {"matched_by": ["domain"]}
        with self.assertRaisesRegex(RuntimeError, "canary_no_eligible_record"):
            self.select_record()

    def test_missing_exact_history_suppression_blocks(self):
        self.self_entry["row_number"] = 99
        with self.assertRaisesRegex(RuntimeError, "canary_history_missing"):
            self.select_record()
        self.match.assert_not_called()

    def test_noncorporate_record_not_selected(self):
        self.row[1] = "Fixture winkel"
        with self.assertRaisesRegex(RuntimeError, "canary_no_eligible_record"):
            self.select_record()
        self.match.assert_not_called()

    def test_proof_url_mismatch_blocks(self):
        self.proof["url"] = "https://example.org/"
        with self.assertRaisesRegex(RuntimeError, "canary_proof_mismatch"):
            self.select_record()

    def test_existing_snapshot_gate_failure_stops_selection(self):
        self.snapshot.side_effect = RuntimeError("snapshot_invalid")
        with self.assertRaisesRegex(RuntimeError, "snapshot_invalid"):
            self.select_record()
        self.select.assert_not_called()


class CanaryOwnerTests(unittest.TestCase):
    def test_rejected_event_or_retry_never_opens_private_session(self):
        import sys
        import os
        from types import SimpleNamespace
        from unittest.mock import patch
        from specialist_canary import run_for_owner
        auth = Mock(side_effect=AssertionError("private session must not open"))
        validator = Mock(return_value="CHECK_SPECIALISTS")
        modules = {"leads_chat_command": SimpleNamespace(validate=validator),
                   "registry_readonly": SimpleNamespace(authorized_session=auth)}
        with patch.dict(sys.modules, modules):
            with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "issue_comment", "GITHUB_RUN_ATTEMPT": "2"}):
                with self.assertRaisesRegex(RuntimeError, "canary_owner_gate"):
                    run_for_owner({})
            validator.side_effect = ValueError("event_unauthorized")
            with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "issue_comment", "GITHUB_RUN_ATTEMPT": "1"}):
                with self.assertRaisesRegex(ValueError, "event_unauthorized"):
                    run_for_owner({})
        auth.assert_not_called()
