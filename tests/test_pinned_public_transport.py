"""Pinned endpoint contract and hostile DNS, TLS and redirect regression tests."""
import ssl
import unittest
from unittest.mock import Mock, patch
import requests
import urllib3
import public_http_transport as transport
import verify_official_lead as verifier
import email_publication_audit as audit
from test_url_safety import resolver_for
from url_safety import resolve_public_endpoint

OPTS = dict(timeout=(4, 7), headers={"User-Agent": "Fixture/1.0", "Authorization": "never"},
            stream=True, allow_redirects=False)


class TransportTests(unittest.TestCase):
    def test_numeric_endpoint_tls_identity_no_proxy_or_retry(self):
        resolver = Mock(side_effect=[
            resolver_for(["93.184.216.34"])("fixture.invalid",443),
            resolver_for(["127.0.0.1"])("fixture.invalid",443)])
        pool = Mock()
        pool.urlopen.return_value = Mock(status=200,headers={"Content-Type":"text/html"})
        with patch("url_safety.socket.getaddrinfo",resolver), \
             patch.object(transport.urllib3,"HTTPSConnectionPool",return_value=pool) as make:
            response = transport.pinned_get("https://fixture.invalid/contact?x=1",**OPTS)
            response.close()
        resolver.assert_called_once()
        self.assertEqual(make.call_args.args,("93.184.216.34",))
        self.assertEqual(make.call_args.kwargs["server_hostname"],"fixture.invalid")
        self.assertEqual(make.call_args.kwargs["assert_hostname"],"fixture.invalid")
        self.assertEqual(make.call_args.kwargs["cert_reqs"],ssl.CERT_REQUIRED)
        self.assertTrue(make.call_args.kwargs["ca_certs"])
        self.assertEqual(pool.urlopen.call_args.args,("GET","/contact?x=1"))
        kw=pool.urlopen.call_args.kwargs
        self.assertEqual(kw["headers"]["Host"],"fixture.invalid")
        self.assertNotIn("Authorization",kw["headers"])
        self.assertIs(kw["redirect"],False)
        self.assertIs(kw["retries"],False)
        self.assertIs(kw["preload_content"],False)
        pool.close.assert_called_once()

    def test_mixed_answers_and_transitional_ipv6_never_connect(self):
        for addresses in [["93.184.216.34","127.0.0.1"],["64:ff9b::7f00:1"],
                          ["2002:7f00:1::"],["::ffff:93.184.216.34"]]:
            with patch("url_safety.socket.getaddrinfo",resolver_for(addresses)), \
                 patch.object(transport.urllib3,"HTTPSConnectionPool") as make:
                with self.assertRaises(requests.RequestException):
                    transport.pinned_get("https://fixture.invalid/",**OPTS)
                make.assert_not_called()

    def test_tls_failure_never_falls_back_to_unverified_transport(self):
        pool=Mock()
        pool.urlopen.side_effect=urllib3.exceptions.SSLError("private exception")
        with patch("url_safety.socket.getaddrinfo",resolver_for(["93.184.216.34"])), \
             patch.object(transport.urllib3,"HTTPSConnectionPool",return_value=pool):
            with self.assertRaisesRegex(requests.RequestException,"public_connection_unavailable"):
                transport.pinned_get("https://fixture.invalid/",**OPTS)
        pool.urlopen.assert_called_once()
        pool.close.assert_called_once()

    def test_real_session_and_guarded_session_use_pin_transport(self):
        with requests.Session() as session, patch.object(transport,"pinned_get") as get:
            get.return_value=Mock(status_code=200)
            transport.public_get(session,"https://fixture.invalid/",**OPTS)
            guard=audit.GuardedSession(session,True,"fixture.invalid","https://fixture.invalid/")
            guard.get("https://fixture.invalid/",**OPTS)
            transport.public_get(requests,"https://fixture.invalid/",**OPTS)
            self.assertEqual(get.call_count,3)
        injected=Mock(spec=requests.Session)
        transport.public_get(injected,"https://fixture.invalid/",**OPTS)
        injected.get.assert_called_once()

    def test_stream_errors_are_bounded_and_closed(self):
        response=Mock()
        response.stream.side_effect=urllib3.exceptions.ReadTimeoutError(None,None,"private")
        pool=Mock()
        wrapped=transport.PinnedResponse(response,pool)
        with self.assertRaisesRegex(requests.Timeout,"public_stream_timeout"):
            list(wrapped.iter_content())
        wrapped.close()
        pool.close.assert_called_once()

    def test_delegated_404_preserves_verified_origins_only(self):
        redirect=Mock(status_code=301,headers={"Location":"https://www.fixture.invalid/robots.txt"})
        missing=Mock(status_code=404)
        client=Mock()
        client.get.side_effect=[redirect,missing]
        with patch.object(verifier,"_safe_same_site",return_value=True):
            policy=verifier._robots_policy("http://fixture.invalid/",client)
        self.assertTrue(verifier.robots_allows(policy,"http://fixture.invalid/","http://fixture.invalid/"))
        self.assertTrue(verifier.robots_allows(policy,"http://fixture.invalid/","https://www.fixture.invalid/contact"))
        self.assertFalse(verifier.robots_allows(policy,"http://fixture.invalid/","https://fixture.invalid/contact"))
