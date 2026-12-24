import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from draft_generator import BODY, SUBJECT, render_record  # noqa: E402

BASE = {
    "company": "Loodgietersbedrijf Voorbeeld",
    "email": "info@voorbeeld.nl",
    "source_url": "https://voorbeeld.nl/contact",
    "plaats": "Rotterdam",
    "dienst": "loodgieter",
}


class TestDraftGenerator(unittest.TestCase):
    def test_universal_template_fills_register_placeholders(self):
        row, reason = render_record({**BASE, "naam": "Jan"})
        self.assertIsNone(reason)
        self.assertEqual(row["subject"], "Beveelt ChatGPT jouw bedrijf aan?")
        self.assertIn("Hallo Jan,", row["body"])
        self.assertIn("een loodgieter in Rotterdam", row["body"])
        self.assertNotIn("[naam]", row["body"])
        self.assertNotIn("[dienst]", row["body"])
        self.assertNotIn("[plaats]", row["body"])
        self.assertEqual(row["body"].count("Groet,\\nAndrew Baeten"), 1)

    def test_universal_fallback_without_proven_name_is_hallo(self):
        for name in (None, "", " ", "Onbewezen"):
            with self.subTest(name=name):
                row, reason = render_record({**BASE, "naam": name})
                self.assertIsNone(reason)
                self.assertTrue(row["body"].startswith("Hallo,\\n\\n"))

    def test_missing_required_field_fails_closed(self):
        for field in ("company", "email", "source_url", "plaats", "dienst"):
            for value in (None, "", " "):
                with self.subTest(field=field, value=value):
                    row, reason = render_record({**BASE, field: value})
                    self.assertIsNone(row)
                    self.assertIn(field, reason)

    def test_universal_body_is_the_only_template(self):
        self.assertEqual(BODY.count("[naam]"), 1)
        self.assertEqual(BODY.count("[dienst]"), 1)
        self.assertEqual(BODY.count("[plaats]"), 1)
        self.assertEqual(SUBJECT, "Beveelt ChatGPT jouw bedrijf aan?")
        self.assertNotIn("MAIN_VERSION", dir(__import__("draft_generator")))
        self.assertNotIn("RESTAURANT_VARIANT", dir(__import__("draft_generator")))


if __name__ == "__main__":
    unittest.main()
