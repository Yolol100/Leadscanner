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

if __name__ == "__main__":
    unittest.main()
