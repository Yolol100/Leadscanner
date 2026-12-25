import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from draft_generator import (  # noqa: E402
    BODY_A,
    BODY_B,
    SUBJECT,
    render_record,
    variant_for_draft_order,
)

BASE = {
    "company": "Loodgietersbedrijf Voorbeeld",
    "email": "info@voorbeeld.nl",
    "source_url": "https://voorbeeld.nl/contact",
    "plaats": "Rotterdam",
    "dienst": "loodgieter",
}

EXPECTED_VARIANT_A = """Hallo Jan,

Ik vroeg ChatGPT naar een loodgieter in Rotterdam, en ik zag dat je helaas niet in de lijst voorkwam. Steeds meer mensen laten AI bepalen bij welk bedrijf ze uitkomen. Als je daar niet zichtbaar bent, loop je ongemerkt echte aanvragen mis.

Net als Google heeft ChatGPT daarom bedrijfsprofielen. Je kunt het jouwe claimen en zelf beheren. Daarmee zie je hoe vaak je bedrijf wordt genoemd en of je gegevens nog kloppen. Later kun je er zelfs je aanbod of een eigen assistent aan koppelen.

Zal ik checken of jouw bedrijf hiervoor in aanmerking komt?

Groet,
Andrew Baeten"""


class TestDraftGenerator(unittest.TestCase):
    def test_variant_a_renders_exact_corrected_body(self):
        row, reason = render_record({**BASE, "naam": "Jan"}, variant="A")
        self.assertIsNone(reason)
        self.assertEqual(row["subject"], SUBJECT)
        self.assertEqual(row["body"], EXPECTED_VARIANT_A)
        self.assertEqual(row["variant"], "A")
        self.assertNotIn("[naam]", row["body"])
        self.assertNotIn("[dienst]", row["body"])
        self.assertNotIn("[plaats]", row["body"])
        self.assertNotIn("Dan pas ik dat voor je aan.", row["body"])

    def test_variant_b_renders_company_and_name_fallback_unchanged(self):
        row, reason = render_record({**BASE, "naam": None}, variant="B")
        self.assertIsNone(reason)
        self.assertEqual(row["subject"], SUBJECT)
        self.assertTrue(row["body"].startswith("Hallo,\n\n"))
        self.assertIn(
            "ChatGPT heeft nu bedrijfsprofielen, net als Google — en bijna geen enkel bedrijf heeft het zijne al geclaimd.",
            row["body"],
        )
        self.assertIn(
            "of dat bij Loodgietersbedrijf Voorbeeld al zo is",
            row["body"],
        )
        self.assertNotIn("[bedrijfsnaam]", row["body"])
        self.assertNotIn("[naam]", row["body"])

    def test_split_boundary_for_717_drafts(self):
        self.assertEqual(variant_for_draft_order(1, 717), "A")
        self.assertEqual(variant_for_draft_order(358, 717), "A")
        self.assertEqual(variant_for_draft_order(359, 717), "B")
        self.assertEqual(variant_for_draft_order(717, 717), "B")

    def test_even_split_uses_first_half_for_a(self):
        self.assertEqual(variant_for_draft_order(2, 4), "A")
        self.assertEqual(variant_for_draft_order(3, 4), "B")

    def test_shared_subject_is_used_by_both_variants(self):
        for variant in ("A", "B"):
            with self.subTest(variant=variant):
                row, reason = render_record(BASE, variant=variant)
                self.assertIsNone(reason)
                self.assertEqual(row["subject"], "Heb je je bedrijf al geclaimd in ChatGPT?")

    def test_missing_required_field_fails_closed(self):
        for field in ("company", "email", "source_url", "plaats", "dienst"):
            for value in (None, "", " "):
                with self.subTest(field=field, value=value):
                    row, reason = render_record({**BASE, field: value})
                    self.assertIsNone(row)
                    self.assertIn(field, reason)

    def test_variant_b_template_is_unchanged(self):
        self.assertIn("[bedrijfsnaam]", BODY_B)
        self.assertIn("kosteloos en vrijblijvend", BODY_B)
        self.assertNotIn("helaas", BODY_B)

    def test_variant_a_template_has_corrected_wording(self):
        self.assertIn("helaas niet in de lijst voorkwam.", BODY_A)
        self.assertNotIn("Dan pas ik dat voor je aan.", BODY_A)
        self.assertEqual(SUBJECT, "Heb je je bedrijf al geclaimd in ChatGPT?")


if __name__ == "__main__":
    unittest.main()
