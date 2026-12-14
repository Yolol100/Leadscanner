import unittest
from datetime import datetime, timezone

from customer_acquisition.contact_policy import evaluate_contact_rights

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def lead(**changes):
    row = {
        "lead_id": "lead-001",
        "status": "verified_website_and_email",
        "company": "Voorbeeld Installatie",
        "website": "https://voorbeeld.nl/",
        "email": "info@voorbeeld.nl",
        "email_source_url": "https://voorbeeld.nl/contact/",
    }
    row.update(changes)
    return row


def permission(**changes):
    row = {
        "permission_id": "perm-001",
        "lead_id": "lead-001",
        "channel": "EMAIL",
        "route": "EXPLICIT_CONSENT",
        "purpose": "DIRECT_MARKETING_WEBACTUEEL",
        "proof_id": "consent-001",
        "proof_url": "https://voorbeeld.nl/consent-proof",
        "proof_excerpt": "De ontvanger heeft Webactueel toestemming gegeven voor e-mailmarketing.",
        "consent_status": "GRANTED",
        "consent_at": "2026-12-01T10:00:00+00:00",
        "consent_scope": ["EMAIL", "DIRECT_MARKETING"],
        "consent_sender": "Webactueel",
        "recipient_type": "LEGAL_ENTITY",
        "personal_data": True,
        "processing_basis": "CONSENT",
        "privacy_notice_status": "PROVIDED",
        "privacy_notice_url": "https://webactueel.nl/privacy",
        "objection_status": "NONE",
        "reviewed_by": "owner",
        "reviewed_at": "2026-12-15T11:00:00+00:00",
        "decision": "CONTACT_ELIGIBLE",
    }
    row.update(changes)
    return row


class ContactPolicyTests(unittest.TestCase):
    def test_explicit_consent_with_privacy_evidence_passes(self):
        result = evaluate_contact_rights(lead(), permission(), now=NOW)
        self.assertTrue(result["eligible"])
        self.assertEqual(result["route"], "EXPLICIT_CONSENT")

    def test_public_info_address_without_consent_is_not_permission(self):
        p = permission(consent_status="NOT_GRANTED", consent_at="", consent_scope=[])
        result = evaluate_contact_rights(lead(), p, now=NOW)
        self.assertFalse(result["eligible"])
        self.assertEqual(result["reason"], "EXPLICIT_MARKETING_CONSENT_NOT_PROVEN")

    def test_generic_public_address_does_not_pass_designated_address_route(self):
        p = permission(route="DESIGNATED_BUSINESS_ADDRESS", consent_status="NOT_APPLICABLE",
                       recipient_type="LEGAL_ENTITY", legal_review_status="NOT_REVIEWED")
        result = evaluate_contact_rights(lead(), p, now=NOW)
        self.assertFalse(result["eligible"])
        self.assertEqual(result["reason"], "DESIGNATED_BUSINESS_ADDRESS_NOT_LEGALLY_VERIFIED")

    def test_designated_business_address_requires_legal_entity_and_legal_review(self):
        p = permission(route="DESIGNATED_BUSINESS_ADDRESS", consent_status="NOT_APPLICABLE",
                       recipient_type="LEGAL_ENTITY", legal_review_status="PASS",
                       designation_status="VERIFIED", personal_data=False,
                       processing_basis="NOT_PERSONAL_DATA")
        self.assertTrue(evaluate_contact_rights(lead(), p, now=NOW)["eligible"])
        p["recipient_type"] = "SOLE_PROPRIETOR"
        self.assertFalse(evaluate_contact_rights(lead(), p, now=NOW)["eligible"])

    def test_existing_customer_exception_requires_similar_service_and_optout_at_collection(self):
        p = permission(route="EXISTING_CUSTOMER_SIMILAR_SERVICE", consent_status="NOT_APPLICABLE",
                       customer_since="2026-01-01T00:00:00+00:00",
                       similar_service_verified=True, opt_out_offered_at_collection=True,
                       customer_scope="OWN_SIMILAR_SERVICE", processing_basis="LEGITIMATE_INTEREST",
                       lia_ref="lia-001", lia_status="PASS")
        self.assertTrue(evaluate_contact_rights(lead(), p, now=NOW)["eligible"])
        p["similar_service_verified"] = False
        self.assertFalse(evaluate_contact_rights(lead(), p, now=NOW)["eligible"])

    def test_optout_bounce_and_objection_always_block(self):
        for changes in ({"suppression_status": "OPT_OUT"}, {"bounced": True}, {"complaint": True}):
            with self.subTest(changes=changes):
                self.assertFalse(evaluate_contact_rights(lead(**changes), permission(), now=NOW)["eligible"])
        self.assertFalse(evaluate_contact_rights(lead(), permission(objection_status="OBJECTED"), now=NOW)["eligible"])

    def test_personal_data_needs_notice_and_valid_processing_basis(self):
        p = permission(privacy_notice_status="NOT_PROVIDED")
        self.assertFalse(evaluate_contact_rights(lead(), p, now=NOW)["eligible"])
        p = permission(processing_basis="LEGITIMATE_INTEREST", lia_status="NOT_REVIEWED")
        self.assertFalse(evaluate_contact_rights(lead(), p, now=NOW)["eligible"])
        p["lia_status"] = "PASS"
        p["lia_ref"] = "lia-001"
        self.assertTrue(evaluate_contact_rights(lead(), p, now=NOW)["eligible"])

    def test_privacy_notice_exception_requires_its_own_reference(self):
        p = permission(privacy_notice_status="EXCEPTION_APPROVED")
        self.assertFalse(evaluate_contact_rights(lead(), p, now=NOW)["eligible"])
        p["privacy_exception_ref"] = "exception-001"
        self.assertTrue(evaluate_contact_rights(lead(), p, now=NOW)["eligible"])

    def test_permission_expiry_and_future_consent_block(self):
        p = permission(valid_until="2026-12-14T00:00:00+00:00")
        self.assertFalse(evaluate_contact_rights(lead(), p, now=NOW)["eligible"])
        p = permission(consent_at="2026-12-16T00:00:00+00:00")
        self.assertFalse(evaluate_contact_rights(lead(), p, now=NOW)["eligible"])

    def test_only_verified_general_inbox_and_same_site_proof_are_accepted(self):
        self.assertFalse(evaluate_contact_rights(lead(email="owner@voorbeeld.nl"), permission(), now=NOW)["eligible"])
        self.assertFalse(evaluate_contact_rights(lead(email_source_url="https://directory.example/contact"), permission(), now=NOW)["eligible"])

    def test_permission_for_different_lead_is_rejected(self):
        self.assertFalse(evaluate_contact_rights(lead(), permission(lead_id="lead-002"), now=NOW)["eligible"])

    def test_already_drafted_or_sent_pipeline_state_blocks_another_first_contact(self):
        for status in ("DRAFT_READY", "DRAFT_CREATED", "SENT", "REPLIED", "OPTED_OUT", "BOUNCED"):
            with self.subTest(status=status):
                row = lead(pipeline_status=status)
                self.assertFalse(evaluate_contact_rights(row, permission(), now=NOW)["eligible"])

    def test_draft_requires_contact_eligible_pipeline_state_when_present(self):
        row = lead(pipeline_status="OPPORTUNITY_CONFIRMED", contact_status="NOT_REVIEWED")
        self.assertFalse(evaluate_contact_rights(row, permission(), now=NOW)["eligible"])


if __name__ == "__main__":
    unittest.main()
