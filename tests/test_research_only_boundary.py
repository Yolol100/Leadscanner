"""No-network guard: retired mailbox writers must not exist in active main."""
from pathlib import Path
import unittest
import re
ROOT = Path(__file__).resolve().parents[1]
class ResearchOnlyBoundary(unittest.TestCase):
    def test_only_research_workflows_enabled(self):
        paths = {p.name for p in (ROOT / ".github/workflows").glob("*.yml")}
        self.assertEqual(paths, {"fresh-leads.yml", "leads-chat-command.yml", "lead-specialist.yml"})
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            body = path.read_text(encoding="utf-8")
            for needle in ("OUTREACH_MAIL_PASSWORD", "OUTREACH_IMAP_HOST", "OUTREACH_SMTP", "DRAFTS_AUDIT", "myhost_draft.py", "draft_trigger.py"):
                with self.subTest(path=path.name, needle=needle):
                    self.assertNotIn(needle, body)
            if path.name == "fresh-leads.yml":
                # No unattended discovery; explicit requests remain bounded.
                self.assertNotIn("  schedule:", body)
                self.assertNotIn("  workflow_dispatch:", body)
                self.assertNotIn("python3 scripts/verified_fill.py", body)
                self.assertNotIn("python3 scripts/trigger_request.py", body)
                self.assertNotIn("secrets.", body)
            else:
                self.assertNotIn("  schedule:", body)
                if path.name == "lead-specialist.yml":
                    trigger = body.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
                    self.assertIn("  workflow_call:", trigger)
                    for event in ("  push:", "  pull_request:", "  issue_comment:", "  workflow_dispatch:", "  schedule:"):
                        self.assertNotIn(event, trigger)
                    self.assertIn("github.event.issue.number == 1720", body)
                    self.assertIn("github.event.comment.user.login == 'Yolol100'", body)
    def test_all_external_actions_are_immutable_and_permissions_are_explicit(self):
        workflow_dir = ROOT / ".github/workflows"
        for path in workflow_dir.glob("*.yml"):
            body = path.read_text(encoding="utf-8")
            header = body.split("\njobs:\n", 1)[0]
            with self.subTest(workflow=path.name):
                self.assertIn("\npermissions:\n", header)
                self.assertNotIn("permissions: write-all", body)
                for reference in re.findall(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)", body, re.MULTILINE):
                    if reference.startswith("./"):
                        continue
                    self.assertRegex(reference, r"@([0-9a-f]{40})$")
                writes = re.findall(r"^\s+([a-z-]+):\s+write\s*$", header, re.MULTILINE)
                if writes:
                    self.assertEqual(path.name, "commercial-review-staging.yml")
                    self.assertEqual(writes, ["id-token"])
        owner = (workflow_dir / "leads-chat-command.yml").read_text(encoding="utf-8")
        self.assertIn("  issue_comment:", owner)
        self.assertIn("github.event.comment.user.login == 'Yolol100'", owner)
        self.assertIn("!github.event.issue.pull_request", owner)
        self.assertIn("permissions:\n  contents: read\n  issues: read\n  actions: read", owner)
        self.assertNotIn("contents: write", owner)
        self.assertNotIn("actions: write", owner)

    def test_single_owner_workflow_holds_queue_through_all_jobs(self):
        body = (ROOT / ".github/workflows/leads-chat-command.yml").read_text()
        header, jobs = body.split("\njobs:\n", 1)
        self.assertIn("\nconcurrency:\n", header)
        self.assertIn("'leads-chat-command' || format('lead-ignored-{0}', github.run_id)", header)
        self.assertIn("github.event.comment.user.login == 'Yolol100'", header)
        self.assertIn("cancel-in-progress: false", header)
        self.assertIn("queue: max", header)
        self.assertNotIn("\n    concurrency:", jobs)
        ci = (ROOT / ".github/workflows/fresh-leads.yml").read_text()
        self.assertNotIn("  workflow_dispatch:", ci)
        self.assertNotIn("  discover:", ci)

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
        command=(ROOT/"scripts/leads_chat_command.py").read_text(encoding="utf-8")
        self.assertIn("load_discovery_suppressions",command)
    def test_contact_validator_remains_not_mail_sender(self):
        from business_contacts import valid_general_email
        self.assertTrue(valid_general_email("info@voorbeeld.nl"))
        self.assertFalse(valid_general_email("ongeldig"))
        body=(ROOT/"scripts/business_contacts.py").read_text(encoding="utf-8")
        self.assertNotIn("smtplib",body)
        self.assertNotIn("imaplib",body)

    def test_send_candidate_has_no_transport_and_hard_switch_defaults_off(self):
        send = (ROOT / "scripts" / "outreach_send.py").read_text(encoding="utf-8")
        for needle in ("smtplib", "imaplib", ".sendmail(", ".send_message(", "requests.post(", "httpx.post("):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, send)
        workflow = (ROOT / ".github/workflows/leads-chat-command.yml").read_text(encoding="utf-8")
        self.assertIn("LEAD_SEND_ENABLED: ${{ vars.LEAD_SEND_ENABLED || 'false' }}", workflow)
        self.assertIn('SEND_MODE = "SEND"', (ROOT / "scripts" / "leads_chat_command.py").read_text(encoding="utf-8"))

if __name__=="__main__":
    unittest.main()
