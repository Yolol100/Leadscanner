"""Only synthetic snapshots, no provider, private data, or register access."""
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import draft_preview
from snapshot_evidence import VerifiedRow, row_digest, snapshot_reader
from variant_choice import FactReceipt, LeadTarget

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)


class SnapshotEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.target = LeadTarget("fixture-stable-id", "Fixture", "Place", "Branch", "nieuw")
        self.row = {
            "draftqueue_row": 2, "company": "Fixture", "place": "Place",
            "branch": "Branch", "own_rating": 4.7, "own_user_rating_count": 20,
            "website_uri": None, "business_status": "OPERATIONAL",
            "found_via": "branche",
            "best_competitor": {
                "name": "Fixture rival", "user_rating_count": 100,
                "rating": 4.6, "formatted_address": "Fixture address",
            },
            "calls": 1, "branch_results_count": 3,
            "checked_at": NOW.isoformat(), "status": "verwerkt",
        }
        self.snapshot = {"proef": "synthetic", "date": "2027-01-01",
                         "total_calls": 1, "leads": [self.row],
                         "notitie_stopregel": "fixture"}

    def receipt(self, kind="reviews", **override):
        values = dict(own_count=20, own_rating=4.7,
                      competitor_name="Fixture rival", competitor_count=100,
                      competitor_place="Place", competitor_branch="Branch",
                      best_comparable_confirmed=True) if kind == "reviews" else {}
        values.update(override)
        return FactReceipt(self.target.reference, kind, "https://fixture.invalid/review",
                           NOW, True, True, values)

    def binding(self, *receipts):
        return VerifiedRow(2, self.target, row_digest(self.row), receipts)

    def decide(self, bindings=(), target=None):
        return draft_preview.choose_evidence_variant(
            target or self.target, read_facts=snapshot_reader(
                self.snapshot, bindings, now=NOW), now=NOW)

    def test_raw_schema_cannot_prove_anything(self):
        self.assertIsNone(self.decide().variant)
        self.row["source_authorized"] = True
        self.row["exact_match"] = True
        self.row["source_url"] = "https://fixture.invalid/"
        self.assertIsNone(self.decide().variant)

    def test_independent_receipt_and_exact_binding(self):
        self.assertEqual(self.decide((self.binding(self.receipt()),)).variant, "A")
        self.assertIsNone(self.decide((self.binding(self.receipt(competitor_place="Other")),)).variant)
        self.assertIsNone(self.decide((self.binding(self.receipt(competitor_branch="Other")),)).variant)
        self.assertIsNone(self.decide((self.binding(self.receipt(best_comparable_confirmed=False)),)).variant)

    def test_absence_independent_and_no_conflicting_website(self):
        review = self.receipt("website", status="CONFIRMED_ABSENT", absence_confirmed=True)
        self.assertEqual(self.decide((self.binding(review),)).variant, "B")
        self.assertIsNone(self.decide((self.binding(self.receipt("website", status="NOT_FOUND")),)).variant)
        self.row["website_uri"] = "https://fixture.invalid/"
        self.assertIsNone(self.decide((self.binding(review),)).variant)
        self.assertIsNone(self.decide((self.binding(self.receipt("website", status="FOUND")),)).variant)

    def test_no_followup_or_defect_fabricated(self):
        for kind in ("followup", "defect"):
            review = self.receipt(kind, public_visible_verified=True, unanswered_count=8)
            self.assertIsNone(self.decide((self.binding(review),)).variant)

    def test_mutated_or_wrong_binding(self):
        bound = self.binding(self.receipt())
        self.row["own_rating"] = 4.8
        self.assertIsNone(self.decide((bound,)).variant)
        self.assertIsNone(self.decide((self.binding(self.receipt()),)).variant)
        self.row["own_rating"] = 4.7
        for target in (replace(self.target, reference="different"),
                       replace(self.target, company="Other"),
                       replace(self.target, place="Other"),
                       replace(self.target, branch="Other"),
                       replace(self.target, register_status="al benaderd/verstuurd")):
            self.assertIsNone(self.decide((bound,), target=target).variant)

    def test_fresh_and_authorized_exact_match_required(self):
        valid = self.receipt()
        for receipt in (replace(valid, checked_at=NOW-timedelta(hours=25)),
                        replace(valid, checked_at=NOW+timedelta(seconds=1)),
                        replace(valid, reference="other"),
                        replace(valid, source_authorized=False),
                        replace(valid, exact_match=False)):
            self.assertIsNone(self.decide((self.binding(receipt),)).variant)
        self.row["checked_at"] = (NOW-timedelta(hours=25)).isoformat()
        self.assertIsNone(self.decide((self.binding(valid),)).variant)
        self.row["checked_at"] = "2027-01-01T12:00:00"
        self.assertIsNone(self.decide((self.binding(valid),)).variant)

    def test_duplicates_block(self):
        receipt = self.receipt()
        bound = self.binding(receipt)
        self.assertIsNone(self.decide((self.binding(receipt, receipt),)).variant)
        with self.assertRaisesRegex(ValueError, "duplicate_review"):
            self.decide((bound, bound))
        self.snapshot["leads"].append(self.row.copy())
        with self.assertRaisesRegex(ValueError, "duplicate_snapshot"):
            self.decide((bound,))

    def test_closed_or_unknown_and_invalid_count_not_accepted(self):
        for status in ("CLOSED_PERMANENTLY", "CLOSED_TEMPORARILY", None):
            self.row["business_status"] = status
            self.assertIsNone(self.decide((self.binding(self.receipt()),)).variant)
        self.row["business_status"] = "OPERATIONAL"
        self.row["own_user_rating_count"] = True
        self.assertIsNone(self.decide((self.binding(self.receipt(own_count=True)),)).variant)


if __name__ == "__main__":
    unittest.main()
