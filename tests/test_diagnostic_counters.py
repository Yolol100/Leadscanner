"""No-network tests for the plaats-migration recheck and reason counters.

Two diagnostic changes are covered:

- fast_website_evidence.run(): while the WebsiteEvidence header is still
  the legacy 14-column shape, every cached row predates the plaats
  fields and carries an empty plaats, so all candidates are rechecked
  once (no reuse) and _persist writes the new 16-column header. With the
  new header the normal fresh-cache reuse applies again. run() also
  reports "plaats_found": rows among checked+reused whose plaats is a
  non-empty string.
- draft_preview: run() aggregates the manual-check records' "redenen"
  into "reason_counts", and run_for_owner() prints them as one extra
  DRAFT_PREVIEW_REASONS= line of code:count pairs (codes only).
"""
import contextlib
import io
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from urllib.parse import unquote

import fast_website_evidence as q
import draft_preview
import registry_readonly
from approved_handoff import COLS as APPROVED_COLS


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def approved_values(*rows):
    return [list(q.APPROVED_COLUMNS)] + [list(row) for row in rows]


def approved_row(company, email, branch="hoveniers"):
    return ["1", company, "https://voorbeeld.nl/", email,
            "https://voorbeeld.nl/contact", "1", branch, "Goedendag,",
            "verified_website_and_email"]


def candidate_key(company, email):
    return "Approved:" + q._digest([company, "https://voorbeeld.nl/",
                                    email])[:24]


def candidate_sha(company, email, branch="hoveniers"):
    return q._digest([company, "https://voorbeeld.nl/", email, branch])


def legacy_row(company, email):
    """A fresh verified cache row in the legacy 14-column shape."""
    return [candidate_key(company, email), "Approved", "2",
            candidate_sha(company, email), company,
            "https://voorbeeld.nl/", email, "hoveniers",
            "https://voorbeeld.nl/contact", "[]", "[]", now_iso(),
            "verified_with_detail", "confirmed"]


def new_row(company, email, plaats="Rotterdam"):
    row = legacy_row(company, email)
    return row + [plaats, "1234 AB Rotterdam | https://voorbeeld.nl"
                  if plaats else ""]


class _Response:
    def __init__(self, payload=None, status=200):
        self.status_code = status
        self._payload = payload if payload is not None else {}

    def json(self):
        return self._payload


class SheetConn:
    """In-memory conn stub: Approved source + WebsiteEvidence tab."""

    TAB_ID = 7

    def __init__(self, approved, evidence):
        self.approved_values = approved
        self.evidence_values = evidence
        self.posts = []

    def get(self, url, timeout=None):
        if "/values/" in url:
            range_a1 = unquote(url.split("/values/", 1)[1])
            if range_a1.startswith("Approved!"):
                return _Response({"values": self.approved_values})
            if range_a1 == q.TAB + "!A1:P1":
                return _Response({"values": self.evidence_values[:1]})
            return _Response({"values": self.evidence_values})
        if "gridProperties" in url:
            return _Response({"sheets": [{"properties": {
                "sheetId": self.TAB_ID,
                "gridProperties": {"columnCount": len(q.COLUMNS)}}}]})
        if "sheetId,title" in url:
            return _Response({"sheets": [{"properties": {
                "sheetId": self.TAB_ID, "title": q.TAB}}]})
        raise AssertionError("unexpected GET " + url)

    def post(self, url, timeout=None, json=None):
        self.posts.append(json)
        for request in json["requests"]:
            if "updateCells" in request:
                self.evidence_values = [[
                    cell.get("userEnteredValue", {}).get("stringValue", "")
                    for cell in row["values"]]
                    for row in request["updateCells"]["rows"]]
        return _Response({})


def checking_worker(calls, plaats="Rotterdam"):
    def worker(row):
        calls.append(row["record_key"])
        return {**row,
                "email_source_url": "https://voorbeeld.nl/contact",
                "facts_json": "[]", "feature_mentions_json": "[]",
                "checked_at": now_iso(), "status": "verified_with_detail",
                "reason": "confirmed", "plaats": plaats,
                "plaats_bron": "1234 AB Rotterdam | https://voorbeeld.nl",
                "_check_duration_ms": 5}
    return worker


class MigrationRecheckTests(unittest.TestCase):
    def test_legacy_header_forces_recheck_exactly_once(self):
        company, email = "Hovenier Amstel", "info@voorbeeld.nl"
        conn = SheetConn(
            approved_values(approved_row(company, email)),
            [list(q.LEGACY_COLUMNS), legacy_row(company, email)])
        calls = []
        result = q.run("Approved", 1, conn=conn,
                       worker=checking_worker(calls))
        # The fresh verified cached row must NOT be reused: its plaats
        # predates the plaats fields and is empty.
        self.assertEqual(calls, [candidate_key(company, email)])
        self.assertEqual(result["reused_recent"], 0)
        self.assertEqual(result["website_checks"], 1)
        self.assertEqual(result["plaats_found"], 1)
        # _persist wrote the new 16-column header...
        self.assertEqual(conn.evidence_values[0], list(q.COLUMNS))
        # ...so a second run reuses the refreshed row: migration is once.
        calls.clear()
        again = q.run("Approved", 1, conn=conn,
                      worker=checking_worker(calls))
        self.assertEqual(calls, [])
        self.assertEqual(again["reused_recent"], 1)
        self.assertEqual(again["plaats_found"], 1)

    def test_new_header_reuses_and_counts_plaats_across_reused(self):
        one = ("Hovenier Amstel", "info@voorbeeld.nl")
        two = ("Schilders Amstel", "info@schilders.nl")
        conn = SheetConn(
            approved_values(approved_row(*one), approved_row(*two)),
            [list(q.COLUMNS), new_row(*one),
             new_row(two[0], two[1], plaats="")])
        calls = []
        result = q.run("Approved", 1, conn=conn,
                       worker=checking_worker(calls))
        self.assertEqual(calls, [])
        self.assertEqual(result["reused_recent"], 2)
        self.assertEqual(result["website_checks"], 0)
        # Only the first reused row carries a proven plaats.
        self.assertEqual(result["plaats_found"], 1)

    def test_cache_header_legacy_shapes(self):
        with patch.object(q, "_read", return_value=[]):
            self.assertFalse(q._cache_header_legacy(Mock()))
        with patch.object(q, "_read",
                          return_value=[list(q.LEGACY_COLUMNS)]):
            self.assertTrue(q._cache_header_legacy(Mock()))
        with patch.object(q, "_read", return_value=[list(q.COLUMNS)]):
            self.assertFalse(q._cache_header_legacy(Mock()))
        # An unexpected header is not masked here: False, and _cache
        # keeps raising on it exactly as before.
        with patch.object(q, "_read", return_value=[["corrupt"]]):
            self.assertFalse(q._cache_header_legacy(Mock()))
        with patch.object(q, "_read", return_value=[["corrupt"]]):
            with self.assertRaisesRegex(RuntimeError,
                                        "evidence_cache_header_invalid"):
                q._cache(Mock())


    def test_run_sums_observatie_diagnostics_for_checked_records(self):
        one = ("Hovenier Amstel", "info@voorbeeld.nl")
        two = ("Hovenier Maas", "info@maas.nl")
        conn = SheetConn(
            approved_values(approved_row(*one), approved_row(*two)),
            [list(q.COLUMNS)])

        def worker(index):
            values = [
                {"kandidaten_gezien": 4, "te_kort": 1, "te_lang": 0,
                 "contactgegeven": 2, "geen_term": 1},
                {"kandidaten_gezien": 3, "te_kort": 0, "te_lang": 1,
                 "contactgegeven": 0, "geen_term": 2},
            ]
            def run(row):
                return {**row, "email_source_url": "https://voorbeeld.nl/contact",
                        "facts_json": "[]", "feature_mentions_json": "[]",
                        "checked_at": now_iso(), "status": "verified_with_detail",
                        "reason": "confirmed", "plaats": "", "plaats_bron": "",
                        "_observatie_diag": values[index],
                        "_check_duration_ms": 5}
            return run

        calls = []
        def checked_worker(row):
            index = len(calls)
            calls.append(row["record_key"])
            return worker(index)(row)

        result = q.run("Approved", 1, conn=conn, worker=checked_worker)
        self.assertEqual(result["website_checks"], 2)
        self.assertEqual(result["observatie_diag"], {
            "kandidaten_gezien": 7, "te_kort": 1, "te_lang": 1,
            "contactgegeven": 2, "geen_term": 3})


class ReasonCounterTests(unittest.TestCase):
    MANUAL = [
        {"company": "A BV", "redenen": ["plaats_niet_bewezen_in_registers",
                                        "geen_feit_in_facts_json"]},
        {"company": "B BV", "redenen": ["plaats_niet_bewezen_in_registers"]},
    ]

    def test_run_aggregates_reason_counts(self):
        approved = [list(APPROVED_COLS),
                    ["1", "A BV", "https://a.nl", "info@a.nl",
                     "https://a.nl", "1", "hoveniers", "Goedendag,",
                     "verified_website_and_email"]]
        with patch.object(registry_readonly, "read_history_approved",
                          return_value=(None, approved)), \
             patch.object(q, "_read", return_value=[list(q.COLUMNS)]), \
             patch.object(draft_preview, "_read_chatgpt_checks",
                          return_value=[]), \
             patch.object(draft_preview, "build_records",
                          return_value=([], list(self.MANUAL))), \
             patch.object(draft_preview, "render_all",
                          return_value=([], [], 0)):
            result = draft_preview.run(session=Mock())
        self.assertEqual(result["drafts"], 0)
        self.assertEqual(result["needs_manual_check"], 2)
        self.assertEqual(result["reason_counts"], {
            "plaats_niet_bewezen_in_registers": 2,
            "geen_feit_in_facts_json": 1})

    def test_run_for_owner_prints_reasons_sorted(self):
        result = {"drafts": 1, "needs_manual_check": 2,
                  "reason_counts": {"plaats_niet_bewezen_in_registers": 2,
                                    "geen_feit_in_facts_json": 1}}
        with patch.object(draft_preview, "run", return_value=result):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                draft_preview.run_for_owner()
        self.assertEqual(out.getvalue().splitlines(), [
            "DRAFT_PREVIEW=drafts 1 no_mail_needed 0 needs_manual_check 2",
            "DRAFT_PREVIEW_REASONS=geen_feit_in_facts_json:1 "
            "plaats_niet_bewezen_in_registers:2"])

    def test_run_for_owner_prints_bare_reasons_when_empty(self):
        result = {"drafts": 2, "needs_manual_check": 0, "reason_counts": {}}
        with patch.object(draft_preview, "run", return_value=result):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                draft_preview.run_for_owner()
        self.assertEqual(out.getvalue().splitlines(), [
            "DRAFT_PREVIEW=drafts 2 no_mail_needed 0 needs_manual_check 0",
            "DRAFT_PREVIEW_REASONS="])


if __name__ == "__main__":
    unittest.main()
