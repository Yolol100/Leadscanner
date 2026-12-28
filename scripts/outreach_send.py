"""Owner-gated SEND policy engine.

This module contains no mail transport. It plans and validates send actions
for tests and future provider integration; the owner command always fails
closed until a reviewed transport and persistent stores exist.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

MAX_DAILY_SENDS = 450
FOLLOWUP_DELAY = timedelta(days=4)
SEND_ENABLED_ENV = "LEAD_SEND_ENABLED"
TEMPLATE_PATH = Path(__file__).resolve().parents[1] / "templates" / "definitief-sjabloon.md"
VALID_VARIANTS = frozenset({"A", "B"})
VALID_LEGAL_BASES = frozenset({
    "prior_consent",
    "published_commercial_address",
    "existing_customer_soft_opt_in",
})
SEND_COMMAND_RE = re.compile(r"LEADS_CHAT_V2:SEND:r-[0-9a-f]{32}\Z")
STOP_PHRASES = (
    "nee", "nee bedankt", "nee dank je", "geen interesse", "stop",
    "stop hiermee", "niet meer mailen", "verwijder mij", "afmelden",
    "uitschrijven", "unsubscribe", "remove me",
)


def send_switch_enabled(value=None):
    """The hard switch is OFF unless explicitly set to the literal true."""
    if value is None:
        value = os.getenv(SEND_ENABLED_ENV, "false")
    return str(value).strip().casefold() == "true"


def normalize_email(value):
    return str(value or "").strip().casefold()


def _aware_datetime(value):
    if isinstance(value, datetime):
        result = value
    else:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("timestamp_timezone_missing")
    return result.astimezone(timezone.utc)


def is_stop_reply(text):
    """Recognize explicit Dutch no/stop language without classifying any reply as positive."""
    value = re.sub(r"[^a-z0-9 ]+", " ", str(text or "").casefold())
    value = " ".join(value.split())
    if value in STOP_PHRASES:
        return True
    return (
        any(value.startswith(phrase + " ") for phrase in STOP_PHRASES
            if phrase not in {"nee", "stop"})
        or value.startswith("nee ")
        or value.startswith("stop ")
    )


def build_stoplist(reply_events, existing=()):
    """Return normalized addresses that explicitly declined, opted out or hard-bounced."""
    result = {normalize_email(item) for item in existing if normalize_email(item)}
    for event in reply_events:
        email = normalize_email(event.get("email"))
        if email and (
            event.get("opt_out") is True
            or event.get("stop") is True
            or event.get("hard_bounce") is True
            or event.get("bounce") is True
            or is_stop_reply(event.get("body") or event.get("reply_text"))
        ):
            result.add(email)
    return result


def has_send_basis(row):
    """Fail closed unless the record carries auditable commercial-send grounds.

    A generic published info@ address is not treated as an address intended
    for unsolicited commercial messages. The transport must provide an
    out-of-body opt-out mechanism; this function never edits message bodies.
    """
    basis = str(row.get("legal_basis") or "")
    if basis not in VALID_LEGAL_BASES:
        return False
    if not row.get("legal_basis_evidence") or row.get("optout_mechanism_ready") is not True:
        return False
    if basis == "prior_consent":
        return bool(row.get("consent_recorded_at") and row.get("consent_evidence"))
    if basis == "published_commercial_address":
        return (
            row.get("address_purpose") == "commercial_messages"
            and bool(row.get("purpose_evidence"))
        )
    if basis == "existing_customer_soft_opt_in":
        return bool(
            row.get("customer_transaction_evidence")
            and row.get("collection_optout_offered") is True
        )
    return False


def _valid_send_record(row, stoplist):
    email = normalize_email(row.get("email"))
    return bool(
        row.get("draft_id")
        and email
        and row.get("variant") in VALID_VARIANTS
        and email not in stoplist
        and has_send_basis(row)
    )


def _daily_sent_count(send_log, now):
    today = _aware_datetime(now).date()
    count = 0
    for item in send_log:
        if item.get("status") != "sent":
            continue
        stamp = item.get("sent_at")
        if not stamp:
            raise RuntimeError("send_log_timestamp_missing")
        if _aware_datetime(stamp).date() == today:
            count += 1
    return count


def remaining_daily_capacity(send_log, now, limit=MAX_DAILY_SENDS):
    if limit < 0 or limit > MAX_DAILY_SENDS:
        raise ValueError("daily_limit_out_of_range")
    return max(0, min(limit, MAX_DAILY_SENDS) - _daily_sent_count(send_log, now))


def plan_initial_batch(drafts, send_log, now, *, stoplist=(), limit=MAX_DAILY_SENDS):
    """Select eligible first-touch drafts within remaining daily capacity."""
    blocked = {normalize_email(value) for value in stoplist}
    sent_ids = {
        str(item.get("draft_id"))
        for item in send_log
        if item.get("status") == "sent" and item.get("draft_id")
    }
    capacity = remaining_daily_capacity(send_log, now, limit)
    if capacity == 0:
        return []
    selected = []
    for row in drafts:
        if not _valid_send_record(row, blocked):
            continue
        if str(row["draft_id"]) in sent_ids:
            continue
        selected.append(dict(row))
        if len(selected) >= capacity:
            break
    return selected


def is_followup_due(initial_sent_at, now):
    """Day 4 means at least 96 hours after the first provider-confirmed send."""
    return _aware_datetime(now) >= _aware_datetime(initial_sent_at) + FOLLOWUP_DELAY


def plan_followups(initial_sends, send_log, replies, now, followup_templates,
                   *, stoplist=(), bounces=(), limit=MAX_DAILY_SENDS):
    """Plan same-thread day-4 follow-ups; block after any reply or suppression."""
    if not isinstance(followup_templates, dict) or not all(
        followup_templates.get(variant) for variant in VALID_VARIANTS
    ):
        raise RuntimeError("followup_templates_missing")
    blocked = {normalize_email(value) for value in stoplist}
    replied = {
        normalize_email(item.get("email"))
        for item in replies if normalize_email(item.get("email"))
    }
    bounced = {
        normalize_email(item.get("email"))
        for item in bounces if normalize_email(item.get("email"))
    }
    already_followed = {
        str(item.get("draft_id"))
        for item in send_log
        if item.get("status") == "sent" and item.get("step") == "followup"
    }
    capacity = remaining_daily_capacity(send_log, now, limit)
    planned = []
    if capacity == 0:
        return planned
    for initial in initial_sends:
        email = normalize_email(initial.get("email"))
        variant = initial.get("variant")
        if not email or email in blocked or email in replied or email in bounced:
            continue
        if variant not in VALID_VARIANTS or not has_send_basis(initial):
            continue
        if initial.get("status") != "sent" or initial.get("step") != "initial":
            continue
        if not initial.get("thread_id") or not initial.get("message_id"):
            continue
        draft_id = str(initial.get("draft_id") or "")
        if not draft_id or draft_id in already_followed:
            continue
        if not is_followup_due(initial.get("sent_at"), now):
            continue
        planned.append({
            "draft_id": draft_id,
            "email": email,
            "variant": variant,
            "step": "followup",
            "body": followup_templates[variant],
            "thread_id": initial["thread_id"],
            "in_reply_to": initial["message_id"],
        })
        if len(planned) >= capacity:
            break
    return planned


def variant_counters(events):
    """Count provider-confirmed sends and observed replies per variant."""
    counts = {variant: {"sent": 0, "replies": 0} for variant in sorted(VALID_VARIANTS)}
    for event in events:
        variant = event.get("variant")
        if variant not in counts:
            continue
        kind = event.get("kind") or event.get("step")
        if event.get("status") == "sent":
            counts[variant]["sent"] += 1
        if kind in {"reply", "reply_received"} and event.get("status") in {"received", "replied"}:
            counts[variant]["replies"] += 1
    return counts


def load_followup_templates(path=TEMPLATE_PATH):
    """Read approved A/B follow-up copy; missing or ambiguous copy blocks."""
    text = Path(path).read_text(encoding="utf-8")
    marker = re.search(r"^##\s+A/B-test\s*$", text, re.IGNORECASE | re.MULTILINE)
    if not marker:
        raise RuntimeError("followup_templates_missing")
    section = text[marker.end():]
    result = {}
    for variant in ("A", "B"):
        match = re.search(
            rf"^###\s+(?:Variant\s+)?{variant}(?:\s+follow-up)?\s*$([\s\S]*?)(?=^###\s+|\Z)",
            section, re.IGNORECASE | re.MULTILINE,
        )
        if not match or not match[1].strip():
            raise RuntimeError("followup_templates_missing")
        result[variant] = match[1].strip()
    return result


def run_for_owner(event=None, *, send_enabled=None):
    """Actions-side guard. Real delivery is VPS-only, never on hosted runners."""
    issue = (event or {}).get("issue") or {}
    comment = (event or {}).get("comment") or {}
    repository = (event or {}).get("repository") or {}
    if (
        (event or {}).get("action") != "created"
        or repository.get("full_name") != "Yolol100/Leadscanner"
        or issue.get("number") != 1720
        or issue.get("pull_request")
        or (comment.get("user") or {}).get("login") != "Yolol100"
        or not SEND_COMMAND_RE.fullmatch(str(comment.get("body") or ""))
    ):
        raise RuntimeError("send_command_unauthorized")
    if not send_switch_enabled(send_enabled):
        reason = "send_disabled"
    elif os.getenv("LEAD_SEND_RUNTIME", "").strip().casefold() != "vps":
        reason = "vps_runtime_required"
    else:
        # Actions never receives mailbox credentials or private queue rows.
        # A VPS-side consumer must call execute_owner_batch() in the transport.
        reason = "vps_queue_consumer_not_connected"
    result = {"state": "blocked", "reason": reason, "sent": 0}
    print("SEND_STEP=blocked reason=" + reason + " sent=0")
    return result
