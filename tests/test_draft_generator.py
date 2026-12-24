import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from draft_generator import render_record  # noqa: E402

BASE = {
    "company": "Loodgietersbedrijf Voorbeeld",
    "email": "info@voorbeeld.nl",
    "source_url": "https://voorbeeld.nl",
    "plaats": "Rotterdam",
    "dienst": "loodgieter",
}


EXPECTED_BODY = """Hallo J. Voorbeeld,

Ik vroeg ChatGPT naar een loodgieter in Rotterdam, en ik zag dat je niet in de lijst voorkwam. Steeds meer mensen laten AI bepalen bij welk bedrijf ze uitkomen. Als je daar niet zichtbaar bent, loop je ongemerkt echte aanvragen mis.

Net als Google heeft ChatGPT daarom bedrijfsprofielen. Daarmee zie je hoe vaak je bedrijf wordt genoemd en of je gegevens nog kloppen. Zie ik een fout of verouderde info? Dan pas ik dat voor je aan. Later kun je er zelfs je aanbod of een eigen assistent aan koppelen.

Ik heb dit vooraf voor je nagekeken. Zal ik je sturen wie ChatGPT nu aanbeveelt?

Groet,
Andrew Baeten"""


class TestDraftGenerator(unittest.TestCase):
    def test_exact_fixed_copy_and_placeholders(self):
        row, reason = render_record({**BASE, "naam": "J. Voorbeeld"})
        self.assertIsNone(reason)
        self.assertEqual(row["subject"], "Beveelt ChatGPT jouw bedrijf aan?")
        self.assertEqual(row["body"], EXPECTED_BODY)
        self.assertEqual(set(row), {"draft_id", "created_at", "company", "email",
                                   "source_url", "subject", "body"})

    def test_without_name_keeps_existing_fallback(self):
        for name in (None, "", " "):
            with self.subTest(name=name):
                row, reason = render_record({**BASE, "naam": name})
                self.assertIsNone(reason)
                self.assertEqual(row["body"], EXPECTED_BODY.replace(
                    "Hallo J. Voorbeeld,", "Hallo,", 1))

    def test_no_old_observation_inputs_are_required_or_used(self):
        row, reason = render_record({**BASE, "naam": "J. Voorbeeld",
                                    "chatgpt_check_outcome": "wel genoemd",
                                    "observatie": "not-used"})
        self.assertIsNone(reason)
        self.assertEqual(row["body"], EXPECTED_BODY)

    def test_required_fields_remain_required(self):
        for key in BASE:
            for missing in (None, "", " "):
                with self.subTest(key=key, missing=missing):
                    row, reason = render_record({**BASE, key: missing})
                    self.assertIsNone(row)
                    self.assertIn(key, reason)

    def test_universal_fallback_is_unchanged(self):
        row, reason = render_record({**BASE, "branch":"loodgieters","naam":"J. Voorbeeld"})
        self.assertIsNone(reason); self.assertEqual(row["body"], EXPECTED_BODY)

    def test_main_and_restaurant_variants(self):
        for branch in ("webshops","online diensten"):
            row, reason = render_record({**BASE,"branch":branch,"observatie":"je webshop levert snel","slotvraag":"Zal ik je sturen wie ChatGPT nu aanbeveelt?"})
            self.assertIsNone(reason); self.assertIn("echte aanvragen mis.",row["body"]); self.assertIn("je webshop levert snel.",row["body"])
        for branch in ("restaurants","horecazaken","woonwinkels"):
            row, reason = render_record({**BASE,"branch":branch,"observatie":"je zaak serveert lunch","slotvraag":"Zal ik je kort sturen wat ik zag?"})
            self.assertIsNone(reason); self.assertIn("gasten mis.",row["body"]); self.assertIn("je zaak serveert lunch.",row["body"])
            self.assertNotIn("[naam]",row["body"])

    def test_branch_variants_fail_closed_without_observation_or_slot(self):
        row, reason=render_record({**BASE,"branch":"webshops"})
        self.assertIsNone(row); self.assertIn("observatie",reason)
        row, reason=render_record({**BASE,"branch":"restaurants","observatie":"bewijs"})
        self.assertIsNone(row); self.assertIn("slotvraag",reason)

    def test_template_document_matches_generator(self):
        from draft_generator import BODY, SUBJECT, MAIN_VERSION, RESTAURANT_VARIANT
        doc=(Path(__file__).resolve().parents[1]/"templates"/"definitief-sjabloon.md").read_text(encoding="utf-8")
        self.assertIn("Onderwerp: "+SUBJECT,doc); self.assertIn(BODY,doc); self.assertIn(MAIN_VERSION,doc); self.assertIn(RESTAURANT_VARIANT,doc)


if __name__ == "__main__":
    unittest.main()
