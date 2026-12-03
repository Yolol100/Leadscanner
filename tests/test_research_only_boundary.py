"""No-network guard: retired mailbox writers must not exist in active main."""
from pathlib import Path
import unittest
ROOT = Path(__file__).resolve().parents[1]
class ResearchOnlyBoundary(unittest.TestCase):
    def test_only_research_workflows_enabled(self):
        paths = {p.name for p in (ROOT / ".github/workflows").glob("*.yml")}
        self.assertEqual(paths, {"fresh-leads.yml", "leads-chat-command.yml"})
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            body = path.read_text(encoding="utf-8")
            for needle in ("OUTREACH_MAIL_PASSWORD", "OUTREACH_IMAP_HOST", "OUTREACH_SMTP", "DRAFTS_AUDIT", "myhost_draft.py", "draft_trigger.py"):
                with self.subTest(path=path.name, needle=needle):
                    self.assertNotIn(needle, body)
            if path.name == "fresh-leads.yml":
                # No unattended discovery; explicit requests remain bounded.
                self.assertNotIn("  schedule:", body)
                self.assertIn("LEAD_CAMPAIGN_GOAL:", body)
                self.assertIn("LEAD_CAMPAIGN_SINCE_UTC:", body)
                self.assertIn("python3 scripts/verified_fill.py", body)
                self.assertIn("load_discovery_suppressions", body)
            else:
                self.assertNotIn("  schedule:", body)
    def test_all_discovery_writers_share_one_queue(self):
        for name in ("fresh-leads.yml", "leads-chat-command.yml"):
            body = (ROOT / ".github/workflows" / name).read_text()
            self.assertIn("group: leads-chat-command", body)
            self.assertIn("cancel-in-progress: false", body)
            self.assertIn("queue: max", body)
        self.assertNotIn("group: leads-private-candidates",
                         (ROOT / ".github/workflows/fresh-leads.yml").read_text())

    def test_standalone_hints_remain_inactive_in_production(self):
        workflow=(ROOT/".github/workflows/leads-chat-command.yml").read_text()
        self.assertIn("!startsWith(github.event.comment.body, 'LEADS_CHAT_V2:NO_WEBSITE_HINTS_25:')",workflow)
        self.assertNotIn("STANDALONE_NO_WEBSITE:",workflow)
        self.assertNotIn("needs.execute.outputs.no_website_ready",workflow)
        self.assertIn("needs.execute.outputs.verified_batch_ready == 'true'",workflow)

    def test_no_legacy_writers_remain(self):
        for filename in ("myhost_draft.py", "draft_management.py", "draft_trigger.py", "draft_revision.py", "sync450_openings.py", "private_imap_archive.py"):
            with self.subTest(filename=filename):
                self.assertFalse((ROOT/"scripts"/filename).exists())
    def test_suppression_guard_remains_active(self):
        body=(ROOT/"scripts/registry_readonly.py").read_text(encoding="utf-8")
        self.assertIn("DRAFT_QUEUE_ID",body)
        self.assertIn("load_discovery_suppressions",body)
        workflow=(ROOT/".github/workflows/fresh-leads.yml").read_text(encoding="utf-8")
        self.assertIn("load_discovery_suppressions",workflow)
    def test_contact_validator_remains_not_mail_sender(self):
        from business_contacts import valid_general_email
        self.assertTrue(valid_general_email("info@voorbeeld.nl"))
        self.assertFalse(valid_general_email("ongeldig"))
        body=(ROOT/"scripts/business_contacts.py").read_text(encoding="utf-8")
        self.assertNotIn("smtplib",body)
        self.assertNotIn("imaplib",body)
if __name__=="__main__":
    unittest.main()
