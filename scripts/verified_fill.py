"""Keep discovering until 100 VERIFIED local businesses or a bounded source limit.

Not an email sender or campaign. Website/contact proof is checked before
approval. Only aggregate counts reach GitHub; private handoff keeps identities.
"""
from __future__ import annotations

from collections import deque, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
from io import StringIO
import hashlib
import json
import os
import re
import time
from requests.exceptions import RequestException

from dedupe_preflight import (DomainOverlapIndex, match_candidate,
                              normalize_company, normalize_domain)
from new_leads import NATIONAL_HUBS, NATIONAL_NAMES, safe_hint
from overture_discovery import discover
from registry_readonly import load_discovery_suppressions
from scheduled_region_rotation import scheduled_regions
from target_scope import (DEFAULT_LEAD_KEYWORDS, default_primary_scope,
                          is_foreign_country_hint, lead_priority, primary_scope_allows,
                          uses_lead_priority,
                          validate_requested_keywords)
from verify_official_lead import category, verify_official_site, official_postcode_matches_hint

MAX_PER_REGION = 700
MAX_SITE_CHECKS = 800
MAX_WORKERS = 6
CHUNK = 24
# Existing coarse access bucket, with a fixed anonymous breakdown. Keep the
# original classification and counters stable for existing report consumers.
ACCESS_REJECTION_REASONS = (
    "robots_unavailable", "robots_disallowed", "site_url_not_public",
    "homepage_url_not_public", "homepage_redirect_rejected",
    "homepage_http_access_denied", "homepage_http_rate_limited",
    "homepage_http_server_error", "homepage_http_not_found",
    "homepage_http_unavailable", "homepage_non_html", "homepage_size_limit",
    "homepage_request_timeout", "homepage_network_unavailable",
    "homepage_redirect_limit", "homepage_unavailable",
    "homepage_robots_disallowed_redirect", "access_challenge",
)
# Fixed, not user-configurable region sets for the additional 450 -> 500 goal.
# Continue beyond the already sampled 24 regions without unbounded scanning.
EXTRA_REGION_SETS = {
    "extra opvolging": ("Emmen", "Hoorn", "Roosendaal", "Gouda", "Heerlen",
                         "Hilversum", "Ede", "Hengelo", "Doetinchem", "Sittard"),
    "extra vervolg": ("Goes", "Meppel", "Oss", "Harderwijk", "Purmerend",
                      "Drachten", "Alphen aan den Rijn", "Hoogeveen",
                      "Zutphen", "Schagen"),
}


class RunScanMemo:
    """Bounded in-memory reuse for one owner request; never persistent suppression."""

    def __init__(self):
        self.sources = {}
        self.rejected = {}

    def source(self, key, capture_hints):
        value = self.sources.get(key)
        return value if value is not None and (
            not capture_hints or "website_not_listed" in value) else None

    def remember_source(self, key, result):
        # 12 national + 20 extra regions; no unbounded cache or new provider.
        if key in self.sources or len(self.sources) < 32:
            value = {"candidates": result["candidates"][:MAX_PER_REGION]}
            if isinstance(result.get("website_not_listed"), list):
                value["website_not_listed"] = result["website_not_listed"][:MAX_PER_REGION]
                value["website_reference_status"] = result.get("download_diagnostics", {}).get(
                    "website_reference_status")
            self.sources[key] = value

    @staticmethod
    def fingerprint(row):
        # Exact source row, not just domain: distinct names and evidence may
        # still require their own checks under the existing alternate rule.
        return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=True,
                                        separators=(",", ":")).encode()).digest()


def fill_verified(region, keywords, radius_km, *, target=100,
                  discoverer=discover, verifier=None, collect_evidence=False,
                  load_registry=load_discovery_suppressions,
                  max_site_checks=MAX_SITE_CHECKS, mail_domain_check=None,
                  hint_pool=None, scan_memo=None, workers=None,
                  accept_candidate=None):
    workers = MAX_WORKERS if workers is None else workers
    if type(workers) is not int or not 1 <= workers <= MAX_WORKERS:
        raise ValueError("verified_fill_invalid_workers")
    if (not isinstance(region, str) or not 2 <= len(region.strip()) <= 100
            or not isinstance(keywords, list) or not 1 <= len(keywords) <= 8
            or not 0.5 <= radius_km <= 30 or not isinstance(target, int)
            or not 1 <= target <= 100
            or not isinstance(max_site_checks, int)
            or not 1 <= max_site_checks <= MAX_SITE_CHECKS):
        raise ValueError("verified_fill_invalid_request")
    validate_requested_keywords(keywords)
    # A name match is only a discovery hint. The normal owner search must also
    # have a primary category from the exact requested default sectors.
    scope_categories = default_primary_scope(keywords)
    use_priority = uses_lead_priority(keywords)

    def in_scope(row):
        return primary_scope_allows(row, scope_categories)

    started = time.monotonic()
    discovery_seconds = verification_seconds = 0.0
    # The source registry/HMAC must be complete BEFORE a single website lookup.
    registry = load_registry()
    region_key = region.casefold().strip()
    if region_key == "auto":
        regions = scheduled_regions(datetime.now(timezone.utc).date())
    else:
        regions = (EXTRA_REGION_SETS[region_key] if region_key in EXTRA_REGION_SETS
                   else NATIONAL_HUBS if region_key in NATIONAL_NAMES else (region,))
    approved = []
    seen_names, seen_emails = set(), set()
    seen_domains = DomainOverlapIndex()
    first_name_by_domain = {}
    domain_parents = set()
    retryable_domains = set()
    counts = {"source_hints": 0, "sites_checked": 0, "previously_used": 0,
              "duplicates": 0, "unverified": 0, "source_errors": 0,
              "regions_planned": len(regions), "regions_scanned": 0,
              "regions_with_hints": 0, "site_check_budget": max_site_checks,
              "identity_mismatches": 0, "alternate_hints_eligible": 0,
              "alternate_hints_checked": 0, "alternate_hints_approved": 0,
              "source_downloads": 0, "source_reuses": 0, "reused_rejections": 0,
              "website_reference_download_attempts": 0, "website_reference_exclusions": 0,
              "website_reference_blocked": 0}
    # Fixed aggregate buckets only; never publish arbitrary callback text.
    counts.update(dict.fromkeys(("prefilter_invalid", "prefilter_foreign",
                                "prefilter_unmapped_category", "prefilter_out_of_scope", "site_rejected_access",
                                "site_rejected_location", "site_rejected_mail_dns",
                                "site_rejected_mail_dns_unknown",
                                "site_rejected_activity", "site_rejected_identity",
                                "site_rejected_email", "site_rejected_closed_or_blocked",
                                "site_rejected_other"), 0))
    # Separate prefix prevents consumers summing the coarse site_rejected_*
    # counters from counting these explanatory subcounts twice.
    counts.update(dict.fromkeys(("access_reason_" + reason
                                 for reason in ACCESS_REJECTION_REASONS), 0))
    official_verifier = _verify_with_one_pass_evidence if collect_evidence else verify_official_site

    # One worker pool across regions, not a new six-thread pool per 24 websites.
    def inspect_one(row):
        reasons = []
        try:
            if verifier is not None:
                return verifier(row), "site_rejected_other", None
            if collect_evidence and mail_domain_check is not None:
                candidate = official_verifier(row, diagnostic=reasons.append,
                                              mail_domain_check=mail_domain_check)
            else:
                candidate = official_verifier(row, diagnostic=reasons.append)
            reason = reasons[0] if len(reasons) == 1 else ""
            if reason == "homepage_identity_unverified":
                bucket = "site_rejected_identity"
            elif reason == "mail_domain_no_route":
                bucket = "site_rejected_mail_dns"
            elif reason == "mail_domain_unknown":
                bucket = "site_rejected_mail_dns_unknown"
            elif reason == "official_postcode_mismatch":
                bucket = "site_rejected_location"
            elif reason == "homepage_activity_unverified":
                bucket = "site_rejected_activity"
            elif reason in ("general_address_not_published", "selected_address_not_published",
                            "selected_address_invalid"):
                bucket = "site_rejected_email"
            elif reason in ("official_closure_notice", "place_blocked"):
                bucket = "site_rejected_closed_or_blocked"
            elif reason in ACCESS_REJECTION_REASONS:
                bucket = "site_rejected_access"
            else:
                bucket = "site_rejected_other"
            return candidate, bucket, reason if bucket == "site_rejected_access" else None
        except (RequestException, ValueError, UnicodeError):
            # Malformed/unreachable individual websites are NOT system failures.
            return None, "site_rejected_other", None

    def inspect_once(row):
        if scan_memo is None:
            candidate, bucket, access_reason = inspect_one(row)
            return candidate, bucket, False, access_reason
        key = scan_memo.fingerprint(row)
        if key in scan_memo.rejected:
            return None, scan_memo.rejected[key], True, None
        candidate, bucket, access_reason = inspect_one(row)
        # Never memoize approvals: each committed batch still requires fresh
        # verification, registry exclusions and atomic readback.
        if candidate is None and len(scan_memo.rejected) < 10000:
            scan_memo.rejected[key] = bucket
        return candidate, bucket, False, access_reason

    def prioritized_source_batches():
        nonlocal discovery_seconds
        deferred = []
        for centre in regions:
            if len(approved) == target or counts["sites_checked"] >= max_site_checks:
                break
            capture_hints = hint_pool is not None and hint_pool.needs_more
            source_key = (centre, tuple(keywords), radius_km)
            result = scan_memo.source(source_key, capture_hints) if scan_memo is not None else None
            if result is not None:
                counts["source_reuses"] += 1
            else:
                try:
                    scan_start = time.monotonic()
                    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                        result = discoverer(
                            region=centre, bbox=None, radius_km=radius_km,
                            keywords=keywords, max_results=MAX_PER_REGION,
                            require_website=True, probe_websites=False,
                            **({"strict_default_scope": True} if scope_categories is not None else {}),
                            **({"include_website_hints": True} if capture_hints else {}),
                        )
                    discovery_seconds += time.monotonic() - scan_start
                    counts["source_downloads"] += 1
                except Exception:
                    counts["source_errors"] += 1
                    # A failed discovery region is incomplete hint coverage,
                    # not a reason to discard hints from other complete regions.
                    if capture_hints:
                        hint_pool.incomplete_sources += 1
                    continue
                if not isinstance(result, dict) or not isinstance(result.get("candidates"), list):
                    raise RuntimeError("verified_fill_discovery_shape_invalid")
                if capture_hints:
                    source_stats = result.get("download_diagnostics", {})
                    counts["website_reference_download_attempts"] += source_stats.get(
                        "website_reference_download_attempts", 0)
                    counts["website_reference_exclusions"] += (
                        source_stats.get("website_reference_current_excluded", 0) +
                        source_stats.get("website_reference_previous_excluded", 0))
                if scan_memo is not None:
                    scan_memo.remember_source(source_key, result)
            counts["regions_scanned"] += 1
            if capture_hints:
                try:
                    status = result.get("website_reference_status",
                                        result.get("download_diagnostics", {}).get("website_reference_status"))
                    if status != "COMPLETE":
                        counts["website_reference_blocked"] += 1
                        hint_pool.incomplete_sources += 1
                    else:
                        missing = result.get("website_not_listed")
                        if not isinstance(missing, list):
                            # A malformed/missing optional source payload affects
                            # this region only; keep hints from other complete regions.
                            counts["website_reference_blocked"] += 1
                            hint_pool.incomplete_sources += 1
                        else:
                            if scope_categories is not None:
                                missing = [row for row in missing if in_scope(row)]
                            hint_pool.capture(missing, registry)
                except Exception:
                    # Suppression or internal integrity failures remain fatal.
                    hint_pool.failed = True
                    hint_pool.failure_code = "HINT_COLLECTION_FAILED"
            hints = result["candidates"][:MAX_PER_REGION]
            counts["source_hints"] += len(hints)
            counts["regions_with_hints"] += bool(hints)
            if not use_priority:
                yield hints
                continue
            online = [h for h in hints if isinstance(h, dict) and lead_priority(h) == 0]
            secondary = [h for h in hints if not isinstance(h, dict) or lead_priority(h) != 0]
            if secondary:
                deferred.append(secondary)
            yield online
        # Reuse bounded responses; no second download or website pass.
        yield from deferred

    with ThreadPoolExecutor(max_workers=workers) as executor:
        for hints in prioritized_source_batches():
            if len(approved) == target or counts["sites_checked"] >= max_site_checks:
                break
            possible = []
            primary_domains = set()
            alternates = {}
            for row in hints:
                if not isinstance(row, dict):
                    counts["unverified"] += 1
                    counts["prefilter_invalid"] += 1
                    continue
                # Independent fail-closed guard for non-Dutch Overture hints.
                # Do not contact websites for explicitly foreign businesses.
                if is_foreign_country_hint(row.get("country_hint")):
                    counts["unverified"] += 1
                    counts["prefilter_foreign"] += 1
                    continue
                website = safe_hint(row.get("website_hint"))
                name = str(row.get("name_hint") or "").strip()
                domain = normalize_domain(website) if website else ""
                if not (website and name and len(name) <= 160 and domain):
                    counts["unverified"] += 1
                    counts["prefilter_invalid"] += 1
                    continue
                group = category(row)
                if not group:
                    counts["unverified"] += 1
                    counts["prefilter_unmapped_category"] += 1
                    continue
                if not in_scope(row):
                    counts["unverified"] += 1
                    counts["prefilter_out_of_scope"] += 1
                    continue
                if match_candidate({"name_hint": name, "website_hint": website,
                                    "lead_id": row.get("overture_id"),
                                    "emails": [c.get("email", "") for c in
                                               (row.get("discovery_email_candidates") or [])
                                               if isinstance(c, dict)]}, registry):
                    counts["previously_used"] += 1
                    continue

                normalized_name = normalize_company(name)
                if domain not in first_name_by_domain:
                    # Treat parent/subdomain aliases like the historical dedupe gate.
                    # Only an exact-domain identity mismatch permits an alternate.
                    labels = domain.split(".")
                    parents = {".".join(labels[i:]) for i in range(1, len(labels))}
                    if domain in domain_parents or parents.intersection(first_name_by_domain):
                        counts["duplicates"] += 1
                        continue
                    first_name_by_domain[domain] = normalized_name
                    domain_parents.update(parents)
                    primary_domains.add(domain)
                    possible.append((row, group[1], domain, False))
                elif normalized_name == first_name_by_domain[domain]:
                    counts["duplicates"] += 1
                elif domain in retryable_domains:
                    retryable_domains.remove(domain)
                    possible.append((row, group[1], domain, True))
                    counts["alternate_hints_eligible"] += 1
                elif domain in primary_domains and domain not in alternates:
                    alternates[domain] = (row, group[1], domain, True)
                else:
                    counts["duplicates"] += 1

            # Rotate industries before network checks. This avoids taking the
            # first hundred hints from one dominant sector.
            buckets = defaultdict(deque)
            for check in possible:
                buckets[check[1]].append(check)
            possible = []
            while any(buckets.values()):
                for group in buckets.values():
                    if group:
                        possible.append(group.popleft())

            # Small chunks cap in-flight requests; stop at the exact target.
            index = 0
            while index < len(possible):
                remaining_budget = max_site_checks - counts["sites_checked"]
                remaining_target = target - len(approved)
                if remaining_target <= 0 or remaining_budget <= 0:
                    break
                # Near the goal, let one existing worker wave finish before
                # queuing a second. Otherwise a completed goal can still wait
                # for a second wave of websites whose answers cannot be used.
                batch_cap = workers if remaining_target <= workers else CHUNK
                batch_size = min(CHUNK, batch_cap, remaining_budget, remaining_target * 2)
                block = possible[index:index + batch_size]
                index += len(block)
                verify_start = time.monotonic()
                verified = list(executor.map(inspect_once, (check[0] for check in block)))
                verification_seconds += time.monotonic() - verify_start
                counts["sites_checked"] += sum(not reused for _, _, reused, _ in verified)
                counts["reused_rejections"] += sum(reused for _, _, reused, _ in verified)
                counts["alternate_hints_checked"] += sum(
                    check[3] and not outcome[2] for check, outcome in zip(block, verified))
                for (_, _, site_domain, is_alternate), (candidate, bucket, reused, access_reason) in zip(block, verified):
                    if candidate is None:
                        counts["unverified"] += 1
                        if not reused:
                            counts[bucket] += 1
                            if access_reason is not None:
                                counts["access_reason_" + access_reason] += 1
                        if bucket == "site_rejected_identity":
                            if not reused:
                                counts["identity_mismatches"] += 1
                            if not is_alternate:
                                alternate = alternates.pop(site_domain, None)
                                if alternate is None:
                                    retryable_domains.add(site_domain)
                                else:
                                    possible.append(alternate)
                                    counts["alternate_hints_eligible"] += 1
                        continue
                    if len(approved) >= target:
                        continue
                    name = normalize_company(candidate["company"])
                    domain = normalize_domain(candidate["website"])
                    email = candidate["email"].casefold()
                    # Check email against historical HMAC/ordinary registry again:
                    # Overture's email candidates are NEVER contact authority.
                    if match_candidate({"name_hint": candidate["company"],
                                        "website_hint": candidate["website"],
                                        "email": email}, registry):
                        counts["previously_used"] += 1
                        continue
                    if (name in seen_names or email in seen_emails or
                            seen_domains.matches(domain)):
                        counts["duplicates"] += 1
                        continue
                    # Optional extra proof is consulted only after both historical
                    # and current-run dedupe. It cannot promote a rejected lead.
                    if accept_candidate is not None and not accept_candidate(candidate):
                        counts["unverified"] += 1
                        continue
                    seen_names.add(name)
                    seen_domains.add(domain)
                    seen_emails.add(email)
                    approved.append(candidate)
                    counts["alternate_hints_approved"] += is_alternate

    # Exhausted is a factual PARTIAL, never a false claim of 100 verified.
    if counts["regions_scanned"] == 0:
        raise RuntimeError("verified_fill_source_unavailable")
    return {"approved": approved, "target": target,
            "complete": len(approved) == target,
            "counts": {**counts, "approved": len(approved)},
            "timings": {"total_s": round(time.monotonic() - started, 2),
                        "discovery_s": round(discovery_seconds, 2),
                        "verification_s": round(verification_seconds, 2)},
            "emails_sent": 0, "mailbox_writes": 0}


def _verify_with_one_pass_evidence(row, *, diagnostic=None, mail_domain_check=None):
    """Only count a verified general inbox with complete first-party evidence."""
    import requests
    from fast_website_evidence import inspect_verified

    with requests.Session() as session:
        actual = verify_official_site(row, session=session, collect_evidence=True,
                                      diagnostic=diagnostic)
    if actual is None:
        return None
    if not official_postcode_matches_hint(row, actual.get("_captured_pages", [])):
        if diagnostic is not None:
            diagnostic("official_postcode_mismatch")
        return None
    record = {"company": actual["company"], "website": actual["website"],
              "email": actual["email"], "branch": actual["branche_meervoud"]}
    proof = inspect_verified(record, actual, actual.get("_captured_pages", []))
    if not proof["status"].startswith("verified_"):
        return None
    if mail_domain_check is not None:
        from mail_domain_route import MAIL_ROUTABLE
        route = mail_domain_check(actual["email"])
        if route not in MAIL_ROUTABLE:
            if diagnostic is not None:
                diagnostic("mail_domain_no_route" if route == "no_mail_route"
                           else "mail_domain_unknown")
            return None
    return actual


def _single(*, hint_pool=None, remaining_count=None, scan_memo=None):
    try:
        region = os.getenv("REGION", "Nederland").strip() or "Nederland"
        default_keywords = ",".join(DEFAULT_LEAD_KEYWORDS)
        words = [x.strip() for x in re.split(r"[,;]", os.getenv("KEYWORDS", default_keywords))
                 if x.strip()]
        radius = float(os.getenv("RADIUS", "25"))
        campaign_goal = None
        campaign_before = None
        target = 100
        is_scheduled = os.getenv("GITHUB_EVENT_NAME") == "schedule"
        if is_scheduled and (not os.getenv("LEAD_CAMPAIGN_SINCE_UTC")
                             or not os.getenv("LEAD_CAMPAIGN_GOAL")):
            raise RuntimeError("scheduled_campaign_configuration_missing")
        if os.getenv("LEAD_CAMPAIGN_SINCE_UTC"):
            from lead_campaign_counter import remaining
            goal_text = os.getenv("LEAD_CAMPAIGN_GOAL")
            if not goal_text or not goal_text.isascii() or not goal_text.isdecimal():
                raise RuntimeError("campaign_target_invalid")
            campaign_goal = int(goal_text)
            if not 1 <= campaign_goal <= 5000:
                raise RuntimeError("campaign_target_invalid")
            if remaining_count is None:
                left = remaining(os.environ["LEAD_CAMPAIGN_SINCE_UTC"], goal=campaign_goal)
            else:
                # The outer loop just read the private progress counter.
                # Reuse it, while fill_verified still rechecks all suppressions.
                if (os.getenv("LEAD_AUTO_TARGET") != "1" or
                        type(remaining_count) is not int or
                        not 0 <= remaining_count <= campaign_goal):
                    raise RuntimeError("campaign_remaining_invalid")
                left = remaining_count
            campaign_before = campaign_goal - left
            if left == 0:
                print(json.dumps({"status": "goal_reached", "campaign_valid_total":
                                  campaign_goal, "emails_sent": 0,
                                  "mailbox_writes": 0, "public_identities": 0},
                                 sort_keys=True))
                return 0
            target = min(100, left)
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            # Scheduled automation is deliberately bounded; it may end PARTIAL.
            limit = 240 if os.getenv("GITHUB_EVENT_NAME") == "schedule" else MAX_SITE_CHECKS
            from mail_domain_route import mail_domain_route
            result = fill_verified(region, words, radius, target=target,
                                   collect_evidence=True,
                                   max_site_checks=limit,
                                   mail_domain_check=mail_domain_route,
                                   **({"hint_pool": hint_pool} if hint_pool is not None else {}),
                                   **({"scan_memo": scan_memo} if scan_memo is not None else {}))
            saved = 0
            extra = {"source_rows": 0, "captured_without_refetch": 0,
                     "verified_with_detail": 0, "verified_activity_only": 0,
                     "needs_manual_check": 0}
            if result["approved"]:
                from approved_handoff import store_approved, values as approved_values
                from fast_website_evidence import prepare_new_approved_evidence
                # Derive all evidence from the original verified website pages
                # BEFORE the lead enters permanent suppression/history.
                # On failure, NONE of the three private tables is committed.
                approved_snapshot = approved_values(
                    result["approved"], os.getenv("GITHUB_RUN_ID", ""))
                fact_rows = prepare_new_approved_evidence(
                    result["approved"], approved_snapshot)
                if any(not row["status"].startswith("verified_")
                       for row in fact_rows):
                    raise RuntimeError("unverified_evidence_cannot_enter_history")
                saved = store_approved(result["approved"],
                                       evidence_rows=fact_rows)
                extra = {
                    "source_rows": len(fact_rows),
                    "captured_without_refetch": len(fact_rows),
                    "verified_with_detail": sum(
                        row["status"] == "verified_with_detail" for row in fact_rows),
                    "verified_activity_only": sum(
                        row["status"] == "verified_activity_only" for row in fact_rows),
                    "needs_manual_check": sum(
                        row["status"] == "needs_manual_check" for row in fact_rows),
                }
        campaign_valid_total = (campaign_before + extra["verified_with_detail"] +
                                extra["verified_activity_only"] if campaign_before is not None
                                else None)
        # A website-approved candidate with manual evidence cannot count as
        # confirmed. Never claim the 500 target before official evidence agrees.
        goal_complete = result["complete"] and (
            campaign_goal is None or campaign_valid_total >= campaign_goal)
        print(json.dumps({
            "status": "complete" if goal_complete else "partial",
            "target": target, "approved_stored_privately": saved,
            "campaign_valid_total": campaign_valid_total,
            "campaign_remaining": (max(0, campaign_goal - campaign_valid_total)
                                   if campaign_goal is not None else None),
            "one_pass_evidence": extra,
            "counts": result["counts"], "timings": result["timings"], "emails_sent": 0,
            "mailbox_writes": 0, "public_identities": 0,
        }, sort_keys=True))
        return 0 if goal_complete or is_scheduled else 2
    except Exception:
        print(json.dumps({"status": "blocked", "reason": "source_or_registry_unavailable",
                          "emails_sent": 0, "public_identities": 0}, sort_keys=True))
        return 1


# A single owner request may need several verified batches. Keep each batch
# small and atomic; the cutoff comes from the authenticated GitHub event.
AUTO_REGIONS = ("Nederland", "Extra opvolging", "Extra vervolg")
MAX_AUTO_BATCHES = 12
MAX_AUTO_SECONDS = 85 * 60


def main():
    if os.getenv("LEAD_AUTO_TARGET") != "1":
        return _single()
    from lead_campaign_counter import remaining

    started = time.monotonic()
    since = os.getenv("LEAD_CAMPAIGN_SINCE_UTC", "")
    goal_text = os.getenv("LEAD_CAMPAIGN_GOAL", "")
    if not goal_text.isascii() or not goal_text.isdecimal():
        return 1
    goal = int(goal_text)
    if not since or not 1 <= goal <= 1000:
        return 1
    try:
        owner_run = os.getenv("GITHUB_EVENT_NAME") == "issue_comment"
        hint_pool = None
        scan_memo = RunScanMemo() if owner_run else None
        if owner_run:
            from lead_audit_handoff import owner_goal, main as finalize
            from no_website_priority import HintPool
            _, event_goal = owner_goal()
            if event_goal != goal:
                raise RuntimeError("owner_goal_mismatch")
            try:
                hint_pool = HintPool.load()
            except Exception as exc:
                safe = {"private_no_site_read_failed": "HINT_REGISTER_READ_FAILED",
                        "private_no_site_read_invalid": "HINT_REGISTER_INVALID",
                        "private_no_site_header_conflict": "HINT_REGISTER_HEADER_CONFLICT",
                        "private_no_site_history_invalid": "HINT_REGISTER_HISTORY_INVALID"}
                print("PRIVATE_NO_SITE_HINTS_PREFLIGHT=blocked diagnostic=" +
                      safe.get(str(exc), "HINT_REGISTER_UNCLASSIFIED"))
        scope = {"run_id": os.environ["GITHUB_RUN_ID"]} if owner_run else {}
        # Reuse the progress snapshots for a conservative reservation BEFORE discovery.
        left = remaining(since, goal=goal, **scope, **({"check_capacity": True} if owner_run else {}))
        no_progress = 0
        for n in range(MAX_AUTO_BATCHES):
            if left == 0:
                print(json.dumps({"status": "complete", "remaining": 0,
                                  "requested": goal, "emails_sent": 0,
                                  "mailbox_writes": 0, "public_identities": 0},
                                 sort_keys=True))
                return finalize(hint_pool) if owner_run else 0
            if time.monotonic() - started >= MAX_AUTO_SECONDS:
                break
            os.environ["REGION"] = AUTO_REGIONS[n % len(AUTO_REGIONS)]
            status = _single(hint_pool=hint_pool, remaining_count=left,
                             **({"scan_memo": scan_memo} if owner_run else {}))
            if status == 1:  # System, credential or source-integrity failure.
                return 1
            updated = remaining(since, goal=goal, **scope)  # Fresh private readback.
            no_progress = no_progress + 1 if updated >= left else 0
            left = updated
            if no_progress >= len(AUTO_REGIONS):
                break
        done = left == 0
        print(json.dumps({"status": "complete" if done else "partial",
                          "requested": goal, "remaining": left,
                          "reason": "" if done else "bounded_sources_or_time",
                          "emails_sent": 0, "mailbox_writes": 0,
                          "public_identities": 0}, sort_keys=True))
        # One final readback and hint append, never on a partial cohort.
        return finalize(hint_pool) if owner_run else 0
    except Exception:
        print(json.dumps({"status": "blocked",
                          "reason": "campaign_progress_unavailable",
                          "emails_sent": 0, "public_identities": 0},
                         sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
