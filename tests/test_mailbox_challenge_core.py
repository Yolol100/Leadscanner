"""No-network security tests for the offline mailbox challenge core."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import ast
import unittest
from mailbox_challenge_core import InMemoryChallengeStore, confirm_post, issue_challenge, preview_get

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
SECRET = b"test-only-secret-material-32-bytes-minimum"

class MailboxChallengeCoreTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryChallengeStore()
        self.kwargs = dict(secret=SECRET, lead_key="lead-opaque-001", address="Info@Example.nl", suppressed=False, now=NOW)
    def issue(self):
        result = issue_challenge(self.store, **self.kwargs)
        self.assertEqual(result.status, "PREPARED_NOT_SENT")
        return result
    def test_issue_stores_only_hmacs_and_no_delivery_receipt(self):
        result = self.issue()
        self.assertEqual(len(result.token), 43)
        item = self.store.get(result.verification_id)
        self.assertNotIn("example.nl", repr(item).casefold())
        self.assertNotIn(result.token, repr(item))
        self.assertTrue(item.token_hmac and item.address_hmac and item.lead_key_hmac)
        self.assertEqual(item.status, "PENDING")
        self.assertEqual(result.expires_at, NOW + timedelta(hours=24))
    def test_suppressed_address_never_gets_challenge(self):
        result = issue_challenge(self.store, **{**self.kwargs, "suppressed": True})
        self.assertEqual(result.status, "SUPPRESSED")
        self.assertIsNone(result.token)
        self.assertEqual(self.store._items, {})
    def test_get_link_scanner_never_verifies(self):
        result = self.issue()
        preview = preview_get(self.store, result.verification_id)
        self.assertEqual(preview.status, "CONFIRMATION_REQUIRED")
        self.assertFalse(preview.verified)
        self.assertEqual(self.store.get(result.verification_id).status, "PENDING")
    def test_explicit_post_confirms_exact_address_and_lead(self):
        result = self.issue()
        confirmed = confirm_post(self.store, secret=SECRET, verification_id=result.verification_id, token=result.token, lead_key="lead-opaque-001", address="info@example.nl", suppressed=False, now=NOW + timedelta(minutes=1))
        self.assertEqual(confirmed.status, "VERIFIED")
        self.assertTrue(confirmed.verified)
        self.assertEqual(self.store.get(result.verification_id).status, "VERIFIED")
    def test_wrong_address_or_lead_does_not_consume(self):
        result = self.issue()
        for lead, address in (("other-lead", "info@example.nl"), ("lead-opaque-001", "other@example.nl")):
            mismatch = confirm_post(self.store, secret=SECRET, verification_id=result.verification_id, token=result.token, lead_key=lead, address=address, suppressed=False, now=NOW + timedelta(minutes=1))
            self.assertEqual(mismatch.status, "MISMATCH")
            self.assertEqual(self.store.get(result.verification_id).status, "PENDING")
    def test_expired_challenge_is_not_consumed(self):
        result = self.issue()
        expired = confirm_post(self.store, secret=SECRET, verification_id=result.verification_id, token=result.token, lead_key="lead-opaque-001", address="info@example.nl", suppressed=False, now=NOW + timedelta(hours=24))
        self.assertEqual(expired.status, "EXPIRED")
        self.assertFalse(expired.verified)
    def test_replay_is_rejected(self):
        result = self.issue()
        args = dict(secret=SECRET, verification_id=result.verification_id, token=result.token, lead_key="lead-opaque-001", address="info@example.nl", suppressed=False, now=NOW + timedelta(minutes=1))
        self.assertEqual(confirm_post(self.store, **args).status, "VERIFIED")
        self.assertEqual(confirm_post(self.store, **args).status, "REPLAY_REJECTED")
    def test_pending_challenge_cannot_be_issued_twice(self):
        first = self.issue()
        second = issue_challenge(self.store, **self.kwargs)
        self.assertEqual(second.status, "PENDING_EXISTS")
        self.assertIsNone(second.token)
        self.assertNotEqual(first.verification_id, second.verification_id)
    def test_suppression_blocks_confirmation(self):
        result = self.issue()
        blocked = confirm_post(self.store, secret=SECRET, verification_id=result.verification_id, token=result.token, lead_key="lead-opaque-001", address="info@example.nl", suppressed=True, now=NOW + timedelta(minutes=1))
        self.assertEqual(blocked.status, "SUPPRESSED")
        self.assertEqual(self.store.get(result.verification_id).status, "PENDING")
    def test_ttl_and_key_are_bounded(self):
        with self.assertRaisesRegex(ValueError, "ttl_out_of_range"):
            issue_challenge(self.store, **{**self.kwargs, "ttl": timedelta(hours=25)})
        with self.assertRaisesRegex(ValueError, "hmac_key_too_short"):
            issue_challenge(self.store, **{**self.kwargs, "secret": b"short"})
    def test_module_has_no_delivery_or_production_adapters(self):
        path = Path(__file__).resolve().parents[1] / "scripts/mailbox_challenge_core.py"
        source = path.read_text()
        tree = ast.parse(source)
        imported = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
        self.assertTrue(imported.isdisjoint({"smtplib", "imaplib", "requests", "httpx", "googleapiclient"}))
        for marker in ("sendmail(", "send_email(", "OpportunityAudits", "LEAD_HISTORY_ID"):
            self.assertNotIn(marker, source)

if __name__ == "__main__":
    unittest.main()
