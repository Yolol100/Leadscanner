import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from customer_acquisition.pipeline import (
    make_lead_id, prepare_pipeline_records, to_contact_lead, validate_opportunity_review,
)
from customer_acquisition.sheets_schema import PIPELINE_HEADERS
from customer_acquisition.state_machine import transition
from approved_handoff import COLS as APPROVED_COLUMNS
from lead_audit_handoff import EVIDENCE_COLUMNS, HISTORY_COLUMNS

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


class AcquisitionPipelineTests(unittest.TestCase):
    def test_lead_id_is_stable_and_normalizes_email_case(self):
        first = make_lead_id("Voorbeeld BV", "https://voorbeeld.nl/", "INFO@VOORBEELD.NL")
        second = make_lead_id("Voorbeeld BV", "https://voorbeeld.nl/", "info@voorbeeld.nl")
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("lead-"))

    def test_import_requires_exact_private_verified_readback_and_is_idempotent(self):
        run_id = "12345"
        company = "Voorbeeld Installatie"
        website = "https://voorbeeld.nl/"
        email = "info@voorbeeld.nl"
        source = "https://voorbeeld.nl/contact/"
        record_key = "Approved:" + __import__("hashlib").sha256(
            __import__("json").dumps([company, website, email], ensure_ascii=True, sort_keys=True).encode()
        ).hexdigest()[:24]
        approved = [list(APPROVED_COLUMNS), [run_id, company, website, email, source, "1",
                     "installatiebedrijven", "Goedendag,", "verified_website_and_email"]]
        history = [list(HISTORY_COLUMNS), [run_id, company, website, email, source,
                   "verified_lead", "", "2026-12-15T10:00:00+00:00"]]
        evidence = [list(EVIDENCE_COLUMNS), [record_key, "Approved", "2", "a" * 64,
                    company, website, email, "installatiebedrijven", source, "[]", "[]",
                    "2026-12-15T10:05:00+00:00", "verified_with_detail",
                    "official_email_and_local_activity_confirmed"]]
        with patch("customer_acquisition.pipeline.validate_approved_snapshot"), \
             patch("customer_acquisition.pipeline.require_current_approved_batch"), \
             patch("customer_acquisition.pipeline.verify_private_batch", return_value=1):
            rows = prepare_pipeline_records(
                approved_values=approved, history_values=history, evidence_values=evidence,
                run_id=run_id, goal=1, suppressions=[], suppression_snapshot_complete=True,
                now=NOW)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["pipeline_status"], "OPPORTUNITY_REVIEW_REQUIRED")
            self.assertEqual(rows[0]["contact_status"], "NOT_REVIEWED")
            self.assertEqual(rows[0]["service"], "NONE")
            self.assertEqual(rows[0]["verification_status"], "verified_website_and_email")
            self.assertEqual(len(prepare_pipeline_records(
                approved_values=approved, history_values=history, evidence_values=evidence,
                run_id=run_id, goal=1, suppressions=[], suppression_snapshot_complete=True,
                existing_records=rows, now=NOW)), 0)

    def test_incomplete_suppression_snapshot_blocks_import(self):
        with self.assertRaisesRegex(RuntimeError, "SUPPRESSION_SNAPSHOT_REQUIRED"):
            prepare_pipeline_records(approved_values=[], history_values=[], evidence_values=[],
                                     run_id="12345", goal=1, suppressions=[],
                                     suppression_snapshot_complete=False, now=NOW)

    def test_suppression_match_is_preserved_not_promoted(self):
        run_id = "12345"
        company = "Voorbeeld Installatie"
        website = "https://voorbeeld.nl/"
        email = "info@voorbeeld.nl"
        source = "https://voorbeeld.nl/contact/"
        record_key = "Approved:" + __import__("hashlib").sha256(
            __import__("json").dumps([company, website, email], ensure_ascii=True, sort_keys=True).encode()
        ).hexdigest()[:24]
        approved = [list(APPROVED_COLUMNS), [run_id, company, website, email, source, "1",
                     "installatiebedrijven", "Goedendag,", "verified_website_and_email"]]
        history = [list(HISTORY_COLUMNS), [run_id, company, website, email, source,
                   "verified_lead", "", "2026-12-15T10:00:00+00:00"]]
        evidence = [list(EVIDENCE_COLUMNS), [record_key, "Approved", "2", "a" * 64,
                    company, website, email, "installatiebedrijven", source, "[]", "[]",
                    "2026-12-15T10:05:00+00:00", "verified_with_detail",
                    "official_email_and_local_activity_confirmed"]]
        with patch("customer_acquisition.pipeline.validate_approved_snapshot"), \
             patch("customer_acquisition.pipeline.require_current_approved_batch"), \
             patch("customer_acquisition.pipeline.verify_private_batch", return_value=1), \
             patch("customer_acquisition.pipeline.match_candidate", return_value={"status": "opt_out"}):
            rows = prepare_pipeline_records(
                approved_values=approved, history_values=history, evidence_values=evidence,
                run_id=run_id, goal=1, suppressions=[{"identity": {}}],
                suppression_snapshot_complete=True, now=NOW)
        self.assertEqual(rows[0]["pipeline_status"], "SUPPRESSED")
        self.assertEqual(rows[0]["contact_status"], "SUPPRESSED")

    def test_contact_mapper_carries_current_stage_and_suppression_state(self):
        record = {
            "lead_id": "lead-001", "verification_status": "verified_website_and_email",
            "company": "Voorbeeld Installatie", "website": "https://voorbeeld.nl/",
            "general_email": "info@voorbeeld.nl", "source_url": "https://voorbeeld.nl/contact/",
            "permission_id": "perm-001", "pipeline_status": "CONTACT_ELIGIBLE",
            "contact_status": "CONTACT_ELIGIBLE", "response_status": "NONE",
        }
        mapped = to_contact_lead(record)
        self.assertEqual(mapped["status"], "verified_website_and_email")
        self.assertEqual(mapped["email"], "info@voorbeeld.nl")
        self.assertEqual(mapped["permission_id"], "perm-001")
        self.assertEqual(mapped["pipeline_status"], "CONTACT_ELIGIBLE")
        self.assertEqual(mapped["suppression_status"], "")
        record["pipeline_status"] = "DRAFT_CREATED"
        self.assertEqual(to_contact_lead(record)["suppression_status"], "DO_NOT_CONTACT")

    def test_opportunity_requires_manual_confirmation_and_same_site_evidence(self):
        lead = {"lead_id": "lead-001", "website": "https://voorbeeld.nl/"}
        review = {
            "opportunity_id": "opp-001", "review_status": "CONFIRMED",
            "reviewed_by": "owner", "reviewed_at": "2026-12-15T11:00:00+00:00",
            "observed_at": "2026-12-15T10:00:00+00:00", "service": "WEBSITE",
            "finding_summary": "Mobiele navigatie loopt buiten het scherm.",
            "exact_excerpt": "Bekijk onze diensten", "source_url": "https://voorbeeld.nl/contact/",
            "evidence_sha256": "a" * 64,
        }
        result = validate_opportunity_review(lead, review, now=NOW)
        self.assertEqual(result["review_status"], "CONFIRMED")
        review["source_url"] = "https://other.example/contact/"
        with self.assertRaises(RuntimeError):
            validate_opportunity_review(lead, review, now=NOW)

    def test_pipeline_state_machine_requires_proof_for_each_handoff(self):
        with self.assertRaises(ValueError):
            transition("OPPORTUNITY_REVIEW_REQUIRED", "CONTACT_RIGHTS_APPROVED", {})
        status = transition("OPPORTUNITY_REVIEW_REQUIRED", "OPPORTUNITY_CONFIRMED",
                            {"review_status": "CONFIRMED", "opportunity_id": "opp-1"})
        self.assertEqual(status, "OPPORTUNITY_CONFIRMED")
        status = transition(status, "CONTACT_RIGHTS_APPROVED",
                            {"decision": "CONTACT_ELIGIBLE", "permission_id": "perm-1"})
        self.assertEqual(status, "CONTACT_ELIGIBLE")
        status = transition(status, "DRAFT_PREPARED", {"draft_id": "draft-1"})
        self.assertEqual(status, "DRAFT_READY")
        status = transition(status, "GMAIL_DRAFT_CREATED", {"gmail_draft_id": "gmail-draft-1"})
        self.assertEqual(status, "DRAFT_CREATED")
        with self.assertRaises(ValueError):
            transition(status, "MANUALLY_SENT", {"gmail_message_id": "msg-1"})
        status = transition(status, "MANUALLY_SENT", {
            "gmail_message_id": "msg-1", "sent_at": "2026-12-15T11:00:00+00:00",
            "reviewed_by": "owner", "manual_confirmation": True, "contact_eligible": True,
        })
        self.assertEqual(status, "SENT")

    def test_optout_is_terminal(self):
        self.assertEqual(transition("DRAFT_CREATED", "OPTED_OUT"), "OPTED_OUT")
        with self.assertRaises(ValueError):
            transition("OPTED_OUT", "DRAFT_PREPARED", {"draft_id": "draft-2"})


if __name__ == "__main__":
    unittest.main()
