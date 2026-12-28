"""No-network tests for the proven-place (plaats) evidence fields.

The place name is read from the same official page as the postcode gate:
the capitalised name that directly follows a Dutch postcode. Fail-closed:
no match, a postcode without a following place, or two different places
all leave plaats empty. Nothing is looked up or guessed.
"""
import unittest
from unittest.mock import Mock, patch

import fast_website_evidence as q


def record():
    return {
        "record_key": "Approved:synthetic", "source_tab": "Approved",
        "source_row": "2", "source_sha256": "abc", "company": "Hovenier Amstel",
        "website": "https://voorbeeld.nl/", "email": "info@voorbeeld.nl",
        "branch": "hoveniers",
    }


class ExtractPlaatsTests(unittest.TestCase):
    def test_clean_match(self):
        pages = [("https://voorbeeld.nl/contact",
                  "Bezoekadres: Voorstraat 12, 1234 AB Rotterdam. "
                  "Wij doen tuinonderhoud.")]
        plaats, bron = q._extract_plaats(pages)
        self.assertEqual(plaats, "Rotterdam")
        self.assertIn("1234 AB Rotterdam", bron)
        self.assertIn("https://voorbeeld.nl/contact", bron)
        self.assertLessEqual(len(bron.split(" | ")[0]), 80)

    def test_multiword_and_particle_places(self):
        for text, expected in [
                ("Adres 5678 CD Bergen op Zoom, tuinonderhoud",
                 "Bergen op Zoom"),
                ("Adres 5678 CD Capelle aan den IJssel, tuinonderhoud",
                 "Capelle aan den IJssel"),
                ("Adres 5678 CD 's-Gravenhage, tuinonderhoud",
                 "'s-Gravenhage"),
                ("Adres 5678 CD Den Haag, tuinonderhoud", "Den Haag")]:
            with self.subTest(expected=expected):
                plaats, _ = q._extract_plaats(
                    [("https://voorbeeld.nl/", text)])
                self.assertEqual(plaats, expected)

    def test_all_13_previous_contamination_patterns_are_reduced_to_cbs_place(self):
        cases = [
            ("1319 DP Almere Openingstijden Ma", "Almere"),
            ("4033 BJ Lienden E-mail", "Lienden"),
            ("9781 GL Bedum KvK", "Bedum"),
            ("9641 HA VEENDAM BTW NL806374305B01 KVK", "VEENDAM"),
            ("9401 BK Assen Onze", "Assen"),
            ("9953 TB Baflo Openingstijden Maandag", "Baflo"),
            ("1016 EA Amsterdam Bedrijfsgegevens KvK", "Amsterdam"),
            ("9641 JB Veendam KvK", "Veendam"),
            ("9311 PS Nieuw-Roden Tel", "Nieuw-Roden"),
            ("9642 MA Veendam Maandag", "Veendam"),
            ("9401 DR Assen T", "Assen"),
            ("9405 CG Assen T", "Assen"),
            ("9301 LP Roden Telefoon", "Roden"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                plaats, bron = q._extract_plaats([
                    ("https://voorbeeld.nl/contact", text)])
                self.assertEqual(plaats, expected)
                self.assertIn(expected, bron)
                self.assertNotIn(" | ", plaats)

    def test_all_6_batch_one_contamination_patterns_are_reduced_to_cbs_place(self):
        cases = [
            ("3768 EB Soest E-mailadres", "Soest"),
            ("6002 TB Weert Privacyverklaring Contactgegevens", "Weert"),
            ("2511 GK Den Haag Bel", "Den Haag"),
            ("1011 AS Amsterdam The Netherlands", "Amsterdam"),
            ("1314 AL Almere Vind", "Almere"),
            ("9722 BD Groningen Parkeren We", "Groningen"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                plaats, bron = q._extract_plaats([
                    ("https://voorbeeld.nl/contact", text)])
                self.assertEqual(plaats, expected)
                self.assertIn(expected, bron)

    def test_english_the_hague_is_canonicalized_to_dutch_place_name(self):
        plaats, _ = q._extract_plaats([
            ("https://voorbeeld.nl/contact", "2521 AC, The Hague | Nederland")])
        self.assertEqual(plaats, "Den Haag")

    def test_only_official_cbs_woonplaatsen_are_accepted(self):
        self.assertGreaterEqual(len(q.NL_PLACE_NAMES), 2400)
        for name in ("Rotterdam", "Bergen op Zoom", "Capelle aan den IJssel",
                     "'s-Gravenhage", "'s-Hertogenbosch", "Nieuw-Roden",
                     "Den Haag"):
            with self.subTest(name=name):
                normalized = q.norm(name)
                self.assertTrue(normalized in q.NL_PLACE_NAMES or
                                normalized in q.NL_PLACE_ALIASES)
        for text in ("1234 AB Fakecity", "1234 AB NL",
                     "1234 AB The Netherlands"):
            with self.subTest(text=text):
                self.assertEqual(q._extract_plaats([
                    ("https://voorbeeld.nl/contact", text)]), ("", ""))

    def test_postcode_without_place(self):
        pages = [("https://voorbeeld.nl/",
                  "Hovenier Amstel 5211 AB tuinonderhoud en tuinontwerp")]
        self.assertEqual(q._extract_plaats(pages), ("", ""))

    def test_postcode_followed_by_lowercase_is_no_place(self):
        pages = [("https://voorbeeld.nl/",
                  "Werkgebied: 1234 AB en omgeving, tuinonderhoud")]
        self.assertEqual(q._extract_plaats(pages), ("", ""))

    def test_no_postcode_no_place(self):
        pages = [("https://voorbeeld.nl/",
                  "Hovenier Amstel in Rotterdam, tuinonderhoud")]
        self.assertEqual(q._extract_plaats(pages), ("", ""))

    def test_two_different_places_are_ambiguous(self):
        pages = [("https://voorbeeld.nl/",
                  "Vestiging: 1234 AB Rotterdam, tuinonderhoud"),
                 ("https://voorbeeld.nl/contact",
                  "Vestiging: 5678 CD Utrecht, tuinonderhoud")]
        self.assertEqual(q._extract_plaats(pages), ("", ""))

    def test_same_place_twice_is_unambiguous(self):
        pages = [("https://voorbeeld.nl/",
                  "Adres: 1234 AB Rotterdam, tuinonderhoud"),
                 ("https://voorbeeld.nl/contact",
                  "1234 AB Rotterdam, bereikbaar per telefoon")]
        plaats, bron = q._extract_plaats(pages)
        self.assertEqual(plaats, "Rotterdam")
        self.assertIn("https://voorbeeld.nl/", bron)

    def test_country_name_after_postcode_is_not_a_place(self):
        pages = [("https://voorbeeld.nl/",
                  "Postcode 1234 AB Nederland, tuinonderhoud")]
        self.assertEqual(q._extract_plaats(pages), ("", ""))


class InspectVerifiedPlaatsTests(unittest.TestCase):
    def test_verified_record_carries_proven_plaats(self):
        pages = [("https://voorbeeld.nl/",
                  "Hovenier Amstel, Voorstraat 12, 1234 AB Rotterdam. "
                  "Wij doen tuinonderhoud en tuinontwerp.")]
        official = {"email": "info@voorbeeld.nl",
                    "branche_meervoud": "hoveniers",
                    "source_url": "https://voorbeeld.nl/"}
        out = q.inspect_verified(record(), official, pages)
        self.assertEqual(out["status"], "verified_with_detail")
        self.assertEqual(out["plaats"], "Rotterdam")
        self.assertIn("1234 AB Rotterdam", out["plaats_bron"])

    def test_verified_record_without_place_stays_empty(self):
        pages = [("https://voorbeeld.nl/",
                  "Hovenier Amstel 5211 AB tuinonderhoud en tuinontwerp")]
        official = {"email": "info@voorbeeld.nl",
                    "branche_meervoud": "hoveniers",
                    "source_url": "https://voorbeeld.nl/"}
        out = q.inspect_verified(record(), official, pages)
        self.assertEqual(out["status"], "verified_with_detail")
        self.assertEqual(out["plaats"], "")
        self.assertEqual(out["plaats_bron"], "")


class CacheShapeTests(unittest.TestCase):
    def _conn(self, values):
        client = Mock()
        response = Mock(status_code=200)
        response.json.return_value = {"values": values}
        client.get.return_value = response
        return client

    def test_legacy_14_column_rows_still_load(self):
        row = ["Approved:synthetic", "Approved", "2", "abc",
               "Hovenier Amstel", "https://voorbeeld.nl/",
               "info@voorbeeld.nl", "hoveniers",
               "https://voorbeeld.nl/", "[]", "[]",
               "2026-12-22T00:00:00+00:00", "verified_with_detail", "ok"]
        client = self._conn([list(q.LEGACY_COLUMNS), row])
        cache = q._cache(client)
        item = cache["Approved:synthetic"]
        self.assertEqual(item["plaats"], "")
        self.assertEqual(item["plaats_bron"], "")
        self.assertEqual(item["company"], "Hovenier Amstel")

    def test_new_header_with_trimmed_trailing_cells_loads(self):
        row = ["Approved:synthetic", "Approved", "2", "abc",
               "Hovenier Amstel", "https://voorbeeld.nl/",
               "info@voorbeeld.nl", "hoveniers",
               "https://voorbeeld.nl/", "[]", "[]",
               "2026-12-22T00:00:00+00:00", "verified_with_detail", "ok"]
        client = self._conn([list(q.COLUMNS), row])
        cache = q._cache(client)
        self.assertEqual(cache["Approved:synthetic"]["plaats"], "")

    def test_wider_row_is_rejected(self):
        row = ["x"] * (len(q.COLUMNS) + 1)
        client = self._conn([list(q.COLUMNS), row])
        with self.assertRaisesRegex(RuntimeError, "row_shape_invalid"):
            q._cache(client)

    def test_persist_readback_tolerates_trimmed_trailing_cells(self):
        fresh = dict(record(), email_source_url="https://voorbeeld.nl/",
                     facts_json="[]", feature_mentions_json="[]",
                     checked_at="2026-12-22T00:00:00+00:00",
                     status="verified_with_detail", reason="confirmed",
                     plaats="", plaats_bron="")
        expected = [list(q.COLUMNS),
                    [str(fresh.get(k, "")) for k in q.COLUMNS]]
        trimmed = [expected[0], expected[1][:14]]
        conn = Mock()
        conn.post.return_value.status_code = 200
        conn.get.return_value.status_code = 200
        conn.get.return_value.json.return_value = {"sheets": [
            {"properties": {"sheetId": 345, "gridProperties": {
                "columnCount": len(q.COLUMNS)}}}]}
        with patch.object(q, "_read", return_value=trimmed):
            q._persist(conn, 345, {}, [fresh])


if __name__ == "__main__":
    unittest.main()
