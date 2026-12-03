"""Offline only: neither search snippets nor map links prove profile presence."""
import unittest
from profile_evidence import profile_presence

GATES = dict(checked=True, source_authorized=True, identity_verified=True,
             suppression_checked=True, exact_match=True, page_checked=True)


class PresenceTests(unittest.TestCase):
    def test_real_exact_listing_is_found_without_claim_check(self):
        for platform in ("google", "chatgpt"):
            self.assertEqual(profile_presence(platform, "listed", **GATES), "FOUND")

    def test_search_hits_and_ai_mentions_are_never_presence(self):
        for platform in ("google", "chatgpt"):
            for hint in ("search_hint", "ai_mention", "error", "conflict"):
                self.assertEqual(profile_presence(platform, hint, **GATES), "UNKNOWN")

    def test_source_and_page_and_identity_match_are_required(self):
        for flag in ("source_authorized", "page_checked", "exact_match"):
            self.assertEqual(profile_presence("google", "listed",
                **dict(GATES, **{flag: False})), "UNKNOWN")

    def test_identity_and_suppression_precede_research(self):
        for flag in ("checked", "identity_verified", "suppression_checked"):
            self.assertEqual(profile_presence("google", "listed",
                **dict(GATES, **{flag: False})), "NOT_RUN")

    def test_negative_requires_successful_complete_authorized_search(self):
        flags = dict(GATES, exact_match=False, page_checked=False)
        self.assertEqual(profile_presence("chatgpt", "not_found", **flags), "UNKNOWN")
        self.assertEqual(profile_presence("chatgpt", "not_found",
            **flags, search_complete=True), "NOT_FOUND")
        self.assertEqual(profile_presence("chatgpt", "not_found",
            **dict(flags, source_authorized=False), search_complete=True), "UNKNOWN")
        self.assertEqual(profile_presence("chatgpt", "not_found",
            **dict(flags, exact_match=True), search_complete=True), "UNKNOWN")

    def test_invalid_platform_claim_observation_and_flag_types(self):
        with self.assertRaises(ValueError):
            profile_presence("other", "listed", **GATES)
        with self.assertRaises(ValueError):
            profile_presence("google", "explicit_claimed", **GATES)
        with self.assertRaises(ValueError):
            profile_presence("google", "listed", **dict(GATES, page_checked=1))
