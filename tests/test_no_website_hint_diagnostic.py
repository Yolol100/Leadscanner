import unittest
from unittest.mock import Mock, patch

from no_website_hint_diagnostic import _http_code


class HintDiagnosticTests(unittest.TestCase):
    def test_http_errors_are_fixed_codes(self):
        for code in (400, 401, 403, 404, 409, 429, 500, 502, 503, 504):
            self.assertEqual(_http_code(Mock(status_code=code)), "HTTP_" + str(code))

    def test_preflight_is_read_only_and_does_not_claim_write_verification(self):
        from unittest.mock import Mock, patch
        import no_website_hint_diagnostic as diagnostic
        from no_website_priority import HEADERS, SOURCE, STATUS
        from lead_audit_handoff import HISTORY_COLUMNS, EVIDENCE_COLUMNS

        reader = Mock()
        metadata = Mock(status_code=200)
        metadata.json.return_value = {"sheets": [{"properties": {
            "title": "NoWebsiteHints", "sheetId": 9,
            "gridProperties": {"rowCount": 10000, "columnCount": 8}}}]}
        values = Mock(status_code=200)
        values.json.return_value = {"values": [
            list(HEADERS),
            ["123", "place-1", "Fixture painter", "Breda", "painter",
             SOURCE, STATUS, "2026-12-17T00:00:00+00:00"]]}
        reader.get.side_effect = [metadata, values]
        history = [list(HISTORY_COLUMNS)]
        evidence = [list(EVIDENCE_COLUMNS)]
        with patch("registry_readonly.authorized_session", return_value=reader), \
             patch("registry_readonly.load_discovery_snapshot", return_value=([], history)), \
             patch("private_candidate_handoff.authorized_writer", return_value=Mock()), \
             patch("fast_website_evidence._read", return_value=evidence), \
             patch("lead_audit_handoff.verify_private_batch", return_value=15):
            result = diagnostic.run()
        self.assertEqual(result["state"], "PREFLIGHT_READY")
        self.assertTrue(result["writer_credentials_constructed"])
        self.assertEqual(result["writer_diagnostic"], "NONE")
        self.assertFalse(result["live_write_verified"])
        self.assertEqual(result["lead_readback"], "PASS")
        self.assertEqual(result["tab_rows"], 1)
        reader.post.assert_not_called()
        reader.put.assert_not_called()

    def test_unexpected_http_code_is_generic(self):
        self.assertEqual(_http_code(Mock(status_code=418)), "HTTP_OTHER")


if __name__ == "__main__":
    unittest.main()
