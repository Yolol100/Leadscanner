"""Read-only, no-network tests for exact campaign lead counts."""
import unittest
from unittest.mock import patch

import lead_campaign_counter as campaign
from test_verified_fill_100 import hint, approved
from verified_fill import fill_verified


SINCE = "2026-11-11T12:42:00+00:00"


def history(run, name, domain, email, stamp, status="verified_lead"):
    return [run, name, "https://" + domain + "/", email,
            "https://" + domain + "/", status, "", stamp]


def evidence(name, domain, email, status):
    row = dict.fromkeys(campaign.COLUMNS, "")
    row.update({
        "record_key": "Approved:" + campaign._digest(
            [name, "https://" + domain + "/", email])[:24],
        "source_tab": "Approved",
        "source_row": "2",
        "company": name,
        "website": "https://" + domain + "/",
        "email": email,
        "status": status,
    })
    return [row[key] for key in campaign.COLUMNS]


class CampaignCounterTests(unittest.TestCase):
    def test_capacity_reserves_existing_rows_before_search(self):
        from unittest.mock import Mock
        conn = Mock()
        conn.get.return_value.status_code = 200
        conn.get.return_value.json.return_value = {"sheets": [
            {"properties": {"title": name, "gridProperties": {
                "rowCount": rows, "columnCount": cols}}}
            for name, rows, cols in (("LeadHistory", 10000, 8),
                                     ("WebsiteEvidence", 2200,
                                      len(campaign.COLUMNS)),
                                     ("Approved", 101, 9))]}
        h, e = [None] * 1948, [None] * 971
        campaign.require_capacity(conn, "fixture", h, e, 1000)
        campaign.require_capacity(conn, "fixture", h, e, 1229)
        with self.assertRaisesRegex(RuntimeError, "capacity_insufficient"):
            campaign.require_capacity(conn, "fixture", h, e, 1230)
        # Existing grid with 2000 evidence records and one header can reserve five.
        campaign.require_capacity(conn, "fixture", h, [None] * 2001, 5)
        # Full 2199-record grid has no capacity for a further record.
        with self.assertRaisesRegex(RuntimeError, "capacity_insufficient"):
            campaign.require_capacity(conn, "fixture", h, [None] * 2200, 1)
        with self.assertRaisesRegex(RuntimeError, "capacity_insufficient"):
            campaign.require_capacity(conn, "fixture", [None]*9999, e, 2)
        conn.post.assert_not_called()

    def test_no_capacity_probe_for_completed_goal(self):
        from unittest.mock import Mock
        conn = Mock()
        campaign.require_capacity(conn, "fixture", [], [], 0)
        conn.get.assert_not_called()
        conn.post.assert_not_called()

    def test_progress_reuses_snapshots_for_capacity_check(self):
        from unittest.mock import Mock
        conn = Mock()
        h, e = [["header"] * 8], [list(campaign.COLUMNS)]
        with patch.object(campaign, "_read_history", return_value=h) as history_read, \
             patch.object(campaign, "_read", return_value=e) as evidence_read, \
             patch.object(campaign, "require_capacity") as gate:
            self.assertEqual(campaign.remaining(SINCE, goal=100, session=conn, check_capacity=True), 100)
            history_read.assert_called_once()
            evidence_read.assert_called_once()
            gate.assert_called_once_with(conn, "https://sheets.googleapis.com/v4/spreadsheets/" + campaign.SHEET_ID,
                                         h, e, 100)

    def test_only_since_cutoff_with_first_party_confirmed_counts(self):
        old = history("300", "Oud", "oud.nl", "info@oud.nl",
                      "2026-11-11T12:41:59+00:00")
        approved_one = history("400", "A", "a.nl", "info@a.nl",
                               "2026-11-11T13:00:00+00:00")
        approved_two = history("401", "B", "b.nl", "info@b.nl",
                               "2026-11-11T13:05:00+00:00")
        manual = history("402", "C", "c.nl", "info@c.nl",
                         "2026-11-11T13:06:00+00:00")
        absent = history("403", "D", "d.nl", "info@d.nl",
                         "2026-11-11T13:07:00+00:00")
        rows = [["header"] * 8, old, approved_one, approved_two, manual, absent]
        facts = [list(campaign.COLUMNS),
                 evidence("Oud", "oud.nl", "info@oud.nl", "verified_with_detail"),
                 evidence("A", "a.nl", "info@a.nl", "verified_with_detail"),
                 evidence("B", "b.nl", "info@b.nl", "verified_activity_only"),
                 evidence("C", "c.nl", "info@c.nl", "needs_manual_check")]
        connection = object()
        with patch.object(campaign, "_read_history", return_value=rows), \
             patch.object(campaign, "_read", return_value=facts) as reader:
            self.assertEqual(campaign.verified_count(SINCE, session=connection), 2)
            self.assertEqual(campaign.remaining(SINCE, goal=3, session=connection), 1)
            self.assertEqual(campaign.remaining(SINCE, goal=2, session=connection), 0)
        reader.assert_called_with(connection, campaign.EVIDENCE_RANGE)

    def test_owner_count_excludes_other_run_even_after_cutoff(self):
        rows = [["header"] * 8,
                history("400", "A", "a.nl", "info@a.nl", "2026-11-11T13:00:00+00:00"),
                history("401", "B", "b.nl", "info@b.nl", "2026-11-11T13:05:00+00:00")]
        facts = [list(campaign.COLUMNS),
                 evidence("A", "a.nl", "info@a.nl", "verified_with_detail"),
                 evidence("B", "b.nl", "info@b.nl", "verified_activity_only")]
        with patch.object(campaign, "_read_history", return_value=rows), \
             patch.object(campaign, "_read", return_value=facts):
            self.assertEqual(campaign.verified_count(SINCE, session=object(), run_id="401"), 1)
            self.assertEqual(campaign.remaining(SINCE, session=object(), run_id="401", goal=2), 1)
            self.assertEqual(campaign.verified_count(SINCE, session=object()), 2)

    def test_identity_mismatch_and_duplicate_evidence_fail_closed(self):
        row = history("400", "A", "a.nl", "info@a.nl", "2026-11-11T13:00:00+00:00")
        facts = evidence("A", "a.nl", "info@a.nl", "verified_with_detail")
        changed = facts.copy()
        changed[campaign.COLUMNS.index("email")] = "info@other.nl"
        with patch.object(campaign, "_read_history",
                          return_value=[["header"] * 8, row]), \
             patch.object(campaign, "_read",
                          return_value=[list(campaign.COLUMNS), changed]):
            with self.assertRaisesRegex(RuntimeError, "campaign_identity_mismatch"):
                campaign.verified_count(SINCE, session=object())
        with patch.object(campaign, "_read_history",
                          return_value=[["header"] * 8, row]), \
             patch.object(campaign, "_read",
                          return_value=[list(campaign.COLUMNS), facts, facts]):
            with self.assertRaisesRegex(RuntimeError, "campaign_evidence_duplicate_key"):
                campaign.verified_count(SINCE, session=object())

    def test_invalid_cutoff_and_goal_block(self):
        with self.assertRaisesRegex(RuntimeError, "campaign_date_invalid"):
            campaign.verified_count("not-a-timestamp", session=object())
        with self.assertRaisesRegex(ValueError, "campaign_goal_invalid"):
            campaign.remaining(SINCE, goal=0, session=object())

    def test_exact_goal_auto_refills_across_regions_with_private_readback(self):
        import os
        import verified_fill as vf
        visited = []
        def simulate_batch(*, hint_pool, remaining_count):
            self.assertIsNone(hint_pool)
            self.assertIn(remaining_count, (450, 250, 100))
            visited.append(os.environ["REGION"])
            return 2
        with patch.dict(os.environ, {"LEAD_AUTO_TARGET": "1",
                                    "LEAD_CAMPAIGN_GOAL": "450",
                                    "LEAD_CAMPAIGN_SINCE_UTC": SINCE}), \
             patch.object(vf, "_single", side_effect=simulate_batch), \
             patch("lead_campaign_counter.remaining", side_effect=[450, 250, 100, 0]):
            self.assertEqual(vf.main(), 0)
        self.assertEqual(visited, list(vf.AUTO_REGIONS))

    def test_partial_goal_is_successful_processing_not_fake_completion(self):
        import io
        import os
        import contextlib
        import verified_fill as vf
        output = io.StringIO()
        with patch.dict(os.environ, {"LEAD_AUTO_TARGET": "1",
                                    "LEAD_CAMPAIGN_GOAL": "450",
                                    "LEAD_CAMPAIGN_SINCE_UTC": SINCE}), \
             patch.object(vf, "_single", return_value=2) as checker, \
             patch("lead_campaign_counter.remaining", return_value=450), \
             contextlib.redirect_stdout(output):
            self.assertEqual(vf.main(), 0)
        self.assertEqual(checker.call_count, 3)
        self.assertIn('"status": "partial"', output.getvalue())
        self.assertIn('"remaining": 450', output.getvalue())

    def test_bounded_verified_batch_accepts_small_last_target(self):
        result = fill_verified("Rotterdam", ["vakbedrijven"], 30, target=2,
            discoverer=lambda **kwargs: {"candidates": [hint(i) for i in range(5)]},
            verifier=approved, load_registry=lambda: [])
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["approved"]), 2)
        self.assertEqual(result["target"], 2)


if __name__ == "__main__":
    unittest.main()
