"""Offline binding of reviewed enrichment rows to the existing variant selector.

Input is the supplied snapshot shape (an object containing a leads list).
A row number, name lookup, rating, URL or missing URL is only a raw hint.
Only the already-authorized private reviewer can supply a VerifiedRow, based
on the current register readback, exact identity and lawful evidence checks.
The digest binds that review to one exact snapshot row; it is not proof of
source authorization. Never deserialize VerifiedRow from this snapshot.
No network calls, automatic review, persistence, or production caller.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
import json
from typing import Mapping

from variant_choice import FactReceipt, LeadTarget, ReadFacts


@dataclass(frozen=True)
class VerifiedRow:
    """Independently reviewed binding; not supplied by raw enrichment JSON."""
    row_number: int
    target: LeadTarget
    row_sha256: str
    receipts: tuple[FactReceipt, ...]


def row_digest(row: Mapping) -> str:
    """Canonical snapshot integrity digest; does not establish trust."""
    return sha256(json.dumps(row, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False)
                  .encode("utf-8")).hexdigest()


def _fresh(value, now):
    return (isinstance(value, datetime) and value.tzinfo is not None
            and value.utcoffset() is not None
            and timedelta(0) <= now - value <= timedelta(hours=24))


def _row_time(row):
    try:
        return datetime.fromisoformat(row["checked_at"].replace("Z", "+00:00"))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _agrees(row, receipt):
    """No data is promoted from a row into a fact receipt."""
    values = receipt.values
    if not isinstance(values, Mapping):
        return False
    if receipt.kind == "website":
        # Null is merely consistent with independently confirmed absence.
        # It can NEVER produce B without the verified separate receipt.
        return (row.get("website_uri", False) is None
                and values.get("status") == "CONFIRMED_ABSENT"
                and values.get("absence_confirmed") is True)
    if receipt.kind == "reviews":
        rival = row.get("best_competitor")
        own, other = row.get("own_user_rating_count"), values.get("competitor_count")
        score = row.get("own_rating")
        return (isinstance(rival, Mapping)
                and type(own) is int and type(values.get("own_count")) is int
                and type(other) is int and type(rival.get("user_rating_count")) is int
                and type(score) in (int, float)
                and type(values.get("own_rating")) in (int, float)
                and own == values["own_count"]
                and score == values["own_rating"]
                and other == rival["user_rating_count"]
                and isinstance(rival.get("name"), str)
                and rival["name"] == values.get("competitor_name")
                # The row does not contain exact comparator locality,
                # branch or coverage evidence. The reviewer must prove
                # all three; variant_choice checks those receipt fields.
                and values.get("best_comparable_confirmed") is True)
    # No review-response observations in the supplied snapshot. Do not
    # infer C or a supplementary unanswered-review claim.
    return False


def snapshot_reader(snapshot: Mapping, reviewed_rows: tuple[VerifiedRow, ...] = (),
                    *, now: datetime) -> ReadFacts:
    """Return a review-only read_facts callback, empty on missing proof.

    The caller is still responsible for the existing current suppression gate
    and verified independent source review. A bare JSON row is never trusted.
    Duplicate/malformed row identifiers or review bindings block the reader.
    This does not import rows or enable any provider.
    """
    if not _fresh(now, now):
        raise ValueError("invalid_snapshot_check_time")
    rows = snapshot.get("leads") if isinstance(snapshot, Mapping) else None
    if not isinstance(rows, list) or len(rows) > 717:
        raise ValueError("invalid_snapshot_rows")
    by_row = {}
    for row in rows:
        number = row.get("draftqueue_row") if isinstance(row, Mapping) else None
        if type(number) is not int or not 2 <= number <= 718 or number in by_row:
            raise ValueError("invalid_or_duplicate_snapshot_row")
        by_row[number] = row
    bindings = {}
    bound_rows = set()
    for review in reviewed_rows:
        if (not isinstance(review, VerifiedRow)
                or not isinstance(review.target, LeadTarget)
                or type(review.row_number) is not int
                or review.row_number not in by_row
                or not isinstance(review.target.reference, str)
                or not review.target.reference.strip()
                or review.target.reference in bindings
                or review.row_number in bound_rows):
            raise ValueError("invalid_or_duplicate_review_binding")
        bindings[review.target.reference] = review
        bound_rows.add(review.row_number)

    def read_facts(target):
        if not isinstance(target, LeadTarget) or target.register_status != "nieuw":
            return ()
        review = bindings.get(target.reference)
        if review is None or review.target != target:
            return ()
        row = by_row[review.row_number]
        if any(not isinstance(row.get(field), str)
               or not isinstance(getattr(target, field), str)
               or not getattr(target, field).strip()
               or row[field] != getattr(target, field)
               for field in ("company", "place", "branch")):
            return ()
        if row.get("business_status") != "OPERATIONAL":
            return ()
        checked = _row_time(row)
        if not _fresh(checked, now):
            return ()
        try:
            if row_digest(row) != review.row_sha256:
                return ()
        except (TypeError, ValueError):
            return ()

        receipts = review.receipts
        if (not isinstance(receipts, tuple) or len(receipts) > 3
                or not all(isinstance(r, FactReceipt)
                           and isinstance(r.kind, str) for r in receipts)
                or len({r.kind for r in receipts}) != len(receipts)):
            return ()
        # If a reviewed fact is inconsistent, stop rather than fall back to
        # a different variant from conflicting evidence.
        if not all(r.reference == target.reference
                   and r.source_authorized is True and r.exact_match is True
                   and _fresh(r.checked_at, now) and r.checked_at >= checked
                   and _agrees(row, r) for r in receipts):
            return ()
        return receipts

    return read_facts
