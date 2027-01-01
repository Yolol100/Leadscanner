"""Verify the exact owner-authorized SEO specialist snapshot before loading it."""
from pathlib import Path
import hashlib
import json
import sys

SOURCE_REF = "12d9374f09e1f20a4e7d6df23a05a976fe6faf00"
SOURCE_TREE = "94d778c8a96321bedeb23f885fe36f440151f751"
MANIFEST_SHA256 = "80632cd37621f7945283e95f850cafcdf2ad248d0392d076e2464a58e9e76b8c"
FILES = frozenset({
    "lead_batch_technical.py", "lead_existing_audit.py", "safe_http.py",
    "seo_basic_check.py", "tracking_evidence.py", "validate_target.py",
})


def verify(root, ref):
    root = Path(root)
    if ref != SOURCE_REF:
        raise ValueError("seo_source_ref_mismatch")
    manifest_bytes = (root / "PROVENANCE.json").read_bytes()
    if hashlib.sha256(manifest_bytes).hexdigest() != MANIFEST_SHA256:
        raise ValueError("seo_manifest_hash_mismatch")
    manifest = json.loads(manifest_bytes)
    if manifest.get("commit") != SOURCE_REF or manifest.get("tree") != SOURCE_TREE:
        raise ValueError("seo_manifest_ref_mismatch")
    scripts = root / "scripts"
    if scripts.is_symlink() or not scripts.is_dir():
        raise ValueError("seo_source_directory_invalid")
    entries = list(scripts.iterdir())
    if {entry.name for entry in entries} != FILES:
        raise ValueError("seo_source_file_set_mismatch")
    checks = manifest.get("files")
    if not isinstance(checks, list) or len(checks) != len(FILES):
        raise ValueError("seo_manifest_file_set_mismatch")
    by_name = {record["path"]: record for record in checks}
    if set(by_name) != {"scripts/" + name for name in FILES}:
        raise ValueError("seo_manifest_file_set_mismatch")
    for entry in entries:
        if entry.is_symlink() or not entry.is_file():
            raise ValueError("seo_source_file_invalid")
        raw = entry.read_bytes()
        record = by_name["scripts/" + entry.name]
        git_blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        if (record["size"] != len(raw) or
                record["sha256"] != hashlib.sha256(raw).hexdigest() or
                record["git_blob_sha1"] != git_blob):
            raise ValueError("seo_source_hash_mismatch")
    return len(FILES)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("One exact SEO source ref is required")
    print("SEO_PINNED_SOURCE=PASS files=" + str(verify(Path(__file__).resolve().parent, sys.argv[1])))
