"""Read-only, evidence-gated A/B/C/D selection for DraftPreview.

This module never obtains access to a provider, renders mail, writes a register
or sends anything. The optional read_facts callback is a seam for the existing
authorized provider, when separately released. Until then it is not configured.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from typing import Callable, Mapping
from urllib.parse import urlsplit


@dataclass(frozen=True)
class LeadTarget:
    reference: str
    company: str
    place: str
    branch: str
    register_status: str


@dataclass(frozen=True)
class FactReceipt:
    reference: str
    kind: str
    source_url: str
    checked_at: datetime
    source_authorized: bool
    exact_match: bool
    values: Mapping


@dataclass(frozen=True)
class Decision:
    variant: str | None
    reason: str
    sources: tuple[str, ...] = ()
    unanswered_reviews: int | None = None
    followup_description: str | None = None


ReadFacts = Callable[[LeadTarget], tuple[FactReceipt, ...]]
_VALID_KINDS = frozenset({"website", "reviews", "followup"})


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _norm(value):
    return _text(value).casefold()


def _url_valid(value):
    try:
        parsed = urlsplit(_text(value))
        return (parsed.scheme in ("http", "https") and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None)
    except (ValueError, TypeError):
        return False


def _at_aware(value):
    return (isinstance(value, datetime) and value.tzinfo is not None
            and value.utcoffset() is not None)


def _receipt_valid(receipt, target, now, kind):
    return (
        isinstance(receipt, FactReceipt)
        and receipt.reference == target.reference
        and receipt.kind == kind
        and receipt.source_authorized is True
        and receipt.exact_match is True
        and _url_valid(receipt.source_url)
        and _at_aware(receipt.checked_at)
        and timedelta(0) <= now - receipt.checked_at <= timedelta(hours=24)
        and isinstance(receipt.values, Mapping)
    )


def _single(receipts, kind, target, now):
    # Conflicting/duplicate or malformed observations never become evidence.
    matches = [r for r in receipts if isinstance(r, FactReceipt) and r.kind == kind]
    if len(matches) != 1:
        return None
    return matches[0] if _receipt_valid(matches[0], target, now, kind) else None


def _count(value):
    # True/False are not observed counts.
    return value if type(value) is int and value >= 0 else None


def _rating(value):
    if type(value) not in (int, float, Decimal):
        return None
    try:
        rating = Decimal(str(value))
        return rating if rating.is_finite() and 0 <= rating <= 5 else None
    except (InvalidOperation, ValueError):
        return None


def _confirmed_absence(receipt):
    # NOT_FOUND, null, HTTP failure and the lack of an old website field are
    # insufficient; the source must have independently confirmed absence.
    return (receipt is not None
            and receipt.values.get("status") == "CONFIRMED_ABSENT"
            and receipt.values.get("absence_confirmed") is True)


def _review_gap(receipt, target):
    if receipt is None:
        return False
    v = receipt.values
    own = _count(v.get("own_count"))
    rival = _count(v.get("competitor_count"))
    rating = _rating(v.get("own_rating"))
    rival_name = _norm(v.get("competitor_name"))
    return (
        own is not None and rival is not None and rival > 0
        and rating is not None and rating >= Decimal("4.5")
        and own * 5 < rival * 2
        and bool(rival_name) and rival_name != _norm(target.company)
        and _norm(v.get("competitor_place")) == _norm(target.place)
        and _norm(v.get("competitor_branch")) == _norm(target.branch)
        and v.get("best_comparable_confirmed") is True
    )


def _unanswered(receipt):
    if receipt is None or receipt.values.get("public_visible_verified") is not True:
        return None
    count = _count(receipt.values.get("unanswered_count"))
    return count if count is not None and count > 0 else None


def _explicit_followup(receipt):
    if receipt is None or receipt.values.get("public_visible_verified") is not True:
        return None
    if receipt.values.get("followup_fact_observed") is not True:
        return None
    return _text(receipt.values.get("description")) or None


def _observed_defect(receipt, target, now):
    # This evidence is supplied by the independent manual check only; the
    # automatic fact callback cannot produce D. A screenshot string, path,
    # stale SEO warning or placeholder is not sufficient. The human observer
    # must verify what the actual image demonstrates; bytes alone prove no defect.
    if not _receipt_valid(receipt, target, now, "defect"):
        return False
    v = receipt.values
    screenshot = v.get("screenshot_bytes")
    if not isinstance(screenshot, bytes) or len(screenshot) < 24:
        return False
    mime = v.get("screenshot_mime")
    if mime == "image/png":
        image = screenshot.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in screenshot[-16:]
    elif mime == "image/jpeg":
        image = screenshot.startswith(b"\xff\xd8") and screenshot.endswith(b"\xff\xd9")
    else:
        return False
    return (
        v.get("observer_verified") is True
        and v.get("functional_defect_observed") is True
        and bool(_text(v.get("description")))
        and image
        and v.get("screenshot_sha256") == sha256(screenshot).hexdigest()
    )


def choose_variant(target: LeadTarget, *, read_facts: ReadFacts | None = None,
                   defect_receipt: FactReceipt | None = None,
                   now: datetime | None = None) -> Decision:
    """Return B > D > A > C > None, without contacting or mutating a lead.

    The caller must already have completed the existing suppression/readback
    gate and supply a current register_status of "nieuw"; missing or unknown
    status blocks before invoking the provider.
    A real provider is not currently enabled. An injected read-only callback
    is called once to acquire same-target website/review/competitor/reply
    receipts after the existing provider authorization/freshness checks.
    """
    if not isinstance(target, LeadTarget):
        return Decision(None, "INVALID_TARGET")
    if target.register_status != "nieuw":
        return Decision(None, "REGISTER_NOT_NEW")
    if not all(_text(v) for v in (target.reference, target.company, target.place, target.branch)):
        return Decision(None, "IDENTITY_INCOMPLETE")
    now = datetime.now(timezone.utc) if now is None else now
    if not _at_aware(now):
        return Decision(None, "INVALID_CHECK_TIME")

    provider_status = "BLOCKED_PROVIDER"
    receipts = ()
    if read_facts is not None:
        try:
            supplied = read_facts(target)
            # Bounded, typed output. No retry or fallback provider if the
            # authorized route fails or returns malformed data.
            if (isinstance(supplied, tuple) and len(supplied) <= 3
                    and all(isinstance(r, FactReceipt) and r.kind in _VALID_KINDS
                            for r in supplied)):
                receipts = supplied
                provider_status = "NO_PROVEN_FACT"
            else:
                provider_status = "INVALID_PROVIDER_RECEIPTS"
        except Exception:
            provider_status = "PROVIDER_ERROR"

    website = _single(receipts, "website", target, now)
    reviews = _single(receipts, "reviews", target, now)
    followup = _single(receipts, "followup", target, now)
    count = _unanswered(followup)

    if _confirmed_absence(website):
        return Decision("B", "WEBSITE_ABSENCE_CONFIRMED", (website.source_url,))
    if _observed_defect(defect_receipt, target, now):
        return Decision("D", "FUNCTIONAL_DEFECT_OBSERVED", (defect_receipt.source_url,))
    if _review_gap(reviews, target):
        sources = (reviews.source_url,) if count is None else (reviews.source_url, followup.source_url)
        return Decision("A", "REVIEW_GAP_CONFIRMED", sources, count)
    if count is not None:
        return Decision("C", "UNANSWERED_REVIEWS_OBSERVED", (followup.source_url,), count)
    description = _explicit_followup(followup)
    if description is not None:
        return Decision("C", "VISIBLE_FOLLOWUP_OBSERVED", (followup.source_url,),
                        followup_description=description)
    return Decision(None, provider_status)
