"""Synthetic end-to-end tests for offline commercial-fit evaluation."""
import json
import unittest
from datetime import datetime, timezone

from commercial_fit_evidence import AUDIT_HEADERS
from commercial_fit_pipeline import evaluate_commercial_fit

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

if __name__=="__main__":
    unittest.main()
