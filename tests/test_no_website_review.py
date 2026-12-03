"""Synthetic, no-network checks of the private no-website review handoff."""
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch, Mock

from dedupe_preflight import candidate_identity
from no_website_priority import HEADERS, STATUS, SOURCE
from no_website_review import (
    prepare_review, classify_review, load_private_review, main, ReviewTask,
)

NOW = datetime(2026, 1, 20, 12, tzinfo=timezone.utc)


def registry(*extra):
    return [{"identity": candidate_identity({"company": n}), "status": "sent", "row_number": i}
            for i, n in enumerate(("Unused fixture A", "Unused fixture B"), 2)] + list(extra)


def hint(place="a1", name="Fixture Painter", locality="Delft", run="123"):
    return [run, place, name, locality, "schilders", SOURCE, STATUS, NOW.isoformat()]


def observation(kind, url, **flags):
    return {"kind": kind, "url": url, "source_authorized": True,
            "page_checked": True, "exact_match": True, **flags}


class NoWebsiteReviewTests(TestCase):
    def setUp(self):
        self.reg = registry()
        self.task = prepare_review([list(HEADERS), hint()], self.reg, "123")[0][0]

    def receipt(self, *items, **fields):
        return {"reference": self.task.reference, "checked_at": NOW.isoformat(),
                "completed_queries": [1, 2], "observations": list(items), **fields}

    def classify(self, *items, **fields):
        return classify_review(self.task, self.receipt(*items, **fields), self.reg, now=NOW)

    def test_exact_bounded_handoff_and_current_suppression(self):
        blocked = {"identity": candidate_identity({"lead_id": "b2"}), "status": "sent", "row_number": 4}
        rows = [list(HEADERS), hint(), hint("b2", "Fixture B"),
                hint("c3", "Another fixture", run="122")]
        tasks, stats = prepare_review(rows, registry(blocked), "123")
        self.assertEqual(stats, {"hints": 2, "suppressed": 1, "ready": 1})
        self.assertEqual(tasks[0].row, 2)
        self.assertEqual([q["id"] for q in tasks[0].private_handoff()["queries"]], [1, 2])
        self.assertEqual(tasks[0].private_handoff()["status"], "NOT_RUN")

    def test_incomplete_registry_bad_run_duplicate_and_oversized_fail_closed(self):
        for rows, reg, rid in [
            ([list(HEADERS), hint()], [], "123"),
            ([list(HEADERS), hint()], self.reg, "124"),
            ([["wrong"], hint()], self.reg, "123"),
            ([list(HEADERS), hint(), hint()], self.reg, "123"),
            ([list(HEADERS), hint(), hint("b2")], self.reg, "123"),
            ([list(HEADERS)] + [hint(str(i), f"Fixture {i}") for i in range(26)], self.reg, "123"),
        ]:
            with self.subTest(rid=rid), self.assertRaises(ValueError):
                prepare_review(rows, reg, rid)

    def test_own_website_positive_only_reviewer_evidence(self):
        got = self.classify(observation("official_site", "https://example.invalid/contact"),
                            observation("social", "https://facebook.com/fixture"))
        self.assertEqual(got["website_status"], "FOUND")
        self.assertEqual(got["classification"], "OFFICIAL_SITE_REVIEWED")
        self.assertEqual(got["evidence_mode"], "REVIEWER_SUPPLIED")
        self.assertFalse(got["lead_approved"])
        self.assertFalse(got["confirmed_absence"])
        self.assertEqual(got["sales_opportunity"], "NIET_BEWEZEN")

    def test_social_platform_directory_are_separate_bounded_search_outcomes(self):
        for items, expected in [
            ([observation("social", "https://facebook.com/fixture")], "THIRD_PARTY_ONLY"),
            ([observation("platform", "https://booking.com/fixture")], "THIRD_PARTY_ONLY"),
            ([observation("directory", "https://telefoonboek.nl/fixture")], "DIRECTORY_ONLY"),
        ]:
            with self.subTest(expected=expected):
                got = self.classify(*items)
                self.assertEqual(got["classification"], expected)
                self.assertEqual(got["website_status"], "NOT_FOUND")
                self.assertFalse(got["confirmed_absence"])
                self.assertFalse(got["lead_approved"])

    def test_empty_search_ambiguous_snippet_or_partial_search_is_unknown(self):
        for got in [
            self.classify(),
            self.classify(observation("official_site", "https://example.invalid", exact_match=False)),
            self.classify(observation("official_site", "https://example.invalid", page_checked=False)),
            self.classify(observation("official_site", "https://example.invalid", source_authorized=False)),
            self.classify(observation("directory", "https://directory.invalid"), completed_queries=[1]),
            self.classify(observation("other", "https://example.invalid")),
        ]:
            self.assertEqual(got["website_status"], "UNKNOWN")

    def test_known_platform_mislabeled_as_own_site_is_unknown(self):
        for u in ("https://m.facebook.com/fixture", "https://booking.com/fixture",
                  "https://www.google.nl/maps/place/fixture", "https://thuisbezorgd.nl/fixture"):
            self.assertEqual(self.classify(observation("official_site", u))["website_status"], "UNKNOWN")

    def test_conflicting_official_domains_and_malformed_urls(self):
        got = self.classify(observation("official_site", "https://a.invalid"),
                            observation("official_site", "https://b.invalid"))
        self.assertEqual(got["classification"], "CONFLICTING_OFFICIAL_SITES")
        for u in ("http://127.0.0.1", "file:///tmp/data", "https://user:pass@example.invalid",
                  "http://localhost", "https://secret.internal", "https://example.invalid:12345"):
            with self.assertRaises(ValueError):
                self.classify(observation("official_site", u))

    def test_domain_suppression_rechecked_after_search(self):
        blocked = {"identity": candidate_identity({"website": "https://old.invalid"}),
                   "row_number": 4, "status": "sent"}
        got = classify_review(self.task,
                              self.receipt(observation("official_site", "https://www.old.invalid")),
                              registry(blocked), now=NOW)
        self.assertEqual(got["classification"], "SUPPRESSED")
        self.assertEqual(got["website_status"], "NOT_RUN")

    def test_receipt_binding_freshness_query_scope_and_flags(self):
        for fields in ({"reference": "other"}, {"checked_at": (NOW - timedelta(days=2)).isoformat()},
                       {"checked_at": (NOW + timedelta(seconds=1)).isoformat()},
                       {"completed_queries": [1, 1]}, {"completed_queries": [True, 2]},
                       {"observations": [observation("official_site", "https://a.invalid", exact_match="yes")]}):
            with self.assertRaises(ValueError):
                self.classify(**fields)
        self.assertEqual(classify_review(self.task, None, self.reg)["website_status"], "NOT_RUN")

    def test_private_loader_uses_existing_verified_gate_and_read_only_queue(self):
        session = Mock()
        history = [["header"], ["123", "Verified fixture", "https://verified.invalid",
                                "info@verified.invalid", "https://verified.invalid/contact",
                                "verified_lead", "", NOW.isoformat()]]
        with patch("approved_handoff._read_history", return_value=history), \
             patch("fast_website_evidence._read", return_value=[["proof"]]), \
             patch("no_website_review.verify_private_batch", return_value=10) as verify, \
             patch("no_website_priority._read", return_value=[list(HEADERS), hint()]), \
             patch("registry_readonly.load_discovery_suppressions", return_value=self.reg) as suppress:
            _, _, summary = load_private_review("123", 10, session=session)
            verify.assert_called_once()
            suppress.assert_called_once_with(session=session)
            self.assertEqual(summary["ready"], 1)
            session.post.assert_not_called()

    def test_standalone_hint_review_reuses_suppression_without_verified_batch(self):
        session = Mock()
        with patch("approved_handoff._read_history") as history, \
             patch("registry_readonly.load_discovery_suppressions", return_value=self.reg) as suppress, \
             patch("no_website_priority._read", return_value=[list(HEADERS), hint()]):
            _, _, summary = load_private_review("123", session=session)
            self.assertEqual(summary["ready"], 1)
            history.assert_not_called()
            suppress.assert_called_once_with(session=session)
            session.post.assert_not_called()

    def test_unverified_batch_does_not_read_hints(self):
        with patch("approved_handoff._read_history", return_value=[]), \
             patch("fast_website_evidence._read", return_value=[]), \
             patch("no_website_review.verify_private_batch", return_value=9), \
             patch("no_website_priority._read") as read:
            with self.assertRaises(RuntimeError):
                load_private_review("123", 10, session=Mock())
            read.assert_not_called()

    def test_ci_never_runs_private_review(self):
        with patch.dict("os.environ", {"CI": "true"}), patch("no_website_review.load_private_review") as load, \
             patch("builtins.print"):
            self.assertEqual(main(["--run-id", "123", "--goal", "10"]), 1)
            load.assert_not_called()
