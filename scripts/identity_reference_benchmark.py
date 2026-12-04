"""Offline, aggregate-only evaluation of the existing shadow identity signal.

No discovery, network, registry, lead approval, browser or contact operations.
An owner-pinned private dataset is required for reference evaluation. A matching
digest proves integrity, not truth or independent adjudication of the labels.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import hmac
import json
from pathlib import Path
import re
import sys

from email_publication_audit import PublicationHTML, independent_identity, _brand_name
from identity_diagnostic import corroborated_labels, matches_labels, origin, no_duplicate_keys, reject_constant

COUNTS = {"normal": 60, "alias": 60, "negative": 300, "ambiguous": 30}
EXPECTED = {"normal": "MATCH", "alias": "MATCH", "negative": "NONMATCH", "ambiguous": "UNKNOWN"}
MAX_BYTES = 128 * 1024 * 1024
MAX_HTML = 1_000_000
HEX = re.compile(r"[0-9a-f]{64}\Z")
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
ROOT_FIELDS = {"schema", "kind", "cohort_ref", "sampling_ref", "frozen_at", "cases"}
CASE_FIELDS = {"case_id", "entity_ref", "stratum", "label", "company", "website",
               "html", "html_sha256", "capture_at", "labelled_at", "label_ref",
               "label_sha256", "review_ref"}
KINDS = {"synthetic", "independent_reference"}


class InvalidBenchmark(ValueError):
    """Fixed, privacy-safe error code only."""


def require(condition, code):
    if not condition:
        raise InvalidBenchmark(code)


def ref(value):
    return isinstance(value, str) and bool(REF.fullmatch(value))


def digest(value):
    return isinstance(value, str) and bool(HEX.fullmatch(value))


def stamp(value):
    require(isinstance(value, str) and len(value) <= 35 and value.endswith("Z"),
            "timestamp_invalid")
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00")
    except (ValueError, OverflowError):
        raise InvalidBenchmark("timestamp_invalid") from None


def sha(value):
    return hashlib.sha256(value).hexdigest()


def validate(dataset):
    require(isinstance(dataset, dict) and set(dataset) == ROOT_FIELDS, "manifest_schema")
    require(type(dataset["schema"]) is int and dataset["schema"] == 1, "manifest_version")
    require(isinstance(dataset["kind"], str) and dataset["kind"] in KINDS, "dataset_kind")
    require(ref(dataset["cohort_ref"]) and ref(dataset["sampling_ref"]), "sampling_reference")
    frozen = stamp(dataset["frozen_at"])
    cases = dataset["cases"]
    require(isinstance(cases, list) and len(cases) == sum(COUNTS.values()), "case_count")
    ids, pairs, entity_origins, origin_entities, labels = set(), set(), {}, {}, {}
    strata = Counter()
    for row in cases:
        require(isinstance(row, dict) and set(row) == CASE_FIELDS, "case_schema")
        require(all(ref(row[k]) for k in ("case_id", "entity_ref", "label_ref", "review_ref")),
                "case_reference")
        require(row["case_id"] not in ids, "duplicate_case_id")
        ids.add(row["case_id"])
        require(isinstance(row["stratum"], str) and row["stratum"] in EXPECTED
                and row["label"] == EXPECTED[row["stratum"]], "stratum_label_conflict")
        strata[row["stratum"]] += 1
        require(isinstance(row["company"], str) and 0 < len(row["company"]) <= 200,
                "company_shape")
        name = _brand_name(row["company"])
        require(bool(name), "company_shape")
        require(isinstance(row["website"], str) and len(row["website"]) <= 2048, "website_shape")
        site = origin(row["website"])
        require(site is not None, "website_shape")
        # Bind one target entity to one origin and vice versa. Pair duplicates
        # are forbidden even if the HTML or case identifiers differ.
        require(entity_origins.setdefault(row["entity_ref"], site) == site
                and origin_entities.setdefault(site, row["entity_ref"]) == row["entity_ref"],
                "entity_origin_conflict")
        pair = (site, name)
        require(pair not in pairs, "duplicate_pair")
        pairs.add(pair)
        require(isinstance(row["html"], str) and bool(row["html"]), "snapshot_missing")
        try:
            raw = row["html"].encode("utf-8")
        except UnicodeError:
            raise InvalidBenchmark("snapshot_encoding") from None
        require(len(raw) <= MAX_HTML, "snapshot_size")
        require(digest(row["html_sha256"]) and hmac.compare_digest(sha(raw), row["html_sha256"]),
                "snapshot_digest")
        require(digest(row["label_sha256"]), "label_digest")
        require(row["label_ref"] != row["case_id"] and row["label_ref"] != row["entity_ref"],
                "label_reference_conflict")
        # A single label record can establish one case only. The referenced
        # private evidence must be checked separately; metadata is not proof.
        require(row["label_ref"] not in labels, "duplicate_label_reference")
        labels[row["label_ref"]] = row["label_sha256"]
        require(stamp(row["capture_at"]) <= frozen and stamp(row["labelled_at"]) <= frozen,
                "post_freeze_evidence")
    require(dict(strata) == COUNTS, "stratum_counts")
    return cases


def load_private(path, expected_sha256):
    require(digest(expected_sha256), "expected_digest")
    try:
        file = Path(path).resolve(strict=True)
        repo = Path(__file__).resolve().parents[1]
        require(not file.is_relative_to(repo), "private_input_outside_repository")
        require(file.is_file() and 0 < file.stat().st_size <= MAX_BYTES, "dataset_size")
        with file.open("rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
        require(0 < len(raw) <= MAX_BYTES, "dataset_size")
        require(hmac.compare_digest(sha(raw), expected_sha256), "dataset_digest")
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicate_keys,
                          parse_constant=reject_constant)
    except InvalidBenchmark:
        raise
    except (OSError, ValueError, UnicodeError, RecursionError):
        raise InvalidBenchmark("dataset_unreadable") from None
    return data


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def score(counts):
    tp, fp, fn, tn = (counts[k] for k in ("tp", "fp", "fn", "tn"))
    return {**{k: counts[k] for k in ("tp", "fp", "fn", "tn", "unknown_signal",
                                      "unknown_abstain", "unobserved")},
            "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
            "false_positive_rate": ratio(fp, fp + tn)}


def record(counts, label, signal):
    if signal is None:
        counts["unobserved"] += 1
    elif label == "MATCH":
        counts["tp" if signal else "fn"] += 1
    elif label == "NONMATCH":
        counts["fp" if signal else "tn"] += 1
    else:
        counts["unknown_signal" if signal else "unknown_abstain"] += 1


def evaluate(dataset):
    cases = validate(dataset)
    old, new = Counter(), Counter()
    by_stratum = defaultdict(lambda: {"baseline": Counter(), "candidate": Counter()})
    groups = defaultdict(set)
    gains, losses, added_negative, extra = 0, 0, 0, 0
    for row in cases:
        group = row["stratum"]
        groups[group].add(row["entity_ref"])
        try:
            page = PublicationHTML()
            page.feed(row["html"])
            page.close()
            a = bool(independent_identity(page, row["company"]))
            b = bool(matches_labels(corroborated_labels(row["html"], page, row["website"]),
                                    row["company"]))
            c = a or b
        except (ValueError, AssertionError, TypeError, RecursionError, UnicodeError):
            a = c = None
            b = False
        for key, values, signal in (("baseline", old, a), ("candidate", new, c)):
            record(values, row["label"], signal)
            record(by_stratum[group][key], row["label"], signal)
        if a is not None and c is not None:
            extra += int(b and not a)
            if row["label"] == "MATCH":
                gains += int(c and not a)
                losses += int(a and not c)
            if row["label"] == "NONMATCH":
                added_negative += int(c and not a)
    gate = (new["unobserved"] == 0 and new["fp"] == 0 and new["unknown_signal"] == 0
            and gains > 0 and losses == 0
            and by_stratum["alias"]["candidate"]["tp"] > by_stratum["alias"]["baseline"]["tp"])
    return {
        "schema": 1, "dataset_kind": dataset["kind"], "cases": len(cases),
        "reference_authenticity": "NOT_VERIFIED" if dataset["kind"] != "synthetic" else "SYNTHETIC",
        "representativeness": "NOT_ESTABLISHED",
        "baseline": score(old), "candidate": score(new),
        "strata": {name: {"cases": COUNTS[name], "distinct_entities": len(groups[name]),
                          "baseline": score(by_stratum[name]["baseline"]),
                          "candidate": score(by_stratum[name]["candidate"])}
                   for name in COUNTS},
        "distinct_entities": len(set(row["entity_ref"] for row in cases)),
        "paired_positive_gains": gains, "paired_positive_losses": losses,
        "added_negative_signals": added_negative, "extra_shadow_signals": extra,
        "sample_gate": "PASS" if gate else "FAIL",
        "production_acceptance": False, "candidate_promotions": 0,
        "website_requests": 0, "register_writes": 0, "emails_sent": 0, "paid_calls": 0,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="private local JSON outside repository")
    parser.add_argument("--sha256", required=True, help="independently pinned manifest digest")
    args = parser.parse_args(argv)
    try:
        result = evaluate(load_private(args.input, args.sha256))
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return 0 if result["sample_gate"] == "PASS" else 2
    except InvalidBenchmark as exc:
        print("IDENTITY_REFERENCE_BENCHMARK=BLOCKED " + str(exc), file=sys.stderr)
        return 2
    except Exception:
        print("IDENTITY_REFERENCE_BENCHMARK=BLOCKED unexpected_error", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
