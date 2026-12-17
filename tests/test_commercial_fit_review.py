"""No-side-effect tests for the evidence-bound human review packet."""
import unittest
from datetime import datetime, timezone

from commercial_fit_review import build_human_review_packet, finalize_human_review, score_fingerprint

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
RESULT = {
    "status": "SCORED",
    "services": [{
        "service": "SEO", "fit_score": 50, "evidence_count": 2,
        "signal_codes": ["indexability_blocker", "metadata_missing"],
        "evidence_refs": ["ev-a", "ev-b"], "status": "POTENTIAL_FIT",
        "evidence_assessment": "MINIMUM_CRITERIA_MET",
    }],
}
EVIDENCE = [
    {"evidence_ref":"ev-a","signal_code":"indexability_blocker","source_kind":"SEO_AUDIT",
     "source_url":"https://example.nl/audit/1","observed_at":"2026-12-16T12:00:00+00:00","independence_key":"run-a"},
    {"evidence_ref":"ev-b","signal_code":"metadata_missing","source_kind":"SEO_AUDIT",
     "source_url":"https://example.nl/audit/2","observed_at":"2026-12-16T12:00:00+00:00","independence_key":"run-b"},
]
BUSINESS = {"name":"Voorbeeldbedrijf","website_url":"https://example.nl/"}


def packet():
    return build_human_review_packet(RESULT,evidence_items=EVIDENCE,business=BUSINESS)


class CommercialFitReviewTests(unittest.TestCase):
    def test_packet_contains_company_and_exact_evidence_without_contact_fields(self):
        value=packet()
        self.assertEqual(value["review_status"],"REVIEW_REQUIRED")
        self.assertEqual(value["business"],BUSINESS)
        self.assertEqual(value["required_evidence_refs"],["ev-a","ev-b"])
        self.assertEqual(len(value["evidence_items"]),2)
        self.assertNotIn("email",value["business"])
        self.assertFalse(value["outreach_authorized"])
        self.assertEqual(value["crm_writes"],0)
        self.assertEqual(value["emails_sent"],0)

    def test_explicit_approval_or_rejection_is_recorded_without_outreach_permission(self):
        value=packet()
        approved=finalize_human_review(value,reviewer_id="internal-reviewer",
            decision="APPROVE_POTENTIAL_FIT",reviewed_evidence_refs=["ev-b","ev-a"],
            score_fingerprint_value=value["score_fingerprint"],
            reviewed_at="2026-12-17T11:00:00Z",now=NOW)
        self.assertEqual(approved["review_status"],"HUMAN_APPROVED_POTENTIAL_FIT")
        self.assertFalse(approved["outreach_authorized"])
        rejected=finalize_human_review(value,reviewer_id="internal-reviewer",
            decision="REJECT_POTENTIAL_FIT",reviewed_evidence_refs=["ev-a","ev-b"],
            score_fingerprint_value=value["score_fingerprint"],
            reviewed_at="2026-12-17T11:00:00Z",now=NOW)
        self.assertEqual(rejected["review_status"],"HUMAN_REJECTED_POTENTIAL_FIT")

    def test_missing_reviewer_decision_or_evidence_blocks(self):
        value=packet()
        common=dict(decision="APPROVE_POTENTIAL_FIT",reviewed_evidence_refs=["ev-a","ev-b"],
            score_fingerprint_value=value["score_fingerprint"],reviewed_at="2026-12-17T11:00:00Z",now=NOW)
        with self.assertRaisesRegex(ValueError,"reviewer_identity_required"):
            finalize_human_review(value,reviewer_id="",**common)
        with self.assertRaisesRegex(ValueError,"human_decision_required"):
            finalize_human_review(value,reviewer_id="reviewer",**{**common,"decision":None})
        with self.assertRaisesRegex(ValueError,"review_evidence_incomplete"):
            finalize_human_review(value,reviewer_id="reviewer",**{**common,"reviewed_evidence_refs":["ev-a"]})

    def test_packet_tampering_or_changed_score_blocks(self):
        value=packet()
        altered={**value,"business":{**value["business"],"name":"Ander bedrijf"}}
        with self.assertRaisesRegex(ValueError,"review_packet_tampered"):
            finalize_human_review(altered,reviewer_id="reviewer",decision="APPROVE_POTENTIAL_FIT",
                reviewed_evidence_refs=["ev-a","ev-b"],score_fingerprint_value=value["score_fingerprint"],
                reviewed_at="2026-12-17T11:00:00Z",now=NOW)
        with self.assertRaisesRegex(ValueError,"review_score_changed"):
            finalize_human_review(value,reviewer_id="reviewer",decision="APPROVE_POTENTIAL_FIT",
                reviewed_evidence_refs=["ev-a","ev-b"],score_fingerprint_value="0"*64,
                reviewed_at="2026-12-17T11:00:00Z",now=NOW)

    def test_bad_url_or_unbound_evidence_blocks(self):
        bad=[{**EVIDENCE[0],"source_url":"https://127.0.0.1/private"},EVIDENCE[1]]
        with self.assertRaisesRegex(ValueError,"review_evidence_url_invalid"):
            build_human_review_packet(RESULT,evidence_items=bad,business=BUSINESS)
        with self.assertRaisesRegex(ValueError,"review_evidence_binding_invalid"):
            build_human_review_packet(RESULT,evidence_items=EVIDENCE[:1],business=BUSINESS)

    def test_fingerprint_changes_when_score_evidence_or_business_changes(self):
        base=score_fingerprint(RESULT,evidence_items=EVIDENCE,business=BUSINESS)
        changed_score={**RESULT,"services":[{**RESULT["services"][0],"fit_score":65}]}
        changed_evidence=[{**EVIDENCE[0],"observed_at":"2026-12-15T12:00:00+00:00"},EVIDENCE[1]]
        changed_business={**BUSINESS,"name":"Ander bedrijf"}
        self.assertNotEqual(base,score_fingerprint(changed_score,evidence_items=EVIDENCE,business=BUSINESS))
        self.assertNotEqual(base,score_fingerprint(RESULT,evidence_items=changed_evidence,business=BUSINESS))
        self.assertNotEqual(base,score_fingerprint(RESULT,evidence_items=EVIDENCE,business=changed_business))


if __name__ == "__main__":
    unittest.main()
