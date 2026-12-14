import unittest
from datetime import datetime, timezone

from customer_acquisition.outreach_drafts import build_gmail_draft, gmail_connector_payload

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def lead(**changes):
    row = {
        "lead_id": "lead-001", "status": "verified_website_and_email",
        "company": "Voorbeeld Installatie", "website": "https://voorbeeld.nl/",
        "email": "info@voorbeeld.nl", "email_source_url": "https://voorbeeld.nl/contact/",
    }
    row.update(changes)
    return row


def permission(**changes):
    row = {
        "permission_id": "perm-001", "lead_id": "lead-001",
        "channel": "EMAIL", "route": "EXPLICIT_CONSENT",
        "purpose": "DIRECT_MARKETING_WEBACTUEEL", "proof_id": "consent-001",
        "proof_url": "https://voorbeeld.nl/consent-proof",
        "proof_excerpt": "De ontvanger heeft Webactueel toestemming gegeven voor e-mailmarketing.",
        "consent_status": "GRANTED", "consent_at": "2026-12-01T10:00:00+00:00",
        "consent_scope": ["EMAIL", "DIRECT_MARKETING"], "consent_sender": "Webactueel",
        "recipient_type": "LEGAL_ENTITY", "personal_data": True, "processing_basis": "CONSENT",
        "privacy_notice_status": "PROVIDED", "privacy_notice_url": "https://webactueel.nl/privacy",
        "objection_status": "NONE", "reviewed_by": "owner",
        "reviewed_at": "2026-12-15T11:00:00+00:00", "decision": "CONTACT_ELIGIBLE",
    }
    row.update(changes)
    return row


def opportunity(**changes):
    row = {
        "opportunity_id": "opp-001", "lead_id": "lead-001",
        "review_status": "CONFIRMED", "reviewed_by": "owner",
        "reviewed_at": "2026-12-15T11:10:00+00:00", "service": "WEBSITE",
        "finding_summary": "De mobiele navigatie loopt buiten de schermbreedte.",
        "exact_excerpt": "Bekijk onze diensten en neem contact op",
        "source_url": "https://voorbeeld.nl/diensten/",
        "evidence_sha256": "a" * 64,
    }
    row.update(changes)
    return row


class OutreachDraftTests(unittest.TestCase):
    def sender(self, **changes):
        row = {"name": "Andrew", "email": "andrew@webactueel.nl",
               "verified_alias": True, "is_primary": True}
        row.update(changes)
        return row

    def test_draft_is_grounded_and_contains_optout(self):
        draft = build_gmail_draft(lead(), opportunity(), permission(), self.sender(), now=NOW)
        self.assertEqual(draft["status"], "READY_FOR_REVIEW")
        self.assertFalse(draft["sent"])
        self.assertTrue(draft["manual_send_required"])
        self.assertIn("afmelden", draft["body"])
        self.assertIn("https://voorbeeld.nl/diensten/", draft["body"])
        self.assertLessEqual(len(draft["body"].split()), 120)
        self.assertEqual(len(draft["body_sha256"]), 64)

    def test_no_draft_for_public_address_without_permission(self):
        p = permission(consent_status="NOT_GRANTED", consent_scope=[])
        with self.assertRaises(PermissionError):
            build_gmail_draft(lead(), opportunity(), p, self.sender(), now=NOW)

    def test_no_draft_without_confirmed_opportunity(self):
        with self.assertRaises(PermissionError):
            build_gmail_draft(lead(), opportunity(review_status="PENDING"), permission(), self.sender(), now=NOW)

    def test_no_draft_from_unverified_sender_alias(self):
        with self.assertRaises(PermissionError):
            build_gmail_draft(lead(), opportunity(), permission(), self.sender(verified_alias=False), now=NOW)

    def test_no_draft_from_non_primary_alias(self):
        with self.assertRaises(PermissionError):
            build_gmail_draft(lead(), opportunity(), permission(), self.sender(is_primary=False), now=NOW)

    def test_no_draft_from_cross_domain_or_unhashed_evidence(self):
        with self.assertRaises(ValueError):
            build_gmail_draft(lead(), opportunity(source_url="https://other.example/page"), permission(), self.sender(), now=NOW)
        with self.assertRaises(ValueError):
            build_gmail_draft(lead(), opportunity(evidence_sha256="invalid"), permission(), self.sender(), now=NOW)

    def test_no_placeholders_and_gmail_payload_is_create_draft_only(self):
        draft = build_gmail_draft(lead(), opportunity(), permission(), self.sender(), now=NOW)
        payload = gmail_connector_payload(draft)
        self.assertEqual(set(payload), {"to", "subject", "body", "content_type"})
        self.assertEqual(payload["content_type"], "text/plain")
        self.assertNotIn("send", payload)
        self.assertNotIn("[", draft["body"])
        self.assertNotIn("{", draft["body"])

    def test_opportunity_for_another_lead_is_rejected(self):
        with self.assertRaises(ValueError):
            build_gmail_draft(lead(), opportunity(lead_id="lead-002"), permission(), self.sender(), now=NOW)


if __name__ == "__main__":
    unittest.main()
