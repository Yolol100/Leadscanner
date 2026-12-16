"""No-network proof for priority hints without a listed official website."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from no_website_priority import HEADERS, STATUS, select_no_website, store_hints
from overture_discovery import read_candidates


def row(name, place, *, site=None, locality="Breda", category="painter"):
    return {"name_hint": name, "overture_id": place, "website_hint": site,
            "country_hint": "NL", "locality_hint": locality,
            "category_hint": category, "discovery_email_candidates": []}


class NoWebsitePriorityTests(unittest.TestCase):
    def test_no_site_first_is_opt_in_and_only_website_absence_is_a_hint(self):
        with TemporaryDirectory() as dirname:
            path = Path(dirname) / "fixture.geojsonseq"
            entries = [
                {"type":"Feature","id":"ow1","properties":{
                    "names":{"primary":"Schilder met site"},
                    "basic_category":"painter",
                    "websites":["https://voorbeeld.nl"], "addresses":[{"country":"NL","locality":"Breda"}]},
                 "geometry":{"type":"Point","coordinates":[4.77,51.58]}},
                {"type":"Feature","id":"ow2","properties":{
                    "names":{"primary":"Schilder zonder vermelde site"},
                    "basic_category":"painter",
                    "addresses":[{"country":"NL","locality":"Breda"}]},
                 "geometry":{"type":"Point","coordinates":[4.77,51.58]}}
            ]
            path.write_text("\n".join(json.dumps(e) for e in entries)+"\n")
            old = read_candidates(path, keywords=[], max_results=2, require_website=False)
            new = read_candidates(path, keywords=[], max_results=2, require_website=False,
                                  no_website_first=True)
        self.assertIsNotNone(old[0]["website_hint"])
        self.assertIsNone(new[0]["website_hint"])
        self.assertEqual(new[1]["website_hint"],old[0]["website_hint"])

    def test_no_site_filtered_and_suppressed(self):
        items=[row("A's schilders", "a1"),
               row("B's schilders", "b1", site="https://b.nl"),
               row("C's schilders", "c1", locality=""),
               row("D's schilders", "d1", locality="Venlo"),
               row("E's schilders", "e1", locality="Venlo")]
        registry=[{"identity":{"company":"asschilders","domains":set(),"emails":set(),"lead_ids":set()},"row_number":2,"status":"verified_lead"}]
        result=select_no_website(items, registry,existing_ids={"d1"},limit=25)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0][0],"e1")

    def test_incomplete_or_foreign_hint_rejected(self):
        items=[row("Buitenlandse zaak","x1"),row("Aanbieder","x2"),row("Verboden","x3")]
        items[0]["country_hint"]="DE"
        items[1]["category_hint"]="marketing agency"
        items[2]["website_hint"]="https://listed.nl"
        self.assertEqual(select_no_website(items,[],limit=25),[])

    def test_private_hint_history_rejects_duplicate_company_locality(self):
        from no_website_priority import _hint_keys, SOURCE, STATUS
        row1 = ["1", "place-1", "Same painter", "Breda", "painter", SOURCE, STATUS, "date"]
        row2 = ["2", "place-2", "Same Painter", "Breda", "painter", SOURCE, STATUS, "date"]
        with self.assertRaisesRegex(RuntimeError, "history_invalid"):
            _hint_keys([list(HEADERS), row1, row2])

    def test_private_append_only_and_readback_idempotency(self):
        state={"rows":[]}
        conn=Mock()
        def get(url, **kwargs):
            resp=Mock(status_code=200)
            if "?fields=" in url:
                resp.json.return_value={"sheets":[{"properties":{"title":"NoWebsiteHints","sheetId":5}}]}
            else:
                resp.json.return_value={"values":state["rows"]}
            return resp
        def post(url, **kwargs):
            for action in kwargs["json"]["requests"]:
                if "updateCells" in action:
                    state["rows"]=[list(HEADERS)]
                if "appendCells" in action:
                    for row_value in action["appendCells"]["rows"]:
                        state["rows"].append([v["userEnteredValue"]["stringValue"] for v in row_value["values"]])
            return Mock(status_code=200)
        conn.get.side_effect=get
        conn.post.side_effect=post
        hints=[("ow-1","Test ondernemer","Breda","schilders")]
        base="https://sheets.googleapis.com/v4/spreadsheets/private"
        self.assertEqual(store_hints(conn,base,"123",hints),1)
        self.assertEqual(store_hints(conn,base,"123",hints),0)
        self.assertEqual(len(state["rows"]),2)
        self.assertEqual(state["rows"][1][6],STATUS)
        self.assertNotIn("email", " ".join(HEADERS))
        with self.assertRaisesRegex(RuntimeError, "replay_conflict"):
            store_hints(conn,base,"123",[("ow-2","Different fixture","Breda","schilders")])
        self.assertEqual(conn.post.call_count,1)

class SharedHintTests(unittest.TestCase):
    def test_malformed_optional_hint_payload_does_not_discard_other_regions(self):
        from verified_fill import fill_verified
        from no_website_priority import HintPool
        from test_verified_fill_100 import hint, approved
        from dedupe_preflight import candidate_identity
        registry = [{"identity": candidate_identity({"name_hint": n}),
                     "status": "sent", "row_number": i}
                    for i, n in enumerate(("Old fixture A", "Old fixture B"), 2)]
        pool = HintPool([list(HEADERS)])
        missing = row("New fixture painter", "no-site-2")
        discover = Mock(side_effect=[
            {"candidates": [hint(1)], "website_not_listed": None,
             "download_diagnostics": {"website_reference_status": "COMPLETE"}},
            {"candidates": [hint(2)], "website_not_listed": [missing],
             "download_diagnostics": {"website_reference_status": "COMPLETE"}},
        ])
        result = fill_verified("extra opvolging", ["vakbedrijven"], 25, target=2,
                               discoverer=discover, verifier=Mock(side_effect=approved),
                               load_registry=lambda: registry, hint_pool=pool)
        self.assertTrue(result["complete"])
        self.assertEqual(discover.call_count, 2)
        self.assertEqual(pool.incomplete_sources, 1)
        self.assertFalse(pool.failed)
        self.assertEqual([item[0] for item in pool.items], ["no-site-2"])

    def test_failed_source_region_is_counted_as_partial_hint_coverage(self):
        from verified_fill import fill_verified
        from no_website_priority import HintPool
        from dedupe_preflight import candidate_identity
        registry = [{"identity": candidate_identity({"name_hint": n}),
                     "status": "sent", "row_number": i}
                    for i, n in enumerate(("Old fixture A", "Old fixture B"), 2)]
        pool = HintPool([list(HEADERS)])
        discover = Mock(side_effect=RuntimeError("fixture source unavailable"))
        with self.assertRaisesRegex(RuntimeError, "source_unavailable"):
            fill_verified("Delft", ["vakbedrijven"], 25, target=1,
                          discoverer=discover, verifier=Mock(),
                          load_registry=lambda: registry, hint_pool=pool)
        self.assertEqual(discover.call_count, 1)
        self.assertEqual(pool.incomplete_sources, 1)
        self.assertFalse(pool.failed)

    def test_one_source_call_preserves_verified_capacity_and_no_site_hint(self):
        from verified_fill import fill_verified
        from no_website_priority import HintPool
        from test_verified_fill_100 import hint, approved
        from dedupe_preflight import candidate_identity
        registry = [{"identity": candidate_identity({"name_hint": n}),
                     "status": "sent", "row_number": i}
                    for i, n in enumerate(("Old fixture A", "Old fixture B"), 2)]
        pool = HintPool([list(HEADERS)])
        missing = row("New fixture painter", "no-site-1")
        discover = Mock(return_value={"candidates": [hint(1), hint(2)],
                                     "website_not_listed": [missing],
                                     "download_diagnostics": {"website_reference_status": "COMPLETE"}})
        verifier = Mock(side_effect=approved)
        result = fill_verified("Delft", ["vakbedrijven"], 25, target=2,
                               discoverer=discover, verifier=verifier,
                               load_registry=lambda: registry, hint_pool=pool)
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["approved"]), 2)
        discover.assert_called_once()
        self.assertTrue(discover.call_args.kwargs["require_website"])
        self.assertTrue(discover.call_args.kwargs["include_website_hints"])
        self.assertEqual(pool.items[0][0], "no-site-1")
        self.assertEqual(verifier.call_count, 2)
        self.assertTrue(all(call.args[0].get("website_hint") for call in verifier.call_args_list))

    def test_unavailable_crosscheck_blocks_only_optional_hint_branch(self):
        from verified_fill import fill_verified
        from no_website_priority import HintPool
        from test_verified_fill_100 import hint, approved
        from dedupe_preflight import candidate_identity
        registry = [{"identity": candidate_identity({"name_hint": n}),
                     "status": "sent", "row_number": i}
                    for i, n in enumerate(("Old fixture A", "Old fixture B"), 2)]
        pool = HintPool([list(HEADERS)])
        discover = Mock(return_value={"candidates": [hint(1)],
                                      "website_not_listed": [row("Fixture painter", "missing-1")],
                                      "download_diagnostics": {"website_reference_status": "BLOCKED",
                                                               "website_reference_download_attempts": 1}})
        result = fill_verified("Delft", ["vakbedrijven"], 25, target=1,
                               discoverer=discover, verifier=Mock(side_effect=approved),
                               load_registry=lambda: registry, hint_pool=pool)
        self.assertTrue(result["complete"])
        self.assertFalse(pool.failed)
        self.assertEqual(pool.incomplete_sources, 1)
        self.assertEqual(pool.items, [])
        self.assertEqual(result["counts"]["website_reference_blocked"], 1)
        self.assertEqual(result["counts"]["website_reference_download_attempts"], 1)

    def test_pool_cap_history_and_fresh_suppression(self):
        from no_website_priority import HintPool, SOURCE
        from dedupe_preflight import candidate_identity
        from unittest.mock import patch
        old = ["11", "old", "Old painter", "Breda", "schilders", SOURCE, STATUS,
               "2026-01-01T00:00:00+00:00"]
        registry = [{"identity": candidate_identity({"name_hint": n}),
                     "status": "sent", "row_number": i}
                    for i, n in enumerate(("Old fixture A", "Old fixture B"), 2)]
        pool = HintPool([list(HEADERS), old])
        first = row("First painter", "first")
        first["discovery_email_candidates"] = [{"email":"info@first.invalid"}]
        pool.capture([row("Old painter", "new-id"), first] +
                     [row("Painter " + str(i), str(i)) for i in range(30)], registry)
        self.assertEqual(len(pool.items), 25)
        pool.incomplete_sources = 1
        self.assertFalse(pool.needs_more)
        fresh = registry + [{"identity": candidate_identity({"email":"info@first.invalid"}),
                             "status":"optout", "row_number":4}]
        with patch("private_candidate_handoff.authorized_writer", return_value=Mock()), \
             patch("no_website_priority.store_hints", return_value=24) as store:
            self.assertEqual(pool.save_after_verified_readback("123", fresh), 24)
            self.assertEqual(len(store.call_args.args[-1]), 24)
            self.assertNotIn("first", [x[0] for x in store.call_args.args[-1]])
            self.assertNotIn("new-id", [x[0] for x in store.call_args.args[-1]])

if __name__=="__main__":
    unittest.main()
