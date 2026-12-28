import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from overture_discovery import (
    bbox_from_center,
    download_overture_places,
    parse_bbox,
    inspect_download,
    probe_candidates,
    probe_website,
    read_candidates,
    resolve_region_center,
)


class FakePDOK:
    def get(self, url, params, headers, timeout):
        response = Mock()
        response.raise_for_status = Mock()
        if params["fq"] == "type:woonplaats":
            response.json.return_value = {
                "response": {
                    "docs": [
                        {
                            "id": "woonplaats-rotterdam",
                            "weergavenaam": "Rotterdam",
                            "type": "woonplaats",
                            "centroide_ll": "POINT(4.477733 51.924442)",
                        }
                    ]
                }
            }
        else:
            response.json.return_value = {"response": {"docs": []}}
        return response


class OvertureDiscoveryTests(unittest.TestCase):
    def test_precise_garage_terms_do_not_match_a_restaurant_named_garage(self):
        from overture_discovery import _matches_keywords
        keywords = ["autogarage", "motorreparatie", "garagedeuren"]
        restaurant = {
            "names": {"primary": "Huiskamerrestaurant De Garage"},
            "basic_category": "restaurant",
        }
        self.assertFalse(_matches_keywords(restaurant, keywords))
        self.assertTrue(_matches_keywords({
            "names": {"primary": "Autobedrijf De Vries"},
            "basic_category": "auto_repair",
        }, ["autogarage"]))
        self.assertTrue(_matches_keywords({
            "names": {"primary": "Motorservice De Vries"},
            "basic_category": "motorcycle_repair",
        }, ["motorreparatie"]))
        self.assertTrue(_matches_keywords({
            "names": {"primary": "W&W Garagedeuren"},
            "basic_category": "garage_door_service",
        }, ["garagedeuren"]))

    def feature(self, *, fid, name, category, website=None, confidence=0.8, status="open"):
        props = {
            "names": {"primary": name},
            "basic_category": category,
            "confidence": confidence,
            "operating_status": status,
            "emails": ["must-not-leak@example.test"],
            "phones": ["+31000000000"],
            "socials": ["https://social.example/test"],
        }
        if website:
            props["websites"] = [website]
        return {
            "type": "Feature",
            "id": fid,
            "properties": props,
            "geometry": {"type": "Point", "coordinates": [4.48, 51.92]},
        }

    def write_geojsonseq(self, items):
        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".geojsonseq", delete=False, encoding="utf-8")
        for item in items:
            tmp.write("\x1e" + json.dumps(item) + "\n")
        tmp.close()
        return Path(tmp.name)

    def test_default_verified_scope_preserves_eligible_rows_beyond_source_window(self):
        from target_scope import LEGACY_TRADES_KEYWORDS as DEFAULT_LEAD_KEYWORDS
        from overture_discovery import discover
        from verified_fill import fill_verified
        from test_verified_fill_100 import approved

        def row(fid, category, confidence):
            return self.feature(fid=fid, name="Fictief Autogarage " + fid,
                                category=category, confidence=confidence,
                                website="https://fictief-" + fid + ".nl/")

        # The same ordered source data, same 700 limit, same strict scope.
        # Irrelevant name matches cannot crowd eligible rows out of the window.
        items = [row("keep", "auto_repair", 1.0)]
        items.extend(row("noise-" + str(i), "restaurant", 0.95)
                     for i in range(700))
        items.extend([row("recover", "general_contractor", 0.8),
                      row("garage", "garage_door_service", 0.7),
                      row("duplicate", "restaurant", 0.99),
                      row("duplicate", "auto_repair", 0.6)])
        conflict = row("conflict", "auto_repair", 0.98)
        conflict["properties"]["taxonomy"] = {"primary": "restaurant"}
        items.append(conflict)
        keywords = list(DEFAULT_LEAD_KEYWORDS)
        path = self.write_geojsonseq(items)
        try:
            baseline = read_candidates(path, keywords=keywords,
                                       max_results=700, require_website=True)
            improved = read_candidates(path, keywords=keywords,
                                       max_results=700, require_website=True,
                                       strict_default_scope=True)
            self.assertEqual(len(baseline), 700)
            self.assertEqual([r["overture_id"] for r in improved],
                             ["keep", "recover", "garage"])
            self.assertEqual(improved[0], baseline[0])
            self.assertNotIn("recover", {r["overture_id"] for r in baseline})
            self.assertNotIn("garage", {r["overture_id"] for r in baseline})

            # Exercise the existing owner verifier's real discovery entrypoint.
            # No network, credentials, or registry writes.
            def fake_download(bbox, output_path):
                output_path.write_bytes(path.read_bytes())

            verifier = Mock(side_effect=approved)
            with patch("overture_discovery.resolve_region_center",
                       return_value={"lon": 4.5, "lat": 52.0}), \
                 patch("overture_discovery.download_overture_places",
                       side_effect=fake_download) as download:
                result = fill_verified("Delft", keywords, 8, target=3,
                                       discoverer=discover, verifier=verifier,
                                       load_registry=lambda: [])
            download.assert_called_once()
            self.assertEqual(result["counts"]["sites_checked"], 3)
            self.assertEqual(result["counts"]["approved"], 3)
            self.assertEqual({call.args[0]["overture_id"]
                              for call in verifier.call_args_list},
                             {"keep", "recover", "garage"})
        finally:
            path.unlink(missing_ok=True)

    def test_strict_scope_does_not_change_reference_conflict_checks(self):
        from target_scope import LEGACY_TRADES_KEYWORDS as DEFAULT_LEAD_KEYWORDS

        # An out-of-scope listed feature with the same ID still blocks the
        # no-website hint. All references are observed before selection.
        items = [
            self.feature(fid="shared", name="Fictief Autogarage",
                         category="auto_repair", confidence=0.99),
            self.feature(fid="shared", name="Fictief Restaurant",
                         category="restaurant", website="https://listed.example/"),
            self.feature(fid="noise", name="Fictief Autogarage Restaurant",
                         category="restaurant", confidence=0.95),
            self.feature(fid="valid", name="Fictief Autobedrijf",
                         category="auto_repair", confidence=0.8),
        ]
        path = self.write_geojsonseq(items)
        try:
            missing = []
            rows = read_candidates(path, keywords=list(DEFAULT_LEAD_KEYWORDS),
                                   max_results=1, require_website=True,
                                   website_not_listed=missing,
                                   strict_default_scope=True)
            self.assertEqual(rows, [])
            self.assertEqual([r["overture_id"] for r in missing], ["valid"])
            with self.assertRaisesRegex(ValueError, "strict_default_scope"):
                read_candidates(path, keywords=["vakbedrijven"], max_results=1,
                                require_website=True, strict_default_scope=True)
        finally:
            path.unlink(missing_ok=True)

    def test_unmapped_basic_recovers_only_exact_supported_primary(self):
        from overture_discovery import _category_hint
        from verify_official_lead import category
        for basic, primary, expected in (
            ("personal_or_beauty_service", "hair_salon", "hair_salon"),
            ("physical_medicine_and_rehabilitation", "physical_therapy", "physical_therapy"),
            ("restaurant", "hair_salon", None),
            ("hair_salon", "hairdresser", "hair_salon"),
            ("shipping_or_delivery_service", "unknown_category", "shipping_or_delivery_service"),
        ):
            with self.subTest(basic=basic, primary=primary):
                props = {"basic_category": basic, "taxonomy": {"primary": primary,
                         "hierarchy": ["hair_salon"], "alternates": ["hair_salon"]}}
                self.assertEqual(_category_hint(props), expected)
        self.assertIsNone(_category_hint({"taxonomy": {"hierarchy": ["hair_salon"],
                                                       "alternates": ["hair_salon"]}}))
        self.assertIsNone(category({"category_hint": "personal_or_beauty_service"}))

    def test_conflicting_mapped_branches_never_reach_website_verifier(self):
        from verified_fill import fill_verified
        item = self.feature(fid="conflict", name="Fictief Kapsalon",
                            category="restaurant", website="https://fictief.nl/")
        item["properties"]["taxonomy"] = {"primary": "hair_salon"}
        path = self.write_geojsonseq([item])
        try:
            rows = read_candidates(path, keywords=["vakbedrijven"],
                                   max_results=10, require_website=True)
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["category_conflict"])
        self.assertIsNone(rows[0]["category_hint"])
        verifier = Mock(side_effect=AssertionError("must not visit"))
        result = fill_verified("Delft", ["vakbedrijven"], 1, target=1,
            discoverer=lambda **_: {"candidates": rows},
            load_registry=lambda: [], verifier=verifier)
        self.assertEqual(result["counts"]["sites_checked"], 0)
        self.assertEqual(result["counts"]["prefilter_unmapped_category"], 1)
        self.assertEqual(result["counts"]["approved"], 0)
        verifier.assert_not_called()

    def test_recovered_primary_runs_full_mocked_proof_and_suppression_chain(self):
        # Real source parser, refill, official verifier and one-pass evidence.
        # Fake websites and historical exclusions only: no network or writes.
        from dedupe_preflight import candidate_identity
        from verified_fill import fill_verified
        from test_verified_fill_100 import FakeResponse
        from urllib.parse import urlsplit

        names = ("Alphafictief", "Betafictief", "Gammafictief",
                 "Deltafictief", "Epsilonfictief")
        features = []
        for i, name in enumerate(names):
            feature = self.feature(fid=str(i), name=name + " Kapsalon",
                                   category="personal_or_beauty_service" if i else "hair_salon",
                                   website="https://" + name.lower() + ".nl/")
            feature["properties"]["taxonomy"] = {"primary": "hair_salon"}
            feature["properties"]["addresses"] = [{"country": "NL"}]
            features.append(feature)
        path = self.write_geojsonseq(features)
        try:
            with patch("overture_discovery._category_hint",
                       side_effect=lambda p: p["basic_category"]):
                before = read_candidates(path, keywords=["vakbedrijven"],
                                         max_results=10, require_website=True)
            after = read_candidates(path, keywords=["vakbedrijven"],
                                    max_results=10, require_website=True)
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual([r["overture_id"] for r in before],
                         [r["overture_id"] for r in after])

        registry = [{"identity": candidate_identity({"name_hint": "Gammafictief Kapsalon"}),
                     "row_number": 2, "status": "opt_out"}]
        def run(rows):
            calls = []
            def get(url, **kwargs):
                host = urlsplit(url).hostname
                calls.append(host)
                if url.endswith("/robots.txt"):
                    return FakeResponse(status=404)
                name = next(n for n in names if host == n.lower() + ".nl")
                locality = "" if name == "Epsilonfictief" else " 2611 AB Delft."
                email = "" if name == "Deltafictief" else " info@" + host
                return FakeResponse("<p>" + name + " Kapsalon. Kapper." + locality + email + "</p>")
            session = Mock()
            session.get.side_effect = get
            context = Mock()
            context.__enter__ = Mock(return_value=session)
            context.__exit__ = Mock(return_value=False)
            with patch("verify_official_lead.is_public_http_url", return_value=True), patch(
                    "requests.Session", return_value=context):
                result = fill_verified("Delft", ["vakbedrijven"], 1,
                    target=5, max_site_checks=5, collect_evidence=True,
                    discoverer=lambda **_: {"candidates": rows},
                    load_registry=lambda: registry)
            self.assertNotIn("gammafictief.nl", calls)
            self.assertEqual(result["emails_sent"], 0)
            self.assertEqual(result["mailbox_writes"], 0)
            return result
        old, new = run(before), run(after)
        self.assertEqual(old["counts"]["approved"], 1)
        self.assertEqual(new["counts"]["approved"], 2)
        self.assertEqual(new["counts"]["previously_used"], 1)
        self.assertEqual(new["counts"]["site_rejected_email"], 1)
        self.assertEqual(new["counts"]["site_rejected_other"], 1)
        self.assertEqual(new["counts"]["sites_checked"], 4)
        self.assertFalse(new["complete"])
        self.assertEqual({r["company"] for r in new["approved"]},
                         {"Alphafictief Kapsalon", "Betafictief Kapsalon"})

    def test_pdok_region_resolution_needs_no_authentication(self):
        result = resolve_region_center("Rotterdam", session=FakePDOK())
        self.assertEqual(result["resolved_name"], "Rotterdam")
        self.assertEqual(result["resolved_type"], "woonplaats")
        self.assertEqual(result["authentication"], "none")
        self.assertAlmostEqual(result["lon"], 4.477733)
        self.assertAlmostEqual(result["lat"], 51.924442)

    def test_bbox_from_center_is_bounded(self):
        west, south, east, north = bbox_from_center(4.477733, 51.924442, 8)
        self.assertLess(west, 4.477733)
        self.assertGreater(east, 4.477733)
        self.assertLess(south, 51.924442)
        self.assertGreater(north, 51.924442)
        with self.assertRaises(ValueError):
            bbox_from_center(4.477733, 51.924442, 100)

    def test_parse_bbox_rejects_invalid_order(self):
        self.assertEqual(parse_bbox("4.3,51.8,4.7,52.1"), (4.3, 51.8, 4.7, 52.1))
        with self.assertRaises(ValueError):
            parse_bbox("4.7,51.8,4.3,52.1")

    @patch("overture_discovery.shutil.which", return_value="/usr/local/bin/overturemaps")
    def test_download_uses_official_cli_without_credentials(self, which):
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "places.geojsonseq"

            def fake_runner(args, check, capture_output, text, timeout):
                self.assertEqual(args[0], "/usr/local/bin/overturemaps")
                self.assertEqual(args[1], "download")
                self.assertNotIn("--no-stac", args)
                self.assertIn("--bbox", args)
                self.assertIn("geojsonseq", args)
                self.assertIn("place", args)
                self.assertFalse(any("key" in str(arg).casefold() for arg in args))
                output.write_text("non-empty", encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            download_overture_places((4.3, 51.8, 4.7, 52.1), output, runner=fake_runner)
            self.assertTrue(output.exists())

    @patch("overture_discovery.shutil.which", return_value="/usr/local/bin/overturemaps")
    def test_successful_empty_download_creates_empty_output(self, which):
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "places.geojsonseq"

            calls = []

            def fake_runner(args, check, capture_output, text, timeout):
                calls.append(list(args))
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            download_overture_places((4.3, 51.8, 4.7, 52.1), output, runner=fake_runner)
            self.assertTrue(output.exists())
            self.assertEqual(output.read_text(encoding="utf-8"), "")
            self.assertEqual(len(calls), 2)
            self.assertNotIn("--no-stac", calls[0])
            self.assertIn("--no-stac", calls[1])

    def test_download_diagnostics_distinguish_raw_features_and_websites(self):
        path = self.write_geojsonseq(
            [
                self.feature(
                    fid="diag-1",
                    name="Diagnostiek",
                    category="restaurant",
                    website="https://diag.example/",
                )
            ]
        )
        try:
            result = inspect_download(path)
        finally:
            path.unlink(missing_ok=True)

        self.assertEqual(result["feature_count"], 1)
        self.assertEqual(result["website_feature_count"], 1)
        self.assertGreater(result["file_size_bytes"], 0)
        self.assertEqual(result["sample_basic_category"], "restaurant")
        self.assertIn("websites", result["sample_property_keys"])

    def test_candidate_filter_emits_bounded_email_candidates_only(self):
        path = self.write_geojsonseq(
            [
                self.feature(
                    fid="overture-1",
                    name="Bakker Een",
                    category="bakery",
                    website="https://bakker.example/",
                    confidence=0.9,
                ),
                self.feature(
                    fid="overture-2",
                    name="Andere Winkel",
                    category="retail",
                    website="https://retail.example/",
                    confidence=0.99,
                ),
            ]
        )
        try:
            rows = read_candidates(
                path,
                keywords=["bakery"],
                max_results=10,
                require_website=True,
            )
        finally:
            path.unlink(missing_ok=True)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["overture_id"], "overture-1")
        self.assertEqual(rows[0]["website_hint"], "https://bakker.example/")
        serialized = json.dumps(rows)
        self.assertIn("must-not-leak@example.test", serialized)
        self.assertIn("discovery_email_candidates", rows[0])
        self.assertNotIn("+31000000000", serialized)
        self.assertNotIn("social.example", serialized)
        self.assertEqual(rows[0]["identity_status"], "needs_leads_verification")

    def test_country_locality_and_postcode_are_source_hints(self):
        item = self.feature(fid="nl-shop", name="Studio Knip",
                            category="hair_salon",
                            website="https://studioknip.nl/")
        item["properties"]["addresses"] = [{
            "country": "NL", "locality": "Zwolle", "postcode": "8011 AA",
        }]
        path = self.write_geojsonseq([item])
        try:
            rows = read_candidates(path, keywords=["kapsalon"],
                                   max_results=5, require_website=True)
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual(rows[0]["country_hint"], "NL")
        self.assertEqual(rows[0]["locality_hint"], "Zwolle")
        self.assertEqual(rows[0]["postcode_hint"], "8011 AA")

    def test_bouwbedrijf_keyword_does_not_select_agrarian_compounds(self):
        agricultural = [
            ("farm-1", "Landbouwbedrijf Vanhommerig", "farm"),
            ("farm-2", "Tuinbouwbedrijf De Haas", "food_and_beverage_store"),
            ("farm-3", "Akkerbouwbedrijf Hogenhout", "b2b_service"),
            ("farm-4", "Akkerbouwbedrijf van den Broek", "farm"),
            ("farm-5", "Van Bussel Landbouwbedrijf", "farm"),
            ("farm-6", "Bosbouwbedrijf De Oude Eik", "home_service"),
        ]
        items = [
            self.feature(fid=fid, name=name, category=category,
                         website=f"https://{fid}.example/")
            for fid, name, category in agricultural
        ]
        items.extend([
            self.feature(fid="builder-1", name="Bouwbedrijf De Vries",
                         category="home_service", website="https://bouwdevries.example/"),
            self.feature(fid="builder-2", name="Aannemings- en Bouwbedrijf Tollebeek",
                         category="manufacturer", website="https://abtollebeek.example/"),
            self.feature(fid="builder-3", name="Bouwbedrijf", category="home_service",
                         website="https://builder.example/"),
            self.feature(fid="builder-4", name="De Moderne Aannemer",
                         category="construction_company", website="https://aannemer.example/"),
            self.feature(fid="builder-5", name="Timmer- en Afbouwbedrijf Van Dijk",
                         category="manufacturer", website="https://afbouw.example/"),
            self.feature(fid="builder-6", name="Staalbouwbedrijf Kamphof",
                         category="manufacturer", website="https://staalbouw.example/"),
            self.feature(fid="builder-7", name="Schilders en Steigerbouwbedrijf S.",
                         category="home_service", website="https://steigerbouw.example/"),
            self.feature(fid="builder-8", name="Wegenbouwbedrijf De Wilde",
                         category="home_service", website="https://wegenbouw.example/"),
        ])
        path = self.write_geojsonseq(items)
        try:
            matches = read_candidates(path, keywords=["bouwbedrijf"],
                                      max_results=30, require_website=True)
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual({row["overture_id"] for row in matches},
                         {"builder-1", "builder-2", "builder-3", "builder-4",
                          "builder-5", "builder-6", "builder-7", "builder-8"})

    def test_closed_and_no_website_candidates_can_be_removed(self):
        path = self.write_geojsonseq(
            [
                self.feature(
                    fid="closed",
                    name="Closed Bakery",
                    category="bakery",
                    website="https://closed.example/",
                    status="closed_permanently",
                ),
                self.feature(
                    fid="no-site",
                    name="No Site Bakery",
                    category="bakery",
                    website=None,
                ),
                self.feature(
                    fid="open",
                    name="Open Bakery",
                    category="bakery",
                    website="https://open.example/",
                ),
            ]
        )
        try:
            rows = read_candidates(
                path,
                keywords=["bakery"],
                max_results=10,
                require_website=True,
            )
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual([row["overture_id"] for row in rows], ["open"])

    def test_broad_taxonomy_does_not_create_false_positive(self):
        item = self.feature(
            fid="supermarket",
            name="Generic Supermarket",
            category="food_and_beverage_store",
            website="https://market.example/",
            confidence=0.99,
        )
        item["properties"]["categories"] = {"alternate": ["bakery", "pastry"]}
        item["properties"]["taxonomy"] = {"theme": ["bakery"]}
        path = self.write_geojsonseq([item])
        try:
            rows = read_candidates(
                path,
                keywords=["bakery"],
                max_results=10,
                require_website=True,
            )
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual(rows, [])


    def test_dutch_keyword_matches_legacy_primary_category_without_alternates(self):
        item = self.feature(
            fid="legacy-physio",
            name="Beweegcentrum",
            category=None,
            website="https://legacy-physio.example/",
        )
        item["properties"]["categories"] = {
            "primary": "physiotherapist",
            "alternate": ["sports_club"],
        }
        item["properties"].pop("basic_category", None)
        item["properties"].pop("taxonomy", None)
        path = self.write_geojsonseq([item])
        try:
            rows = read_candidates(
                path,
                keywords=["fysiotherapie"],
                max_results=10,
                require_website=True,
            )
        finally:
            path.unlink(missing_ok=True)

        self.assertEqual([row["overture_id"] for row in rows], ["legacy-physio"])

    def test_dutch_fysiotherapie_keyword_matches_schema_v2_taxonomy(self):
        item = self.feature(
            fid="physio-v2",
            name="Beweegzorg Centrum",
            category="healthcare_provider",
            website="https://beweegzorg.example/",
            confidence=0.95,
        )
        item["properties"]["taxonomy"] = {
            "primary": "physical_therapy_clinic",
            "hierarchy": ["health_and_medical", "physical_therapy", "physical_therapy_clinic"],
            "alternates": [],
        }
        path = self.write_geojsonseq([item])
        try:
            rows = read_candidates(
                path,
                keywords=["fysiotherapie"],
                max_results=10,
                require_website=True,
            )
        finally:
            path.unlink(missing_ok=True)

        self.assertEqual([row["overture_id"] for row in rows], ["physio-v2"])

    def test_dutch_tandarts_keyword_matches_taxonomy_primary(self):
        item = self.feature(
            fid="dentist-v2",
            name="Mondzorg Centrum",
            category="healthcare_provider",
            website="https://mondzorg.example/",
        )
        item["properties"]["taxonomy"] = {
            "primary": "dentist",
            "hierarchy": ["health_and_medical", "dentist"],
            "alternates": [],
        }
        path = self.write_geojsonseq([item])
        try:
            rows = read_candidates(
                path,
                keywords=["tandarts"],
                max_results=10,
                require_website=True,
            )
        finally:
            path.unlink(missing_ok=True)

        self.assertEqual([row["overture_id"] for row in rows], ["dentist-v2"])

    def test_garage_keyword_does_not_match_parking_garage_taxonomy(self):
        item = self.feature(
            fid="parking-v2",
            name="Centrum Parking Garage",
            category="parking",
            website="https://parking.example/",
        )
        item["properties"]["taxonomy"] = {
            "primary": "parking_garage",
            "hierarchy": ["transportation", "parking", "parking_garage"],
            "alternates": [],
        }
        path = self.write_geojsonseq([item])
        try:
            rows = read_candidates(
                path,
                keywords=["garage"],
                max_results=10,
                require_website=True,
            )
        finally:
            path.unlink(missing_ok=True)

        self.assertEqual(rows, [])

    def test_schema_v2_place_without_legacy_categories_is_supported(self):
        item = self.feature(
            fid="schema-v2",
            name="V2 Bakery",
            category="bakery",
            website="https://v2-bakery.example/",
            confidence=0.95,
        )
        item["properties"]["taxonomy"] = {
            "primary": "artisan_bakery",
            "hierarchy": ["food_and_drink", "bakery", "artisan_bakery"],
            "alternates": [],
        }
        item["properties"].pop("categories", None)
        path = self.write_geojsonseq([item])
        try:
            rows = read_candidates(
                path,
                keywords=["bakery"],
                max_results=10,
                require_website=True,
            )
        finally:
            path.unlink(missing_ok=True)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["overture_id"], "schema-v2")
        self.assertEqual(rows[0]["category_hint"], "bakery")
        self.assertEqual(rows[0]["identity_status"], "needs_leads_verification")

    def test_duplicate_overture_records_are_deduplicated(self):
        duplicate = self.feature(
            fid="dup-1",
            name="Duplicate Bakery",
            category="bakery",
            website="https://duplicate.example/",
            confidence=0.9,
        )
        path = self.write_geojsonseq([duplicate, duplicate])
        try:
            rows = read_candidates(
                path,
                keywords=["bakery"],
                max_results=10,
                require_website=True,
            )
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["overture_id"], "dup-1")

    def test_inline_diagnostics_match_legacy_without_double_json_decode(self):
        """One pass collects the same anonymous stats and vetted candidates."""
        from overture_discovery import inspect_download
        original = [
            self.feature(fid="a", name="Fictieve Bakkerij A",
                         category="bakery", website="https://a.example/"),
            self.feature(fid="b", name="Fictieve Bakkerij B",
                         category="bakery"),
            self.feature(fid="c", name="Fictieve Winkel C",
                         category="store", website="https://c.example/"),
        ]
        path = self.write_geojsonseq(original)
        try:
            expected = inspect_download(path)
            stats = {}
            with patch("overture_discovery.json.loads", wraps=json.loads) as decoder:
                new_rows = read_candidates(
                    path, keywords=["bakery"], max_results=10,
                    require_website=True, diagnostics=stats,
                )
            self.assertEqual(decoder.call_count, len(original))
            self.assertEqual(stats, expected)
            self.assertEqual([r["overture_id"] for r in new_rows], ["a"])
            old_rows = read_candidates(
                path, keywords=["bakery"], max_results=10,
                require_website=True,
            )
            self.assertEqual(new_rows, old_rows)
        finally:
            path.unlink(missing_ok=True)

    def test_shared_website_and_missing_field_streams_one_decode(self):
        entries = [
            self.feature(fid="listed", name="Listed bakery", category="bakery",
                         website="https://listed.example/"),
            self.feature(fid="absent", name="Missing field bakery", category="bakery"),
            self.feature(fid="bad", name="Malformed site bakery", category="bakery",
                         website="not-a-valid-url"),
            self.feature(fid="listed", name="Conflicting duplicate", category="bakery"),
            self.feature(fid="bad", name="Malformed duplicate", category="bakery"),
        ]
        path = self.write_geojsonseq(entries)
        try:
            missing = []
            with patch("overture_discovery.json.loads", wraps=json.loads) as decoder:
                rows = read_candidates(path, keywords=["bakery"], max_results=10,
                                       require_website=True, website_not_listed=missing)
            self.assertEqual(decoder.call_count, len(entries))
            self.assertEqual([x["overture_id"] for x in rows], ["listed"])
            self.assertEqual([x["overture_id"] for x in missing], ["absent"])
        finally:
            path.unlink(missing_ok=True)

    def test_discover_does_not_run_legacy_diagnostic_second_pass(self):
        from overture_discovery import discover
        item = self.feature(fid="x", name="Fictieve Bakkerij X",
                            category="bakery", website="https://x.example/")
        fixture = self.write_geojsonseq([item])
        try:
            expected_bytes = fixture.read_bytes()

            def fake_download(bbox, output_path):
                output_path.write_bytes(expected_bytes)

            with patch("overture_discovery.resolve_region_center",
                       return_value={"lon": 4.5, "lat": 52.0}), \
                 patch("overture_discovery.download_overture_places",
                       side_effect=fake_download), \
                 patch("overture_discovery.inspect_download",
                       side_effect=AssertionError("second decode pass forbidden")):
                result = discover(region="Fictieve Regio", bbox=None, radius_km=8,
                                  keywords=["bakery"], max_results=10,
                                  require_website=True, probe_websites=False)
            self.assertEqual(result["candidate_count"], 1)
            self.assertEqual(result["download_diagnostics"]["feature_count"], 1)
            self.assertEqual(result["download_diagnostics"]["website_feature_count"], 1)
            self.assertFalse(result["privacy_and_scope"]["email_send"])
            self.assertFalse(result["privacy_and_scope"]["draftqueue_write"])
        finally:
            fixture.unlink(missing_ok=True)

    def test_direct_discovery_max_results_is_bounded_to_5000(self):
        path = self.write_geojsonseq([])
        try:
            with self.assertRaises(ValueError):
                read_candidates(
                    path,
                    keywords=[],
                    max_results=5001,
                    require_website=False,
                )
        finally:
            path.unlink(missing_ok=True)

    def test_closed_status_variants_are_excluded(self):
        path = self.write_geojsonseq(
            [
                self.feature(
                    fid="closed",
                    name="Closed Bakery",
                    category="bakery",
                    website="https://closed.example/",
                    status="closed",
                ),
                self.feature(
                    fid="open",
                    name="Open Bakery",
                    category="bakery",
                    website="https://open.example/",
                    status="open",
                ),
            ]
        )
        try:
            rows = read_candidates(
                path,
                keywords=["bakery"],
                max_results=10,
                require_website=True,
            )
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual([row["overture_id"] for row in rows], ["open"])

    @patch("overture_discovery.is_public_http_url", return_value=True)
    @patch("overture_discovery.requests.get")
    def test_website_probe_is_non_authorizing_direct_readback(self, get, public_url):
        response = Mock()
        response.status_code = 200
        response.url = "https://final.example/"
        response.close = Mock()
        get.return_value = response
        result = probe_website("https://hint.example/")
        self.assertEqual(result["status"], "reachable_needs_leads_identity_verification")
        self.assertEqual(result["final_url"], "https://final.example/")
        response.close.assert_called_once()

    def test_website_probe_blocks_private_redirect_before_following_it(self):
        class RedirectResponse:
            status_code = 302
            url = "https://public.example/"
            headers = {"location": "http://127.0.0.1/private"}

            def close(self):
                pass

        class Session:
            def __init__(self):
                self.calls = []

            def get(self, url, **kwargs):
                self.calls.append((url, kwargs))
                if len(self.calls) > 1:
                    raise AssertionError("private redirect must not be requested")
                return RedirectResponse()

        session = Session()

        def public_url(url):
            return not str(url).startswith("http://127.0.0.1")

        with patch("overture_discovery.is_public_http_url", side_effect=public_url):
            result = probe_website("https://public.example/", session=session)

        self.assertEqual(result["status"], "blocked_non_public_url")
        self.assertEqual(result["detail"], "redirected_to_non_public_url")
        self.assertEqual(len(session.calls), 1)
        self.assertFalse(session.calls[0][1]["allow_redirects"])

    @patch("overture_discovery.is_public_http_url", return_value=False)
    def test_website_probe_blocks_non_public_url(self, public_url):
        result = probe_website("http://127.0.0.1/")
        self.assertEqual(result["status"], "blocked_non_public_url")
        self.assertEqual(result["detail"], "non_public_url")

    def test_probe_candidates_is_bounded_and_preserves_order(self):
        candidates = [
            {"website_hint": "https://one.example/"},
            {"website_hint": "https://two.example/"},
            {"website_hint": None},
        ]

        def fake_probe(url):
            if "two" in url:
                raise RuntimeError("synthetic probe failure")
            return {
                "status": "reachable_needs_leads_identity_verification",
                "final_url": url,
                "http_status": 200,
                "detail": None,
            }

        results = probe_candidates(candidates, probe=fake_probe, max_workers=2)
        self.assertEqual(results[0]["final_url"], "https://one.example/")
        self.assertEqual(results[1]["status"], "unreachable")
        self.assertEqual(results[1]["detail"], "probe_error:RuntimeError")
        self.assertEqual(results[2]["status"], "not_available")

        with self.assertRaises(ValueError):
            probe_candidates(candidates, probe=fake_probe, max_workers=9)



    def test_vakbedrijven_profile_matches_multiple_local_service_categories(self):
        items = [
            self.feature(fid="roof", name="Van Dijk", category="roofing_contractor", website="https://roof.example/"),
            self.feature(fid="barber", name="Knip", category="barber_shop", website="https://barber.example/"),
            self.feature(fid="mover", name="Sterk", category="moving_company", website="https://mover.example/"),
            self.feature(fid="vet", name="Dierenzorg", category="veterinary_clinic", website="https://vet.example/"),
        ]
        path = self.write_geojsonseq(items)
        try:
            rows = read_candidates(path, keywords=["vakbedrijven"], max_results=20, require_website=True)
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual({row["overture_id"] for row in rows}, {"roof", "barber", "mover", "vet"})

    def test_vakbedrijven_profile_excludes_digital_agencies_and_consultants(self):
        items = [
            self.feature(fid="web", name="Dakdekker Digital", category="web_design_agency", website="https://web.example/"),
            self.feature(fid="marketing", name="Bouw Marketing Bureau", category="marketing_agency", website="https://marketing.example/"),
            self.feature(fid="software", name="Lokaal Softwarebedrijf", category="software_company", website="https://software.example/"),
            self.feature(fid="plumber", name="De Waterman", category="plumber", website="https://plumber.example/"),
        ]
        path = self.write_geojsonseq(items)
        try:
            rows = read_candidates(path, keywords=["vakbedrijven"], max_results=20, require_website=True)
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual([row["overture_id"] for row in rows], ["plumber"])

    def test_specific_dutch_trade_alias_matches_english_taxonomy(self):
        item = self.feature(fid="roofer", name="Jansen", category="home_service",
                            website="https://jansen.example/")
        item["properties"]["taxonomy"] = {
            "primary": "roofing_contractor",
            "hierarchy": ["home_service", "roofing_contractor"],
            "alternates": [],
        }
        path = self.write_geojsonseq([item])
        try:
            rows = read_candidates(path, keywords=["dakdekker"], max_results=10, require_website=True)
        finally:
            path.unlink(missing_ok=True)
        self.assertEqual([row["overture_id"] for row in rows], ["roofer"])


if __name__ == "__main__":
    unittest.main()
