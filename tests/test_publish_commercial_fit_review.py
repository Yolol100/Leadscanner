"""Tests for staging-only signed review packet publishing."""
import json
import unittest

from commercial_fit_review import build_human_review_packet
from publish_commercial_fit_review import build_signed_request, publish_staging_packet

RESULT={"status":"SCORED","services":[{
    "service":"SEO","fit_score":50,"evidence_count":2,
    "signal_codes":["indexability_blocker","metadata_missing"],
    "evidence_refs":["ev-a","ev-b"],"status":"POTENTIAL_FIT",
    "evidence_assessment":"MINIMUM_CRITERIA_MET",
}]}
EVIDENCE=[
 {"evidence_ref":"ev-a","signal_code":"indexability_blocker","source_kind":"SEO_AUDIT","source_url":"https://example.nl/a","observed_at":"2026-12-16T12:00:00+00:00","independence_key":"run-a"},
 {"evidence_ref":"ev-b","signal_code":"metadata_missing","source_kind":"SEO_AUDIT","source_url":"https://example.nl/b","observed_at":"2026-12-16T12:00:00+00:00","independence_key":"run-b"},
]
BUSINESS={"name":"Voorbeeldbedrijf","website_url":"https://example.nl/"}
PACKET=build_human_review_packet(RESULT,evidence_items=EVIDENCE,business=BUSINESS)
SECRET="unit-test-only-secret-with-at-least-thirty-two-bytes"


class Response:
    status=202
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def geturl(self): return "https://webactueel-commercial-review-staging.andrew-baeten.workers.dev/api/review-packets"
    def read(self,size): return json.dumps({"accepted":True,"review_status":"REVIEW_REQUIRED"}).encode()


class CommercialFitPublisherTests(unittest.TestCase):
    def test_signed_body_and_headers_are_deterministic(self):
        body,headers=build_signed_request(PACKET,secret=SECRET,request_id="request-id-123456",timestamp=1797508800)
        self.assertEqual(json.loads(body)["request_id"],"request-id-123456")
        self.assertEqual(headers["x-webactueel-review-timestamp"],"1797508800")
        self.assertEqual(len(headers["x-webactueel-review-signature"]),43)
        self.assertEqual(headers["content-type"],"application/json")

    def test_rejects_missing_secret_invalid_request_and_modified_packet(self):
        with self.assertRaisesRegex(ValueError,"review_ingest_secret_invalid"):
            build_signed_request(PACKET,secret="short",request_id="request-id-123456",timestamp=1797508800)
        with self.assertRaisesRegex(ValueError,"review_request_id_invalid"):
            build_signed_request(PACKET,secret=SECRET,request_id="short",timestamp=1797508800)
        altered={**PACKET,"business":{**PACKET["business"],"name":"Ander bedrijf"}}
        with self.assertRaisesRegex(ValueError,"review_packet_fingerprint_invalid"):
            build_signed_request(altered,secret=SECRET,request_id="request-id-123456",timestamp=1797508800)

    def test_publisher_targets_fixed_staging_endpoint_and_handles_success(self):
        seen={}
        def fake_opener(request,timeout):
            seen["url"]=request.full_url;seen["method"]=request.method
            seen["timeout"]=timeout;seen["body"]=json.loads(request.data)
            return Response()
        result=publish_staging_packet(PACKET,secret=SECRET,request_id="request-id-123456",
            timestamp=1797508800,opener=fake_opener)
        self.assertEqual(seen["url"],"https://webactueel-commercial-review-staging.andrew-baeten.workers.dev/api/review-packets")
        self.assertEqual(seen["method"],"POST")
        self.assertEqual(seen["timeout"],10)
        self.assertEqual(result["status"],"REVIEW_REQUIRED")


if __name__=="__main__":
    unittest.main()
