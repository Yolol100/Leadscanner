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

class StandaloneHintTests(unittest.TestCase):
    def test_standalone_reuses_bounded_source_and_refreshes_suppression(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from no_website_priority import run
        from leads_chat_command import NO_WEBSITE_MODE, REPO, ISSUE, OWNER
        from dedupe_preflight import candidate_identity
        event = {"action": "created", "repository": {"full_name": REPO},
                 "issue": {"number": ISSUE}, "comment": {"user": {"login": OWNER},
                 "body": "LEADS_CHAT_V2:" + NO_WEBSITE_MODE + ":r-" + "a"*32}}
        registry = [{"identity": candidate_identity({"name_hint": n}), "status": "sent", "row_number": i}
                    for i, n in enumerate(("Old fixture A", "Old fixture B"), 2)]
        new = row("New fixture", "new-1")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "event.json"
            path.write_text(json.dumps(event))
            env = {"GITHUB_EVENT_PATH": str(path), "GITHUB_EVENT_NAME": "issue_comment",
                   "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1",
                   "STANDALONE_NO_WEBSITE": "true", "EXPECTED_LEAD_GOAL": ""}
            with patch.dict("os.environ", env), \
                 patch("no_website_priority._ensure_tab"), \
                 patch("no_website_priority._read", return_value=[list(HEADERS)]), \
                 patch("no_website_priority.store_hints", return_value=1) as store, \
                 patch("approved_handoff._read_history") as history:
                discover = Mock(return_value={"candidates": [new]})
                reader = Mock(return_value=registry)
                result = run(session=Mock(), discoverer=discover, read_registry=reader)
                self.assertEqual(result["added"], 1)
                self.assertEqual(discover.call_count, 4)
                self.assertEqual(reader.call_count, 2)
                self.assertEqual(len(store.call_args.args[-1]), 1)
                history.assert_not_called()
            with patch.dict("os.environ", {**env, "STANDALONE_NO_WEBSITE": ""}):
                with self.assertRaisesRegex(RuntimeError, "owner_gate"):
                    run(session=Mock(), discoverer=Mock(), read_registry=Mock())


if __name__=="__main__":
    unittest.main()
