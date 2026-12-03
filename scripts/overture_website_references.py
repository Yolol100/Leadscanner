"""Contradictory Overture website references, never proof of website absence.

Only exact normalized source identifiers/name/address/phone keys. Temporary
in-process indexes; no phone/address output, prospect visits or new provider.
"""
import json
import re
import unicodedata
from datetime import date

MAX_REFERENCE_ROWS = 150_000
MAX_HISTORY_BYTES = 80_000_000
HISTORY_TIMEOUT = 75


def clean(value):
    return (" ".join(unicodedata.normalize("NFC", value).casefold().split())
            if isinstance(value, str) else "")


def dutch_phone(value):
    if not isinstance(value, str) or not re.fullmatch(r"[+0-9 ()\-.]{9,30}", value):
        return ""
    digits = re.sub(r"[ ()\-.]", "", value)
    if re.fullmatch(r"0[1-9]\d{8}", digits):
        digits = "+31" + digits[1:]
    elif re.fullmatch(r"0031[1-9]\d{8}", digits):
        digits = "+" + digits[2:]
    return digits if re.fullmatch(r"\+31[1-9]\d{8}", digits) else ""


def source_keys(feature, name):
    p = feature.get("properties") or {}
    name = clean(name)
    place = str(feature.get("id") or p.get("id") or "").strip()
    addresses = p.get("addresses")
    nl = [a for a in addresses if isinstance(a, dict) and a.get("country") == "NL"
          ] if isinstance(addresses, list) else []
    if not name or not nl:
        return place, "", set(), set()
    address_keys, towns = set(), set()
    for a in nl:
        town = clean(a.get("locality"))
        postcode = clean(a.get("postcode")).replace(" ", "")
        street = clean(a.get("freeform"))
        if town:
            towns.add(town)
        if town and street and re.fullmatch(r"[1-9]\d{3}[a-z]{2}", postcode):
            address_keys.add((name, town, postcode, street))
    nums = p.get("phones")
    phones = {dutch_phone(v) for v in nums} - {""} if isinstance(nums, list) else set()
    return place, name, address_keys, {(name, t, n) for t in towns for n in phones}


class CurrentReferences:
    """Single current-source decode, independent of category/sort/window."""
    def __init__(self):
        self.rows = 0
        self.blocked = False
        self.addresses, self.phones = set(), set()
        self.missing = {}

    def observe(self, feature, name, *, missing, listed):
        self.rows += 1
        if self.rows > MAX_REFERENCE_ROWS:
            self.blocked = True
            self.addresses.clear()
            self.phones.clear()
            self.missing.clear()
        if self.blocked:
            return
        place, _, addresses, phones = source_keys(feature, name)
        if listed:
            self.addresses.update(addresses)
            self.phones.update(phones)
        elif missing and place:
            a, p = self.missing.setdefault(place, (set(), set()))
            a.update(addresses)
            p.update(phones)

    def conflicts(self, row):
        addresses, phones = self.missing.get(row["overture_id"], (set(), set()))
        return bool(addresses & self.addresses or phones & self.phones)


def release_pair(releases, latest):
    def key(value):
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\d+", value):
            raise ValueError("invalid_release")
        stamp, revision = value.rsplit(".", 1)
        return date.fromisoformat(stamp), int(revision)
    current = key(latest)
    if not isinstance(releases, (list, tuple)) or latest not in releases:
        raise ValueError("current_release_missing")
    older = [r for r in releases if key(r) < current]
    if not older:
        raise ValueError("previous_release_missing")
    return latest, max(older, key=key)


def older_conflicts(path, rows, *, primary_name, website_hint):
    """One bounded previous-release decode, matching exact ID and name only."""
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_HISTORY_BYTES:
        raise RuntimeError("history_size_unavailable")
    expected = {(r["overture_id"], clean(r["name_hint"])) for r in rows
                if r["overture_id"] and clean(r["name_hint"])}
    found = set()
    count = nl_count = 0
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.lstrip("\x1e").strip()
            if not line:
                continue
            count += 1
            if count > MAX_REFERENCE_ROWS:
                raise RuntimeError("history_row_limit")
            feature = json.loads(line)
            p = feature.get("properties") or {}
            addresses = p.get("addresses")
            if not isinstance(addresses, list) or not any(
                    isinstance(a, dict) and a.get("country") == "NL" for a in addresses):
                continue
            nl_count += 1
            if not website_hint(p) or "closed" in clean(p.get("operating_status")):
                continue
            place = str(feature.get("id") or p.get("id") or "").strip()
            k = (place, clean(primary_name(p)))
            if k in expected:
                found.add(k)
    if not nl_count:
        raise RuntimeError("history_no_nl_rows")
    return [r for r in rows if (r["overture_id"], clean(r["name_hint"])) not in found]
