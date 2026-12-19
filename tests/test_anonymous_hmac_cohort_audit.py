"""Synthetic-only audit entrypoint contract; no credentials or network."""
import unittest
from unittest.mock import patch
from anonymous_hmac_cohort_audit import execute


class AnonymousHmacCohortTests(unittest.TestCase):
    def test_fixed_cohort_and_aggregate_only(self):
        row = ['50084874460', 'synthetic', 'https://example.org', 'info@example.org']
        counts = {'register':'HistoricalHmacV2','register_records':1128,'compared':31,'hits':0,'checked_at':'synthetic','legacy_register':'NOT_VERIFIED'}
        with patch('anonymous_hmac_cohort_audit.read_history_approved',
                   return_value=([['history']], [['header']] + [row] * 31)), \
             patch('anonymous_hmac_cohort_audit.anonymous_hmac_audit', return_value=counts):
            result = execute(session=object())
        self.assertEqual(result, counts)
        self.assertNotIn('example.org', str(result))

    def test_wrong_run_fails_closed(self):
        row = ['wrong', 'synthetic', 'https://example.org', 'info@example.org']
        with patch('anonymous_hmac_cohort_audit.read_history_approved',
                   return_value=([['history']], [['header']] + [row] * 31)):
            with self.assertRaisesRegex(RuntimeError, 'anonymous_hmac_cohort_mismatch'):
                execute(session=object())

    def test_incomplete_v2_fails_closed(self):
        row = ['50084874460', 'synthetic', 'https://example.org', 'info@example.org']
        with patch('anonymous_hmac_cohort_audit.read_history_approved',
                   return_value=([['history']], [['header']] + [row] * 31)), \
             patch('anonymous_hmac_cohort_audit.anonymous_hmac_audit',
                   return_value={'register_records':1127,'compared':31,'hits':0}):
            with self.assertRaisesRegex(RuntimeError,'anonymous_hmac_count_mismatch'):
                execute(session=object())
