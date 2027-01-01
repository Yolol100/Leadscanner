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

    def test_released_specialist_jobs_require_verified_schema_and_owner(self):
        seo = self.workflow.split("\n  technical-seo:", 1)[1].split("\n  ux-booking:", 1)[0]
        ux = self.job.split("\n  chatgpt-followup-handoff:", 1)[0]
        for job in (seo, ux):
            self.assertNotIn("false &&", job)
            for guard in ("always() && !cancelled()", "github.run_attempt == '1'",
                          "needs.execute.outputs.specialist_schema_ready == 'true'",
                          "needs.execute.outputs.verified_batch_ready == 'true'",
                          "needs.execute.result == 'success'",
                          "github.event_name == 'issue_comment'",
                          "github.event.issue.number == 1720",
                          "!github.event.issue.pull_request",
                          "github.event.comment.user.login == 'Yolol100'",
                          "startsWith(github.event.comment.body, 'LEADS_CHAT_V2:VERIFIED_GOAL_')"):
                self.assertIn(guard, job)
            self.assertIn('contains(fromJSON(\'["100","200","300"]\')', job)
            for goal in (100, 200, 300):
                self.assertIn(f"startsWith(github.event.comment.body, 'LEADS_CHAT_V2:VERIFIED_GOAL_{goal}_WITH_AUDITS:')", job)
        self.assertIn("specialist_schema_ready: ${{ steps.command.outputs.specialist_schema_ready }}", self.workflow)
        self.assertIn("RESULT_TECHNICAL_SEO: ${{ needs.technical-seo.result }}", self.workflow)
        self.assertIn("RESULT_UX_BOOKING: ${{ needs.ux-booking.result }}", self.workflow)

    def test_reporting_contract_uses_only_fixed_scalar_outputs(self):
        from chatgpt_followup_receipt import WORKLOAD_KEYS, HINT_KEYS
        fields = ["review_" + k for k in WORKLOAD_KEYS] + ["hint_state"] + [
                  "hint_" + k for k in HINT_KEYS]
        job = self.workflow.split("\n  chatgpt-followup-handoff:", 1)[1].split(
            "\n  # Explicit historical audit:", 1)[0]
        self.assertNotIn("\n  private-preparation-readback:", self.workflow)
        self.assertNotIn("needs.private-preparation-readback", self.workflow)
        self.assertIn("needs: [execute, technical-seo, ux-booking]", job)
        self.assertEqual(job.count("uses: actions/checkout@"), 1)
        self.assertEqual(job.count("id: readback"), 1)
        self.assertIn("permissions:\n      contents: read", job)
        for key in fields:
            self.assertIn("PRIVATE_" + key.upper() +
                          ": ${{ steps.readback.outputs." + key + " }}", job)
        self.assertIn("PRIVATE_READBACK_STATE: ${{ steps.readback.outputs.state }}", job)
        self.assertIn("RESULT_PRIVATE_READBACK: ${{ steps.readback.outcome || 'skipped' }}", job)
        self.assertNotIn("PRIVATE_REVIEW_WORKLOAD:", self.workflow)
        self.assertNotIn("PRIVATE_HINT_REVIEW:", self.workflow)
        self.assertNotIn("workload: ${{ steps.readback.outputs.workload }}", self.workflow)
        self.assertNotIn("hint_review: ${{ steps.readback.outputs.hint_review }}", self.workflow)

    def test_combined_job_keeps_readback_gate_and_credential_isolation(self):
        job = self.workflow.split("\n  chatgpt-followup-handoff:", 1)[1].split(
            "\n  # Explicit historical audit:", 1)[0]
        gate, steps = job.split("    steps:", 1)
        for required in ("always()", "github.event_name == 'issue_comment'",
                         "github.event.issue.number == 1720", "!github.event.issue.pull_request",
                         "github.event.comment.user.login == 'Yolol100'",
                         "startsWith(github.event.comment.body, 'LEADS_CHAT_V2:VERIFIED_GOAL_')"):
            self.assertIn(required, gate)
        readback, report = steps.split("      - name: Emit anonymous continuation receipt", 1)
        self.assertIn("id: checkout", readback)
        self.assertIn("persist-credentials: false", readback)
        self.assertEqual(readback.count("github.run_attempt == '1' && "
                                       "needs.execute.result == 'success' && "
                                       "needs.execute.outputs.verified_batch_ready == 'true'"), 3)
        for name in ("GOOGLE_SERVICE_ACCOUNT_JSON", "LEAD_REGISTRY_SERVICE_ACCOUNT_JSON"):
            self.assertEqual(job.count(name + ": ${{ secrets." + name + " }}"), 1)
            self.assertIn(name + ": ${{ secrets." + name + " }}",
                          readback.split("id: readback", 1)[1])
        self.assertIn("run: python3 scripts/private_preparation_readback.py", readback)
        self.assertIn("if: always() && steps.checkout.outcome == 'success'", report)
        self.assertIn("run: python3 scripts/chatgpt_followup_receipt.py", report)
        self.assertNotIn("secrets.", report)
        self.assertNotIn("SERVICE_ACCOUNT", report)
        self.assertNotIn("continue-on-error", job)

    def test_owner_only_and_pinned_exact_sources(self):
        self.assertIn("github.event.issue.number == 1720",self.job)
        self.assertIn("github.event.comment.user.login == 'Yolol100'",self.job)
        self.assertIn("uses: ./.github/workflows/lead-specialist.yml", self.job)
        self.assertIn("specialist: ux", self.job)
        self.assertIn("designchecker_ref: 12bd4d3478f1fa8dfdd0e8d5e05c9a7df9279ad2", self.job)
        self.assertIn("seo_source_ref: 12d9374f09e1f20a4e7d6df23a05a976fe6faf00", self.job)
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
