#!/usr/bin/env python3
"""Gated Webactueel release batch. Read-only by design; never deploys or sends mail.

Run from the Leadscanner checkout:
    python3 scripts/master_release_batch.py
    python3 scripts/master_release_batch.py --evidence /secure/private-release-gates.json

The evidence JSON must contain independently verified booleans and opaque receipts.
It is deliberately NOT a release authorization or an automatic production deployer.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPO = "Yolol100/Leadscanner"
STAGING = "https://webactueel-commercial-review-staging.andrew-baeten.workers.dev"
REQUIRED_GATES = (
    "source_manifest_acl_and_hash_verified",
    "production_target_and_rollback_verified",
    "approved_icp_capacity_and_services",
    "weights_reviewed_against_real_work",
    "private_identity_suppression_and_audit_join_verified",
    "false_positive_negative_review_completed",
    "privacy_and_contact_policy_review_completed",
    "real_staging_packet_and_human_decision_verified",
    "independent_live_lead_batch_and_readback_verified",
    "owner_production_release_authorized",
)
TESTS = (
    "test_commercial_fit",
    "test_commercial_fit_evidence",
    "test_commercial_fit_pipeline",
    "test_commercial_fit_review",
    "test_publish_commercial_fit_review",
)


def now():
    return datetime.now(timezone.utc).isoformat()


def check(name, passed, detail):
    return {"name": name, "status": "PASS" if passed else "BLOCKED", "detail": detail}


def fetch_json(url):
    request = Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "Webactueel-release-audit"})
    with urlopen(request, timeout=12) as response:
        return json.load(response)


def git_head():
    result = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
    return result.stdout.strip() if result.returncode == 0 else ""


def github_ci():
    data = fetch_json("https://api.github.com/repos/" + REPO + "/actions/runs?per_page=20")
    runs = [run for run in data.get("workflow_runs", []) if
            run.get("name") == "Fresh Leads — alleen CI en anonieme bronproef"
            and run.get("event") == "push" and run.get("head_branch") == "main"]
    if not runs:
        return check("main_ci", False, "No matching main push CI run")
    run = runs[0]
    good = (run.get("conclusion") == "success" and run.get("status") == "completed"
            and run.get("head_sha") == git_head())
    return check("main_ci", good, {"sha": run.get("head_sha"),
                                  "matches_checked_out_commit": run.get("head_sha") == git_head(),
                                  "run_url": run.get("html_url")})


def staging_health():
    data = fetch_json(STAGING + "/health")
    return check("staging_health", data.get("ok") is True and
                 data.get("mode") == "staging" and data.get("production_integration") is False,
                 {"mode": data.get("mode"), "production_integration": data.get("production_integration")})


def local_source():
    root = Path(__file__).resolve().parents[1]
    expected = ("AGENTS.md", "docs/lead-only-scope.md", "docs/release-receipt-contract.md",
                "cloudflare/commercial-review/src/index.mjs",
                ".github/workflows/commercial-review-staging.yml")
    missing = [p for p in expected if not (root / p).is_file()]
    return check("local_source", not missing, {"missing": missing, "git_head": git_head()})


def run_tests():
    root = Path(__file__).resolve().parents[1]
    args = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-q"]
    # Match the existing Fresh Leads CI import path. Preserve inherited PYTHONPATH.
    env = dict(__import__("os").environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(root / "scripts") + (__import__("os").pathsep + existing if existing else "")
    try:
        completed = subprocess.run(args, cwd=root, env=env, capture_output=True, text=True, timeout=300)
        return check("offline_python_regressions", completed.returncode == 0,
                     {"exit_code": completed.returncode,
                      "summary": (completed.stdout + completed.stderr)[-1200:]})
    except (OSError, subprocess.TimeoutExpired) as error:
        return check("offline_python_regressions", False, type(error).__name__)


def run_node_tests():
    root = Path(__file__).resolve().parents[1]
    args = ["node", "--test", "tests/test_commercial_review_worker.mjs",
            "tests/test_commercial_review_oidc.mjs"]
    try:
        completed = subprocess.run(args, cwd=root, capture_output=True, text=True, timeout=90)
        return check("offline_worker_oidc_regressions", completed.returncode == 0,
                     {"exit_code": completed.returncode,
                      "summary": (completed.stdout + completed.stderr)[-900:]})
    except (OSError, subprocess.TimeoutExpired) as error:
        return check("offline_worker_oidc_regressions", False, type(error).__name__)


def load_evidence(path):
    if path is None:
        return {}
    source = Path(path).expanduser().resolve()
    if source.stat().st_size > 32768:
        raise ValueError("evidence file exceeds 32 KiB")
    payload = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("evidence must be an object")
    return payload


def evidence_gates(evidence):
    gates = evidence.get("gates", {})
    receipts = evidence.get("receipts", {})
    if not isinstance(gates, dict) or not isinstance(receipts, dict):
        return [check(key, False, "Malformed gate/receipt object") for key in REQUIRED_GATES]
    result = []
    for key in REQUIRED_GATES:
        # A bare true is insufficient: require an opaque nonempty source receipt as well.
        receipt = receipts.get(key)
        valid = gates.get(key) is True and isinstance(receipt, str) and 8 <= len(receipt) <= 256
        result.append(check(key, valid, "Private independently verified receipt present" if valid
                            else "Missing independently verified gate and opaque receipt"))
    return result


def safe_task(name, fn):
    try:
        return fn()
    except (OSError, HTTPError, URLError, ValueError, json.JSONDecodeError,
            subprocess.SubprocessError) as error:
        return check(name, False, type(error).__name__ + ": " + str(error)[:200])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", help="Private evidence file; never commit or upload it")
    parser.add_argument("--no-tests", action="store_true", help="Read-only remote and source preflight only")
    args = parser.parse_args()
    report = {"controller": "webactueel-workflow", "repository": REPO, "started_at": now(),
              "environment": "release-readiness-only", "production_mutations": 0,
              "outreach_sent": 0, "phases": []}

    # Phase 1: independent, bounded read-only checks in parallel.
    jobs = (("local_source", local_source), ("main_ci", github_ci),
            ("staging_health", staging_health))
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [(name, pool.submit(safe_task, name, fn)) for name, fn in jobs]
        preflight = [future.result() for _, future in futures]
    report["phases"].append({"phase": 1, "name": "source_and_runtime_preflight",
                             "checks": preflight})

    # Phase 2: offline tests only. No prospect network, database writes or deploy.
    tests = []
    if not args.no_tests:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(safe_task, name, fn) for name, fn in
                       (("offline_python_regressions", run_tests),
                        ("offline_worker_oidc_regressions", run_node_tests))]
            tests = [future.result() for future in futures]
    else:
        tests = [{"name": "offline_regressions", "status": "NOT_RUN", "detail": "--no-tests"}]
    report["phases"].append({"phase": 2, "name": "isolated_regressions", "checks": tests})

    # Phase 3: private evidence receipts are attestations, not self-proving facts.
    evidence = safe_task("evidence_file", lambda: load_evidence(args.evidence))
    gates = evidence_gates(evidence) if isinstance(evidence, dict) else [evidence]
    report["phases"].append({"phase": 3, "name": "owner_evidence_and_policy_gates",
                             "checks": gates})

    # Phase 4: always stop before deployment. A separate, independently approved
    # production change process must establish backups, version, target and rollback.
    passed = all(item["status"] == "PASS" for phase in report["phases"]
                 for item in phase["checks"])
    report["phases"].append({"phase": 4, "name": "production_change",
                             "checks": [{"name": "release_authorization",
                                         "status": "REVIEW_REQUIRED" if passed else "BLOCKED",
                                         "detail": "No automatic deploy, migration, scan, CRM or outreach"}]})
    report["finished_at"] = now()
    report["overall"] = "REVIEW_REQUIRED" if passed else "BLOCKED"
    print(json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True))
    return 3 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
