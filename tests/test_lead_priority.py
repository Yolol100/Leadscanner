import unittest
from unittest.mock import Mock, patch

from overture_discovery import _bounded_candidates, _matches_keywords
from target_scope import ONLINE_LEAD_KEYWORDS, default_primary_scope, uses_lead_priority

# Legacy online-first scenario fixtures; not the current default target profile.
DEFAULT_LEAD_KEYWORDS = (*ONLINE_LEAD_KEYWORDS, "restaurant", "bakkerij", "slagerij", "bloemist", "meubelwinkel", "fietswinkel")
from test_verified_fill_100 import FakeResponse, approved, hint
from verified_fill import fill_verified
from verify_official_lead import verify_official_site


def row(i, category, confidence=0.9):
    return dict(hint(i), name_hint=f"Fictief Testbedrijf {i}", category_hint=category,
                country_hint="NL", confidence=confidence)


class LeadPriorityTests(unittest.TestCase):
    def test_source_priority_beats_confidence_after_same_id_deduplication(self):
        self.assertTrue(uses_lead_priority(list(DEFAULT_LEAD_KEYWORDS)))
        self.assertFalse(uses_lead_priority(["vakbedrijven"]))
        rows = [row(1, "restaurant", 0.99), row(2, "plumber", 1.0),
                row(3, "online store", 0.55), row(4, "furniture store", 0.91),
                row(1, "webshop", 0.40), row(5, "online service", 0.40)]
        result = _bounded_candidates(rows, 3, False,
            allowed_primary_categories=default_primary_scope(DEFAULT_LEAD_KEYWORDS))
        self.assertEqual([r["category_hint"] for r in result],
                         ["online store", "online service", "restaurant"])

    def test_online_store_source_stays_excluded_from_old_profile_and_agency_block_remains(self):
        source = {"names": {"primary": "Fictief Handelsbedrijf"}, "basic_category": "online_store"}
        self.assertTrue(_matches_keywords(source, list(DEFAULT_LEAD_KEYWORDS)))
        self.assertFalse(_matches_keywords(source, ["vakbedrijven"]))
        source["names"]["primary"] = "Fictief E-commerce Agency"
        self.assertFalse(_matches_keywords(source, list(DEFAULT_LEAD_KEYWORDS)))

    def test_default_verifies_online_before_secondary_and_excludes_trades(self):
        restaurant, shop, plumber, foreign = (
            row(1, "restaurant"), row(2, "online store"), row(3, "plumber"),
            dict(row(4, "webshop"), country_hint="BE"),
        )
        for online_ok, expected_order in ((True, [shop]), (False, [shop, restaurant])):
            verifier = Mock(side_effect=lambda x: approved(x) if online_ok or x != shop else None)
            case = fill_verified("Delft", list(DEFAULT_LEAD_KEYWORDS), 8, target=1,
                discoverer=lambda **_: {"candidates": [restaurant, plumber, foreign, shop]},
                load_registry=lambda: [], verifier=verifier)
            self.assertTrue(case["complete"])
            self.assertEqual([c.args[0] for c in verifier.call_args_list], expected_order)
            self.assertEqual(case["emails_sent"], 0)

    def test_local_result_waits_for_online_candidates_from_later_region(self):
        restaurant, web = row(1, "restaurant"), row(2, "online store")
        found = Mock(side_effect=[{"candidates":[restaurant]}, {"candidates":[web]}])
        with patch("verified_fill.NATIONAL_HUBS", ("Delft", "Leiden")):
            verifier = Mock(side_effect=approved)
            result = fill_verified("Nederland", list(DEFAULT_LEAD_KEYWORDS), 8, target=1,
                discoverer=found, load_registry=lambda: [], verifier=verifier)
        self.assertTrue(result["complete"])
        self.assertEqual(found.call_count, 2)
        verifier.assert_called_once_with(web)

    def test_online_categories_require_visible_first_party_action(self):
        for category, accepted, ambiguous in (
            ("online store", "Voeg toe aan je winkelwagen", "Webshopinformatie: winkelwagen"),
            ("online service", "Boek een online consult", "Online consult mogelijk, meer info"),
        ):
            for body, valid in ((accepted, True), (ambiguous, False),
                                (f"<span hidden>{accepted}</span>", False)):
                with self.subTest(category=category, valid=valid, body=body):
                    source = dict(row(9, category), name_hint="Fictief Testbedrijf",
                                  website_hint="https://voorbeeld.nl/")
                    html = ('<h1>Fictief Testbedrijf</h1><p>5211 AB Delft</p>'
                            f'<p>{body}</p><a href="mailto:info@voorbeeld.nl">Mail</a>')
                    client = Mock()
                    client.get.side_effect = lambda url, **kw: (
                        FakeResponse(status=404) if url.endswith("/robots.txt") else FakeResponse(html))
                    with patch("verify_official_lead.is_public_http_url", return_value=True):
                        result = verify_official_site(source, session=client)
                    self.assertEqual(bool(result), valid)
                    if valid:
                        self.assertEqual(result["email"], "info@voorbeeld.nl")
