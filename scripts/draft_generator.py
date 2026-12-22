#!/usr/bin/env python3
"""Draft-generator voor de definitieve leadmail (v3, vastgesteld 22 dec 2026).

Rendert ALLEEN het definitieve sjabloon uit templates/definitief-sjabloon.md
en schrijft concepten in het DraftQueue-formaat
(draft_id, created_at, company, email, source_url, subject, body).

Verzendt NOOIT iets: er is bewust geen transport, SMTP of mail-integratie
in dit script (zie ook scripts/no_send_receipt.py en docs/lead-only-scope.md).

Invoer: JSON-lijst met records (bijv. afgeleid van WebsiteEvidence):
  {
    "company": "...",               # verplicht
    "email": "...",                 # verplicht (gepubliceerd zakelijk adres)
    "source_url": "...",            # verplicht (officiële website)
    "plaats": "...",                # verplicht
    "dienst": "...",                # verplicht (branche in gewone taal)
    "naam": "...",                  # optioneel - alleen echt geïdentificeerd
    "observatie": "...",            # optioneel - één feit uit facts_json
    "observatie_bron": "...",       # verplicht bij observatie (citaat/URL)
    "chatgpt_niet_genoemd": true,   # optioneel - handmatige ChatGPT-controle
    "chatgpt_controle_datum": "..." # verplicht bij chatgpt_niet_genoemd
  }

Regels:
- Max 1 observatie per mail. De ChatGPT-vorm wint van een website-observatie.
- Geen observatie, of een observatie zonder bron/datum = GEEN concept;
  het record gaat naar needs_manual_check.
- [naam] alleen als echt gevuld; anders aanhef "Goedendag," zonder naam.
- Ontbrekende verplichte velden = needs_manual_check.
"""

import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

SUBJECT = "ChatGPT-profiel van {bedrijfsnaam}"

BODY = """Goedendag{naam_deel},

{observatie_opening}

ChatGPT heeft nu bedrijfsprofielen, net als Google. Wie zijn profiel claimt, beheert zelf zijn gegevens en ziet hoe vaak ChatGPT hem noemt en naar zijn website verwijst. Later kunt u er ook uw producten aan koppelen — ook vanuit WooCommerce — en een eigen assistent testen vóór hij live gaat.

Ik heb gratis nagekeken wat ChatGPT vandaag over {bedrijfsnaam} zegt. Zal ik u in een paar regels sturen wat klopt en wat niet?

Antwoord 'ja' en ik stuur het. Antwoord 'nee' en u hoort nooit meer iets.

Andrew Baeten
Webactueel"""

CHATGPT_OBSERVATIE_NEE = (
    "Ik vroeg ChatGPT op {datum} om een goede {dienst} in {plaats}. "
    "In dat antwoord werden andere bedrijven genoemd, maar {bedrijfsnaam} niet.")
CHATGPT_OBSERVATIE_JA = (
    "Ik vroeg ChatGPT op {datum} om een goede {dienst} in {plaats}. "
    "{bedrijfsnaam} werd in dat antwoord genoemd.")

REQUIRED = ("company", "email", "source_url", "plaats", "dienst")


def render_record(record):
    """Geef (draft_row, None) of (None, reden) voor needs_manual_check."""
    for field in REQUIRED:
        if not str(record.get(field, "")).strip():
            return None, f"verplicht veld ontbreekt: {field}"

    observatie_opening = None
    outcome = str(record.get("chatgpt_check_outcome") or "").strip()
    if outcome in ("wel genoemd", "niet genoemd"):
        date = str(record.get("chatgpt_check_date") or "").strip()
        if not date:
            return None, "ChatGPT-controle zonder datum genoteerd"
        template = (CHATGPT_OBSERVATIE_JA if outcome == "wel genoemd"
                    else CHATGPT_OBSERVATIE_NEE)
        observatie_opening = template.format(
            datum=date, dienst=record["dienst"], plaats=record["plaats"],
            bedrijfsnaam=record["company"])
    elif str(record.get("observatie", "")).strip():
        if not str(record.get("observatie_bron", "")).strip():
            return None, "observatie zonder bron (citaat/URL ontbreekt)"
        observatie = record["observatie"].strip()
        if not observatie.endswith("."):
            observatie += "."
        observatie_opening = (
            f"Ik vroeg ChatGPT om een {record['dienst']} in {record['plaats']}. "
            f"Wat mij opviel: {observatie}")

    if observatie_opening is None:
        return None, "geen echte observatie gevonden"

    naam = str(record.get("naam", "")).strip()
    naam_deel = f" {naam}" if naam else ""

    row = {
        "draft_id": "draft-" + uuid.uuid4().hex,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "company": record["company"],
        "email": record["email"],
        "source_url": record["source_url"],
        "subject": SUBJECT.format(bedrijfsnaam=record["company"]),
        "body": BODY.format(
            naam_deel=naam_deel,
            dienst=record["dienst"],
            plaats=record["plaats"],
            observatie_opening=observatie_opening,
            bedrijfsnaam=record["company"],
        ),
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
