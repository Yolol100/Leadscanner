"""Safety and phase-contract tests for the Webactueel master release batch."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("master_release_batch", ROOT / "scripts" / "master_release_batch.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class MasterReleaseBatchTests(unittest.TestCase):
    def test_manual_workflow_distinguishes_expected_gate_block(self):
        workflow = (ROOT / ".github/workflows/webactueel-master-release.yml").read_text(encoding="utf-8")
        self.assertIn('result.returncode == 2', workflow)
        self.assertIn('all(x["status"] == "PASS" for x in preflight + regressions)', workflow)
        self.assertIn('and any(x["status"] == "BLOCKED" for x in gates)', workflow)
        self.assertIn('report["production_mutations"] == 0', workflow)
        self.assertIn('sys.exit(1)', workflow)
        self.assertIn('sys.exit(0)', workflow)
        self.assertIn('PRODUCTION_BLOCKED', workflow)
        self.assertIn('GEEN productie-GO of 10/10', workflow)
        self.assertNotIn('wrangler deploy', workflow)

    def test_no_evidence_blocks_all_production_gates(self):
        gates = module.evidence_gates({})
        self.assertEqual(len(gates), len(module.REQUIRED_GATES))
        self.assertTrue(all(gate["status"] == "BLOCKED" for gate in gates))

    def test_bare_true_is_not_evidence(self):
        gates = module.evidence_gates({"gates": {key: True for key in module.REQUIRED_GATES}})
        self.assertTrue(all(gate["status"] == "BLOCKED" for gate in gates))

    def test_false_gate_cannot_be_bypassed_with_receipt(self):
        key = module.REQUIRED_GATES[0]
        gates = module.evidence_gates({"gates": {key: False},
                                       "receipts": {key: "opaque:verified-receipt"}})
        self.assertEqual(gates[0]["status"], "BLOCKED")

    def test_valid_receipts_require_all_gates(self):
        gates = module.evidence_gates({
            "gates": {key: True for key in module.REQUIRED_GATES},
            "receipts": {key: "opaque:independent-review" for key in module.REQUIRED_GATES},
        })
        self.assertTrue(all(gate["status"] == "PASS" for gate in gates))

    def test_staging_health_must_not_be_production(self):
        with patch.object(module, "fetch_json", return_value={
            "ok": True, "mode": "production", "production_integration": True
        }):
            self.assertEqual(module.staging_health()["status"], "BLOCKED")

    def test_local_source_uses_fixed_files(self):
        self.assertEqual(module.local_source()["status"], "PASS")

    def test_python_regressions_use_scripts_import_path(self):
        with patch.object(module.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = ""
            run.return_value.stderr = ""
            self.assertEqual(module.run_tests()["status"], "PASS")
            kwargs = run.call_args.kwargs
            self.assertEqual(kwargs["cwd"], ROOT)
            self.assertEqual(kwargs["env"]["PYTHONPATH"].split(__import__("os").pathsep)[0],
                             str(ROOT / "scripts"))

    def test_no_tests_mode_still_blocks_production(self):
        with patch.object(module, "safe_task", side_effect=lambda name, fn: (
            module.check(name, True, "test") if name != "evidence_file" else {})):
            with patch("sys.argv", ["master_release_batch.py", "--no-tests"]):
                with patch("builtins.print"):
                    self.assertEqual(module.main(), 2)


if __name__ == "__main__":
    unittest.main()
