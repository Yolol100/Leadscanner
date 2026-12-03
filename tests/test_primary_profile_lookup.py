"""No-network primary receipt matching. All business data is fictitious."""
import copy
import unittest
from datetime import datetime, timezone, timedelta
from profile_evidence import verify_primary_lookup

NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
EXPECTED = {"name":"Example Fixture B.V.", "locality":"Delft",
            "address":"Teststraat 1 A", "postcode":"1234 AB", "country":"NL",
            "website":"https://example.invalid/"}
GATES = {"identity_verified":True, "suppression_checked":True,
         "source_authorized":True, "now":NOW}

def listing(**kwargs):
    return {**EXPECTED, "page_checked":True, "reference":"primary-evidence-1", **kwargs}

def receipt(platform="google", rows=None, **kwargs):
    return {"platform":platform, "source_kind":"primary", "reference":"lookup-evidence-1",
            "checked_at":NOW.isoformat(), "search_complete":True,
            "listings":[listing()] if rows is None else rows, **kwargs}

class PrimaryLookupTests(unittest.TestCase):
    def verify(self, evidence, expected=EXPECTED, platform="google", **flags):
        return verify_primary_lookup(platform, expected, evidence, **dict(GATES, **flags))

    def test_exact_branch_for_both_platforms(self):
        for platform in ("google", "chatgpt"):
            self.assertEqual(self.verify(receipt(platform), platform=platform),
                             ("FOUND", "exact_branch_match"))

    def test_case_whitespace_postcode_and_www_alias(self):
        row = listing(name="EXAMPLE  Fixture B.V.", address="TESTSTRAAT 1 A",
                      postcode="1234ab", website="https://www.example.invalid/branch")
        self.assertEqual(self.verify(receipt(rows=[row]))[0], "FOUND")

    def test_missing_website_is_not_a_requirement_for_profile_presence(self):
        expected = {**EXPECTED, "website":None}
        self.assertEqual(self.verify(receipt(rows=[listing(website=None)]), expected)[0], "FOUND")
        self.assertEqual(self.verify(receipt(rows=[listing()]), expected)[0], "FOUND")

    def test_no_identity_or_suppression_or_observation(self):
        for flag in ("identity_verified", "suppression_checked"):
            self.assertEqual(self.verify(receipt(), **{flag:False})[0], "NOT_RUN")
        self.assertEqual(self.verify(None)[0], "NOT_RUN")
        self.assertEqual(self.verify(receipt(), expected={**EXPECTED,"address":""})[0], "NOT_RUN")

    def test_source_rights_and_primary_kind(self):
        self.assertEqual(self.verify(receipt(), source_authorized=False),
                         ("UNKNOWN", "source_not_authorized"))
        for kind in ("search_index", "maps_link", "ai_mention", "error", "claim_prompt"):
            self.assertEqual(self.verify(receipt(source_kind=kind)),
                             ("UNKNOWN", "not_primary_evidence"))

    def test_name_alone_or_shared_site_never_matches_wrong_branch(self):
        for row in (listing(address="Teststraat 2"), listing(postcode="1235 AB"),
                    listing(locality="Utrecht"), listing(name="Other Fixture"),
                    listing(country="BE")):
            self.assertNotEqual(self.verify(receipt(rows=[row]))[0], "FOUND")
        self.assertEqual(self.verify(receipt(rows=[listing(address="Teststraat 2")]))[0],
                         "UNKNOWN")

    def test_domain_conflicts_and_spoofing(self):
        for url in ("https://example.invalid.attacker.invalid/", "https://user@example.invalid/",
                    "https://example.invalid:8080/", "https://127.0.0.1/",
                    "https://shop.example.invalid/"):
            self.assertEqual(self.verify(receipt(rows=[listing(website=url)]))[0], "UNKNOWN")

    def test_page_inspection_reference_and_complete_identity_required(self):
        for row in (listing(page_checked=False), listing(page_checked=1),
                    listing(reference=""), listing(postcode=""), listing(address="Teststraat")):
            self.assertEqual(self.verify(receipt(rows=[row]))[0], "UNKNOWN")

    def test_duplicate_and_multiple_exact_records_are_not_confirmed(self):
        self.assertEqual(self.verify(receipt(rows=[listing(), listing()]))[0], "UNKNOWN")
        self.assertEqual(self.verify(receipt(rows=[listing(), listing(reference="second")]))[0],
                         "UNKNOWN")

    def test_only_bounded_authorized_primary_search_supports_not_found(self):
        self.assertEqual(self.verify(receipt(rows=[])), ("NOT_FOUND", "bounded_no_match"))
        self.assertEqual(self.verify(receipt(rows=[], search_complete=False)),
                         ("UNKNOWN", "search_incomplete"))
        self.assertEqual(self.verify(receipt(rows=[], source_kind="search_index"))[0], "UNKNOWN")
        self.assertEqual(self.verify(receipt(rows=[], source_authorized=False))[0], "NOT_FOUND")
        # The trusted source authorization flag, not arbitrary receipt data, is decisive.
        self.assertEqual(self.verify(receipt(rows=[], source_authorized=True),
                                     source_authorized=False)[0], "UNKNOWN")

    def test_stale_future_malformed_cross_platform_and_limits(self):
        for stamp in ((NOW-timedelta(hours=25)).isoformat(),
                      (NOW+timedelta(seconds=1)).isoformat(), "2026-12-04T12:00:00",
                      "invalid", None):
            self.assertEqual(self.verify(receipt(checked_at=stamp))[0], "UNKNOWN")
        for evidence in (receipt("chatgpt"), receipt(reference=""),
                         receipt(search_complete=1), receipt(rows=[listing()]*6), "invalid"):
            self.assertEqual(self.verify(evidence)[0], "UNKNOWN")

    def test_untrusted_receipt_cannot_supply_preflight_flags(self):
        evidence = receipt(identity_verified=True, suppression_checked=True, source_authorized=True)
        self.assertEqual(verify_primary_lookup("google", EXPECTED, evidence, now=NOW)[0],
                         "NOT_RUN")
        with self.assertRaises(ValueError):
            self.verify(evidence, identity_verified=1)

    def test_inputs_not_mutated_and_no_business_data_returned(self):
        evidence = receipt()
        original = copy.deepcopy(evidence)
        result = self.verify(evidence)
        self.assertEqual(evidence, original)
        self.assertNotIn("Fixture", repr(result))

    def test_single_branch_field_conflict_never_becomes_not_found(self):
        for platform in ("google", "chatgpt"):
            for row in (listing(address="Teststraat 2"),
                        listing(postcode="1235 AB"), listing(locality="Utrecht"),
                        listing(name="Renamed Fixture")):
                with self.subTest(platform=platform, row=row):
                    self.assertEqual(
                        self.verify(receipt(platform, rows=[row]), platform=platform),
                        ("UNKNOWN", "ambiguous_or_conflicting_listing"))
                    self.assertEqual(
                        self.verify(receipt(platform, rows=[row, listing(reference="second")]),
                                    platform=platform)[0], "UNKNOWN")

    def test_distinct_branch_is_not_confused_with_target(self):
        other = listing(locality="Utrecht", address="Andereweg 5",
                        postcode="1235 AB", reference="other-branch")
        for platform in ("google", "chatgpt"):
            self.assertEqual(self.verify(receipt(platform, rows=[other]),
                                         platform=platform)[0], "NOT_FOUND")
            self.assertEqual(self.verify(receipt(platform, rows=[other, listing()]),
                                         platform=platform)[0], "FOUND")
