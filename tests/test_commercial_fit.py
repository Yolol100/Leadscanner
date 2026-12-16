"""No-network tests for evidence-bound commercial fit scoring."""
from datetime import datetime, timedelta, timezone
import unittest

from commercial_fit import score_commercial_fit


NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
LEAD = {"status": "verified_lead", "suppressed": False, "identity_key": "lead-hmac-001"}


def evidence(code, ref, *, source="SEO_AUDIT", days=1, identity="lead-hmac-001", verified=True, url="https://example.nl/audit"):
    return {
        "signal_code": code,
        "evidence_ref": ref,
        "identity_key": identity,
        "verified": verified,
        "source_kind": source,
        "source_url": url,
        "observed_at": (NOW - timedelta(days=days)).isoformat(),
    }


class CommercialFitTests(unittest.TestCase):
    def test_unverified_or_suppressed_lead_is_blocked(self):
        self.assertEqual(score_commercial_fit({**LEAD, "status": "candidate"}, [], now=NOW)["status"], "BLOCKED")
        self.assertEqual(score_commercial_fit({**LEAD, "suppressed": True}, [], now=NOW)["reason"], "suppressed_or_unknown")
        self.assertEqual(score_commercial_fit({**LEAD, "suppressed": None}, [], now=NOW)["status"], "BLOCKED")

    def test_no_evidence_does_not_infer_fit_from_industry_or_email(self):
        result = score_commercial_fit({**LEAD, "industry": "installatie", "email": "info@example.nl"}, [], now=NOW)
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["services"], [])

    def test_two_current_verified_signals_create_transparent_fit(self):
        result = score_commercial_fit(
            LEAD,
            [evidence("indexability_blocker", "seo-1"), evidence("structured_data_missing", "seo-2")],
            now=NOW,
        )
        self.assertEqual(result["status"], "SCORED")
        seo = next(item for item in result["services"] if item["service"] == "SEO")
        self.assertEqual(seo["fit_score"], 55)
        self.assertEqual(seo["status"], "POTENTIAL_FIT")
        self.assertEqual(result["outreach_authorized"], False)
        self.assertEqual(result["emails_sent"], 0)

    def test_one_signal_is_not_enough(self):
        result = score_commercial_fit(LEAD, [evidence("indexability_blocker", "seo-1")], now=NOW)
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")

    def test_stale_or_future_evidence_is_rejected(self):
        result = score_commercial_fit(
            LEAD,
            [evidence("indexability_blocker", "old", days=91),
             evidence("structured_data_missing", "future", days=-1)],
            now=NOW,
        )
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["rejected_evidence"]["stale_or_future"], 2)

    def test_identity_mismatch_and_unverified_sources_are_rejected(self):
        result = score_commercial_fit(
            LEAD,
            [evidence("indexability_blocker", "wrong", identity="other-lead"),
             evidence("structured_data_missing", "unverified", verified=False)],
            now=NOW,
        )
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["rejected_evidence"]["identity_mismatch"], 1)
        self.assertEqual(result["rejected_evidence"]["not_verified"], 1)

    def test_disallowed_sources_and_insecure_urls_are_rejected(self):
        result = score_commercial_fit(
            LEAD,
            [evidence("indexability_blocker", "directory", source="DIRECTORY"),
             evidence("structured_data_missing", "http", url="http://example.nl/audit")],
            now=NOW,
        )
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["rejected_evidence"]["source_not_allowed"], 1)
        self.assertEqual(result["rejected_evidence"]["source_url_invalid"], 1)

    def test_duplicate_refs_do_not_increase_score(self):
        item = evidence("indexability_blocker", "same")
        result = score_commercial_fit(LEAD, [item, item], now=NOW)
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["rejected_evidence"]["missing_or_duplicate_ref"], 1)

    def test_no_outreach_or_crm_side_effects_are_present(self):
        result = score_commercial_fit(LEAD, [evidence("indexability_blocker", "a"), evidence("structured_data_missing", "b")], now=NOW)
        self.assertEqual(result["crm_writes"], 0)
        self.assertEqual(result["emails_sent"], 0)
        self.assertFalse(result["outreach_authorized"])


if __name__ == "__main__":
    unittest.main()
