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


def _identity_text(value, limit):
    # Conservative matching: normalize whitespace/case only; no fuzzy names,
    # suffix stripping, address-number removal or transliteration.
    from unicodedata import normalize
    if (not isinstance(value, str) or not 1 <= len(value) <= limit
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError("invalid_identity_field")
    result = " ".join(normalize("NFC", value).lower().split())
    if not result:
        raise ValueError("invalid_identity_field")
    return result


def _website_host(value):
    import re
    from urllib.parse import urlsplit
    if value is None or value == "":
        return None
    if (not isinstance(value, str) or len(value) > 2048
            or any(ord(c) < 33 or ord(c) == 127 for c in value) or "\\" in value):
        raise ValueError("invalid_website")
    parsed = urlsplit(value)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.port not in (None, 80, 443)):
        raise ValueError("invalid_website")
    host = parsed.hostname.rstrip(".").encode("idna").decode("ascii").lower()
    if (len(host) > 253 or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?", host)
            or host.endswith((".local", ".localhost", ".internal"))):
        raise ValueError("invalid_website")
    return host.removeprefix("www.")


def _branch_identity(row):
    import re
    if not isinstance(row, dict):
        raise ValueError("invalid_identity")
    name = _identity_text(row.get("name"), 160)
    locality = _identity_text(row.get("locality"), 100)
    address = _identity_text(row.get("address"), 200)
    postcode = _identity_text(row.get("postcode"), 12).replace(" ", "").upper()
    country = _identity_text(row.get("country"), 2)
    if (country != "nl" or not re.fullmatch(r"[1-9][0-9]{3}[A-Z]{2}", postcode)
            or not re.search(r"[0-9]", address)):
        raise ValueError("incomplete_dutch_branch")
    return (name, locality, address, postcode, country), _website_host(row.get("website"))


def verify_primary_lookup(platform, expected, receipt, *, identity_verified=False,
                          suppression_checked=False, source_authorized=False, now=None):
    """Validate independently authorized, already observed primary evidence.

    Return status and a fixed reason, without copying business data or contacting
    a provider. Expected/observed branch fields are name, locality, street address
    including number, postcode, country (NL), optional website. No schema writes.
    The caller (controller/SEO) must authenticate source authorization, current
    primary-source provenance and the exact evidence reference independently.
    A search index, a Maps hyperlink, an AI answer, a generic ChatGPT URL and an
    owner-claim prompt are not primary business-listing evidence. A receipt is
    not itself a grant of authorization. No provider is enabled by this function.
    """
    from datetime import datetime, timedelta, timezone
    if not isinstance(platform, str) or platform not in PLATFORMS:
        raise ValueError("unsupported_profile_evidence")
    if any(type(flag) is not bool for flag in (
            identity_verified, suppression_checked, source_authorized)):
        raise ValueError("invalid_evidence_flags")
    if not identity_verified or not suppression_checked:
        return "NOT_RUN", "preflight_incomplete"
    try:
        target, target_host = _branch_identity(expected)
    except (ValueError, UnicodeError):
        return "NOT_RUN", "branch_identity_incomplete"
    if receipt is None:
        return "NOT_RUN", "lookup_not_run"
    if not source_authorized:
        return "UNKNOWN", "source_not_authorized"
    if not isinstance(receipt, dict) or receipt.get("platform") != platform:
        return "UNKNOWN", "receipt_invalid"
    if receipt.get("source_kind") != "primary":
        return "UNKNOWN", "not_primary_evidence"
    if type(receipt.get("search_complete")) is not bool:
        return "UNKNOWN", "receipt_invalid"
    rows = receipt.get("listings")
    if not isinstance(rows, list) or len(rows) > 5:
        return "UNKNOWN", "receipt_invalid"
    try:
        _identity_text(receipt.get("reference"), 512)
        stamp = datetime.fromisoformat(receipt["checked_at"].replace("Z", "+00:00"))
        current = now if now is not None else datetime.now(timezone.utc)
        if (stamp.tzinfo is None or current.tzinfo is None or stamp > current
                or current - stamp > timedelta(hours=24)):
            return "UNKNOWN", "stale_or_future_evidence"
    except (KeyError, AttributeError, ValueError, TypeError, OverflowError):
        return "UNKNOWN", "receipt_invalid"
    exact = 0
    ambiguous = False
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("page_checked") is not True:
            ambiguous = True
            continue
        try:
            ref = _identity_text(row.get("reference"), 512)
            actual, actual_host = _branch_identity(row)
        except (ValueError, UnicodeError):
            ambiguous = True
            continue
        if ref in seen:
            return "UNKNOWN", "duplicate_or_conflicting_listing"
        seen.add(ref)
        if actual == target:
            if target_host is not None and actual_host is not None and target_host != actual_host:
                ambiguous = True
                continue
            exact += 1
        elif (
            # A conflict in one branch field may be a stale address or typo.
            # Do not convert near-identity into evidence of absence.
            (actual[0] == target[0]
             and sum(actual[i] == target[i] for i in (1, 2, 3)) >= 2)
            or (actual[1:4] == target[1:4] and target_host is not None
                and target_host == actual_host)
        ):
            ambiguous = True
    if exact > 1 or ambiguous:
        return "UNKNOWN", "ambiguous_or_conflicting_listing"
    if exact == 1:
        return classify_profile(platform, "listed", checked=True,
                                source_authorized=True, exact_match=True,
                                identity_verified=True, suppression_checked=True,
                                page_checked=True), "exact_branch_match"
    if receipt["search_complete"]:
        return classify_profile(platform, "not_found", checked=True,
                                source_authorized=True, exact_match=False,
                                search_complete=True, identity_verified=True,
                                suppression_checked=True), "bounded_no_match"
    return "UNKNOWN", "search_incomplete"
