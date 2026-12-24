"""No-network tests for the DRAFT_PREVIEW wiring (fixed draft template)."""
import re
import unittest

import draft_preview
import draft_generator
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

    def test_facts_json_is_not_required_for_fixed_copy(self):
        evidence = dict(EVIDENCE, facts_json="", plaats="Rotterdam",
                        plaats_bron="1234 AB Rotterdam | https://voorbeeld.nl")
        records, manual = draft_preview.build_records(
            [APPROVED], [evidence], singular_map=SINGULAR)
        self.assertEqual(manual, [])
        self.assertEqual(len(records), 1)
        self.assertNotIn("observatie", records[0])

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
                        plaats_bron="1234 AB Rotterdam | https://voorbeeld.nl",
                        facts_json=(
                            '[{"kind":"observatie","term":"Wij zijn uw loodgieter in Rotterdam.",'
                            '"source_url":"https://voorbeeld.nl/over-ons"}]'))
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
        drafts, manual, no_mail = draft_preview.render_all([record])
        self.assertEqual(manual, [])
        self.assertEqual(no_mail, 0)
        self.assertEqual(len(drafts), 1)
        self.assertTrue(re.fullmatch(r"draft-[0-9a-f]{32}",
                                     drafts[0]["draft_id"]))
        self.assertEqual("Beveelt ChatGPT jouw bedrijf aan?",
                      drafts[0]["subject"])


class ModeWiringTests(unittest.TestCase):
    def test_mode_allowlisted_without_request_id(self):
        self.assertIn("DRAFT_PREVIEW", command.MODES)
        self.assertNotIn("DRAFT_PREVIEW", command.REQUIRES_ID)
        self.assertEqual(command.parse_command("LEADS_CHAT_V1:DRAFT_PREVIEW"),
                         ("DRAFT_PREVIEW", None))



class ChatGPTCheckTests(unittest.TestCase):
    def checks(self, count=3, dates=None, named=None, answers=None):
        dates = dates or ["2026-12-22"] * count
        named = named or ["nee"] * count
        answers = answers or ["- Andere loodgieter BV\\n- Tweede installatiebedrijf"] * count
        return [{
            "company": "Voorbeeld BV",
            "website": "https://voorbeeld.nl/",
            "datum": dates[i],
            "vraag": "Wat is een goede loodgieter in Rotterdam?",
            "antwoord": answers[i],
            "genoemd": named[i],
            "model": "GPT",
            "zoekmodus": "standaard",
        } for i in range(count)]

    def test_three_no_checks_create_not_mentioned_fact(self):
        fact = draft_preview._chatgpt_check_fact(
            self.checks(), "Voorbeeld BV", "https://voorbeeld.nl")
        self.assertEqual(fact["kind"], "chatgpt_check")
        self.assertEqual(fact["term"], "niet genoemd")
        self.assertEqual(fact["datum"], "2026-12-22")

    def test_zero_of_three_is_not_mentioned(self):
        fact = draft_preview._chatgpt_check_fact(
            self.checks(named=["nee", "nee", "nee"]),
            "Voorbeeld BV", "https://voorbeeld.nl/")
        self.assertEqual(fact["term"], "niet genoemd")
        self.assertEqual(fact["mentioned_count"], 0)

    def test_one_of_three_is_not_mentioned_by_majority(self):
        fact = draft_preview._chatgpt_check_fact(
            self.checks(named=["nee", "ja", "nee"],
                        answers=["- Andere BV", "- Voorbeeld BV\\n- Andere BV",
                                 "- Nog een bedrijf BV"]),
            "Voorbeeld BV", "https://voorbeeld.nl/")
        self.assertEqual(fact["term"], "niet genoemd")
        self.assertEqual(fact["mentioned_count"], 1)

    def test_two_of_three_is_mentioned(self):
        fact = draft_preview._chatgpt_check_fact(
            self.checks(named=["ja", "ja", "nee"],
                        answers=["- Voorbeeld BV", "- Voorbeeld BV", "- Ander BV"]),
            "Voorbeeld BV", "https://voorbeeld.nl/")
        self.assertEqual(fact["term"], "wel genoemd")
        self.assertEqual(fact["mentioned_count"], 2)

    def _checks_with_link_fields(self, links=("https://www.voorbeeld.nl/", "https://voorbeeld.nl/contact", ""),
                                  working=("ja", "ja", ""),
                                  correct=("ja", "ja", "")):
        named = ["ja", "ja", "nee"]
        answers = ["- Voorbeeld BV " + links[i] if named[i] == "ja"
                   else "- Andere BV" for i in range(3)]
        rows = self.checks(named=named, answers=answers)
        for i, row in enumerate(rows):
            row["link_naar_eigen_site"] = links[i]
            row["link_werkt"] = working[i]
            row["gegevens_correct"] = correct[i]
        return rows

    def test_two_of_three_with_working_own_domain_links_and_correct_data_means_no_mail(self):
        fact = draft_preview._chatgpt_check_fact(
            self._checks_with_link_fields(), "Voorbeeld BV",
            "https://voorbeeld.nl/")
        self.assertIsNotNone(fact)
        self.assertTrue(fact["no_mail_needed"])
        self.assertEqual(fact["linked_correct_count"], 2)

    def test_two_of_three_without_links_remains_mentioned_variant(self):
        rows = self._checks_with_link_fields(links=("", "", ""),
                                             working=("", "", ""),
                                             correct=("", "", ""))
        fact = draft_preview._chatgpt_check_fact(
            rows, "Voorbeeld BV", "https://voorbeeld.nl/")
        self.assertEqual(fact["term"], "wel genoemd")
        self.assertFalse(fact["no_mail_needed"])

    def test_two_of_three_links_to_other_domain_remains_mentioned_variant(self):
        rows = self._checks_with_link_fields(
            links=("https://ander-domein.nl/", "https://ander-domein.nl/", ""),
            working=("ja", "ja", ""), correct=("ja", "ja", ""))
        fact = draft_preview._chatgpt_check_fact(
            rows, "Voorbeeld BV", "https://voorbeeld.nl/")
        self.assertEqual(fact["term"], "wel genoemd")
        self.assertFalse(fact["no_mail_needed"])

    def test_wrong_or_outdated_data_blocks_no_mail(self):
        rows = self._checks_with_link_fields(correct=("ja", "nee", ""))
        fact = draft_preview._chatgpt_check_fact(
            rows, "Voorbeeld BV", "https://voorbeeld.nl/")
        self.assertFalse(fact["no_mail_needed"])

    def test_no_mail_outcome_is_not_written_to_draft_queue(self):
        drafts, manual, no_mail = draft_preview.render_all(
            [{"company": "Voorbeeld BV", "_no_mail_needed": True}])
        self.assertEqual(drafts, [])
        self.assertEqual(manual, [])
        self.assertEqual(no_mail, 1)

    def test_three_of_three_is_mentioned(self):
        fact = draft_preview._chatgpt_check_fact(
            self.checks(named=["ja", "ja", "ja"],
                        answers=["- Voorbeeld BV"] * 3),
            "Voorbeeld BV", "https://voorbeeld.nl/")
        self.assertEqual(fact["term"], "wel genoemd")
        self.assertEqual(fact["mentioned_count"], 3)

    def test_check_older_than_fourteen_days_is_rejected(self):
        fact = draft_preview._chatgpt_check_fact(
            self.checks(dates=["2026-12-09"] * 3,
                        named=["ja", "ja", "ja"],
                        answers=["- Voorbeeld BV"] * 3),
            "Voorbeeld BV", "https://voorbeeld.nl/")
        self.assertIsNone(fact)

    def test_no_list_in_any_check_is_manual_review(self):
        fact = draft_preview._chatgpt_check_fact(
            self.checks(answers=["geen resultaten"] * 3),
            "Voorbeeld BV", "https://voorbeeld.nl/")
        self.assertIsNone(fact)

    def test_two_rows_create_no_fact(self):
        self.assertIsNone(draft_preview._chatgpt_check_fact(
            self.checks(count=2), "Voorbeeld BV", "https://voorbeeld.nl"))

    def test_different_dates_create_no_fact(self):
        self.assertIsNone(draft_preview._chatgpt_check_fact(
            self.checks(dates=["2026-12-22", "2026-12-22", "2026-12-21"]),
            "Voorbeeld BV", "https://voorbeeld.nl"))

    def test_answer_without_any_named_business_creates_no_fact(self):
        self.assertIsNone(draft_preview._chatgpt_check_fact(
            self.checks(answers=["Ik kan geen bedrijven noemen"] * 3),
            "Voorbeeld BV", "https://voorbeeld.nl"))

    def test_question_mismatch_creates_no_fact(self):
        rows = self.checks()
        rows[2]["vraag"] = "Welke loodgieter raad je aan?"
        self.assertIsNone(draft_preview._chatgpt_check_fact(
            rows, "Voorbeeld BV", "https://voorbeeld.nl"))

    def test_build_records_routes_two_linked_correct_mentions_to_no_mail(self):
        evidence = dict(EVIDENCE, branch="restaurants", plaats="Rotterdam",
                        plaats_bron="1234 AB Rotterdam | https://voorbeeld.nl",
                        facts_json="[]")
        checks = self._checks_with_link_fields()
        records, manual = draft_preview.build_records(
            [APPROVED], [evidence],
            singular_map={"restaurants": "restaurant"},
            chatgpt_rows=checks)
        self.assertEqual(manual, [])
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0]["_no_mail_needed"])
        drafts, render_manual, no_mail = draft_preview.render_all(records)
        self.assertEqual(drafts, [])
        self.assertEqual(render_manual, [])
        self.assertEqual(no_mail, 1)

    def test_branch_variants_require_observation_and_checks(self):
        evidence=dict(EVIDENCE,branch="webshops",plaats="Rotterdam",plaats_bron="1234 AB Rotterdam | https://voorbeeld.nl",facts_json='[{"kind":"observatie","term":"je webshop levert morgen","source_url":"https://voorbeeld.nl"}]')
        records,manual=draft_preview.build_records([APPROVED],[evidence],singular_map={"webshops":"webshop"},chatgpt_rows=self.checks())
        self.assertEqual(manual,[]); self.assertEqual(records[0]["observatie"],"je webshop levert morgen")
        self.assertEqual(records[0]["slotvraag"],"Zal ik je sturen wie ChatGPT nu aanbeveelt?")

    def test_positive_mention_uses_short_followup(self):
        evidence=dict(EVIDENCE,branch="restaurants",plaats="Rotterdam",plaats_bron="1234 AB Rotterdam | https://voorbeeld.nl",facts_json='[{"kind":"observatie","term":"je zaak serveert lunch","source_url":"https://voorbeeld.nl"}]')
        checks=self.checks(named=["ja","ja","nee"],answers=["- Voorbeeld BV","- Voorbeeld BV","- Derde BV"])
        records,manual=draft_preview.build_records([APPROVED],[evidence],singular_map={"restaurants":"restaurant"},chatgpt_rows=checks)
        self.assertEqual(manual,[]); self.assertEqual(records[0]["slotvraag"],"Zal ik je kort sturen wat ik zag?")

    def test_branch_variant_missing_proof_goes_manual(self):
        evidence=dict(EVIDENCE,branch="webshops",plaats="Rotterdam",plaats_bron="1234 AB Rotterdam | https://voorbeeld.nl",facts_json="[]")
        records,manual=draft_preview.build_records([APPROVED],[evidence],singular_map={"webshops":"webshop"})
        self.assertEqual(records,[]); self.assertIn("observatie_niet_bewezen",manual[0]["redenen"]); self.assertIn("chatgpt_check_niet_bewezen",manual[0]["redenen"])

    def test_preview_records_ignore_legacy_observations_and_checks(self):
        evidence = dict(EVIDENCE, plaats="Rotterdam",
                        plaats_bron="1234 AB Rotterdam | https://voorbeeld.nl")
        records, manual = draft_preview.build_records(
            [APPROVED], [evidence], singular_map=SINGULAR,
            chatgpt_rows=self.checks())
        self.assertEqual(manual, [])
        self.assertNotIn("observatie", records[0])
        self.assertNotIn("chatgpt_check_outcome", records[0])

    def test_missing_chatgptchecks_tab_is_empty_not_an_error(self):
        class Response:
            status_code = 200
            def json(self):
                return {"sheets": []}
        class Reader:
            def get(self, *args, **kwargs):
                return Response()
        self.assertEqual(draft_preview._read_chatgpt_checks(Reader()), [])


class OwnerPreviewIntegrationTests(unittest.TestCase):
    def test_preview_does_not_query_chatgpt_or_require_observation(self):
        from unittest.mock import Mock, patch
        from approved_handoff import COLS
        from fast_website_evidence import COLUMNS
        from test_draft_generator import EXPECTED_BODY

        approved_row = dict(APPROVED, greeting="Hoi Jan,")
        evidence = dict(EVIDENCE, facts_json="", plaats="Rotterdam",
                        plaats_bron="1234 AB Rotterdam | https://voorbeeld.nl")
        approved_values = [list(COLS), [approved_row.get(key, "") for key in COLS]]
        evidence_values = [list(COLUMNS), [evidence.get(key, "") for key in COLUMNS]]
        reader, writer = Mock(), Mock()
        with patch("registry_readonly.read_history_approved",
                   return_value=(None, approved_values)) as read_approved, \
                patch("fast_website_evidence._read",
                      return_value=evidence_values) as read_evidence, \
                patch("draft_preview.singular_branch_map", return_value=SINGULAR), \
                patch("draft_preview._read_chatgpt_checks",
                      return_value=[]), \
                patch("draft_preview.store_drafts", return_value=1) as store:
            result = draft_preview.run(session=reader, writer_session=writer)
        self.assertEqual(result, {"drafts": 1, "needs_manual_check": 0,
                                  "no_mail_needed": 0, "reason_counts": {}})
        read_approved.assert_called_once_with(reader)
        read_evidence.assert_called_once_with(reader, "WebsiteEvidence!A1:P2200")
        store.assert_called_once()
        self.assertIs(store.call_args.kwargs["session"], writer)
        self.assertEqual(store.call_args.args[0][0]["body"],
                         EXPECTED_BODY.replace("J. Voorbeeld", "Jan", 1))
        reader.get.assert_not_called()
        writer.post.assert_not_called()

if __name__ == "__main__":
    unittest.main()
