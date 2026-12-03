"""Equivalence and work-count controls for the private validation index."""
import unittest
from dedupe_preflight import DomainOverlapIndex, domains_match

HOSTS = (
    "", "invalid", "example.invalid", "shop.example.invalid",
    "other.example.invalid", "x.shop.example.invalid", "example2.invalid",
    "notexample.invalid", "example.invalid.attacker.invalid", "a.b.invalid",
    "b.invalid", "a..b.invalid", ".b.invalid", "b.invalid.", ".", "a.",
    "a..", "A.B.invalid", "127.0.0.1", "::1",
)

class DomainIndexTests(unittest.TestCase):
    def test_every_ordered_pair_preserves_existing_relation(self):
        for stored in HOSTS:
            index = DomainOverlapIndex()
            index.add(stored)
            for query in HOSTS:
                with self.subTest(stored=stored, query=query):
                    self.assertEqual(index.matches(query), domains_match(query, stored))

    def test_incremental_queries_match_legacy_set_scan(self):
        for sequence in (HOSTS, HOSTS[::-1], HOSTS[::2] + HOSTS[1::2]):
            index = DomainOverlapIndex()
            previous = set()
            for stored in sequence:
                index.add(stored)
                previous.add(stored)
                for query in HOSTS:
                    self.assertEqual(index.matches(query),
                        any(domains_match(query, known) for known in previous))

    def test_sibling_and_parent_rules(self):
        index = DomainOverlapIndex()
        index.update(["shop.example.invalid", "a.other.invalid"])
        self.assertFalse(index.matches("www.example.invalid"))
        self.assertFalse(index.matches("b.other.invalid"))
        self.assertTrue(index.matches("example.invalid"))
        self.assertTrue(index.matches("x.shop.example.invalid"))
        self.assertTrue(index.matches("shop.example.invalid"))

    def test_two_thousand_distinct_hosts_match_legacy_without_pair_scan(self):
        index = DomainOverlapIndex()
        previous = []
        legacy_pairs = indexed_queries = 0
        for n in range(2000):
            host = f"branch-{n}.invalid"
            # Explicitly compare every old candidate for a nonmatch.
            legacy = False
            for known in previous:
                legacy_pairs += 1
                legacy = legacy or domains_match(host, known)
            self.assertFalse(legacy)
            self.assertEqual(index.matches(host), legacy)
            indexed_queries += 1
            index.add(host)
            previous.append(host)
        self.assertEqual(legacy_pairs, 1999000)
        self.assertEqual(indexed_queries, 2000)
        print(f"DOMAIN_INDEX_PARITY=PASS hosts=2000 legacy_pair_checks={legacy_pairs} indexed_queries={indexed_queries}")
