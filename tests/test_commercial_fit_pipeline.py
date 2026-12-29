"""Synthetic end-to-end tests for offline commercial-fit evaluation."""
import json
import unittest
from datetime import datetime, timezone

from commercial_fit_evidence import AUDIT_HEADERS
from commercial_fit_pipeline import evaluate_commercial_fit, summarize_review_cohort

NOW=datetime(2026,12,17,12,0,tzinfo=timezone.utc)
LEAD={"status":"verified_lead","suppressed":False,"identity_key":"opaque-identity","company_name":"Voorbeeldbedrijf"}
KEY,DIGEST,SITE="Approved:opaque","a"*64,"https://example.nl/"

def audit(run_id,*,blocker=True):
    details={"checked_url":"https://www.example.nl/","http_status":200,"title_present":True,
        "meta_description_present":True,"html_truncated":False,
        "indexability_blockers":["noindex"] if blocker else [],"technical_warnings":[],
        "review_actions":["SEO_INDEXABILITY_REVIEW"] if blocker else ["NO_TECHNICAL_NEED_PROVEN"]}
    return [run_id,KEY,DIGEST,"seo-technical-v1","2026-12-16T12:00:00+00:00","BEVESTIGD",
            json.dumps(details,separators=(",",":"))]

def run(lead=LEAD,audits=None,**kwargs):
    args=dict(record_key=KEY,source_sha256=DIGEST,source_url=SITE,
        identity_verified=True,suppression_checked=True,now=NOW)
    args.update(kwargs)
    return evaluate_commercial_fit(lead,audits or [list(AUDIT_HEADERS),audit("seo-run-1"),audit("seo-run-2")],**args)

class CommercialFitPipelineTests(unittest.TestCase):
    def test_verified_lead_flows_to_complete_review_packet(self):
        result=run()
        packet=result["review_packet"]
        self.assertEqual(result["status"],"SCORED")
        self.assertEqual(packet["review_status"],"REVIEW_REQUIRED")
        self.assertEqual(packet["business"]["name"],"Voorbeeldbedrijf")
        self.assertEqual(len(packet["required_evidence_refs"]),2)
        self.assertEqual(len(packet["evidence_items"]),2)
        self.assertFalse(result["outreach_authorized"])
        self.assertFalse(result["production_integration"])
        self.assertEqual(result["crm_writes"],0)
        self.assertEqual(result["emails_sent"],0)
        self.assertNotIn("identity_key",result)

    def test_suppressed_or_unverified_lead_is_blocked_before_scoring(self):
        self.assertEqual(run({**LEAD,"suppressed":True})["status"],"BLOCKED")
        self.assertEqual(run({**LEAD,"status":"candidate"})["status"],"BLOCKED")
        self.assertEqual(run(identity_verified=False)["status"],"BLOCKED")
        self.assertEqual(run(suppression_checked=False)["status"],"BLOCKED")

    def test_business_name_missing_blocks_review_packet(self):
        result=run({key:value for key,value in LEAD.items() if key!="company_name"})
        self.assertEqual(result["status"],"BLOCKED")
        self.assertEqual(result["reason"],"business_name_missing")

    def test_insufficient_evidence_has_no_review_packet(self):
        result=run(audits=[list(AUDIT_HEADERS),audit("only-one-run")])
        self.assertEqual(result["status"],"INSUFFICIENT_EVIDENCE")
        self.assertIsNone(result["review_packet"])

    def test_no_findings_does_not_create_commercial_fit(self):
        result=run(audits=[list(AUDIT_HEADERS),audit("run-1",blocker=False),audit("run-2",blocker=False)])
        self.assertEqual(result["status"],"INSUFFICIENT_EVIDENCE")
        self.assertIsNone(result["review_packet"])



class ReviewCohortTests(unittest.TestCase):
    def summarize(self, **overrides):
        args = dict(period_start="2026-12-01", period_end="2026-12-28",
                    counts={"verified_intake": 20, "potential_fit": 8,
                            "conversations": 4, "proposals": 3, "paying_clients": 2},
                    effort_minutes=90, cost_eur_cents=0)
        args.update(overrides)
        return summarize_review_cohort(**args)

    def test_complete_cohort_calculation_is_review_only_and_json_serializable(self):
        result = self.summarize()
        self.assertEqual(result["measurement_basis"], "caller_supplied_review_only")
        self.assertEqual(result["conversion_percent"]["verified_intake_to_potential_fit"],
                         {"numerator": 8, "denominator": 20, "value": "40.00"})
        self.assertEqual(result["conversion_percent"]["proposals_to_paying_clients"],
                         {"numerator": 2, "denominator": 3, "value": "66.67"})
        self.assertEqual(result["effort_and_cost"]["verified_intake"]["minutes_per_result"],
                         {"numerator": 90, "denominator": 20, "value": "4.50"})
        self.assertEqual(result["effort_and_cost"]["paying_clients"]["eur_cents_per_result"],
                         {"numerator": 0, "denominator": 2, "value": "0.00"})
        self.assertFalse(result["production_integration"])
        self.assertFalse(result["outreach_authorized"])
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_unknown_and_observed_zero_are_distinct(self):
        result = self.summarize(counts={"verified_intake": 20, "potential_fit": 8,
                                        "conversations": None, "proposals": 0,
                                        "paying_clients": 0},
                                effort_minutes=None, cost_eur_cents=None)
        self.assertIsNone(result["counts"]["conversations"])
        self.assertEqual(result["counts"]["proposals"], 0)
        self.assertIsNone(result["conversion_percent"]["potential_fit_to_conversations"])
        self.assertIsNone(result["conversion_percent"]["conversations_to_proposals"])
        self.assertIsNone(result["conversion_percent"]["proposals_to_paying_clients"])
        self.assertIsNone(result["effort_and_cost"]["verified_intake"]["minutes_per_result"])
        self.assertIsNone(result["effort_and_cost"]["paying_clients"]["eur_cents_per_result"])
        zero = self.summarize(counts={"verified_intake": 20, "potential_fit": 0,
                                     "conversations": 0, "proposals": 0, "paying_clients": 0})
        self.assertEqual(zero["conversion_percent"]["verified_intake_to_potential_fit"]["value"],
                         "0.00")

    def test_all_unknown_is_not_assumed_to_be_zero(self):
        counts = dict.fromkeys(("verified_intake", "potential_fit", "conversations",
                                "proposals", "paying_clients"))
        result = self.summarize(counts=counts, effort_minutes=None, cost_eur_cents=None)
        self.assertEqual(result["counts"], counts)
        self.assertTrue(all(value is None for value in result["conversion_percent"].values()))

    def test_invalid_counts_and_order_are_rejected(self):
        valid = {"verified_intake": 20, "potential_fit": 8, "conversations": 4,
                 "proposals": 3, "paying_clients": 2}
        for counts, reason in (
                ({**valid, "potential_fit": True}, "cohort_counts_invalid"),
                ({**valid, "proposals": -1}, "cohort_counts_invalid"),
                ({**valid, "potential_fit": 8.0}, "cohort_counts_invalid"),
                ({**valid, "unrecognized": 1}, "cohort_counts_invalid"),
                ({"verified_intake": 20}, "cohort_counts_invalid"),
                ({**valid, "conversations": None, "proposals": 9}, "cohort_counts_not_monotonic")):
            with self.subTest(counts=counts), self.assertRaisesRegex(ValueError, reason):
                self.summarize(counts=counts)

    def test_invalid_period_effort_and_cost_are_rejected(self):
        for override, reason in (
                ({"period_start": "20261201"}, "cohort_period_invalid"),
                ({"period_end": "2026-11-30"}, "cohort_period_invalid"),
                ({"period_start": None}, "cohort_period_invalid"),
                ({"effort_minutes": True}, "cohort_effort_or_cost_invalid"),
                ({"cost_eur_cents": -1}, "cohort_effort_or_cost_invalid"),
                ({"cost_eur_cents": "0"}, "cohort_effort_or_cost_invalid")):
            with self.subTest(override=override), self.assertRaisesRegex(ValueError, reason):
                self.summarize(**override)

if __name__=="__main__":
    unittest.main()
