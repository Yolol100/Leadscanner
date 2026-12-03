"""Fixtures for the exact source-reference filter; no network or private data."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from overture_discovery import discover, read_candidates
from overture_website_references import dutch_phone, release_pair, older_conflicts


CURRENT = "2026-11-18.0"
PREVIOUS = "2026-10-21.0"


def feature(id, name="Fixture bakery", website=None, street="Teststraat 1",
            postcode="1234 AB", town="Delft", phone="0151234567", status="open",
            country="NL", category="bakery"):
    return {"id": id, "type": "Feature", "geometry": {"type": "Point", "coordinates": [4.36, 52.01]},
            "properties": {"names": {"primary": name}, "websites": website,
                           "addresses": [{"country": country, "locality": town,
                                          "postcode": postcode, "freeform": street}],
                           "phones": [phone], "operating_status": status,
                           "basic_category": category, "confidence": 0.9}}


def write(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


class WebsiteReferenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "current.geojsonseq"

    def scan(self, rows):
        write(self.path, rows)
        missing, stats = [], {}
        current = read_candidates(self.path, keywords=["bakery"], max_results=50,
                                  require_website=True, website_not_listed=missing,
                                  diagnostics=stats)
        return current, missing, stats

    def test_same_name_address_and_phone_conflicts_before_category_filter(self):
        # The existing keyword filter also searches names, so neither
        # matching name contains 'bakery'; only a's category selects it.
        rows = [feature("a", name="Fixture Alpha"),
                feature("b", name="Fixture Alpha", website=["https://fixture.invalid"],
                        category="unmapped"),
                feature("c", name="Other bakery", street="Other 2", phone="0152222222"),
                feature("d", name="Other bakery", street="Other 3", phone="+31 15 2222222",
                        website=["https://other.invalid"]),
                feature("e", name="Different bakery", street="Different 1", phone="0153333333")]
        current, missing, stats = self.scan(rows)
        self.assertEqual([r["overture_id"] for r in missing], ["e"])
        self.assertEqual(stats["website_reference_current_excluded"], 2)
        self.assertEqual([r["overture_id"] for r in current], ["d"])
        self.assertNotIn("phone", missing[0])
        self.assertNotIn("phones", missing[0])

    def test_different_name_or_foreign_or_closed_is_not_positive_reference(self):
        _, missing, stats = self.scan([feature("a"),
                 feature("b", name="Different bakery", website=["https://b.invalid"]),
                 feature("c", country="BE", website=["https://c.invalid"]),
                 feature("d", status="permanently_closed", website=["https://d.invalid"])])
        self.assertEqual([r["overture_id"] for r in missing], ["a"])
        self.assertEqual(stats["website_reference_current_excluded"], 0)

    def test_release_order_and_phone_normalization(self):
        self.assertEqual(release_pair([PREVIOUS, CURRENT], CURRENT), (CURRENT, PREVIOUS))
        self.assertEqual(release_pair([CURRENT, "2026-11-18.1", "2026-11-18.2"],
                                      "2026-11-18.2")[1], "2026-11-18.1")
        for releases, latest in [([CURRENT], CURRENT), ([PREVIOUS], CURRENT),
                                 ([CURRENT, "invalid"], CURRENT)]:
            with self.assertRaises(ValueError):
                release_pair(releases, latest)
        self.assertEqual(dutch_phone("015-1234567"), dutch_phone("+31 15 1234567"))
        self.assertEqual(dutch_phone("0031 15 1234567"), "+31151234567")
        self.assertEqual(dutch_phone("ext 123"), "")

    def test_current_index_overflow_fails_closed_only_for_hints(self):
        with patch("overture_website_references.MAX_REFERENCE_ROWS", 1):
            current, missing, stats = self.scan([feature("a"),
                feature("b", website=["https://b.invalid"], name="Different bakery")])
        self.assertEqual(len(current), 1)
        self.assertEqual(missing, [])
        self.assertEqual(stats["website_reference_current_status"], "BLOCKED")

    def run_discovery(self, old_rows=None, fail_previous=False, fail_catalog=False,
                      include_hints=True):
        calls = []
        def download(bbox, path, **kwargs):
            calls.append(kwargs)
            if kwargs.get("release") == PREVIOUS:
                if fail_previous:
                    raise TimeoutError("fixture")
                write(path, old_rows or [feature("old-other", website=["https://old.invalid"])])
            else:
                write(path, [feature("a"), feature("b", name="Different bakery",
                      website=["https://b.invalid"]), feature("c", name="Another bakery")])
        with patch("overturemaps.core.get_available_releases",
                   side_effect=RuntimeError("fixture") if fail_catalog else None,
                   return_value=([CURRENT, PREVIOUS], CURRENT)) as catalog, \
             patch("overture_discovery.download_overture_places", side_effect=download):
            result = discover(region=None, bbox="4.35,52.00,4.37,52.02", radius_km=1,
                              keywords=["bakery"], max_results=50, require_website=True,
                              probe_websites=False, include_website_hints=include_hints)
        return result, calls, catalog.call_count

    def test_previous_release_filters_exact_id_name_and_preserves_verified_stream(self):
        result, calls, _ = self.run_discovery(
            [feature("a", website=["https://a.invalid"]),
             feature("c", name="Renamed", website=["https://renamed.invalid"])])
        self.assertEqual([r["overture_id"] for r in result["website_not_listed"]], ["c"])
        self.assertEqual([r["overture_id"] for r in result["candidates"]], ["b"])
        self.assertEqual(calls[0], {"release": CURRENT})
        self.assertEqual(calls[1], {"release": PREVIOUS, "timeout_seconds": 75,
                                    "allow_empty_fallback": False})
        self.assertEqual(result["download_diagnostics"]["website_reference_previous_excluded"], 1)
        self.assertEqual(result["download_diagnostics"]["website_reference_status"], "COMPLETE")

    def test_failed_previous_release_never_passes_unchecked_hints(self):
        result, calls, _ = self.run_discovery(fail_previous=True)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["website_not_listed"], [])
        self.assertEqual(result["download_diagnostics"]["website_reference_status"], "BLOCKED")

    def test_failed_catalog_does_not_break_regular_discovery(self):
        result, calls, _ = self.run_discovery(fail_catalog=True)
        self.assertEqual(calls, [{}])
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["website_not_listed"], [])
        self.assertEqual(result["download_diagnostics"]["website_reference_status"], "BLOCKED")

    def test_regular_discovery_does_not_add_network_requests(self):
        result, calls, catalog_calls = self.run_discovery(include_hints=False)
        self.assertEqual(calls, [{}])
        self.assertEqual(catalog_calls, 0)
        self.assertNotIn("website_not_listed", result)

    def test_old_empty_oversized_or_without_nl_records_is_not_success(self):
        for rows in [[], [feature("x", country="BE", website=["https://x.invalid"] )]]:
            write(self.path, rows)
            with self.assertRaises(RuntimeError):
                older_conflicts(self.path, [], primary_name=lambda p: "", website_hint=lambda p: None)
        write(self.path, [feature("x")])
        with patch("overture_website_references.MAX_HISTORY_BYTES", 1):
            with self.assertRaises(RuntimeError):
                older_conflicts(self.path, [], primary_name=lambda p: "", website_hint=lambda p: None)
