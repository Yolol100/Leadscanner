"""No-side-effect tests for the commercial-fit human review gate."""
import unittest
from datetime import datetime, timezone

from commercial_fit_review import (
    build_human_review_packet,
    finalize_human_review,
    score_fingerprint,
)


NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
RESULT = {
    "status": "SCORED",
    "services": [{
        "service": "SEO",
        "fit_score": 50,
        "evidence_count": 2,
        "signal_codes": ["indexability_blocker", "metadata_missing"],
        "evidence_refs": ["ev-a", "ev-b"],
        "status": "POTENTIAL_FIT",
        "evidence_assessment": "MINIMUM_CRITERIA_MET",
    }],
}


class CommercialFitReviewTests(unittest.TestCase):
    def test_packet_always_starts_review_required(self):
        packet = build_human_review_packet(RESULT)
        self.assertEqual(packet["review_status"], "REVIEW_REQUIRED")
        self.assertIsNone(packet["decision"])
        self.assertEqual(packet["required_evidence_refs"], ["ev-a", "ev-b"])
        self.assertFalse(packet["outreach_authorized"])
        self.assertEqual(packet["crm_writes"], 0)
        self.assertEqual(packet["emails_sent"], 0)

    def test_exact_human_approval_is_recorded_without_outreach_permission(self):
        packet = build_human_review_packet(RESULT)
        result = finalize_human_review(
            packet,
            reviewer_id="internal-reviewer-opaque",
            decision="APPROVE_POTENTIAL_FIT",
            reviewed_evidence_refs=["ev-b", "ev-a"],
            score_fingerprint_value=packet["score_fingerprint"],
            reviewed_at="2026-12-17T11:00:00+00:00",
            now=NOW,
        )
        self.assertEqual(result["review_status"], "HUMAN_APPROVED_POTENTIAL_FIT")
        self.assertEqual(result["reviewed_evidence_refs"], ["ev-a", "ev-b"])
        self.assertFalse(result["outreach_authorized"])
        self.assertEqual(result["crm_writes"], 0)
        self.assertEqual(result["emails_sent"], 0)

    def test_explicit_rejection_is_recorded(self):
        packet = build_human_review_packet(RESULT)
        result = finalize_human_review(
            packet,
            reviewer_id="reviewer-1",
            decision="REJECT_POTENTIAL_FIT",
            reviewed_evidence_refs=["ev-a", "ev-b"],
            score_fingerprint_value=packet["score_fingerprint"],
            reviewed_at="2026-12-17T11:00:00Z",
            now=NOW,
        )
        self.assertEqual(result["review_status"], "HUMAN_REJECTED_POTENTIAL_FIT")

    def test_missing_reviewer_or_decision_blocks(self):
        packet = build_human_review_packet(RESULT)
        args = dict(
            decision="APPROVE_POTENTIAL_FIT",
            reviewed_evidence_refs=["ev-a", "ev-b"],
            score_fingerprint_value=packet["score_fingerprint"],
            reviewed_at="2026-12-17T11:00:00Z",
            now=NOW,
        )
        with self.assertRaisesRegex(ValueError, "reviewer_identity_required"):
            finalize_human_review(packet, reviewer_id="", **args)
        with self.assertRaisesRegex(ValueError, "human_decision_required"):
            finalize_human_review(packet, reviewer_id="reviewer-1", **{**args, "decision": None})

    def test_incomplete_evidence_review_blocks(self):
        packet = build_human_review_packet(RESULT)
        with self.assertRaisesRegex(ValueError, "review_evidence_incomplete"):
            finalize_human_review(
                packet,
                reviewer_id="reviewer-1",
                decision="APPROVE_POTENTIAL_FIT",
                reviewed_evidence_refs=["ev-a"],
                score_fingerprint_value=packet["score_fingerprint"],
                reviewed_at="2026-12-17T11:00:00Z",
                now=NOW,
            )

    def test_changed_score_fingerprint_blocks(self):
        packet = build_human_review_packet(RESULT)
        with self.assertRaisesRegex(ValueError, "review_score_changed"):
            finalize_human_review(
                packet,
                reviewer_id="reviewer-1",
                decision="APPROVE_POTENTIAL_FIT",
                reviewed_evidence_refs=["ev-a", "ev-b"],
                score_fingerprint_value="0" * 64,
                reviewed_at="2026-12-17T11:00:00Z",
                now=NOW,
            )

    def test_future_timestamp_and_invalid_packet_block(self):
        packet = build_human_review_packet(RESULT)
        args = dict(
            reviewer_id="reviewer-1",
            decision="APPROVE_POTENTIAL_FIT",
            reviewed_evidence_refs=["ev-a", "ev-b"],
            score_fingerprint_value=packet["score_fingerprint"],
            reviewed_at="2026-12-18T11:00:00Z",
            now=NOW,
        )
        with self.assertRaisesRegex(ValueError, "review_timestamp_future"):
            finalize_human_review(packet, **args)
        with self.assertRaisesRegex(ValueError, "review_packet_invalid"):
            finalize_human_review({}, **args)

    def test_tampered_packet_services_or_required_refs_block(self):
        packet = build_human_review_packet(RESULT)
        packet["services"][0]["fit_score"] = 99
        with self.assertRaisesRegex(ValueError, "review_packet_tampered"):
            finalize_human_review(
                packet,
                reviewer_id="reviewer-1",
                decision="APPROVE_POTENTIAL_FIT",
                reviewed_evidence_refs=["ev-a", "ev-b"],
                score_fingerprint_value=packet["score_fingerprint"],
                reviewed_at="2026-12-17T11:00:00Z",
                now=NOW,
            )

        packet = build_human_review_packet(RESULT)
        packet["required_evidence_refs"] = ["ev-a"]
        with self.assertRaisesRegex(ValueError, "review_packet_tampered"):
            finalize_human_review(
                packet,
                reviewer_id="reviewer-1",
                decision="APPROVE_POTENTIAL_FIT",
                reviewed_evidence_refs=["ev-a"],
                score_fingerprint_value=packet["score_fingerprint"],
                reviewed_at="2026-12-17T11:00:00Z",
                now=NOW,
            )

    def test_fingerprint_changes_when_score_or_evidence_changes(self):
        changed = {
            **RESULT,
            "services": [{**RESULT["services"][0], "fit_score": 65}],
        }
        self.assertNotEqual(score_fingerprint(RESULT), score_fingerprint(changed))


if __name__ == "__main__":
    unittest.main()
