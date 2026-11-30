"""Synthetic cases only; no business records or external I/O."""
import unittest
from profile_evidence import classify_profile


class ProfileEvidenceTests(unittest.TestCase):
    def test_status_cases(self):
        cases = [
            ("google", "listed", {}, "NOT_RUN"),
            ("google", "claim_available", {"checked": True}, "UNKNOWN"),
            ("google", "claim_available", {"exact_match": False}, "UNKNOWN"),
            ("google", "claim_available", {}, "CLAIM_AVAILABLE"),
            ("google", "explicit_unclaimed", {}, "UNCLAIMED"),
            ("google", "explicit_claimed", {}, "CLAIMED"),
            ("google", "listed", {}, "FOUND_CLAIM_UNKNOWN"),
            ("google", "blue_badge", {}, "FOUND_CLAIM_UNKNOWN"),
            ("chatgpt", "blue_badge", {}, "CLAIMED"),
            ("chatgpt", "explicit_claimed", {}, "CLAIMED"),
            ("chatgpt", "explicit_unclaimed", {}, "UNCLAIMED"),
            ("chatgpt", "no_badge", {}, "FOUND_CLAIM_UNKNOWN"),
            ("chatgpt", "ai_mention", {}, "UNKNOWN"),
            ("chatgpt", "claim_available", {"exact_match": False}, "UNKNOWN"),
            ("chatgpt", "listed", {"source_authorized": False}, "UNKNOWN"),
            ("google", "error", {}, "UNKNOWN"),
            ("chatgpt", "conflict", {}, "UNKNOWN"),
            ("google", "not_found", {"exact_match": False}, "UNKNOWN"),
            ("google", "not_found", {"exact_match": False, "search_complete": True}, "NOT_FOUND"),
            ("chatgpt", "not_found", {"exact_match": False, "search_complete": True}, "NOT_FOUND"),
            ("google", "not_found", {"search_complete": True}, "UNKNOWN"),
        ]
        for platform, observation, overrides, expected in cases:
            flags = dict(checked=True, source_authorized=True, exact_match=True)
            if expected == "NOT_RUN":
                flags["checked"] = False
            if expected == "UNKNOWN" and observation == "claim_available" and overrides == {"checked": True}:
                flags["source_authorized"] = False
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


if __name__ == "__main__":
    unittest.main()
