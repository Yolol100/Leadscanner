"""Offline only: neither search snippets nor map links prove profile presence."""
import unittest
from profile_evidence import classify_profile

GATES = dict(checked=True, source_authorized=True, identity_verified=True,
             suppression_checked=True, exact_match=True, page_checked=True)


class PresenceTests(unittest.TestCase):
    def test_real_exact_listing_is_found_without_claim_check(self):
        for platform in ("google", "chatgpt"):
            self.assertEqual(classify_profile(platform, "listed", **GATES), "FOUND")

    def test_search_hits_and_ai_mentions_are_never_presence(self):
        for platform in ("google", "chatgpt"):
            for hint in ("search_hint", "ai_mention", "error", "conflict"):
                self.assertEqual(classify_profile(platform, hint, **GATES), "UNKNOWN")

    def test_source_and_page_and_identity_match_are_required(self):
        for flag in ("source_authorized", "page_checked", "exact_match"):
            self.assertEqual(classify_profile("google", "listed",
                **dict(GATES, **{flag: False})), "UNKNOWN")

    def test_identity_and_suppression_precede_research(self):
        for flag in ("checked", "identity_verified", "suppression_checked"):
            self.assertEqual(classify_profile("google", "listed",
                **dict(GATES, **{flag: False})), "NOT_RUN")

    def test_negative_requires_successful_complete_authorized_search(self):
        flags = dict(GATES, exact_match=False, page_checked=False)
        self.assertEqual(classify_profile("chatgpt", "not_found", **flags), "UNKNOWN")
        self.assertEqual(classify_profile("chatgpt", "not_found",
            **flags, search_complete=True), "NOT_FOUND")
        self.assertEqual(classify_profile("chatgpt", "not_found",
            **dict(flags, source_authorized=False), search_complete=True), "UNKNOWN")
        self.assertEqual(classify_profile("chatgpt", "not_found",
            **dict(flags, exact_match=True), search_complete=True), "UNKNOWN")

    def test_invalid_platform_claim_observation_and_flag_types(self):
        with self.assertRaises(ValueError):
            classify_profile("other", "listed", **GATES)
        with self.assertRaises(ValueError):
            classify_profile("google", "explicit_claimed", **GATES)
        with self.assertRaises(ValueError):
            classify_profile("google", "listed", **dict(GATES, page_checked=1))

    def test_exhaustive_gate_combinations(self):
        from itertools import product
        from profile_evidence import PROFILE_STATUSES
        total = 0
        for platform in ("google", "chatgpt"):
            for observation in ("listed", "not_found", "search_hint", "ai_mention", "error", "conflict"):
                for values in product((False, True), repeat=7):
                    flags = dict(zip(("checked", "source_authorized", "identity_verified",
                                      "suppression_checked", "exact_match", "page_checked",
                                      "search_complete"), values))
                    result = classify_profile(platform, observation, **flags)
                    self.assertIn(result, PROFILE_STATUSES)
                    if not (flags["checked"] and flags["identity_verified"] and flags["suppression_checked"]):
                        expected = "NOT_RUN"
                    elif not flags["source_authorized"]:
                        expected = "UNKNOWN"
                    elif observation == "listed" and flags["exact_match"] and flags["page_checked"]:
                        expected = "FOUND"
                    elif observation == "not_found" and flags["search_complete"] and not flags["exact_match"]:
                        expected = "NOT_FOUND"
                    else:
                        expected = "UNKNOWN"
                    self.assertEqual(result, expected)
                    total += 1
        self.assertEqual(total, 1536)
        print("PRESENCE_GATE_MATRIX=PASS cases=1536")

    def test_nonstring_inputs_fail_closed(self):
        for platform, observation in (([], "listed"), ("google", {}), (None, "listed")):
            with self.assertRaises(ValueError):
                classify_profile(platform, observation, **GATES)
