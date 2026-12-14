"""Prepare a grounded Gmail draft payload; never send mail."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from business_contacts import valid_general_email
from dedupe_preflight import normalize_domain
from .contact_policy import evaluate_contact_rights

SERVICE_LABELS = {
    "WEBSITE": "websiteverbeteringen",
    "WEBSHOP": "webshopverbeteringen",
    "SEO_LOCAL": "lokale vindbaarheid",
    "CONVERSION": "contact- en aanvraagroutes",
}


def _clean(value, limit):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text or len(text) > limit or any(ord(ch) < 32 for ch in text):
        raise ValueError("DRAFT_CONTENT_INVALID")
    if re.search(r"\[[^]]+\]|\{[^}]+\}", text):
        raise ValueError("DRAFT_PLACEHOLDER_PRESENT")
    return text


def build_gmail_draft(lead: dict, opportunity: dict, permission: dict,
                      sender: dict, *, now=None) -> dict:
    """Build one individually reviewed, source-bound email draft.

    A Gmail draft is not sent. The authenticated mailbox owner must review and
    manually send it; this package has no send method or campaign scheduler.
    """
    gate = evaluate_contact_rights(lead, permission, now=now)
    if not gate["eligible"]:
        raise PermissionError(gate["reason"])
    if not isinstance(opportunity, dict):
        raise ValueError("DRAFT_OPPORTUNITY_REQUIRED")
    lead_id = str(lead.get("lead_id") or "")
    if (str(opportunity.get("lead_id") or "") != lead_id
            or str(permission.get("lead_id") or "") != lead_id):
        raise ValueError("DRAFT_LEAD_BINDING_MISMATCH")
    if (str(opportunity.get("review_status") or "").upper() != "CONFIRMED"
            or not opportunity.get("reviewed_by") or not opportunity.get("reviewed_at")):
        raise PermissionError("OPPORTUNITY_NOT_CONFIRMED")
    if not isinstance(sender, dict):
        raise ValueError("DRAFT_SENDER_INVALID")

    company = _clean(lead.get("company"), 160)
    to_email = str(lead.get("email") or "").strip()
    if not valid_general_email(to_email) or to_email.split("@", 1)[0].casefold() not in {"info", "contact"}:
        raise ValueError("DRAFT_RECIPIENT_INVALID")
    sender_name = _clean(sender.get("name"), 80)
    from_email = str(sender.get("email") or "").strip()
    if (not valid_general_email(from_email) or sender.get("verified_alias") is not True
            or sender.get("is_primary") is not True):
        raise PermissionError("PRIMARY_GMAIL_SENDER_NOT_VERIFIED")

    service = str(opportunity.get("service") or "").upper()
    if service not in SERVICE_LABELS:
        raise ValueError("DRAFT_SERVICE_INVALID")
    summary = _clean(opportunity.get("finding_summary"), 200)
    excerpt = _clean(opportunity.get("exact_excerpt"), 180)
    source_url = str(opportunity.get("source_url") or "").strip()
    if (not source_url.startswith("https://")
            or normalize_domain(source_url) != normalize_domain(str(lead.get("website") or ""))):
        raise ValueError("DRAFT_SOURCE_NOT_FIRST_PARTY")
    digest = str(opportunity.get("evidence_sha256") or "").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("DRAFT_EVIDENCE_HASH_INVALID")

    subject = "Vraag over de website van " + company
    body = (
        "Goedendag,\n\n"
        "Bij een controle van de website van " + company + " zag ik dit concrete punt: "
        + summary + ".\n"
        + "Op de pagina staat: “" + excerpt + "”\n"
        + "Bron: " + source_url + "\n\n"
        + "Webactueel helpt lokale bedrijven met " + SERVICE_LABELS[service] + ". "
        + "Ik kan kort toelichten welke gerichte verbetering hierbij past. "
        + "Is het nuttig als ik die toelichting toestuur?\n\n"
        + "Met vriendelijke groet,\n" + sender_name + "\nWebactueel\n\n"
        + "Wilt u geen verdere commerciële e-mails ontvangen? Antwoord met 'afmelden'.")
    if len(body.split()) > 120:
        raise ValueError("DRAFT_WORD_LIMIT_EXCEEDED")
    if any(token in body.casefold() for token in ("gegarandeerd", "zeker meer omzet", "onzichtbaar voor chatgpt")):
        raise ValueError("DRAFT_UNSUPPORTED_CLAIM")

    body_sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    permission_id = str(permission.get("permission_id") or "")
    opportunity_id = str(opportunity.get("opportunity_id") or "")
    if not all((permission_id, opportunity_id, lead_id)):
        raise ValueError("DRAFT_BINDING_MISSING")
    draft_id = "draft-" + hashlib.sha256(
        (lead_id + "|" + permission_id + "|" + opportunity_id + "|" + body_sha).encode("utf-8")
    ).hexdigest()[:32]
    created_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    return {
        "draft_id": draft_id,
        "lead_id": lead_id,
        "permission_id": permission_id,
        "opportunity_id": opportunity_id,
        "to_email": to_email,
        "from_email": from_email,
        "subject": subject,
        "body": body,
        "body_sha256": body_sha,
        "source_url": source_url,
        "evidence_sha256": digest,
        "status": "READY_FOR_REVIEW",
        "created_at": created_at,
        "unsubscribe_method": "REPLY_EMAIL",
        "sender_name": sender_name,
        "manual_send_required": True,
        "sent": False,
    }


def gmail_connector_payload(draft: dict) -> dict:
    """Return fields for Gmail create_draft; never call send_draft."""
    if not isinstance(draft, dict) or draft.get("status") != "READY_FOR_REVIEW" or draft.get("sent") is not False:
        raise ValueError("GMAIL_DRAFT_STATE_INVALID")
    return {
        "to": draft["to_email"],
        "subject": draft["subject"],
        "body": draft["body"],
        "content_type": "text/plain",
    }
