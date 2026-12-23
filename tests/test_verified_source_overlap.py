"""Test source concurrency through the real scanner, with no external I/O."""
from contextlib import redirect_stdout
from io import StringIO
import json
from threading import Lock
import time
import unittest
from unittest.mock import Mock, patch

from dedupe_preflight import candidate_identity
from test_verified_fill_100 import hint, approved
import verified_fill as flow


class SourceOverlapTests(unittest.TestCase):
    def test_main_serial_and_parallel_preserve_selection_and_count_source_failure(self):
        regions = ("Delft", "Leiden", "Gouda", "Zwolle")
        rows = [[hint(i) for i in indexes] for indexes in (
            (0, 1, 2), (), (2, 3), (4, 5, 6, 7),
        )]
        suppression = {
            "identity": candidate_identity(rows[0][0]), "row_number": 2, "status": "opt_out",
        }
        trials = []
        for limit in (1, 2):
            active = peak = 0
            lock = Lock()
            requests = []

            def source(*, region, quiet, **kwargs):
                nonlocal active, peak
                self.assertTrue(quiet)
                self.assertFalse(kwargs["probe_websites"])
                self.assertTrue(kwargs["require_website"])
                with lock:
                    requests.append(region)
                    active += 1
                    peak = max(peak, active)
                try:
                    # Finish deliberately out of order inside a pair.
                    time.sleep(0.05 if region in ("Delft", "Gouda") else 0.02)
                    if region == "Leiden":
                        raise RuntimeError("fixture source error")
                    return {"candidates": rows[regions.index(region)]}
                finally:
                    with lock:
                        active -= 1

            regulator = Mock(return_value=[suppression])
            sender_guard = Mock(side_effect=AssertionError("No sending"))
            website = Mock(side_effect=lambda row, **kw: approved(row))
            append = Mock(side_effect=lambda leads, **kw: len(leads))
            proof = Mock(side_effect=lambda leads, _: [
                {"status": "verified_activity_only"} for _ in leads
            ])
            out = StringIO()
            env = {"REGION": "Nederland", "KEYWORDS": "vakbedrijven",
                   "LEAD_CAMPAIGN_SINCE_UTC": "2026-12-01T09:00:00Z",
                   "LEAD_CAMPAIGN_GOAL": "5", "GITHUB_RUN_ID": "1"}
            with patch.dict("os.environ", env, clear=True), patch.object(
                flow, "NATIONAL_HUBS", regions
            ), patch.object(flow, "MAX_SOURCE_WORKERS", limit), patch.object(
                flow, "discover", source
            ), patch.dict(flow.fill_verified.__kwdefaults__, {
                "discoverer": source, "load_registry": regulator,
            }), patch.object(flow, "_verify_with_one_pass_evidence", website), patch(
                "lead_campaign_counter.remaining", return_value=5
            ), patch("approved_handoff.values", return_value=[]), patch(
                "fast_website_evidence.prepare_new_approved_evidence", proof
            ), patch("approved_handoff.store_approved", append), patch(
                "smtplib.SMTP", sender_guard
            ), redirect_stdout(out):
                before = time.monotonic()
                self.assertEqual(flow.main(), 0)
                elapsed = time.monotonic() - before
            evidence = json.loads(out.getvalue())
            self.assertEqual(peak, limit)
            self.assertEqual(active, 0)
            self.assertCountEqual(requests, regions)
            self.assertEqual(evidence["counts"]["source_errors"], 1)
            self.assertEqual(evidence["counts"]["source_downloads"], 3)
            self.assertEqual(evidence["counts"]["previously_used"], 1)
            self.assertEqual(evidence["emails_sent"], 0)
            self.assertEqual(evidence["mailbox_writes"], 0)
            regulator.assert_called_once()
            append.assert_called_once()  # Fake sink only; never contacts the register.
            sender_guard.assert_not_called()
            trials.append((evidence, append.call_args.args[0], elapsed))

        self.assertEqual(trials[0][:2], trials[1][:2])
        self.assertEqual(len(trials[1][1]), 5)

    def test_pending_hint_capture_and_cached_regions_are_not_prefetched(self):
        regions = ("Delft", "Leiden", "Gouda", "Zwolle")
        calls = []
        memo = flow.RunScanMemo()
        memo.remember_source(("Leiden", ("vakbedrijven",), 8), {"candidates": []})

        class Hints:
            needs_more = True

            def capture(self, rows, registry):
                self.needs_more = False

        def source(*, region, **kwargs):
            calls.append((region, "include_website_hints" in kwargs))
            if region == "Delft":
                return {"candidates": [], "website_reference_status": "COMPLETE",
                        "website_not_listed": [{}]}
            return {"candidates": []}

        with patch.object(flow, "NATIONAL_HUBS", regions), patch.object(flow, "discover", source):
            result = flow.fill_verified(
                "Nederland", ["vakbedrijven"], 8, target=5, discoverer=source,
                load_registry=lambda: [], hint_pool=Hints(), scan_memo=memo,
            )
        self.assertEqual(calls[0], ("Delft", True))
        self.assertCountEqual(calls[1:], [("Gouda", False), ("Zwolle", False)])
        self.assertEqual(result["counts"]["source_reuses"], 1)
        self.assertEqual(result["counts"]["source_downloads"], 3)

    def test_malformed_source_is_fatal_not_silently_skipped(self):
        def source(**kwargs):
            return {"candidates": None}

        with patch.object(flow, "NATIONAL_HUBS", ("Delft", "Leiden")), patch.object(flow, "discover", source):
            with self.assertRaisesRegex(RuntimeError, "verified_fill_discovery_shape_invalid"):
                flow.fill_verified(
                    "Nederland", ["vakbedrijven"], 8, target=5, discoverer=source,
                    load_registry=lambda: [],
                )
