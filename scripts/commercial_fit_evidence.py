"""Pure adapter from verified Leadscanner specialist audit receipts.

Consumes the existing OpportunityAudits schema. No Sheets, network, CRM,
discovery, or outreach I/O. Callers must supply identity and suppression
attestation from the existing private readback, never from public hints.
"""
from __future__ import annotations
import hashlib
import json
from datetime import datetime, timezone
from urllib.parse import urlparse
from commercial_fit import _safe_source_url

AUDIT_HEADERS = ("run_id", "record_key", "source_sha256", "checker", "checked_at", "status", "findings_json")
SEO_CHECKER = "seo-technical-v1"
UX_CHECKER = "design-ux-v1"
UX_RETEST_CHECKER = "design-ux-retest-47232331910-v1"
UX_CHECKERS = {UX_CHECKER, UX_RETEST_CHECKER}
ALLOWED_CHECKERS = {SEO_CHECKER, *UX_CHECKERS}
ALLOWED_STATUSES = {"BEVESTIGD", "NIET_VERIFIEERBAAR", "NOT_RUN"}
SEO_ACTIONS = {"SEO_INDEXABILITY_REVIEW", "SEO_METADATA_REVIEW", "SEO_CANONICAL_REVIEW", "NEEDS_EVIDENCE", "NO_TECHNICAL_NEED_PROVEN"}
UX_ISSUES = {"mobile_horizontal_overflow_observed", "broken_images_on_both_viewports"}
UX_WARNINGS = {"no_visible_contact_cta_on_sampled_homepage", "no_visible_booking_link_on_sampled_homepage"}

def _stamp(value):
    if not isinstance(value, str):
        raise ValueError("audit_timestamp_invalid")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("audit_timestamp_invalid") from None
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("audit_timestamp_invalid")
    return stamp.astimezone(timezone.utc)

def _opaque(prefix, *parts):
    raw = json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode()
    return prefix + hashlib.sha256(raw).hexdigest()

def _same_site(source_url, checked_url):
    if not isinstance(checked_url, str):
        return False
    try:
        source, checked = urlparse(source_url), urlparse(checked_url)
        if checked.scheme.lower() != "https" or not checked.hostname or checked.username or checked.password:
            return False
        left = source.hostname.lower().removeprefix("www.")
        right = checked.hostname.lower().removeprefix("www.")
        return left == right and checked.port in (None, 443)
    except (ValueError, AttributeError):
        return False

def _signals(checker, raw, source_url):
    try:
        details = json.loads(raw)
    except (TypeError, ValueError):
        raise ValueError("audit_payload_invalid") from None
    if not isinstance(details, dict):
        raise ValueError("audit_payload_invalid")
    signals = []
    if checker == SEO_CHECKER:
        if details.get("http_status") != 200 or details.get("html_truncated") is not False or not _same_site(source_url, details.get("checked_url")):
            raise ValueError("seo_receipt_not_confirmed")
        blockers = details.get("indexability_blockers")
        actions = details.get("review_actions")
        if (not isinstance(blockers, list) or any(not isinstance(v, str) for v in blockers)
                or (actions is not None and (
                    not isinstance(actions, list) or not actions
                    or any(v not in SEO_ACTIONS for v in actions)
                    or "NEEDS_EVIDENCE" in actions))
                or type(details.get("title_present")) is not bool
                or type(details.get("meta_description_present")) is not bool):
            raise ValueError("seo_receipt_shape_invalid")
        if blockers:
            if actions is not None and "SEO_INDEXABILITY_REVIEW" not in actions:
                raise ValueError("seo_receipt_action_mismatch")
            signals.append("indexability_blocker")
        if not details["title_present"] or not details["meta_description_present"]:
            if actions is not None and "SEO_METADATA_REVIEW" not in actions:
                raise ValueError("seo_receipt_action_mismatch")
            signals.append("metadata_missing")
    elif checker in UX_CHECKERS:
        if checker == UX_RETEST_CHECKER:
            if (details.get("source_run") != "47232331910"
                    or details.get("previous_aggregate_run") != "47283025302"
                    or details.get("reason") != "both_viewports_observed"
                    or not isinstance(details.get("source_snapshot"), str)
                    or len(details["source_snapshot"]) != 64
                    or any(c not in "0123456789abcdef" for c in details["source_snapshot"])):
                raise ValueError("ux_retest_receipt_binding_invalid")
            details = details.get("observations")
            if not isinstance(details, dict):
                raise ValueError("ux_retest_observations_invalid")
        if details.get("inspected") != "homepage_only_mobile_and_desktop":
            raise ValueError("ux_receipt_not_confirmed")
        views = details.get("viewports")
        if not isinstance(views, dict) or any(not isinstance(views.get(v), dict) or views[v].get("observed") is not True for v in ("mobile", "desktop")):
            raise ValueError("ux_receipt_shape_invalid")
        issues, warnings = details.get("confirmed_render_issues"), details.get("potential_improvements_manual_review")
        if (not isinstance(issues, list) or not isinstance(warnings, list)
                or any(v not in UX_ISSUES for v in issues) or any(v not in UX_WARNINGS for v in warnings)):
            raise ValueError("ux_receipt_shape_invalid")
        mobile, desktop = views["mobile"], views["desktop"]
        if (type(mobile.get("overflow")) is not bool
                or type(mobile.get("brokenImages")) is not int
                or type(desktop.get("brokenImages")) is not int
                or mobile["brokenImages"] < 0 or desktop["brokenImages"] < 0):
            raise ValueError("ux_receipt_observation_invalid")
        if "mobile_horizontal_overflow_observed" in issues:
            if mobile["overflow"] is not True:
                raise ValueError("ux_receipt_issue_mismatch")
            signals.append("mobile_layout_overflow")
        if "broken_images_on_both_viewports" in issues:
            if mobile["brokenImages"] <= 0 or desktop["brokenImages"] <= 0:
                raise ValueError("ux_receipt_issue_mismatch")
            signals.append("broken_images_observed")
    return signals

def build_commercial_fit_evidence(audits, *, record_key, source_sha256, identity_key, source_url,
                                  identity_verified, suppression_checked, suppressed, now=None):
    """Convert exact confirmed receipts; require explicit private identity/suppression attestations.

    Independence is (run_id, record_key, checker). Multiple labels within one
    audit receipt share one independence key; different specialist runs/checkers
    remain distinct. This adapter is pure and performs no I/O.
    """
    if identity_verified is not True or suppression_checked is not True or suppressed is not False:
        raise ValueError("commercial_identity_or_suppression_not_verified")
    if not all(isinstance(v, str) and v.strip() for v in (record_key, source_sha256, identity_key, source_url)):
        raise ValueError("commercial_binding_missing")
    if not _safe_source_url(source_url):
        raise ValueError("commercial_source_url_invalid")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("commercial_clock_timezone_required")
    current = current.astimezone(timezone.utc)
    if not isinstance(audits, list) or not audits or audits[0] != list(AUDIT_HEADERS):
        raise ValueError("commercial_audit_headers_invalid")
    output, seen = [], set()
    for row in audits[1:]:
        if not isinstance(row, list) or len(row) != len(AUDIT_HEADERS) or any(not isinstance(v, str) for v in row):
            raise ValueError("commercial_audit_row_invalid")
        run_id, key, digest, checker, checked_at, status, raw = row
        if key != record_key:
            continue
        if digest != source_sha256:
            raise ValueError("commercial_source_binding_mismatch")
        if checker not in ALLOWED_CHECKERS:
            continue
        unique = (run_id, key, checker)
        if unique in seen:
            raise ValueError("commercial_audit_duplicate")
        seen.add(unique)
        if status not in ALLOWED_STATUSES:
            raise ValueError("commercial_audit_status_invalid")
        if status != "BEVESTIGD":
            continue
        stamp = _stamp(checked_at)
        if stamp > current:
            raise ValueError("commercial_audit_future")
        independence = _opaque("ind_", run_id, key, checker)
        for code in _signals(checker, raw, source_url):
            output.append({
                "signal_code": code,
                "evidence_ref": _opaque("ev_", run_id, key, digest, checker, checked_at, code),
                "independence_key": independence,
                "identity_key": identity_key,
                "verified": True,
                "source_kind": "SEO_AUDIT" if checker == SEO_CHECKER else "UX_AUDIT",
                "source_url": source_url,
                "observed_at": checked_at,
            })
    return output
