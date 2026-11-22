"""No-network regression for CHECK/SYNTHETIC/LIVE evidence boundaries."""
import json
import unittest
import subprocess
import sys
import tempfile
from pathlib import Path
from validate_release_receipt import ReceiptError, check_receipt, parse_receipt, STEPS, ZERO_CHECKS


def fixture(mode="LIVE"):
    return {
        "workflow_id": "lead-e2e:1234567", "run_id": "1234567", "mode": mode,
        "source_sha256": "a" * 64, "source_sha256_after": "a" * 64,
        "repository_sha": "b" * 40, "repository_sha_after": "b" * 40,
        "release_revision": "2026-11-23.3-synthetic-e2e-skill-cleanup",
        "source_set_version": "2026-11-23.2-live-drive-policy-synced",
        "project_source_set_version": "2026-11-23.1-gated-prospecting-methods-manual-only",
        "requested_goal": 100, "verified_count": 100,
        "step_results": {k: "PASS" for k in STEPS},
        "readback_verified": True,
        "safety_checks": {**{k: 0 for k in ZERO_CHECKS}, "suppression_checked": True},
        "rollback_reference": "git-revert:b" + "b" * 39,
        "evidence_refs": {k: "opaque:1234567:" + k for k in STEPS},
    }


class OfflineReceiptContract(unittest.TestCase):
    def test_cli_cannot_return_release_green_before_independent_qa(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipt = Path(tmp) / "only-privately-created-fixture.json"
            receipt.write_text(json.dumps(fixture()), encoding="utf-8")
            script = Path(__file__).resolve().parents[1] / "scripts" / "validate_release_receipt.py"
            result = subprocess.run([sys.executable, str(script), str(receipt)],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 3)
            self.assertIn('"release_status": "REVIEW_REQUIRED"', result.stdout)
            self.assertNotIn("PASS", result.stdout)

    def test_live_candidate_only_requires_independent_qa(self):
        result = check_receipt(fixture())
        self.assertTrue(result["candidate_for_independent_live_qa"])
        self.assertEqual(result["release_status"], "REVIEW_REQUIRED")
        self.assertNotIn("PASS", result.values())

    def test_check_cannot_be_live_even_if_github_succeeded(self):
        check = fixture("CHECK")
        check.update(requested_goal=0, verified_count=0, readback_verified=False,
                     step_results={**{k:"NOT_RUN" for k in STEPS}, "execute":"PASS"},
                     evidence_refs={"execute":"github-run:1234567"})
        result = check_receipt(check)
        self.assertIn("live_execution_not_run", result["remaining_gates"])
        for k in ("technical_seo", "ux_booking"):
            self.assertIn("step_not_pass_" + k, result["remaining_gates"])

    def test_check_claiming_live_results_is_rejected(self):
        with self.assertRaisesRegex(ReceiptError, "check_not_production"):
            check_receipt(fixture("CHECK"))

    def test_synthetic_readback_cannot_be_live(self):
        with self.assertRaisesRegex(ReceiptError, "mock_readback_not_live"):
            check_receipt(fixture("SYNTHETIC"))

    def test_synthetic_readback_false_remains_blocked(self):
        x = fixture("SYNTHETIC")
        x["readback_verified"] = False
        self.assertFalse(check_receipt(x)["candidate_for_independent_live_qa"])

    def test_incomplete_batch_cannot_be_released(self):
        x = fixture()
        x["verified_count"] = 99
        self.assertIn("verified_goal_not_complete", check_receipt(x)["remaining_gates"])

    def test_no_website_hints_can_be_no_change_but_not_blocked(self):
        x = fixture()
        x["step_results"]["no_website_hints"] = "NO_CHANGE"
        x["evidence_refs"].pop("no_website_hints")
        self.assertTrue(check_receipt(x)["candidate_for_independent_live_qa"])
        x["step_results"]["no_website_hints"] = "BLOCKED"
        self.assertFalse(check_receipt(x)["candidate_for_independent_live_qa"])

    def test_missing_seo_ux_readback_qa_evidence_fail_closed(self):
        for step in ("technical_seo", "ux_booking", "private_readback", "independent_qa"):
            with self.subTest(step=step):
                x = fixture()
                x["evidence_refs"].pop(step)
                self.assertIn("evidence_missing_" + step, check_receipt(x)["remaining_gates"])

    def test_timeout_retry_changed_source_or_code_blocks(self):
        for field in ("source_sha256_after", "repository_sha_after"):
            x = fixture()
            x[field] = "c" * (64 if field.startswith("source") else 40)
            self.assertFalse(check_receipt(x)["candidate_for_independent_live_qa"])

    def test_unauthorized_actions_and_duplicate_leads_rejected(self):
        for key in ZERO_CHECKS:
            with self.subTest(key=key):
                x = fixture()
                x["safety_checks"][key] = 1
                with self.assertRaisesRegex(ReceiptError, "safety_invariant_failed"):
                    check_receipt(x)

    def test_boolean_count_and_status_typo_fail_closed(self):
        for key in ("requested_goal", "verified_count"):
            x = fixture()
            x[key] = True
            with self.assertRaisesRegex(ReceiptError, "lead_counts_invalid"):
                check_receipt(x)
        x = fixture()
        x["step_results"]["execute"] = "SUCCESS"
        with self.assertRaisesRegex(ReceiptError, "step_status_invalid"):
            check_receipt(x)

    def test_unexpected_pii_field_is_forbidden(self):
        x = fixture()
        x["customer_email"] = "person@example.org"
        with self.assertRaisesRegex(ReceiptError, "receipt_fields_invalid"):
            check_receipt(x)

    def test_duplicate_json_keys_are_rejected(self):
        with self.assertRaisesRegex(ReceiptError, "duplicate_json_key"):
            parse_receipt('{"mode":"LIVE","mode":"CHECK"}')

    def test_malformed_mode_is_rejected_without_crash(self):
        x = fixture()
        x["mode"] = ["LIVE"]
        with self.assertRaisesRegex(ReceiptError, "mode_invalid"):
            check_receipt(x)

    def test_rollback_missing_blocks(self):
        x = fixture()
        x["rollback_reference"] = ""
        with self.assertRaisesRegex(ReceiptError, "version_or_rollback_invalid"):
            check_receipt(x)

    def test_wrong_goal_disables_full_ux_acceptance(self):
        x = fixture()
        x["requested_goal"] = 10
        x["verified_count"] = 10
        self.assertIn("verified_goal_not_complete", check_receipt(x)["remaining_gates"])

    def test_incomplete_historical_suppression_fails(self):
        x = fixture()
        x["safety_checks"]["suppression_checked"] = False
        self.assertIn("suppression_not_verified", check_receipt(x)["remaining_gates"])


if __name__ == "__main__":
    unittest.main()