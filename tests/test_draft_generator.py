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


class TestDraftGenerator(unittest.TestCase):
    def test_chatgpt_vorm_met_naam(self):
        row, reden = render_record({**BASE, "naam": "J. Voorbeeld",
                                    "chatgpt_check_outcome": "niet genoemd",
                                    "chatgpt_check_date": "2026-12-22"})
        self.assertIsNone(reden)
        self.assertIn("Goedendag J. Voorbeeld,", row["body"])
        self.assertIn(
            "Ik vroeg ChatGPT op 2026-12-22 om een goede loodgieter in Rotterdam. "
            "In dat antwoord werden andere bedrijven genoemd, maar "
            "Loodgietersbedrijf Voorbeeld niet.", row["body"])
        self.assertEqual(row["subject"],
                         "ChatGPT-profiel van Loodgietersbedrijf Voorbeeld")
        for col in ("draft_id", "created_at", "company", "email",
                    "source_url", "subject", "body"):
            self.assertIn(col, row)

    def test_website_observatie_zonder_naam(self):
        row, reden = render_record({**BASE,
                                    "observatie": "op uw website staat nog het oude adres",
                                    "observatie_bron": "https://voorbeeld.nl/contact"})
        self.assertIsNone(reden)
        self.assertTrue(row["body"].startswith("Goedendag,\n"))

    def test_geen_observatie_geen_concept(self):
        row, reden = render_record(dict(BASE))
        self.assertIsNone(row)
        self.assertIn("geen echte observatie", reden)

    def test_observatie_zonder_bron_geweigerd(self):
        row, reden = render_record({**BASE, "observatie": "iets klopt niet"})
        self.assertIsNone(row)
        self.assertIn("zonder bron", reden)

    def test_chatgpt_controle_zonder_datum_geweigerd(self):
        row, reden = render_record({**BASE,
                                    "chatgpt_check_outcome": "niet genoemd"})
        self.assertIsNone(row)
        self.assertIn("zonder datum", reden)

    def test_verplicht_veld_ontbreekt(self):
        record = dict(BASE)
        del record["email"]
        row, reden = render_record(record)
        self.assertIsNone(row)
        self.assertIn("email", reden)


if __name__ == "__main__":
    unittest.main()
