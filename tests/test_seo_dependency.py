"""Offline verification of the vendored exact source and negative cases."""
import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / "vendor" / "seochecker"
SPEC = importlib.util.spec_from_file_location("seo_source_verify", ROOT / "verify.py")
VERIFY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFY)


class SeoDependencyTests(unittest.TestCase):
    def test_exact_source_snapshot(self):
        self.assertEqual(VERIFY.verify(ROOT, VERIFY.SOURCE_REF), 6)

    def test_unexpected_pin_fails(self):
        with self.assertRaisesRegex(ValueError, "seo_source_ref_mismatch"):
            VERIFY.verify(ROOT, "f" * 40)

    def test_changed_bytes_missing_files_extra_files_and_changed_manifest_fail(self):
        for fault in ("modified", "missing", "extra", "manifest"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                copy = Path(tmp) / "seo"
                shutil.copytree(ROOT, copy)
                path = copy / "scripts" / "safe_http.py"
                if fault == "modified":
                    path.write_bytes(path.read_bytes() + b"\n# tampered\n")
                elif fault == "missing":
                    path.unlink()
                elif fault == "extra":
                    (copy / "scripts" / "other.py").write_text("# extra\n")
                else:
                    p = copy / "PROVENANCE.json"
                    p.write_bytes(p.read_bytes() + b"\n")
                with self.assertRaises(ValueError):
                    VERIFY.verify(copy, VERIFY.SOURCE_REF)


if __name__ == "__main__":
    unittest.main()
