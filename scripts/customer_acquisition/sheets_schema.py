"""Canonical column contracts for the private Webactueel acquisition workbook."""

PIPELINE_HEADERS = (
    "lead_id", "source_run_id", "company", "website", "general_email", "branch",
    "source_url", "evidence_record_key", "evidence_sha256", "verified_at",
    "pipeline_status", "opportunity_status", "service", "opportunity_id",
    "permission_id", "contact_status", "next_action", "created_at", "updated_at",
    "last_contact_at", "response_status", "outcome", "owner_notes", "verification_status",
)

OPPORTUNITY_REVIEW_HEADERS = (
    "opportunity_id", "lead_id", "finding_type", "service", "finding_summary",
    "exact_excerpt", "source_url", "observed_at", "evidence_sha256",
    "review_status", "reviewed_by", "reviewed_at", "reviewer_notes", "source_run_id",
)

CONTACT_RIGHTS_HEADERS = (
    "permission_id", "lead_id", "recipient_type", "channel", "route", "purpose",
    "proof_id", "proof_url", "proof_excerpt", "consent_status", "consent_at",
    "valid_until", "customer_since", "similar_service_verified",
    "opt_out_offered_at_collection", "personal_data", "processing_basis",
    "lia_ref", "lia_status", "privacy_notice_status", "privacy_notice_url",
    "objection_status", "legal_review_status", "reviewed_by", "reviewed_at",
    "decision", "reason", "consent_scope", "consent_sender", "customer_scope",
    "designation_status", "privacy_exception_ref",
)

OUTREACH_DRAFT_HEADERS = (
    "draft_id", "lead_id", "permission_id", "opportunity_id", "to_email",
    "from_email", "subject", "body", "body_sha256", "source_url",
    "evidence_sha256", "status", "gmail_draft_id", "created_at", "reviewed_by",
    "reviewed_at", "sent_at", "provider_message_id", "response_status",
    "opt_out_at", "last_error", "unsubscribe_method", "sender_name",
)

ACTIVITY_LOG_HEADERS = (
    "event_id", "lead_id", "event_type", "occurred_at", "channel", "source_ref",
    "details", "recorded_by", "source_run_id", "idempotency_key",
)

SUPPRESSION_HEADERS = (
    "record_id", "lead_id", "company", "domain", "email", "suppression_type",
    "reason", "source_ref", "created_at", "recorded_by",
)

SHEET_HEADERS = {
    "Pipeline": PIPELINE_HEADERS,
    "OpportunityReview": OPPORTUNITY_REVIEW_HEADERS,
    "ContactRights": CONTACT_RIGHTS_HEADERS,
    "OutreachDrafts": OUTREACH_DRAFT_HEADERS,
    "ActivityLog": ACTIVITY_LOG_HEADERS,
    "Suppression": SUPPRESSION_HEADERS,
}

PIPELINE_STATUSES = frozenset({
    "VERIFIED_REFERENCE", "OPPORTUNITY_REVIEW_REQUIRED", "OPPORTUNITY_CONFIRMED",
    "CONTACT_BLOCKED", "CONTACT_ELIGIBLE", "DRAFT_READY", "DRAFT_CREATED",
    "SENT", "REPLIED", "OPTED_OUT", "BOUNCED", "WON", "LOST", "HOLD", "SUPPRESSED",
})

SERVICES = frozenset({"WEBSITE", "WEBSHOP", "SEO_LOCAL", "CONVERSION", "NONE"})
