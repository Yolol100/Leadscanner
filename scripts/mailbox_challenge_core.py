"""Offline-only mailbox challenge core; no sender, HTTP or production store."""
from __future__ import annotations
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
import hashlib, hmac, re, secrets
from typing import Protocol

MAX_TTL = timedelta(hours=24)
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s.]+(?:\.[^@\s.]+)+$")

@dataclass(frozen=True)
class Challenge:
    verification_id: str
    lead_key_hmac: str
    address_hmac: str
    token_hmac: str
    method_version: str
    issued_at: datetime
    expires_at: datetime
    status: str = "PENDING"
    confirmed_at: datetime | None = None

class ChallengeStore(Protocol):
    def put_if_no_pending(self, challenge: Challenge) -> bool: ...
    def get(self, verification_id: str) -> Challenge | None: ...
    def consume_if_pending(self, verification_id: str, confirmed_at: datetime) -> bool: ...

class InMemoryChallengeStore:
    """Test-only store; never use for production persistence."""
    def __init__(self):
        self._items: dict[str, Challenge] = {}
    def put_if_no_pending(self, challenge):
        for item in self._items.values():
            if item.lead_key_hmac == challenge.lead_key_hmac and item.address_hmac == challenge.address_hmac and item.status == "PENDING":
                return False
        self._items[challenge.verification_id] = challenge
        return True
    def get(self, verification_id):
        return self._items.get(verification_id)
    def consume_if_pending(self, verification_id, confirmed_at):
        current = self._items.get(verification_id)
        if current is None or current.status != "PENDING":
            return False
        self._items[verification_id] = replace(current, status="VERIFIED", confirmed_at=confirmed_at)
        return True

@dataclass(frozen=True)
class IssueResult:
    status: str
    verification_id: str | None = None
    token: str | None = None
    expires_at: datetime | None = None

@dataclass(frozen=True)
class ConfirmationResult:
    status: str
    verified: bool = False

def _utc(value):
    value = value or datetime.now(timezone.utc)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timezone_required")
    return value.astimezone(timezone.utc)

def _key(secret):
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise ValueError("hmac_key_too_short")
    return secret

def _digest(secret, purpose, value):
    return hmac.new(secret, (purpose + "\0" + value).encode("utf-8"), hashlib.sha256).hexdigest()

def _identity(lead_key, address):
    if not isinstance(lead_key, str) or not lead_key.strip():
        raise ValueError("lead_key_invalid")
    if not isinstance(address, str):
        raise ValueError("address_invalid")
    normalized = address.strip().casefold()
    if len(normalized) > 254 or not _EMAIL.fullmatch(normalized):
        raise ValueError("address_invalid")
    return lead_key.strip(), normalized

def issue_challenge(store, *, secret, lead_key, address, suppressed, now=None, ttl=timedelta(hours=24)):
    """Prepare a challenge only; no delivery or sending occurs."""
    secret = _key(secret)
    if suppressed:
        return IssueResult("SUPPRESSED")
    if not isinstance(ttl, timedelta) or ttl <= timedelta(0) or ttl > MAX_TTL:
        raise ValueError("ttl_out_of_range")
    lead, mailbox = _identity(lead_key, address)
    issued = _utc(now)
    expires = issued + ttl
    token = secrets.token_urlsafe(32)
    challenge = Challenge(
        verification_id=secrets.token_hex(16),
        lead_key_hmac=_digest(secret, "lead", lead),
        address_hmac=_digest(secret, "address", mailbox),
        token_hmac=_digest(secret, "token", token),
        method_version="mailbox-confirmation-v1-offline-core",
        issued_at=issued, expires_at=expires,
    )
    if not store.put_if_no_pending(challenge):
        return IssueResult("PENDING_EXISTS")
    return IssueResult("PREPARED_NOT_SENT", challenge.verification_id, token, expires)

def preview_get(store, verification_id):
    """GET/link-scanner preview never consumes or verifies a challenge."""
    return ConfirmationResult("CONFIRMATION_REQUIRED")

def confirm_post(store, *, secret, verification_id, token, lead_key, address, suppressed, now=None):
    """Consume only on an explicit POST-equivalent call."""
    secret = _key(secret)
    if suppressed:
        return ConfirmationResult("SUPPRESSED")
    if not all(isinstance(x, str) and x for x in (verification_id, token)):
        return ConfirmationResult("INVALID")
    try:
        lead, mailbox = _identity(lead_key, address)
    except ValueError:
        return ConfirmationResult("INVALID")
    item = store.get(verification_id)
    if item is None:
        return ConfirmationResult("INVALID")
    if item.status != "PENDING":
        return ConfirmationResult("REPLAY_REJECTED")
    current = _utc(now)
    if current >= item.expires_at:
        return ConfirmationResult("EXPIRED")
    expected = (_digest(secret, "token", token), _digest(secret, "lead", lead), _digest(secret, "address", mailbox))
    actual = (item.token_hmac, item.lead_key_hmac, item.address_hmac)
    if not all(hmac.compare_digest(a, b) for a, b in zip(expected, actual)):
        return ConfirmationResult("MISMATCH")
    if not store.consume_if_pending(verification_id, current):
        return ConfirmationResult("REPLAY_REJECTED")
    return ConfirmationResult("VERIFIED", verified=True)
