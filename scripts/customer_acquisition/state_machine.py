"""Strict status transitions for the private customer-acquisition pipeline."""

TERMINAL = frozenset({"SUPPRESSED", "OPTED_OUT", "BOUNCED", "WON", "LOST"})


def transition(current: str, event: str, evidence: dict | None = None) -> str:
    evidence = evidence or {}
    current = str(current or "").upper()
    event = str(event or "").upper()
    if current in TERMINAL:
        raise ValueError("PIPELINE_TERMINAL_STATE")
    if event in {"OPTED_OUT", "BOUNCED", "SUPPRESSED"}:
        return event
    if event == "OPPORTUNITY_CONFIRMED":
        if (current not in {"VERIFIED_REFERENCE", "OPPORTUNITY_REVIEW_REQUIRED"}
                or evidence.get("review_status") != "CONFIRMED"
                or not evidence.get("opportunity_id")):
            raise ValueError("OPPORTUNITY_TRANSITION_NOT_PROVEN")
        return "OPPORTUNITY_CONFIRMED"
    if event == "CONTACT_RIGHTS_APPROVED":
        if (current not in {"OPPORTUNITY_CONFIRMED", "CONTACT_BLOCKED"}
                or evidence.get("decision") != "CONTACT_ELIGIBLE"
                or not evidence.get("permission_id")):
            raise ValueError("CONTACT_RIGHTS_TRANSITION_NOT_PROVEN")
        return "CONTACT_ELIGIBLE"
    if event == "CONTACT_RIGHTS_BLOCKED":
        if current in {"SENT", "REPLIED"}:
            raise ValueError("CONTACT_STATE_ALREADY_ADVANCED")
        return "CONTACT_BLOCKED"
    if event == "DRAFT_PREPARED":
        if current != "CONTACT_ELIGIBLE" or not evidence.get("draft_id"):
            raise ValueError("DRAFT_TRANSITION_NOT_PROVEN")
        return "DRAFT_READY"
    if event == "GMAIL_DRAFT_CREATED":
        if current != "DRAFT_READY" or not evidence.get("gmail_draft_id"):
            raise ValueError("GMAIL_DRAFT_READBACK_REQUIRED")
        return "DRAFT_CREATED"
    if event == "MANUALLY_SENT":
        required = ("gmail_message_id", "sent_at", "reviewed_by", "manual_confirmation")
        if (current != "DRAFT_CREATED" or not evidence.get("contact_eligible")
                or any(not evidence.get(key) for key in required)):
            raise ValueError("MANUAL_SEND_RECEIPT_REQUIRED")
        return "SENT"
    if event == "REPLIED":
        if current != "SENT" or not evidence.get("gmail_thread_id"):
            raise ValueError("REPLY_NOT_LINKED_TO_SENT_MESSAGE")
        return "REPLIED"
    if event in {"WON", "LOST"}:
        if current not in {"SENT", "REPLIED"} or not evidence.get("outcome_ref"):
            raise ValueError("COMMERCIAL_OUTCOME_NOT_PROVEN")
        return event
    if event == "HOLD":
        if current in {"SENT", "REPLIED"}:
            raise ValueError("HOLD_REQUIRES_ACTIVE_FOLLOWUP_REVIEW")
        return "HOLD"
    raise ValueError("PIPELINE_EVENT_NOT_ALLOWED")
