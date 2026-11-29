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
