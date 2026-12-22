"""No-network tests for the DRAFT_PREVIEW wiring (draft_generator v3)."""
import re
import unittest

import draft_preview
import leads_chat_command as command

APPROVED = {
    "run_id": "123", "company": "Voorbeeld BV",
    "website": "https://voorbeeld.nl", "email": "info@voorbeeld.nl",
    "source_url": "https://voorbeeld.nl/contact", "cluster": "1",
    "branche_meervoud": "loodgieters", "greeting": "Goedendag,",
    "status": "verified_website_and_email",
}
EVIDENCE = {
    "record_key": "Approved:abc", "source_tab": "Approved", "source_row": "2",
    "source_sha256": "x", "company": "Voorbeeld BV",
    "website": "https://voorbeeld.nl", "email": "info@voorbeeld.nl",
    "branch": "loodgieters",
    "email_source_url": "https://voorbeeld.nl/contact",
    "facts_json": '[{"term":"loodgieterwerk","excerpt":"...","source_url":"https://voorbeeld.nl"}]',
    "feature_mentions_json": "[]", "checked_at": "2026-12-22T00:00:00+00:00",
    "status": "verified_with_detail", "reason": "ok",
}
SINGULAR = {"loodgieters": "loodgieter"}


class BuildRecordsTests(unittest.TestCase):
    def test_plaats_is_never_invented(self):
        records, manual = draft_preview.build_records(
            [APPROVED], [EVIDENCE], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertEqual(len(manual), 1)
        self.assertEqual(manual[0]["record"]["plaats"], "")
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])

    def test_dienst_comes_from_unique_singular_map(self):
        _, manual = draft_preview.build_records(
            [APPROVED], [EVIDENCE], singular_map=SINGULAR)
        self.assertEqual(manual[0]["record"]["dienst"], "loodgieter")

    def test_dienst_ambiguous_is_manual_reason(self):
        records, manual = draft_preview.build_records(
            [APPROVED], [EVIDENCE], singular_map={})
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])

    def test_observation_is_first_fact_term_with_its_source(self):
        _, manual = draft_preview.build_records(
            [APPROVED], [EVIDENCE], singular_map=SINGULAR)
        self.assertEqual(manual[0]["record"]["observatie"],
                         "uw website noemt loodgieterwerk")
        self.assertEqual(manual[0]["record"]["observatie_bron"],
                         "https://voorbeeld.nl")

    def test_no_fact_is_manual_reason(self):
        evidence = dict(EVIDENCE, facts_json="[]")
        _, manual = draft_preview.build_records(
            [APPROVED], [evidence], singular_map=SINGULAR)
        self.assertIn("geen_feit_in_facts_json", manual[0]["redenen"])

    def test_missing_or_unverified_evidence_blocks(self):
        _, manual = draft_preview.build_records(
            [APPROVED], [], singular_map=SINGULAR)
        self.assertIn("geen_geverifieerde_evidence_rij",
                      manual[0]["redenen"])
        unverified = dict(EVIDENCE, status="needs_manual_check")
        _, manual = draft_preview.build_records(
            [APPROVED], [unverified], singular_map=SINGULAR)
        self.assertIn("geen_geverifieerde_evidence_rij",
                      manual[0]["redenen"])

    def test_naam_only_from_greeting_name_form(self):
        approved = dict(APPROVED, greeting="Hoi Jan,")
        _, manual = draft_preview.build_records(
            [approved], [EVIDENCE], singular_map=SINGULAR)
        self.assertEqual(manual[0]["record"].get("naam"), "Jan")
        _, manual = draft_preview.build_records(
            [APPROVED], [EVIDENCE], singular_map=SINGULAR)
        self.assertNotIn("naam", manual[0]["record"])


class PlaatsFromEvidenceTests(unittest.TestCase):
    def test_proven_plaats_completes_the_record(self):
        evidence = dict(EVIDENCE, plaats="Rotterdam",
                        plaats_bron="1234 AB Rotterdam | https://voorbeeld.nl")
        records, manual = draft_preview.build_records(
            [APPROVED], [evidence], singular_map=SINGULAR)
        self.assertEqual(manual, [])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["plaats"], "Rotterdam")
        self.assertEqual(records[0]["plaats_bron"],
                         "1234 AB Rotterdam | https://voorbeeld.nl")

    def test_plaats_without_bron_is_not_proven(self):
        evidence = dict(EVIDENCE, plaats="Rotterdam", plaats_bron="")
        records, manual = draft_preview.build_records(
            [APPROVED], [evidence], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])
        self.assertEqual(manual[0]["record"]["plaats"], "")

    def test_bron_without_plaats_is_not_proven(self):
        evidence = dict(EVIDENCE, plaats="",
                        plaats_bron="1234 AB Rotterdam | https://voorbeeld.nl")
        records, manual = draft_preview.build_records(
            [APPROVED], [evidence], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])


class RenderTests(unittest.TestCase):
    def test_render_normalizes_draft_id_to_register_format(self):
        record = {"company": "Voorbeeld BV", "email": "info@voorbeeld.nl",
                  "source_url": "https://voorbeeld.nl", "plaats": "Rotterdam",
                  "dienst": "loodgieter",
                  "observatie": "uw website noemt loodgieterwerk",
                  "observatie_bron": "https://voorbeeld.nl"}
        drafts, manual = draft_preview.render_all([record])
        self.assertEqual(manual, [])
        self.assertEqual(len(drafts), 1)
        self.assertTrue(re.fullmatch(r"draft-[0-9a-f]{32}",
                                     drafts[0]["draft_id"]))
        self.assertIn("ChatGPT-profiel van Voorbeeld BV",
                      drafts[0]["subject"])


class ModeWiringTests(unittest.TestCase):
    def test_mode_allowlisted_without_request_id(self):
        self.assertIn("DRAFT_PREVIEW", command.MODES)
        self.assertNotIn("DRAFT_PREVIEW", command.REQUIRES_ID)
        self.assertEqual(command.parse_command("LEADS_CHAT_V1:DRAFT_PREVIEW"),
                         ("DRAFT_PREVIEW", None))


if __name__ == "__main__":
    unittest.main()
