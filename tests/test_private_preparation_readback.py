"""Synthetic coverage tests; no live network, credentials or prospect records."""
import json
import unittest

from test_lead_audit_handoff import rows
from private_preparation_readback import AUDIT_COLUMNS, CHECKERS, coverage


def sample(n, *, include_design=False):
    history, evidence = rows(n)
    audits = [list(AUDIT_COLUMNS)]
    for proof in evidence[1:]:
        for checker in CHECKERS if include_design else CHECKERS[:1]:
            audits.append(["1234567", proof[0], proof[3], checker,
                           "2026-11-22T12:01:00+00:00", "BEVESTIGD",
                           '{"fixture":true}'])
    return history, evidence, audits


class PreparationReadbackTests(unittest.TestCase):
    def test_large_run_no_duplicate_crawl(self):
        h, e, a = sample(500)
        report = coverage(h, e, a, "1234567", 500)
        self.assertEqual(report["state"], "READY")
        self.assertEqual(report["audit_coverage"][CHECKERS[0]]["confirmed"], 500)
        self.assertFalse(report["audit_coverage"][CHECKERS[1]]["applicable"])
        self.assertEqual(report["website_requests"], 0)
        self.assertEqual(report["sheet_writes"], 0)
        self.assertFalse(report["production_acceptance"])
        self.assertNotIn(".invalid", json.dumps(report))
        self.assertEqual(report["google_profile"], "NOT_RUN")
        self.assertEqual(report["chatgpt_profile"], "NOT_RUN")

    def test_missing_or_uncertain_is_partial(self):
        h, e, a = sample(100, include_design=True)
        a[1][5] = "NIET_VERIFIEERBAAR"
        a.pop()
        report = coverage(h, e, a, "1234567", 100)
        self.assertEqual(report["state"], "PARTIAL")
        self.assertEqual(report["audit_coverage"][CHECKERS[0]]["uncertain"], 1)
        self.assertEqual(report["audit_coverage"][CHECKERS[1]]["missing"], 1)

    def test_both_specialists_complete(self):
        h, e, a = sample(100, include_design=True)
        self.assertEqual(coverage(h, e, a, "1234567", 100)["state"], "READY")

    def test_exact_batch_required(self):
        h, e, a = sample(1)
        with self.assertRaisesRegex(RuntimeError, "readback_batch_incomplete"):
            coverage(h, e, a, "1234567", 2)

    def test_wrong_hash_duplicate_unknown_identity_and_stale_date_block(self):
        for column, value in ((2, "wrong"), (1, "Approved:unknown"),
                              (4, "2026-11-21T12:00:00Z"), (5, "invented"),
                              (6, "{}"), (6, "[]")):
            h, e, a = sample(1)
            a[1][column] = value
            with self.subTest(column=column, value=value), self.assertRaises((ValueError, RuntimeError)):
                coverage(h, e, a, "1234567", 1)
        h, e, a = sample(1)
        a.append(list(a[1]))
        with self.assertRaisesRegex(RuntimeError, "readback_audit_binding_invalid"):
            coverage(h, e, a, "1234567", 1)

    def test_other_run_not_counted(self):
        h, e, a = sample(1)
        a[1][0] = "999"
        result = coverage(h, e, a, "1234567", 1)
        self.assertEqual(result["state"], "PARTIAL")
        self.assertEqual(result["audit_coverage"][CHECKERS[0]]["missing"], 1)
