"""No-network tests for the strict read-only mailbox/DNS audit."""
import unittest
from unittest.mock import Mock, patch

import email_mailbox_readonly_audit as audit


class ReadonlyMailboxAuditTests(unittest.TestCase):
    def setUp(self):
        self.state = ([["header"], ["row"]], [], [["header"]])

    def _patch_scope(self, records, unresolved, existing=None):
        final = {record["record_key"]: {"status": "BLOCKED", "reason": "test"}
                 for record in records}
        return (
            patch.object(audit.mx, "_record_map",
                         return_value=(records, "cohort", final, unresolved)),
            patch.object(audit.mx, "_existing_mx", return_value=existing or {}),
        )

    def test_readonly_audit_rechecks_dns_without_writer_api(self):
        records = [
            {"record_key": "a", "email": "info@example.test"},
            {"record_key": "b", "email": "contact@example.test"},
        ]
        load = Mock(side_effect=[self.state, self.state])
        scope, existing = self._patch_scope(records, records, {"a": "MX_PRESENT"})
        with scope, existing, patch.object(audit.mx, "EXPECTED_UNRESOLVED", 2), \
             patch.object(audit.mx, "classify_domain", return_value="MX_PRESENT") as classify, \
             patch.object(audit.mx.base, "suppressed", return_value=False):
            result = audit.run_readonly(load, resolver_factory=lambda **kwargs: object())
        self.assertEqual(result["dns_observed_records"], 2)
        self.assertEqual(result["dns_results"], {"MX_PRESENT": 2})
        self.assertIs(result["mailbox_verified"], False)
        self.assertEqual(result["mailbox_verification_status"], "NOT_VERIFIED")
        self.assertEqual(result["opportunity_audits_writes"], 0)
        self.assertIs(type(result["opportunity_audits_writes"]), int)
        self.assertEqual(result["emails_sent"], 0)
        self.assertIs(type(result["emails_sent"]), int)
        self.assertEqual(result["smtp_connections"], 0)
        self.assertEqual(result["website_requests"], 0)
        self.assertEqual(result["existing_mx_evidence_rows"], 1)
        self.assertEqual(load.call_count, 2)
        self.assertEqual(classify.call_count, 1)

    def test_suppressed_records_are_not_queried(self):
        records = [{"record_key": "a", "email": "info@example.test"}]
        load = Mock(side_effect=[self.state, self.state])
        scope, existing = self._patch_scope(records, records)
        with scope, existing, patch.object(audit.mx, "EXPECTED_UNRESOLVED", 1), \
             patch.object(audit.mx, "classify_domain") as classify, \
             patch.object(audit.mx.base, "suppressed", return_value=True):
            result = audit.run_readonly(load, resolver_factory=lambda **kwargs: object())
        classify.assert_not_called()
        self.assertEqual(result["dns_results"], {"SUPPRESSED": 1})

    def test_changed_source_snapshot_blocks_receipt(self):
        records = [{"record_key": "a", "email": "info@example.test"}]
        changed = (self.state[0], self.state[1], [["header"], ["changed"]])
        load = Mock(side_effect=[self.state, changed])
        scope, existing = self._patch_scope(records, records)
        with scope, existing, patch.object(audit.mx, "EXPECTED_UNRESOLVED", 1), \
             patch.object(audit.mx, "classify_domain", return_value="MX_PRESENT"), \
             patch.object(audit.mx.base, "suppressed", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "readonly_source_changed"):
                audit.run_readonly(load, resolver_factory=lambda **kwargs: object())

    def test_script_has_no_writer_or_mail_transport_dependencies(self):
        from pathlib import Path
        source = (Path(__file__).resolve().parents[1]
                  / "scripts/email_mailbox_readonly_audit.py").read_text()
        for forbidden in ("authorized_writer", "store_private_evidence",
                          "smtplib", "imaplib", "SMTP(", ".sendmail(",
                          "send_email(", "requests.post("):
            self.assertNotIn(forbidden, source)
        self.assertIn("read_values(session, LEAD_HISTORY_ID, \"OpportunityAudits\")", source)
        self.assertNotIn("fast_website_evidence", source)
        self.assertNotIn("private_candidate_handoff", source)
        self.assertIn("opportunity_audits_writes", source)

    def test_workflow_uses_existing_read_only_owner_route(self):
        from pathlib import Path
        workflow = (Path(__file__).resolve().parents[1]
                    / ".github/workflows/leads-chat-command.yml").read_text()
        self.assertIn("EMAIL_MAILBOX_READONLY_AUDIT_2097", workflow)
        self.assertIn("permissions:\n  contents: read\n  issues: read\n  actions: read", workflow)


if __name__ == "__main__":
    unittest.main()
