"""Prove that both private history and private draft queue suppress rediscovery.

All identities below are fictional. No external requests, mailbox access or sending.
"""
import unittest
from unittest.mock import Mock, patch

from dedupe_preflight import match_candidate
from test_registry_readonly import batch_response
from registry_readonly import (
    DRAFT_QUEUE_HEADERS, LEAD_HISTORY_HEADERS, load_discovery_suppressions,
)


class PermanentLeadMemoryTests(unittest.TestCase):
    HISTORY = [
        "38713314097", "Fictief Hovenier", "https://hovenier-fictief.nl/",
        "info@hovenier-fictief.nl", "https://hovenier-fictief.nl/contact",
        "verified_lead", "", "2026-10-15T09:36:39Z",
    ]
    DRAFT = [
        "draft-" + "a" * 32, "2026-10-15", "Fictieve Bakker",
        "info@bakker-fictief.nl", "https://bakker-fictief.nl/contact",
        "Fictieve onderwerpregel", "Fictieve mail", "A",
    ]

    def make_loader(self, *, history=None, queue=None):
        history = [LEAD_HISTORY_HEADERS, self.HISTORY] if history is None else history
        queue = [DRAFT_QUEUE_HEADERS, self.DRAFT] if queue is None else queue
        session = Mock()

        from approved_handoff import COLS, STATUS
        approved = [list(COLS), self.HISTORY[:5] + ["1", "hoveniers", "Goedendag,", STATUS]]
        session.get.return_value = batch_response(history, approved)

        def read(_session, _spreadsheet_id, tab):
            return {"DraftQueue": queue}[tab]

        return session, read

    def test_known_found_company_and_existing_draft_are_both_excluded(self):
        session, read = self.make_loader()
        with patch("registry_readonly.load_suppressions", return_value=[]) as hmac, \
             patch("registry_readonly.read_values", side_effect=read) as reads:
            registry = load_discovery_suppressions(session)
        hmac.assert_called_once_with(session=session)
        session.get.assert_called_once()
        self.assertEqual(reads.call_count, 1)
        self.assertEqual(reads.call_args.args[2], "DraftQueue")
        # A different name with the same site must still be excluded.
        self.assertIsNotNone(match_candidate({
            "name_hint": "Andere bedrijfsnaam", "website_hint": "https://hovenier-fictief.nl/"
        }, registry))
        self.assertIsNotNone(match_candidate({
            "name_hint": "Andere bakker", "website_hint": "https://bakker-fictief.nl/"
        }, registry))
        self.assertIsNotNone(match_candidate({
            "name_hint": "Fictieve Bakker", "website_hint": "https://andere-fictieve-zaak.nl/"
        }, registry))
        self.assertIsNone(match_candidate({
            "name_hint": "Echt Nieuw Fictief Bedrijf",
            "website_hint": "https://unieke-fictieve-zaak.nl/"
        }, registry))

    def test_corrupt_history_or_queue_blocks_discovery(self):
        cases = (
            ([["wrong header"], self.HISTORY], None),
            (None, [["wrong header"], self.DRAFT]),
            ([LEAD_HISTORY_HEADERS, self.HISTORY, self.HISTORY], None),
            (None, [DRAFT_QUEUE_HEADERS, self.DRAFT, self.DRAFT]),
            (None, [DRAFT_QUEUE_HEADERS, self.DRAFT[:-1]]),
            (None, [DRAFT_QUEUE_HEADERS, self.DRAFT[:-1] + ["C"]]),
            ([LEAD_HISTORY_HEADERS, []], None),
        )
        for history, queue in cases:
            with self.subTest(history=history is not None, queue=queue is not None):
                session, reader = self.make_loader(history=history, queue=queue)
                with patch("registry_readonly.load_suppressions", return_value=[]), \
                     patch("registry_readonly.read_values", side_effect=reader):
                    with self.assertRaises(RuntimeError):
                        load_discovery_suppressions(session)

    def test_unmatched_approved_snapshot_blocks(self):
        from approved_handoff import COLS, STATUS
        from registry_readonly import validate_approved_snapshot
        row = self.HISTORY[:5] + ["1", "hoveniers", "Goedendag,", STATUS]
        validate_approved_snapshot([list(COLS), row], [LEAD_HISTORY_HEADERS, self.HISTORY])
        with self.assertRaisesRegex(RuntimeError, "approved_registry_history_mismatch"):
            validate_approved_snapshot([list(COLS), row], [LEAD_HISTORY_HEADERS])

    def test_archived_draft_history_remains_read_only_suppression(self):
        # Removing mailbox writers must never permit rediscovery of
        # previously contacted or prepared companies.
        session, read = self.make_loader()
        with patch("registry_readonly.load_suppressions", return_value=[]), \
             patch("registry_readonly.read_values", side_effect=read):
            registry = load_discovery_suppressions(session)
        self.assertIsNotNone(match_candidate({
            "name_hint": "Fictieve Bakker",
            "website_hint": "https://bakker-fictief.nl/"
        }, registry))


if __name__ == "__main__":
    unittest.main()
