"""Pure synthetic review fixtures; no provider, recipient output or queue mutation."""
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch
import base64
import copy

import draft_generator as gen
import draft_preview as preview
from draft_queue_schema import DRAFT_QUEUE_HEADERS
from variant_choice import LeadTarget, FactReceipt

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
TARGET = LeadTarget("fixture-target", "Voorbeeld", "Testplaats", "kappers", "nieuw")
RECORD = {"reference": TARGET.reference, "company": TARGET.company,
          "email": "fixture@example.invalid", "source_url": "https://example.invalid",
          "plaats": TARGET.place, "branch": TARGET.branch, "dienst": "kapper"}
QUEUE = (tuple(DRAFT_QUEUE_HEADERS),) + tuple(
    ("draft-" + f"{i:032x}", "2027-01-01T11:00:00Z", f"Sentinel {i}",
     f"old{i}@example.invalid", f"https://old{i}.invalid",
     f"Subject {i}", f"Body {i}\nNo changes", "A")
    for i in range(141))
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jN1sAAAAASUVORK5CYII=")


def receipt(kind, **facts):
    return FactReceipt(TARGET.reference, kind, "https://evidence.invalid/" + kind,
                       NOW, True, True, facts)


def eligibility(**changes):
    values = dict(identity_verified=True, suppression_complete=True,
                  suppressed=False, already_drafted=False, legal_basis_reviewed=True,
                  recipient=RECORD["email"], service_label=RECORD["dienst"],
                  legal_basis="prior_consent", legal_basis_evidence="fixture-review",
                  optout_mechanism_ready=True, consent_recorded_at=NOW.isoformat(),
                  consent_evidence="fixture-consent")
    values.update(changes)
    return receipt("review_eligibility", **values)


def reviews(**changes):
    values = dict(own_count=23, own_rating=4.9, competitor_count=312,
                  competitor_name="Andere Salon", competitor_place=TARGET.place,
                  competitor_branch=TARGET.branch, best_comparable_confirmed=True)
    values.update(changes)
    return receipt("reviews", **values)


def absence(**changes):
    values = dict(status="CONFIRMED_ABSENT", absence_confirmed=True,
                  sketch_verified=True, sketch_evidence="fixture-sketch",
                  listing_without_application_button_verified=True)
    values.update(changes)
    return receipt("website", **values)


def defect(**changes):
    values = dict(description="de aanvraagknop reageert niet", observer_verified=True,
                  functional_defect_observed=True, screenshot_mime="image/png",
                  screenshot_bytes=PNG, screenshot_sha256=sha256(PNG).hexdigest(),
                  mobile_observed=True, mobile_application_button_defect=True)
    values.update(changes)
    return receipt("defect", **values)


class ReviewTextTests(TestCase):
    def render(self, *facts, **changes):
        args = dict(target=TARGET, receipts=tuple(facts), queue_snapshot=QUEUE,
                    eligibility_receipt=eligibility(), now=NOW)
        args.update(changes)
        return preview.preview_one(RECORD, **args)

    def test_exact_a_and_no_unsupported_second_gap(self):
        row, why = self.render(reviews())
        self.assertIsNone(why)
        self.assertEqual(row["subject"], "Je reviews in Testplaats")
        self.assertEqual(row["body"], """Hallo,

Ik keek naar een kapper in Testplaats en Voorbeeld viel me op: 23 reviews met 4,9 sterren — terwijl Andere Salon er 312 heeft.

In een video van 2 minuten laat ik je zien wat het verschil is en hoe je het gat dicht. Die neem ik pas voor je op zodra je hem wilt zien. Kosteloos, en je hoeft je nergens voor aan te melden. Mag ik hem je sturen?

Groet,
Andrew Baeten""")
        self.assertTrue(row["review_only"])
        self.assertFalse(row["send_allowed"])
        self.assertNotIn("email", row)
        self.assertNotIn("draft_id", row)

    def test_optional_a_gap_requires_latest_verified(self):
        f = dict(public_visible_verified=True, unanswered_count=8)
        row, _ = self.render(reviews(), receipt("followup", **f))
        self.assertNotIn("laatste", row["body"])
        row, _ = self.render(reviews(), receipt("followup", latest_reviews_verified=True, **f))
        self.assertIn("En op je laatste 8 reviews staat nog geen reactie.", row["body"])

    def test_b_exact_and_sketch_gate(self):
        row, why = self.render(absence(), reviews())
        self.assertIsNone(why)
        self.assertEqual(row["subject"], "Een website voor Voorbeeld?")
        self.assertEqual(row["body"], """Hallo,

Ik zocht een kapper in Testplaats en zag dat Voorbeeld geen website heeft. Klanten die je zoeken, vinden dan alleen je vermelding — zonder knop om direct een aanvraag te doen.

Ik heb alvast een voorbeeld gemaakt van hoe je homepage eruit kan zien, mét zo'n aanvraagknop. Antwoord met "JA" en ik stuur je de link.

Groet,
Andrew Baeten""")
        self.assertEqual(self.render(absence(sketch_verified=False))[1],
                         "B_SKETCH_OR_LISTING_PROOF_MISSING")
        self.assertIsNone(self.render(absence(status="NOT_FOUND"))[0])

    def test_c_exact_passive_fact(self):
        f = receipt("followup", public_visible_verified=True,
                    unanswered_count=6, latest_reviews_verified=True, passive_observation=True)
        row, why = self.render(f)
        self.assertIsNone(why)
        self.assertEqual(row["subject"], "Eén ding dat opviel bij Voorbeeld")
        self.assertEqual(row["body"], """Hallo,

Ik keek naar Voorbeeld en zag één ding: je laatste 6 reviews hebben geen reactie.

In een korte video laat ik zien wat een klant dan doet — en hoe je dit oplost. Mag ik hem je sturen?

Groet,
Andrew Baeten""")
        f = replace(f, values=dict(f.values, passive_observation=False))
        self.assertIsNone(self.render(f)[0])

    def test_d_exact_mobile_proof_attachment_requirement(self):
        row, why = self.render(reviews(), defect_receipt=defect())
        self.assertIsNone(why)
        self.assertEqual(row["subject"], "Je aanvraagknop werkt niet op mobiel")
        self.assertEqual(row["body"], """Hallo,

Ik bekeek de site van Voorbeeld op mijn telefoon en liep hier tegenaan: de aanvraagknop reageert niet. De screenshot zit bij deze mail.

Zo kan een klant die je gevonden heeft, alsnog geen aanvraag doen. In een korte video laat ik zien waar het vastloopt en hoe je het herstelt. Mag ik hem je sturen?

Groet,
Andrew Baeten""")
        self.assertTrue(row["attachment_required"])
        self.assertFalse(row["send_allowed"])
        self.assertIsNone(self.render(defect_receipt=defect(mobile_observed=False))[0])
        self.assertIsNone(self.render(defect_receipt=defect(screenshot_sha256="wrong"))[0])

    def test_facts_fail_closed(self):
        for facts in ((), (reviews(own_rating=4.4),), (reviews(own_count=125),),
                      (reviews(competitor_place="Andere plaats"),),
                      (reviews(competitor_branch="anders"),),
                      (reviews(best_comparable_confirmed=False),),
                      (replace(reviews(), checked_at=NOW-timedelta(hours=25)),),
                      (reviews(), reviews())):
            with self.subTest(facts=len(facts)):
                self.assertIsNone(self.render(*facts)[0])

    def test_legal_identity_suppression_and_recipient_binding(self):
        for item in (None, eligibility(suppressed=True), eligibility(suppression_complete=False),
                     eligibility(already_drafted=True), eligibility(legal_basis_reviewed=False),
                     eligibility(legal_basis=""), eligibility(recipient="other@example.invalid"),
                     eligibility(consent_evidence=""), eligibility(optout_mechanism_ready=False),
                     replace(eligibility(), reference="another")):
            self.assertIsNone(self.render(reviews(), eligibility_receipt=item)[0])
        self.assertIsNone(self.render(reviews(), target=replace(TARGET, register_status="al benaderd/verstuurd"))[0])

    def test_141_existing_sentinel_rows_unchanged_and_duplicate_blocked(self):
        before = copy.deepcopy(QUEUE)
        for _ in range(2):
            row, why = self.render(reviews())
            self.assertIsNone(why)
            self.assertTrue(row["review_only"])
            self.assertEqual(QUEUE, before)
        record = dict(RECORD, email=QUEUE[1][3])
        e = eligibility(recipient=record["email"])
        self.assertEqual(preview.preview_one(record, target=TARGET, receipts=(reviews(),),
                         eligibility_receipt=e, queue_snapshot=QUEUE, now=NOW)[1],
                         "QUEUE_DUPLICATE_OR_SNAPSHOT_UNVERIFIED")
        self.assertIsNone(self.render(reviews(), queue_snapshot=None)[0])
        self.assertIsNone(self.render(reviews(), queue_snapshot=list(QUEUE))[0])
        self.assertEqual(QUEUE, before)

    def test_legacy_batch_fails_without_output(self):
        self.assertEqual(gen.render_record(RECORD, variant="A")[1], "LEGACY_ORDER_DISABLED")
        drafts, manual = preview.render_all([RECORD] * 141)
        self.assertEqual(drafts, [])
        self.assertEqual(len(manual), 141)
        self.assertTrue(all(m["company"] == "?" for m in manual))
        with patch("builtins.print"):
            self.assertEqual(gen.main(), 1)
