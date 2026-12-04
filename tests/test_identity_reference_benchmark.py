"""Generated scenario fixtures are NOT independently adjudicated companies."""
import copy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import identity_reference_benchmark as bench

STAMP = "2026-12-04T00:00:00Z"


def fixtures():
    cases = []
    for group, count in bench.COUNTS.items():
        for i in range(count):
            key = f"{group}-{i}"
            website = f"https://{key}.invalid/"
            brand = f"Zorvanta Merivex {i}"
            legal = f"Tervix Nolvara {i} B.V."
            organization = {"@context": "https://schema.org", "@type": "Organization",
                            "url": website, "name": brand, "legalName": legal}
            markup = (f'<meta property="og:site_name" content="{brand}">'
                      f'<img class="logo" alt="{brand} logo" src="/logo.svg">'
                      f'<script type="application/ld+json">{json.dumps(organization)}</script>'
                      f'<h1>{brand}</h1>')
            if group == "normal":
                company = brand
            elif group == "alias":
                company = legal
            elif group == "negative":
                company = f"Kelvanta Remunex {i}"
                # Exercise closer mismatches as well as completely unrelated names.
                if i % 3 == 0:
                    company = f"Zorvanta Merivex {i + 1000}"
                elif i % 3 == 1:
                    company = f"Tervix Nolvara {i + 1000} B.V."
            else:
                company = legal
                # A lone self-declaration is insufficient.
                markup = f'<script type="application/ld+json">{json.dumps(organization)}</script>'
            cases.append(dict(case_id=key, entity_ref=f"entity-{key}", stratum=group,
                              label=bench.EXPECTED[group], company=company, website=website,
                              html=markup, html_sha256=bench.sha(markup.encode()),
                              capture_at=STAMP, labelled_at=STAMP, label_ref=f"label-{key}",
                              label_sha256=bench.sha(("synthetic-label-" + key).encode()),
                              review_ref="synthetic-fixture"))
    return dict(schema=1, kind="synthetic", cohort_ref="synthetic-cohort",
                sampling_ref="synthetic-fixed-quotas", frozen_at=STAMP, cases=cases)


class ReferenceBenchmarkTests(unittest.TestCase):
    def test_exact_450_synthetic_pairs(self):
        out = bench.evaluate(fixtures())
        self.assertEqual(out["cases"], 450)
        self.assertEqual(out["baseline"]["tp"], 60)
        self.assertEqual(out["candidate"]["tp"], 120)
        self.assertEqual(out["paired_positive_gains"], 60)
        self.assertEqual(out["candidate"]["fp"], 0)
        self.assertEqual(out["candidate"]["tn"], 300)
        self.assertEqual(out["candidate"]["unknown_abstain"], 30)
        self.assertEqual(out["sample_gate"], "PASS")
        self.assertEqual(out["reference_authenticity"], "SYNTHETIC")
        self.assertFalse(out["production_acceptance"])
        self.assertEqual(out["candidate_promotions"], 0)
        self.assertNotIn(".invalid", json.dumps(out))
        print("IDENTITY_REFERENCE_SYNTHETIC=PASS cases=450 baseline_tp=60 candidate_tp=120 "
              "negative_fp=0 unknown_abstain=30 production_acceptance=false")

    def test_rejects_incomplete_duplicate_conflicting_and_tampered_cases(self):
        for mutation in (
                lambda d: d["cases"].pop(),
                lambda d: d["cases"][1].update(case_id=d["cases"][0]["case_id"]),
                lambda d: d["cases"][1].update(label="NONMATCH"),
                lambda d: d["cases"][1].update(html="tampered"),
                lambda d: d["cases"][1].update(label_ref=d["cases"][0]["label_ref"]),
                lambda d: d["cases"][1].update(entity_ref=d["cases"][0]["entity_ref"]),
                lambda d: d["cases"][1].update(labelled_at="2026-12-05T00:00:00Z"),
                lambda d: d["cases"][1].update(website="file:///etc/passwd"),
                lambda d: d["cases"][1].update(unexpected="private"),
                lambda d: d["cases"][1].update(html_sha256="invalid"),
        ):
            data = fixtures()
            mutation(data)
            with self.assertRaises(bench.InvalidBenchmark):
                bench.validate(data)

    def test_duplicate_pair_under_new_id(self):
        data = fixtures()
        row = data["cases"][1]
        first = data["cases"][0]
        row.update(company=first["company"], website=first["website"], entity_ref=first["entity_ref"])
        with self.assertRaisesRegex(bench.InvalidBenchmark, "duplicate_pair"):
            bench.validate(data)

    def test_negative_signal_and_unknown_signal_fail_gate(self):
        for index, key in ((120, "fp"), (420, "unknown_signal")):
            data = fixtures()
            row = data["cases"][index]
            row["html"] = f'<h1>{row["company"]}</h1>'
            row["html_sha256"] = bench.sha(row["html"].encode())
            out = bench.evaluate(data)
            self.assertGreater(out["candidate"][key], 0)
            self.assertEqual(out["sample_gate"], "FAIL")
            self.assertFalse(out["production_acceptance"])

    def test_zero_gain_and_parse_failure_not_pass(self):
        with patch.object(bench, "matches_labels", return_value=False):
            self.assertEqual(bench.evaluate(fixtures())["sample_gate"], "FAIL")
        with patch.object(bench.PublicationHTML, "feed", side_effect=ValueError("private")):
            result = bench.evaluate(fixtures())
        self.assertEqual(result["candidate"]["unobserved"], 450)
        self.assertEqual(result["sample_gate"], "FAIL")
        self.assertNotIn("private", json.dumps(result).replace("register_writes", ""))

    def test_self_declared_reference_is_not_acceptance(self):
        data = fixtures()
        data["kind"] = "independent_reference"
        out = bench.evaluate(data)
        self.assertEqual(out["reference_authenticity"], "NOT_VERIFIED")
        self.assertEqual(out["representativeness"], "NOT_ESTABLISHED")
        self.assertFalse(out["production_acceptance"])

    def test_private_digest_and_duplicate_json_keys(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "reference.json"
            raw = json.dumps(fixtures()).encode()
            path.write_bytes(raw)
            self.assertEqual(len(bench.validate(bench.load_private(path, bench.sha(raw)))), 450)
            with self.assertRaisesRegex(bench.InvalidBenchmark, "dataset_digest"):
                bench.load_private(path, "0" * 64)
            raw = b'{"schema":1,"schema":2}'
            path.write_bytes(raw)
            with self.assertRaisesRegex(bench.InvalidBenchmark, "dataset_unreadable"):
                bench.load_private(path, bench.sha(raw))
        with self.assertRaisesRegex(bench.InvalidBenchmark, "private_input_outside_repository"):
            bench.load_private(Path(bench.__file__), "0" * 64)

    def test_independent_label_evidence_required_separately(self):
        data = fixtures()
        data["cases"][0]["label_ref"] = data["cases"][0]["entity_ref"]
        with self.assertRaisesRegex(bench.InvalidBenchmark, "label_reference_conflict"):
            bench.validate(data)


if __name__ == "__main__":
    unittest.main()
