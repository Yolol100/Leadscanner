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

    def test_production_and_synthetic_chains_share_audited_immutable_specialist_releases(self):
        lead = self.text
        fresh = (WORKFLOW.parent / "fresh-leads.yml").read_text(encoding="utf-8")
        expected_seo = "12d9374f09e1f20a4e7d6df23a05a976fe6faf00"
        expected_ux = "12bd4d3478f1fa8dfdd0e8d5e05c9a7df9279ad2"
        for text in (lead, fresh):
            seo_refs = set(re.findall(
                r"Yolol100/seochecker/(?:\.github/workflows/lead-batch-technical\.yml@|)"+r"([0-9a-f]{40})",
                text))
            ux_refs = set(re.findall(
                r"Yolol100/Designchecker/(?:\.github/workflows/lead-batch-design\.yml@|)"+r"([0-9a-f]{40})",
                text))
            if text is lead:
                self.assertIn(expected_seo, seo_refs)
                self.assertIn(expected_ux, ux_refs)
                self.assertNotIn("686df3122f3399eff0638e6b3b41c27603f0abe7", text)
                self.assertNotIn("134e5d7aca1f5e0ed71cd5663be3fa130ac9b40d", text)
            else:
                self.assertEqual(seo_refs, {expected_seo})
                self.assertEqual(ux_refs, {expected_ux})
        self.assertIn("source_ref: " + expected_seo, lead)
        self.assertIn("designchecker_ref: " + expected_ux, lead)
        self.assertIn("seochecker_ref: " + expected_seo, lead)

    def test_no_paid_ahrefs_outreach_or_new_schedule(self):
        low = self.text.lower()
        self.assertNotIn("  schedule:", self.text)
        self.assertNotIn("ahrefs", low)
        self.assertNotIn("smtp", low)
        self.assertNotIn("outreach_mail_password", low)
        self.assertNotIn("email_send", low)

if __name__ == "__main__":
    unittest.main()
