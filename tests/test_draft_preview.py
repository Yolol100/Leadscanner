"""No-network tests for the universal-only DRAFT_PREVIEW flow."""
import re
import unittest
from unittest.mock import Mock, patch

import draft_preview
import leads_chat_command as command

APPROVED = {
    "run_id": "123", "company": "Voorbeeld BV",
    "website": "https://voorbeeld.nl", "email": "info@voorbeeld.nl",
    "source_url": "https://voorbeeld.nl/contact", "cluster": "1",
    "branche_meervoud": "loodgieters", "greeting": "Hoi Jan,",
    "status": "verified_website_and_email",
}
EVIDENCE = {
    "record_key": "Approved:abc", "source_tab": "Approved", "source_row": "2",
    "source_sha256": "x", "company": "Voorbeeld BV",
    "website": "https://voorbeeld.nl", "email": "info@voorbeeld.nl",
    "branch": "loodgieters",
    "email_source_url": "https://voorbeeld.nl/contact",
    "facts_json": "[]", "feature_mentions_json": "[]",
    "checked_at": "2026-12-22T00:00:00+00:00",
    "status": "verified_with_detail", "reason": "ok",
    "plaats": "Rotterdam",
    "plaats_bron": "1234 AB Rotterdam | https://voorbeeld.nl",
}
SINGULAR = {"loodgieters": "loodgieter"}


class BuildRecordsTests(unittest.TestCase):
    def test_complete_register_record_renders_universal_copy_with_values(self):
        records, manual = draft_preview.build_records(
            [APPROVED], [EVIDENCE], singular_map=SINGULAR)
        self.assertEqual(manual, [])
        self.assertEqual(len(records), 1)
        drafts, render_manual = draft_preview.render_all(records)
        self.assertEqual(render_manual, [])
        self.assertEqual(len(drafts), 1)
        body = drafts[0]["body"]
        self.assertTrue(body.startswith("Hallo Jan,"))
        self.assertIn("een loodgieter in Rotterdam", body)
        self.assertNotIn("[naam]", body)
        self.assertNotIn("[dienst]", body)
        self.assertNotIn("[plaats]", body)
        self.assertEqual(drafts[0]["subject"], "Beveelt ChatGPT jouw bedrijf aan?")
        self.assertTrue(re.fullmatch(r"draft-[0-9a-f]{32}", drafts[0]["draft_id"]))

    def test_missing_place_routes_to_manual_check(self):
        evidence = dict(EVIDENCE, plaats="", plaats_bron="")
        records, manual = draft_preview.build_records(
            [APPROVED], [evidence], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertEqual(len(manual), 1)
        self.assertIn("plaats_niet_bewezen_in_registers", manual[0]["redenen"])

    def test_missing_service_mapping_routes_to_manual_check(self):
        records, manual = draft_preview.build_records(
            [APPROVED], [EVIDENCE], singular_map={})
        self.assertEqual(records, [])
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])

    def test_missing_source_url_routes_to_manual_check(self):
        approved = dict(APPROVED, source_url="")
        evidence = dict(EVIDENCE, email_source_url="")
        records, manual = draft_preview.build_records(
            [approved], [evidence], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("bron_url_ontbreekt", manual[0]["redenen"])

    def test_missing_verified_evidence_routes_to_manual_check(self):
        records, manual = draft_preview.build_records(
            [APPROVED], [], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("geen_geverifieerde_evidence_rij", manual[0]["redenen"])

    def test_unverified_evidence_is_not_used(self):
        evidence = dict(EVIDENCE, status="needs_manual_check")
        records, manual = draft_preview.build_records(
            [APPROVED], [evidence], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("geen_geverifieerde_evidence_rij", manual[0]["redenen"])

    def test_unproven_greeting_uses_no_name(self):
        approved = dict(APPROVED, greeting="Goedendag,")
        records, manual = draft_preview.build_records(
            [approved], [EVIDENCE], singular_map=SINGULAR)
        self.assertEqual(manual, [])
        drafts, render_manual = draft_preview.render_all(records)
        self.assertEqual(render_manual, [])
        self.assertTrue(drafts[0]["body"].startswith("Hallo,"))

    def test_non_verified_source_tab_is_ignored(self):
        evidence = dict(EVIDENCE, source_tab="Review450")
        records, manual = draft_preview.build_records(
            [APPROVED], [evidence], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("geen_geverifieerde_evidence_rij", manual[0]["redenen"])


class ModeWiringTests(unittest.TestCase):
    def test_draft_preview_mode_remains_allowlisted_without_request_id(self):
        self.assertIn("DRAFT_PREVIEW", command.MODES)
        self.assertNotIn("DRAFT_PREVIEW", command.REQUIRES_ID)
        self.assertEqual(command.parse_command("LEADS_CHAT_V1:DRAFT_PREVIEW"),
                         ("DRAFT_PREVIEW", None))


class OwnerPreviewIntegrationTests(unittest.TestCase):
    def test_preview_reads_only_approved_and_website_evidence_then_stores(self):
        from approved_handoff import COLS as APPROVED_COLS
        from fast_website_evidence import COLUMNS as EVIDENCE_COLS

        approved_values = [list(APPROVED_COLS),
                           [APPROVED.get(key, "") for key in APPROVED_COLS]]
        evidence_values = [list(EVIDENCE_COLS),
                           [EVIDENCE.get(key, "") for key in EVIDENCE_COLS]]
        reader, writer = Mock(), Mock()
        with patch("registry_readonly.read_history_approved",
                   return_value=(None, approved_values)) as read_approved, \\
                patch("fast_website_evidence._read",
                      return_value=evidence_values) as read_evidence, \\
                patch("draft_preview.singular_branch_map", return_value=SINGULAR), \\
                patch("draft_preview.store_drafts", return_value=1) as store:
            result = draft_preview.run(session=reader, writer_session=writer)
        self.assertEqual(result, {"drafts": 1, "needs_manual_check": 0,
                                  "reason_counts": {}})
        read_approved.assert_called_once_with(reader)
        read_evidence.assert_called_once_with(reader, "WebsiteEvidence!A1:P2200")
        store.assert_called_once()
        self.assertIs(store.call_args.kwargs["session"], writer)
        self.assertEqual(store.call_args.args[0][0]["body"].splitlines()[0],
                         "Hallo Jan,")
        reader.get.assert_not_called()
        writer.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
