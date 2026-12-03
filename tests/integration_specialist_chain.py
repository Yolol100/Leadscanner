"""Exact pinned SEO/UX implementation integration with synthetic data only.

Invoked by existing CI after checkout of the two immutable specialist commits.
All Sheet operations, public HTTP and browser observations are isolated fixtures.
"""
from contextlib import ExitStack
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import unquote

import approved_handoff
import fast_website_evidence
import lead_batch_technical as seo
import lead_batch_design as ux
from lead_audit_handoff import specialist_schema_ready
from private_preparation_readback import coverage
from chatgpt_followup_receipt import build_receipt, summary_output_fields
from test_lead_audit_handoff import rows
from test_chatgpt_followup_receipt import event, environment

RUN = "1234567"


class FixtureSheets:
    def __init__(self, *, capacity=10000, tamper=False):
        self.rows = [list(seo.HEADERS)]
        self.capacity = capacity
        self.tamper = tamper
        self.reads = 0
        self.writes = 0

    @staticmethod
    def response(data):
        return SimpleNamespace(status_code=200, json=lambda: deepcopy(data))

    def get(self, url, **kwargs):
        self.reads += 1
        if "?fields=sheets(properties(" in url:
            return self.response({"sheets":[{"properties":{
                "title": "OpportunityAudits", "sheetId": 1,
                "gridProperties":{"rowCount": self.capacity, "columnCount":7}}}]})
        if unquote(url).endswith("/values/OpportunityAudits!A1:G10000"):
            return self.response({"values":self.rows})
        raise AssertionError("unexpected fixture read")

    def post(self, url, **kwargs):
        self.writes += 1
        assert url.endswith(":batchUpdate")
        for request in kwargs["json"]["requests"]:
            assert set(request) == {"appendCells"}
            for row in request["appendCells"]["rows"]:
                self.rows.append([c["userEnteredValue"]["stringValue"] for c in row["values"]])
        if self.tamper:
            self.rows[-1][6] = '{"tampered":true}'
        return self.response({})


def fixture_http(url, **kwargs):
    if ".invalid/" not in url:
        raise AssertionError("fixture URL required")
    if url.endswith("/robots.txt"):
        return SimpleNamespace(status=404, url=url, body="")
    return SimpleNamespace(status=200, url=url, truncated=False,
        headers={"Content-Type":"text/html"},
        body='<html><head><title>Fixture</title></head><body><h1>Fixture</h1></body></html>')


def fixture_browser(batch, *, partial=False):
    return [{"key": item["key"], "status": "NIET_VERIFIEERBAAR", "reason": "fixture"}
            if partial and idx == 0 else
            {"key": item["key"], "status": "BEVESTIGD",
             "inspected": "homepage_only_mobile_and_desktop",
             "viewports":{"mobile":{"observed":True},"desktop":{"observed":True}},
             "confirmed_render_issues":[], "potential_improvements_manual_review":[],
             "paid_ahrefs_units":0}
            for idx, item in enumerate(batch)]


class PinnedSpecialistChainTests(unittest.TestCase):
    def execute_fixture(self, goal, *, partial=False, tamper=False, attempt="1"):
        history, evidence = rows(goal, run_id=RUN)
        sheets = FixtureSheets(tamper=tamper)
        with ExitStack() as stack:
            temp = stack.enter_context(tempfile.TemporaryDirectory())
            event_path = Path(temp) / "event.json"
            event_path.write_text(json.dumps(event(goal)), encoding="utf-8")
            env = {"GITHUB_EVENT_PATH":str(event_path), "GITHUB_EVENT_NAME":"issue_comment",
                   "GITHUB_RUN_ID":RUN, "GITHUB_RUN_ATTEMPT":attempt,
                   "EXPECTED_LEAD_GOAL":str(goal)}
            stack.enter_context(patch.dict(os.environ, env, clear=True))
            stack.enter_context(patch.object(approved_handoff, "_read_history", return_value=history))
            stack.enter_context(patch.object(fast_website_evidence, "_read", return_value=evidence))
            stack.enter_context(patch("requests.sessions.Session.request", side_effect=AssertionError("network forbidden")))
            stack.enter_context(patch("socket.create_connection", side_effect=AssertionError("network forbidden")))
            self.assertTrue(specialist_schema_ready(sheets, "fixture", ready=True, goal=goal))
            if attempt != "1":
                before = sheets.reads
                with self.assertRaisesRegex(RuntimeError, "owner_gate_invalid"):
                    seo.run(session=sheets, fetch=fixture_http)
                with self.assertRaisesRegex(RuntimeError, "owner_gate_invalid"):
                    ux.run(session=sheets, robots_fetch=fixture_http,
                           browser_runner=fixture_browser)
                self.assertEqual(sheets.reads, before)
                self.assertEqual(sheets.writes, 0)
                return None
            if tamper:
                with self.assertRaisesRegex(RuntimeError, "private_audit_readback_failed"):
                    seo.run(session=sheets, fetch=fixture_http)
                self.assertEqual(sheets.writes, 1)
                return None
            s = seo.run(session=sheets, fetch=fixture_http)
            d = ux.run(session=sheets, robots_fetch=fixture_http,
                       browser_runner=lambda batch: fixture_browser(batch, partial=partial))
            self.assertEqual(s["added"], goal)
            self.assertEqual(d["added"], goal)
            self.assertEqual(s["audited"], goal)
            self.assertEqual(d["audited"], goal)
            self.assertEqual(sheets.writes, 2)
            self.assertEqual(len(sheets.rows), 1+2*goal)
            self.assertEqual(s["ahrefs_units"] + d["ahrefs_units"], 0)
            self.assertEqual(s["mail_writes"] + d["mail_writes"], 0)
            report = coverage(history, evidence, sheets.rows, RUN, goal)
            self.assertEqual(report["state"], "PARTIAL" if partial else "READY")
            self.assertEqual(report["review_workload"]["evidence_gap"], 1 if partial else 0)
            fields = summary_output_fields(report["review_workload"],
                {"state":"READY","hints":0,"suppressed":0,"ready":0},goal,report["state"])
            receipt = build_receipt(event(goal), environment(goal, GITHUB_RUN_ID=RUN,
                PRIVATE_READBACK_STATE=fields.pop("state"),
                **{"PRIVATE_"+k.upper():v for k,v in fields.items()}))
            self.assertEqual(receipt["verified_lead_batch"], "COMPLETE")
            self.assertEqual(receipt["handoff_state"], report["state"])
            self.assertFalse(receipt["production_acceptance"])
            self.assertFalse(receipt["automatic_chatgpt_wakeup"])
            self.assertEqual(receipt["google_profile"], "NOT_RUN")
            self.assertEqual(receipt["chatgpt_profile"], "NOT_RUN")
            self.assertNotIn(".invalid", json.dumps(receipt))
            return receipt

    def test_exact_pinned_chain_for_every_supported_goal(self):
        for goal in (100, 200, 300):
            with self.subTest(goal=goal):
                self.execute_fixture(goal)

    def test_missing_browser_evidence_is_partial_not_complete(self):
        self.execute_fixture(100, partial=True)

    def test_tampered_private_storage_blocks_specialist_chain(self):
        self.execute_fixture(100, tamper=True)

    def test_retry_rejected_before_specialist_reads_or_writes(self):
        self.execute_fixture(100, attempt="2")

    def test_capacity_is_reserved_for_both_specialists(self):
        sheets = FixtureSheets(capacity=200)
        self.assertFalse(specialist_schema_ready(sheets, "fixture", ready=True, goal=100))
        self.assertEqual(sheets.writes, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
