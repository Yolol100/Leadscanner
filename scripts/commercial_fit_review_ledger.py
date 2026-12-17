"""Authenticated, append-only local audit ledger for commercial-fit decisions.

This module is an offline persistence component, not an HTTP server or identity
provider. It accepts only short-lived HMAC assertions issued by a trusted
authentication gateway after that gateway has authenticated the human reviewer.
The gateway secret must be provisioned out-of-band; no secret is stored here.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from commercial_fit_review import finalize_human_review


SCHEMA = """
CREATE TABLE IF NOT EXISTS review_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    packet_fingerprint TEXT NOT NULL UNIQUE,
    decision TEXT NOT NULL CHECK (decision IN ('APPROVE_POTENTIAL_FIT', 'REJECT_POTENTIAL_FIT')),
    reviewer_issuer TEXT NOT NULL,
    reviewer_subject TEXT NOT NULL,
    reviewer_token_id TEXT NOT NULL UNIQUE,
    reviewed_at TEXT NOT NULL,
    evidence_refs_json TEXT NOT NULL,
    previous_hash TEXT NOT NULL,
    event_hash TEXT NOT NULL UNIQUE
);
CREATE TRIGGER IF NOT EXISTS review_events_no_update
BEFORE UPDATE ON review_events BEGIN
    SELECT RAISE(ABORT, 'review_ledger_append_only');
END;
CREATE TRIGGER IF NOT EXISTS review_events_no_delete
BEFORE DELETE ON review_events BEGIN
    SELECT RAISE(ABORT, 'review_ledger_append_only');
END;
"""


def _b64decode(value):
    if (not isinstance(value, str) or not value or len(value) > 12000
            or not re.fullmatch(r"[A-Za-z0-9_-]+", value)):
        raise ValueError("review_assertion_invalid")
    try:
        decoded = base64.b64decode(
            value + "=" * (-len(value) % 4), altchars=b"-_", validate=True
        )
    except (ValueError, base64.binascii.Error):
        raise ValueError("review_assertion_invalid") from None
    if base64.urlsafe_b64encode(decoded).decode("ascii").rstrip("=") != value:
        raise ValueError("review_assertion_noncanonical")
    return decoded


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("review_assertion_duplicate_claim")
        result[key] = value
    return result


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":")).encode("utf-8")


def verify_reviewer_assertion(assertion, *, secret, issuer, audience, now=None):
    """Verify gateway-signed reviewer identity, audience, role and expiry."""
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise ValueError("review_gateway_secret_invalid")
    if not isinstance(assertion, str) or assertion.count(".") != 1:
        raise ValueError("review_assertion_invalid")
    payload_part, signature_part = assertion.split(".", 1)
    if len(payload_part) > 8192:
        raise ValueError("review_assertion_too_large")
    payload_bytes = _b64decode(payload_part)
    supplied_signature = _b64decode(signature_part)
    if len(supplied_signature) != hashlib.sha256().digest_size:
        raise ValueError("review_assertion_signature_invalid")
    expected_signature = hmac.new(secret, payload_part.encode("ascii"),
                                  hashlib.sha256).digest()
    if not hmac.compare_digest(supplied_signature, expected_signature):
        raise ValueError("review_assertion_signature_invalid")
    try:
        claims = json.loads(payload_bytes, object_pairs_hook=_unique_json_object)
    except (TypeError, ValueError):
        raise ValueError("review_assertion_payload_invalid") from None
    if not isinstance(claims, dict):
        raise ValueError("review_assertion_payload_invalid")
    required = {"iss", "aud", "sub", "role", "iat", "exp", "jti"}
    if set(claims) != required:
        raise ValueError("review_assertion_claims_missing_or_unexpected")
    if claims["iss"] != issuer or claims["aud"] != audience or claims["role"] != "commercial_fit_reviewer":
        raise ValueError("review_assertion_scope_invalid")
    if (not isinstance(claims["iss"], str) or not claims["iss"].strip()
            or not isinstance(claims["aud"], str) or not claims["aud"].strip()
            or not isinstance(claims["sub"], str) or not claims["sub"].strip()
            or len(claims["sub"]) > 200
            or not isinstance(claims["jti"], str) or not claims["jti"].strip()
            or len(claims["jti"]) > 200
            or type(claims["iat"]) is not int or type(claims["exp"]) is not int
            or claims["exp"] <= claims["iat"]):
        raise ValueError("review_assertion_claims_invalid")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("review_clock_timezone_required")
    current_ts = int(current.timestamp())
    if claims["iat"] > current_ts + 60 or claims["exp"] <= current_ts:
        raise ValueError("review_assertion_expired_or_future")
    if claims["exp"] - claims["iat"] > 900:
        raise ValueError("review_assertion_lifetime_too_long")
    return {
        "issuer": claims["iss"],
        "subject": claims["sub"],
        "token_id": claims["jti"],
    }


def _event_hash(event):
    return hashlib.sha256(_canonical(event)).hexdigest()


def record_human_review(
    packet,
    *,
    decision,
    reviewed_evidence_refs,
    score_fingerprint_value,
    reviewed_at,
    reviewer_assertion,
    database_path,
    gateway_secret,
    trusted_issuer,
    expected_audience,
    now=None,
):
    """Verify reviewer assertion, validate decision and append immutable event."""
    current = now or datetime.now(timezone.utc)
    reviewer = verify_reviewer_assertion(
        reviewer_assertion,
        secret=gateway_secret,
        issuer=trusted_issuer,
        audience=expected_audience,
        now=current,
    )
    result = finalize_human_review(
        packet,
        reviewer_id=reviewer["subject"],
        decision=decision,
        reviewed_evidence_refs=reviewed_evidence_refs,
        score_fingerprint_value=score_fingerprint_value,
        reviewed_at=reviewed_at,
        now=current,
    )
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise ValueError("review_ledger_symlink_blocked")
    connection = sqlite3.connect(str(path), timeout=10, isolation_level=None)
    try:
        path.chmod(0o600)
    except OSError:
        connection.close()
        raise ValueError("review_ledger_permissions_failed") from None
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute(
            "SELECT event_hash FROM review_events ORDER BY event_id DESC LIMIT 1"
        ).fetchone()
        previous_hash = previous[0] if previous else "0" * 64
        event = {
            "packet_fingerprint": packet["score_fingerprint"],
            "decision": decision,
            "reviewer_issuer": reviewer["issuer"],
            "reviewer_subject": reviewer["subject"],
            "reviewer_token_id": reviewer["token_id"],
            "reviewed_at": result["reviewed_at"],
            "evidence_refs": sorted(reviewed_evidence_refs),
            "previous_hash": previous_hash,
        }
        event_hash = _event_hash(event)
        connection.execute(
            """INSERT INTO review_events
            (packet_fingerprint, decision, reviewer_issuer, reviewer_subject,
             reviewer_token_id, reviewed_at, evidence_refs_json, previous_hash, event_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event["packet_fingerprint"], event["decision"],
                event["reviewer_issuer"], event["reviewer_subject"],
                event["reviewer_token_id"], event["reviewed_at"],
                json.dumps(event["evidence_refs"], separators=(",", ":")),
                event["previous_hash"], event_hash,
            ),
        )
        connection.execute("COMMIT")
        result["audit_event_hash"] = event_hash
        result["audit_event_id"] = connection.execute(
            "SELECT event_id FROM review_events WHERE event_hash = ?", (event_hash,)
        ).fetchone()[0]
        result["audit_persisted"] = True
        return result
    except Exception:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
    finally:
        connection.close()


def verify_review_ledger(database_path):
    """Verify append-only chain and return counts without exposing reviewer IDs."""
    connection = sqlite3.connect(str(database_path))
    try:
        rows = connection.execute(
            """SELECT packet_fingerprint, decision, reviewer_issuer,
                      reviewer_subject, reviewer_token_id, reviewed_at,
                      evidence_refs_json, previous_hash, event_hash
               FROM review_events ORDER BY event_id"""
        ).fetchall()
    finally:
        connection.close()
    previous_hash = "0" * 64
    seen_packets, seen_tokens = set(), set()
    for row in rows:
        packet, decision, issuer, subject, token_id, stamp, refs_raw, prev, digest = row
        if packet in seen_packets or token_id in seen_tokens:
            return {"valid": False, "events": len(rows), "reason": "duplicate_identity"}
        try:
            refs = json.loads(refs_raw)
            parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return {"valid": False, "events": len(rows), "reason": "payload_invalid"}
        if (not isinstance(refs, list) or not refs or parsed.tzinfo is None
                or prev != previous_hash
                or decision not in {"APPROVE_POTENTIAL_FIT", "REJECT_POTENTIAL_FIT"}
                or not issuer or not subject or not token_id):
            return {"valid": False, "events": len(rows), "reason": "chain_invalid"}
        event = {
            "packet_fingerprint": packet,
            "decision": decision,
            "reviewer_issuer": issuer,
            "reviewer_subject": subject,
            "reviewer_token_id": token_id,
            "reviewed_at": stamp,
            "evidence_refs": refs,
            "previous_hash": prev,
        }
        expected = _event_hash(event)
        if not hmac.compare_digest(expected, digest):
            return {"valid": False, "events": len(rows), "reason": "hash_mismatch"}
        previous_hash = digest
        seen_packets.add(packet)
        seen_tokens.add(token_id)
    return {"valid": True, "events": len(rows), "head_hash": previous_hash}
