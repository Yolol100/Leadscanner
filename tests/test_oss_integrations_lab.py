"""Synthetic-only tests for the four open-source integration candidates."""
import socket
import unittest

from experiments.oss_integrations.policy import (
    DEFAULT_POLICY,
    LabPolicy,
    enforce_offline_lab,
    merge_openprospector_waterfall_fixture,
    prepare_activepieces_event,
    prepare_crawl4ai_request,
    prepare_twenty_record,
)


def fixture_resolver(host, port, type=socket.SOCK_STREAM):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


class OpenSourceIntegrationLabTests(unittest.TestCase):
    def test_default_policy_is_offline_and_read_only(self):
        enforce_offline_lab(DEFAULT_POLICY)
        self.assertFalse(DEFAULT_POLICY.network_enabled)
        self.assertFalse(DEFAULT_POLICY.registry_write_enabled)
        self.assertFalse(DEFAULT_POLICY.outbound_email_enabled)
        self.assertFalse(DEFAULT_POLICY.production_enabled)

    def test_any_live_capability_fails_closed(self):
        for field in (
            "network_enabled",
            "production_enabled",
            "registry_write_enabled",
            "outbound_email_enabled",
            "real_prospect_data_enabled",
        ):
            with self.subTest(field=field):
                with self.assertRaisesRegex(RuntimeError, "oss_lab_policy_violation"):
                    enforce_offline_lab(LabPolicy(**{field: True}))

    def test_crawl4ai_requires_verified_official_site_and_suppressions(self):
        with self.assertRaisesRegex(ValueError, "official_site_not_verified"):
            prepare_crawl4ai_request(
                "https://fixture.example/",
                official_site_verified=False,
                suppressions_checked=True,
                resolver=fixture_resolver,
            )
        with self.assertRaisesRegex(ValueError, "historical_suppressions_not_checked"):
            prepare_crawl4ai_request(
                "https://fixture.example/",
                official_site_verified=True,
                suppressions_checked=False,
                resolver=fixture_resolver,
            )

    def test_crawl4ai_prepares_only_a_bounded_https_request(self):
        payload = prepare_crawl4ai_request(
            "https://fixture.example/",
            official_site_verified=True,
            suppressions_checked=True,
            resolver=fixture_resolver,
        )
        self.assertEqual(payload, {"urls": ["https://fixture.example/"], "crawler_config": {}})
        with self.assertRaisesRegex(ValueError, "crawl_target_not_approved"):
            prepare_crawl4ai_request(
                "http://fixture.example/",
                official_site_verified=True,
                suppressions_checked=True,
                resolver=fixture_resolver,
            )
        with self.assertRaisesRegex(ValueError, "crawl_target_not_approved"):
            prepare_crawl4ai_request(
                "https://127.0.0.1/",
                official_site_verified=True,
                suppressions_checked=True,
                resolver=fixture_resolver,
            )

    def test_activepieces_event_is_manual_and_idempotent(self):
        with self.assertRaisesRegex(ValueError, "owner_approval_required"):
            prepare_activepieces_event("fixture-run-1", stage="manual_review_required", owner_approved=False)
        first = prepare_activepieces_event(
            "fixture-run-1", stage="manual_review_required", owner_approved=True
        )
        second = prepare_activepieces_event(
            "fixture-run-1", stage="manual_review_required", owner_approved=True
        )
        self.assertEqual(first, second)
        self.assertTrue(first["requires_manual_approval"])
        self.assertFalse(first["production_action"])

    def test_twenty_export_requires_approval_and_exact_readback(self):
        lead = {
            "company": "Fixture Company",
            "website": "https://fixture.example/",
            "branch": "fixture branch",
            "status": "verified_website_and_email",
            "email": "info@fixture.invalid",
            "phone": "+31000000000",
        }
        digest = "a" * 64
        with self.assertRaisesRegex(ValueError, "owner_approval_required"):
            prepare_twenty_record(lead, owner_approved=False, private_readback_sha256=digest)
        with self.assertRaisesRegex(ValueError, "exact_private_readback_required"):
            prepare_twenty_record(lead, owner_approved=True, private_readback_sha256="missing")
        payload = prepare_twenty_record(
            lead, owner_approved=True, private_readback_sha256=digest
        )
        self.assertEqual(payload["lead_status"], "verified")
        self.assertNotIn("email", payload)
        self.assertNotIn("phone", payload)
        self.assertEqual(
            payload["idempotency_key"],
            prepare_twenty_record(lead, owner_approved=True, private_readback_sha256=digest)["idempotency_key"],
        )

    def test_openprospector_waterfall_fills_only_missing_fields(self):
        initial = {"company": "Fixture Company", "email": "info@fixture.invalid"}
        providers = [
            {"name": "provider-a", "covers": ["email", "phone"], "result": {"email": "wrong@fixture.invalid", "phone": "000"}},
            {"name": "provider-b", "covers": ["phone", "industry"], "result": {"phone": "111", "industry": "fixture"}},
            {"name": "provider-c", "covers": ["industry"], "result": {"industry": "ignored"}},
        ]
        record, attempts = merge_openprospector_waterfall_fixture(
            initial, providers, essential_fields=("email", "phone", "industry")
        )
        self.assertEqual(record["email"], "info@fixture.invalid")
        self.assertEqual(record["phone"], "111")
        self.assertEqual(record["industry"], "fixture")
        self.assertEqual([item["status"] for item in attempts], ["fixture_used", "fixture_used"])

    def test_openprospector_skips_providers_when_no_fields_are_missing(self):
        record, attempts = merge_openprospector_waterfall_fixture(
            {"email": "info@fixture.invalid"},
            [{"name": "provider-a", "covers": ["email"], "result": {"email": "other@fixture.invalid"}}],
            essential_fields=("email",),
        )
        self.assertEqual(record["email"], "info@fixture.invalid")
        self.assertEqual(attempts[0]["status"], "skipped_no_gaps")


if __name__ == "__main__":
    unittest.main()
