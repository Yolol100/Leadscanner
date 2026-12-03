"""No-network policy contract for pinned private UX chain."""
from pathlib import Path
import re
import unittest


PATH = Path(__file__).resolve().parents[1] / ".github/workflows/leads-chat-command.yml"


class PrivateUXHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = PATH.read_text(encoding="utf-8")
        cls.job = cls.workflow.split("\n  ux-booking:",1)[1]

    def test_full_dependency_chain_fails_closed(self):
        self.assertIn("needs: [execute, technical-seo]", self.job)
        self.assertIn("needs.execute.result == 'success'", self.job)
        self.assertIn("needs.technical-seo.result == 'success'", self.job)
        self.assertIn("needs.execute.outputs.verified_batch_ready == 'true'", self.job)
        self.assertIn('contains(fromJSON(\'["100","200","300"]\')', self.job)

    def test_manifest_gate_blocks_both_candidate_specialist_jobs(self):
        seo = self.workflow.split("\n  technical-seo:", 1)[1].split("\n  ux-booking:", 1)[0]
        ux = self.job.split("\n  private-preparation-readback:", 1)[0]
        for job in (seo, ux):
            self.assertIn("if: >-\n      false &&", job)
            self.assertIn('contains(fromJSON(\'["100","200","300"]\')', job)
        self.assertIn("RESULT_TECHNICAL_SEO: ${{ needs.technical-seo.result }}", self.workflow)
        self.assertIn("RESULT_UX_BOOKING: ${{ needs.ux-booking.result }}", self.workflow)

    def test_owner_only_and_pinned_exact_sources(self):
        self.assertIn("github.event.issue.number == 1720",self.job)
        self.assertIn("github.event.comment.user.login == 'Yolol100'",self.job)
        match=re.search(r"uses: Yolol100/Designchecker/.github/workflows/lead-batch-design.yml@([0-9a-f]{40})",self.job)
        self.assertIsNotNone(match)
        self.assertIn("designchecker_ref: "+match.group(1), self.job)
        self.assertRegex(self.job,r"seochecker_ref: [0-9a-f]{40}")
        self.assertIn("GOOGLE_SERVICE_ACCOUNT_JSON: ${{ secrets.GOOGLE_SERVICE_ACCOUNT_JSON }}",self.job)
        self.assertNotIn("secrets: inherit",self.job)

    def test_zero_outreach_and_zero_new_schedule(self):
        self.assertNotIn("  schedule:",self.workflow)
        self.assertNotIn("ahrefs",self.job.lower())
        self.assertNotIn("smtp",self.job.lower())
        self.assertNotIn("send_mail",self.job.lower())
        self.assertNotIn("  no-website-hints:",self.workflow)
        self.assertIn("steps.command.outputs.no_website_result",self.workflow)

if __name__=="__main__":
    unittest.main()
