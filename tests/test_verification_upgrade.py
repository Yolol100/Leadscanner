"""No-network regression fixtures for stronger discovery verification."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from dns import exception, resolver
from mail_domain_route import classify_mail_route
from verify_official_lead import identity_words_match, official_postcode_matches_hint


class VerificationUpgradeTests(unittest.TestCase):
    def test_shared_name_token_is_not_enough(self):
        self.assertFalse(identity_words_match("Fictief Noord Service", "Fictief Zuid Service"))
        self.assertTrue(identity_words_match("Fictief Noord Service", "Welkom bij Fictief Noord Service"))
        self.assertFalse(identity_words_match("Kapsalon Fictief 2", "Kapsalon Fictief 1"))

    def test_postcode_conflict_and_absent_hint(self):
        pages = [("https://fixture.invalid/", "Vestiging: 1234 AB")]
        self.assertTrue(official_postcode_matches_hint({"postcode_hint": "1234ab"}, pages))
        self.assertFalse(official_postcode_matches_hint({"postcode_hint": "9876 ZZ"}, pages))
        self.assertTrue(official_postcode_matches_hint({}, pages))

    def test_explicit_and_null_mx(self):
        for exchange, expected in (("mx.fixture.invalid.", "mx_advertised"),
                                   (".", "no_mail_route")):
            def resolve(*args, **kwargs):
                self.assertEqual(args[1], "MX")
                self.assertFalse(kwargs["search"])
                return [SimpleNamespace(exchange=exchange)]
            self.assertEqual(classify_mail_route("fixture.invalid", resolve), expected)

    def test_missing_mx_with_implicit_route(self):
        def resolve(domain, kind, **kwargs):
            if kind == "MX":
                raise resolver.NoAnswer
            return ["192.0.2.1"]
        self.assertEqual(classify_mail_route("fixture.invalid", resolve), "implicit_mx")

    def test_no_mail_route_or_unknown(self):
        for error, expected in ((resolver.NXDOMAIN, "no_mail_route"),
                                (exception.Timeout, "unknown"),
                                (resolver.NoAnswer, "no_mail_route")):
            def resolve(*args, **kwargs):
                raise error
            self.assertEqual(classify_mail_route("fixture.invalid", resolve), expected)

    def test_one_pass_rejects_dns_and_location_conflicts(self):
        import verified_fill
        candidate = {"company": "Fictief Service", "website": "https://fixture.invalid/",
                     "email": "info@fixture.invalid", "branche_meervoud": "kappers",
                     "_captured_pages": [("https://fixture.invalid/", "1234 AB")]}
        with patch.object(verified_fill, "verify_official_site", return_value=candidate), \
             patch("fast_website_evidence.inspect_verified", return_value={"status": "verified_activity_only"}):
            reasons = []
            self.assertIsNone(verified_fill._verify_with_one_pass_evidence(
                {"postcode_hint": "9876 ZZ"}, diagnostic=reasons.append))
            self.assertEqual(reasons, ["official_postcode_mismatch"])
            reasons.clear()
            self.assertIsNone(verified_fill._verify_with_one_pass_evidence(
                {}, diagnostic=reasons.append, mail_domain_check=lambda _: "no_mail_route"))
            self.assertEqual(reasons, ["mail_domain_no_route"])
            self.assertIsNotNone(verified_fill._verify_with_one_pass_evidence(
                {}, mail_domain_check=lambda _: "mx_advertised"))


if __name__ == "__main__":
    unittest.main()
