"""Network-free tests for domain MX classification and safe scope."""
import unittest
from unittest.mock import Mock
import dns.exception
import dns.resolver

from email_mx_diagnostic import classify_domain


class Row:
    def __init__(self, exchange):
        self.exchange = exchange


class MXTests(unittest.TestCase):
    def test_mx_with_resolvable_exchange(self):
        resolver = Mock()
        resolver.resolve.side_effect = [[Row("mx.example.test.")], [object()]]
        self.assertEqual(classify_domain("example.test", resolver), "MX_PRESENT")

    def test_null_mx(self):
        resolver = Mock()
        resolver.resolve.return_value = [Row(".")]
        self.assertEqual(classify_domain("example.test", resolver), "NULL_MX")

    def test_implicit_mx_when_no_mx_but_domain_address_exists(self):
        resolver = Mock()
        resolver.resolve.side_effect = [dns.resolver.NoAnswer(), [object()]]
        self.assertEqual(classify_domain("example.test", resolver), "IMPLICIT_MX")

    def test_no_mail_route_without_mx_or_address(self):
        resolver = Mock()
        resolver.resolve.side_effect = [dns.resolver.NoAnswer(), dns.resolver.NoAnswer(), dns.resolver.NoAnswer()]
        self.assertEqual(classify_domain("example.test", resolver), "NO_MAIL_ROUTE")

    def test_nxdomain(self):
        resolver = Mock()
        resolver.resolve.side_effect = dns.resolver.NXDOMAIN()
        self.assertEqual(classify_domain("example.test", resolver), "DOMAIN_NXDOMAIN")

    def test_dns_timeout_is_unknown_not_invalid(self):
        resolver = Mock()
        resolver.resolve.side_effect = dns.exception.Timeout()
        self.assertEqual(classify_domain("example.test", resolver), "DNS_TEMPORARY")

    def test_mx_exchange_without_address_is_unusable(self):
        resolver = Mock()
        resolver.resolve.side_effect = [[Row("mx.example.test.")],
                                        dns.resolver.NoAnswer(), dns.resolver.NoAnswer()]
        self.assertEqual(classify_domain("example.test", resolver), "MX_UNUSABLE")

    def test_invalid_domain_fails_closed(self):
        self.assertEqual(classify_domain("not a domain"), "DNS_TEMPORARY")


if __name__ == "__main__":
    unittest.main()
