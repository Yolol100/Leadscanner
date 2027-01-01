"""No-network guards for the owner-only pinned specialist handoff."""
from pathlib import Path
import re
import unittest

WORKFLOW = (Path(__file__).resolve().parents[1] /
            ".github/workflows/leads-chat-command.yml")
SEO_REF = "12d9374f09e1f20a4e7d6df23a05a976fe6faf00"
UX_REF = "12bd4d3478f1fa8dfdd0e8d5e05c9a7df9279ad2"
WRAPPER = "./.github/workflows/lead-specialist.yml"


class ReusableTechnicalHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text(encoding="utf-8")
        cls.wrapper = (WORKFLOW.parent / "lead-specialist.yml").read_text(encoding="utf-8")

    def test_only_verified_owner_goal_can_reach_specialist(self):
        self.assertIn("needs: execute", self.text)
        self.assertIn("needs.execute.outputs.verified_batch_ready == 'true'", self.text)
        for guard in ("github.repository == 'Yolol100/Leadscanner'",
                      "github.event_name == 'issue_comment'",
                      "github.event.issue.number == 1720",
                      "!github.event.issue.pull_request",
                      "github.event.comment.user.login == 'Yolol100'",
                      "github.run_attempt == '1'",
                      "startsWith(github.event.comment.body, 'LEADS_CHAT_V2:VERIFIED_GOAL_')",
                      "startsWith(github.event.comment.body, 'LEADS_CHAT_V2:AUDIT_EXISTING_')"):
            self.assertIn(guard, self.wrapper)

    def test_pin_immutable_specialist_source_and_minimal_secret_scope(self):
        job = self.text.split("\n  technical-seo:", 1)[1].split("\n  ux-booking:", 1)[0]
        self.assertIn("uses: " + WRAPPER, job)
        self.assertIn("specialist: technical", job)
        self.assertIn("seo_source_ref: " + SEO_REF, job)
        self.assertIn("lead_goal: ${{ needs.execute.outputs.verified_batch_goal }}", job)
        self.assertIn("ref: ${{ github.sha }}", self.wrapper)
        self.assertIn('python3 leadscanner/vendor/seochecker/verify.py "$SEO_SOURCE_REF"', self.wrapper)
        self.assertIn('test "$DESIGN_REF" = "' + UX_REF + '"', self.wrapper)
        self.assertNotIn("secrets: inherit", self.text + self.wrapper)
        setup, observe = self.wrapper.split("      - name: Run the unchanged technical evidence entry point", 1)
        self.assertNotIn("secrets.", setup)
        for secret in ("GOOGLE_SERVICE_ACCOUNT_JSON", "LEAD_REGISTRY_SERVICE_ACCOUNT_JSON"):
            binding = secret + ": ${{ secrets." + secret + " }}"
            self.assertIn(binding, job)
            self.assertEqual(observe.count(binding), 2)

    def test_production_and_synthetic_chains_share_audited_immutable_specialist_releases(self):
        fresh = (WORKFLOW.parent / "fresh-leads.yml").read_text(encoding="utf-8")
        for name, specialist in (("technical-seo", "technical"), ("ux-booking", "ux"),
                                 ("existing-technical-seo", "technical"),
                                 ("existing-ux-booking", "ux")):
            job = re.split(
                r"\n  [a-z][a-z-]+:\n", self.text.split("\n  " + name + ":", 1)[1], maxsplit=1)[0]
            self.assertIn("uses: " + WRAPPER, job)
            self.assertIn("specialist: " + specialist, job)
            self.assertIn("seo_source_ref: " + SEO_REF, job)
            if specialist == "ux":
                self.assertIn("designchecker_ref: " + UX_REF, job)
        self.assertNotIn("repository: Yolol100/seochecker", self.text + fresh + self.wrapper)
        self.assertNotIn("uses: Yolol100/seochecker/", self.text + fresh + self.wrapper)
        self.assertEqual(self.text.count("run: python3 vendor/seochecker/verify.py " + SEO_REF), 2)
        self.assertIn("run: python3 vendor/seochecker/verify.py " + SEO_REF, fresh)
        self.assertIn("PYTHONPATH: scripts:vendor/seochecker/scripts:.test-designchecker/scripts", fresh)
        self.assertIn("PYTHONPATH: scripts:vendor/seochecker/scripts:.test-historical-ux/scripts", fresh)
        self.assertIn("python3 tests/integration_specialist_chain.py", fresh)
        self.assertIn("python3 tests/integration_historical_specialists.py", fresh)
        fresh_ux_refs = set(re.findall(
            r"repository: Yolol100/Designchecker\s+ref: ([0-9a-f]{40})", fresh))
        self.assertEqual(fresh_ux_refs, {UX_REF, "9c995c3734c20ffe7c8a66617703d834807836f2"})
        for entry in ("lead_batch_technical.py", "lead_existing_audit.py",
                      "lead_batch_design.py", "lead_existing_ux.py"):
            self.assertIn("python3 ", self.wrapper)
            self.assertIn(entry, self.wrapper)
        self.assertIn("vendor/seochecker/scripts", self.text)
        self.assertIn("vendor/seochecker/scripts", self.wrapper)

    def test_no_paid_ahrefs_outreach_or_new_schedule(self):
        for body in (self.text, self.wrapper):
            low = body.lower()
            self.assertNotIn("  schedule:", body)
            self.assertNotIn("ahrefs", low)
            self.assertNotIn("smtp", low)
            self.assertNotIn("outreach_mail_password", low)
            self.assertNotIn("email_send", low)

if __name__ == "__main__":
    unittest.main()
