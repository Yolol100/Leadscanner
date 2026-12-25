"""Strict, owner-only ChatGPT command transport for existing Leadscanner work.

GitHub issue comments contain only opaque commands. The project controller and
Leads Skill remain authoritative; this is a bounded execution adapter only.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys

from target_scope import DEFAULT_LEAD_KEYWORDS

REPO = "Yolol100/Leadscanner"
ISSUE = 1720
OWNER = "Yolol100"
PREFIX = "LEADS_CHAT_V1:"
PREFIX2 = "LEADS_CHAT_V2:"
SEND_MODE = "SEND"
REVIEW_MODES = frozenset(f"REVIEW_EVIDENCE_{i}" for i in range(1, 6))
RETEST_MODE = "RETEST_SPECIALISTS_47144650987"
ALTERNATE_MODE = "DIAGNOSE_ALTERNATE_HOMEPAGE_47144650987"
UX_GAP_MODE = "RETEST_UX_47232331910"
UX_EVIDENCE_MODE = "CAPTURE_UX_EVIDENCE_47232331910"
UX_FINAL_MODE = "FINAL_UX_DIAG_47232331910"
EMAIL_HOME_MODE = "EMAIL_HOME_RECHECK_2097"
EMAIL_FRESH_MODE = "EMAIL_FRESH_AUDIT_2097"
EMAIL_GAP_MODE = "EMAIL_GAP_RETEST_2097"
EMAIL_GAP_RESUME_MODE = "EMAIL_GAP_RESUME_2097"
EMAIL_PROOF_CANARY_MODE = "EMAIL_PROOF_CANARY_2097"
EMAIL_PROOF_RECOVERY_MODE = "EMAIL_PROOF_RECOVERY_2097"
EMAIL_IDENTITY_BENCHMARK_MODE = "EMAIL_IDENTITY_BENCHMARK_2097"
EMAIL_MX_DIAGNOSTIC_MODE = "EMAIL_MX_DIAGNOSTIC_2097"
EMAIL_MAILBOX_READONLY_MODE = "EMAIL_MAILBOX_READONLY_AUDIT_2097"
HISTORY_EVIDENCE_500_MODE = "EVIDENCE_NEEDS_MANUAL_500"
SECOND_PASS_MODE = "EVIDENCE_SECOND_PASS_500"
NO_WEBSITE_HINT_DIAGNOSTIC_MODE = "NO_WEBSITE_HINTS_DIAGNOSTIC"
NO_WEBSITE_HINT_CANARY_MODE = "NO_WEBSITE_HINTS_CANARY"
REGIONAL_VERIFIED = {
    "VERIFIED_REGION_01": "Rotterdam",
    "VERIFIED_REGION_02": "Amsterdam",
    "VERIFIED_REGION_03": "Breda",
    "VERIFIED_REGION_04": "Tilburg",
    "VERIFIED_REGION_05": "Nijmegen",
    "VERIFIED_REGION_06": "Enschede",
    "VERIFIED_REGION_07": "Apeldoorn",
    "VERIFIED_REGION_08": "Alkmaar",
    "VERIFIED_REGION_09": "Leiden",
    "VERIFIED_REGION_10": "Dordrecht",
    "VERIFIED_REGION_11": "Venlo",
    "VERIFIED_REGION_12": "Almere",
    "VERIFIED_REGION_13": "Amersfoort",
    "VERIFIED_REGION_14": "Deventer",
    "VERIFIED_REGION_15": "Emmen",
    "VERIFIED_REGION_16": "Hoorn",
    "VERIFIED_REGION_17": "Roosendaal",
    "VERIFIED_REGION_18": "Gouda",
    "VERIFIED_REGION_19": "Heerlen",
    "VERIFIED_REGION_20": "Hilversum",
    "VERIFIED_REGION_21": "Ede",
    "VERIFIED_REGION_22": "Hengelo",
    "VERIFIED_REGION_23": "Doetinchem",
    "VERIFIED_REGION_24": "Sittard",
}
# Only bounded, owner-authorized follow-up campaigns may raise the count to 500.
EXTRA_VERIFIED = {
    "VERIFIED_EXTRA_50": "Extra opvolging",
    "VERIFIED_EXTRA_50_ALT": "Extra vervolg",
}
REQUIRES_ID = frozenset({RETEST_MODE, ALTERNATE_MODE, UX_GAP_MODE, UX_EVIDENCE_MODE, UX_FINAL_MODE, EMAIL_HOME_MODE, EMAIL_FRESH_MODE, EMAIL_GAP_MODE, EMAIL_GAP_RESUME_MODE, EMAIL_PROOF_CANARY_MODE, EMAIL_PROOF_RECOVERY_MODE, EMAIL_IDENTITY_BENCHMARK_MODE, EMAIL_MX_DIAGNOSTIC_MODE, EMAIL_MAILBOX_READONLY_MODE, NO_WEBSITE_HINT_DIAGNOSTIC_MODE, NO_WEBSITE_HINT_CANARY_MODE, "EVIDENCE", HISTORY_EVIDENCE_500_MODE, SECOND_PASS_MODE, "HINTS_10", "HINTS_30", "HINTS_50", "HINTS_100", "VERIFIED_100", SEND_MODE}) | REVIEW_MODES | REGIONAL_VERIFIED.keys() | EXTRA_VERIFIED.keys()
# Legacy discovery syntax remains parseable for historical idempotency checks.
# Only exact-goal requests may start new discovery through the production entrypoint.
RETIRED_SEARCH_MODES = frozenset({"HINTS_10", "HINTS_30", "HINTS_50", "HINTS_100",
                                  "VERIFIED_100"}) | REGIONAL_VERIFIED.keys() | EXTRA_VERIFIED.keys()
REQUEST_RE = re.compile(r"r-[0-9a-f]{32}\Z")
MAX_COMMENT_PAGES = 20
MODES = frozenset({
    RETEST_MODE, ALTERNATE_MODE, UX_GAP_MODE, UX_EVIDENCE_MODE, UX_FINAL_MODE, EMAIL_HOME_MODE, EMAIL_FRESH_MODE, EMAIL_GAP_MODE, EMAIL_GAP_RESUME_MODE, EMAIL_PROOF_CANARY_MODE, EMAIL_PROOF_RECOVERY_MODE, EMAIL_IDENTITY_BENCHMARK_MODE, EMAIL_MX_DIAGNOSTIC_MODE, EMAIL_MAILBOX_READONLY_MODE, NO_WEBSITE_HINT_DIAGNOSTIC_MODE, NO_WEBSITE_HINT_CANARY_MODE, "CHECK", "CHECK_SPECIALISTS", "EVIDENCE", HISTORY_EVIDENCE_500_MODE, SECOND_PASS_MODE, "HINTS_10", "HINTS_30",
    "HINTS_50", "HINTS_100", "VERIFIED_100", "DRAFT_PREVIEW", SEND_MODE,
}) | REVIEW_MODES | REGIONAL_VERIFIED.keys() | EXTRA_VERIFIED.keys()


def requested_goal(mode):
    """New owner-only V2 mode. Numbers are strict, never shell input."""
    match = re.fullmatch(r"VERIFIED_GOAL_([1-9][0-9]{0,3})", str(mode))
    if specialists_requested(mode):
        return int(str(mode).split("_")[2])
    goal = int(match[1]) if match else 0
    return goal if 1 <= goal <= 1000 else None



def specialists_requested(mode):
    """Only an explicit, bounded owner command may request both audits."""
    return re.fullmatch(r"VERIFIED_GOAL_(100|200|300)_WITH_AUDITS", str(mode)) is not None


def existing_audit_scope(mode):
    match = re.fullmatch(r"AUDIT_EXISTING_([1-9][0-9]{0,19})_(15|100|200|300)", str(mode))
    return (match[1], int(match[2])) if match else None


def parse_command(raw: object) -> tuple[str, str | None]:
    """Legacy read-only syntax or idempotent, opaque-ID on-demand request."""
    if not isinstance(raw, str):
        raise ValueError("command_missing")
    if raw.startswith(PREFIX):
        mode = raw[len(PREFIX):]
        if mode not in MODES or raw != PREFIX + mode:
            raise ValueError("command_not_allowlisted")
        if mode in REQUIRES_ID:
            raise ValueError("command_request_id_required")
        return mode, None
    if raw.startswith(PREFIX2):
        parts = raw[len(PREFIX2):].split(":")
        if (len(parts) != 2 or
                (parts[0] not in REQUIRES_ID and requested_goal(parts[0]) is None
                 and existing_audit_scope(parts[0]) is None)
                or not REQUEST_RE.fullmatch(parts[1])
                or raw != PREFIX2 + parts[0] + ":" + parts[1]):
            raise ValueError("command_request_id_invalid")
        return parts[0], parts[1]
    raise ValueError("command_missing")


def validate(event: dict, *, event_name: str = "issue_comment") -> str:
    """Fail closed on a foreign issue, actor, repository, event or command."""
    if not isinstance(event, dict) or event_name != "issue_comment":
        raise ValueError("event_invalid")
    issue = event.get("issue") or {}
    comment = event.get("comment") or {}
    repo = event.get("repository") or {}
    if (event.get("action") != "created"
            or repo.get("full_name") != REPO
            or issue.get("number") != ISSUE
            or issue.get("pull_request")
            or (comment.get("user") or {}).get("login") != OWNER):
        raise ValueError("event_unauthorized")
    mode, _ = parse_command(comment.get("body"))
    return mode


def list_issue_comments() -> list[dict]:
    """Read existing issue history with stdlib only; fail closed if incomplete."""
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if not token:
        raise RuntimeError("command_history_token_missing")
    from urllib.parse import urlencode
    from urllib.request import Request, urlopen
    endpoint = f"https://api.github.com/repos/{REPO}/issues/{ISSUE}/comments"
    result = []
    try:
        for page in range(1, MAX_COMMENT_PAGES + 1):
            url = endpoint + "?" + urlencode({"per_page": 100, "page": page})
            request = Request(url, headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            })
            with urlopen(request, timeout=20) as response:
                if response.status != 200:
                    raise RuntimeError("command_history_unavailable")
                records = json.load(response)
            if not isinstance(records, list) or len(records) > 100:
                raise RuntimeError("command_history_invalid")
            result.extend(records)
            if len(records) < 100:
                return result
    except Exception:
        raise RuntimeError("command_history_unavailable") from None
    raise RuntimeError("command_history_too_large")


def authorize_once(event: dict, comments: list[dict], *, attempt: int = 1) -> bool:
    """Only earliest owner-comment for an opaque ID may execute private writes."""
    mode = validate(event)
    if mode not in REQUIRES_ID and requested_goal(mode) is None and existing_audit_scope(mode) is None:
        return True
    if attempt != 1:
        return False
    current = event["comment"]
    current_id = current.get("id")
    if not isinstance(current_id, int) or current_id <= 0:
        raise ValueError("command_comment_id_missing")
    _, request_id = parse_command(current.get("body"))
    if not isinstance(comments, list):
        raise RuntimeError("command_history_invalid")
    actual = [row for row in comments if row.get("id") == current_id]
    if (len(actual) != 1 or actual[0].get("body") != current["body"]
            or (actual[0].get("user") or {}).get("login") != OWNER):
        raise RuntimeError("command_history_current_missing")
    previous_retest = False
    previous_ux_retest = False
    previous_ux_evidence = False
    previous_email_fresh = False
    previous_email_gap = False
    previous_email_proof = False
    previous_email_recovery = False
    for row in comments:
        older = row.get("id")
        if not isinstance(older, int) or older <= 0 or older >= current_id:
            continue
        body = row.get("body")
        if not isinstance(body, str) or not body.startswith(PREFIX2):
            continue
        try:
            previous_mode, previous_id = parse_command(body)
        except ValueError:
            continue
        if (row.get("user") or {}).get("login") == OWNER:
            previous_retest = previous_retest or previous_mode == RETEST_MODE
            previous_ux_retest = previous_ux_retest or previous_mode == UX_GAP_MODE
            previous_ux_evidence = previous_ux_evidence or previous_mode == UX_EVIDENCE_MODE
            previous_email_fresh = previous_email_fresh or previous_mode == EMAIL_FRESH_MODE
            previous_email_gap = previous_email_gap or previous_mode == EMAIL_GAP_MODE
            previous_email_proof = previous_email_proof or previous_mode == EMAIL_PROOF_CANARY_MODE
            previous_email_recovery = previous_email_recovery or previous_mode == EMAIL_PROOF_RECOVERY_MODE
            if mode in {RETEST_MODE, ALTERNATE_MODE, UX_GAP_MODE, UX_EVIDENCE_MODE, UX_FINAL_MODE, EMAIL_GAP_MODE, EMAIL_PROOF_CANARY_MODE, EMAIL_PROOF_RECOVERY_MODE, EMAIL_IDENTITY_BENCHMARK_MODE} and previous_mode == mode:
                return False
        if previous_id == request_id:
            if body == current["body"] and (row.get("user") or {}).get("login") == OWNER:
                return False
            raise RuntimeError("command_request_id_conflict")
    if mode == EMAIL_GAP_MODE:
        return previous_email_fresh
    if mode == EMAIL_IDENTITY_BENCHMARK_MODE:
        return previous_email_fresh and previous_email_gap and previous_email_proof and previous_email_recovery
    if mode == EMAIL_PROOF_RECOVERY_MODE:
        return previous_email_fresh and previous_email_gap and previous_email_proof
    if mode in {EMAIL_GAP_RESUME_MODE, EMAIL_PROOF_CANARY_MODE}:
        return previous_email_fresh and previous_email_gap
    if mode == UX_EVIDENCE_MODE:
        return previous_ux_retest
    if mode == UX_FINAL_MODE:
        return previous_ux_retest and previous_ux_evidence
    return mode != ALTERNATE_MODE or previous_retest


def execute(mode: str, *, event=None) -> None:
    """Execute bounded, owner-only research. Never send mail."""
    goal = requested_goal(mode)
    scope = existing_audit_scope(mode)
    if scope:
        if (validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", "")) != mode
                or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"
                or scope[0] == os.environ.get("GITHUB_RUN_ID")):
            raise RuntimeError("existing_audit_dispatch_gate")
        output = os.environ.get("GITHUB_OUTPUT")
        if not output:
            raise RuntimeError("existing_audit_dispatch_output_missing")
        # Only validated scalar routing metadata. No private credentials or sites.
        with open(output, "a", encoding="utf-8") as stream:
            stream.write("existing_audit_ready=true\n")
            stream.write("existing_audit_source_run=" + scope[0] + "\n")
            stream.write("existing_audit_goal=" + str(scope[1]) + "\n")
        print("EXISTING_AUDIT_DISPATCH=ready")
        return
    if mode not in MODES and goal is None:
        raise ValueError("mode_not_allowlisted")
    if mode == RETEST_MODE:
        from specialist_retest import run_for_owner
        run_for_owner(event)
        return
    if mode == ALTERNATE_MODE:
        from specialist_alternate_homepage import run_for_owner
        run_for_owner(event)
        return
    if mode == UX_GAP_MODE:
        from specialist_ux_gap_retest import run_for_owner
        run_for_owner(event)
        return
    if mode == UX_EVIDENCE_MODE:
        from specialist_ux_gap_evidence import run_for_owner
        run_for_owner(event)
        return
    if mode == UX_FINAL_MODE:
        from specialist_ux_final_diagnostic import run_for_owner
        run_for_owner(event)
        return
    if mode == EMAIL_HOME_MODE:
        from email_homepage_recheck import run_for_owner
        run_for_owner(event)
        return
    if mode == EMAIL_FRESH_MODE:
        from email_publication_audit import run_for_owner
        run_for_owner(event)
        return
    if mode in {EMAIL_GAP_MODE, EMAIL_GAP_RESUME_MODE}:
        from email_publication_gap_retest import run_for_owner
        run_for_owner(event)
        return
    if mode in {EMAIL_PROOF_CANARY_MODE, EMAIL_PROOF_RECOVERY_MODE, EMAIL_IDENTITY_BENCHMARK_MODE}:
        from email_proof_canary import run_for_owner
        run_for_owner(event)
        return
    if mode == EMAIL_MX_DIAGNOSTIC_MODE:
        from email_mx_diagnostic import run_for_owner
        run_for_owner(event)
        return
    if mode == EMAIL_MAILBOX_READONLY_MODE:
        from email_mailbox_readonly_audit import run_for_owner
        run_for_owner(event)
        return
    if mode == NO_WEBSITE_HINT_DIAGNOSTIC_MODE:
        from no_website_hint_diagnostic import main as diagnose_hints
        diagnose_hints()
        return
    if mode == NO_WEBSITE_HINT_CANARY_MODE:
        from no_website_hint_canary import main as run_canary
        run_canary()
        return
    if mode == SEND_MODE:
        from outreach_send import run_for_owner
        run_for_owner(event, send_enabled=os.getenv("LEAD_SEND_ENABLED", "false"))
        return
    if mode == "CHECK_SPECIALISTS":
        from specialist_canary import run_for_owner
        run_for_owner(event)
        return
    if mode == "DRAFT_PREVIEW":
        from draft_preview import run_for_owner
        run_for_owner(event)
        return
    if mode == "CHECK":
        from registry_readonly import load_discovery_suppressions
        # CHECK must cover exactly the same historical, HMAC, LeadHistory
        # and DraftQueue sources as new discovery, not just the baseline.
        entries = load_discovery_suppressions()
        if len(entries) < 2:
            raise RuntimeError("suppression_incomplete")
        print("LEADS_CHAT_PREFLIGHT=green")
        return
    if mode == "EVIDENCE":
        args = ["scripts/fast_website_evidence.py",
                "--source", "Approved", "--batch", "1", "--force"]
    elif mode == HISTORY_EVIDENCE_500_MODE:
        args = ["scripts/fast_website_evidence.py",
                "--source", "LeadHistoryNeedsManual500"]
    elif mode == SECOND_PASS_MODE:
        args = ["scripts/fast_website_evidence.py", "--source", "LeadHistorySecondPass500"]
    elif mode in REVIEW_MODES:
        batch = mode.rsplit("_", 1)[1]
        # Retry unverified evidence only; keep fresh independently verified
        # records unchanged instead of risking 100 unrelated website failures.
        # Expired verified cache entries are still checked by run() before reuse.
        args = ["scripts/fast_website_evidence.py",
                "--source", "Review450", "--batch", batch]
    elif mode.startswith("HINTS_"):
        limit = mode.removeprefix("HINTS_")
        args = ["scripts/new_leads.py", "--region", "Nederland",
                "--keywords", "vakbedrijven", "--limit", limit,
                "--radius-km", "25", "--summary-only", "--private-handoff"]
    elif mode == "VERIFIED_100" or goal is not None:
        args = ["scripts/verified_fill.py"]
    elif mode in REGIONAL_VERIFIED or mode in EXTRA_VERIFIED:
        # Exact allowlist: no free-text region, shell command, or user-supplied
        # parameters. Existing verification and private suppression gates apply.
        args = ["scripts/verified_fill.py"]
    else:
        raise ValueError("mode_not_supported")
    if goal is not None:
        from datetime import datetime, timezone
        stamp = (event or {}).get("comment", {}).get("created_at", "")
        try:
            created = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
            if created.tzinfo is None or created > datetime.now(timezone.utc):
                raise ValueError("invalid time")
        except (TypeError, ValueError, AttributeError):
            raise ValueError("command_created_at_missing") from None
        environment = dict(os.environ)
        environment.update(
            LEAD_AUTO_TARGET="1",
            REGION="Nederland",
            KEYWORDS=",".join(DEFAULT_LEAD_KEYWORDS),
            RADIUS="30",
            LEAD_CAMPAIGN_SINCE_UTC=created.isoformat(),
            LEAD_CAMPAIGN_GOAL=str(goal),
            LEAD_SPECIALISTS_REQUESTED="1" if specialists_requested(mode) else "0",
        )
        subprocess.run([sys.executable, *args], check=True, env=environment)
    elif mode in REGIONAL_VERIFIED or mode in EXTRA_VERIFIED:
        environment = dict(os.environ)
        environment.update(
            REGION=(EXTRA_VERIFIED[mode] if mode in EXTRA_VERIFIED
                    else REGIONAL_VERIFIED[mode]),
            KEYWORDS="vakbedrijven", RADIUS="30",
            LEAD_CAMPAIGN_SINCE_UTC="2026-11-11T12:42:00+00:00",
            LEAD_CAMPAIGN_GOAL=("500" if mode in EXTRA_VERIFIED else "450"),
        )
        subprocess.run([sys.executable, *args], check=True, env=environment)
    else:
        subprocess.run([sys.executable, *args], check=True)
    # Research execution can be partial; source JSON reports exact completion.
    print("LEADS_CHAT_COMMAND=processed mode=" + mode)


def main() -> int:
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text("utf-8"))
        mode = validate(event, event_name=os.environ.get("GITHUB_EVENT_NAME", ""))
        if mode in RETIRED_SEARCH_MODES:
            print("LEADS_CHAT_COMMAND=blocked retired_search_mode_use_exact_goal")
            return 1
        if mode in REQUIRES_ID or requested_goal(mode) is not None or existing_audit_scope(mode) is not None:
            raw_attempt = os.getenv("GITHUB_RUN_ATTEMPT", "1")
            if not raw_attempt.isdigit() or int(raw_attempt) < 1:
                raise RuntimeError("command_run_attempt_invalid")
            attempt = int(raw_attempt)
            # A GitHub re-run may repeat an already-committed private write.
            if attempt > 1:
                print("LEADS_CHAT_COMMAND=retry_noop")
                return 0
            if not authorize_once(event, list_issue_comments(), attempt=attempt):
                print("LEADS_CHAT_COMMAND=duplicate_noop")
                return 0
        execute(mode, event=event)
        return 0
    except Exception as exc:
        # Emit only a fixed allowlisted diagnostic code; never log exception
        # text, credentials, identities, request IDs, URLs or tracebacks.
        safe_codes = {
            "fresh_email_exact_cohort_changed": "AUDIT_COHORT_MISMATCH",
            "email_gap_original_incomplete": "AUDIT_SOURCE_RECEIPT_MISMATCH",
            "email_gap_exact_scope_changed": "AUDIT_GAP_SCOPE_MISMATCH",
            "email_gap_replay_or_capacity": "AUDIT_REPLAY_OR_CAPACITY_GUARD",
            "email_gap_source_changed": "AUDIT_SOURCE_CHANGED",
            "email_gap_append_unconfirmed": "AUDIT_APPEND_READBACK_FAILED",
            "email_gap_result_binding_invalid": "AUDIT_RESULT_BINDING_FAILED",
            "registry_credentials_missing": "REGISTRY_CREDENTIAL_MISSING",
            "registry_auth_invalid": "REGISTRY_AUTH_INVALID",
            "registry_read_failed": "REGISTRY_READ_FAILED",
            "registry_read_error": "REGISTRY_READ_FAILED",
            "historical_suppression_unavailable": "HISTORICAL_SUPPRESSION_UNAVAILABLE",
            "command_history_unavailable": "OWNER_HISTORY_UNAVAILABLE",
            "command_history_invalid": "OWNER_HISTORY_INVALID",
            "command_history_too_large": "OWNER_HISTORY_LIMIT",
        }
        code = safe_codes.get(str(exc), "UNCLASSIFIED_EXCEPTION")
        print("LEADS_CHAT_COMMAND=blocked diagnostic=" + code)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
