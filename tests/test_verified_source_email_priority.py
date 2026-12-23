import unittest
from unittest.mock import Mock
from dedupe_preflight import candidate_identity
from target_scope import DEFAULT_LEAD_KEYWORDS
from test_verified_fill_100 import hint, approved
from verified_fill import fill_verified, RunScanMemo, _source_general_email_hint


def hinted(row, address=None, source='overture'):
    return dict(row, discovery_email_candidates=[
        {'email': address or approved(row)['email'], 'source': source}])


def run(rows, verify, *, target=5, registry=(), keywords=None, budget=None, memo=None):
    return fill_verified('Delft', keywords or ['vakbedrijven'], 8, target=target,
        max_site_checks=budget, discoverer=Mock(return_value={'candidates': rows}),
        verifier=verify, load_registry=lambda: list(registry), scan_memo=memo)


class SourceEmailPriorityTests(unittest.TestCase):
    def reconcile(self, r):
        c = r['counts']
        for suffix, total in (('checked', 'sites_checked'), ('approved', 'approved')):
            self.assertEqual(c['source_email_hint_' + suffix] +
                             c['source_email_unhinted_' + suffix], c[total])
            self.assertEqual(c['online_' + suffix] + c['secondary_' + suffix], c[total])
        self.assertEqual(r['emails_sent'], 0)
        self.assertEqual(r['mailbox_writes'], 0)

    def test_same_domain_general_source_only(self):
        for addr, src, want in [
            ('info@fictief-0.nl', 'overture', True),
            ('CONTACT@FICTIEF-0.NL', 'overture', True),
            ('info@anders.nl', 'overture', False),
            ('jan@fictief-0.nl', 'overture', False),
            ('info@fictief-0.nl', 'other', False),
            ('info@fictief-0.nl', None, False),
            ('info@fictief-0.nl.evil.nl', 'overture', False),
            ('info@sub.fictief-0.nl', 'overture', False),
            ('bad address', 'overture', False),
        ]:
            self.assertEqual(_source_general_email_hint(hinted(hint(0), addr, src),
                                                       'fictief-0.nl'), want)

    def test_same_five_with_fewer_checks_and_false_positives(self):
        rows = [hint(i) for i in range(24)]
        for i in (2, 4, 17, 18, 19, 20, 21):
            rows[i] = hinted(rows[i])
        wanted = [approved(rows[i]) for i in range(17, 22)]
        verify = Mock(side_effect=lambda r: approved(r) if approved(r) in wanted else None)
        r = run(rows, verify)
        self.reconcile(r)
        self.assertEqual(r['approved'], wanted)
        self.assertEqual(r['counts']['sites_checked'], 8)
        self.assertEqual(r['counts']['source_email_hint_checked'], 7)
        self.assertEqual(r['counts']['source_email_hint_approved'], 5)
        baseline_rows = [{k: v for k, v in row.items()
                          if k != 'discovery_email_candidates'} for row in rows]
        baseline = run(baseline_rows, verify)
        self.reconcile(baseline)
        self.assertEqual(baseline['approved'], wanted)
        self.assertEqual(baseline['counts']['sites_checked'], 24)

    def test_unhinted_fallback_and_budget(self):
        rows = [hinted(hint(0)), hinted(hint(1)), hinted(hint(2), 'info@anders.nl'),
                hint(3), hint(4), hint(5)]
        wanted = [approved(x) for x in rows[2:]]
        verify = Mock(side_effect=lambda r: approved(r) if approved(r) in wanted else None)
        r = run(rows, verify, target=4, budget=6)
        self.reconcile(r)
        self.assertEqual(r['approved'], wanted)
        self.assertEqual(r['counts']['source_email_hint_approved'], 0)
        r = run(rows, verify, target=4, budget=3)
        self.reconcile(r)
        self.assertEqual(r['counts']['sites_checked'], 3)

    def test_sector_duplicate_alternate_suppression_priority(self):
        row = dict(hint(0), category_hint='webshop')
        duplicate = hinted(dict(row, overture_id='duplicate'))
        alternate = hinted(dict(hint(1), website_hint=row['website_hint'],
                                category_hint='webshop'))
        secondary = hinted(dict(hint(2), category_hint='restaurant'))
        suppressed = hinted(dict(hint(3), category_hint='webshop'))
        registry = [{'identity': candidate_identity(suppressed),
                     'row_number': 1, 'status': 'opt_out'}]
        verify = Mock(side_effect=approved)
        r = run([secondary, row, duplicate, alternate, suppressed], verify,
                target=1, registry=registry, keywords=list(DEFAULT_LEAD_KEYWORDS))
        self.reconcile(r)
        self.assertEqual(r['approved'], [approved(row)])
        self.assertEqual(r['counts']['duplicates'], 1)
        self.assertEqual(r['counts']['previously_used'], 1)
        self.assertEqual(r['counts']['online_checked'], 1)
        self.assertEqual(r['counts']['secondary_checked'], 0)
        verify.assert_called_once_with(row)

    def test_memo_rejections_not_counted_twice(self):
        rows = [hinted(hint(0)), hinted(hint(1)), hint(2)]
        memo = RunScanMemo()
        verify = Mock(side_effect=lambda row: approved(row) if row == rows[2] else None)
        first = run(rows, verify, target=1, memo=memo)
        second = run(rows, verify, target=1, memo=memo)
        for r in (first, second):
            self.reconcile(r)
            self.assertEqual(len(r['approved']), 1)
        self.assertEqual(first['counts']['sites_checked'], 3)
        self.assertEqual(second['counts']['sites_checked'], 1)
        self.assertEqual(second['counts']['source_email_hint_checked'], 0)
        self.assertEqual(second['counts']['reused_rejections'], 2)

    def test_stop_after_exact_target_counts_full_wave(self):
        rows = [hinted(hint(i)) for i in range(10)]
        r = run(rows, Mock(side_effect=approved), target=5)
        self.reconcile(r)
        self.assertEqual(len(r['approved']), 5)
        self.assertEqual(r['counts']['sites_checked'], 6)
        self.assertEqual(r['counts']['source_email_hint_approved'], 5)
