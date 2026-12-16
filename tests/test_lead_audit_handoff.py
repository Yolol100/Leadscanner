"""No-network, no-contact fixtures for anonymous lead-to-audit handoff."""
import unittest

from lead_audit_handoff import (HISTORY_COLUMNS, EVIDENCE_COLUMNS,
                                _digest, verify_private_batch)


def rows(n, run_id="1234567"):
    history = [list(HISTORY_COLUMNS)]
    evidence = [list(EVIDENCE_COLUMNS)]
    for number in range(n):
        company = "Test bedrijf " + str(number)
        website = "https://test-" + str(number) + ".invalid/"
        email = "info@test-" + str(number) + ".invalid"
        branch = "kappers"
        hist = [run_id, company, website, email, website + "contact",
                "verified_lead", "", "2026-11-22T12:00:00+00:00"]
        evid = ["Approved:" + _digest([company, website, email])[:24],
                "Approved", str(number + 2),
                _digest([company, website, email, branch]),
                company, website, email, branch, website + "contact", "{}", "{}",
                "2026-11-22T12:00:00+00:00", "verified_activity_only", ""]
        history.append(hist)
        evidence.append(evid)
    return history, evidence


class LeadAuditHandoffTests(unittest.TestCase):
    def test_exact_goals_100_200_300(self):
        for goal in (100, 200, 300):
            with self.subTest(goal=goal):
                h, e = rows(goal)
                self.assertEqual(verify_private_batch(h, e, "1234567", goal), goal)

    def test_partial_does_not_claim_goal(self):
        h, e = rows(65)
        self.assertEqual(verify_private_batch(h, e, "1234567", 100), 65)

    def test_historical_records_never_count_as_new(self):
        h, e = rows(2)
        h.append(["9999999", "Old", "https://old.invalid/", "info@old.invalid",
                  "https://old.invalid/", "verified_lead", "", "2026-11-22T12:00:00Z"])
        self.assertEqual(verify_private_batch(h, e, "1234567", 2), 2)

    def test_unverified_manual_and_missing_evidence_block(self):
        h, e = rows(1)
        e[1][12] = "needs_manual_check"
        with self.assertRaisesRegex(RuntimeError, "handoff_evidence_mismatch"):
            verify_private_batch(h, e, "1234567", 1)
        h, e = rows(1)
        with self.assertRaisesRegex(RuntimeError, "handoff_evidence_mismatch"):
            verify_private_batch(h, e[:1], "1234567", 1)

    def test_duplicate_or_tampered_source_blocks(self):
        h, e = rows(1)
        e.append(list(e[1]))
        with self.assertRaisesRegex(RuntimeError, "handoff_evidence_duplicate"):
            verify_private_batch(h, e, "1234567", 1)
        h, e = rows(1)
        e[1][7] = "andere-branche"
        with self.assertRaisesRegex(RuntimeError, "handoff_evidence_mismatch"):
            verify_private_batch(h, e, "1234567", 1)
        h, e = rows(1)
        h.append(list(h[1]))
        with self.assertRaisesRegex(RuntimeError, "handoff_duplicate_identity"):
            verify_private_batch(h, e, "1234567", 2)

    def test_wrong_goal_and_schema_block(self):
        h, e = rows(1)
        for run_id, goal in (("abc", 1), ("1234567", 0), ("1234567", 1001)):
            with self.assertRaises(ValueError):
                verify_private_batch(h, e, run_id, goal)
        with self.assertRaisesRegex(RuntimeError, "handoff_headers_invalid"):
            verify_private_batch([h[0][:-1]], e, "1234567", 1)
        with self.assertRaisesRegex(RuntimeError, "handoff_history_not_verified"):
            h[1][5] = "draft_queued"
            verify_private_batch(h, e, "1234567", 1)

    def test_alias_across_runs_blocks(self):
        h, e = rows(1)
        h.append(["9999999", "Other name", "https://www.test-0.invalid/",
                  "contact@test-0.invalid", "https://www.test-0.invalid/",
                  "verified_lead", "", "2026-11-21T12:00:00Z"])
        with self.assertRaisesRegex(RuntimeError, "handoff_duplicate_identity"):
            verify_private_batch(h, e, "1234567", 1)

    def test_source_url_conflict_blocks(self):
        h, e = rows(1)
        e[1][8] = "https://unrelated.invalid/contact"
        with self.assertRaisesRegex(RuntimeError, "handoff_evidence_mismatch"):
            verify_private_batch(h, e, "1234567", 1)

    def test_invalid_evidence_timestamp_and_json_block(self):
        for index, value in ((11, "unknown"), (9, "not-json")):
            h, e = rows(1)
            e[1][index] = value
            with self.assertRaisesRegex(RuntimeError, "handoff_evidence_format_invalid"):
                verify_private_batch(h, e, "1234567", 1)

    def test_500_exact(self):
        h, e = rows(500)
        self.assertEqual(verify_private_batch(h, e, "1234567", 500), 500)

class SpecialistSchemaTests(unittest.TestCase):
    def connection(self, rows, capacity=10000, status=200):
        from unittest.mock import Mock
        conn = Mock()
        metadata = {"sheets": [{"properties": {"title": "OpportunityAudits",
            "gridProperties": {"rowCount": capacity, "columnCount": 7}}}]}
        def get(url, **kwargs):
            payload = metadata if "?fields=" in url else {"values": rows}
            return Mock(status_code=status, **{"json.return_value": payload})
        conn.get.side_effect = get
        return conn

    def test_only_complete_allowed_goals_read_existing_schema(self):
        from lead_audit_handoff import AUDIT_COLUMNS, specialist_schema_ready
        conn = self.connection([list(AUDIT_COLUMNS)])
        for goal in (100, 200, 300):
            self.assertTrue(specialist_schema_ready(conn, "fixture", ready=True, goal=goal))
        self.assertEqual(conn.get.call_count, 6)
        for ready, goal in ((False, 100), (True, 90), (True, 500)):
            self.assertFalse(specialist_schema_ready(conn, "fixture", ready=ready, goal=goal))
        self.assertEqual(conn.get.call_count, 6)
        conn.post.assert_not_called()

    def test_missing_or_changed_audit_header_fails_closed(self):
        from lead_audit_handoff import specialist_schema_ready
        for status, values in ((404, []), (403, []), (200, []), (200, [["wrong"]])):
            conn = self.connection(values, status=status)
            self.assertFalse(specialist_schema_ready(conn, "fixture", ready=True, goal=100))
            conn.post.assert_not_called()
        conn.get.side_effect = RuntimeError("fixture")
        self.assertFalse(specialist_schema_ready(conn, "fixture", ready=True, goal=100))

    def test_capacity_reserves_two_reports_per_record(self):
        from lead_audit_handoff import AUDIT_COLUMNS, specialist_schema_ready
        rows = [list(AUDIT_COLUMNS)]
        for size, expected in ((200, False), (201, True), (10001, False)):
            conn = self.connection(rows, capacity=size)
            self.assertEqual(specialist_schema_ready(conn, "fixture", ready=True, goal=100), expected)
            conn.post.assert_not_called()

    def test_duplicate_or_malformed_existing_evidence_blocks(self):
        from lead_audit_handoff import AUDIT_COLUMNS, specialist_schema_ready
        row = ["1", "fixture", "hash", "seo-technical-v1", "date", "NOT_RUN", "{}"]
        for rows in ([list(AUDIT_COLUMNS), row, row], [list(AUDIT_COLUMNS), ["bad"]]):
            conn = self.connection(rows)
            self.assertFalse(specialist_schema_ready(conn, "fixture", ready=True, goal=100))
            conn.post.assert_not_called()


class FinalizationTests(unittest.TestCase):
    def test_hint_append_only_after_complete_exact_readback(self):
        from lead_audit_handoff import main
        from unittest.mock import Mock, patch
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory

        for count, goal, hint_error, incomplete_sources, expected in (
                (1, 2, False, 0, "skipped"), (2, 2, False, 0, "success"),
                (2, 2, False, 1, "partial"), (2, 2, True, 0, "failure")):
            with self.subTest(count=count, goal=goal, hint_error=hint_error,
                              incomplete_sources=incomplete_sources):
                history, evidence = rows(count)
                pool = Mock()
                pool.save_after_verified_readback.return_value = 1
                pool.incomplete_sources = incomplete_sources
                if hint_error:
                    pool.save_after_verified_readback.side_effect = RuntimeError("fixture")
                registry = [{"source": "LeadHistory", "first_seen_run": "1234567",
                             "status": "verified_lead"}]
                with TemporaryDirectory() as tmp:
                    output = Path(tmp) / "output"
                    with patch.dict(os.environ, {"GITHUB_RUN_ID": "1234567",
                                                  "GITHUB_OUTPUT": str(output)}), \
                         patch("lead_audit_handoff.owner_goal", return_value=("1234567", goal)), \
                         patch("registry_readonly.authorized_session", return_value=Mock()), \
                         patch("registry_readonly.load_discovery_snapshot",
                               return_value=(registry, history)) as snapshot, \
                         patch("fast_website_evidence._read", return_value=evidence):
                        self.assertEqual(main(pool), 0)
                        snapshot.assert_called_once_with(session=unittest.mock.ANY, current_run="1234567")
                    result = output.read_text()
                    self.assertIn("ready=" + ("true" if count == goal else "false"), result)
                    self.assertIn("no_website_result=" + expected, result)
                if count == goal:
                    pool.save_after_verified_readback.assert_called_once_with("1234567", registry)
                else:
                    pool.save_after_verified_readback.assert_not_called()

    def test_normal_eligible_goal_skips_audit_capacity_read(self):
        from lead_audit_handoff import main
        from unittest.mock import Mock, patch
        import os
        history, evidence = rows(100)
        pool = Mock()
        pool.save_after_verified_readback.return_value = 0
        registry = [{"source": "LeadHistory", "first_seen_run": "1234567", "status": "verified_lead"}]
        for requested in ("0", "1"):
            with patch.dict(os.environ, {"GITHUB_RUN_ID": "1234567", "GITHUB_OUTPUT": "",
                                          "LEAD_SPECIALISTS_REQUESTED": requested}), \
                 patch("lead_audit_handoff.owner_goal", return_value=("1234567", 100)), \
                 patch("registry_readonly.authorized_session", return_value=Mock()), \
                 patch("registry_readonly.load_discovery_snapshot", return_value=(registry, history)), \
                 patch("fast_website_evidence._read", return_value=evidence), \
                 patch("lead_audit_handoff.specialist_schema_ready", return_value=True) as capacity:
                self.assertEqual(main(pool), 0)
                if requested == "1":
                    capacity.assert_called_once()
                else:
                    capacity.assert_not_called()

    def test_tampered_evidence_never_appends_hint(self):
        from lead_audit_handoff import main
        from unittest.mock import Mock, patch
        import os
        history, evidence = rows(1)
        evidence[1][3] = "wrong"
        pool = Mock()
        with patch.dict(os.environ, {"GITHUB_RUN_ID": "1234567", "GITHUB_OUTPUT": ""}), \
             patch("lead_audit_handoff.owner_goal", return_value=("1234567", 1)), \
             patch("registry_readonly.authorized_session", return_value=Mock()), \
             patch("registry_readonly.load_discovery_snapshot", return_value=([], history)), \
             patch("fast_website_evidence._read", return_value=evidence):
            self.assertEqual(main(pool), 1)
        pool.save_after_verified_readback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
