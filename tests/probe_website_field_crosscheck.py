"""Aggregate source-quality evaluation, not a lead or website verification job.

One fixed bbox in each of two documented open Overture releases. Exact
identifier, address and phone/name/locality reference conflicts only.
Never log identities, phones, URLs, raw rows, or infer actual site absence.
No web searches, prospect visits, new credentials, registry or paid API.
Data attribution: https://docs.overturemaps.org/attribution/
"""
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unicodedata
from overture_discovery import bbox_from_center, _primary_name, _website_hint

BRANCH = "refs/heads/probe/no-website-crosscheck-20261204"
CURRENT = "2026-11-18.0"
PREVIOUS = "2026-10-21.0"
MAX_BYTES = 40_000_000
MAX_ROWS = 15000


def clean(v):
    return " ".join(unicodedata.normalize("NFC", v).casefold().split()) if isinstance(v, str) else ""


def phone(v):
    if not isinstance(v, str) or not re.fullmatch(r"[+0-9 ()\-.]{9,30}", v):
        return ""
    s = re.sub(r"[ ()\-.]", "", v)
    if re.fullmatch(r"0[1-9]\d{8}", s):
        s = "+31" + s[1:]
    elif re.fullmatch(r"0031[1-9]\d{8}", s):
        s = "+" + s[2:]
    return s if re.fullmatch(r"\+31[1-9]\d{8}", s) else ""


def record(feature):
    p = feature.get("properties")
    if not isinstance(p, dict):
        return None
    addresses = p.get("addresses")
    if not isinstance(addresses, list):
        return None
    nl = [a for a in addresses if isinstance(a, dict) and a.get("country") == "NL"]
    if not nl:
        return None
    name = clean(_primary_name(p))
    place = clean(feature.get("id") or p.get("id"))
    if not place or not name:
        # Count source rows, but do not link missing identity.
        place = ""
    addresses = set()
    towns = set()
    for a in nl:
        town = clean(a.get("locality"))
        postcode = clean(a.get("postcode")).replace(" ", "")
        street = clean(a.get("freeform"))
        if town:
            towns.add(town)
        if town and street and re.fullmatch(r"[1-9]\d{3}[a-z]{2}", postcode):
            addresses.add((name, town, postcode, street))
    phones = p.get("phones")
    nums = {phone(v) for v in phones} - {""} if isinstance(phones, list) else set()
    return {"id": place, "name": name, "address_keys": addresses if name else set(),
            "phone_keys": {(name, town, num) for town in towns for num in nums} if name else set(),
            "missing": p.get("websites") in (None, []),
            "listed": bool(_website_hint(p)),
            "closed": "closed" in clean(p.get("operating_status"))}


def evaluate(current, previous):
    ids, address, phones, old = set(), set(), set(), set()
    for r in current:
        if not r["listed"] or r["closed"]:
            continue
        if r["id"]:
            ids.add(r["id"])
        address.update(r["address_keys"])
        phones.update(r["phone_keys"])
    for r in previous:
        if r["listed"] and not r["closed"] and r["id"] and r["name"]:
            old.add((r["id"], r["name"]))
    c = Counter({"nl_rows": len(current), "previous_nl_rows": len(previous),
                 "without_listed_website": 0, "same_id_reference": 0,
                 "same_name_exact_address_reference": 0,
                 "same_name_phone_town_reference": 0,
                 "previous_same_id_name_reference": 0,
                 "any_conflicting_reference": 0, "no_reference_detected": 0})
    for r in current:
        if not r["missing"]:
            continue
        c["without_listed_website"] += 1
        flags = {"same_id_reference": bool(r["id"] and r["id"] in ids),
                 "same_name_exact_address_reference": bool(r["address_keys"] & address),
                 "same_name_phone_town_reference": bool(r["phone_keys"] & phones),
                 "previous_same_id_name_reference": (r["id"], r["name"]) in old}
        for k, v in flags.items():
            c[k] += int(v)
        c["any_conflicting_reference" if any(flags.values()) else "no_reference_detected"] += 1
    return dict(c)


def download(release, path):
    bbox = ",".join(map(str, bbox_from_center(4.36, 52.01, 1)))
    args = ["overturemaps", "download", "--release", release,
            "--bbox=" + bbox, "-f", "geojsonseq", "--type", "place",
            "--output", str(path)]
    result = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            timeout=75, check=False)
    if result.returncode or not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise RuntimeError("bounded_download_failed")
    rows = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if len(rows) >= MAX_ROWS:
                raise RuntimeError("row_limit")
            line = line.lstrip("\x1e").strip()
            if line:
                r = record(json.loads(line))
                if r is not None:
                    rows.append(r)
    if not rows:
        raise RuntimeError("no_nl_rows")
    return rows


def main():
    if (os.getenv("GITHUB_EVENT_NAME") != "push" or os.getenv("GITHUB_REF") != BRANCH
            or os.getenv("GITHUB_RUN_ATTEMPT") != "1"):
        print("WEBSITE_FIELD_CROSSCHECK=BLOCKED environment")
        return 1
    try:
        with tempfile.TemporaryDirectory(prefix="website-crosscheck-") as temp:
            cur = download(CURRENT, Path(temp)/"current.geojsonseq")
            prev = download(PREVIOUS, Path(temp)/"previous.geojsonseq")
            counts = evaluate(cur, prev)
        print("WEBSITE_FIELD_CROSSCHECK=COMPLETE " + json.dumps(counts, sort_keys=True)
              + " releases=" + CURRENT + "," + PREVIOUS
              + " confirmed_absence=0 actual_websites_checked=0 profile_requests=0 private_writes=0 paid_calls=0")
        return 0
    except Exception as exc:
        print("WEBSITE_FIELD_CROSSCHECK=BLOCKED error_type=" + type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
