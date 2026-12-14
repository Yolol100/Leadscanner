"""Synthetic-only tests for the four open-source integration candidates."""
import socket
import unittest

from experiments.oss_integrations.pipeline import prepare_integrated_pipeline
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
            {"name": "provider-a", "covers": ["email", "phone"], "result": {"email": "wrong@fixture.invalid", "phone": ""}},
            {"name": "provider-b", "covers": ["phone", "industry"], "result": {"phone": "111", "industry": "fixture"}},
            {"name": "provider-c", "covers": ["industry"], "result": {"industry": "ignored"}},
        ]
        record, attempts = merge_openprospector_waterfall_fixture(
            initial, providers, essential_fields=("email", "phone", "industry")
        )
        self.assertEqual(record["email"], "info@fixture.invalid")
        self.assertEqual(record["phone"], "111")
        self.assertEqual(record["industry"], "fixture")
        self.assertEqual([item["status"] for item in attempts], ["fixture_miss", "fixture_used"])

    def test_openprospector_skips_providers_when_no_fields_are_missing(self):
        record, attempts = merge_openprospector_waterfall_fixture(
            {"email": "info@fixture.invalid"},
            [{"name": "provider-a", "covers": ["email"], "result": {"email": "other@fixture.invalid"}}],
            essential_fields=("email",),
        )
        self.assertEqual(record["email"], "info@fixture.invalid")
        self.assertEqual(attempts[0]["status"], "skipped_no_gaps")


class IntegratedPipelineContractTests(unittest.TestCase):
    def fixture_lead(self):
        return {
            "company": "Fixture Company",
            "website": "https://fixture.invalid/",
            "branch": "experiment/open-source-integrations",
            "status": "verified_website_and_email",
            "email": "info@fixture.invalid",
        }

    def fixture_providers(self):
        return [
            {
                "name": "provider-a",
                "covers": ["email", "phone"],
                "result": {"email": "replacement@fixture.invalid", "phone": ""},
            },
            {
                "name": "provider-b",
                "covers": ["phone", "industry"],
                "result": {"phone": "0000000000", "industry": "fixture"},
            },
        ]

    def prepare_bundle(self, **overrides):
        args = {
            "lead": self.fixture_lead(),
            "provider_fixtures": self.fixture_providers(),
            "essential_fields": ("phone", "industry"),
            "run_id": "fixture-run-20261214",
            "official_site_verified": True,
            "suppressions_checked": True,
            "owner_approved": True,
            "private_readback_sha256": "a" * 64,
        }
        args.update(overrides)
        return prepare_integrated_pipeline(**args)

    def test_four_system_handoff_is_prepared_without_dispatch(self):
        bundle = self.prepare_bundle()
        self.assertEqual(bundle["mode"], "synthetic_offline_only")
        self.assertEqual(bundle["network_requests"], 0)
        self.assertEqual(bundle["provider_calls"], 0)
        self.assertEqual(bundle["openprospector"]["record"]["phone"], "0000000000")
        self.assertEqual(bundle["crawl4ai"]["request"]["urls"], ["https://fixture.invalid/"])
        self.assertFalse(bundle["crawl4ai"]["dispatched"])
        self.assertTrue(bundle["activepieces"]["event"]["requires_manual_approval"])
        self.assertFalse(bundle["activepieces"]["event"]["production_action"])
        self.assertFalse(bundle["activepieces"]["dispatched"])
        self.assertEqual(bundle["twenty"]["record"]["company"], "Fixture Company")
        self.assertNotIn("email", bundle["twenty"]["record"])
        self.assertNotIn("phone", bundle["twenty"]["record"])
        self.assertFalse(bundle["twenty"]["written"])

    def test_pipeline_rejects_non_synthetic_website_and_email(self):
        lead = self.fixture_lead()
        lead["website"] = "https://example.com/"
        with self.assertRaisesRegex(ValueError, "synthetic_fixture_website_required"):
            self.prepare_bundle(lead=lead)
        lead = self.fixture_lead()
        lead["email"] = "info@example.com"
        with self.assertRaisesRegex(ValueError, "synthetic_fixture_email_required"):
            self.prepare_bundle(lead=lead)

    def test_pipeline_rejects_live_capabilities_before_preparing_handoffs(self):
        with self.assertRaisesRegex(RuntimeError, "oss_lab_policy_violation"):
            self.prepare_bundle(policy=LabPolicy(network_enabled=True))

    def test_pipeline_keeps_all_existing_approval_gates(self):
        with self.assertRaisesRegex(ValueError, "official_site_not_verified"):
            self.prepare_bundle(official_site_verified=False)
        with self.assertRaisesRegex(ValueError, "historical_suppressions_not_checked"):
            self.prepare_bundle(suppressions_checked=False)
        with self.assertRaisesRegex(ValueError, "owner_approval_required"):
            self.prepare_bundle(owner_approved=False)
        with self.assertRaisesRegex(ValueError, "exact_private_readback_required"):
            self.prepare_bundle(private_readback_sha256="missing")



class IntegratedRuntimeGuardTests(unittest.TestCase):
    def test_runtime_writes_require_github_runner_and_explicit_flag(self):
        from experiments.oss_integrations.integrated_runtime import validate_runtime_permission

        with self.assertRaisesRegex(RuntimeError, "github_hosted_runner_required"):
            validate_runtime_permission({"OSS_INTEGRATION_ALLOW_WRITES": "1"})
        with self.assertRaisesRegex(RuntimeError, "temporary_write_approval_missing"):
            validate_runtime_permission({"GITHUB_ACTIONS": "true"})
        validate_runtime_permission({"GITHUB_ACTIONS": "true", "OSS_INTEGRATION_ALLOW_WRITES": "1"})

    def test_runtime_service_urls_must_be_loopback(self):
        from experiments.oss_integrations.integrated_runtime import local_base

        self.assertEqual(local_base("AP", "http://127.0.0.1:8080/api/v1"), "http://127.0.0.1:8080/api/v1")
        for url in ("https://127.0.0.1:8080", "http://example.com:8080", "http://127.0.0.1"):
            with self.subTest(url=url):
                with self.assertRaisesRegex(RuntimeError, "must_be_loopback_http"):
                    local_base("AP", url)

    def test_runtime_lead_is_reserved_synthetic_fixture(self):
        from experiments.oss_integrations.integrated_runtime import (
            CRAWL_TARGET, FIXTURE_DOMAIN, FIXTURE_SOURCE, validate_synthetic_lead,
        )

        lead = {
            "company": "Leadscanner OSS Fixture 123",
            "domain": FIXTURE_DOMAIN,
            "source": FIXTURE_SOURCE,
            "source_url": CRAWL_TARGET,
        }
        self.assertEqual(validate_synthetic_lead(lead), lead)
        lead["domain"] = "example.com"
        with self.assertRaisesRegex(RuntimeError, "synthetic_domain_required"):
            validate_synthetic_lead(lead)


    def test_activepieces_webhook_piece_version_requires_the_local_dev_piece(self):
        from experiments.oss_integrations.integrated_runtime import resolve_activepieces_webhook_piece_version

        self.assertEqual(
            resolve_activepieces_webhook_piece_version([
                {"name": "@activepieces/piece-webhook", "version": "0.2.1"}
            ]),
            "~0.2.1",
        )
        with self.assertRaisesRegex(RuntimeError, "activepieces_webhook_piece_unavailable"):
            resolve_activepieces_webhook_piece_version([])

    def test_activepieces_data_mapper_piece_version_requires_the_local_dev_piece(self):
        from experiments.oss_integrations.integrated_runtime import resolve_activepieces_data_mapper_piece_version

        self.assertEqual(
            resolve_activepieces_data_mapper_piece_version([
                {"name": "@activepieces/piece-data-mapper", "version": "0.4.2"}
            ]),
            "~0.4.2",
        )
        with self.assertRaisesRegex(RuntimeError, "activepieces_data_mapper_piece_unavailable"):
            resolve_activepieces_data_mapper_piece_version([])

    def test_activepieces_webhook_uses_synchronous_response_route(self):
        from experiments.oss_integrations.integrated_runtime import activepieces_sync_webhook_url

        self.assertEqual(
            activepieces_sync_webhook_url("http://127.0.0.1:8080/api/v1", "flow-123"),
            "http://127.0.0.1:8080/api/v1/webhooks/flow-123/sync",
        )

    def test_activepieces_run_diagnostics_uses_project_scoped_flow_run_readback(self):
        from experiments.oss_integrations.integrated_runtime import activepieces_run_diagnostics

        calls = []
        def fake_request(method, url, **kwargs):
            calls.append((method, url, kwargs))
            if "/flow-runs?" in url:
                return 200, {"data": [{"id": "run-123", "status": "FAILED", "failedStep": {"name": "step_1"}}]}
            return 200, {"id": "run-123", "status": "FAILED", "internalError": {"message": "synthetic test"}}

        import experiments.oss_integrations.integrated_runtime as runtime
        original = runtime.request_json
        try:
            runtime.request_json = fake_request
            result = activepieces_run_diagnostics(
                "http://127.0.0.1:8080/api/v1",
                "flow-123",
                {"token": "test-token", "project_id": "project-123"},
            )
        finally:
            runtime.request_json = original

        self.assertEqual(result["latest_run"]["status"], "FAILED")
        self.assertEqual(result["run_detail"]["internalError"]["message"], "synthetic test")
        self.assertIn("projectId=project-123", calls[0][1])
        self.assertIn("flowId=flow-123", calls[0][1])


if __name__ == "__main__":
    unittest.main()