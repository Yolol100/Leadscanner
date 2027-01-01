#!/usr/bin/env python3
"""Individual, offline, review-only draft text. Never acquire or send addresses."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from collections.abc import Mapping

from draft_queue_schema import DRAFT_QUEUE_HEADERS
from outreach_send import has_send_basis
from variant_choice import (
    LeadTarget, choose_variant, _at_aware, _receipt_valid, _single, _url_valid,
)

TEMPLATE_PATH = Path(__file__).resolve().parents[1] / "templates" / "definitief-sjabloon.md"
REQUIRED = ("reference", "company", "email", "source_url", "plaats", "branch", "dienst")


def _line(value):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value or any(c in value for c in "[]") or any(ord(c) < 32 for c in value):
        return ""
    return value


def _norm(value):
    return _line(value).casefold()


def _number(value):
    return format(value, ",d").replace(",", ".")


def _score(value):
    text = format(Decimal(str(value)), "f")
    return (text if "." in text else text + ".0").replace(".", ",")


def _template(variant):
    text = TEMPLATE_PATH.read_text(encoding="utf-8")
    sections = re.findall(
        r"^### Variant ([ABCD]) — [^\n]+$\n(.*?)(?=^### Variant [ABCD] —|\Z)",
        text, re.MULTILINE | re.DOTALL)
    if sorted(key for key, _ in sections) != list("ABCD"):
        raise ValueError("template_variants_invalid")
    section = dict(sections)[variant]
    subjects = re.findall(r"^\*\*Onderwerp:\*\* ([^\n]+)$", section, re.MULTILINE)
    body = re.findall(
        r"^Hallo \[naam\],\n.*?^Groet,\nAndrew Baeten$",
        section, re.MULTILINE | re.DOTALL)
    if len(subjects) != 1 or len(body) != 1:
        raise ValueError("template_section_invalid")
    return subjects[0], body[0]


def _queue_is_clear(snapshot, target, record):
    # Only a separately reviewed, immutable current snapshot is accepted.
    # Never contact Sheets, modify rows or create a queue-format output.
    if (type(snapshot) is not tuple or not snapshot
            or snapshot[0] != tuple(DRAFT_QUEUE_HEADERS)):
        return False
    ids, addresses = set(), set()
    for row in snapshot[1:]:
        if type(row) is not tuple or len(row) != len(DRAFT_QUEUE_HEADERS):
            return False
        if not all(isinstance(v, str) for v in row):
            return False
        draft_id, _, company, email, source_url, *_ = row
        address = _norm(email)
        if not _line(draft_id) or not address or draft_id in ids or address in addresses:
            return False
        ids.add(draft_id)
        addresses.add(address)
        if (draft_id == target.reference or address == _norm(record["email"])
                or (_norm(company) == _norm(target.company)
                    and _norm(source_url) == _norm(record["source_url"]))):
            return False
    return True


def _eligible(record, target, receipt, now):
    if not _receipt_valid(receipt, target, now, "review_eligibility"):
        return False
    values = receipt.values
    return (
        values.get("identity_verified") is True
        and values.get("suppression_complete") is True
        and values.get("suppressed") is False
        and values.get("already_drafted") is False
        and values.get("legal_basis_reviewed") is True
        and _norm(values.get("recipient")) == _norm(record["email"])
        and _norm(values.get("service_label")) == _norm(record["dienst"])
        and has_send_basis(values)
    )


def render_record(record, variant=None, *, target=None, receipts=(),
                  defect_receipt=None, eligibility_receipt=None,
                  queue_snapshot=None, now=None):
    """Render at most one manually evidenced, lawful private review.

    Inputs must already have been independently verified; typed receipts
    and bools are not proof of a real-world acquisition. No provider is
    configured. Neither recipient nor queue-format row is returned.
    """
    if variant is not None:
        return None, "LEGACY_ORDER_DISABLED"
    if not isinstance(record, Mapping) or not isinstance(target, LeadTarget):
        return None, "INVALID_REVIEW_INPUT"
    for field in REQUIRED:
        if not _line(record.get(field)):
            return None, "REVIEW_REQUIRED_FIELD_" + field
    if (target.register_status != "nieuw"
            or target.reference != record["reference"]
            or _norm(target.company) != _norm(record["company"])
            or _norm(target.place) != _norm(record["plaats"])
            or _norm(target.branch) != _norm(record["branch"])
            or not _url_valid(record["source_url"])):
        return None, "IDENTITY_OR_REGISTER_NOT_VERIFIED"
    now = datetime.now(timezone.utc) if now is None else now
    if not _at_aware(now) or not _eligible(record, target, eligibility_receipt, now):
        return None, "LEGAL_ELIGIBILITY_OR_SUPPRESSION_UNPROVEN"
    if not _queue_is_clear(queue_snapshot, target, record):
        return None, "QUEUE_DUPLICATE_OR_SNAPSHOT_UNVERIFIED"

    decision = choose_variant(
        target, read_facts=lambda _: receipts,
        defect_receipt=defect_receipt, now=now)
    selected = decision.variant
    if not selected:
        return None, decision.reason

    try:
        subject, body = _template(selected)
        name = _line(record.get("naam")) if eligibility_receipt.values.get("name_verified") is True else ""
        body = body.replace("Hallo [naam],", "Hallo " + name + "," if name else "Hallo,", 1)
        replacements = {
            "[dienst]": _line(record["dienst"]), "[plaats]": _line(target.place),
            "[bedrijfsnaam]": _line(target.company),
        }
        attachment_required = False

        if selected == "A":
            reviews = _single(receipts, "reviews", target, now).values
            rival = _line(reviews.get("competitor_name"))
            if not rival:
                return None, "INVALID_REVIEW_FACT_TEXT"
            body = body.replace("[aantal]", _number(reviews["own_count"]), 1)
            body = body.replace("[score]", _score(reviews["own_rating"]), 1)
            body = body.replace("[concurrent, zelfde plaats en branche]", rival, 1)
            body = body.replace("[aantal]", _number(reviews["competitor_count"]), 1)
            optional = ' [Tweede gat, alleen als bewezen: "En op je laatste [aantal] reviews staat nog geen reactie."]'
            followup = _single(receipts, "followup", target, now)
            if (followup and decision.unanswered_reviews and
                    followup.values.get("latest_reviews_verified") is True):
                body = body.replace(optional, " En op je laatste " +
                                    _number(decision.unanswered_reviews) +
                                    " reviews staat nog geen reactie.")
            else:
                body = body.replace(optional, "")
        elif selected == "B":
            website = _single(receipts, "website", target, now).values
            if (website.get("sketch_verified") is not True
                    or not _line(website.get("sketch_evidence"))
                    or website.get("listing_without_application_button_verified") is not True):
                return None, "B_SKETCH_OR_LISTING_PROOF_MISSING"
        elif selected == "C":
            followup = _single(receipts, "followup", target, now).values
            if followup.get("passive_observation") is not True:
                return None, "C_PASSIVE_OBSERVATION_UNPROVEN"
            if decision.unanswered_reviews:
                n = _number(decision.unanswered_reviews)
                detail = ("je laatste " + n + " reviews hebben geen reactie"
                          if followup.get("latest_reviews_verified") is True
                          else "op " + n + " reviews staat geen reactie")
            else:
                detail = _line(decision.followup_description)
            if not detail:
                return None, "INVALID_FOLLOWUP_FACT_TEXT"
            body, count = re.subn(r"\[bewezen openbaar feit[^\]]+\]", lambda _: detail, body, count=1)
            if count != 1:
                return None, "TEMPLATE_PLACEHOLDER_MISMATCH"
        elif selected == "D":
            facts = defect_receipt.values
            detail = _line(facts.get("description"))
            if not detail or facts.get("mobile_observed") is not True:
                return None, "D_MOBILE_OBSERVATION_UNPROVEN"
            if facts.get("mobile_application_button_defect") is not True:
                subject = detail
            body, count = re.subn(r"\[één concreet bewezen defect[^\]]+\]", lambda _: detail, body, count=1)
            if count != 1:
                return None, "TEMPLATE_PLACEHOLDER_MISMATCH"
            attachment_required = True
        for old, new in replacements.items():
            if not new:
                return None, "INVALID_REVIEW_FACT_TEXT"
            subject = subject.replace(old, new)
            body = body.replace(old, new)
        if "[" in subject + body or "]" in subject + body:
            return None, "TEMPLATE_PLACEHOLDER_MISMATCH"
        return {
            "subject": subject, "body": body, "variant": selected,
            "review_only": True, "send_allowed": False,
            "attachment_required": attachment_required,
        }, None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None, "REVIEW_TEMPLATE_OR_FACT_INVALID"


def main():
    # Former file/batch generator must not recreate send-ready drafts.
    print("DRAFT_GENERATOR=BLOCKED_INDIVIDUAL_REVIEW_REQUIRED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
