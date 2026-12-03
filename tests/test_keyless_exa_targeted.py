import unittest
from unittest.mock import Mock
from urllib.parse import urlsplit
from probe_keyless_exa import ProbeError
from probe_keyless_exa_targeted import Targeted, CONTROLS, DOMAINS, is_platform_hint

class TargetedSearchTests(unittest.TestCase):
    def test_restricted_queries_and_domains(self):
        client = Targeted()
        client.call = Mock(return_value={"structuredContent":{"results":[
            {"url":"https://www.google.com/maps/place/fixture"}]}})
        result = client.search_fixture(CONTROLS[0], "google")
        self.assertTrue(is_platform_hint("google", result[0]))
        args = client.call.call_args.args[1]["arguments"]
        self.assertEqual(args["includeDomains"], DOMAINS["google"])
        self.assertEqual(args["numResults"], 5)
        self.assertEqual(client.path, "/mcp?tools=web_search_advanced_exa")
        with self.assertRaises(ProbeError):
            client.search_fixture("unapproved company", "google")
        self.assertEqual(client.call.call_count, 1)

    def test_hint_never_matches_spoofed_or_search_url(self):
        for url in ("https://google.com.invalid/maps/place/x", "https://google.com/maps/search/x",
                    "https://google.com/maps/dir/x", "https://example.invalid/maps/place/x"):
            self.assertFalse(is_platform_hint("google", urlsplit(url)))
        self.assertFalse(is_platform_hint("chatgpt", urlsplit("https://chatgpt.com.invalid/")))

    def test_malformed_advanced_result_fails_closed(self):
        client = Targeted()
        for value in ({"isError":True}, {"content":[{"text":"quota error"}]},
                      {"structuredContent":{}}, {"content":[]}):
            client.call = Mock(return_value=value)
            with self.assertRaises(ProbeError):
                client.search_fixture(CONTROLS[0], "chatgpt")

    def test_json_result_fallback(self):
        client = Targeted()
        client.call = Mock(return_value={"content":[{"text":
            '{"results":[{"url":"https://chatgpt.com/"}]}'}]})
        self.assertTrue(is_platform_hint("chatgpt",
            client.search_fixture(CONTROLS[0], "chatgpt")[0]))
