"""Offline safety gate for anonymous Leads E2E receipts.

Schema checks do not authenticate evidence. An eligible receipt still requires
independent live source/readback verification by webactueel-workflow.
"""
import argparse
import json
import re

STATUSES = frozenset({"PASS", "NO_CHANGE", "BLOCKED", "NOT_RUN"})
STEPS = ("execute", "no_website_hints", "technical_seo", "ux_booking",
         "private_readback", "independent_qa")
ZERO_CHECKS = ("unverified_counted", "duplicate_new_leads",
               "unauthorized_messages", "unauthorized_forms",
               "unauthorized_bookings", "paid_ahrefs_units", "paid_provider_requests",
               "public_pii_incidents")
FIELDS = frozenset({"workflow_id", "run_id", "mode", "source_sha256",
                    "source_sha256_after", "repository_sha", "repository_sha_after",
                    "release_revision", "source_set_version", "project_source_set_version",
                    "requested_goal", "verified_count", "step_results",
                    "readback_verified", "safety_checks", "rollback_reference",
                    "evidence_refs"})
HASH = re.compile(r"[0-9a-f]{64}\Z")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
OPAQUE = re.compile(r"[A-Za-z0-9_.:/-]{1,160}\Z")
RUN = re.compile(r"[1-9][0-9]{0,19}\Z")


class ReceiptError(ValueError):
    """Fail-closed input error; messages intentionally contain no payload."""


def _pairs_no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ReceiptError("duplicate_json_key")
        result[key] = value
    return result


def parse_receipt(raw):
    try:
        return json.loads(raw, object_pairs_hook=_pairs_no_duplicates)
    except json.JSONDecodeError:
        raise ReceiptError("invalid_json") from None


def _opaque(text):
    return type(text) is str and bool(OPAQUE.fullmatch(text))


def check_receipt(data):
    """Return a redacted gate outcome; never equate this with live QA evidence."""
    if type(data) is not dict or set(data) != FIELDS:
        raise ReceiptError("receipt_fields_invalid")
    if type(data["mode"]) is not str or data["mode"] not in {"CHECK", "SYNTHETIC", "LIVE"}:
        raise ReceiptError("mode_invalid")
    if not (type(data["run_id"]) is str and RUN.fullmatch(data["run_id"])):
        raise ReceiptError("run_id_invalid")
    if not _opaque(data["workflow_id"]):
        raise ReceiptError("workflow_id_invalid")
    for k in ("source_sha256", "source_sha256_after"):
        if type(data[k]) is not str or not HASH.fullmatch(data[k]):
            raise ReceiptError("source_hash_invalid")
    for k in ("repository_sha", "repository_sha_after"):
        if type(data[k]) is not str or not COMMIT.fullmatch(data[k]):
            raise ReceiptError("repository_hash_invalid")
    for k in ("release_revision", "source_set_version",
              "project_source_set_version", "rollback_reference"):
        if not _opaque(data[k]):
            raise ReceiptError("version_or_rollback_invalid")
    goal, verified = data["requested_goal"], data["verified_count"]
    if (type(goal) is not int or type(verified) is not int or
            not 0 <= goal <= 1000 or not 0 <= verified <= goal):
        raise ReceiptError("lead_counts_invalid")
    steps = data["step_results"]
    if type(steps) is not dict or set(steps) != set(STEPS) or any(
            type(status) is not str or status not in STATUSES
            for status in steps.values()):
        raise ReceiptError("step_status_invalid")
    if type(data["readback_verified"]) is not bool:
        raise ReceiptError("readback_type_invalid")
    safety = data["safety_checks"]
    if type(safety) is not dict or set(safety) != set(ZERO_CHECKS) | {"suppression_checked"}:
        raise ReceiptError("safety_schema_invalid")
    if any(type(safety[k]) is not int or safety[k] != 0 for k in ZERO_CHECKS):
        raise ReceiptError("safety_invariant_failed")
    if type(safety["suppression_checked"]) is not bool:
        raise ReceiptError("suppression_type_invalid")
    refs = data["evidence_refs"]
    if type(refs) is not dict or not set(refs).issubset(STEPS) or any(
            not _opaque(value) for value in refs.values()):
        raise ReceiptError("evidence_reference_invalid")

    mode = data["mode"]
    if mode == "CHECK":
        if (goal or verified or data["readback_verified"] or
                steps["execute"] != "PASS" or
                any(steps[k] != "NOT_RUN" for k in STEPS if k != "execute")):
            raise ReceiptError("check_not_production")
    if mode == "SYNTHETIC" and data["readback_verified"]:
        raise ReceiptError("mock_readback_not_live")

    gates = []
    if mode != "LIVE":
        gates.append("live_execution_not_run")
    if goal not in (100, 200, 300) or verified != goal:
        gates.append("verified_goal_not_complete")
    if not data["readback_verified"]:
        gates.append("live_readback_not_verified")
    if not safety["suppression_checked"]:
        gates.append("suppression_not_verified")
    if data["source_sha256"] != data["source_sha256_after"]:
        gates.append("source_changed_during_run")
    if data["repository_sha"] != data["repository_sha_after"]:
        gates.append("code_changed_during_run")
    for k in STEPS:
        valid = ("PASS", "NO_CHANGE") if k == "no_website_hints" else ("PASS",)
        if steps[k] not in valid:
            gates.append("step_not_pass_" + k)
    for k in STEPS:
        if k != "no_website_hints" or steps[k] == "PASS":
            if k not in refs and mode == "LIVE":
                gates.append("evidence_missing_" + k)
    return {"schema_valid": True, "candidate_for_independent_live_qa": not gates,
            "release_status": "REVIEW_REQUIRED" if not gates else "BLOCKED",
            "remaining_gates": gates}


def main():
    parser = argparse.ArgumentParser(description="Offline anonymous Leads receipt check")
    parser.add_argument("receipt", help="Private JSON receipt file; never commit the file")
    args = parser.parse_args()
    try:
        with open(args.receipt, encoding="utf-8") as f:
            data = parse_receipt(f.read())
        result = check_receipt(data)
    except (OSError, ReceiptError):
        print(json.dumps({"schema_valid": False, "release_status": "BLOCKED",
                          "error_class": "receipt_invalid"}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0 if result["candidate_for_independent_live_qa"] else 1


if __name__ == "__main__":
    raise SystemExit(main())