"""Credential-free, transport-neutral receipt test. Never verifies a mailbox."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_SHA = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}")
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_RIGHTS = ("receipt:read", "receipt:test")
_GRANT_FIELDS = frozenset({
    "route_id", "environment", "controller_version", "controller_commit",
    "principal_id", "authority_id", "evidence_id", "test_id", "rights",
    "valid_from", "valid_until",
})
_REQUEST_FIELDS = frozenset({"test_id", "controller_version", "input_sha256"})
_SCHEMA = """CREATE TABLE IF NOT EXISTS no_send_receipts (
    test_id TEXT PRIMARY KEY NOT NULL,
    receipt_sha256 TEXT NOT NULL
) WITHOUT ROWID"""


class ReceiptRejected(ValueError):
    """Only fixed, non-sensitive failure codes may leave the adapter."""


def _matches(pattern: re.Pattern, value: object) -> bool:
    return type(value) is str and pattern.fullmatch(value) is not None


def _timestamp(value: object) -> datetime:
    if not _matches(_UTC, value):
        raise ReceiptRejected("invalid_config")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise ReceiptRejected("invalid_config") from None


def _digest(data: dict) -> str:
    wire = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(wire.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Receipt:
    test_id: str
    receipt_sha256: str


class ReceiptStore(Protocol):
    """Atomically claim a test ID once; read by exact ID with no mutation."""
    def insert_once(self, receipt: Receipt) -> bool: ...
    def read(self, test_id: str) -> Receipt | None: ...


class ReceiptController(Protocol):
    """Boundary for a future independently authorized transport."""
    def issue(self, request: dict, *, authenticated_principal_id: str) -> Receipt: ...
    def read_back(self, request: dict, *, authenticated_principal_id: str) -> Receipt: ...


class SQLiteReceiptStore:
    """Persistent exact lookup with a database-enforced concurrent unique claim."""

    def __init__(self, directory: Path):
        # Only an operator-provided, already-private directory; never from requests.
        self._db = Path(directory) / "no-send-receipts.sqlite3"
        with self._connect() as db:
            db.execute(_SCHEMA)

    def _connect(self):
        # sqlite3.Connection's context manager does not close the connection.
        return _ClosingTransaction(self._db)

    def insert_once(self, receipt: Receipt) -> bool:
        with self._connect() as db:
            result = db.execute(
                "INSERT INTO no_send_receipts VALUES (?, ?) ON CONFLICT(test_id) DO NOTHING",
                (receipt.test_id, receipt.receipt_sha256),
            )
            return result.rowcount == 1

    def read(self, test_id: str) -> Receipt | None:
        with self._connect() as db:
            db.execute("PRAGMA query_only = ON")
            row = db.execute(
                "SELECT test_id, receipt_sha256 FROM no_send_receipts WHERE test_id = ?",
                (test_id,),
            ).fetchone()
        return Receipt(*row) if row else None


class _ClosingTransaction:
    def __init__(self, path: Path):
        self._path = path

    def __enter__(self):
        self._db = sqlite3.connect(self._path, timeout=3)
        return self._db

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            self._db.__exit__(exc_type, exc_value, traceback)
        finally:
            self._db.close()


class NoSendReceiptController:
    """Config must originate from an independently verified deployment grant.

    The injected principal is a trusted transport output, never a request field.
    There is deliberately no transport or mail integration in this module.
    """

    def __init__(self, trusted_grant: dict, store: ReceiptStore, *, clock=None):
        if type(trusted_grant) is not dict or trusted_grant.keys() != _GRANT_FIELDS:
            raise ReceiptRejected("invalid_config")
        grant = trusted_grant.copy()
        if not (
            all(_matches(_ID, grant[name]) for name in
                ("route_id", "principal_id", "authority_id", "evidence_id", "test_id"))
            and type(grant["environment"]) is str
            and grant["environment"] in ("isolated", "staging-no-send")
            and _matches(_VERSION, grant["controller_version"])
            and _matches(_COMMIT, grant["controller_commit"])
            and grant["controller_commit"] != "0" * 40
            and type(grant["rights"]) is tuple
            and grant["rights"] == _RIGHTS
        ):
            raise ReceiptRejected("invalid_config")
        self._start = _timestamp(grant["valid_from"])
        self._end = _timestamp(grant["valid_until"])
        if not timedelta(0) < self._end - self._start <= timedelta(hours=24):
            raise ReceiptRejected("invalid_config")
        self._grant = grant
        self._store = store
        self._clock = clock if clock is not None else lambda: datetime.now(timezone.utc)

    def _expected(self, request: dict, principal: str) -> Receipt:
        if not _matches(_ID, principal) or principal != self._grant["principal_id"]:
            raise ReceiptRejected("unauthorized")
        now = self._clock()
        if not isinstance(now, datetime) or now.utcoffset() is None or not self._start <= now < self._end:
            raise ReceiptRejected("outside_grant_window")
        if type(request) is not dict or request.keys() != _REQUEST_FIELDS:
            raise ReceiptRejected("invalid_request")
        test_id, version, digest = (request[key] for key in (
            "test_id", "controller_version", "input_sha256"
        ))
        if not _matches(_ID, test_id) or test_id != self._grant["test_id"]:
            raise ReceiptRejected("wrong_test_id")
        if not _matches(_VERSION, version) or version != self._grant["controller_version"]:
            raise ReceiptRejected("wrong_version")
        expected = synthetic_input_sha256(test_id, version)
        if not _matches(_SHA, digest) or digest != expected:
            raise ReceiptRejected("wrong_hash")
        return Receipt(test_id, _digest({
            "kind": "no-send-receipt-v1", "grant": self._grant, "input_sha256": expected,
        }))

    def issue(self, request: dict, *, authenticated_principal_id: str) -> Receipt:
        receipt = self._expected(request, authenticated_principal_id)
        try:
            inserted = self._store.insert_once(receipt)
        except Exception:
            raise ReceiptRejected("storage_unavailable") from None
        if inserted is False:
            raise ReceiptRejected("replay_rejected")
        if inserted is not True:
            raise ReceiptRejected("storage_unavailable")
        return receipt

    def read_back(self, request: dict, *, authenticated_principal_id: str) -> Receipt:
        expected = self._expected(request, authenticated_principal_id)
        try:
            stored = self._store.read(expected.test_id)
        except Exception:
            raise ReceiptRejected("storage_unavailable") from None
        if stored is None:
            raise ReceiptRejected("receipt_missing")
        if type(stored) is not Receipt or stored != expected:
            raise ReceiptRejected("receipt_mismatch")
        return stored


def synthetic_input_sha256(test_id: str, controller_version: str) -> str:
    """Only the canonical synthetic fixture can be accepted, not caller payloads."""
    if not _matches(_ID, test_id) or not _matches(_VERSION, controller_version):
        raise ReceiptRejected("invalid_fixture")
    return _digest({
        "kind": "synthetic-no-send-v1",
        "test_id": test_id,
        "controller_version": controller_version,
    })
