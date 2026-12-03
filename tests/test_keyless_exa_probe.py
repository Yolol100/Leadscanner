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

    def test_boolean_rpc_id_is_not_integer_request(self):
        with self.assertRaises(ProbeError):
            decode_response(b'{"jsonrpc":"2.0","id":true,"result":{}}', "application/json", 1)

    def test_malformed_and_failed_rpc_is_not_evidence(self):
        for raw in (b'{"id":7,"error":{"code":429}}', b'{"id":8,"result":{}}'):
            with self.assertRaises(ProbeError):
                decode_response(raw, "application/json", 7)

    def test_http_failure_never_retries_or_uses_paid_credentials(self):
        from unittest.mock import patch, Mock
        for status in (301, 401, 402, 403, 429, 500, 503):
            response = Mock(status=status)
            conn = Mock()
            conn.getresponse.return_value = response
            with patch("probe_keyless_exa.http.client.HTTPSConnection", return_value=conn) as connect:
                with self.assertRaisesRegex(ProbeError, "http_" + str(status)):
                    Client().call("tools/list", {})
                connect.assert_called_once_with("mcp.exa.ai", timeout=25)
                conn.request.assert_called_once()
                self.assertEqual(conn.request.call_args.args[:2], ("POST", "/mcp?tools=web_search_exa"))
                headers = conn.request.call_args.kwargs["headers"]
                self.assertEqual(set(headers), {"Content-Type", "Accept"})
                response.read.assert_not_called()
                conn.close.assert_called_once()

    def test_timeout_closes_connection_without_retry(self):
        from unittest.mock import patch, Mock
        conn = Mock()
        conn.getresponse.side_effect = TimeoutError("provider")
        with patch("probe_keyless_exa.http.client.HTTPSConnection", return_value=conn) as connect:
            with self.assertRaises(TimeoutError):
                Client().call("tools/list", {})
            connect.assert_called_once()
            conn.request.assert_called_once()
            conn.close.assert_called_once()

    def test_batch_stops_at_first_quota_failure_and_hides_payload(self):
        from unittest.mock import patch, Mock
        from contextlib import redirect_stdout
        from io import StringIO
        from probe_keyless_exa import main, BRANCH, CONTROLS
        from urllib.parse import urlsplit
        client = Mock()
        client.search.side_effect = [[urlsplit("https://www.rijksmuseum.nl/")], ProbeError("http_429")]
        out = StringIO()
        with patch("probe_keyless_exa.Client", return_value=client), patch.dict(
                "os.environ", {"GITHUB_EVENT_NAME":"push", "GITHUB_REF":BRANCH,
                               "GITHUB_RUN_ATTEMPT":"1"}, clear=True), redirect_stdout(out):
            self.assertEqual(main(), 1)
        self.assertEqual(client.search.call_count, 2)
        self.assertIn("BLOCKED reason=http_429 queries=1", out.getvalue())
        self.assertNotIn(CONTROLS[0][0], out.getvalue())
        self.assertNotIn("rijksmuseum.nl", out.getvalue())
