import unittest
from unittest.mock import Mock, patch
import registry_readonly as reg


def batch_response(history, approved):
    response = Mock(status_code=200)
    response.json.return_value = {
        "spreadsheetId": reg.LEAD_HISTORY_ID,
        "valueRanges": [
            {"range": "LeadHistory!A1:H10000", "majorDimension": "ROWS", "values": history},
            {"range": "'Approved'!A1:I101", "majorDimension": "ROWS", "values": approved},
        ],
    }
    return response


class RegistryTests(unittest.TestCase):
    def test_read_only(self):
        session = Mock()
        response = Mock(status_code=200)
        response.json.return_value = {"values": [["a"], ["b"]]}
        session.get.return_value = response
        self.assertEqual(len(reg.read_values(session, reg.REGISTRY_ID, reg.REGISTRY_TAB)), 2)
        session.post.assert_not_called()
        session.delete.assert_not_called()

    def test_empty_private_history_fails_closed_before_discovery(self):
        with patch.object(reg, "load_suppressions", return_value=[{"status": "historical_v2_suppression"}]), \
             patch.object(reg, "read_history_approved",
                          return_value=([reg.LEAD_HISTORY_HEADERS.copy()], [["run_id", "company", "website", "email", "source_url", "cluster", "branche_meervoud", "greeting", "status"]])):
            with self.assertRaisesRegex(RuntimeError, "lead_history_empty_suppression"):
                reg.load_discovery_snapshot(session=Mock())

    def test_empty_draft_queue_is_valid_and_adds_no_suppressions(self):
        # The owner emptied the DraftQueue on 2026-12-22 (header only).
        # That is a legitimate state: discovery must proceed with zero
        # queue suppressions instead of blocking every run.
        history = [reg.LEAD_HISTORY_HEADERS,
                   ["123", "Company", "https://example.nl", "info@example.nl",
                    "https://example.nl", "verified_lead", "", "2026-12-17"]]
        approved = [["run_id", "company", "website", "email", "source_url",
                     "cluster", "branche_meervoud", "greeting", "status"]]
        with patch.object(reg, "load_suppressions", return_value=[{"status": "historical_v2_suppression"}]), \
             patch.object(reg, "read_history_approved", return_value=(history, approved)), \
             patch.object(reg, "read_values", return_value=[reg.DRAFT_QUEUE_HEADERS]):
            suppressions, values = reg.load_discovery_snapshot(session=Mock())
        self.assertEqual(values, history)
        # 1 baseline suppression + 1 LeadHistory row; nothing from the queue.
        self.assertEqual(len(suppressions), 2)
        self.assertFalse(any(s.get("status") == "draft_queued" for s in suppressions
                             if isinstance(s, dict)))

    def test_historical_suppression_required(self):
        with patch.object(reg, "read_values", return_value=[["dummy"]]),              patch.object(reg, "load_registry_values", return_value=[{"identity": {}}]),              patch.object(reg, "read_production_state",
                          return_value={"status": "missing"}):
            with self.assertRaisesRegex(RuntimeError, "historical_suppression_unavailable"):
                reg.load_suppressions(Mock())

    def test_history_approved_batch_matches_the_two_formatted_gets(self):
        history = [["header"], ["00123", "", "value"]]
        approved = [["header"], ["2026-12-15", "00042"]]
        session = Mock()
        session.get.return_value = batch_response(history, approved)
        self.assertEqual(reg.read_history_approved(session), (history, approved))
        session.get.assert_called_once_with(
            "https://sheets.googleapis.com/v4/spreadsheets/" + reg.LEAD_HISTORY_ID + "/values:batchGet",
            params={"ranges": ["LeadHistory!A:J", "Approved!A:J"],
                    "majorDimension": "ROWS", "valueRenderOption": "FORMATTED_VALUE"},
            timeout=20)
        self.assertEqual(len(session.method_calls), 1)

    def test_batch_accepts_clamped_or_wider_complete_ranges(self):
        for history_end in ("H", "I", "J"):
            for approved_end in ("I", "J"):
                with self.subTest(history=history_end, approved=approved_end):
                    session = Mock()
                    response = batch_response([["history"]], [["approved"]])
                    data = response.json.return_value
                    data["valueRanges"][0]["range"] = "LeadHistory!A1:" + history_end + "10000"
                    data["valueRanges"][1]["range"] = "'Approved'!A1:" + approved_end + "101"
                    session.get.return_value = response
                    self.assertEqual(reg.read_history_approved(session),
                                     ([["history"]], [["approved"]]))
                    session.get.assert_called_once()

    def test_batch_rejects_approved_range_missing_status_column(self):
        session = Mock()
        response = batch_response([["history"]], [["approved"]])
        response.json.return_value["valueRanges"][1]["range"] = "Approved!A1:H101"
        session.get.return_value = response
        with self.assertRaisesRegex(RuntimeError, "registry_read_failed"):
            reg.read_history_approved(session)
        session.get.assert_called_once()

    def test_batch_fails_closed_on_bad_response_without_fallback(self):
        from copy import deepcopy
        good = batch_response([["history"]], [["approved"]]).json.return_value
        for bad in (
            None, {},
            dict(good, spreadsheetId="wrong"),
            dict(good, valueRanges=[]),
            dict(good, valueRanges=good["valueRanges"][:1]),
            dict(good, valueRanges=list(reversed(good["valueRanges"]))),
            dict(good, valueRanges=[good["valueRanges"][0]] * 2),
            dict(good, valueRanges=[*good["valueRanges"], good["valueRanges"][0]]),
        ):
            with self.subTest(case=bad):
                session = Mock()
                session.get.return_value = Mock(status_code=200, **{"json.return_value": bad})
                with self.assertRaisesRegex(RuntimeError, "registry_read_failed"):
                    reg.read_history_approved(session)
                self.assertEqual(len(session.method_calls), 1)
        for changes in ({"range": "LeadHistory!A2:J10000"}, {"range": "LeadHistory!A1:G10000"},
                        {"range": "Other!A1:J10000"}, {"range": None},
                        {"majorDimension": "COLUMNS"}, {"values": None}, {"values": "invalid"}):
            bad = deepcopy(good)
            bad["valueRanges"][0].update(changes)
            session = Mock()
            session.get.return_value = Mock(status_code=200, **{"json.return_value": bad})
            with self.subTest(changes=changes), self.assertRaisesRegex(RuntimeError, "registry_read_failed"):
                reg.read_history_approved(session)
            self.assertEqual(len(session.method_calls), 1)
        for status in (401, 403, 429, 500):
            session = Mock()
            session.get.return_value = Mock(status_code=status)
            with self.subTest(status=status), self.assertRaisesRegex(RuntimeError, "registry_read_failed"):
                reg.read_history_approved(session)
            self.assertEqual(len(session.method_calls), 1)
        session = Mock()
        session.get.side_effect = TimeoutError("private detail")
        with self.assertRaisesRegex(RuntimeError, "^registry_read_failed$"):
            reg.read_history_approved(session)
        self.assertEqual(len(session.method_calls), 1)
