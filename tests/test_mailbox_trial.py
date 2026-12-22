"""Read-only trial: realistic website evidence, synthetic mail proofs."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlparse

from dedupe_preflight import candidate_identity
from mailbox_trial import (
    MailboxProof, TrialBlocked, TrialSnapshot, _ApprovedBinding, _compare, compare_trial,
)
from test_verified_fill_100 import FakeResponse


def row(i):
    return {
        "overture_id": f"fixture-{i}",
        "name_hint": f"Schilder Proefzaak {i}",
        "website_hint": f"https://proefzaak-{i}.example.com/",
        "category_hint": "painter",
        "country_hint": "NL",
    }


def proof(address):
    return MailboxProof(
        "test-fixture", address, "recipient_confirmed", "VERIFIED",
        datetime.now(timezone.utc) + timedelta(minutes=5),
    )


class MailboxTrialTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {"SEND_ENABLED": "false"})
        env.start()
        self.addCleanup(env.stop)

    def run_trial(self, snapshot, get=None, lookup=None, dns=None):
        def fake_http(_session, url, **_):
            host = urlparse(url).hostname
            if host is None or not host.endswith(".example.com"):
                raise AssertionError("unexpected fixture host")
            if get is not None:
                response = get(url)
                if response is not None:
                    return response
            if url.endswith("/robots.txt"):
                return FakeResponse(status=404)
            i = host.split(".")[0].split("-")[-1]
            address = f"info@{host}"
            time.sleep(0.006)
            return FakeResponse(
                f"<h1>Schilder Proefzaak {i}</h1>"
                "<p>Wij verzorgen schilderwerk en onderhoud, Marktstraat 1, 2611 AB Delft.</p>"
                f'<a href="mailto:{address}">{address}</a>'
            )

        def forbidden(*_a, **_kw):
            raise AssertionError("network/send/write outside the fixture")

        write_targets = [
            "socket.socket.connect", "socket.getaddrinfo", "smtplib.SMTP",
            "requests.sessions.Session.post", "requests.sessions.Session.put",
            "requests.sessions.Session.patch", "requests.sessions.Session.delete",
            "approved_handoff.store_approved", "verified_fill.load_discovery_suppressions",
            "pathlib.Path.write_text", "pathlib.Path.write_bytes",
        ]
        from contextlib import ExitStack
        with ExitStack() as stack:
            guards = [stack.enter_context(patch(target, side_effect=forbidden))
                      for target in write_targets]
            stack.enter_context(patch("verify_official_lead.public_get",
                                      side_effect=fake_http))
            # Only the reserved test names need to resolve as public HTTP hosts.
            stack.enter_context(patch("verify_official_lead.is_public_http_url",
                                      side_effect=lambda url: (urlparse(url).hostname or "").endswith(".example.com")))
            result = _compare(snapshot, "Delft", ["vakbedrijven"], 8, "test-fixture",
                              lookup or proof, dns or (lambda _: "mx_advertised"))
            for guard in guards:
                guard.assert_not_called()
        return result

    def test_live_unknown_or_mock_provider_refused_before_io(self):
        with patch("mailbox_trial._compare") as run:
            for key in (None, "test-fixture", "mock", "dns", "https://example.com"):
                with self.subTest(key=key), self.assertRaisesRegex(
                    TrialBlocked, "^TRIAL_NO_APPROVED_MAILBOX_VERIFIER$"
                ):
                    compare_trial(key, "Delft", ["vakbedrijven"], 8)
            run.assert_not_called()

    def test_never_accepts_sending_enabled_or_unknown_config(self):
        for value in ("true", "1", "yes", "typo"):
            with self.subTest(value=value), patch.dict("os.environ", {"SEND_ENABLED": value}):
                with self.assertRaisesRegex(TrialBlocked, "^TRIAL_SEND_NOT_OFF$"):
                    compare_trial("test-fixture", "Delft", ["vakbedrijven"], 8)
                with self.assertRaisesRegex(TrialBlocked, "^TRIAL_SEND_NOT_OFF$"):
                    _compare(None, "Delft", ["vakbedrijven"], 8, "test-fixture", proof, Mock())

    def test_public_entry_loads_exactly_one_snapshot_from_a_bound_read_source(self):
        into_memory = TrialSnapshot(tuple(row(i) for i in range(5)), ())
        reader = Mock(return_value=into_memory)
        with patch("mailbox_trial._APPROVED_BINDINGS",
                   {"fixture-binding": _ApprovedBinding(reader, proof)}), patch(
                       "mailbox_trial._compare", return_value={"status": "test"}) as run:
            self.assertEqual(
                compare_trial("fixture-binding", "Delft", ["vakbedrijven"], 8),
                {"status": "test"},
            )
        reader.assert_called_once_with("Delft", ["vakbedrijven"], 8)
        args = run.call_args.args
        self.assertIs(args[0], into_memory)
        self.assertIs(args[5], proof)

    def test_bad_snapshot_or_multiregion_fails_before_all_callbacks(self):
        dns = Mock()
        for snapshot, region, reason in (
            (None, "Delft", "TRIAL_SNAPSHOT_UNAVAILABLE"),
            (TrialSnapshot([], ()), "Delft", "TRIAL_SNAPSHOT_UNAVAILABLE"),
            (TrialSnapshot((), ()), " Nederland ", "TRIAL_REQUIRES_ONE_REGION"),
        ):
            with self.subTest(region=region), self.assertRaisesRegex(TrialBlocked, reason):
                _compare(snapshot, region, ["vakbedrijven"], 8, "test-fixture", proof, dns)
        dns.assert_not_called()

    def test_serial_and_parallel_same_five_after_live_checks_are_simulated(self):
        by_domain = candidate_identity(row(1))
        by_email = candidate_identity({"email": "info@proefzaak-2.example.com"})
        suppression = tuple({"identity": ident, "row_number": index, "status": "opt_out"}
                            for index, ident in enumerate((by_domain, by_email), 2))
        snapshot = TrialSnapshot(tuple(row(i) for i in range(12)), suppression)
        seen = []

        def fake_mail(address):
            seen.append(address)
            if address == "info@proefzaak-6.example.com":
                return None
            return proof(address)

        def fake_cdn(url):
            if url.endswith("proefzaak-3.example.com/"):
                return FakeResponse(status=403)
            if url.endswith("proefzaak-4.example.com/"):
                return FakeResponse(status=429)
            return None

        def fake_dns(address):
            return "no_mail_route" if address == "info@proefzaak-5.example.com" else "mx_advertised"

        report = self.run_trial(snapshot, get=fake_cdn, lookup=fake_mail, dns=fake_dns)
        self.assertTrue(report["same_ordered_results"])
        self.assertEqual(report["status"], "PASS")
        self.assertFalse(report["send_enabled"])
        a, b = report["measurements"]
        self.assertEqual([a["workers"], b["workers"]], [1, 4])
        for sample in (a, b):
            self.assertEqual(sample["verified"], 5)
            self.assertEqual(sample["mailbox_lookups"], 6)
            self.assertEqual(sample["mailbox_refused"], 1)
            self.assertEqual(sample["site_http_403"], 1)
            self.assertEqual(sample["site_http_429"], 1)
        expected_per_run = [f"info@proefzaak-{i}.example.com" for i in (0, 6, 7, 8, 9, 10)]
        self.assertEqual(seen, expected_per_run * 2)
        self.assertNotIn("proefzaak", json.dumps(report))

    def test_dns_catchall_missing_mismatched_expired_and_provider_errors_do_not_pass(self):
        snapshot = TrialSnapshot(tuple(row(i) for i in range(8)), ())

        def provider(address):
            receipt = proof(address)
            i = int(address.split("@")[1].split(".")[0].split("-")[-1])
            if i == 6:
                raise RuntimeError("private provider error")
            return [
                None, "mx_advertised",
                replace(receipt, method="dns"),
                replace(receipt, status="CATCH_ALL"),
                replace(receipt, address="other@proefzaak-4.example.com"),
                replace(receipt, valid_until=datetime.now(timezone.utc)),
                None, replace(receipt, provider_id="incorrect"),
            ][i]

        report = self.run_trial(snapshot, lookup=provider)
        self.assertEqual(report["status"], "FAIL")
        self.assertTrue(report["same_ordered_results"])
        self.assertEqual([x["verified"] for x in report["measurements"]], [0, 0])
        self.assertEqual([x["mailbox_refused"] for x in report["measurements"]], [8, 8])
        self.assertNotIn("private provider error", json.dumps(report))
