"""No-network tests for the OpportunityAudits-to-commercial-fit adapter."""
import json
import unittest
from datetime import datetime, timezone
from commercial_fit import score_commercial_fit
from commercial_fit_evidence import AUDIT_HEADERS, build_commercial_fit_evidence

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
KEY, DIGEST, IDENTITY, SITE = "Approved:opaque-record", "a" * 64, "identity-hmac-opaque", "https://example.nl/"
LEAD = {"status": "verified_lead", "suppressed": False, "identity_key": IDENTITY}

def seo_details(*, blockers=None, title=True, description=True):
    return {"checked_url":"https://www.example.nl/", "http_status":200, "title_present":title,
            "meta_description_present":description, "html_truncated":False,
            "indexability_blockers":blockers or [], "technical_warnings":[],
            "review_actions":(["SEO_INDEXABILITY_REVIEW"] if blockers else []) + (["SEO_METADATA_REVIEW"] if not title or not description else []) or ["NO_TECHNICAL_NEED_PROVEN"]}

def ux_details(*, issues=None, warnings=None):
    return {"inspected":"homepage_only_mobile_and_desktop",
            "viewports":{"mobile":{"observed":True,"overflow":bool(issues and "mobile_horizontal_overflow_observed" in issues),"brokenImages":1 if issues and "broken_images_on_both_viewports" in issues else 0},"desktop":{"observed":True,"brokenImages":1 if issues and "broken_images_on_both_viewports" in issues else 0}},
            "confirmed_render_issues":issues or [],
            "potential_improvements_manual_review":warnings or []}

def row(run, checker, details, *, status="BEVESTIGD", digest=DIGEST, stamp="2026-12-16T12:00:00+00:00"):
    return [run, KEY, digest, checker, stamp, status, json.dumps(details, sort_keys=True, separators=(",", ":"))]

def audits(*rows):
    return [list(AUDIT_HEADERS), *rows]

def adapt(rows, **overrides):
    args = dict(record_key=KEY, source_sha256=DIGEST, identity_key=IDENTITY, source_url=SITE,
                identity_verified=True, suppression_checked=True, suppressed=False, now=NOW)
    args.update(overrides)
    return build_commercial_fit_evidence(rows, **args)

class CommercialFitEvidenceTests(unittest.TestCase):
    def test_seo_indexability_and_metadata_map_to_real_signals(self):
        result = adapt(audits(row("run-1","seo-technical-v1",seo_details(blockers=["noindex"])),
                              row("run-2","seo-technical-v1",seo_details(title=False))))
        self.assertEqual({v["signal_code"] for v in result},{"indexability_blocker","metadata_missing"})
        self.assertEqual(len({v["independence_key"] for v in result}),2)
        scored = score_commercial_fit(LEAD,result,now=NOW)
        seo = next(v for v in scored["services"] if v["service"]=="SEO")
        self.assertEqual(seo["fit_score"],50)
        self.assertEqual(seo["evidence_count"],2)

    def test_ux_only_maps_confirmed_observations_and_manual_warnings(self):
        result = adapt(audits(row("ux-1","design-ux-v1",ux_details(
            issues=["mobile_horizontal_overflow_observed","broken_images_on_both_viewports"],
            warnings=["no_visible_contact_cta_on_sampled_homepage"]))))
        self.assertEqual({v["signal_code"] for v in result},
                         {"mobile_layout_overflow","broken_images_observed"})
        self.assertEqual(len({v["independence_key"] for v in result}),1)


    def test_absence_of_cta_or_booking_link_is_not_a_scored_problem(self):
        result = adapt(audits(row("ux-warnings-only", "design-ux-v1", ux_details(
            warnings=["no_visible_contact_cta_on_sampled_homepage",
                      "no_visible_booking_link_on_sampled_homepage"]))))
        self.assertEqual(result, [])

    def test_ux_receipt_cannot_claim_issues_not_present_in_viewport_observations(self):
        details=ux_details(issues=["mobile_horizontal_overflow_observed"])
        details["viewports"]["mobile"]["overflow"]=False
        with self.assertRaisesRegex(ValueError,"ux_receipt_issue_mismatch"):
            adapt(audits(row("ux-claim","design-ux-v1",details)))

        details=ux_details(issues=["broken_images_on_both_viewports"])
        details["viewports"]["desktop"]["brokenImages"]=0
        with self.assertRaisesRegex(ValueError,"ux_receipt_issue_mismatch"):
            adapt(audits(row("ux-images","design-ux-v1",details)))

    def test_seo_receipt_requires_action_to_match_reported_problem(self):
        details=seo_details(blockers=["noindex"])
        details["review_actions"]=["NO_TECHNICAL_NEED_PROVEN"]
        with self.assertRaisesRegex(ValueError,"seo_receipt_action_mismatch"):
            adapt(audits(row("seo-action","seo-technical-v1",details)))

    def test_two_signal_codes_from_one_audit_are_not_independent(self):
        result = adapt(audits(row("ux-1","design-ux-v1",ux_details(
            issues=["mobile_horizontal_overflow_observed","broken_images_on_both_viewports"]))))
        self.assertEqual(score_commercial_fit(LEAD,result,now=NOW)["status"],"INSUFFICIENT_EVIDENCE")

    def test_two_independent_ux_runs_can_qualify_webdesign_without_repeat_inflation(self):
        result = adapt(audits(row("ux-1","design-ux-v1",ux_details(issues=["mobile_horizontal_overflow_observed"])),
                              row("ux-2","design-ux-v1",ux_details(issues=["broken_images_on_both_viewports"]))))
        scored = score_commercial_fit(LEAD,result,now=NOW)
        design = next(v for v in scored["services"] if v["service"]=="WEB_DESIGN")
        self.assertEqual(design["fit_score"],35)
        self.assertEqual(design["evidence_count"],2)

    def test_not_run_and_uncertain_rows_are_not_evidence(self):
        result = adapt(audits(row("seo-1","seo-technical-v1",seo_details(blockers=["noindex"]),status="NOT_RUN"),
                              row("ux-1","design-ux-v1",ux_details(issues=["mobile_horizontal_overflow_observed"]),status="NIET_VERIFIEERBAAR")))
        self.assertEqual(result,[])

    def test_identity_and_suppression_must_be_explicitly_verified(self):
        for flags in ({"identity_verified":False},{"suppression_checked":False},{"suppressed":True},{"suppressed":None}):
            with self.subTest(flags=flags):
                with self.assertRaisesRegex(ValueError,"commercial_identity_or_suppression_not_verified"):
                    adapt(audits(),**flags)

    def test_record_key_and_source_hash_are_bound(self):
        with self.assertRaisesRegex(ValueError,"commercial_source_binding_mismatch"):
            adapt(audits(row("run-1","seo-technical-v1",seo_details(),digest="b"*64)))
        other=row("run-1","seo-technical-v1",seo_details()); other[1]="Approved:other"
        self.assertEqual(adapt(audits(other)),[])

    def test_duplicate_checker_receipt_is_rejected(self):
        item=row("run-1","seo-technical-v1",seo_details())
        with self.assertRaisesRegex(ValueError,"commercial_audit_duplicate"):
            adapt(audits(item,item))

    def test_malformed_confirmed_payload_fails_closed(self):
        with self.assertRaisesRegex(ValueError,"seo_receipt_not_confirmed"):
            adapt(audits(row("run-1","seo-technical-v1",{"http_status":200})))

    def test_wrong_host_or_future_timestamp_fails_closed(self):
        wrong={**seo_details(),"checked_url":"https://attacker.example/"}
        with self.assertRaisesRegex(ValueError,"seo_receipt_not_confirmed"):
            adapt(audits(row("run-1","seo-technical-v1",wrong)))
        with self.assertRaisesRegex(ValueError,"commercial_audit_future"):
            adapt(audits(row("run-1","seo-technical-v1",seo_details(),stamp="2026-12-18T12:00:00+00:00")))

    def test_unsupported_checker_does_not_create_commercial_signal(self):
        self.assertEqual(adapt(audits(row("run-1","other-checker",{"arbitrary":True}))),[])


    def test_legacy_confirmed_seo_receipt_without_review_actions_is_supported(self):
        details = {
            "checked_url": "https://www.example.nl/",
            "http_status": 200,
            "html_truncated": False,
            "indexability_blockers": [],
            "title_present": False,
            "meta_description_present": False,
            "technical_warnings": ["title ontbreekt", "meta description ontbreekt"],
        }
        result = adapt(audits(row("legacy-seo", "seo-technical-v1", details)))
        self.assertEqual([item["signal_code"] for item in result], ["metadata_missing"])

    def test_legacy_seo_blocker_is_accepted_only_when_directly_observed(self):
        details = {
            "checked_url": "https://www.example.nl/",
            "http_status": 200,
            "html_truncated": False,
            "indexability_blockers": ["noindex"],
            "title_present": True,
            "meta_description_present": True,
            "technical_warnings": ["noindex"],
        }
        result = adapt(audits(row("legacy-seo-blocker", "seo-technical-v1", details)))
        self.assertEqual([item["signal_code"] for item in result], ["indexability_blocker"])

    def test_ux_retest_receipt_is_unwrapped_and_keeps_a_separate_independence_key(self):
        observations = ux_details(issues=["mobile_horizontal_overflow_observed"])
        envelope = {
            "source_run": "47232331910",
            "previous_aggregate_run": "47283025302",
            "source_snapshot": "c" * 64,
            "reason": "both_viewports_observed",
            "observations": observations,
        }
        result = adapt(audits(row("ux-retest-run", "design-ux-retest-47232331910-v1", envelope)))
        self.assertEqual([item["signal_code"] for item in result], ["mobile_layout_overflow"])
        self.assertEqual(result[0]["independence_key"], "ind_" + __import__("hashlib").sha256(
            json.dumps(("ux-retest-run", KEY, "design-ux-retest-47232331910-v1"),
                       ensure_ascii=True, separators=(",", ":")).encode()
        ).hexdigest())

    def test_ux_retest_receipt_with_wrong_source_snapshot_is_rejected(self):
        envelope = {
            "source_run": "47232331910",
            "previous_aggregate_run": "47283025302",
            "source_snapshot": "not-a-source-snapshot",
            "reason": "both_viewports_observed",
            "observations": ux_details(issues=["mobile_horizontal_overflow_observed"]),
        }
        with self.assertRaisesRegex(ValueError, "ux_retest_receipt_binding_invalid"):
            adapt(audits(row("ux-retest-invalid", "design-ux-retest-47232331910-v1", envelope)))

if __name__ == "__main__":
    unittest.main()
