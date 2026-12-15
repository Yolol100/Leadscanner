"""Offline integration of the released historical specialist workflows."""
from contextlib import ExitStack, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from dedupe_preflight import candidate_identity
from integration_specialist_chain import FixtureSheets, fixture_http, fixture_browser
from test_lead_audit_handoff import rows
from test_leads_chat_command import versioned_event
from lead_existing_audit import SEO, UX, observe_seo, observation_row, run_existing
from lead_existing_ux import observe_ux
from lead_batch_technical import inspect_site
from lead_batch_design import robots_gate, merge_reports

RUN, GOAL = "1234567", 100


class HistoricalSpecialistIntegration(unittest.TestCase):
    def test_missing_only_cross_specialist_storage_and_readback(self):
        history, evidence = rows(GOAL, run_id=RUN)
        suppressions = [dict(source="LeadHistory", row_number=i, first_seen_run=RUN,
                             status="verified_lead", identity=candidate_identity(dict(
                                company=r[1], website=r[2], email=r[3], official_url=r[4])))
                        for i, r in enumerate(history[1:], 2)]
        sheets = FixtureSheets()
        stamp = datetime.now(timezone.utc).isoformat()
        for proof in evidence[2:]:
            for checker in (SEO, UX):
                sheets.rows.append([RUN, proof[0], proof[3], checker, stamp,
                                    "NOT_RUN", '{"reason":"fixture"}'])
        prior = [row[:] for row in sheets.rows]
        probe = Mock(side_effect=lambda url: inspect_site(url, fetch=fixture_http))
        robots = Mock(side_effect=lambda url: robots_gate(url, fetch=fixture_http))
        browser = Mock(side_effect=fixture_browser)
        seo_callback = lambda recs, run: observe_seo(recs, run, probe)
        ux_callback = lambda recs, run: observe_ux(recs, run, robots, browser, merge_reports, observation_row)
        with ExitStack() as stack:
            temp = stack.enter_context(tempfile.TemporaryDirectory())
            event_path = Path(temp) / "event.json"
            event_path.write_text(json.dumps(versioned_event("AUDIT_EXISTING_1234567_100")), encoding="utf-8")
            stack.enter_context(patch.dict(os.environ, {
                "GITHUB_EVENT_PATH":str(event_path), "GITHUB_EVENT_NAME":"issue_comment",
                "GITHUB_RUN_ID":"9876543", "GITHUB_RUN_ATTEMPT":"1",
                "EXPECTED_SOURCE_RUN":RUN, "EXPECTED_LEAD_GOAL":str(GOAL)}, clear=True))
            stack.enter_context(patch("registry_readonly.authorized_session", return_value=sheets))
            stack.enter_context(patch("registry_readonly.load_discovery_snapshot",
                                      return_value=(suppressions,history)))
            stack.enter_context(patch("fast_website_evidence._read", return_value=evidence))
            stack.enter_context(patch("private_candidate_handoff.authorized_writer", return_value=sheets))
            stack.enter_context(patch("lead_existing_audit.time.sleep"))
            stack.enter_context(patch("requests.sessions.Session.request", side_effect=AssertionError("network forbidden")))
            stack.enter_context(patch("socket.create_connection", side_effect=AssertionError("network forbidden")))
            buf = StringIO()
            with redirect_stdout(buf):
                run_existing(SEO, seo_callback)
                run_existing(UX, ux_callback)
                # New explicitly authorized request on the completed source is a no-op.
                event_path.write_text(json.dumps(versioned_event("AUDIT_EXISTING_1234567_100",
                                                                  request_id="r-"+"b"*32)), encoding="utf-8")
                run_existing(SEO, seo_callback)
                run_existing(UX, ux_callback)
        self.assertEqual(sheets.rows[:-2], prior)
        self.assertEqual(sheets.writes, 2)
        self.assertEqual([r[3] for r in sheets.rows[-2:]], [SEO, UX])
        self.assertEqual([r[5] for r in sheets.rows[-2:]], ["BEVESTIGD", "BEVESTIGD"])
        probe.assert_called_once()
        robots.assert_called_once()
        browser.assert_called_once()
        reports = [json.loads(line.split("=",1)[1]) for line in buf.getvalue().splitlines()
                   if line.startswith("EXISTING_BATCH_AUDIT=")]
        self.assertEqual([r["added"] for r in reports],[1,1,0,0])
        self.assertTrue(all(r["discovery_calls"] == 0 and r["paid_calls"] == 0 for r in reports))
        self.assertNotIn(".invalid", buf.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
