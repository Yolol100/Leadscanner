"""Identity mapping and no-I/O regression tests for review-only DRAFT_PREVIEW."""
import re
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from urllib.parse import unquote

import draft_preview
import leads_chat_command as command

HISTORY = {
    "first_seen_run": "123",
    "company": "Voorbeeld BV",
    "website": "https://voorbeeld.nl",
    "email": "info@voorbeeld.nl",
    "source_url": "https://voorbeeld.nl/contact",
    "status": "verified_lead",
    "draft_id": "",
    "recorded_at": "2026-12-24T00:00:00Z",
}
EVIDENCE = {
    "record_key": "Review450:abc", "source_tab": "Review450",
    "source_row": "2", "source_sha256": "x",
    "company": "Voorbeeld BV", "website": "https://voorbeeld.nl",
    "email": "info@voorbeeld.nl", "branch": "loodgieters",
    "email_source_url": "https://voorbeeld.nl/contact",
    "facts_json": "[]", "feature_mentions_json": "[]",
    "checked_at": "2026-12-24T00:00:00+00:00",
    "status": "verified_with_detail", "reason": "confirmed",
    "plaats": "Rotterdam",
    "plaats_bron": "1234 AB Rotterdam | https://voorbeeld.nl",
}
SINGULAR = {"loodgieters": "loodgieter"}


class BuildRecordsTests(unittest.TestCase):
    def test_four_explicit_branch_service_mappings_map_review_service(self):
        expected = {
            "logiesbedrijven": "hotel",
            "sportscholen": "sportschool",
            "hoveniers": "hovenier",
            "kozijnenbedrijven": "kozijnenbedrijf",
        }
        mapping = draft_preview.singular_branch_map()
        for branch, service in expected.items():
            with self.subTest(branch=branch):
                self.assertEqual(mapping.get(branch), service)
                history = dict(HISTORY)
                evidence = dict(EVIDENCE, branch=branch)
                records, manual = draft_preview.build_records(
                    [history], [evidence], singular_map=mapping)
                self.assertEqual(manual, [])
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["dienst"], service)

    def test_thirteen_explicit_service_mappings_map_review_service(self):
        expected = {
            "reparatiebedrijven": "reparatiebedrijf",
            "kappers": "kapper",
            "schoonheidssalons": "schoonheidssalon",
            "woonwinkels": "woonwinkel",
            "fysiotherapiepraktijken": "fysiotherapiepraktijk",
            "autoverzorgingsbedrijven": "autoverzorgingsbedrijf",
            "bakkerijen": "bakkerij",
            "cateringbedrijven": "cateringbedrijf",
            "garages": "garage",
            "optiekzaken": "optiekzaak",
            "schadeherstelbedrijven": "schadeherstelbedrijf",
            "uitvaartbedrijven": "uitvaartbedrijf",
            "wellnessbedrijven": "wellnessbedrijf",
        }
        mapping = draft_preview.singular_branch_map()
        for branch, service in expected.items():
            with self.subTest(branch=branch):
                self.assertEqual(mapping[branch], service)
                records, manual = draft_preview.build_records(
                    [HISTORY], [dict(EVIDENCE, branch=branch)],
                    singular_map=mapping)
                self.assertEqual(manual, [])
                self.assertEqual(len(records), 1)

    def test_horecazaken_remains_unmapped_and_needs_manual_check(self):
        mapping = draft_preview.singular_branch_map()
        self.assertNotIn("horecazaken", mapping)
        records, manual = draft_preview.build_records(
            [HISTORY], [dict(EVIDENCE, branch="horecazaken")],
            singular_map=mapping)
        self.assertEqual(records, [])
        self.assertEqual(len(manual), 1)
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])

    def test_complete_leadhistory_record_maps_review_identity(self):
        records, manual = draft_preview.build_records(
            [HISTORY], [EVIDENCE], singular_map=SINGULAR)
        self.assertEqual(manual, [])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["dienst"], "loodgieter")
        self.assertEqual(records[0]["plaats"], "Rotterdam")

    def test_missing_place_goes_to_manual_check(self):
        evidence = dict(EVIDENCE, plaats="", plaats_bron="")
        records, manual = draft_preview.build_records(
            [HISTORY], [evidence], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])

    def test_missing_service_goes_to_manual_check(self):
        records, manual = draft_preview.build_records(
            [HISTORY], [EVIDENCE], singular_map={})
        self.assertEqual(records, [])
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])

    def test_missing_evidence_and_missing_history_place_service_fail_closed(self):
        records, manual = draft_preview.build_records(
            [HISTORY], [], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])

    def test_only_verified_leadhistory_rows_are_considered(self):
        other = dict(HISTORY, status="draft_queued")
        records, manual = draft_preview.build_records(
            [HISTORY, other], [EVIDENCE], singular_map=SINGULAR)
        self.assertEqual(len(records), 1)
        self.assertEqual(manual, [])

    def test_evidence_can_come_from_non_approved_source_tab(self):
        evidence = dict(EVIDENCE, source_tab="Review450")
        records, manual = draft_preview.build_records(
            [HISTORY], [evidence], singular_map=SINGULAR)
        self.assertEqual(len(records), 1)
        self.assertEqual(manual, [])

    def test_unverified_evidence_is_not_used(self):
        evidence = dict(EVIDENCE, status="needs_manual_check")
        records, manual = draft_preview.build_records(
            [HISTORY], [evidence], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])

    def test_conflicting_evidence_is_not_guessed(self):
        conflicting = dict(EVIDENCE, branch="elektriciens",
                           plaats="Amsterdam",
                           plaats_bron="1000 AA Amsterdam | https://voorbeeld.nl")
        records, manual = draft_preview.build_records(
            [HISTORY], [EVIDENCE, conflicting], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])


class DraftQueueSchemaTests(unittest.TestCase):
    def test_header_is_eight_columns_shared_by_preview_and_registry_reader(self):
        import registry_readonly
        self.assertEqual(len(draft_preview.DRAFT_QUEUE_HEADERS), 8)
        self.assertEqual(draft_preview.DRAFT_QUEUE_HEADERS[-1], "variant")
        self.assertIs(registry_readonly.DRAFT_QUEUE_HEADERS,
                      draft_preview.DRAFT_QUEUE_HEADERS)


class ModeWiringTests(unittest.TestCase):
    def test_draft_preview_mode_is_allowlisted_without_request_id(self):
        self.assertIn("DRAFT_PREVIEW", command.MODES)
        self.assertNotIn("DRAFT_PREVIEW", command.REQUIRES_ID)
        self.assertEqual(command.parse_command("LEADS_CHAT_V1:DRAFT_PREVIEW"),
                         ("DRAFT_PREVIEW", None))

    def test_unallowlisted_modes_are_rejected(self):
        for mode in ("EMAIL_ALL", "DRAFT_PREVIEW_EXTRA", "UNKNOWN"):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(ValueError, "command_not_allowlisted"):
                    command.parse_command("LEADS_CHAT_V1:" + mode)
        with self.assertRaisesRegex(ValueError, "command_request_id_required"):
            command.parse_command("LEADS_CHAT_V1:SEND")



class OwnerPreviewSafetyTests(unittest.TestCase):
    def test_owner_entrypoint_no_reader_or_writer_and_fixed_blocked_status(self):
        reader, writer = Mock(), Mock()
        result = draft_preview.run(session=reader, writer_session=writer)
        self.assertEqual(result["status"], "BLOCKED_INDIVIDUAL_REVIEW_REQUIRED")
        self.assertIsNone(result["input_verified_leads"])
        self.assertEqual(result["drafts"], 0)
        self.assertEqual(result["registry_reads"], 0)
        self.assertEqual(result["registry_writes"], 0)
        self.assertEqual(result["emails_sent"], 0)
        self.assertEqual(reader.mock_calls, [])
        self.assertEqual(writer.mock_calls, [])
        with patch("builtins.print") as logged, self.assertRaisesRegex(
                RuntimeError, "DRAFT_PREVIEW_BLOCKED_INDIVIDUAL_REVIEW_REQUIRED"):
            command.execute("DRAFT_PREVIEW", event={})
        logged.assert_called_with(
            "DRAFT_PREVIEW=BLOCKED_INDIVIDUAL_REVIEW_REQUIRED registry_reads=0 registry_writes=0 emails_sent=0")

    def test_legacy_writer_cannot_touch_existing_queue(self):
        original = tuple(tuple(str(i) for _ in range(8)) for i in range(141))
        before = tuple(original)
        writer = Mock()
        for rows in ([], [{"subject":"synthetic"}], original):
            with self.assertRaisesRegex(RuntimeError, "DRAFT_QUEUE_WRITE_DISABLED"):
                draft_preview.store_drafts(rows, session=writer)
        self.assertEqual(writer.mock_calls, [])
        self.assertEqual(original, before)


if __name__ == "__main__":
    unittest.main()
