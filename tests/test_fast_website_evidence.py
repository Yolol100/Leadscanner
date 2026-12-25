"""No-network tests for private fast website evidence and exact-email HTTP shortcut."""
import json
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import fast_website_evidence as q
from verify_official_lead import verify_official_site
from test_verified_fill_100 import FakeResponse


def record():
    return {
        "record_key": "Approved:synthetic", "source_tab": "Approved",
        "source_row": "2", "source_sha256": "abc", "company": "Hovenier Amstel",
        "website": "https://voorbeeld.nl/", "email": "info@voorbeeld.nl",
        "branch": "hoveniers"
    }


def verified(**changes):
    result = dict(record(), email_source_url="https://voorbeeld.nl/contact",
                  facts_json="[]", feature_mentions_json="[]",
                  checked_at=datetime.now(timezone.utc).isoformat(),
                  status="verified_with_detail", reason="confirmed")
    result.update(changes)
    return result


class RetiredWebsiteWorkflowTests(unittest.TestCase):
    def test_standalone_recheck_workflow_is_retired(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        self.assertFalse((root / ".github/workflows/fast-website-evidence.yml").exists())
        self.assertTrue((root / "scripts/fast_website_evidence.py").exists())



class SecondPassEvidenceTests(unittest.TestCase):
    def test_cf_decode_and_jsonld(self):
        email = b"info@voorbeeld.nl"
        key = 0x31
        token = bytes([key] + [x ^ key for x in email]).hex()
        html = ('<script type="application/ld+json">'
                '{"@type":"LocalBusiness","postalCode":"1234 AB",'
                '"addressLocality":"Rotterdam"}</script>'
                '<span data-cfemail="' + token + '"></span>')
        text, links = q._second_html(html)
        self.assertIn("info@voorbeeld.nl", text)
        self.assertIn("Rotterdam", text)

    def test_second_pass_selects_only_seen_incomplete(self):
        row = dict(record(), status="verified_lead", first_seen_run="run")
        row["_source_row"] = "2"
        seen = dict(record(), status="needs_manual_check", reason="first_pass_checked", source_tab="LeadHistory")
        with patch.object(q, "_read", side_effect=[
            [list(__import__("registry_readonly").LEAD_HISTORY_HEADERS),
             [row.get(k, "") for k in __import__("registry_readonly").LEAD_HISTORY_HEADERS]],
            [list(q.COLUMNS), [seen.get(k, "") for k in q.COLUMNS]]
        ]):
            selected, _ = q._input_second_pass(Mock())
        self.assertEqual(len(selected), 1)

    def test_second_pass_live_crawl_caps_at_five_same_host_pages(self):
        entry = dict(record(), website="https://voorbeeld.nl/")
        html = "<h1>Hovenier Amstel</h1>" + "".join(
            f'<a href="/contact-{i}">contact</a>' for i in range(10))
        with (
            patch("verify_official_lead._safe_same_site", return_value=True),
            patch("verify_official_lead._same_site_shape",
                  side_effect=lambda url, host: "voorbeeld.nl" in url),
            patch("verify_official_lead._robots_policy", return_value=True),
            patch("verify_official_lead._get", return_value=html),
            patch("verify_official_lead.public_get") as get,
        ):
            get.return_value.status_code = 404
            get.return_value.headers = {}
            pages, blocked = q._second_live_pages(entry, Mock())
        self.assertFalse(blocked)
        self.assertEqual(len(pages), 6)
        self.assertTrue(all("voorbeeld.nl" in url for url, _ in pages))

    def test_second_pass_uses_only_homepage_links(self):
        entry = dict(record(), website="https://voorbeeld.nl/")
        home = ('<h1>Hovenier Amstel</h1>'
                '<a href="/over">Over</a><a href="/contact">Contact</a>'
                '<a href="https://other.example/foreign">Extern</a>')
        visited = []
        def fetch(url, *args, **kwargs):
            visited.append(url)
            return home if url == entry["website"] else "<p>Contactgegevens</p>"

        with (
            patch("verify_official_lead._safe_same_site", return_value=True),
            patch("verify_official_lead._same_site_shape",
                  side_effect=lambda url, host: url.startswith("https://voorbeeld.nl/")),
            patch("verify_official_lead._robots_policy", return_value=True),
            patch("verify_official_lead._get", side_effect=fetch),
            patch("verify_official_lead.public_get",
                  side_effect=AssertionError("no sitemap request allowed")),
        ):
            pages, blocked = q._second_live_pages(entry, Mock())
        self.assertFalse(blocked)
        self.assertEqual(visited, [entry["website"],
                         "https://voorbeeld.nl/contact",
                         "https://voorbeeld.nl/over"])
        self.assertEqual(len(pages), 3)

    def test_second_pass_never_requests_sitemap(self):
        entry = dict(record(), website="https://voorbeeld.nl/")
        class RejectSitemap:
            def get(self, url, **kwargs):
                if "/sitemap.xml" in url:
                    raise AssertionError("unexpected sitemap request")
                return Mock(status_code=200)

        with (
            patch("verify_official_lead._safe_same_site", return_value=True),
            patch("verify_official_lead._robots_policy", return_value=True),
            patch("verify_official_lead._get",
                  return_value="<h1>Hovenier Amstel</h1>"),
            patch("verify_official_lead.public_get",
                  side_effect=AssertionError("no sitemap request allowed")),
        ):
            pages, blocked = q._second_live_pages(entry, RejectSitemap())
        self.assertFalse(blocked)
        self.assertEqual(len(pages), 1)

    def test_second_pass_unreachable_homepage_has_no_archive_fallback(self):
        with (
            patch.object(q, "_second_live_pages", return_value=([], True)),
            patch.object(q.requests, "Session") as session,
        ):
            result = q.inspect_second_pass(record())
        self.assertEqual(result["reason"], "second_pass_no_pages")
        self.assertEqual(result["status"], "needs_manual_check")

    def test_second_pass_unexpected_error_isolated_per_lead(self):
        records = [dict(record(), company=name) for name in
                   ("Een BV", "Twee BV", "Drie BV")]
        def pages(item, session):
            if item["company"] == "Twee BV":
                raise AttributeError("private unexpected failure")
            return [], False

        with patch.object(q, "_second_live_pages", side_effect=pages):
            outcomes = list(map(q.inspect_second_pass, records))
        self.assertEqual(len(outcomes), 3)
        self.assertEqual([x["reason"] for x in outcomes],
                         ["second_pass_no_pages",
                          "second_pass_request_failed",
                          "second_pass_no_pages"])
        self.assertEqual(outcomes[1]["status"], "needs_manual_check")
        self.assertNotIn("private unexpected failure", str(outcomes))


    def test_dominance_layers_and_conflicts(self):
        families = {"restaurants", "horecazaken", "logiesbedrijven",
                    "cateringbedrijven"}
        cases = [
            ('<script type="application/ld+json">{"@type":"Restaurant"}</script>'
             '<main>horeca catering hotel restaurant</main>',
             "restaurants", "dominance:jsonld:Restaurant"),
            ('<title>Restaurant Amstel</title><main>horeca catering hotel restaurant</main>',
             "restaurants", "dominance:title:restaurant"),
            ('<main>restaurant restaurant restaurant horeca catering hotel</main>',
             "restaurants", "dominance:content:restaurants:3"),
            ('<main>restaurant horeca</main>', "", ""),
            ('<footer>restaurant restaurant restaurant</footer>'
             '<main>horeca catering</main>', "", ""),
            ('<script type="application/ld+json">{"@type":"Electrician"}</script>'
             '<h1>Restaurant Amstel</h1><main>horeca catering hotel restaurant</main>',
             "restaurants", "dominance:title:restaurant"),
        ]
        for html, expected, proof in cases:
            with self.subTest(proof=proof, html=html):
                self.assertEqual(q._second_dominant_branch(families, html),
                                 (expected, proof))

    def test_second_pass_restaurant_jsonld_completes_and_preserves_reason(self):
        site = "https://voorbeeld.nl/"
        html = ('<h1>Voorbeeld restaurant</h1>'
                '<script type="application/ld+json">{"@type":"Restaurant"}</script>'
                '<main>restaurant horeca catering hotel 1234 AB Rotterdam '
                'info@voorbeeld.nl</main>')
        pages = q._SecondPages([(site, q._second_html(html)[0])], html)
        entry = dict(record(), website=site, company="Voorbeeld",
                     email="info@voorbeeld.nl", branch="")
        with (
            patch.object(q, "_second_live_pages", return_value=(pages, False)),
            patch("verify_official_lead.identity_words_match", return_value=True),
            patch.object(q, "inspect_verified") as verified,
        ):
            verified.return_value = dict(q._initial_result(entry),
                status="verified_with_detail", plaats="Rotterdam",
                plaats_bron="1234 AB Rotterdam | " + site,
                branch="restaurants",
                reason="official_email_and_local_activity_confirmed")
            outcome = q.inspect_second_pass(entry)
        self.assertEqual(outcome["branch"], "restaurants")
        self.assertTrue(outcome["status"].startswith("verified_"))
        self.assertIn("dominance:jsonld:Restaurant", outcome["reason"])
        self.assertEqual(outcome["_branch_proof"], "dominance:jsonld:Restaurant")
        self.assertEqual(verified.call_args.args[0]["branch"], "restaurants")
        self.assertEqual(q.history_write_rows([outcome],
                         {entry["record_key"]: ""})[0]["reason"], outcome["reason"])

    def test_unmapped_cafe_dominance_remains_partial(self):
        site = "https://voorbeeld.nl/"
        html = ('<script type="application/ld+json">'
                '{"@type":"CafeOrCoffeeShop"}</script>'
                '<main>horeca restaurant 1234 AB Rotterdam info@voorbeeld.nl</main>')
        pages = q._SecondPages([(site, q._second_html(html)[0])], html)
        entry = dict(record(), website=site, company="Voorbeeld",
                     email="info@voorbeeld.nl", branch="")
        with (
            patch.object(q, "_second_live_pages", return_value=(pages, False)),
            patch("verify_official_lead.identity_words_match", return_value=True),
        ):
            result = q.inspect_second_pass(entry)
        self.assertTrue(result["_partial"])
        self.assertEqual(result["_unmapped"], ["horecazaken"])
        self.assertIn("dominance:jsonld:CafeOrCoffeeShop", result["reason"])

    def test_dominance_verified_row_is_complete_for_existing_selector(self):
        entry = dict(record(), status="verified_lead", first_seen_run="run",
                     company="Voorbeeld", website="https://voorbeeld.nl/",
                     email="info@voorbeeld.nl")
        evidence = dict(entry, source_tab="LeadHistory",
                        branch="restaurants", status="verified_with_detail",
                        plaats="Rotterdam",
                        plaats_bron="1234 AB Rotterdam | https://voorbeeld.nl/",
                        reason="official_email_and_local_activity_confirmed|dominance:jsonld:Restaurant")
        self.assertEqual(q.select_history_needs_manual(
            [entry], [evidence], service_map={"restaurants": "restaurant"}), [])


    def test_closed_unreachable_excluded_from_second_pass_scan_and_drafts(self):
        from registry_readonly import LEAD_HISTORY_HEADERS
        import draft_preview
        row = dict(record(), first_seen_run="run", source_url="https://voorbeeld.nl",
                   status="closed_unreachable", recorded_at="2026-12-25",
                   draft_id="")
        history = [list(LEAD_HISTORY_HEADERS),
                   [row.get(k, "") for k in LEAD_HISTORY_HEADERS]]
        evidence = [list(q.COLUMNS), [dict(row, source_tab="LeadHistory",
                    reason="first_pass_checked").get(k, "") for k in q.COLUMNS]]
        with patch.object(q, "_read", side_effect=[history, evidence]):
            selected, _ = q._input_second_pass(Mock())
        self.assertEqual(selected, [])
        self.assertEqual(q.select_history_needs_manual([row], [], limit=500), [])
        self.assertEqual(draft_preview.build_records([row], [])[0], [])

    def test_close_only_no_pages_and_keep_history_fields(self):
        from registry_readonly import LEAD_HISTORY_HEADERS
        def history_row(name):
            row = dict(record(), first_seen_run="run", company=name,
                       source_url="https://voorbeeld.nl", status="verified_lead",
                       recorded_at="2026-12-25", draft_id="")
            return [row.get(k, "") for k in LEAD_HISTORY_HEADERS]
        history = [list(LEAD_HISTORY_HEADERS), history_row("Een BV"),
                   history_row("Twee BV")]
        closed = dict(zip(LEAD_HISTORY_HEADERS, history[1]))
        closed.update(source_row="2", reason="second_pass_no_pages")
        partial = dict(zip(LEAD_HISTORY_HEADERS, history[2]))
        partial.update(source_row="3", reason="second_pass_branch_unproven",
                       _partial=True)
        conn = Mock()
        conn.post.return_value.status_code = 200
        updated = [list(r) for r in history]
        updated[1][5] = "closed_unreachable"
        with patch.object(q, "_read", side_effect=[history, updated]):
            self.assertEqual(q._close_unreachable_history(
                conn, [closed, partial]), 1)
        requests = conn.post.call_args.kwargs["json"]["requests"]
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["updateCells"]["range"]["startRowIndex"], 1)
        self.assertEqual(requests[0]["updateCells"]["rows"][0]["values"][0]
                         ["userEnteredValue"]["stringValue"], "closed_unreachable")

    def test_second_pass_partial_never_writes_proof(self):
        item = dict(record(), record_key="LeadHistory:partial",
                    source_tab="LeadHistory")
        result = dict(item, status="needs_manual_check", reason="second_pass_branch_unproven",
                      _partial=True, plaats="Rotterdam", plaats_bron="fake",
                      email_source_url="https://voorbeeld.nl/contact")
        rows = q.history_write_rows([result], {item["record_key"]: ""})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["plaats"], "")
        self.assertEqual(rows[0]["plaats_bron"], "")
        self.assertEqual(rows[0]["email_source_url"], "")
        self.assertFalse(rows[0]["status"].startswith("verified_"))

    def test_second_pass_does_not_change_first_pass_worker(self):
        self.assertNotEqual(q.inspect, q.inspect_second_pass)
        self.assertNotIn("horecazaken", q._service_branch_map())

class FastOfficialEvidenceTests(unittest.TestCase):
    def test_private_failure_class_is_anonymous_and_does_not_approve(self):
        entry = record()

        def denied(hint, **kwargs):
            self.assertEqual(hint["name_hint"], entry["company"])
            kwargs["diagnostic"]("robots_unavailable")
            return None

        with patch.object(q, "verify_official_site", side_effect=denied):
            outcome = q.inspect(entry)
        self.assertEqual(outcome["status"], "needs_manual_check")
        self.assertEqual(outcome["reason"], "official_robots_unavailable")
        # Identity fields intentionally remain in the PRIVATE record. The
        # added diagnostic must never copy them into a public reason code.
        self.assertNotIn(entry["email"], outcome["reason"])
        self.assertNotIn(entry["company"], outcome["reason"])

    def test_unclassified_verifier_errors_still_reject_without_leaking(self):
        with patch.object(q, "verify_official_site",
                          side_effect=ValueError("private contact detail")):
            outcome = q.inspect(record())
        self.assertEqual(outcome["status"], "needs_manual_check")
        self.assertEqual(outcome["reason"], "bounded_official_site_request_failed")
        self.assertNotIn("private contact detail", json.dumps(outcome))

    def test_only_exact_email_shortcut_skips_contact_page(self):
        hint = {"name_hint": "Schildersbedrijf Amstel",
                "website_hint": "https://voorbeeld.nl/",
                "category_hint": "painter"}
        page = ('<h1>Schildersbedrijf Amstel</h1>'
                '<p>Amstel is een schildersbedrijf.</p>'
                '<a href="/contact">Contact</a>'
                '<a href="mailto:info@voorbeeld.nl">info@voorbeeld.nl</a>')
        client = Mock()
        client.get.side_effect = lambda url, **kw: (
            FakeResponse(status=404) if url.endswith("robots.txt") else FakeResponse(page))
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            result = verify_official_site(hint, session=client,
                                          expected_email="info@voorbeeld.nl")
        self.assertEqual(result["email"], "info@voorbeeld.nl")
        self.assertEqual(client.get.call_count, 2)  # robots + official homepage
        self.assertEqual(result["source_url"], "https://voorbeeld.nl/")

    def test_default_verification_still_checks_contact_page(self):
        hint = {"name_hint": "Schildersbedrijf Amstel",
                "website_hint": "https://voorbeeld.nl/",
                "category_hint": "painter"}
        page = ('<h1>Schildersbedrijf Amstel</h1>'
                '<p>Amstel is een schildersbedrijf.</p>'
                '<a href="/contact">Contact</a>'
                '<a href="mailto:info@voorbeeld.nl">info@voorbeeld.nl</a>')
        client = Mock()
        client.get.side_effect = lambda url, **kw: (
            FakeResponse(status=404) if url.endswith("robots.txt") else FakeResponse(page))
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            result = verify_official_site(hint, session=client)
        self.assertEqual(result["email"], "info@voorbeeld.nl")
        self.assertEqual(client.get.call_count, 3)

    def test_contact_link_takes_priority_over_about_with_same_request_cap(self):
        """A preceding about link must not hide the published contact email."""
        hint = {"name_hint": "Schildersbedrijf Amstel",
                "website_hint": "https://voorbeeld.nl/",
                "category_hint": "painter"}
        home = ('<h1>Schildersbedrijf Amstel</h1>'
                '<p>Amstel doet schilderswerk in 5211 AB.</p>'
                '<a href="/over-ons">Over ons</a>'
                '<a href="/contact/">Contact</a>')
        about = '<p>Wij zijn Schildersbedrijf Amstel.</p>'
        contact = ('<p>Schildersbedrijf Amstel 5211 AB, schilderwerken.</p>'
                   '<a href="mailto:info@voorbeeld.nl">Mail ons</a>'
                   '<p>info@voorbeeld.nl</p>')
        client = Mock()
        urls = []

        def fetch(url, **kwargs):
            urls.append(url)
            if url.endswith("robots.txt"):
                return FakeResponse(status=404)
            if url.endswith("/over-ons"):
                return FakeResponse(about)
            if url.endswith("/contact/"):
                return FakeResponse(contact)
            return FakeResponse(home)

        client.get.side_effect = fetch
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            result = verify_official_site(
                hint, session=client, expected_email="info@voorbeeld.nl",
                collect_evidence=True)
        self.assertEqual(result["email"], "info@voorbeeld.nl")
        self.assertEqual(result["source_url"], "https://voorbeeld.nl/contact/")
        self.assertEqual(len(result["_captured_pages"]), 2)
        self.assertEqual(client.get.call_count, 3)
        self.assertFalse(any(url.endswith("/over-ons") for url in urls))

    def test_exact_unpublished_address_never_replaced_by_other_email(self):
        hint = {"name_hint": "Schildersbedrijf Amstel",
                "website_hint": "https://voorbeeld.nl/",
                "category_hint": "painter"}
        page = ('<h1>Schildersbedrijf Amstel</h1>'
                '<p>Schilderwerken Amstel</p>'
                '<a href="mailto:info@voorbeeld.nl">info@voorbeeld.nl</a>')
        client = Mock()
        client.get.side_effect = lambda url, **kw: (
            FakeResponse(status=404) if url.endswith("robots.txt") else FakeResponse(page))
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            self.assertIsNone(verify_official_site(
                hint, session=client, expected_email="info@anders.nl"))

    def test_disputed_activity_is_never_implied(self):
        self.assertFalse(q._has("Wij serveren geen veganistische gerechten", "veganistische"))
        self.assertTrue(q._has("Groepsmenu en afhaalservice", "groepsmenu"))

    def test_accented_activity_does_not_lose_its_quote(self):
        record_data = dict(record(), branch="horecazaken")
        official = {"email": record_data["email"],
                    "branche_meervoud": "horecazaken",
                    "source_url": record_data["website"]}
        pages = [(record_data["website"],
                  "Welkom bij ons speciaalbier caf\u00e9 in 5211 AB. "
                  "Voorbeeld ontvangt gasten en serveert speciaalbier.")]
        out = q.inspect_verified(record_data, official, pages)
        self.assertEqual(out["status"], "verified_activity_only")
        self.assertEqual(out["reason"],
                         "official_email_and_local_activity_confirmed")
        self.assertIn("caf\u00e9", q._excerpt(pages[0][1], "cafe"))

    def test_accented_negation_still_skips_denied_service(self):
        text = ("Wij bieden geen caf\u00e9. "
                "Meer details komen later beschikbaar. "
                "Bij onze tweede vestiging is een caf\u00e9ruimte geopend.")
        quote = q._excerpt(text, "cafe")
        self.assertIn("caf\u00e9ruimte", quote)
        self.assertNotIn("geen caf\u00e9", quote)
        self.assertEqual(q._excerpt("Wij bieden geen caf\u00e9.", "cafe"), "")

    def test_quote_matches_spacing_and_decomposed_unicode(self):
        self.assertIn("high tea", q._excerpt(
            "Deze zaak verzorgt high   tea op aanvraag.", "high tea"))
        self.assertIn("cafe\u0301", q._excerpt(
            "Op ons terras is een cafe\u0301 gevestigd.", "cafe"))

    def test_locality_and_cross_domain_gates_remain_closed(self):
        row = dict(record(), branch="horecazaken")
        official = {"email": row["email"],
                    "branche_meervoud": "horecazaken",
                    "source_url": row["website"]}
        result = q.inspect_verified(row, official,
            [(row["website"], "Voorbeeld heeft een caf\u00e9 in Nederland.")])
        self.assertEqual(result["reason"], "dutch_locality_not_confirmed")
        changed = dict(row, email="info@anderbedrijf.nl")
        result = q.inspect_verified(changed,
            {**official, "email": changed["email"]},
            [(row["website"], "Voorbeeld heeft een caf\u00e9 in 5211 AB.")])
        self.assertEqual(result["reason"],
                         "cross_domain_email_needs_independent_association")

    def test_quote_never_uses_negated_occurrence_when_later_supported(self):
        """The evidence quote must identify the *affirmative* match, not a denied one."""
        text = ("Wij bieden geen groepsmenu. "
                "Meer informatie staat op onze website. "
                "Ook ontvangen we aanvragen via telefoon en e-mail. "
                "Voor grotere groepen verzorgen we een groepsmenu op aanvraag.")
        found = q._mentions([("https://voorbeeld.nl/aanbod", text)], ("groepsmenu",), 1)
        self.assertEqual(len(found), 1)
        self.assertIn("groepsmenu op aanvraag", found[0]["excerpt"])
        self.assertNotIn("geen groepsmenu", found[0]["excerpt"])

    def test_previously_existing_functions_are_only_mentions(self):
        pages = [("https://voorbeeld.nl/", "Hovenier Amstel 5211 AB "
                  "tuinonderhoud en tuinontwerp, online boeken en offertevragen")]
        official = {"email": "info@voorbeeld.nl", "branche_meervoud": "hoveniers",
                    "source_url": "https://voorbeeld.nl/"}
        out = q.inspect_verified(record(), official, pages)
        self.assertEqual(out["status"], "verified_with_detail")
        signal = json.loads(out["feature_mentions_json"])[0]
        self.assertEqual(signal["certainty"], "text_mention_only")
        self.assertIn("source_url", signal)

    def test_explicit_pedicure_and_group_classes_count_as_local_activity(self):
        # Both are permitted target-industry activities, but require actual
        # direct official-site wording. Neither is inferred from a sector.
        for branch, confirmed, negated in [
            ("schoonheidssalons", "medisch pedicure", "geen pedicure"),
            ("sportscholen", "groepslessen", "geen groepslessen"),
        ]:
            with self.subTest(branch=branch):
                row = dict(record(), branch=branch)
                official = {
                    "email": row["email"], "branche_meervoud": branch,
                    "source_url": row["website"],
                }
                pages = [(row["website"],
                          "Hovenier Amstel in 5211 AB biedt " + confirmed)]
                got = q.inspect_verified(row, official, pages)
                self.assertIn(got["status"],
                              {"verified_activity_only", "verified_with_detail"})
                denied = [(row["website"],
                           "Hovenier Amstel in 5211 AB biedt " + negated)]
                blocked = q.inspect_verified(row, official, denied)
                self.assertEqual(blocked["status"], "needs_manual_check")
                self.assertEqual(blocked["reason"], "activity_not_confirmed")

    def test_concrete_hotel_cafe_and_gym_services_require_official_text(self):
        cases = [
            ("logiesbedrijven", "hotel", "familiekamer"),
            ("horecazaken", "cafe", "brunch"),
            ("sportscholen", "sportschool", "proefles"),
        ]
        for branch, activity, detail in cases:
            with self.subTest(branch=branch):
                company = "Amstel Voorbeeld"
                website = "http://voorbeeld.nl/"
                record_data = dict(record(), company=company, website=website,
                                   branch=branch)
                official = {"email": record_data["email"],
                            "branche_meervoud": branch,
                            "source_url": website + "contact"}
                source = [(website, f"{company} 5211 AB "
                           f"Wij zijn een {activity} en bieden {detail}.")]
                out = q.inspect_verified(record_data, official, source)
                self.assertEqual(out["status"], "verified_with_detail")
                self.assertIn(detail, json.loads(out["facts_json"])[0]["term"])
                unsupported = [(website, f"{company} 5211 AB "
                                f"Wij zijn een {activity}.")]
                missed = q.inspect_verified(record_data, official, unsupported)
                self.assertEqual(missed["status"], "verified_activity_only")
                self.assertEqual(missed["facts_json"], "[]")

    def test_wrong_branch_or_unconfirmed_email_fails_closed(self):
        pages = [("https://voorbeeld.nl/", "Hovenier Amstel 5211 AB tuinonderhoud")]
        self.assertEqual(q.inspect_verified(record(), None, pages)["status"], "needs_manual_check")
        result = q.inspect_verified(record(), {
            "email": "info@voorbeeld.nl", "branche_meervoud": "schilders",
            "source_url": "https://voorbeeld.nl/"}, pages)
        self.assertEqual(result["reason"], "official_identity_email_or_branch_mismatch")

    def test_cross_domain_email_requires_extra_review(self):
        r = record()
        r["email"] = "info@anderbedrijf.nl"
        pages = [("https://voorbeeld.nl/", "Hovenier Amstel 5211 AB tuinonderhoud")]
        result = q.inspect_verified(r, {
            "email": r["email"], "branche_meervoud": "hoveniers",
            "source_url": "https://voorbeeld.nl/contact"}, pages)
        self.assertEqual(result["status"], "needs_manual_check")
        self.assertEqual(result["reason"], "cross_domain_email_needs_independent_association")

    def test_officially_published_cross_domain_email_accepted_only_at_source(self):
        source = "https://voorbeeld.nl/contact"
        r = dict(record(), email="info@secondary.nl")
        official = {
            "email": r["email"], "branche_meervoud": "hoveniers",
            "source_url": source
        }
        pages = [(r["website"], "Hovenier Amstel 5211 AB tuinonderhoud"),
                 (source, "Hovenier Amstel 5211 AB tuinontwerp info@secondary.nl")]
        result = q.inspect_verified(r, official, pages)
        self.assertEqual(result["status"], "verified_with_detail")
        self.assertEqual(result["reason"],
                         "official_email_and_local_activity_confirmed")
        self.assertEqual(result["email_source_url"], source)

        no_publication = [(r["website"],
                          "Hovenier Amstel 5211 AB tuinonderhoud"),
                          (source, "Hovenier Amstel 5211 AB tuinontwerp")]
        blocked = q.inspect_verified(r, official, no_publication)
        self.assertEqual(blocked["status"], "needs_manual_check")
        self.assertEqual(blocked["reason"],
                         "cross_domain_email_needs_independent_association")

        wrong_page = [(r["website"],
                       "Hovenier Amstel 5211 AB tuinonderhoud info@secondary.nl"),
                      (source, "Hovenier Amstel 5211 AB tuinontwerp")]
        mismatch = q.inspect_verified(r, official, wrong_page)
        self.assertEqual(mismatch["status"], "needs_manual_check")

        different_domain = [(r["website"],
                             "Hovenier Amstel 5211 AB tuinonderhoud"),
                            ("https://another.example/contact",
                             "Hovenier Amstel 5211 AB info@secondary.nl")]
        unsafe = q.inspect_verified(r, official, different_domain)
        self.assertEqual(unsafe["status"], "needs_manual_check")

    def test_cross_domain_published_address_does_not_override_identity(self):
        r = dict(record(), email="info@secondary.nl")
        source = "https://voorbeeld.nl/contact"
        pages = [(r["website"], "Hovenier Amstel 5211 AB tuinonderhoud"),
                 (source, "Hovenier Amstel 5211 AB info@secondary.nl")]
        other = q.inspect_verified(r, {
            "email": "info@wrong.nl", "branche_meervoud": "hoveniers",
            "source_url": source}, pages)
        self.assertEqual(other["status"], "needs_manual_check")
        self.assertEqual(other["reason"], "official_identity_email_or_branch_mismatch")

    def test_cross_domain_exact_official_page_publication_is_accepted(self):
        """Never reject an exact business address on the validated official page."""
        r = dict(record(), email="info@anderbedrijf.nl")
        official = {"email": r["email"], "branche_meervoud": "hoveniers",
                    "source_url": "https://voorbeeld.nl/contact"}
        pages = [
            ("https://voorbeeld.nl/", "Hovenier Amstel in 5211 AB, tuinonderhoud"),
            ("https://voorbeeld.nl/contact",
             "Contact Hovenier Amstel, 5211 AB, tuinonderhoud. "
             "Zakelijk: info@anderbedrijf.nl"),
        ]
        got = q.inspect_verified(r, official, pages)
        self.assertEqual(got["status"], "verified_with_detail")
        self.assertEqual(got["reason"], "official_email_and_local_activity_confirmed")
        self.assertEqual(got["email_source_url"], official["source_url"])

    def test_cross_domain_not_proven_by_other_page_or_email_substring(self):
        r = dict(record(), email="info@anderbedrijf.nl")
        official = {"email": r["email"], "branche_meervoud": "hoveniers",
                    "source_url": "https://voorbeeld.nl/contact"}
        allowed_home = ("https://voorbeeld.nl/",
                        "Hovenier Amstel 5211 AB met tuinonderhoud")
        rejected = (
            [allowed_home, ("https://voorbeeld.nl/contact",
                           "Hovenier Amstel 5211 AB doet tuinonderhoud. "
                           "mail: anderinfo@anderbedrijf.nl")],
            [("https://voorbeeld.nl/",
              "Hovenier Amstel 5211 AB doet tuinonderhoud. info@anderbedrijf.nl"),
             ("https://voorbeeld.nl/contact",
              "Hovenier Amstel 5211 AB doet tuinonderhoud.")],
            [allowed_home, ("https://ander-site.nl/contact",
                            "Hovenier Amstel 5211 AB doet tuinonderhoud "
                            "info@anderbedrijf.nl")],
        )
        for pages in rejected:
            with self.subTest(pages=pages):
                got = q.inspect_verified(r, official, pages)
                self.assertEqual(got["status"], "needs_manual_check")
                self.assertEqual(got["reason"],
                                 "cross_domain_email_needs_independent_association")

    def test_cross_domain_never_bypasses_locality_activity_or_email_identity(self):
        r = dict(record(), email="info@anderbedrijf.nl")
        official = {"email": r["email"], "branche_meervoud": "hoveniers",
                    "source_url": "https://voorbeeld.nl/contact"}
        cases = [
            [(official["source_url"],
              "Hovenier Amstel doet tuinonderhoud info@anderbedrijf.nl")],
            [(official["source_url"],
              "Amstel 5211 AB is een horecazaak info@anderbedrijf.nl")],
        ]
        for pages in cases:
            with self.subTest(pages=pages):
                got = q.inspect_verified(r, official, pages)
                self.assertEqual(got["status"], "needs_manual_check")
        wrong = dict(official, email="info@another.example")
        got = q.inspect_verified(r, wrong, [
            (official["source_url"], "Hovenier Amstel 5211 AB tuinonderhoud "
             "info@anderbedrijf.nl"),
        ])
        self.assertEqual(got["reason"], "official_identity_email_or_branch_mismatch")

    def test_unrelated_pages_do_not_count_as_official_proof(self):
        result = q.inspect_verified(record(), {
            "email": "info@voorbeeld.nl", "branche_meervoud": "hoveniers",
            "source_url": "https://voorbeeld.nl/"}, [
                ("https://not-voorbeeld.nl/", "Hovenier Amstel 5211 AB tuinonderhoud")])
        self.assertEqual(result["status"], "needs_manual_check")
        self.assertEqual(result["reason"], "source_pages_not_captured")

    def test_captured_verified_site_does_not_fetch_site_twice(self):
        hint = {"name_hint": "Schildersbedrijf Amstel",
                "website_hint": "https://voorbeeld.nl/",
                "category_hint": "painter"}
        page = ('<h1>Schildersbedrijf Amstel</h1>'
                '<p>Amstel doet schilderswerk in 5211 AB.</p>'
                '<a href="mailto:info@voorbeeld.nl">info@voorbeeld.nl</a>')
        session = Mock()
        session.get.side_effect = lambda url, **kw: (
            FakeResponse(status=404) if url.endswith("robots.txt") else FakeResponse(page))
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            got = verify_official_site(hint, session=session,
                            expected_email="info@voorbeeld.nl", collect_evidence=True)
        self.assertEqual(session.get.call_count, 2)
        self.assertEqual(len(got["_captured_pages"]), 1)
        self.assertIn("schilderswerk", got["_captured_pages"][0][1])
        self.assertEqual(got["email"], "info@voorbeeld.nl")

    def test_history_selection_takes_first_500_in_order_and_excludes_complete_evidence(self):
        history = []
        evidence = []
        complete_indexes = {1, 7, 21, 300, 501}
        for index in range(530):
            row = {
                "first_seen_run": "run-1",
                "company": f"Bedrijf {index:03d}",
                "website": f"https://bedrijf{index:03d}.nl/",
                "email": f"info@bedrijf{index:03d}.nl",
                "source_url": f"https://bedrijf{index:03d}.nl/contact",
                "status": "verified_lead",
                "_source_row": str(index + 2),
            }
            history.append(row)
            if index in complete_indexes:
                evidence.append({
                    "company": row["company"], "website": row["website"],
                    "email": row["email"], "branch": "restaurants",
                    "plaats": "Utrecht", "plaats_bron": "1234 AB Utrecht | https://voorbeeld.nl",
                    "status": "verified_with_detail",
                })
        history.append(dict(history[0], status="draft_queued",
                             company="Niet verified", _source_row="9999"))
        selected = q.select_history_needs_manual(
            history, evidence, limit=500,
            service_map={"restaurants": "restaurant"})
        expected = [row for i, row in enumerate(history[:530])
                    if i not in complete_indexes]
        self.assertEqual(len(selected), 500)
        self.assertEqual(
            [row["company"] for row in selected],
            [row["company"] for row in expected[:500]])
        self.assertFalse(any(row["company"] == "Bedrijf 001"
                             for row in selected))
        self.assertFalse(any(row["company"] == "Bedrijf 501"
                             for row in selected))
        self.assertEqual(selected[0]["source_row"], "2")

    def test_thirteen_new_service_mappings_have_exact_generator_scan_parity(self):
        import draft_preview
        expected = {
            "reparatiebedrijven": "reparatiebedrijf",
            "kappers": "kapper",
            "schoonheidssalons": "schoonheidssalon",
            "woonwinkels": "woonwinkel",
            "fysiotherapiepraktijken": "fysiotherapiepraktijk",
            "autoverzorgingsbedrijven": "autoverzorgingsbedrijf",
            "bakkerijen": "bakkerij",
            "cateringbedrijven": "cateringbedrijf",
            "garages": "garage",
            "optiekzaken": "optiekzaak",
            "schadeherstelbedrijven": "schadeherstelbedrijf",
            "uitvaartbedrijven": "uitvaartbedrijf",
            "wellnessbedrijven": "wellnessbedrijf",
        }
        scan = q._service_branch_map()
        generator = draft_preview.singular_branch_map()
        self.assertEqual(scan, generator)
        for branch, service in expected.items():
            with self.subTest(branch=branch):
                self.assertEqual(scan[branch], service)
                self.assertEqual(generator[branch], service)
        self.assertNotIn("horecazaken", scan)
        self.assertNotIn("horecazaken", generator)

    def test_scan_service_branch_map_has_the_four_generator_mappings(self):
        import draft_preview
        scan_map = q._service_branch_map()
        self.assertEqual(scan_map["logiesbedrijven"], "hotel")
        self.assertEqual(scan_map["sportscholen"], "sportschool")
        self.assertEqual(scan_map["hoveniers"], "hovenier")
        self.assertEqual(scan_map["kozijnenbedrijven"], "kozijnenbedrijf")
        # Too broad to name honestly: stays unmapped on purpose.
        self.assertNotIn("horecazaken", scan_map)
        # Full parity with the generator: no mapping added or removed
        # beyond the same four PR #1931 gave draft_preview.
        self.assertEqual(scan_map, draft_preview.singular_branch_map())

    @staticmethod
    def _history_row(index):
        return {
            "first_seen_run": "run-1",
            "company": f"Bedrijf {index:03d}",
            "website": f"https://bedrijf{index:03d}.nl/",
            "email": f"info@bedrijf{index:03d}.nl",
            "status": "verified_lead",
            "_source_row": str(index + 2),
        }

    @staticmethod
    def _incomplete_evidence(row):
        # Verified on the official site but no proven place: the lead
        # stays incomplete, yet the stored row proves it was checked.
        return {
            "company": row["company"], "website": row["website"],
            "email": row["email"], "branch": "restaurants",
            "plaats": "", "plaats_bron": "",
            "status": "verified_with_detail",
        }

    def test_history_selection_fresh_leads_before_already_checked(self):
        history = [self._history_row(i) for i in range(6)]
        evidence = [self._incomplete_evidence(history[i]) for i in (0, 1, 2)]
        selected = q.select_history_needs_manual(
            history, evidence, limit=4,
            service_map={"restaurants": "restaurant"})
        self.assertEqual(
            [row["company"] for row in selected],
            ["Bedrijf 003", "Bedrijf 004", "Bedrijf 005", "Bedrijf 000"])

    def test_history_selection_next_cohort_slides_after_a_batch(self):
        history = [self._history_row(i) for i in range(6)]
        service_map = {"restaurants": "restaurant"}
        first = q.select_history_needs_manual(
            history, [], limit=3, service_map=service_map)
        self.assertEqual([row["company"] for row in first],
                         ["Bedrijf 000", "Bedrijf 001", "Bedrijf 002"])
        # The batch wrote (incomplete) evidence rows for its cohort.
        evidence = [self._incomplete_evidence(history[i]) for i in (0, 1, 2)]
        second = q.select_history_needs_manual(
            history, evidence, limit=3, service_map=service_map)
        self.assertEqual([row["company"] for row in second],
                         ["Bedrijf 003", "Bedrijf 004", "Bedrijf 005"])
        self.assertNotEqual(
            [row["record_key"] for row in first],
            [row["record_key"] for row in second])

    def test_history_selection_checked_leads_fill_when_fresh_runs_out(self):
        history = [self._history_row(i) for i in range(4)]
        evidence = [self._incomplete_evidence(history[i]) for i in (0, 1, 2)]
        selected = q.select_history_needs_manual(
            history, evidence, limit=4,
            service_map={"restaurants": "restaurant"})
        # Only Bedrijf 003 is fresh; the checked leads stay reachable
        # behind it in register order — no hard exclusion.
        self.assertEqual(
            [row["company"] for row in selected],
            ["Bedrijf 003", "Bedrijf 000", "Bedrijf 001", "Bedrijf 002"])

    def test_history_input_reads_leadhistory_and_evidence_not_approved(self):
        from registry_readonly import LEAD_HISTORY_HEADERS
        history_values = [list(LEAD_HISTORY_HEADERS)]
        for index in range(501):
            row = {
                "first_seen_run": "run", "company": f"Lead {index:03d}",
                "website": f"https://lead{index:03d}.nl/",
                "email": f"info@lead{index:03d}.nl",
                "source_url": f"https://lead{index:03d}.nl/contact",
                "status": "verified_lead", "draft_id": "",
                "recorded_at": "2026-12-24T00:00:00Z",
            }
            history_values.append([row.get(key, "") for key in LEAD_HISTORY_HEADERS])
        evidence_values = [list(q.COLUMNS)]
        with patch.object(q, "_read",
                          side_effect=[history_values, evidence_values]) as read:
            with patch.object(q, "_service_branch_map", return_value={}):
                selected, snapshot = q._input(
                    Mock(), q.HISTORY_NEEDS_MANUAL_SOURCE, 1)
        self.assertEqual(len(selected), 500)
        self.assertEqual(selected[0]["company"], "Lead 000")
        self.assertEqual(selected[-1]["company"], "Lead 499")
        self.assertTrue(snapshot)
        self.assertEqual([call.args[1] for call in read.call_args_list], [
            "LeadHistory!A1:H3000", "WebsiteEvidence!A1:P2200"])

    def test_history_selector_requires_verified_complete_place_and_service(self):
        history = [{
            "first_seen_run": "run", "company": "Voorbeeld BV",
            "website": "https://voorbeeld.nl/", "email": "info@voorbeeld.nl",
            "status": "verified_lead", "_source_row": "2"}]
        incomplete_place = {
            "company": "Voorbeeld BV", "website": "https://voorbeeld.nl/",
            "email": "info@voorbeeld.nl", "branch": "restaurants",
            "plaats": "Utrecht", "plaats_bron": "",
            "status": "verified_with_detail"}
        selected = q.select_history_needs_manual(
            history, [incomplete_place],
            service_map={"restaurants": "restaurant"})
        self.assertEqual(len(selected), 1)
        complete = dict(incomplete_place, plaats_bron="1234 AB Utrecht | https://voorbeeld.nl")
        self.assertEqual(q.select_history_needs_manual(
            history, [complete],
            service_map={"restaurants": "restaurant"}), [])
        unsupported = dict(complete, branch="unknown")
        self.assertEqual(len(q.select_history_needs_manual(
            history, [unsupported], service_map={"restaurants": "restaurant"})), 1)

    def test_history_evidence_run_writes_verified_results_and_proof_free_markers(self):
        first = dict(record(), record_key="LeadHistory:one",
                     source_tab="LeadHistory", source_row="2")
        second = dict(record(), company="Geen bewijs BV",
                      record_key="LeadHistory:two", source_tab="LeadHistory",
                      source_row="3")
        good = verified(**first)
        failed = q._initial_result(second)
        same_input = ([first, second], "stable-snapshot")
        with patch.object(q, "_input", side_effect=[same_input, same_input]):
            with patch.object(q, "_cache_id", return_value=(123, True)):
                with patch.object(q, "_cache", return_value={}):
                    with patch.object(q, "_persist") as persist:
                        result = q.run(
                            q.HISTORY_NEEDS_MANUAL_SOURCE, conn=Mock(),
                            worker=lambda row: good if row["company"] == first["company"] else failed)
        persist.assert_called_once()
        written = persist.call_args.args[3] if len(persist.call_args.args) > 3 else persist.call_args.args[-1]
        # The verified result is stored unchanged; the unverified check is
        # stored as a marker so the selection window can slide past it.
        self.assertEqual(len(written), 2)
        self.assertEqual(written[0]["record_key"], "LeadHistory:one")
        self.assertEqual(written[0]["status"], "verified_with_detail")
        marker = written[1]
        self.assertEqual(marker["record_key"], "LeadHistory:two")
        self.assertEqual(marker["status"], "needs_manual_check")
        self.assertEqual(marker["branch"], second["branch"])
        self.assertEqual(marker["plaats"], "")
        self.assertEqual(marker["plaats_bron"], "")
        self.assertEqual(marker["facts_json"], "[]")
        self.assertEqual(marker["feature_mentions_json"], "[]")
        self.assertEqual(marker["email_source_url"], "")
        self.assertNotIn("_observatie_diag", marker)
        self.assertNotIn("_check_duration_ms", marker)
        self.assertEqual(result["requested"], 2)
        self.assertEqual(result["evidence_written"], 1)
        self.assertEqual(result["markers_written"], 1)
        self.assertEqual(result["not_written_unproven"], 0)
        self.assertEqual(result["emails_sent"], 0)
        self.assertEqual(result["mailbox_writes"], 0)

    def test_history_marker_moves_lead_behind_fresh_leads(self):
        history = [self._history_row(i) for i in range(4)]
        candidate = {
            "record_key": "LeadHistory:synthetic", "source_tab": "LeadHistory",
            "source_row": "2", "source_sha256": "abc",
            "company": history[0]["company"], "website": history[0]["website"],
            "email": history[0]["email"], "branch": "restaurants",
        }
        marker = q._checked_marker(q._initial_result(candidate), "restaurants")
        selected = q.select_history_needs_manual(
            history, [marker], limit=4,
            service_map={"restaurants": "restaurant"})
        # Bedrijf 000 was checked and did not verify: it queues behind
        # every never-checked lead instead of blocking the window front.
        self.assertEqual(
            [row["company"] for row in selected],
            ["Bedrijf 001", "Bedrijf 002", "Bedrijf 003", "Bedrijf 000"])

    def test_history_marker_lead_can_still_verify_and_complete_later(self):
        history = [self._history_row(0)]
        marker = {
            "company": history[0]["company"], "website": history[0]["website"],
            "email": history[0]["email"], "branch": "restaurants",
            "plaats": "", "plaats_bron": "", "status": "needs_manual_check",
        }
        service_map = {"restaurants": "restaurant"}
        # Marker only: still incomplete, still selectable (no exclusion).
        self.assertEqual(len(q.select_history_needs_manual(
            history, [marker], service_map=service_map)), 1)
        # A later verified row with the same record_key replaces the
        # marker in the cache, and the lead completes and drops out.
        stored_marker = dict(
            marker, record_key="LeadHistory:one", source_tab="LeadHistory",
            source_row="2", source_sha256="abc", facts_json="[]",
            feature_mentions_json="[]", email_source_url="",
            checked_at="2026-12-25T00:00:00+00:00", reason="unconfirmed")
        completed = dict(
            stored_marker, status="verified_with_detail",
            plaats="Utrecht",
            plaats_bron="1234 AB Utrecht | https://voorbeeld.nl")
        retained = q._cache_rows_after_retention(
            {stored_marker["record_key"]: stored_marker}, [completed])
        self.assertEqual(
            retained["LeadHistory:one"]["status"], "verified_with_detail")
        self.assertEqual(q.select_history_needs_manual(
            history, [completed], service_map=service_map), [])

    def test_history_marker_never_counts_as_complete_or_generator_evidence(self):
        import draft_preview
        history = [self._history_row(0)]
        # Even with a mapped branch, a marker carries no proven place, so
        # the scan-side completeness count is unchanged: the lead stays
        # in the cohort instead of dropping out as "complete".
        marker = {
            "company": history[0]["company"], "website": history[0]["website"],
            "email": history[0]["email"], "branch": "restaurants",
            "plaats": "", "plaats_bron": "", "status": "needs_manual_check",
        }
        self.assertEqual(len(q.select_history_needs_manual(
            history, [marker],
            service_map={"restaurants": "restaurant"})), 1)
        # The generator only indexes verified_ evidence rows; a marker
        # row is invisible to it and can never support a draft.
        self.assertEqual(draft_preview._verified_evidence_index([marker]), {})

    def test_cache_retention_evicts_oldest_markers_before_failing(self):
        def marker(index, tab="LeadHistory"):
            return dict(
                record(), record_key=f"{tab}:marker{index:04d}",
                source_tab=tab, status="needs_manual_check",
                checked_at=f"2026-12-{1 + index // 24:02d}T{index % 24:02d}:00:00+00:00")
        existing = {f"LeadHistory:marker{i:04d}": marker(i)
                    for i in range(q.MAX_RECORDS - 1)}
        review_marker = marker(0, tab="Review450")
        existing[review_marker["record_key"]] = review_marker
        proof = verified(record_key="LeadHistory:proof",
                         source_tab="LeadHistory")
        existing[proof["record_key"]] = proof
        current = verified(record_key="LeadHistory:current",
                           source_tab="LeadHistory")
        retained = q._cache_rows_after_retention(existing, [current])
        self.assertLessEqual(len(retained), q.MAX_RECORDS)
        # Verified evidence and other sources' rows are never evicted;
        # the oldest LeadHistory markers make room instead.
        self.assertIn("LeadHistory:proof", retained)
        self.assertIn("LeadHistory:current", retained)
        self.assertIn("Review450:marker0000", retained)
        self.assertNotIn("LeadHistory:marker0000", retained)
        newest = f"LeadHistory:marker{q.MAX_RECORDS - 2:04d}"
        self.assertIn(newest, retained)

    def test_unknown_branch_is_discovered_only_from_unique_official_site_proof(self):
        hint = {"name_hint": "Restaurant Amstel",
                "website_hint": "https://voorbeeld.nl/",
                "category_hint": ""}
        page = ('<h1>Restaurant Amstel</h1>'
                '<p>Restaurant Amstel serveert lunch in 1234 AB Utrecht.</p>'
                '<a href="mailto:info@voorbeeld.nl">info@voorbeeld.nl</a>')
        client = Mock()
        client.get.side_effect = lambda url, **kw: (
            FakeResponse(status=404) if url.endswith("robots.txt")
            else FakeResponse(page))
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            result = verify_official_site(
                hint, session=client, expected_email="info@voorbeeld.nl",
                collect_evidence=True, allow_branch_discovery=True)
        self.assertEqual(result["branche_meervoud"], "restaurants")
        self.assertEqual(result["email"], "info@voorbeeld.nl")

    def test_unknown_branch_with_ambiguous_official_activity_is_rejected(self):
        hint = {"name_hint": "Restaurant Amstel",
                "website_hint": "https://voorbeeld.nl/",
                "category_hint": ""}
        page = ('<h1>Restaurant Amstel</h1>'
                '<p>Restaurant en cafe in 1234 AB Utrecht.</p>'
                '<a href="mailto:info@voorbeeld.nl">info@voorbeeld.nl</a>')
        client = Mock()
        client.get.side_effect = lambda url, **kw: (
            FakeResponse(status=404) if url.endswith("robots.txt")
            else FakeResponse(page))
        reasons = []
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            result = verify_official_site(
                hint, session=client, expected_email="info@voorbeeld.nl",
                collect_evidence=True, diagnostic=reasons.append,
                allow_branch_discovery=True)
        self.assertIsNone(result)
        self.assertIn("homepage_branch_ambiguous_or_unconfirmed", reasons)

    def test_batch_headers_and_missing_rows_block(self):
        vals = [list(q.APPROVED_COLUMNS),
                ["1","Hovenier Amstel","https://voorbeeld.nl/","info@voorbeeld.nl",
                 "https://voorbeeld.nl/contact","1","hoveniers","Goedendag,",
                 "verified_website_and_email"]]
        with patch.object(q,"_read",return_value=vals):
            got,_=q._input(Mock(),"Approved",1)
        self.assertEqual(got[0]["company"], "Hovenier Amstel")
        with patch.object(q,"_read",return_value=[["corrupt"]]):
            with self.assertRaisesRegex(RuntimeError,"headers"):
                q._input(Mock(),"Approved",1)

    def test_cache_ttl_and_changed_source_force_new_read(self):
        inp=[record()]
        recent=verified()
        with patch.object(q,"_input",return_value=(inp,"hash")), \
             patch.object(q,"_cache_id",return_value=(123,False)), \
             patch.object(q,"_cache",return_value={recent["record_key"]:recent}), \
             patch.object(q,"_cache_header_legacy",return_value=False), \
             patch.object(q,"_persist") as writes:
            result=q.run("Approved",1,conn=Mock(),
                         worker=lambda _:self.fail("should use cached entry"))
        self.assertEqual(result["reused_recent"],1)
        self.assertEqual(result["website_checks"],0)
        writes.assert_not_called()

    def test_changed_private_input_aborts_before_write(self):
        with patch.object(q,"_input",side_effect=[([record()],"before"),([record()],"after")]), \
             patch.object(q,"_cache_id",return_value=(123,True)), \
             patch.object(q,"_persist") as writes:
            with self.assertRaisesRegex(RuntimeError,"changed"):
                q.run("Approved",1,conn=Mock(),worker=lambda _:verified())
        writes.assert_not_called()

    def test_multiple_records_use_parallel_bounded_workers(self):
        from threading import Lock
        lock=Lock()
        concurrent=[0,0]
        def worker(r):
            with lock:
                concurrent[0]+=1
                concurrent[1]=max(concurrent[0],concurrent[1])
            time.sleep(0.008)
            with lock:
                concurrent[0]-=1
            return verified(record_key=r["record_key"])
        rows=[dict(record(),record_key=f"Approved:test-{i}") for i in range(24)]
        with patch.object(q,"_input",return_value=(rows,"hash")), \
             patch.object(q,"_cache_id",return_value=(123,True)), \
             patch.object(q,"_persist"):
            r=q.run("Approved",conn=Mock(),worker=worker)
        self.assertEqual(r["website_checks"],24)
        self.assertGreater(concurrent[1],1)
        self.assertLessEqual(concurrent[1],q.MAX_WORKERS)
        self.assertEqual(r["emails_sent"],0)
        self.assertEqual(r["mailbox_writes"],0)

    def test_google_values_get_missing_values_on_blank_cache_is_valid_empty(self):
        # A valid 200 response on an EMPTY Google Sheet omits "values".
        # Calling _cache via a mocked _read hides this real integration failure.
        client = Mock()
        client.get.return_value.status_code = 200
        client.get.return_value.json.return_value = {
            "range": "WebsiteEvidence!A1:N1000", "majorDimension": "ROWS"}
        self.assertEqual(q._read(client, "WebsiteEvidence!A1:N1000"), [])
        self.assertEqual(q._cache(client), {})
        with patch.object(q, "_read", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "evidence_source_headers_changed"):
                q._input(client, "Approved", 1)

    def test_interrupted_new_sheet_resumes_without_trusting_empty_data(self):
        with patch.object(q, "_read", return_value=[]):
            self.assertEqual(q._cache(Mock()), {})

    def test_one_pass_preverified_write_reuses_existing_pages_without_network(self):
        row = record()
        row["source_sha256"] = q._digest([
            row["company"], row["website"], row["email"], row["branch"]])
        site = {"company": row["company"], "website": row["website"],
                "email": row["email"], "branche_meervoud": row["branch"],
                "source_url": row["website"],
                "_captured_pages": [(row["website"],
                    "Hovenier Amstel 5211 AB tuinonderhoud en tuinontwerp")]}
        with patch.object(q, "_input", return_value=([row], "sha")) as read, \
             patch.object(q, "_cache_id", return_value=(123, True)), \
             patch.object(q, "_persist") as saved, \
             patch.object(q.requests, "Session") as session:
            output = q.store_preverified_approved([site], conn=Mock())
        self.assertEqual(output["source_rows"], 1)
        self.assertEqual(output["captured_without_refetch"], 1)
        self.assertEqual(output["verified_with_detail"], 1)
        self.assertEqual(read.call_count, 2)
        session.assert_not_called()
        self.assertEqual(saved.call_args.args[3][0]["status"], "verified_with_detail")

    def test_one_pass_input_snapshot_drift_blocks_private_write(self):
        row = record()
        row["source_sha256"] = q._digest([
            row["company"], row["website"], row["email"], row["branch"]])
        site = {"company": row["company"], "website": row["website"],
                "email": row["email"], "branche_meervoud": row["branch"],
                "source_url": row["website"], "_captured_pages": [
                    (row["website"], "Hovenier Amstel 5211 AB tuinontwerp")]}
        with patch.object(q, "_input", side_effect=[([row], "old"),
                                                   ([row], "modified")]), \
             patch.object(q, "_persist") as saved:
            with self.assertRaisesRegex(RuntimeError, "changed_during_review"):
                q.store_preverified_approved([site], conn=Mock())
        saved.assert_not_called()

    def test_one_pass_missing_original_pages_blocks(self):
        row = record()
        site = {"company": row["company"], "website": row["website"],
                "email": row["email"], "branche_meervoud": row["branch"],
                "source_url": row["website"]}
        with patch.object(q, "_input", return_value=([row], "sha")), \
             patch.object(q, "_persist") as saved:
            with self.assertRaisesRegex(RuntimeError, "pages_missing"):
                q.store_preverified_approved([site], conn=Mock())
        saved.assert_not_called()

    def test_automatic_capture_is_off_for_legacy_verifier_users(self):
        hint = {"name_hint": "Schildersbedrijf Amstel",
                "website_hint": "https://voorbeeld.nl/",
                "category_hint": "painter"}
        html = ('<h1>Schildersbedrijf Amstel</h1>'
                '<p>Amstel is een schildersbedrijf 5211 AB.</p>'
                '<a href="mailto:info@voorbeeld.nl">info@voorbeeld.nl</a>')
        client = Mock()
        client.get.side_effect = lambda url, **kw: (
            FakeResponse(status=404) if url.endswith("robots.txt")
            else FakeResponse(html))
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            got = verify_official_site(hint, session=client,
                                        expected_email="info@voorbeeld.nl")
        self.assertNotIn("_captured_pages", got)

    def test_http_robots_redirect_to_same_site_https_preserves_verification(self):
        hint = {"name_hint": "Schildersbedrijf Amstel",
                "website_hint": "http://voorbeeld.nl/",
                "category_hint": "painter"}
        html = ('<h1>Schildersbedrijf Amstel</h1>'
                '<p>Amstel is een schildersbedrijf in 5211 AB.</p>'
                '<a href="mailto:info@voorbeeld.nl">info@voorbeeld.nl</a>')
        client = Mock()

        def site_get(url, **kw):
            if url == "http://voorbeeld.nl/robots.txt":
                response = FakeResponse(status=301)
                response.headers["Location"] = "https://voorbeeld.nl/robots.txt"
                return response
            if url == "https://voorbeeld.nl/robots.txt":
                return FakeResponse("User-agent: *\nDisallow:\n")
            if url == "http://voorbeeld.nl/":
                response = FakeResponse(status=301)
                response.headers["Location"] = "https://voorbeeld.nl/"
                return response
            if url == "https://voorbeeld.nl/":
                return FakeResponse(html)
            raise AssertionError("unexpected request")

        client.get.side_effect = site_get
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            got = verify_official_site(hint, session=client,
                expected_email="info@voorbeeld.nl", collect_evidence=True)
        self.assertIsNotNone(got)
        self.assertEqual(got["email"], "info@voorbeeld.nl")
        self.assertEqual(client.get.call_count, 4)
        self.assertTrue(all(not c.kwargs.get("allow_redirects") for c in client.get.call_args_list))

    def test_robots_redirect_to_different_domain_is_rejected(self):
        import verify_official_lead as verifier
        client = Mock()
        response = FakeResponse(status=302)
        response.headers["Location"] = "https://anders.nl/robots.txt"
        client.get.return_value = response
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            self.assertIsNone(verifier._robots_policy("http://voorbeeld.nl/", client))
        self.assertEqual(client.get.call_count, 1)

    def test_robots_https_redirect_to_homepage_is_rejected(self):
        import verify_official_lead as verifier
        client = Mock()
        response = FakeResponse(status=301)
        response.headers["Location"] = "https://voorbeeld.nl/"
        client.get.return_value = response
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            self.assertIsNone(verifier._robots_policy("http://voorbeeld.nl/", client))
        self.assertEqual(client.get.call_count, 1)

    def test_large_robots_policy_is_bounded_before_site_fetch(self):
        import verify_official_lead as verifier
        malicious = FakeResponse("x" * 150000)
        client = Mock()
        client.get.return_value = malicious
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            self.assertIsNone(verifier._robots_policy("https://voorbeeld.nl/", client))
        self.assertEqual(client.get.call_count, 1)
        self.assertTrue(client.get.call_args.kwargs["stream"])

    def test_evidence_captures_contact_locality_only_when_homepage_lacks_it(self):
        hint = {"name_hint": "Hovenier Amstel",
                "website_hint": "https://voorbeeld.nl/",
                "category_hint": "landscaper"}
        homepage = ('<h1>Hovenier Amstel</h1><p>tuinonderhoud en tuinontwerp</p>'
                    '<a href="/contact">Contact</a>'
                    '<a href="mailto:info@voorbeeld.nl">info@voorbeeld.nl</a>')
        contact = '<h2>Hovenier Amstel</h2><p>5211 AB Den Bosch</p>'
        client = Mock()
        def site_get(url, **kw):
            if url.endswith("robots.txt"):
                return FakeResponse(status=404)
            return FakeResponse(contact if url.endswith("/contact") else homepage)
        client.get.side_effect = site_get
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            official = verify_official_site(hint, session=client,
                expected_email="info@voorbeeld.nl", collect_evidence=True)
        self.assertEqual(client.get.call_count, 3)
        self.assertEqual(len(official["_captured_pages"]), 2)
        candidate = dict(record(), company="Hovenier Amstel", branch="hoveniers")
        detail = q.inspect_verified(candidate, official, official["_captured_pages"])
        self.assertEqual(detail["status"], "verified_with_detail")

    def test_scheduled_discovery_has_no_site_check_cap_and_keeps_empty_approved(self):
        import verified_fill
        result = {"approved": [], "complete": False,
                  "counts": {"sites_checked": 240, "approved": 0},
                  "timings": {"total_s": 0.01},
                  "emails_sent": 0, "mailbox_writes": 0}
        from contextlib import redirect_stdout
        from io import StringIO
        with patch.dict("os.environ", {"GITHUB_EVENT_NAME": "schedule",
                                       "REGION": "auto", "KEYWORDS": "vakbedrijven",
                                       "RADIUS": "25",
                                       "LEAD_CAMPAIGN_SINCE_UTC": "2024-01-01T00:00:00Z",
                                       "LEAD_CAMPAIGN_GOAL": "100"}), \
             patch("lead_campaign_counter.remaining", return_value=100), \
             patch.object(verified_fill, "fill_verified", return_value=result) as discover, \
             patch("approved_handoff.store_approved") as store, \
             redirect_stdout(StringIO()) as output:
            code = verified_fill.main()
        self.assertEqual(code, 0)  # bounded PARTIAL is processed without a CI error
        self.assertNotIn("max_site_checks", discover.call_args.kwargs)
        store.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())["approved_stored_privately"], 0)
        self.assertEqual(json.loads(output.getvalue())["status"], "partial")

    def test_active_discovery_has_no_mailbox_transport(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        ci = (root / ".github/workflows/fresh-leads.yml").read_text()
        active = (root / ".github/workflows/leads-chat-command.yml").read_text()
        command = (root / "scripts/leads_chat_command.py").read_text()
        self.assertFalse((root / ".github/workflows/fast-website-evidence.yml").exists())
        self.assertNotIn("  workflow_dispatch:", ci)
        self.assertIn("LEAD_CAMPAIGN_GOAL=str(goal)", command)
        self.assertIn("LEAD_CAMPAIGN_SINCE_UTC=created.isoformat()", command)
        self.assertIn("github.event.comment.user.login == 'Yolol100'", active)
        for body in (ci, active, command):
            self.assertNotIn("  schedule:", body)
            self.assertNotIn("OUTREACH_MAIL_PASSWORD", body)
            self.assertNotIn("smtp", body.lower())
            self.assertNotIn("  auto_first_drafts:", body)

    def test_cache_retention_preserves_review450_and_current_batch(self):
        old = verified(checked_at="2025-01-01T00:00:00+00:00")
        history = dict(old, record_key="Review450:history", source_tab="Review450")
        unused = dict(old, record_key="Approved:stale")
        current = verified(record_key="Approved:new", source_sha256="new")
        retained = q._cache_rows_after_retention({
            history["record_key"]: history, unused["record_key"]: unused,
        }, [current])
        self.assertIn("Review450:history", retained)
        self.assertIn("Approved:new", retained)
        self.assertNotIn("Approved:stale", retained)

    def test_expired_trailing_cache_rows_are_cleared_exactly(self):
        old = verified(record_key="Approved:stale",
                       checked_at="2025-01-01T00:00:00+00:00")
        fresh = verified(record_key="Approved:new")
        expected = [list(q.COLUMNS), [str(fresh.get(k, "")) for k in q.COLUMNS]]
        conn = Mock()
        conn.post.return_value.status_code = 200
        conn.get.return_value.status_code = 200
        conn.get.return_value.json.return_value = {"sheets": [
            {"properties": {"sheetId": 345, "gridProperties": {
                "columnCount": len(q.COLUMNS)}}}]}
        with patch.object(q, "_read", return_value=expected) as read:
            q._persist(conn, 345, {old["record_key"]: old}, [fresh])
        request = conn.post.call_args.kwargs["json"]["requests"][0]["updateCells"]
        self.assertEqual(request["range"]["endRowIndex"], 2)
        read.assert_called_once()

    def test_oauth_refresh_failure_is_anonymous_and_blocks(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from google.auth.exceptions import RefreshError
        captured = StringIO()
        with patch("sys.argv", ["evidence.py", "--source", "Approved", "--force"]), \
             patch.object(q, "run", side_effect=RefreshError(
                 "invalid_grant client_email=example-secret@example.invalid")
                          ) as runner, redirect_stdout(captured):
            with self.assertRaises(SystemExit) as error:
                q.main()
        self.assertEqual(error.exception.code, 2)
        runner.assert_called_once_with("Approved", 1, force=True)
        self.assertEqual(json.loads(captured.getvalue()), {
            "status": "blocked", "reason": "google_service_account_auth_failed"})
        self.assertNotIn("example-secret", captured.getvalue())
        self.assertNotIn("invalid_grant", captured.getvalue())

    def test_other_source_errors_are_not_mislabeled_as_google_auth(self):
        from contextlib import redirect_stdout
        from io import StringIO
        captured = StringIO()
        with patch("sys.argv", ["evidence.py", "--source", "Approved"]), \
             patch.object(q, "run", side_effect=RuntimeError(
                 "evidence_source_changed_during_scan")), redirect_stdout(captured):
            with self.assertRaisesRegex(RuntimeError, "source_changed"):
                q.main()
        self.assertEqual(captured.getvalue(), "")

    def test_healthy_evidence_cli_output_is_unchanged(self):
        from contextlib import redirect_stdout
        from io import StringIO
        captured = StringIO()
        result = {"requested": 57, "website_checks": 57,
                  "reused_recent": 0, "verified": 49,
                  "needs_manual_check": 8, "emails_sent": 0,
                  "mailbox_writes": 0}
        with patch("sys.argv", ["evidence.py", "--source", "Approved"]), \
             patch.object(q, "run", return_value=result) as runner, \
             redirect_stdout(captured):
            q.main()
        runner.assert_called_once_with("Approved", 1, force=False)
        self.assertEqual(json.loads(captured.getvalue()), result)

    def test_final_readback_mismatch_blocks(self):
        client=Mock()
        client.post.return_value.status_code=200
        client.get.return_value.status_code=200
        client.get.return_value.json.return_value={"sheets":[
            {"properties":{"sheetId":125,"gridProperties":{
                "columnCount":len(q.COLUMNS)}}}]}
        with patch.object(q,"_read",return_value=[["wrong"]]):
            with self.assertRaisesRegex(RuntimeError,"readback"):
                q._persist(client,125,{},[verified()])


if __name__=="__main__":
    unittest.main()
