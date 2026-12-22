#!/usr/bin/env python3
"""Render the fixed owner-approved lead copy as a draft only.

Company, public business email, official page, place and service are
required. Name is optional; the existing unnamed fallback stays in place.
The fixed observation is copy, not company-specific verification evidence.
This module never sends or connects to mail.
"""

import json
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

SUBJECT = "Beveelt ChatGPT jouw bedrijf aan?"

BODY = """Hallo [naam],

Ik vroeg ChatGPT naar een [dienst] in [plaats], en ik zag dat je niet in de lijst voorkwam. Steeds meer mensen laten AI bepalen bij welk bedrijf ze uitkomen. Als je daar niet zichtbaar bent, loop je ongemerkt echte aanvragen mis.

Net als Google heeft ChatGPT daarom bedrijfsprofielen. Daarmee zie je hoe vaak je bedrijf wordt genoemd en of je gegevens nog kloppen. Zie ik een fout of verouderde info? Dan pas ik dat voor je aan. Later kun je er zelfs je aanbod of een eigen assistent aan koppelen.

Ik heb dit vooraf voor je nagekeken. Zal ik je sturen wie ChatGPT nu aanbeveelt?

Groet,
Andrew Baeten"""

REQUIRED = ("company", "email", "source_url", "plaats", "dienst")


def render_record(record):
    """Geef (draft_row, None) of (None, reden) voor needs_manual_check."""
    for field in REQUIRED:
        if not str(record.get(field) or "").strip():
            return None, f"verplicht veld ontbreekt: {field}"

    naam = str(record.get("naam") or "").strip()
    # Substitute only template slots, not placeholder-like text in input.
    body = BODY
    if not naam:
        body = body.replace("Hallo [naam],", "Goedendag,", 1)
    values = {"naam": naam, "dienst": record["dienst"], "plaats": record["plaats"]}
    body = re.sub(r"\[(naam|dienst|plaats)\]", lambda match: str(values[match[1]]), body)

    row = {
        "draft_id": "draft-" + uuid.uuid4().hex,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "company": record["company"],
        "email": record["email"],
        "source_url": record["source_url"],
        "subject": SUBJECT,
        "body": body,
    }
    return row, None


def main():
    if len(sys.argv) != 3:
        print("Gebruik: draft_generator.py <records.json> <uitvoer-map>")
        return 1
    records = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out_dir = Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)

    drafts, manual = [], []
    for record in records:
        row, reden = render_record(record)
        if row:
            drafts.append(row)
        else:
            manual.append({"company": record.get("company", "?"), "reden": reden})

    (out_dir / "drafts.json").write_text(
        json.dumps(drafts, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "needs_manual_check.json").write_text(
        json.dumps(manual, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Concepten: {len(drafts)} | needs_manual_check: {len(manual)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
