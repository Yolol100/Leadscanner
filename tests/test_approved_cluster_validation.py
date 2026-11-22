"""Regression: synthetic cluster IDs must be one allowed digit; no network or Sheets."""
import unittest

from approved_handoff import STATUS, values


def fake_approved(cluster):
    number = str(cluster)
    return {
        "company": "Fictieve Schilderijzaak",
        "website": "https://example.org/",
        "email": "info@example.org",
        "source_url": "https://example.org/contact",
        "cluster": cluster,
        "branche_meervoud": "schilders",
        "greeting": "Hoi," if number.isdecimal() and int(number) >= 5 else "Goedendag,",
        "status": STATUS,
    }


class ClusterValidationRegression(unittest.TestCase):
    def test_six_allowed_single_digit_clusters(self):
        for cluster in "123456":
            with self.subTest(cluster=cluster):
                rows = values([fake_approved(cluster)], "123456")
                self.assertEqual(rows[1][5], cluster)

    def test_multi_digit_and_out_of_scope_clusters_block(self):
        for cluster in ("", "0", "7", "10", "11", "12", "21", "31", "123",
                        "56", "66", " 1", "1 ", "01", "6\n", "1;2"):
            with self.subTest(cluster=cluster):
                with self.assertRaisesRegex(RuntimeError, "approved_handoff_invalid_row"):
                    values([fake_approved(cluster)], "123456")

    def test_integer_clusters_are_backward_compatible(self):
        for cluster in range(1, 7):
            with self.subTest(cluster=cluster):
                rows = values([fake_approved(cluster)], "123456")
                self.assertEqual(rows[1][5], str(cluster))

    def test_fictional_record_never_triggers_private_write(self):
        rows = values([fake_approved("2")], "123456")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][3], "info@example.org")


if __name__ == "__main__":
    unittest.main()
