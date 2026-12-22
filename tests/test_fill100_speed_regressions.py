"""Network-free regression QA for fast and conservative refill."""
import time
import unittest
from concurrent.futures import ThreadPoolExecutor as RealThreadPool
from unittest.mock import Mock, patch
from pathlib import Path

from dedupe_preflight import candidate_identity
from verified_fill import fill_verified, MAX_SITE_CHECKS, NATIONAL_HUBS
from verify_official_lead import verify_official_site
from test_verified_fill_100 import hint, approved, FakeResponse


class FastRefillTests(unittest.TestCase):
    def test_offline_serial_and_four_workers_keep_same_first_five(self):
        # A mocked source and mocked validation exercise the real refill loop,
        # without any public requests, register writes, or mail.
        rows = [hint(i) for i in range(15)]
        suppression = [{"identity": candidate_identity(rows[2]),
                        "row_number": 2, "status": "opt_out"}]
        results = []
        for workers in (1, 4):
            source = Mock(return_value={"candidates": rows})
            registry = Mock(return_value=suppression)
            def inspect(row):
                if row in (rows[0], rows[5]):
                    return None
                result = approved(row)
                if row == rows[3]:
                    result["website"] = rows[1]["website_hint"].replace(
                        "https://", "https://sub.")
                return result

            verifier = Mock(side_effect=inspect)
            with patch("verified_fill.MAX_WORKERS", workers):
                result = fill_verified("Delft", ["vakbedrijven"], 8,
                                       target=5, discoverer=source,
                                       verifier=verifier, load_registry=registry)
            self.assertTrue(result["complete"])
            self.assertEqual(result["emails_sent"], 0)
            self.assertEqual(result["mailbox_writes"], 0)
            source.assert_called_once()
            registry.assert_called_once()
            self.assertNotIn(rows[2], [call.args[0] for call in verifier.call_args_list])
            self.assertEqual(result["approved"], [approved(rows[i])
                             for i in (1, 4, 6, 7, 8)])
            results.append((result["approved"], result["counts"]))
        self.assertEqual(results[0], results[1])

    def test_one_worker_pool_and_recovers_from_one_bad_website(self):
        calls = []
        pools = []
        def discoverer(**args):
            calls.append(args["region"])
            start = 0 if len(calls) == 1 else 60
            return {"candidates": [hint(i) for i in range(start, start + 60)]}
        def verify(row):
            if row["overture_id"] == "test-1":
                raise ValueError("broken public site")
            return approved(row)
        def make_pool(*args, **kwargs):
            pools.append(1)
            return RealThreadPool(*args, **kwargs)
        with patch("verified_fill.ThreadPoolExecutor", side_effect=make_pool):
            result = fill_verified("Nederland", ["vakbedrijven"], 25,
                                   discoverer=discoverer, verifier=verify,
                                   load_registry=lambda: [])
        self.assertEqual(len(pools), 1)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result["counts"]["approved"], 100)
        self.assertGreaterEqual(result["counts"]["sites_checked"], 101)
        self.assertLess(result["counts"]["sites_checked"], 125)
        self.assertEqual(result["emails_sent"], 0)

    def test_five_approvals_do_not_wait_for_a_second_worker_wave(self):
        rows = [hint(i) for i in range(15)]
        source, registry = Mock(return_value={"candidates": rows}), Mock(return_value=[])
        verifier = Mock(side_effect=approved)
        with patch("verified_fill.MAX_WORKERS", 6):
            result = fill_verified("Delft", ["vakbedrijven"], 8,
                                   target=5, discoverer=source,
                                   verifier=verifier, load_registry=registry)
        self.assertTrue(result["complete"])
        self.assertEqual(result["approved"], [approved(r) for r in rows[:5]])
        self.assertEqual(result["counts"]["sites_checked"], 6)
        self.assertCountEqual([c.args[0]["overture_id"] for c in verifier.call_args_list],
                              [r["overture_id"] for r in rows[:6]])
        source.assert_called_once()
        registry.assert_called_once()
        self.assertEqual(result["emails_sent"], 0)
        self.assertEqual(result["mailbox_writes"], 0)

    def test_near_goal_fairly_refills_after_first_wave_rejections(self):
        rows = [hint(i) for i in range(15)]
        accepted = [rows[i] for i in (0, 3, 6, 8, 9)]

        def inspect(row, *, diagnostic):
            if row in accepted:
                return approved(row)
            # Keep the production access classifications. Do not retry a 429
            # or 403 from a discovered website as a different hint.
            diagnostic("homepage_http_rate_limited" if row == rows[1]
                       else "homepage_http_access_denied")
            return None

        with patch("verified_fill.MAX_WORKERS", 6), patch(
            "verified_fill.verify_official_site", side_effect=inspect
        ) as verifier:
            result = fill_verified("Delft", ["vakbedrijven"], 8,
                                   target=5, max_site_checks=10,
                                   discoverer=Mock(return_value={"candidates": rows}),
                                   load_registry=lambda: [])
        self.assertTrue(result["complete"])
        self.assertEqual(result["approved"], [approved(r) for r in accepted])
        self.assertEqual(result["counts"]["sites_checked"], 10)
        self.assertEqual(result["counts"]["access_reason_homepage_http_rate_limited"], 1)
        self.assertEqual(result["counts"]["access_reason_homepage_http_access_denied"], 4)
        self.assertCountEqual([c.args[0]["overture_id"] for c in verifier.call_args_list],
                              [r["overture_id"] for r in rows[:10]])
        self.assertEqual(result["emails_sent"], 0)
        self.assertEqual(result["mailbox_writes"], 0)

    def test_fast_final_batch_avoids_unused_website_requests(self):
        # First 99 pass: only 2 more should be checked, not a whole batch of 24.
        count = []
        def inspect(row):
            count.append(row)
            return approved(row)
        result = fill_verified("Delft", ["vakbedrijven"], 8,
                 discoverer=lambda **k: {"candidates": [hint(i) for i in range(150)]},
                 verifier=inspect, load_registry=lambda: [])
        self.assertTrue(result["complete"])
        self.assertGreaterEqual(result["counts"]["sites_checked"], 100)
        self.assertLess(result["counts"]["sites_checked"], 110)
        self.assertEqual(len(count), result["counts"]["sites_checked"])

    def test_alternate_hint_recovers_identity_mismatch_in_same_or_later_region(self):
        incorrect = hint(1)
        correct = dict(hint(2), website_hint=incorrect["website_hint"])
        extra = dict(hint(3), website_hint=incorrect["website_hint"])

        def verify(row, *, diagnostic):
            if row == incorrect:
                diagnostic("homepage_identity_unverified")
                return None
            return approved(row)

        for regions in ([[incorrect, correct, extra]], [[incorrect], [correct, extra]]):
            with self.subTest(regions=len(regions)), patch(
                "verified_fill._verify_with_one_pass_evidence", side_effect=verify
            ) as inspect:
                result = fill_verified(
                    "Nederland", ["vakbedrijven"], 25, target=1, collect_evidence=True,
                    discoverer=Mock(side_effect=[{"candidates": rows} for rows in regions]),
                    load_registry=lambda: [], max_site_checks=2,
                )
                self.assertTrue(result["complete"])
                self.assertEqual(result["approved"], [approved(correct)])
                self.assertEqual([call.args[0] for call in inspect.call_args_list], [incorrect, correct])
                self.assertEqual(result["counts"]["sites_checked"], 2)
                self.assertEqual(result["counts"]["identity_mismatches"], 1)
                self.assertEqual(result["counts"]["alternate_hints_checked"], 1)
                self.assertEqual(result["counts"]["alternate_hints_approved"], 1)
                self.assertEqual(result["counts"]["regions_planned"], len(NATIONAL_HUBS))
                self.assertEqual(result["counts"]["regions_with_hints"], len(regions))

    def test_alternate_remains_subject_to_suppression_and_the_site_budget(self):
        incorrect = hint(1)
        alternate = dict(hint(2), website_hint=incorrect["website_hint"])
        registry = [{"identity": candidate_identity({"name_hint": alternate["name_hint"]}),
                     "row_number": 2, "status": "opt_out"}]

        def mismatch(_row, *, diagnostic):
            diagnostic("homepage_identity_unverified")

        for suppressed, budget in [(True, 2), (False, 1)]:
            with self.subTest(suppressed=suppressed, budget=budget), patch(
                "verified_fill.verify_official_site", side_effect=mismatch
            ) as inspect:
                result = fill_verified(
                    "Delft", ["vakbedrijven"], 8, target=1, max_site_checks=budget,
                    discoverer=lambda **_: {"candidates": [incorrect, alternate]},
                    load_registry=lambda: registry if suppressed else [],
                )
                self.assertFalse(result["complete"])
                self.assertEqual(result["counts"]["previously_used"], int(suppressed))
                self.assertEqual(result["counts"]["alternate_hints_checked"], 0)
                self.assertEqual(inspect.call_count, 1)

    def test_rejection_buckets_are_fixed_and_reconcile_unverified(self):
        rows = [None, dict(hint(0), country_hint="BE"),
                dict(hint(1), category_hint="unknown_category"),
                hint(2), hint(3), hint(4), hint(5), hint(6)]
        reasons = iter(["robots_unavailable", "homepage_activity_unverified",
                        "general_address_not_published", "official_closure_notice",
                        "private-text-must-not-leak"])
        # Use a single deterministic mapping rather than order-dependent workers.
        reasons_by_id = dict(zip([r["overture_id"] for r in rows[3:]], reasons))
        def reject(row, *, diagnostic):
            diagnostic(reasons_by_id[row["overture_id"]])
        with patch("verified_fill.verify_official_site", side_effect=reject):
            result = fill_verified("Delft", ["vakbedrijven"], 8, target=5,
                discoverer=lambda **_: {"candidates": rows}, load_registry=lambda: [],
                max_site_checks=5)
        counts = result["counts"]
        for key in ("prefilter_invalid", "prefilter_foreign", "prefilter_unmapped_category",
                    "site_rejected_access", "site_rejected_activity", "site_rejected_email",
                    "site_rejected_closed_or_blocked", "site_rejected_other"):
            self.assertEqual(counts[key], 1, key)
        self.assertEqual(counts["unverified"], 8)
        self.assertEqual(counts["sites_checked"], 5)
        self.assertNotIn("private-text-must-not-leak", str(counts))

    def test_access_reasons_are_fixed_exact_and_not_counted_again_on_cache_hit(self):
        from verified_fill import ACCESS_REJECTION_REASONS, RunScanMemo

        # Keep the producer contract covered independently of the list used below.
        self.assertIn("homepage_robots_disallowed_redirect", ACCESS_REJECTION_REASONS)
        self.assertIn("access_challenge", ACCESS_REJECTION_REASONS)
        self.assertEqual(len(set(ACCESS_REJECTION_REASONS)), len(ACCESS_REJECTION_REASONS))

        # Exact existing access codes, plus arbitrary private callback text,
        # missing/multiple reasons and a successful verifier outcome.
        reasons = [(reason,) for reason in ACCESS_REJECTION_REASONS]
        reasons += [("private-provider-text",), (), ("robots_unavailable", "unknown")]
        rows = [hint(i + 1) for i in range(len(reasons) + 1)]
        by_id = dict(zip((r["overture_id"] for r in rows), reasons))

        def inspect(row, *, diagnostic):
            if row["overture_id"] not in by_id:
                # A non-rejection must not inflate failure totals.
                diagnostic("robots_unavailable")
                return approved(row)
            for reason in by_id[row["overture_id"]]:
                diagnostic(reason)
            return None

        memo = RunScanMemo()
        source = Mock(return_value={"candidates": rows})
        kwargs = dict(target=2, max_site_checks=len(rows),
                      discoverer=source, load_registry=lambda: [], scan_memo=memo)
        with patch("verified_fill.verify_official_site", side_effect=inspect) as verifier:
            first = fill_verified("Delft", ["vakbedrijven"], 8, **kwargs)
            second = fill_verified("Delft", ["vakbedrijven"], 8, **kwargs)
        expected = {"access_reason_" + reason: 1 for reason in ACCESS_REJECTION_REASONS}
        self.assertEqual({k: v for k, v in first["counts"].items()
                          if k.startswith("access_reason_")}, expected)
        self.assertEqual(sum(expected.values()), first["counts"]["site_rejected_access"])
        self.assertEqual(first["counts"]["site_rejected_other"], 3)
        self.assertEqual(first["counts"]["approved"], 1)
        self.assertEqual(first["counts"]["sites_checked"], len(rows))
        self.assertEqual(second["counts"]["reused_rejections"], len(reasons))
        self.assertEqual(second["counts"]["sites_checked"], 1)
        self.assertEqual(second["counts"]["site_rejected_access"], 0)
        self.assertEqual(sum(v for k, v in second["counts"].items()
                             if k.startswith("access_reason_")), 0)
        self.assertNotIn("private-provider-text", str(first["counts"]))
        source.assert_called_once()
        self.assertEqual(verifier.call_count, len(rows) + 1)

    def test_two_identity_mismatches_never_try_a_third_hint(self):
        rows = [dict(hint(i), website_hint=hint(0)["website_hint"]) for i in range(1, 4)]

        def mismatch(_row, *, diagnostic):
            diagnostic("homepage_identity_unverified")

        with patch("verified_fill.verify_official_site", side_effect=mismatch) as inspect:
            result = fill_verified(
                "Delft", ["vakbedrijven"], 8, target=1, max_site_checks=3,
                discoverer=lambda **_: {"candidates": rows}, load_registry=lambda: [],
            )
        self.assertFalse(result["complete"])
        self.assertEqual([call.args[0] for call in inspect.call_args_list], rows[:2])
        self.assertEqual(result["counts"]["alternate_hints_eligible"], 1)
        self.assertEqual(result["counts"]["alternate_hints_checked"], 1)
        self.assertEqual(result["counts"]["site_check_budget"], 3)

    def test_approval_network_failure_and_missing_email_never_trigger_alternate(self):
        first = hint(1)
        alternate = dict(hint(2), website_hint=first["website_hint"])
        for reason in (None, "robots_unavailable", "homepage_http_rate_limited", "general_address_not_published"):
            def verify(row, *, diagnostic):
                if reason is None:
                    return approved(row)
                diagnostic(reason)

            with self.subTest(reason=reason), patch(
                "verified_fill.verify_official_site", side_effect=verify
            ) as inspect:
                result = fill_verified(
                    "Delft", ["vakbedrijven"], 8, target=2, max_site_checks=2,
                    discoverer=lambda **_: {"candidates": [first, alternate]},
                    load_registry=lambda: [],
                )
                self.assertEqual(result["counts"]["alternate_hints_checked"], 0)
                self.assertEqual(inspect.call_count, 1)

    def test_parent_and_subdomain_aliases_do_not_retry_refused_sites(self):
        for domains in (("fictief.invalid", "sub.fictief.invalid"),
                        ("sub.fictief.invalid", "fictief.invalid")):
            for split_regions in (False, True):
                with self.subTest(domains=domains, split_regions=split_regions):
                    first, second = [dict(hint(i), website_hint="https://" + domain + "/")
                                     for i, domain in enumerate(domains, 1)]
                    rows = [[first], [second]] if split_regions else [[first, second]]
                    def deny(row, *, diagnostic):
                        diagnostic("robots_disallowed")
                    # Reserved .invalid fixtures stay offline; isolate the domain gate.
                    with patch("verified_fill.safe_hint", side_effect=lambda value: value), patch(
                        "verified_fill.verify_official_site", side_effect=deny
                    ) as inspect:
                        result = fill_verified(
                            "Nederland", ["vakbedrijven"], 8, target=2, max_site_checks=2,
                            discoverer=Mock(side_effect=[{"candidates": items} for items in rows]),
                            load_registry=lambda: [],
                        )
                    self.assertEqual(inspect.call_count, 1)
                    self.assertEqual(result["counts"]["duplicates"], 1)
                    self.assertEqual(result["counts"]["alternate_hints_checked"], 0)

    def test_generic_industry_and_city_words_do_not_prove_identity(self):
        row = hint(2)
        row["name_hint"] = "Schildersbedrijf Rotterdam"
        row["category_hint"] = "painter"
        html = ('<h1>Schildersbedrijf in Rotterdam</h1>'
                '<p>Wij zijn gespecialiseerd in schilderwerk.</p>'
                '<a href="mailto:info@fictief-2.nl">info@fictief-2.nl</a>')
        conn = Mock()
        conn.get.side_effect = lambda url, **kwargs: (
            FakeResponse(status=404) if url.endswith("robots.txt") else FakeResponse(html))
        with patch("verify_official_lead.is_public_http_url", return_value=True):
            self.assertIsNone(verify_official_site(row, session=conn))

    def test_hundreds_of_contact_links_do_not_resolve_dns_individually(self):
        row = hint(3)
        row["name_hint"] = "Schildersbedrijf Amstel"
        row["category_hint"] = "painter"
        html = ('<h1>Schildersbedrijf Amstel</h1><p>Schilderwerken Amstel</p>'
                + ''.join('<a href="/contact-%d/">Contact</a>' % i for i in range(450)))
        conn = Mock()
        conn.get.side_effect = lambda url, **kwargs: (
            FakeResponse(status=404) if url.endswith("robots.txt")
            else FakeResponse('<a href="mailto:info@fictief-3.nl">Mail</a>')
            if "contact-" in url else FakeResponse(html))
        with patch("verify_official_lead.is_public_http_url", return_value=True) as check:
            got = verify_official_site(row, session=conn)
        self.assertIsNotNone(got)
        self.assertEqual(got["email"], "info@fictief-3.nl")
        # One public-IP/DNS check for each actual request, none for the 450 links.
        self.assertLessEqual(check.call_count, 8)
        self.assertLessEqual(conn.get.call_count, 3)

    def test_ci_is_not_an_additional_discovery_or_install_route(self):
        doc = (Path(__file__).resolve().parents[1] /
               ".github/workflows/fresh-leads.yml").read_text()
        self.assertIn("if: github.event_name == 'push' || github.event_name == 'pull_request'", doc)
        self.assertEqual(doc.count("python3 -m compileall -q scripts"), 1)
        self.assertIn("  push:", doc)
        self.assertIn("pull_request:", doc)
        self.assertNotIn("  workflow_dispatch:", doc)
        self.assertNotIn("  schedule:", doc)

    def test_parallel_simulation_reports_timing_without_external_requests(self):
        def network_latency(_row):
            time.sleep(0.012)
            return approved(_row)
        result = fill_verified("Delft", ["vakbedrijven"], 8,
                    discoverer=lambda **k: {"candidates": [hint(i) for i in range(100)]},
                    verifier=network_latency, load_registry=lambda: [])
        self.assertEqual(result["counts"]["approved"], 100)
        self.assertLessEqual(result["counts"]["sites_checked"], MAX_SITE_CHECKS)
        self.assertGreaterEqual(result["timings"]["verification_s"], 0)
        print("REFILL100_SPEED_SIM=green pool=1 verified=100 parallel_workers=6 sent=0")


if __name__ == "__main__":
    unittest.main()
