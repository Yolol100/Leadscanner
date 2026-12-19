from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from no_send_receipt import NoSendReceiptController, Receipt, ReceiptRejected, SQLiteReceiptStore, synthetic_input_sha256


def opaque(n):
    return f"12345678-0000-4000-8000-{n:012x}"


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.store = SQLiteReceiptStore(self.directory)
        self.now = datetime(2026, 12, 20, 3, tzinfo=timezone.utc)
        self.grant = {
            "route_id": opaque(1), "principal_id": opaque(2),
            "authority_id": opaque(3), "evidence_id": opaque(4), "test_id": opaque(5),
            "environment": "isolated", "controller_version": "1.2.3",
            "controller_commit": "a" * 40, "rights": ("receipt:read", "receipt:test"),
            "valid_from": "2026-12-20T02:00:00Z", "valid_until": "2026-12-20T04:00:00Z",
        }
        self.actor = {"authenticated_principal_id": opaque(2)}
        self.req = {
            "test_id": opaque(5), "controller_version": "1.2.3",
            "input_sha256": synthetic_input_sha256(opaque(5), "1.2.3"),
        }
        self.controller = self.build()

    def build(self, grant=None, store=None):
        return NoSendReceiptController(
            self.grant if grant is None else grant,
            self.store if store is None else store,
            clock=lambda: self.now,
        )

    def test_restart_readback_and_replay(self):
        receipt = self.controller.issue(self.req, **self.actor)
        self.assertEqual(len(receipt.receipt_sha256), 64)
        self.assertNotEqual(receipt.receipt_sha256, self.req["input_sha256"])
        reopened = self.build(store=SQLiteReceiptStore(self.directory))
        with self.assertRaisesRegex(ReceiptRejected, "^replay_rejected$"):
            reopened.issue(self.req, **self.actor)
        self.assertEqual(reopened.read_back(self.req, **self.actor), receipt)
        with sqlite3.connect(self.directory / "no-send-receipts.sqlite3") as db:
            self.assertEqual(db.execute("SELECT * FROM no_send_receipts").fetchall(),
                             [(receipt.test_id, receipt.receipt_sha256)])

    def test_config_requires_each_field(self):
        for field in self.grant:
            with self.subTest(field=field), self.assertRaisesRegex(ReceiptRejected, "^invalid_config$"):
                self.build({k: v for k, v in self.grant.items() if k != field})

    def test_bad_config_and_no_extra_rights(self):
        for patch in (
            {"rights": ("receipt:test",)}, {"rights": ("receipt:read", "receipt:test", "send")},
            {"controller_commit": "0" * 40}, {"controller_version": "latest"},
            {"rights": ["receipt:read", "receipt:test"]},
            {"authority_id": "not-an-id"}, {"evidence_id": ""}, {"route_id": "unspecified"},
            {"environment": "production"}, {"environment": []},
            {"valid_from": "2026-12-20T02:00:00"}, {"valid_until": "2026-12-22T02:00:00Z"},
            {"valid_until": "2026-02-31T02:00:00Z"}, {"unexpected": True},
        ):
            with self.subTest(field=next(iter(patch))), self.assertRaisesRegex(ReceiptRejected, "^invalid_config$"):
                self.build(self.grant | patch)

    def test_wrong_binding_cannot_write_or_read(self):
        for patch, status in (
            ({"test_id": opaque(6)}, "wrong_test_id"),
            ({"controller_version": "1.2.4"}, "wrong_version"),
            ({"input_sha256": "f" * 64}, "wrong_hash"),
            ({"payload": "unused"}, "invalid_request"),
            ({"authenticated_principal_id": opaque(2)}, "invalid_request"),
        ):
            for action in (self.controller.issue, self.controller.read_back):
                with self.subTest(status=status), self.assertRaisesRegex(ReceiptRejected, f"^{status}$"):
                    action(self.req | patch, **self.actor)
        for action in (self.controller.issue, self.controller.read_back):
            with self.assertRaisesRegex(ReceiptRejected, "^unauthorized$"):
                action(self.req, authenticated_principal_id=opaque(9))
        self.assertIsNone(self.store.read(opaque(5)))

    def test_window_before_start_at_expiry_and_naive(self):
        for now in (
            datetime(2026, 12, 20, 1, 59, 59, tzinfo=timezone.utc),
            datetime(2026, 12, 20, 4, tzinfo=timezone.utc),
            datetime(2026, 12, 20, 3),
        ):
            self.now = now
            for action in (self.controller.issue, self.controller.read_back):
                with self.assertRaisesRegex(ReceiptRejected, "^outside_grant_window$"):
                    action(self.req, **self.actor)
        self.assertIsNone(self.store.read(opaque(5)))

    def test_wrong_release_authority_evidence_or_target_cannot_read_existing(self):
        self.controller.issue(self.req, **self.actor)
        for config in (
            {"controller_commit": "b" * 40}, {"controller_version": "1.2.4"},
            {"route_id": opaque(8)}, {"authority_id": opaque(8)}, {"evidence_id": opaque(8)},
            {"environment": "staging-no-send"},
        ):
            version = config.get("controller_version", self.req["controller_version"])
            req = self.req | {"controller_version": version, "input_sha256": synthetic_input_sha256(opaque(5), version)}
            with self.subTest(field=next(iter(config))), self.assertRaisesRegex(ReceiptRejected, "^receipt_mismatch$"):
                self.build(self.grant | config).read_back(req, **self.actor)

    def test_missing_or_mutated_receipt_fails(self):
        with self.assertRaisesRegex(ReceiptRejected, "^receipt_missing$"):
            self.controller.read_back(self.req, **self.actor)
        self.store.insert_once(Receipt(opaque(5), "f" * 64))
        with self.assertRaisesRegex(ReceiptRejected, "^receipt_mismatch$"):
            self.controller.read_back(self.req, **self.actor)

    def test_database_error_does_not_expose_details(self):
        class Broken:
            def insert_once(self, receipt):
                raise sqlite3.OperationalError("internal detail")
            def read(self, test_id):
                raise sqlite3.OperationalError("internal detail")
        broken = self.build(store=Broken())
        for action in (broken.issue, broken.read_back):
            with self.assertRaisesRegex(ReceiptRejected, "^storage_unavailable$"):
                action(self.req, **self.actor)

    def test_atomic_replay_across_connections(self):
        barrier = Barrier(2)
        def issue():
            controller = self.build(store=SQLiteReceiptStore(self.directory))
            barrier.wait(timeout=5)
            try:
                controller.issue(self.req, **self.actor)
                return "inserted"
            except ReceiptRejected as rejected:
                return str(rejected)
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(lambda _: issue(), range(2))), ["inserted", "replay_rejected"])
        self.assertEqual(self.controller.read_back(self.req, **self.actor).test_id, opaque(5))

    def test_trusted_config_is_copied_before_use(self):
        self.grant["test_id"] = opaque(9)
        self.controller.issue(self.req, **self.actor)
        self.assertIsNotNone(self.store.read(opaque(5)))
