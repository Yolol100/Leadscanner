"""Offline classification of authorized, externally observed profile evidence.

No network, provider access, persistence, ownership checks, eligibility inference
or sales scoring.
Callers must validate the current platform policy, source/date, authorization
and the exact business/branch identity before setting the evidence flags.
"""

PLATFORMS = frozenset({"google", "chatgpt"})
OBSERVATIONS = frozenset({
    "not_found", "listed", "search_hint", "ai_mention", "error", "conflict",
})


def classify_profile(platform, observation, *, checked=False,
                     source_authorized=False, exact_match=False,
                     search_complete=False, identity_verified=False,
                     suppression_checked=False, page_checked=False):
    """Return a conservative status, never a lead approval or purchase intent."""
    if (not isinstance(platform, str) or not isinstance(observation, str)
            or platform not in PLATFORMS or observation not in OBSERVATIONS):
        raise ValueError("unsupported_profile_evidence")
    if any(type(flag) is not bool for flag in (
        checked, source_authorized, exact_match, search_complete,
        identity_verified, suppression_checked, page_checked
    )):
        raise ValueError("invalid_evidence_flags")
    if not checked or not identity_verified or not suppression_checked:
        return "NOT_RUN"
    if not source_authorized or observation in {"error", "conflict", "ai_mention", "search_hint"}:
        return "UNKNOWN"
    if observation == "not_found":
        return "NOT_FOUND" if search_complete and not exact_match else "UNKNOWN"
    if not exact_match or not page_checked:
        return "UNKNOWN"
    return "FOUND"


PROFILE_STATUSES = frozenset({
    "NOT_RUN", "UNKNOWN", "NOT_FOUND", "FOUND",
})
ELIGIBILITY = frozenset({"POTENTIALLY_ELIGIBLE", "INELIGIBLE", "UNKNOWN"})
WEBSITE_STATUSES = frozenset({"NOT_RUN", "UNKNOWN", "NOT_FOUND", "FOUND", "CONFIRMED_ABSENT"})
AD_STATUSES = frozenset({"NOT_RUN", "UNKNOWN", "NOT_FOUND", "OBSERVED"})
LANDING_STATUSES = frozenset({"NOT_RUN", "UNKNOWN", "OK", "DEFECT_CONFIRMED"})


def opportunity_signals(*, google="NOT_RUN", chatgpt="NOT_RUN",
                        google_eligibility="UNKNOWN", chatgpt_eligibility="UNKNOWN",
                        website="NOT_RUN", ads="NOT_RUN", landing="NOT_RUN",
                        google_data_issue=False, chatgpt_data_issue=False,
                        identity_verified=False, suppression_checked=False):
    """Combine evidence-backed research signals, not sales scores or lead approvals.

    Caller must establish current eligibility, source rights, exact business identity
    and date/region for each observation. Missing results are never proof of absence.
    No-website hints retain their original unverified lead status.
    """
    for value, allowed in ((google, PROFILE_STATUSES), (chatgpt, PROFILE_STATUSES),
                           (google_eligibility, ELIGIBILITY), (chatgpt_eligibility, ELIGIBILITY),
                           (website, WEBSITE_STATUSES), (ads, AD_STATUSES),
                           (landing, LANDING_STATUSES)):
        if not isinstance(value, str) or value not in allowed:
            raise ValueError("invalid_opportunity_evidence")
    if any(type(flag) is not bool for flag in (
        google_data_issue, chatgpt_data_issue, identity_verified, suppression_checked
    )):
        raise ValueError("invalid_opportunity_flags")
    if not identity_verified or not suppression_checked:
        return ()
    signals = []
    setup = {"NOT_FOUND"}
    listed = {"FOUND"}
    eligible_g = google_eligibility == "POTENTIALLY_ELIGIBLE"
    eligible_c = chatgpt_eligibility == "POTENTIALLY_ELIGIBLE"
    if eligible_g and google in setup:
        signals.append("GOOGLE_SETUP_REVIEW")
    if eligible_c and chatgpt in setup:
        signals.append("CHATGPT_SETUP_REVIEW")
    if eligible_g and eligible_c and google == chatgpt == "NOT_FOUND":
        signals.append("BOTH_PROFILES_NOT_FOUND_REVIEW")
    if eligible_g and google_data_issue and google in listed:
        signals.append("GOOGLE_DATA_CORRECTION_REVIEW")
    if eligible_c and chatgpt_data_issue and chatgpt in listed:
        signals.append("CHATGPT_DATA_CORRECTION_REVIEW")
    if website == "NOT_FOUND":
        signals.append("WEBSITE_NOT_FOUND_REVIEW")
    elif website == "CONFIRMED_ABSENT":
        signals.append("WEBSITE_ABSENCE_CONFIRMED")
    if ads == "OBSERVED":
        if website in {"NOT_FOUND", "CONFIRMED_ABSENT"}:
            signals.append("ADS_WITHOUT_CONFIRMED_WEBSITE_REVIEW")
        if landing == "DEFECT_CONFIRMED":
            signals.append("ADS_LANDING_PAGE_REVIEW")
    return tuple(signals)
