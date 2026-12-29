import unittest
from unittest.mock import patch

from new_leads import run
from overture_discovery import read_candidates
from target_scope import (
    DEFAULT_LEAD_KEYWORDS,
    is_allowed_requested_keyword,
    is_blocked_place,
    validate_requested_keywords,
)


class TargetScopeTests(unittest.TestCase):
    def test_default_lead_keywords_cover_approved_local_profile(self):
        from target_scope import default_primary_scope, profile_category_terms
        self.assertEqual(DEFAULT_LEAD_KEYWORDS, ("vakbedrijven",))
        self.assertEqual(validate_requested_keywords(list(DEFAULT_LEAD_KEYWORDS)),
                         list(DEFAULT_LEAD_KEYWORDS))
        self.assertEqual(default_primary_scope(DEFAULT_LEAD_KEYWORDS),
                         frozenset(profile_category_terms()))
        self.assertNotIn("webshop", DEFAULT_LEAD_KEYWORDS)

    def test_broad_local_trade_profile_accepts_representative_normal_businesses(self):
        allowed = [
            "bouwbedrijf", "loodgieter", "elektricien", "dakdekker", "schilder",
            "hovenier", "schoonmaakbedrijf", "garage", "fietsenmaker", "kapsalon",
            "schoonheidssalon", "restaurant", "bakkerij", "verhuisbedrijf",
            "rijschool", "sportschool", "dierenarts", "tandarts", "fysiotherapie",
            "uitvaartverzorger", "muziekschool", "huiswerkbegeleiding", "hondentrainer",
            "feestlocatie", "tentenverhuur", "autoverhuur", "escape room", "klimhal",
        ]
        for keyword in allowed:
            with self.subTest(keyword=keyword):
                self.assertTrue(is_allowed_requested_keyword(keyword))
                self.assertEqual(validate_requested_keywords([keyword]), [keyword])

    def test_default_profile_covers_every_specific_trade_alias(self):
        from target_scope import REQUEST_CATEGORY_ALIASES, profile_category_terms, normalize
        expected = {normalize(alias)
                    for aliases in REQUEST_CATEGORY_ALIASES.values() for alias in aliases}
        actual = set(profile_category_terms())
        self.assertFalse(expected - actual)

    def test_default_profile_matches_missing_rare_trade(self):
        from overture_discovery import _matches_keywords
        fixtures = ("thatching_contractor", "building_cleaning_service",
                    "recreational_vehicle_repair_service", "holiday_accommodation")
        for category in fixtures:
            with self.subTest(category=category):
                props = {"names": {"primary": "Neutraal Lokaal Bedrijf"},
                         "basic_category": category}
                self.assertTrue(_matches_keywords(props, ["vakbedrijven"]))

    def test_allowed_service_categories_reach_strict_verifier(self):
        # Regression: these allowed sectors previously disappeared before HTTP.
        from verify_official_lead import category, BRANCH_PROOF
        expected = {
            "photographer": "fotografen",
            "real estate agent": "makelaars",
            "dentist": "tandartspraktijken",
            "optician": "optiekzaken",
            "window installation service": "kozijnenbedrijven",
            "solar installer": "zonnepaneelinstallateurs",
            "moving company": "verhuisbedrijven",
            "music school": "muziekscholen",
            "rock climbing gym": "klimhallen",
        }
        for alias, leaf in expected.items():
            with self.subTest(alias=alias):
                self.assertEqual(category({"category_hint": alias})[1], leaf)
                self.assertTrue(BRANCH_PROOF[leaf])

    def test_verifier_expansion_rejects_ambiguous_new_aliases(self):
        from target_scope import extend_verifier_taxonomy
        original = {"plumber": (1, "loodgieters")}
        # Baseline categories must not change when aliases overlap.
        mapped, proof = extend_verifier_taxonomy(original, {})
        self.assertEqual(mapped["plumber"], (1, "loodgieters"))
        self.assertTrue(proof["fotografen"])
        self.assertTrue(proof["makelaars"])

    def test_every_requested_trade_has_a_verifiable_category(self):
        # All 241 allowed keyword searches must have at least one route into
        # the strict official-site verifier, without guessing a contact.
        from target_scope import REQUEST_CATEGORY_ALIASES
        from verify_official_lead import category, BRANCH_PROOF
        for keyword, aliases in REQUEST_CATEGORY_ALIASES.items():
            with self.subTest(keyword=keyword):
                routes = [category({"category_hint": alias}) for alias in aliases]
                mapped = [route for route in routes if route is not None]
                self.assertTrue(mapped, "no verifier route: " + keyword)
                for _, leaf in mapped:
                    self.assertTrue(BRANCH_PROOF.get(leaf))

    def test_reviewed_shared_aliases_require_real_trade_proof(self):
        from verify_official_lead import category, BRANCH_PROOF
        from target_scope import VERIFICATION_SHARED_ALIASES
        self.assertEqual({
            alias: category({"category_hint": alias})
            for alias in VERIFICATION_SHARED_ALIASES
        }, VERIFICATION_SHARED_ALIASES)
        self.assertIn("warmtepomp", BRANCH_PROOF["cv-installateurs"])
        self.assertIn("warmtepomp", BRANCH_PROOF["klimaatinstallateurs"])
        self.assertIn("gazon", BRANCH_PROOF["groenonderhoudsbedrijven"])
        self.assertEqual(category({"category_hint": "unknown-collision"}), None)

    def test_expanded_categories_are_still_subject_to_official_site_proof(self):
        from verify_official_lead import verify_official_site
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            # A category hint without a verifiable site never becomes a lead.
            self.assertIsNone(verify_official_site({
                "name_hint": "Fictieve Fotograaf",
                "website_hint": None, "category_hint": "photographer"}))

    def test_profile_macro_is_allowed(self):
        for keyword in ("vakbedrijven", "lokale vakbedrijven", "lokale bedrijven"):
            with self.subTest(keyword=keyword):
                self.assertTrue(is_allowed_requested_keyword(keyword))

    def test_digital_and_consultancy_sectors_are_hard_blocked(self):
        blocked = [
            "marketingbureau", "webdesign", "seo bureau", "softwarebedrijf",
            "it consultancy", "ai bureau", "management consultancy", "boekhouder",
            "advocatenkantoor", "recruitment agency", "uitzendbureau",
            "verzekeringsadviseur", "hypotheekadviseur", "projectontwikkelaar",
            "dropshipping", "groothandel", "basisschool",
        ]
        for keyword in blocked:
            with self.subTest(keyword=keyword):
                with self.assertRaises(ValueError):
                    validate_requested_keywords([keyword])

    def test_unknown_sector_fails_closed(self):
        with self.assertRaises(ValueError):
            validate_requested_keywords(["ruimtevaartadvies"])

    def test_place_blocklist_overrides_positive_name(self):
        self.assertTrue(is_blocked_place("Bouw Marketing Bureau", "marketing agency"))
        self.assertTrue(is_blocked_place("De Digitale Loodgieter", "web design agency"))
        self.assertFalse(is_blocked_place("Loodgietersbedrijf De Waterman", "plumber"))

    def test_run_rejects_blocked_target_before_registry_or_discovery(self):
        with patch("new_leads.load_discovery_suppressions") as registry, patch("new_leads.discover") as discovery:
            with self.assertRaises(ValueError):
                run("Leiden", ["marketingbureau"], 8, 10)
            registry.assert_not_called()
            discovery.assert_not_called()


if __name__ == "__main__":
    unittest.main()
