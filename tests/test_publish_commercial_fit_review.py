"""Tests for staging-only GitHub OIDC packet publishing."""
import json
import unittest

from commercial_fit_review import build_human_review_packet
from publish_commercial_fit_review import build_request, fetch_github_oidc_token, publish_staging_packet, OIDC_AUDIENCE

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
TOKEN="eyJhbGciOiJSUzI1NiJ9."+"A"*100+"."+"B"*100


class Response:
    status=202
    def __init__(self,data=None,url=None,status=202): self.data=data or {"accepted":True,"review_status":"REVIEW_REQUIRED"};self.url=url;self.status=status
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def geturl(self): return self.url or "https://webactueel-commercial-review-staging.andrew-baeten.workers.dev/api/review-packets"
    def read(self,size): return json.dumps(self.data).encode()


class CommercialFitPublisherTests(unittest.TestCase):
    def test_request_is_bound_to_one_github_run_and_oidc_bearer(self):
        body,request_id,headers=build_request(PACKET,oidc_token=TOKEN,run_id="1234567890",run_attempt="2")
        self.assertEqual(json.loads(body)["request_id"],"gha-1234567890-2")
        self.assertEqual(request_id,"gha-1234567890-2")
        self.assertEqual(headers["authorization"],"Bearer "+TOKEN)
        self.assertEqual(headers["content-type"],"application/json")

    def test_rejects_invalid_oidc_token_run_identity_and_modified_packet(self):
        for kwargs in [
            {"oidc_token":"short","run_id":"1234567890","run_attempt":"1"},
            {"oidc_token":TOKEN,"run_id":"123","run_attempt":"1"},
            {"oidc_token":TOKEN,"run_id":"1234567890","run_attempt":"x"},
        ]:
            with self.assertRaises(ValueError): build_request(PACKET,**kwargs)
        altered={**PACKET,"business":{**PACKET["business"],"name":"Ander bedrijf"}}
        with self.assertRaisesRegex(ValueError,"review_packet_fingerprint_invalid"):
            build_request(altered,oidc_token=TOKEN,run_id="1234567890",run_attempt="1")

    def test_fetches_short_lived_oidc_token_for_fixed_audience(self):
        seen={}
        def fake_opener(request,timeout):
            seen["url"]=request.full_url;seen["authorization"]=request.get_header("Authorization");seen["timeout"]=timeout
            return Response({"value":TOKEN},url=request.full_url,status=200)
        token=fetch_github_oidc_token(
            request_url="https://pipelines.actions.githubusercontent.com/example?api-version=2.0",
            request_token="runner-request-token",opener=fake_opener)
        self.assertEqual(token,TOKEN)
        self.assertIn("audience="+OIDC_AUDIENCE,seen["url"])
        self.assertEqual(seen["authorization"],"Bearer runner-request-token")
        self.assertEqual(seen["timeout"],10)

    def test_publisher_targets_fixed_staging_endpoint_and_handles_success(self):
        seen={}
        def fake_opener(request,timeout):
            seen["url"]=request.full_url;seen["method"]=request.method;seen["timeout"]=timeout
            seen["body"]=json.loads(request.data);seen["authorization"]=request.get_header("Authorization")
            return Response()
        result=publish_staging_packet(PACKET,oidc_token=TOKEN,run_id="1234567890",run_attempt="1",opener=fake_opener)
        self.assertEqual(seen["url"],"https://webactueel-commercial-review-staging.andrew-baeten.workers.dev/api/review-packets")
        self.assertEqual(seen["method"],"POST");self.assertEqual(seen["timeout"],10)
        self.assertEqual(seen["authorization"],"Bearer "+TOKEN)
        self.assertEqual(result["status"],"REVIEW_REQUIRED")


if __name__=="__main__": unittest.main()
