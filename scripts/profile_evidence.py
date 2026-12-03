"""Offline classification of authorized, externally observed profile evidence.

No network, provider access, persistence, eligibility inference or sales scoring.
Callers must validate the current platform policy, source/date, authorization
and the exact business/branch identity before setting the evidence flags.
"""

PLATFORMS = frozenset({"google", "chatgpt"})
OBSERVATIONS = frozenset({
    "not_found", "listed", "claim_available", "explicit_unclaimed",
    "explicit_claimed", "blue_badge", "no_badge", "ai_mention",
    "error", "conflict",
})


def classify_profile(platform, observation, *, checked=False,
                     source_authorized=False, exact_match=False,
                     search_complete=False):
    """Return a conservative status, never a lead approval or purchase intent."""
    if platform not in PLATFORMS or observation not in OBSERVATIONS:
        raise ValueError("unsupported_profile_evidence")
    if any(type(flag) is not bool for flag in (
        checked, source_authorized, exact_match, search_complete
    )):
        raise ValueError("invalid_evidence_flags")
    if not checked:
        return "NOT_RUN"
    if not source_authorized or observation in {"error", "conflict", "ai_mention"}:
        return "UNKNOWN"
    if observation == "not_found":
        return "NOT_FOUND" if search_complete and not exact_match else "UNKNOWN"
    if not exact_match:
        return "UNKNOWN"
    if observation == "blue_badge":
        return "CLAIMED" if platform == "chatgpt" else "FOUND_CLAIM_UNKNOWN"
    return {
        "claim_available": "CLAIM_AVAILABLE",
        "explicit_unclaimed": "UNCLAIMED",
        "explicit_claimed": "CLAIMED",
        "listed": "FOUND_CLAIM_UNKNOWN",
        "no_badge": "FOUND_CLAIM_UNKNOWN",
    }[observation]


PROFILE_STATUSES = frozenset({
    "NOT_RUN", "UNKNOWN", "NOT_FOUND", "FOUND_CLAIM_UNKNOWN",
    "CLAIM_AVAILABLE", "UNCLAIMED", "CLAIMED",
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
    setup = {"NOT_FOUND", "UNCLAIMED", "CLAIM_AVAILABLE"}
    listed = {"FOUND_CLAIM_UNKNOWN", "CLAIM_AVAILABLE", "UNCLAIMED", "CLAIMED"}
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


def profile_presence(platform, observation, *, checked=False,
                     source_authorized=False, identity_verified=False,
                     suppression_checked=False, exact_match=False,
                     page_checked=False, search_complete=False):
    """Presence only, with no ownership, eligibility or commercial inference.

    Caller must supply fresh, authorized primary-source evidence bound to the
    exact business and branch. A search hit, link or AI mention is only a hint.
    No search, storage, claim, provider activation or lead approval occurs here.
    """
    if platform not in PLATFORMS or observation not in {
        "listed", "not_found", "search_hint", "ai_mention", "error", "conflict"
    }:
        raise ValueError("unsupported_presence_evidence")
    if any(type(flag) is not bool for flag in (
        checked, source_authorized, identity_verified, suppression_checked,
        exact_match, page_checked, search_complete
    )):
        raise ValueError("invalid_presence_flags")
    if not checked or not identity_verified or not suppression_checked:
        return "NOT_RUN"
    if not source_authorized or observation in {
        "search_hint", "ai_mention", "error", "conflict"
    }:
        return "UNKNOWN"
    if observation == "listed" and not page_checked:
        return "UNKNOWN"
    result = classify_profile(platform, observation, checked=True,
                              source_authorized=True, exact_match=exact_match,
                              search_complete=search_complete)
    if result == "FOUND_CLAIM_UNKNOWN":
        return "FOUND"
    return result
