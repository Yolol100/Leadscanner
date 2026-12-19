"""Offline synthetic tests; no credentials, network, or production data."""
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from historical_v2 import token
from registry_readonly import anonymous_hmac_audit


class AnonymousHmacAuditTests(unittest.TestCase):
    def test_counts_only_and_no_identity_leak(self):
        key = b'x' * 32
        record = {'v2_key': key, 'v2_emails': {token(key, 'email', 'hit@example.org')},
                  'v2_official': set(), 'v2_corporate': set()}
        identities = [
            {'emails': {'hit@example.org'}, 'domains': {'example.org'}},
            {'emails': {'miss@example.net'}, 'domains': {'example.net'}}]
        with patch('registry_readonly.read_production_state', return_value=record), \
             patch('registry_readonly.read_values', return_value=[['synthetic']]), \
             patch('historical_v2.parse_rows', return_value={'count': 1128}):
            result = anonymous_hmac_audit(identities, session=object(),
                clock=lambda: datetime(2026, 12, 19, tzinfo=timezone.utc))
        self.assertEqual((result['register_records'], result['compared'], result['hits']),
                         (1128, 2, 1))
        self.assertEqual(result['legacy_register'], 'NOT_VERIFIED')
        self.assertNotIn('hit@example.org', str(result))
        self.assertNotIn('key', str(result))

    def test_missing_credentials_fail_closed(self):
        with patch('registry_readonly.authorized_session', side_effect=RuntimeError('registry_credentials_missing')):
            with self.assertRaisesRegex(RuntimeError, 'registry_credentials_missing'):
                anonymous_hmac_audit([])

class DualHmacAuditTests(unittest.TestCase):
    def test_legacy_reader_missing_credentials_fails_closed(self):
        from registry_readonly import anonymous_dual_hmac_audit
        with patch('registry_readonly.authorized_session',
                   side_effect=RuntimeError('registry_credentials_missing')):
            with self.assertRaisesRegex(RuntimeError, 'audit_stage_v2_blocked'):
                anonymous_dual_hmac_audit([])

    def test_synthetic_both_registers_hit_and_no_hit(self):
        from registry_readonly import anonymous_dual_hmac_audit
        identities = [{'emails': {'one@example.org'}, 'domains': {'example.org'}},
                      {'emails': {'two@example.net'}, 'domains': {'example.net'}}]
        v2 = {'register': 'HistoricalHmacV2', 'register_records': 1128,
              'compared': 2, 'hits': 1, 'checked_at': '2026-12-19T00:00:00+00:00'}
        legacy = lambda identities, session=None: {'register_records': 1128,
                                                     'compared': len(identities), 'hits': 0}
        with patch('registry_readonly.anonymous_hmac_audit', return_value=v2):
            result = anonymous_dual_hmac_audit(identities, legacy_reader=legacy, session=object())
        self.assertEqual(result['HistoricalHmac']['hits'], 0)
        self.assertEqual(result['HistoricalHmacV2']['hits'], 1)
        self.assertEqual(result['total_hit_events'], 1)
        self.assertNotIn('example.org', str(result))

    def test_incomplete_legacy_reader_blocks(self):
        from registry_readonly import anonymous_dual_hmac_audit
        with patch('registry_readonly.anonymous_hmac_audit', return_value={
            'compared': 2, 'hits': 0, 'register_records': 1128, 'checked_at': 'synthetic'}):
            with self.assertRaisesRegex(RuntimeError, 'historical_legacy_audit_incomplete'):
                anonymous_dual_hmac_audit([{}, {}], session=object(),
                    legacy_reader=lambda identities, session=None: {'register_records': 24,
                                                                    'compared': 2, 'hits': 0})

    def test_legacy_reader_synthetic_hit_and_no_hit(self):
        from registry_readonly import anonymous_legacy_hmac_audit
        from historical_suppression import token, key_check, VERSION, HEADERS
        key = b'synthetic-only-key'
        values = [HEADERS,
                  [VERSION, key_check(key), token(key, 'source', 'synthetic-source'),
                   token(key, 'email', 'one@example.org'), token(key, 'domain', 'example.org')]]
        with patch('historical_suppression.hmac_key', return_value=key), \
             patch('registry_readonly.read_values', return_value=values), \
             patch('historical_suppression.SOURCE_TOTAL', 1):
            from historical_suppression import validate_rows
            # The real validator checks the complete count, with synthetic total=1.
            identities = [{'emails': {'one@example.org'}, 'domains': {'example.org'}},
                          {'emails': {'two@example.net'}, 'domains': {'example.net'}}]
            result = anonymous_legacy_hmac_audit(identities, session=object())
        self.assertEqual((result['register_records'], result['compared'], result['hits']), (1, 2, 1))


class HistoricalV1KeySeparationTests(unittest.TestCase):
    def test_no_fallback_to_current_service_account(self):
        import os
        from historical_suppression import hmac_key
        with patch.dict(os.environ, {
                'LEAD_HISTORICAL_HMAC_V1_SERVICE_ACCOUNT_JSON': '',
                'LEAD_REGISTRY_SERVICE_ACCOUNT_JSON': 'synthetic-current-only',
                'GOOGLE_SERVICE_ACCOUNT_JSON': 'synthetic-current-only'}):
            with self.assertRaisesRegex(RuntimeError,
                                        'historical_suppression_service_account_missing'):
                hmac_key()
