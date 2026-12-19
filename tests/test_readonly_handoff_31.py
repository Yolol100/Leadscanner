import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import readonly_handoff_31 as handoff
from test_lead_audit_handoff import rows


def fixture():
    history, evidence = rows(31, handoff.RUN)
    approved = [list(handoff.APPROVED_COLUMNS)]
    approved += [h[:5] + ["cluster", "branche", "Aanhef", "verified_website_and_email"]
                 for h in history[1:]]
    return approved, history, evidence


class ReadOnlyHandoff31(unittest.TestCase):
    def test_success_and_only_one_read_request(self):
        snapshot = fixture()
        transport = Mock(spec=["get"])
        response = transport.get.return_value
        response.status_code = 200
        response.json.return_value = {
            "spreadsheetId": handoff.LEAD_HISTORY_ID,
            "valueRanges": [{"range": f"{tab}!A1:{end}40", "majorDimension": "ROWS",
                             "values": values}
                            for (tab, end), values in zip(handoff.RANGES, snapshot)],
        }
        with patch.object(handoff, "authorized_session", return_value=transport), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(handoff.main(), 0)
        self.assertEqual(len(transport.mock_calls), 2)
        transport.get.assert_called_once_with(handoff.URL, params={
            "ranges": ["Approved!A:I", "LeadHistory!A:H", "WebsiteEvidence!A:N"],
            "majorDimension": "ROWS", "valueRenderOption": "FORMATTED_VALUE",
        }, timeout=20, allow_redirects=False)
        result = json.loads(out.getvalue())
        self.assertEqual((result["approved"], result["history_matched"],
                          result["website_evidence_matched"]), (31, 31, 31))
        self.assertEqual((result["new_searches"], result["registry_writes"],
                          result["messages_sent"]), (0, 0, 0))
        self.assertNotIn(".invalid", out.getvalue())

    def test_wrong_size_duplicate_or_substitution_blocks(self):
        for case in ("missing", "extra", "duplicate", "substitution", "wrong_run"):
            with self.subTest(case=case):
                approved, history, evidence = fixture()
                if case == "missing":
                    approved.pop()
                elif case == "extra":
                    approved.append(approved[1][:])
                elif case == "duplicate":
                    approved[2] = approved[1][:]
                elif case == "substitution":
                    approved[1][1] = "different"
                else:
                    approved[1][0] = "42"
                with self.assertRaises(RuntimeError):
                    handoff.verify_snapshot(approved, history, evidence)

    def test_only_final_31_of_14_55_31_run_are_matched(self):
        history, evidence = rows(100, handoff.RUN)
        for batch, start, stop in ((10, 1, 15), (11, 15, 70), (12, 70, 101)):
            for row in history[start:stop]:
                row[7] = f"2026-11-22T{batch}:00:00+00:00"
        approved = [list(handoff.APPROVED_COLUMNS)] + [
            row[:5] + ["cluster", "branche", "Aanhef", "verified_website_and_email"]
            for row in history[70:]
        ]
        self.assertEqual(handoff.verify_snapshot(approved, history, evidence)["history_matched"], 31)
        for mode in ("older_batch", "split_timestamp", "newer_history"):
            with self.subTest(mode=mode):
                a = [r[:] for r in approved]
                h = [r[:] for r in history]
                if mode == "older_batch":
                    a[1][:5] = h[69][:5]
                elif mode == "split_timestamp":
                    h[2][7] = h[-1][7]
                else:
                    h.append(["42", *h[-1][1:]])
                with self.assertRaisesRegex(RuntimeError, "cohort_identity_mismatch"):
                    handoff.verify_snapshot(a, h, evidence)

    def test_missing_or_changed_evidence_blocks(self):
        for change in ("history", "website", "status"):
            with self.subTest(change=change):
                approved, history, evidence = fixture()
                if change == "history":
                    history.pop()
                elif change == "website":
                    evidence.pop()
                else:
                    evidence[1][12] = "unknown"
                with self.assertRaises(RuntimeError):
                    handoff.verify_snapshot(approved, history, evidence)

    def test_no_retry_or_leak_on_auth_or_transport_failure(self):
        for code in (302, 403):
            transport = Mock(spec=["get"])
            transport.get.return_value.status_code = code
            with patch.object(handoff, "authorized_session", return_value=transport), \
                    redirect_stdout(io.StringIO()) as out:
                self.assertEqual(handoff.main(), 1)
            transport.get.assert_called_once()
            self.assertEqual(json.loads(out.getvalue()), {"status": "FAIL", "reason": "read_failed"})
        with patch.object(handoff, "authorized_session", side_effect=ValueError("never print this")), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(handoff.main(), 1)
        self.assertNotIn("never print this", out.getvalue())

    def test_other_spreadsheet_blocks(self):
        transport = Mock(spec=["get"])
        transport.get.return_value.status_code = 200
        transport.get.return_value.json.return_value = {"spreadsheetId": "other"}
        with self.assertRaisesRegex(RuntimeError, "snapshot_invalid"):
            handoff.read_snapshot(transport)


if __name__ == "__main__":
    unittest.main()
