"""No-network guard for owner-only zero-cost specialist workflow handoff."""
from pathlib import Path
import re
import unittest


WORKFLOW = (Path(__file__).resolve().parents[1] /
            ".github/workflows/leads-chat-command.yml")


class ReusableTechnicalHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text(encoding="utf-8")

    def test_only_verified_owner_goal_can_reach_specialist(self):
        self.assertIn("needs: execute", self.text)
        self.assertIn("needs.execute.outputs.verified_batch_ready == 'true'", self.text)
        self.assertIn("github.event.issue.number == 1720", self.text)
        self.assertIn("github.event.comment.user.login == 'Yolol100'", self.text)
        self.assertIn("startsWith(github.event.comment.body, 'LEADS_CHAT_V2:VERIFIED_GOAL_')", self.text)

    def test_pin_immutable_specialist_source_and_minimal_secret_scope(self):
        pattern = r"uses: Yolol100/seochecker/.github/workflows/lead-batch-technical.yml@([0-9a-f]{40})"
        match = re.search(pattern, self.text)
        self.assertIsNotNone(match, "SEO specialist must be pinned to full immutable commit")
        self.assertIn("source_ref: " + match.group(1), self.text)
        self.assertIn("lead_goal: ${{ needs.execute.outputs.verified_batch_goal }}", self.text)
        self.assertIn("GOOGLE_SERVICE_ACCOUNT_JSON: ${{ secrets.GOOGLE_SERVICE_ACCOUNT_JSON }}", self.text)
        self.assertIn("LEAD_REGISTRY_SERVICE_ACCOUNT_JSON: ${{ secrets.LEAD_REGISTRY_SERVICE_ACCOUNT_JSON }}", self.text)

    def test_no_paid_ahrefs_outreach_or_new_schedule(self):
        low = self.text.lower()
        self.assertNotIn("  schedule:", self.text)
        self.assertNotIn("ahrefs", low)
        self.assertNotIn("smtp", low)
        self.assertNotIn("outreach_mail_password", low)
        self.assertNotIn("email_send", low)

if __name__ == "__main__":
    unittest.main()
