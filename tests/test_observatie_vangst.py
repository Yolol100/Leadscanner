"""No-network tests for the observation capture (observatie-vangst).

fast_website_evidence._extract_observatie lifts ONE literal sentence from
the company's own already-captured pages — a sentence in which the
business describes itself — and inspect_verified stores it as the lead
facts_json item with kind == "observatie". draft_preview then quotes it
verbatim as "uw website zegt: '<zin>'" instead of the bare-term
"uw website noemt <term>" rendering.
"""
import json
import re
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock
from urllib.parse import unquote

import fast_website_evidence as q
import draft_preview


def record():
    return {
        "record_key": "Approved:synthetic", "source_tab": "Approved",
        "source_row": "2", "source_sha256": "abc", "company": "Hovenier Amstel",
        "website": "https://voorbeeld.nl/", "email": "info@voorbeeld.nl",
        "branch": "hoveniers"
    }


def official_for(row):
    return {"email": row["email"], "branche_meervoud": row["branch"],
            "source_url": row["website"]}


HOME = "https://voorbeeld.nl/"
ABOUT = "https://voorbeeld.nl/over-ons"


class ExtractObservatieTests(unittest.TestCase):
    def test_plaats_plus_term_sentence_is_captured_literally(self):
        pages = [(HOME, "Welkom op onze website. "
                        "Als hovenier zijn wij al jaren werkzaam in "
                        "Rotterdam en omgeving. Bekijk onze projecten.")]
        excerpt, url = q._extract_observatie(pages, "Rotterdam", "hoveniers")
        self.assertEqual(
            excerpt,
            "Als hovenier zijn wij al jaren werkzaam in Rotterdam en "
            "omgeving.")
        self.assertEqual(url, HOME)

    def test_excerpt_is_literal_substring_of_normalized_text(self):
        raw = ("<p>Wij   zijn\nwerkzaam als hovenier in Rotterdam "
               "en omgeving.</p>")
        excerpt, _ = q._extract_observatie([(HOME, raw)], "Rotterdam",
                                           "hoveniers")
        plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw))
        self.assertEqual(excerpt,
                         "Wij zijn werkzaam als hovenier in Rotterdam "
                         "en omgeving.")
        self.assertIn(excerpt, plain)

    def test_multiword_plaats_matches_as_phrase(self):
        pages = [(HOME, "Onze hovenier is al jaren werkzaam in Bergen "
                        "op Zoom en omgeving.")]
        excerpt, _ = q._extract_observatie(pages, "Bergen op Zoom",
                                           "hoveniers")
        self.assertEqual(excerpt, pages[0][1])

    def test_phone_sentence_is_rejected_next_sentence_wins(self):
        for phone in ("06-12345678", "010 123 4567", "0612345678",
                      "+31 6 12345678"):
            with self.subTest(phone=phone):
                pages = [(HOME,
                          "Onze hovenier in Rotterdam is bereikbaar via "
                          + phone + " voor al uw tuinwerk. "
                          "Wij verzorgen tuinonderhoud in Rotterdam met "
                          "een vast en vertrouwd team.")]
                excerpt, _ = q._extract_observatie(
                    pages, "Rotterdam", "hoveniers")
                self.assertEqual(
                    excerpt,
                    "Wij verzorgen tuinonderhoud in Rotterdam met een "
                    "vast en vertrouwd team.")

    def test_postcode_sentence_is_rejected(self):
        pages = [(HOME, "Onze hovenier is gevestigd aan de Voorstraat "
                        "12, 1234 AB Rotterdam.")]
        self.assertEqual(
            q._extract_observatie(pages, "Rotterdam", "hoveniers"),
            ("", ""))

    def test_email_sentence_is_rejected(self):
        pages = [(HOME, "Mail onze hovenier in Rotterdam via "
                        "info@voorbeeld.nl voor een vrijblijvend advies.")]
        self.assertEqual(
            q._extract_observatie(pages, "Rotterdam", "hoveniers"),
            ("", ""))

    def test_too_short_and_too_long_are_rejected(self):
        short = [(HOME, "Hovenier in Rotterdam.")]
        self.assertEqual(
            q._extract_observatie(short, "Rotterdam", "hoveniers"),
            ("", ""))
        long_sentence = (
            "Als hovenier zijn wij al jaren werkzaam in Rotterdam en "
            "omgeving en verzorgen wij tuinen voor particulieren, "
            "bedrijven, scholen, zorginstellingen en gemeenten in de "
            "hele regio met een vast team van ervaren vakmensen.")
        self.assertGreater(len(long_sentence), 160)
        self.assertEqual(
            q._extract_observatie([(HOME, long_sentence)], "Rotterdam",
                                  "hoveniers"),
            ("", ""))

    def test_no_candidate_returns_empty(self):
        pages = [(HOME, "Welkom op onze website. Bekijk onze projecten "
                        "en lees meer over ons bedrijf en ons team.")]
        self.assertEqual(
            q._extract_observatie(pages, "Rotterdam", "hoveniers"),
            ("", ""))

    def test_meta_like_first_sentence_without_term_is_not_captured(self):
        pages = [(HOME, "Welkom op de website van Amstel "
                        "Groenvoorziening BV. "
                        "Als hovenier zijn wij al jaren werkzaam in "
                        "Rotterdam en omgeving.")]
        excerpt, _ = q._extract_observatie(pages, "Rotterdam", "hoveniers")
        self.assertEqual(
            excerpt,
            "Als hovenier zijn wij al jaren werkzaam in Rotterdam en "
            "omgeving.")
        only_meta = [(HOME, "Welkom op de website van Amstel "
                            "Groenvoorziening BV.")]
        self.assertEqual(
            q._extract_observatie(only_meta, "Rotterdam", "hoveniers"),
            ("", ""))

    def test_workarea_sentence_without_plaats_qualifies_via_class_b(self):
        pages = [(HOME, "Wij verzorgen vakkundig tuinonderhoud voor "
                        "particulieren en bedrijven.")]
        excerpt, url = q._extract_observatie(pages, "Rotterdam",
                                             "hoveniers")
        self.assertEqual(excerpt, pages[0][1])
        self.assertEqual(url, HOME)

    def test_class_a_beats_earlier_class_b_sentence(self):
        pages = [(HOME, "Wij verzorgen vakkundig tuinonderhoud voor "
                        "particulieren en bedrijven. "
                        "Als hovenier zijn wij al jaren werkzaam in "
                        "Rotterdam en omgeving.")]
        excerpt, _ = q._extract_observatie(pages, "Rotterdam", "hoveniers")
        self.assertEqual(
            excerpt,
            "Als hovenier zijn wij al jaren werkzaam in Rotterdam en "
            "omgeving.")

    def test_24_7_spoeddienst_does_not_trip_phone_rejection(self):
        pages = [(HOME, "Onze hovenier biedt een spoeddienst die 24/7 "
                        "bereikbaar is in de regio.")]
        excerpt, _ = q._extract_observatie(pages, "", "hoveniers")
        self.assertEqual(excerpt, pages[0][1])

    def test_first_matching_page_wins(self):
        pages = [(HOME, "Wij verzorgen vakkundig tuinonderhoud voor "
                        "particulieren en bedrijven."),
                 (ABOUT, "Ons tuinonderhoud wordt erkend vakkundig "
                         "uitgevoerd door eigen mensen.")]
        excerpt, url = q._extract_observatie(pages, "", "hoveniers")
        self.assertEqual(url, HOME)
        self.assertTrue(excerpt.startswith("Wij verzorgen"))


    def test_fragment_heading_with_place_and_term_is_captured(self):
        pages = [(HOME, "Over ons.\nHovenier in Rotterdam")]
        self.assertEqual(
            q._extract_observatie(pages, "Rotterdam", "hoveniers"),
            ("Hovenier in Rotterdam", HOME))

    def test_menu_fragments_are_rejected(self):
        diag = {}
        self.assertEqual(
            q._extract_observatie([(HOME, "Home | Contact | Menu")],
                                  "Rotterdam", "hoveniers", diag),
            ("", ""))
        self.assertEqual(diag["te_kort"], 4)

    def test_fragment_with_phone_is_rejected(self):
        diag = {}
        self.assertEqual(
            q._extract_observatie(
                [(HOME, "Als hovenier bel 010 123 4567 voor tuinonderhoud")],
                "Rotterdam", "hoveniers", diag),
            ("", ""))
        self.assertGreaterEqual(diag["contactgegeven"], 1)


class InspectVerifiedObservatieTests(unittest.TestCase):
    def test_observatie_becomes_lead_fact_and_detail_status(self):
        row = record()
        pages = [(HOME, "Hovenier Amstel. Bezoekadres Voorstraat 12 te "
                        "1234 AB Rotterdam. Als hovenier zijn wij al "
                        "jaren werkzaam in Rotterdam en omgeving.")]
        out = q.inspect_verified(row, official_for(row), pages)
        self.assertEqual(out["status"], "verified_with_detail")
        self.assertEqual(out["plaats"], "Rotterdam")
        facts = json.loads(out["facts_json"])
        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0]["kind"], "observatie")
        self.assertEqual(
            facts[0]["term"],
            "Als hovenier zijn wij al jaren werkzaam in Rotterdam en "
            "omgeving.")
        self.assertEqual(facts[0]["source_url"], HOME)

    def test_observatie_prepended_before_term_facts_within_cap(self):
        row = record()
        pages = [(HOME, "Hovenier Amstel 1234 AB Rotterdam. "
                        "Wij doen tuinonderhoud en tuinontwerp. "
                        "Als hovenier zijn wij al jaren werkzaam in "
                        "Rotterdam en omgeving.")]
        out = q.inspect_verified(row, official_for(row), pages)
        facts = json.loads(out["facts_json"])
        self.assertEqual(len(facts), 2)
        self.assertEqual(facts[0]["kind"], "observatie")
        self.assertIn(facts[1]["term"],
                      ("tuinonderhoud", "tuinontwerp"))

    def test_without_candidate_behaviour_is_unchanged(self):
        row = record()
        pages = [(HOME, "Hovenier Amstel in 5211 AB. "
                        "Wij staan voor u klaar.")]
        out = q.inspect_verified(row, official_for(row), pages)
        self.assertEqual(out["status"], "verified_activity_only")
        self.assertEqual(out["facts_json"], "[]")


APPROVED = {
    "run_id": "123", "company": "Voorbeeld BV",
    "website": "https://voorbeeld.nl", "email": "info@voorbeeld.nl",
    "source_url": "https://voorbeeld.nl/contact", "cluster": "1",
    "branche_meervoud": "loodgieters", "greeting": "Goedendag,",
    "status": "verified_website_and_email",
}
ZIN = "Wij zijn uw loodgieter in Rotterdam en omgeving."
EVIDENCE = {
    "record_key": "Approved:abc", "source_tab": "Approved",
    "source_row": "2", "source_sha256": "x", "company": "Voorbeeld BV",
    "website": "https://voorbeeld.nl", "email": "info@voorbeeld.nl",
    "branch": "loodgieters",
    "email_source_url": "https://voorbeeld.nl/contact",
    "feature_mentions_json": "[]",
    "checked_at": "2026-12-22T00:00:00+00:00",
    "status": "verified_with_detail", "reason": "ok",
    "plaats": "Rotterdam",
    "plaats_bron": "1234 AB Rotterdam | https://voorbeeld.nl",
}
SINGULAR = {"loodgieters": "loodgieter"}
OBS_FACT = {"term": ZIN, "source_url": "https://voorbeeld.nl/over-ons",
            "kind": "observatie"}
TERM_FACT = {"term": "loodgieterwerk", "excerpt": "...",
             "source_url": "https://voorbeeld.nl"}


class DraftPreviewObservatieTests(unittest.TestCase):
    def build(self, facts):
        evidence = dict(EVIDENCE, facts_json=json.dumps(facts))
        return draft_preview.build_records([APPROVED], [evidence],
                                           singular_map=SINGULAR)

    def test_observatie_fact_renders_zegt_quote_with_its_bron(self):
        records, manual = self.build([OBS_FACT, TERM_FACT])
        self.assertEqual(manual, [])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["observatie"],
                         "uw website zegt: '" + ZIN + "'")
        self.assertEqual(records[0]["observatie_bron"],
                         "https://voorbeeld.nl/over-ons")

    def test_observatie_fact_wins_even_when_not_first(self):
        records, _ = self.build([TERM_FACT, OBS_FACT])
        self.assertEqual(records[0]["observatie"],
                         "uw website zegt: '" + ZIN + "'")
        self.assertEqual(records[0]["observatie_bron"],
                         "https://voorbeeld.nl/over-ons")

    def test_term_only_fact_is_not_a_qualifying_observation(self):
        records, manual = self.build([TERM_FACT])
        self.assertEqual(records, [])
        self.assertEqual(len(manual), 1)
        self.assertIn("geen_feit_in_facts_json", manual[0]["redenen"])
        self.assertNotIn("observatie", manual[0]["record"])

    def test_observatie_fact_counts_as_fact_for_reasons(self):
        evidence = dict(EVIDENCE, plaats="", plaats_bron="",
                        facts_json=json.dumps([OBS_FACT]))
        _, manual = draft_preview.build_records(
            [APPROVED], [evidence], singular_map=SINGULAR)
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])
        self.assertNotIn("geen_feit_in_facts_json", manual[0]["redenen"])
        self.assertEqual(manual[0]["record"]["observatie"],
                         "uw website zegt: '" + ZIN + "'")


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def approved_values(*rows):
    return [list(q.APPROVED_COLUMNS)] + [list(row) for row in rows]


def approved_row(company, email, branch="hoveniers"):
    return ["1", company, "https://voorbeeld.nl/", email,
            "https://voorbeeld.nl/contact", "1", branch, "Goedendag,",
            "verified_website_and_email"]


def candidate_key(company, email):
    return "Approved:" + q._digest(
        [company, "https://voorbeeld.nl/", email])[:24]


def candidate_sha(company, email, branch="hoveniers"):
    return q._digest([company, "https://voorbeeld.nl/", email, branch])


def cache_row(company, email, facts_json):
    return [candidate_key(company, email), "Approved", "2",
            candidate_sha(company, email), company,
            "https://voorbeeld.nl/", email, "hoveniers",
            "https://voorbeeld.nl/contact", facts_json, "[]", now_iso(),
            "verified_with_detail", "confirmed", "Rotterdam",
            "1234 AB Rotterdam | https://voorbeeld.nl"]


class _Response:
    def __init__(self, payload=None, status=200):
        self.status_code = status
        self._payload = payload if payload is not None else {}

    def json(self):
        return self._payload


class SheetConn:
    """In-memory conn stub: Approved source + WebsiteEvidence tab."""

    TAB_ID = 7

    def __init__(self, approved, evidence):
        self.approved_values = approved
        self.evidence_values = evidence
        self.posts = []

    def get(self, url, timeout=None):
        if "/values/" in url:
            range_a1 = unquote(url.split("/values/", 1)[1])
            if range_a1.startswith("Approved!"):
                return _Response({"values": self.approved_values})
            if range_a1 == q.TAB + "!A1:P1":
                return _Response({"values": self.evidence_values[:1]})
            return _Response({"values": self.evidence_values})
        if "gridProperties" in url:
            return _Response({"sheets": [{"properties": {
                "sheetId": self.TAB_ID,
                "gridProperties": {"columnCount": len(q.COLUMNS)}}}]})
        if "sheetId,title" in url:
            return _Response({"sheets": [{"properties": {
                "sheetId": self.TAB_ID, "title": q.TAB}}]})
        raise AssertionError("unexpected GET " + url)

    def post(self, url, timeout=None, json=None):
        self.posts.append(json)
        for request in json["requests"]:
            if "updateCells" in request:
                self.evidence_values = [[
                    cell.get("userEnteredValue", {}).get("stringValue", "")
                    for cell in row["values"]]
                    for row in request["updateCells"]["rows"]]
        return _Response({})


OBS_JSON = json.dumps([{"term": ZIN, "source_url": HOME,
                        "kind": "observatie"}])


def worker_with(facts_json):
    def worker(row):
        return {**row,
                "email_source_url": "https://voorbeeld.nl/contact",
                "facts_json": facts_json, "feature_mentions_json": "[]",
                "checked_at": now_iso(), "status": "verified_with_detail",
                "reason": "confirmed", "plaats": "Rotterdam",
                "plaats_bron": "1234 AB Rotterdam | https://voorbeeld.nl",
                "_check_duration_ms": 5}
    return worker


class RunObservatieFoundTests(unittest.TestCase):
    def test_observatie_found_counts_checked_and_reused(self):
        checked = ("Hovenier Amstel", "info@voorbeeld.nl")
        reused = ("Schilders Amstel", "info@schilders.nl")
        plain = ("Garage Amstel", "info@garage.nl")
        conn = SheetConn(
            approved_values(approved_row(*checked),
                            approved_row(*reused),
                            approved_row(*plain)),
            [list(q.COLUMNS), cache_row(reused[0], reused[1], OBS_JSON)])

        def worker(row):
            facts = OBS_JSON if row["company"] == checked[0] else "[]"
            return worker_with(facts)(row)

        result = q.run("Approved", 1, conn=conn, worker=worker)
        self.assertEqual(result["reused_recent"], 1)
        self.assertEqual(result["website_checks"], 2)
        self.assertEqual(result["observatie_found"], 2)
        self.assertEqual(result["plaats_found"], 3)

    def test_has_observatie_is_fail_safe(self):
        self.assertTrue(q._has_observatie({"facts_json": OBS_JSON}))
        self.assertFalse(q._has_observatie({"facts_json": "not json"}))
        self.assertFalse(q._has_observatie({"facts_json": "[]"}))
        self.assertFalse(q._has_observatie({"facts_json": ""}))
        self.assertFalse(q._has_observatie({}))
        self.assertFalse(q._has_observatie(
            {"facts_json": '[{"term":"x","source_url":"https://x.nl"}]'}))
        self.assertFalse(q._has_observatie(
            {"facts_json": '[{"kind":"observatie","term":"",'
                           '"source_url":"https://x.nl"}]'}))


if __name__ == "__main__":
    unittest.main()
