"""No-network tests for LeadHistory-wide universal DRAFT_PREVIEW."""
import re
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from urllib.parse import unquote

import draft_preview
import leads_chat_command as command

HISTORY = {
    "first_seen_run": "123",
    "company": "Voorbeeld BV",
    "website": "https://voorbeeld.nl",
    "email": "info@voorbeeld.nl",
    "source_url": "https://voorbeeld.nl/contact",
    "status": "verified_lead",
    "draft_id": "",
    "recorded_at": "2026-12-24T00:00:00Z",
}
EVIDENCE = {
    "record_key": "Review450:abc", "source_tab": "Review450",
    "source_row": "2", "source_sha256": "x",
    "company": "Voorbeeld BV", "website": "https://voorbeeld.nl",
    "email": "info@voorbeeld.nl", "branch": "loodgieters",
    "email_source_url": "https://voorbeeld.nl/contact",
    "facts_json": "[]", "feature_mentions_json": "[]",
    "checked_at": "2026-12-24T00:00:00+00:00",
    "status": "verified_with_detail", "reason": "confirmed",
    "plaats": "Rotterdam",
    "plaats_bron": "1234 AB Rotterdam | https://voorbeeld.nl",
}
SINGULAR = {"loodgieters": "loodgieter"}


class BuildRecordsTests(unittest.TestCase):
    def test_four_explicit_branch_service_mappings_create_universal_drafts(self):
        expected = {
            "logiesbedrijven": "hotel",
            "sportscholen": "sportschool",
            "hoveniers": "hovenier",
            "kozijnenbedrijven": "kozijnenbedrijf",
        }
        mapping = draft_preview.singular_branch_map()
        for branch, service in expected.items():
            with self.subTest(branch=branch):
                self.assertEqual(mapping.get(branch), service)
                history = dict(HISTORY)
                evidence = dict(EVIDENCE, branch=branch)
                records, manual = draft_preview.build_records(
                    [history], [evidence], singular_map=mapping)
                self.assertEqual(manual, [])
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["dienst"], service)
                drafts, render_manual = draft_preview.render_all(records * 2)
                self.assertEqual(render_manual, [])
                self.assertEqual(len(drafts), 2)
                self.assertIn("een " + service + " in Rotterdam",
                              drafts[0]["body"])

    def test_thirteen_explicit_service_mappings_render_universal_drafts(self):
        expected = {
            "reparatiebedrijven": "reparatiebedrijf",
            "kappers": "kapper",
            "schoonheidssalons": "schoonheidssalon",
            "woonwinkels": "woonwinkel",
            "fysiotherapiepraktijken": "fysiotherapiepraktijk",
            "autoverzorgingsbedrijven": "autoverzorgingsbedrijf",
            "bakkerijen": "bakkerij",
            "cateringbedrijven": "cateringbedrijf",
            "garages": "garage",
            "optiekzaken": "optiekzaak",
            "schadeherstelbedrijven": "schadeherstelbedrijf",
            "uitvaartbedrijven": "uitvaartbedrijf",
            "wellnessbedrijven": "wellnessbedrijf",
        }
        mapping = draft_preview.singular_branch_map()
        for branch, service in expected.items():
            with self.subTest(branch=branch):
                self.assertEqual(mapping[branch], service)
                records, manual = draft_preview.build_records(
                    [HISTORY], [dict(EVIDENCE, branch=branch)],
                    singular_map=mapping)
                self.assertEqual(manual, [])
                self.assertEqual(len(records), 1)
                drafts, render_manual = draft_preview.render_all(records * 2)
                self.assertEqual(render_manual, [])
                self.assertEqual(len(drafts), 2)
                self.assertIn("een " + service + " in Rotterdam",
                              drafts[0]["body"])

    def test_horecazaken_remains_unmapped_and_needs_manual_check(self):
        mapping = draft_preview.singular_branch_map()
        self.assertNotIn("horecazaken", mapping)
        records, manual = draft_preview.build_records(
            [HISTORY], [dict(EVIDENCE, branch="horecazaken")],
            singular_map=mapping)
        self.assertEqual(records, [])
        self.assertEqual(len(manual), 1)
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])

    def test_complete_leadhistory_record_renders_universal_concept(self):
        records, manual = draft_preview.build_records(
            [HISTORY], [EVIDENCE], singular_map=SINGULAR)
        self.assertEqual(manual, [])
        self.assertEqual(len(records), 1)
        drafts, render_manual = draft_preview.render_all(records * 2)
        self.assertEqual(render_manual, [])
        self.assertEqual(len(drafts), 2)
        body = drafts[0]["body"]
        self.assertTrue(body.startswith("Hallo,"))
        self.assertIn("een loodgieter in Rotterdam", body)
        self.assertNotIn("[naam]", body)
        self.assertNotIn("[dienst]", body)
        self.assertNotIn("[plaats]", body)
        self.assertEqual(drafts[0]["subject"],
                         "Heb je je bedrijf al geclaimd in ChatGPT?")
        self.assertTrue(re.fullmatch(r"draft-[0-9a-f]{32}",
                                     drafts[0]["draft_id"]))

    def test_missing_place_goes_to_manual_check(self):
        evidence = dict(EVIDENCE, plaats="", plaats_bron="")
        records, manual = draft_preview.build_records(
            [HISTORY], [evidence], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])

    def test_missing_service_goes_to_manual_check(self):
        records, manual = draft_preview.build_records(
            [HISTORY], [EVIDENCE], singular_map={})
        self.assertEqual(records, [])
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])

    def test_missing_evidence_and_missing_history_place_service_fail_closed(self):
        records, manual = draft_preview.build_records(
            [HISTORY], [], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])

    def test_only_verified_leadhistory_rows_are_considered(self):
        other = dict(HISTORY, status="draft_queued")
        records, manual = draft_preview.build_records(
            [HISTORY, other], [EVIDENCE], singular_map=SINGULAR)
        self.assertEqual(len(records), 1)
        self.assertEqual(manual, [])

    def test_evidence_can_come_from_non_approved_source_tab(self):
        evidence = dict(EVIDENCE, source_tab="Review450")
        records, manual = draft_preview.build_records(
            [HISTORY], [evidence], singular_map=SINGULAR)
        self.assertEqual(len(records), 1)
        self.assertEqual(manual, [])

    def test_unverified_evidence_is_not_used(self):
        evidence = dict(EVIDENCE, status="needs_manual_check")
        records, manual = draft_preview.build_records(
            [HISTORY], [evidence], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])

    def test_conflicting_evidence_is_not_guessed(self):
        conflicting = dict(EVIDENCE, branch="elektriciens",
                           plaats="Amsterdam",
                           plaats_bron="1000 AA Amsterdam | https://voorbeeld.nl")
        records, manual = draft_preview.build_records(
            [HISTORY], [EVIDENCE, conflicting], singular_map=SINGULAR)
        self.assertEqual(records, [])
        self.assertIn("plaats_niet_bewezen_in_registers",
                      manual[0]["redenen"])
        self.assertIn("dienst_enkelvoud_niet_eenduidig_bewezen",
                      manual[0]["redenen"])


class DraftQueueSchemaTests(unittest.TestCase):
    def test_header_is_eight_columns_shared_by_preview_and_registry_reader(self):
        import registry_readonly
        self.assertEqual(len(draft_preview.DRAFT_QUEUE_HEADERS), 8)
        self.assertEqual(draft_preview.DRAFT_QUEUE_HEADERS[-1], "variant")
        self.assertIs(registry_readonly.DRAFT_QUEUE_HEADERS,
                      draft_preview.DRAFT_QUEUE_HEADERS)


class PreviewVariantTests(unittest.TestCase):
    def test_717_drafts_split_first_358_a_and_remaining_359_b(self):
        records = [
            {"company": f"Voorbeeld {i}", "email": f"info{i}@voorbeeld.nl",
             "source_url": f"https://voorbeeld.nl/{i}",
             "dienst": "loodgieter", "plaats": "Rotterdam"}
            for i in range(1, 718)
        ]
        drafts, manual = draft_preview.render_all(records)
        self.assertEqual(manual, [])
        self.assertEqual(len(drafts), 717)
        self.assertEqual(len(draft_preview.DRAFT_QUEUE_HEADERS), 8)
        self.assertEqual(draft_preview.DRAFT_QUEUE_HEADERS[-1], "variant")
        self.assertTrue(all("helaas niet in de lijst voorkwam" in row["body"]
                            for row in drafts[:358]))
        self.assertEqual(drafts[357]["variant"], "A")
        self.assertEqual(drafts[358]["variant"], "B")
        self.assertTrue(all("ChatGPT heeft nu bedrijfsprofielen" in row["body"]
                            for row in drafts[358:]))
        self.assertEqual(drafts[0]["subject"], "Heb je je bedrijf al geclaimd in ChatGPT?")
        self.assertEqual(drafts[357]["subject"], "Heb je je bedrijf al geclaimd in ChatGPT?")
        self.assertEqual(drafts[358]["subject"], "Heb je je bedrijf al geclaimd in ChatGPT?")
        self.assertEqual(drafts[-1]["subject"], "Heb je je bedrijf al geclaimd in ChatGPT?")

    def test_invalid_records_do_not_consume_variant_positions(self):
        valid = {"company": "Voorbeeld BV", "email": "info@voorbeeld.nl",
                 "source_url": "https://voorbeeld.nl/contact",
                 "dienst": "loodgieter", "plaats": "Rotterdam"}
        records = [valid, dict(valid, email=""), valid, valid]
        drafts, manual = draft_preview.render_all(records)
        self.assertEqual(len(drafts), 3)
        self.assertEqual(len(manual), 1)
        self.assertIn("helaas niet in de lijst voorkwam", drafts[0]["body"])
        self.assertIn("ChatGPT heeft nu bedrijfsprofielen", drafts[1]["body"])
        self.assertIn("ChatGPT heeft nu bedrijfsprofielen", drafts[2]["body"])


class SubjectTests(unittest.TestCase):
    def test_all_drafts_use_subject_a_even_beyond_450(self):
        record = {"company": "Voorbeeld BV", "email": "info@voorbeeld.nl",
                  "source_url": "https://voorbeeld.nl/contact",
                  "dienst": "loodgieter", "plaats": "Rotterdam"}
        drafts, manual = draft_preview.render_all([record] * 901)
        self.assertEqual(manual, [])
        self.assertEqual(len(drafts), 901)
        self.assertTrue(all(
            draft["subject"] == "Heb je je bedrijf al geclaimd in ChatGPT?"
            for draft in drafts))

    def test_failed_render_does_not_change_subject(self):
        valid = {"company": "Voorbeeld BV", "email": "info@voorbeeld.nl",
                 "source_url": "https://voorbeeld.nl/contact",
                 "dienst": "loodgieter", "plaats": "Rotterdam"}
        records = [valid] * 225 + [dict(valid, plaats="")] + [valid]
        drafts, manual = draft_preview.render_all(records)
        self.assertEqual(len(drafts), 226)
        self.assertEqual(len(manual), 1)
        self.assertTrue(all(
            draft["subject"] == "Heb je je bedrijf al geclaimd in ChatGPT?"
            for draft in drafts))


class ModeWiringTests(unittest.TestCase):
    def test_draft_preview_mode_is_allowlisted_without_request_id(self):
        self.assertIn("DRAFT_PREVIEW", command.MODES)
        self.assertNotIn("DRAFT_PREVIEW", command.REQUIRES_ID)
        self.assertEqual(command.parse_command("LEADS_CHAT_V1:DRAFT_PREVIEW"),
                         ("DRAFT_PREVIEW", None))

    def test_unallowlisted_modes_are_rejected(self):
        for mode in ("EMAIL_ALL", "DRAFT_PREVIEW_EXTRA", "UNKNOWN"):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(ValueError, "command_not_allowlisted"):
                    command.parse_command("LEADS_CHAT_V1:" + mode)
        with self.assertRaisesRegex(ValueError, "command_request_id_required"):
            command.parse_command("LEADS_CHAT_V1:SEND")


class OwnerPreviewIntegrationTests(unittest.TestCase):
    def test_run_uses_all_verified_history_rows_not_approved_snapshot(self):
        from registry_readonly import LEAD_HISTORY_HEADERS
        from fast_website_evidence import COLUMNS as EVIDENCE_COLS

        rows = [
            dict(HISTORY, company="One BV", email="one@example.nl",
                 website="https://one.example.nl",
                 source_url="https://one.example.nl/contact"),
            dict(HISTORY, company="Two BV", email="two@example.nl",
                 website="https://two.example.nl",
                 source_url="https://two.example.nl/contact"),
            dict(HISTORY, company="Three BV", email="three@example.nl",
                 website="https://three.example.nl",
                 source_url="https://three.example.nl/contact"),
        ]
        history_values = [list(LEAD_HISTORY_HEADERS)] + [
            [row.get(key, "") for key in LEAD_HISTORY_HEADERS] for row in rows
        ] + [[ "ignored", "Queued BV", "https://queued.nl", "q@queued.nl",
               "https://queued.nl", "draft_queued", "", "2026-12-24T00:00:00Z"]]
        approved_values = [["unrelated", "Approved", "snapshot"]]
        evidence = dict(EVIDENCE, company="One BV", email="one@example.nl",
                        website="https://one.example.nl",
                        branch="loodgieters")
        evidence_values = [list(EVIDENCE_COLS)] + [
            [evidence.get(key, "") for key in EVIDENCE_COLS]
        ]
        reader, writer = Mock(), Mock()
        with patch("registry_readonly.read_history_approved",
                   return_value=(history_values, approved_values)) as read_history, \
                patch("fast_website_evidence._read",
                      return_value=evidence_values) as read_evidence, \
                patch("draft_preview.singular_branch_map",
                      return_value=SINGULAR), \
                patch("draft_preview.store_drafts", return_value=1) as store:
            result = draft_preview.run(session=reader, writer_session=writer)

        self.assertEqual(result["input_verified_leads"], 3)
        self.assertEqual(result["drafts"], 1)
        self.assertEqual(result["needs_manual_check"], 2)
        self.assertEqual(result["reason_counts"], {
            "dienst_enkelvoud_niet_eenduidig_bewezen": 2,
            "plaats_niet_bewezen_in_registers": 2,
        })
        read_history.assert_called_once_with(reader)
        read_evidence.assert_called_once_with(reader, "WebsiteEvidence!A1:P2200")
        store.assert_called_once()
        self.assertEqual(len(store.call_args.args[0]), 1)
        self.assertIs(store.call_args.kwargs["session"], writer)


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}

    def json(self):
        return self._payload


class FakeSheetsSession:
    """In-memory Sheets API double for store_drafts; no network.

    Tabs are grids of strings. Reads mimic the values API: trailing
    empty rows and trailing empty cells are trimmed from the result.
    """

    def __init__(self, tabs):
        self.grids = {}
        self.titles_by_id = {}
        self._next_id = 100
        for title, rows in tabs.items():
            self._register(title, rows)

    def _register(self, title, rows):
        self._next_id += 1
        self.grids[title] = [list(row) for row in rows]
        self.titles_by_id[self._next_id] = title
        return self._next_id

    @staticmethod
    def trimmed(rows):
        result = []
        for row in rows:
            cells = list(row)
            while cells and cells[-1] == "":
                cells.pop()
            result.append(cells)
        while result and not result[-1]:
            result.pop()
        return result

    def get(self, url, timeout=None):
        if "/values/" in url:
            title = unquote(url.split("/values/", 1)[1]).split("!", 1)[0]
            if title not in self.grids:
                return _FakeResponse(404)
            values = self.trimmed(self.grids[title])
            return _FakeResponse(200, {"values": values} if values else {})
        sheets = [{"properties": {"sheetId": sheet_id, "title": title,
                                  "gridProperties": {
                                      "rowCount": max(len(self.grids[title]), 1000),
                                      "columnCount": len(draft_preview.DRAFT_QUEUE_HEADERS), "frozenRowCount": 1}}}
                  for sheet_id, title in sorted(self.titles_by_id.items())]
        return _FakeResponse(200, {"sheets": sheets})

    def post(self, url, json=None, timeout=None):
        replies = []
        for request in (json or {}).get("requests", []):
            if "addSheet" in request:
                props = request["addSheet"]["properties"]
                sheet_id = self._register(props["title"], [])
                replies.append({"addSheet": {"properties": {
                    "sheetId": sheet_id, "title": props["title"]}}})
            elif "updateCells" in request:
                update = request["updateCells"]
                rng = update["range"]
                grid = self.grids[self.titles_by_id[rng["sheetId"]]]
                for offset, row in enumerate(update["rows"]):
                    r = rng["startRowIndex"] + offset
                    while len(grid) <= r:
                        grid.append([])
                    cells = grid[r]
                    for c_offset, cell in enumerate(row["values"]):
                        c = rng["startColumnIndex"] + c_offset
                        while len(cells) <= c:
                            cells.append("")
                        entered = cell.get("userEnteredValue") or {}
                        cells[c] = entered.get("stringValue", "")
                replies.append({})
            else:
                return _FakeResponse(400)
        return _FakeResponse(200, {"replies": replies})


def _draft_row(marker, company):
    return {
        "draft_id": "draft-" + marker * 32,
        "created_at": "2026-12-25T00:00:00Z",
        "company": company,
        "email": "info@example.nl",
        "source_url": "https://example.nl/contact",
        "subject": "Heb je je bedrijf al geclaimd in ChatGPT?",
        "body": "Hallo,\n\nconcept voor " + company,
        "variant": "A",
    }


def _as_values(rows):
    return [[row[col] for col in draft_preview.DRAFT_QUEUE_HEADERS]
            for row in rows]

class LimitedChunkSession(FakeSheetsSession):
    """Reject oversized updateCells calls and optionally reject one chunk."""

    def __init__(self, tabs, reject_chunk=None):
        super().__init__(tabs)
        self.updates = []
        self.reject_chunk = reject_chunk

    def post(self, url, json=None, timeout=None):
        for request in (json or {}).get("requests", []):
            if "updateCells" in request:
                update = request["updateCells"]
                sheet = self.titles_by_id[update["range"]["sheetId"]]
                start = update["range"]["startRowIndex"]
                end = update["range"]["endRowIndex"]
                self.updates.append((sheet, start, end))
                if len(update["rows"]) > 150 or (sheet, start) == self.reject_chunk:
                    return _FakeResponse(413)
        return super().post(url, json=json, timeout=timeout)

class GridLimitedSession(LimitedChunkSession):
    """Model Sheets grid limits and optional rejection of grid expansion."""

    def __init__(self, tabs, row_count=591, reject_resize=False):
        super().__init__(tabs)
        self.row_counts = {title: row_count for title in tabs}
        self.column_counts = {title: 7 for title in tabs}
        self.reject_resize = reject_resize
        self.resize_events = []

    def get(self, url, timeout=None):
        response = super().get(url, timeout=timeout)
        if "/values/" not in url and response.status_code == 200:
            for sheet in response._payload["sheets"]:
                title = sheet["properties"]["title"]
                sheet["properties"]["gridProperties"] = {
                    "rowCount": self.row_counts[title],
                    "columnCount": self.column_counts[title], "frozenRowCount": 1}
        return response

    def post(self, url, json=None, timeout=None):
        for request in (json or {}).get("requests", []):
            if "updateSheetProperties" in request:
                props = request["updateSheetProperties"]["properties"]
                grid = props["gridProperties"]
                title = self.titles_by_id[props["sheetId"]]
                if self.reject_resize:
                    return _FakeResponse(400)
                self.row_counts[title] = grid["rowCount"]
                self.column_counts[title] = grid["columnCount"]
                self.resize_events.append((title, grid.copy()))
                return _FakeResponse(200, {"replies": [{}]})
            if "updateCells" in request:
                rng = request["updateCells"]["range"]
                title = self.titles_by_id[rng["sheetId"]]
                if rng["endRowIndex"] > self.row_counts[title]:
                    return _FakeResponse(400)
            if "addSheet" in request:
                props = request["addSheet"]["properties"]
                response = super().post(url, json=json, timeout=timeout)
                if response.status_code == 200:
                    self.row_counts[props["title"]] = props["gridProperties"]["rowCount"]
                    self.column_counts[props["title"]] = props["gridProperties"]["columnCount"]
                return response
        return super().post(url, json=json, timeout=timeout)


class StoreDraftsReplaceTests(unittest.TestCase):
    NOW = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)
    HEADERS = draft_preview.DRAFT_QUEUE_HEADERS
    TAB = draft_preview.DRAFT_QUEUE_TAB

    def _session(self, queue_rows):
        return FakeSheetsSession({self.TAB: queue_rows})

    def _queue(self, session):
        return FakeSheetsSession.trimmed(session.grids[self.TAB])

    def test_second_run_replaces_without_duplicates(self):
        old = [list(self.HEADERS)] + _as_values([_draft_row("0", "Oude BV")])
        first = [_draft_row("a", "Een BV"), _draft_row("b", "Twee BV")]
        second = [_draft_row("c", "Drie BV")]
        session = self._session(old)
        self.assertEqual(draft_preview.store_drafts(
            first, session=session, now=self.NOW), 2)
        self.assertEqual(self._queue(session),
                         [list(self.HEADERS)] + _as_values(first))
        self.assertEqual(draft_preview.store_drafts(
            second, session=session, now=self.NOW), 1)
        queue = self._queue(session)
        self.assertEqual(queue, [list(self.HEADERS)] + _as_values(second))
        ids = [row[0] for row in queue[1:]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_backup_tab_holds_previous_queue_verbatim(self):
        old = [list(self.HEADERS)] + _as_values(
            [_draft_row("0", "Oude BV"), _draft_row("1", "Ander BV")])
        session = self._session(old)
        draft_preview.store_drafts([_draft_row("a", "Nieuw BV")],
                                   session=session, now=self.NOW)
        backups = [title for title in session.grids
                   if title.startswith("DraftQueue backup ")]
        self.assertEqual(len(backups), 1)
        self.assertEqual(
            FakeSheetsSession.trimmed(session.grids[backups[0]]), old)

    def test_each_run_backs_up_the_queue_it_replaces(self):
        old = [list(self.HEADERS)] + _as_values([_draft_row("0", "Oude BV")])
        first = [_draft_row("a", "Een BV")]
        session = self._session(old)
        draft_preview.store_drafts(first, session=session, now=self.NOW)
        draft_preview.store_drafts([_draft_row("b", "Twee BV")],
                                   session=session, now=self.NOW)
        stamp = "DraftQueue backup 2026-12-25 12:00:00 UTC"
        self.assertEqual(
            FakeSheetsSession.trimmed(session.grids[stamp]), old)
        self.assertEqual(
            FakeSheetsSession.trimmed(session.grids[stamp + " (2)"]),
            [list(self.HEADERS)] + _as_values(first))

    def test_set_equals_legacy_append_result_on_empty_queue(self):
        rows = [_draft_row("a", "Een BV"), _draft_row("b", "Twee BV")]
        legacy_append_result = [list(self.HEADERS)] + _as_values(rows)
        session = self._session([list(self.HEADERS)])
        draft_preview.store_drafts(rows, session=session, now=self.NOW)
        self.assertEqual(self._queue(session), legacy_append_result)

    def test_chunked_backup_and_queue_cover_full_ranges(self):
        old = [list(self.HEADERS)] + _as_values(
            [_draft_row("0", "Oude BV")] * 374)
        rows = [_draft_row("a", "Nieuw BV")] * 717
        session = LimitedChunkSession({self.TAB: old})
        self.assertEqual(draft_preview.store_drafts(
            rows, session=session, now=self.NOW), 717)
        backup = next(title for title in session.grids
                      if title.startswith("DraftQueue backup "))
        self.assertEqual(FakeSheetsSession.trimmed(session.grids[backup]), old)
        self.assertEqual(self._queue(session),
                         [list(self.HEADERS)] + _as_values(rows))
        for title, count in ((backup, len(old)), (self.TAB, len(rows) + 1)):
            ranges = [(start, end) for sheet, start, end in session.updates
                      if sheet == title]
            self.assertEqual(ranges,
                             [(start, min(start + 150, count))
                              for start in range(0, count, 150)])

    def test_rejected_backup_chunk_keeps_existing_failure_code(self):
        old = [list(self.HEADERS)] + _as_values(
            [_draft_row("0", "Oude BV")] * 374)
        stamp = "DraftQueue backup 2026-12-25 12:00:00 UTC"
        session = LimitedChunkSession({self.TAB: old},
                                      reject_chunk=(stamp, 150))
        with self.assertRaisesRegex(RuntimeError,
                                    "^draft_queue_backup_write_failed$"):
            draft_preview.store_drafts(
                [_draft_row("a", "Nieuw BV")], session=session, now=self.NOW)
        self.assertEqual(self._queue(session), old)

    def test_rejected_queue_chunk_keeps_existing_failure_code(self):
        old = [list(self.HEADERS)]
        session = LimitedChunkSession({self.TAB: old},
                                      reject_chunk=(self.TAB, 150))
        with self.assertRaisesRegex(RuntimeError,
                                    "^draft_queue_write_failed$"):
            draft_preview.store_drafts(
                [_draft_row("a", "Nieuw BV")] * 301,
                session=session, now=self.NOW)

    def test_grid_expands_before_718_row_queue_write(self):
        old = [list(self.HEADERS)] + _as_values(
            [_draft_row("0", "Oude BV")] * 448)
        rows = [_draft_row("a", "Nieuw BV")] * 717
        session = GridLimitedSession({self.TAB: old}, row_count=591)
        self.assertEqual(draft_preview.store_drafts(
            rows, session=session, now=self.NOW), 717)
        self.assertEqual(session.row_counts[self.TAB], 718)
        self.assertEqual(session.resize_events, [(self.TAB, {
            "rowCount": 718, "columnCount": 8, "frozenRowCount": 1})])
        backup = next(title for title in session.grids
                      if title.startswith("DraftQueue backup "))
        self.assertEqual(FakeSheetsSession.trimmed(session.grids[backup]), old)
        self.assertEqual(self._queue(session),
                         [list(self.HEADERS)] + _as_values(rows))
        self.assertEqual(session.updates[-1], (self.TAB, 600, 718))

    def test_rejected_grid_expansion_preserves_write_failure_code(self):
        old = [list(self.HEADERS)]
        session = GridLimitedSession({self.TAB: old}, row_count=591,
                                     reject_resize=True)
        with self.assertRaisesRegex(RuntimeError,
                                    "^draft_queue_write_failed$"):
            draft_preview.store_drafts(
                [_draft_row("a", "Nieuw BV")] * 717,
                session=session, now=self.NOW)
        self.assertEqual(self._queue(session), old)
        self.assertFalse(any(sheet == self.TAB
                             for sheet, _, _ in session.updates))

    def test_invalid_queue_headers_fail_closed_without_writes(self):
        session = self._session([["verkeerde", "kop"]])
        with self.assertRaisesRegex(RuntimeError,
                                    "draft_queue_headers_invalid"):
            draft_preview.store_drafts([_draft_row("a", "Een BV")],
                                       session=session, now=self.NOW)
        self.assertEqual(list(session.grids), [self.TAB])


if __name__ == "__main__":
    unittest.main()
