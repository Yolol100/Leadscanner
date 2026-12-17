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
        lead_seo_uses = set(re.findall(
            r"uses: Yolol100/seochecker/[^\s@]+@([0-9a-f]{40})", lead))
        lead_ux_uses = set(re.findall(
            r"uses: Yolol100/Designchecker/[^\s@]+@([0-9a-f]{40})", lead))
        fresh_seo_refs = set(re.findall(
            r"repository: Yolol100/seochecker\s+ref: ([0-9a-f]{40})", fresh))
        fresh_ux_refs = set(re.findall(
            r"repository: Yolol100/Designchecker\s+ref: ([0-9a-f]{40})", fresh))
        self.assertEqual(lead_seo_uses, {expected_seo})
        self.assertEqual(lead_ux_uses, {expected_ux})
        self.assertEqual(fresh_seo_refs, {expected_seo})
        # The historical fixture deliberately uses its separately released UX pin.
        self.assertEqual(fresh_ux_refs, {expected_ux, "9c995c3734c20ffe7c8a66617703d834807836f2"})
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
