"""No-network tests for the one-time WebsiteEvidence grid widening.

The live tab was created with the legacy 14-column grid while the code
now writes len(COLUMNS) = 16 columns; the Sheets API rejects an
updateCells range wider than the grid (evidence_private_write_failed in
EVIDENCE run 50976129856). _persist must therefore widen the grid with
appendDimension BEFORE the updateCells write, must not widen a grid
that is already wide enough, and must fail closed — no write at all —
when the live grid width cannot be proven from the metadata.
"""
import unittest
from unittest.mock import Mock, patch

import fast_website_evidence as q

TAB_ID = 345


def fresh():
    return {
        "record_key": "Approved:synthetic", "source_tab": "Approved",
        "source_row": "2", "source_sha256": "abc", "company": "Hovenier Amstel",
        "website": "https://voorbeeld.nl/", "email": "info@voorbeeld.nl",
        "branch": "hoveniers", "email_source_url": "https://voorbeeld.nl/",
        "facts_json": "[]", "feature_mentions_json": "[]",
        "checked_at": "2026-12-22T00:00:00+00:00",
        "status": "verified_with_detail", "reason": "confirmed",
        "plaats": "Rotterdam", "plaats_bron": "1234 AB Rotterdam",
    }


def expected_rows():
    row = fresh()
    return [list(q.COLUMNS), [str(row.get(k, "")) for k in q.COLUMNS]]


def fake_conn(column_count, *, get_status=200, post_statuses=()):
    """Conn stub: metadata GET answers the given grid width.

    Every POST is recorded in order in conn.posts as (url, requests).
    post_statuses, when given, are consumed one per POST.
    """
    conn = Mock()
    conn.posts = []
    statuses = list(post_statuses)

    def get(url, **_kwargs):
        response = Mock(status_code=get_status)
        response.json.return_value = {"sheets": [
            {"properties": {"sheetId": TAB_ID, "gridProperties": {
                "columnCount": column_count}}}]}
        return response

    def post(url, **kwargs):
        conn.posts.append((url, kwargs["json"]["requests"]))
        status = statuses.pop(0) if statuses else 200
        return Mock(status_code=status)

    conn.get.side_effect = get
    conn.post.side_effect = post
    return conn


class PersistGridExpansionTests(unittest.TestCase):
    def test_legacy_grid_is_widened_before_update_cells(self):
        conn = fake_conn(len(q.LEGACY_COLUMNS))
        with patch.object(q, "_read", return_value=expected_rows()):
            q._persist(conn, TAB_ID, {}, [fresh()])
        self.assertEqual(len(conn.posts), 2)
        expand = conn.posts[0][1][0]
        self.assertIn("appendDimension", expand)
        self.assertEqual(expand["appendDimension"], {
            "sheetId": TAB_ID, "dimension": "COLUMNS",
            "length": len(q.COLUMNS) - len(q.LEGACY_COLUMNS)})
        write = conn.posts[1][1][0]
        self.assertIn("updateCells", write)
        self.assertEqual(write["updateCells"]["range"]["endColumnIndex"],
                         len(q.COLUMNS))

    def test_full_width_grid_is_not_widened(self):
        conn = fake_conn(len(q.COLUMNS))
        with patch.object(q, "_read", return_value=expected_rows()):
            q._persist(conn, TAB_ID, {}, [fresh()])
        self.assertEqual(len(conn.posts), 1)
        self.assertIn("updateCells", conn.posts[0][1][0])

    def test_unreadable_grid_blocks_before_any_write(self):
        conn = fake_conn(len(q.LEGACY_COLUMNS), get_status=500)
        with patch.object(q, "_read", return_value=expected_rows()):
            with self.assertRaisesRegex(RuntimeError,
                                        "evidence_private_write_failed"):
                q._persist(conn, TAB_ID, {}, [fresh()])
        self.assertEqual(conn.posts, [])

    def test_missing_tab_in_metadata_blocks_before_any_write(self):
        conn = fake_conn(len(q.COLUMNS))

        def other_tab(url, **_kwargs):
            response = Mock(status_code=200)
            response.json.return_value = {"sheets": [
                {"properties": {"sheetId": 999, "gridProperties": {
                    "columnCount": len(q.COLUMNS)}}}]}
            return response

        conn.get.side_effect = other_tab
        with patch.object(q, "_read", return_value=expected_rows()):
            with self.assertRaisesRegex(RuntimeError,
                                        "evidence_private_write_failed"):
                q._persist(conn, TAB_ID, {}, [fresh()])
        self.assertEqual(conn.posts, [])

    def test_failed_expansion_blocks_the_write(self):
        conn = fake_conn(len(q.LEGACY_COLUMNS), post_statuses=[500])
        with patch.object(q, "_read", return_value=expected_rows()):
            with self.assertRaisesRegex(RuntimeError,
                                        "evidence_private_write_failed"):
                q._persist(conn, TAB_ID, {}, [fresh()])
        self.assertEqual(len(conn.posts), 1)
        self.assertIn("appendDimension", conn.posts[0][1][0])


if __name__ == "__main__":
    unittest.main()
