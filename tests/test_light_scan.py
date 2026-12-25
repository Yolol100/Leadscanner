import unittest
from unittest.mock import Mock, patch
import registry_readonly as reg
from dedupe_preflight import match_candidate


def response(sheet, ranges, values):
    obj = Mock(status_code=200)
    obj.json.return_value = {"spreadsheetId": sheet, "valueRanges": [
        {"range": name, "majorDimension": "ROWS", "values": rows}
        for name, rows in zip(ranges, values)]}
    return obj


class LightScanTests(unittest.TestCase):
    def test_light_columns_only_and_intra_run_compatible_identity(self):
        session = Mock()
        session.get.side_effect = [
            response(reg.LEAD_HISTORY_ID,
                     ["LeadHistory!B1:D2", "LeadHistory!F1:F2"],
                     [[["company", "website", "email"],
                       ["One", "https://www.example.nl/", "INFO@EXAMPLE.NL"]],
                      [["status"], ["verified_lead"]]]),
            response(reg.DRAFT_QUEUE_ID, ["DraftQueue!C1:E2"],
                     [[["company", "email", "source_url"],
                       ["Two", "info@two.nl", "https://shop.two.nl"]]])]
        with patch.object(reg, "load_suppressions", return_value=[]):
            rows = reg.load_light_scan_suppressions(session)
        self.assertEqual(len(rows), 2)
        self.assertIsNotNone(match_candidate({"website": "http://example.nl"}, rows))
        self.assertIsNotNone(match_candidate({"email": "INFO@TWO.NL"}, rows))
        self.assertIsNone(match_candidate({"website": "other.nl"}, rows))
        self.assertEqual(session.get.call_count, 2)
        for call in session.get.call_args_list:
            self.assertNotIn("Approved", str(call))

    def test_closed_unreachable_remains_suppressed_not_verified(self):
        session = Mock()
        session.get.side_effect = [
            response(reg.LEAD_HISTORY_ID,
                     ["LeadHistory!B1:D3", "LeadHistory!F1:F3"],
                     [[["company", "website", "email"],
                       ["One", "https://one.nl", "info@one.nl"],
                       ["Closed", "https://closed.nl", "info@closed.nl"]],
                      [["status"], ["verified_lead"], ["closed_unreachable"]]]),
            response(reg.DRAFT_QUEUE_ID, ["DraftQueue!C1:E1"],
                     [[["company", "email", "source_url"]]])]
        with patch.object(reg, "load_suppressions", return_value=[]) as baseline:
            rows = reg.load_light_scan_suppressions(session)
        baseline.assert_called_once_with(session=session)
        self.assertEqual([row["status"] for row in rows],
                         ["verified_lead", "closed_unreachable"])
        for candidate in ({"website": "https://shop.closed.nl"},
                          {"email": "INFO@CLOSED.NL"}):
            self.assertEqual(match_candidate(candidate, rows)["registry_status"],
                             "closed_unreachable")
        self.assertIsNone(match_candidate({"company": "Closed"}, rows))
        self.assertIsNone(match_candidate({"website": "new.nl"}, rows))
        self.assertEqual(session.get.call_count, 2)
        session.post.assert_not_called()
        session.put.assert_not_called()

    def test_unknown_status_and_missing_closed_identity_still_block(self):
        for fields, status in ((["One", "https://one.nl", "info@one.nl"], "unknown"),
                               (["One", "https://one.nl", ""], "closed_unreachable")):
            with self.subTest(status=status):
                session = Mock()
                session.get.return_value = response(
                    reg.LEAD_HISTORY_ID,
                    ["LeadHistory!B1:D2", "LeadHistory!F1:F2"],
                    [[["company", "website", "email"], fields], [["status"], [status]]])
                with patch.object(reg, "load_suppressions", return_value=[]):
                    with self.assertRaisesRegex(RuntimeError, "lead_history_light_incomplete"):
                        reg.load_light_scan_suppressions(session)
                session.get.assert_called_once()
                session.post.assert_not_called()

    def test_missing_status_blocks_without_fallback(self):
        session = Mock()
        session.get.return_value = response(
            reg.LEAD_HISTORY_ID, ["LeadHistory!B1:D2", "LeadHistory!F1:F1"],
            [[["company", "website", "email"],
              ["One", "https://one.nl", "info@one.nl"]], [["status"]]])
        with patch.object(reg, "load_suppressions", return_value=[]), \
             patch.object(reg, "load_discovery_snapshot", side_effect=AssertionError("fallback")):
            with self.assertRaisesRegex(RuntimeError, "lead_history_light_incomplete"):
                reg.load_light_scan_suppressions(session)
        session.get.assert_called_once()

    def test_wrong_sheet_blocks(self):
        session = Mock()
        session.get.return_value = response("wrong", [], [])
        with patch.object(reg, "load_suppressions", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "registry_read_failed"):
                reg.load_light_scan_suppressions(session)
