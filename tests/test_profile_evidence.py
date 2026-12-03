"""Synthetic cases only; no business records or external I/O."""
import unittest
from profile_evidence import classify_profile, opportunity_signals


class ProfileEvidenceTests(unittest.TestCase):
    def test_status_cases(self):
        cases = [
            ("google", "listed", {}, "NOT_RUN"),
            ("google", "listed", {"source_authorized": False}, "UNKNOWN"),
            ("google", "listed", {"exact_match": False}, "UNKNOWN"),
            ("google", "listed", {}, "FOUND"),
            ("chatgpt", "listed", {}, "FOUND"),
            ("chatgpt", "listed", {"checked": False}, "NOT_RUN"),
            ("chatgpt", "ai_mention", {}, "UNKNOWN"),
            ("chatgpt", "listed", {"exact_match": False}, "UNKNOWN"),
            ("chatgpt", "listed", {"source_authorized": False}, "UNKNOWN"),
            ("google", "error", {}, "UNKNOWN"),
            ("chatgpt", "conflict", {}, "UNKNOWN"),
            ("google", "not_found", {"exact_match": False}, "UNKNOWN"),
            ("google", "not_found", {"exact_match": False, "search_complete": True}, "NOT_FOUND"),
            ("chatgpt", "not_found", {"exact_match": False, "search_complete": True}, "NOT_FOUND"),
            ("google", "not_found", {"search_complete": True}, "UNKNOWN"),
        ]
        for platform, observation, overrides, expected in cases:
            flags = dict(checked=True, source_authorized=True, exact_match=True,
                         identity_verified=True, suppression_checked=True, page_checked=True)
            if expected == "NOT_RUN":
                flags["checked"] = False
            flags.update(overrides)
            with self.subTest(platform=platform, observation=observation, flags=flags):
                self.assertEqual(classify_profile(platform, observation, **flags), expected)

    def test_invalid_inputs(self):
        for platform, observation, flags in (
            ("other", "listed", {}), ("google", "guessed", {}),
            ("google", "listed", {"checked": "true"}),
            ("chatgpt", "listed", {"exact_match": 1}),
            ("google", "listed", {"source_authorized": None}),
        ):
            with self.subTest(platform=platform, observation=observation, flags=flags):
                with self.assertRaises(ValueError):
                    classify_profile(platform, observation, **flags)


    def test_combined_signals_require_both_platforms_to_be_eligible(self):
        kwargs = dict(google="NOT_FOUND", chatgpt="NOT_FOUND",
                      google_eligibility="POTENTIALLY_ELIGIBLE",
                      chatgpt_eligibility="POTENTIALLY_ELIGIBLE",
                      identity_verified=True, suppression_checked=True)
        self.assertEqual(opportunity_signals(**kwargs), (
            "GOOGLE_SETUP_REVIEW", "CHATGPT_SETUP_REVIEW",
            "BOTH_PROFILES_NOT_FOUND_REVIEW"))
        for eligibility in ("UNKNOWN", "INELIGIBLE"):
            self.assertEqual(opportunity_signals(**dict(
                kwargs, chatgpt_eligibility=eligibility)), ("GOOGLE_SETUP_REVIEW",))

    def test_unknown_unchecked_and_no_ad_results_are_not_opportunities(self):
        self.assertEqual(opportunity_signals(identity_verified=True,
            suppression_checked=True, google="UNKNOWN", chatgpt="NOT_RUN",
            google_eligibility="POTENTIALLY_ELIGIBLE",
            chatgpt_eligibility="POTENTIALLY_ELIGIBLE",
            ads="NOT_FOUND", website="UNKNOWN", landing="DEFECT_CONFIRMED"), ())

    def test_website_and_ads_signals_distinguish_absence_from_search_gap(self):
        flags = dict(identity_verified=True, suppression_checked=True)
        self.assertEqual(opportunity_signals(**flags, website="NOT_FOUND",
            ads="OBSERVED"), ("WEBSITE_NOT_FOUND_REVIEW",
                              "ADS_WITHOUT_CONFIRMED_WEBSITE_REVIEW"))
        self.assertEqual(opportunity_signals(**flags, website="CONFIRMED_ABSENT",
            ads="NOT_FOUND"), ("WEBSITE_ABSENCE_CONFIRMED",))
        self.assertEqual(opportunity_signals(**flags, website="FOUND",
            ads="OBSERVED", landing="DEFECT_CONFIRMED"), ("ADS_LANDING_PAGE_REVIEW",))

    def test_presence_does_not_imply_setup_and_data_issues_remain_separate(self):
        self.assertEqual(opportunity_signals(identity_verified=True,
            suppression_checked=True, google="FOUND", chatgpt="FOUND",
            google_eligibility="POTENTIALLY_ELIGIBLE",
            chatgpt_eligibility="POTENTIALLY_ELIGIBLE", chatgpt_data_issue=True),
            ("CHATGPT_DATA_CORRECTION_REVIEW",))

    def test_ownership_observations_and_statuses_are_not_accepted(self):
        flags = dict(checked=True, source_authorized=True, exact_match=True,
                         identity_verified=True, suppression_checked=True, page_checked=True)
        for platform in ("google", "chatgpt"):
            for observation in ("claim_available", "explicit_unclaimed",
                                "explicit_claimed", "blue_badge", "no_badge"):
                with self.subTest(platform=platform, observation=observation):
                    with self.assertRaises(ValueError):
                        classify_profile(platform, observation, **flags)
            for status in ("CLAIM_AVAILABLE", "UNCLAIMED", "CLAIMED",
                           "FOUND_CLAIM_UNKNOWN"):
                with self.subTest(platform=platform, status=status):
                    with self.assertRaises(ValueError):
                        opportunity_signals(**{platform: status})

    def test_data_issues_without_found_profile_are_not_opportunities(self):
        for status in ("NOT_RUN", "UNKNOWN", "NOT_FOUND"):
            with self.subTest(status=status):
                signals = opportunity_signals(identity_verified=True,
                    suppression_checked=True, google=status, chatgpt=status,
                    google_data_issue=True, chatgpt_data_issue=True)
                self.assertEqual(signals, ())

    def test_missing_identity_or_suppression_fails_closed(self):
        for flags in ({}, {"identity_verified": True}, {"suppression_checked": True}):
            self.assertEqual(opportunity_signals(**flags, website="CONFIRMED_ABSENT",
                ads="OBSERVED", google="NOT_FOUND",
                google_eligibility="POTENTIALLY_ELIGIBLE"), ())

    def test_invalid_combined_evidence_is_rejected(self):
        for kwargs in ({"ads": "ACTIVE"}, {"website": "MISSING"},
                       {"google_data_issue": 1}, {"chatgpt_eligibility": []},
                       {"identity_verified": "true"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                opportunity_signals(**kwargs)


if __name__ == "__main__":
    unittest.main()
