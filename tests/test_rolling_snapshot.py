"""Synthetic rolling-batch integrity and shared-read tests; no real registry."""
import unittest
from unittest.mock import Mock, patch

import registry_readonly as reg
from approved_handoff import COLS, STATUS
from test_lead_audit_handoff import rows
from test_registry_readonly import batch_response


def batch_fixture(sizes, run="1234567"):
    history, evidence = rows(sum(sizes), run)
    start = 1
    for minute, size in enumerate(sizes):
        for row in history[start:start+size]:
            row[7] = f"2026-11-22T12:{minute:02}:00+00:00"
        start += size
    approved = [list(COLS)] + [
        row[:5] + ["1", "kappers", "Goedendag,", STATUS]
        for row in history[-sizes[-1]:]
    ]
    return approved, history, evidence


class RollingSnapshotTests(unittest.TestCase):
    def test_cumulative_goal_and_latest_subbatch_are_distinct(self):
        for sizes in ((1, 8, 10, 81), (100,), (100, 100), (100, 100, 100)):
            with self.subTest(sizes=sizes):
                approved, history, _ = batch_fixture(sizes)
                reg.validate_approved_snapshot(approved, history)
                self.assertEqual(reg.require_current_approved_batch(
                    approved, history, "1234567"), sizes[-1])
                self.assertEqual(len(history)-1, sum(sizes))

    def test_missing_duplicate_wrong_order_and_wrong_subbatch_block(self):
        approved, history, _ = batch_fixture((19, 81))
        for bad in (
            approved[:-1], approved[:1], approved + [approved[-1]],
            approved[:1] + list(reversed(approved[1:])),
            approved[:1] + [history[1][:5] + approved[1][5:]] + approved[2:],
        ):
            with self.subTest(rows=len(bad)):
                with self.assertRaisesRegex(RuntimeError, "approved_latest_batch_mismatch"):
                    reg.require_current_approved_batch(bad, history, "1234567")

    def test_another_run_never_passes_as_current(self):
        approved, history, _ = batch_fixture((19, 81))
        history[-1][0] = "7654321"
        with self.assertRaisesRegex(RuntimeError, "approved_snapshot_not_current"):
            reg.require_current_approved_batch(approved, history, "1234567")

    def test_zero_current_rows_do_not_invent_a_snapshot(self):
        approved, history, _ = batch_fixture((2,), "7654321")
        self.assertEqual(reg.require_current_approved_batch(
            approved, history, "1234567"), 0)

    def test_same_timestamp_across_oversized_batch_fails_closed(self):
        approved, history, _ = batch_fixture((100, 100))
        for row in history[1:]:
            row[7] = history[-1][7]
        with self.assertRaisesRegex(RuntimeError, "approved_latest_batch_mismatch"):
            reg.require_current_approved_batch(approved, history, "1234567")

    def test_history_and_suppression_share_one_read_per_stage(self):
        approved, history, _ = batch_fixture((1, 8, 10, 81))
        conn = Mock()
        conn.get.return_value = batch_response(history, approved)
        def read(_conn, _sid, tab):
            return {"DraftQueue": [reg.DRAFT_QUEUE_HEADERS, ["draft-" + "a"*32, "2026-11-22", "Queue Fixture Only", "info@queue-fixture.example", "https://queue-fixture.example", "Subject", "Body", "A"]]}[tab]
        with patch.object(reg, "load_suppressions", return_value=[]) as base, \
             patch.object(reg, "read_values", side_effect=read) as reader:
            suppressions, actual = reg.load_discovery_snapshot(
                session=conn, current_run="1234567")
            self.assertIs(actual, history)
            self.assertEqual(len(suppressions), 101)
            self.assertEqual([c.args[2] for c in reader.call_args_list],
                             ["DraftQueue"])
            base.assert_called_once_with(session=conn)
            conn.get.assert_called_once()
            conn.get.reset_mock()
            reader.reset_mock()
            self.assertEqual(reg.load_discovery_suppressions(session=conn), suppressions)
            self.assertEqual([c.args[2] for c in reader.call_args_list],
                             ["DraftQueue"])
            conn.get.assert_called_once()
        conn.post.assert_not_called()

    def test_snapshot_failure_blocks_before_draftqueue_and_hints(self):
        approved, history, _ = batch_fixture((19, 81))
        conn = Mock()
        conn.get.return_value = batch_response(history, approved[:-1])
        with patch.object(reg, "load_suppressions", return_value=[]), \
             patch.object(reg, "read_values") as reader:
            with self.assertRaisesRegex(RuntimeError, "approved_latest_batch_mismatch"):
                reg.load_discovery_snapshot(session=conn, current_run="1234567")
            reader.assert_not_called()
            conn.get.assert_called_once()
