import unittest
from probe_keyless_exa import decode_response, result_urls, ProbeError, Client


class ExaProbeTests(unittest.TestCase):
    def test_json_and_sse_transport(self):
        message = b'{"jsonrpc":"2.0","id":7,"result":{"ok":true}}'
        self.assertEqual(decode_response(message, "application/json", 7), {"ok": True})
        self.assertEqual(decode_response(b"event: message\ndata: "+message+b"\n\n",
                                         "text/event-stream", 7), {"ok": True})
        with self.assertRaises(ProbeError):
            decode_response(message, "application/json", 8)

    def test_structured_and_text_urls_only(self):
        self.assertEqual(result_urls({"structuredContent":{"results":[
            {"url":"https://example.invalid/page"}]}})[0].hostname, "example.invalid")
        data = {"content":[{"type":"text","text":
                "Title: Fixture\nURL: https://example.invalid/\nText: https://other.invalid"}]}
        self.assertEqual([p.hostname for p in result_urls(data)], ["example.invalid"])

    def test_invalid_urls_and_provider_errors(self):
        for url in ("https://user@google.com/maps/place/example", "file:///tmp/x",
                    "https://example.invalid:8080/", "https://example.invalid/a b"):
            with self.assertRaises(ProbeError):
                result_urls({"structuredContent":{"results":[{"url":url}]}})
        with self.assertRaises(ProbeError):
            result_urls({"isError":True,"content":[]})
        with self.assertRaises(ProbeError):
            result_urls({"structuredContent":{"results":[
                {"url":"https://example.invalid/"+str(i)} for i in range(6)]}})

    def test_nonfixture_query_never_calls_network(self):
        with self.assertRaises(ProbeError):
            Client().search("private prospect")
