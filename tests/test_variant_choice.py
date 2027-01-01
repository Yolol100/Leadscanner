"""Fixture-only variant-selection tests. No real businesses, I/O or provider."""
import base64
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import unittest

import draft_preview
from variant_choice import Decision, FactReceipt, LeadTarget

NOW = datetime(2027, 1, 1, 8, 0, tzinfo=timezone.utc)
# Synthetic image bytes only to exercise the separate screenshot receipt.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jN1sAAAAASUVORK5CYII="
)
EXPECTED = {1: ("A", None), 2: ("B", None), 3: ("C", 6),
            4: ("D", None), 5: (None, None), 6: ("A", None),
            7: ("B", None), 8: (None, None), 9: (None, None),
            10: ("A", 8)}


def receipt(target, kind, **values):
    return FactReceipt(target.reference, kind, "https://evidence.invalid/" + kind,
                       NOW, True, True, values)


def fixture_target(row):
    return LeadTarget(str(row["id"]), row.get("bedrijfsnaam", "Bedrijf-Test"),
                      row.get("plaats", "Testplaats"),
                      row.get("dienst", "testbranche"), row["register_status"])


def fixture_receipts(row, target):
    """Translate the synthetic test data into mocked verified observations.

    This helper belongs to tests ONLY: raw factual fields and a screenshot
    text marker are not production evidence.
    """
    f = row.get("feiten", {})
    receipts = []
    if "website" in f:
        status = "CONFIRMED_ABSENT" if f["website"] is False else "FOUND"
        receipts.append(receipt(target, "website", status=status,
                                absence_confirmed=f["website"] is False))
    if "reviews_eigen" in f:
        similar = f.get("concurrent_zelfde_plaats_branche") is True
        receipts.append(receipt(
            target, "reviews", own_count=f["reviews_eigen"], own_rating=f["score_eigen"],
            competitor_name=f.get("concurrent", "Rivaal-Test"),
            competitor_count=f.get("reviews_concurrent"),
            competitor_place=target.place if similar else "Anders",
            competitor_branch=target.branch if similar else "anders",
            best_comparable_confirmed=similar))
    if "reviews_zonder_reactie_laatste" in f:
        receipts.append(receipt(target, "followup", public_visible_verified=True,
                                unanswered_count=f["reviews_zonder_reactie_laatste"]))
    defect = None
    if "defect" in f and f.get("bewijs") == "screenshot in testdata":
        defect = receipt(target, "defect", description=f["defect"],
                         functional_defect_observed=True, observer_verified=True,
                         screenshot_mime="image/png", screenshot_bytes=PNG,
                         screenshot_sha256=sha256(PNG).hexdigest())
    return tuple(receipts), defect


def exercise_fixture(row):
    target = fixture_target(row)
    receipts, defect = fixture_receipts(row, target)
    calls = []
    def read_facts(requested):
        calls.append(requested)
        return receipts
    choice = draft_preview.choose_evidence_variant(
        target, read_facts=read_facts, defect_receipt=defect, now=NOW)
    return choice, calls


def _a(own, rating, competitor, similar=True, **extra):
    return dict(reviews_eigen=own, score_eigen=rating,
                concurrent="Rivaal-Test", concurrent_zelfde_plaats_branche=similar,
                reviews_concurrent=competitor, **extra)


# Privacy-minimized equivalents of the 10 supplied testleads.json scenarios.
# The supplied original file is independently tested against exercise_fixture.
SYNTHETIC_ROWS = [
    (1, _a(23, 4.9, 312), "nieuw"),
    (2, {"website": False}, "nieuw"),
    (3, {"reviews_zonder_reactie_laatste": 6}, "nieuw"),
    (4, {"defect": "synthetische kapotte knop", "bewijs": "screenshot in testdata"}, "nieuw"),
    (5, {}, "nieuw"),
    (6, _a(41, 4.8, 205), "nieuw"),
    (7, dict(_a(18, 5.0, 240), website=False), "nieuw"),
    (8, _a(29, 4.6, 380, False), "nieuw"),
    (9, _a(52, 4.9, 264), "al benaderd/verstuurd"),
    (10, dict(_a(37, 4.7, 289), reviews_zonder_reactie_laatste=8), "nieuw"),
]


class VariantChoiceTests(unittest.TestCase):
    def test_all_ten_scenarios(self):
        for i, facts, status in SYNTHETIC_ROWS:
            with self.subTest(scenario=i):
                result, calls = exercise_fixture({
                    "id": i, "feiten": facts, "register_status": status,
                    "naam": None if i == 6 else "Voorbeeld-Test",
                })
                self.assertEqual((result.variant, result.unanswered_reviews), EXPECTED[i])
                self.assertEqual(len(calls), 0 if i == 9 else 1)

    def setUp(self):
        self.lead = LeadTarget("test-1", "Bedrijf-Test", "Testplaats", "testbranche", "nieuw")

    def choose(self, *receipts, defect=None):
        return draft_preview.choose_evidence_variant(
            self.lead, read_facts=lambda target: tuple(receipts),
            defect_receipt=defect, now=NOW)

    def reviews(self, **override):
        values = dict(own_count=39, own_rating=4.5, competitor_name="Rivaal-Test",
                      competitor_count=100, competitor_place=self.lead.place,
                      competitor_branch=self.lead.branch, best_comparable_confirmed=True)
        values.update(override)
        return receipt(self.lead, "reviews", **values)

    def test_strict_gap_boundary_and_rating(self):
        self.assertEqual(self.choose(self.reviews()).variant, "A")
        for values in (dict(own_count=40), dict(own_rating=4.49),
                       dict(competitor_count=0), dict(own_count=True),
                       dict(own_rating=float("nan"))):
            with self.subTest(values=values):
                self.assertIsNone(self.choose(self.reviews(**values)).variant)

    def test_exact_place_branch_and_best_competitor(self):
        for values in (dict(competitor_place="Andere plaats"),
                       dict(competitor_branch="andere branche"),
                       dict(best_comparable_confirmed=False),
                       dict(competitor_name=self.lead.company)):
            with self.subTest(values=values):
                self.assertIsNone(self.choose(self.reviews(**values)).variant)

    def test_website_absence_needs_positive_receipt(self):
        for status in ("NOT_FOUND", "UNKNOWN", "NOT_RUN", "FOUND"):
            self.assertIsNone(self.choose(receipt(self.lead, "website", status=status)).variant)
        claimed = receipt(self.lead, "website", status="CONFIRMED_ABSENT", absence_confirmed=True)
        self.assertEqual(self.choose(claimed, self.reviews()).variant, "B")
        self.assertIsNone(self.choose(replace(claimed, checked_at=NOW-timedelta(hours=25))).variant)
        self.assertIsNone(self.choose(replace(claimed, checked_at=NOW+timedelta(seconds=1))).variant)
        self.assertIsNone(self.choose(replace(claimed, source_authorized=False)).variant)
        self.assertIsNone(self.choose(replace(claimed, exact_match=False)).variant)
        self.assertIsNone(self.choose(replace(claimed, reference="another-lead")).variant)
        self.assertIsNone(self.choose(claimed, receipt(
            self.lead, "website", status="FOUND")).variant)

    def test_defect_requires_separate_manual_image_receipt(self):
        f = {"defect": "synthetisch defect", "bewijs": "screenshot in testdata"}
        _, defect = fixture_receipts({"feiten": f}, self.lead)
        self.assertEqual(self.choose(self.reviews(), defect=defect).variant, "D")
        self.assertEqual(self.choose(receipt(self.lead, "website",
                                            status="CONFIRMED_ABSENT",
                                            absence_confirmed=True),
                                     defect=defect).variant, "B")
        self.assertIsNone(self.choose(defect).variant)
        for override in (dict(screenshot_bytes="screenshot in testdata"),
                         dict(screenshot_sha256="not-matching"),
                         dict(observer_verified=False),
                         dict(functional_defect_observed=False)):
            with self.subTest(override=override):
                invalid = replace(defect, values=dict(defect.values, **override))
                self.assertIsNone(self.choose(defect=invalid).variant)

    def test_followup_requires_verified_positive_count(self):
        for values in (dict(public_visible_verified=False, unanswered_count=4),
                       dict(public_visible_verified=True, unanswered_count=0),
                       dict(public_visible_verified=True, unanswered_count=None),
                       dict(public_visible_verified=True, unanswered_count=True)):
            self.assertIsNone(self.choose(receipt(self.lead, "followup", **values)).variant)

    def test_other_visible_followup_receipt(self):
        proof = receipt(self.lead, "followup", public_visible_verified=True,
                        followup_fact_observed=True, description="synthetisch openbaar feit")
        result = self.choose(proof)
        self.assertEqual(result.variant, "C")
        self.assertEqual(result.followup_description, "synthetisch openbaar feit")
        self.assertIsNone(self.choose(replace(
            proof, values=dict(proof.values, followup_fact_observed=False))).variant)

    def test_provider_not_configured_error_or_malformed(self):
        self.assertEqual(draft_preview.choose_evidence_variant(self.lead, now=NOW),
                         Decision(None, "BLOCKED_PROVIDER"))
        calls = []
        def fail(target):
            calls.append(target)
            raise TimeoutError()
        result = draft_preview.choose_evidence_variant(self.lead, read_facts=fail, now=NOW)
        self.assertEqual(result, Decision(None, "PROVIDER_ERROR"))
        self.assertEqual(calls, [self.lead])
        result = draft_preview.choose_evidence_variant(
            self.lead, read_facts=lambda target: {"website": False}, now=NOW)
        self.assertEqual(result, Decision(None, "INVALID_PROVIDER_RECEIPTS"))

    def test_suppression_and_missing_identity_before_lookup(self):
        def must_not_call(target):
            self.fail("provider called before gate")
        for changed in (replace(self.lead, register_status=""),
                        replace(self.lead, register_status="al benaderd/verstuurd"),
                        replace(self.lead, place="")):
            self.assertIsNone(draft_preview.choose_evidence_variant(
                changed, read_facts=must_not_call, now=NOW).variant)


if __name__ == "__main__":
    unittest.main()
