#!/usr/bin/env python3
"""Render two approved lead email variants as draft-only output."""
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

SUBJECT = "Heb je je bedrijf al geclaimd in ChatGPT?"
BODY_A = """Hallo [naam],

Ik vroeg ChatGPT naar een [dienst] in [plaats], en ik zag dat je helaas niet in de lijst voorkwam. Steeds meer mensen laten AI bepalen bij welk bedrijf ze uitkomen. Als je daar niet zichtbaar bent, loop je ongemerkt echte aanvragen mis.

Net als Google heeft ChatGPT daarom bedrijfsprofielen. Je kunt het jouwe claimen en zelf beheren. Daarmee zie je hoe vaak je bedrijf wordt genoemd en of je gegevens nog kloppen. Later kun je er zelfs je aanbod of een eigen assistent aan koppelen.

Zal ik checken of jouw bedrijf hiervoor in aanmerking komt?

Groet,
Andrew Baeten"""
BODY_B = """Hallo [naam],

ChatGPT heeft nu bedrijfsprofielen, net als Google — en bijna geen enkel bedrijf heeft het zijne al geclaimd. Ik kan kosteloos en vrijblijvend voor je nakijken of dat bij [bedrijfsnaam] al zo is, en of je in aanmerking komt. Zal ik dat voor je doen?

Groet,
Andrew Baeten"""

# Keep BODY as a compatibility alias for callers that inspect the primary variant.
BODY = BODY_A
BODIES = {"A": BODY_A, "B": BODY_B}

REQUIRED = ("company", "email", "source_url", "plaats", "dienst")


def variant_for_draft_order(order, total):
    """Return A for the first floor(total / 2) drafts and B for the remainder."""
    if total < 1 or order < 1 or order > total:
        raise ValueError("draft order must be between 1 and total")
    return "A" if order <= total // 2 else "B"


def render_record(record, variant="A"):
    """Return (draft_row, None) or (None, reason) when required data is absent."""
    if variant not in BODIES:
        raise ValueError(f"unknown draft variant: {variant}")
    for field in REQUIRED:
        if not str(record.get(field) or "").strip():
            return None, f"verplicht veld ontbreekt: {field}"

    body = BODY_A if variant == "A" else BODY_B
    naam = str(record.get("naam") or "").strip()
    if naam:
        body = body.replace("Hallo [naam],", f"Hallo {naam},", 1)
    else:
        body = body.replace("Hallo [naam],", "Hallo,", 1)

    values = {
        "dienst": record["dienst"],
        "plaats": record["plaats"],
        "bedrijfsnaam": record["company"],
    }
    body = re.sub(
        r"\[(dienst|plaats|bedrijfsnaam)\]",
        lambda match: str(values[match[1]]), body)

    return {
        "draft_id": "draft-" + uuid.uuid4().hex,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "company": record["company"],
        "email": record["email"],
        "source_url": record["source_url"],
        "subject": SUBJECT,
        "body": body,
        "variant": variant,
    }, None


def main():
    if len(sys.argv) != 3:
        print("Gebruik: draft_generator.py <records.json> <uitvoer-map>")
        return 1
    records = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out_dir = Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    drafts, manual, valid_records = [], [], []
    for record in records:
        # Validate before assigning the split so invalid rows do not consume a draft position.
        missing = next(
            (field for field in REQUIRED
             if not str(record.get(field) or "").strip()),
            None)
        if missing:
            manual.append({
                "company": record.get("company", "?"),
                "reden": f"verplicht veld ontbreekt: {missing}",
            })
        else:
            valid_records.append(record)

    total = len(valid_records)
    for order, record in enumerate(valid_records, start=1):
        variant = variant_for_draft_order(order, total)
        row, reason = render_record(record, variant=variant)
        if row:
            drafts.append(row)
        else:
            manual.append({"company": record.get("company", "?"), "reden": reason})

    (out_dir / "drafts.json").write_text(
        json.dumps(drafts, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "needs_manual_check.json").write_text(
        json.dumps(manual, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Concepten: {len(drafts)} | needs_manual_check: {len(manual)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
