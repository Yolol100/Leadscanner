#!/usr/bin/env python3
"""Render approved branch-specific lead copy as drafts only; never sends mail."""
import json, re, sys, uuid
from datetime import datetime, timezone
from pathlib import Path

SUBJECT = "Beveelt ChatGPT jouw bedrijf aan?"
BODY = """Hallo [naam],

Ik vroeg ChatGPT naar een [dienst] in [plaats], en ik zag dat je niet in de lijst voorkwam. Steeds meer mensen laten AI bepalen bij welk bedrijf ze uitkomen. Als je daar niet zichtbaar bent, loop je ongemerkt echte aanvragen mis.

Net als Google heeft ChatGPT daarom bedrijfsprofielen. Daarmee zie je hoe vaak je bedrijf wordt genoemd en of je gegevens nog kloppen. Zie ik een fout of verouderde info? Dan pas ik dat voor je aan. Later kun je er zelfs je aanbod of een eigen assistent aan koppelen.

Ik heb dit vooraf voor je nagekeken. Zal ik je sturen wie ChatGPT nu aanbeveelt?

Groet,
Andrew Baeten"""
MAIN_VERSION = """Hallo [naam],

Ik vroeg ChatGPT naar een [dienst] in [plaats], en mij viel op dat [observatie]. Steeds meer mensen laten AI bepalen bij welk bedrijf ze uitkomen. Als je daar niet zichtbaar bent, loop je ongemerkt echte aanvragen mis.

Net als Google heeft ChatGPT daarom bedrijfsprofielen. Daarmee zie je hoe vaak je bedrijf wordt genoemd en of je gegevens nog kloppen. Zie ik een fout of verouderde info? Dan pas ik dat voor je aan. Later kun je er zelfs je aanbod of een eigen assistent aan koppelen.

Ik heb dit vooraf voor je nagekeken. [slotvraag]

Groet,
Andrew Baeten"""
RESTAURANT_VARIANT = """Hallo [naam],

Ik vroeg ChatGPT naar een [dienst] in [plaats], en mij viel op dat [observatie]. Steeds meer mensen laten AI bepalen waar ze uit eten gaan. Als je daar niet zichtbaar bent, loop je ongemerkt gasten mis.

Net als Google heeft ChatGPT daarom bedrijfsprofielen. Je kunt je vermelding claimen en je gegevens beheren. Je ziet hoe vaak je zaak wordt genoemd. Zie ik een fout of verouderde info? Dan pas ik dat voor je aan.

[slotvraag]

Groet,
Andrew Baeten"""
MAIN_BRANCHES=frozenset({"webshops","online diensten"})
RESTAURANT_BRANCHES=frozenset({"restaurants","horecazaken","bakkerijen","slagerijen","bloemisten","fietsenwinkels","tuincentra","optiekzaken","woonwinkels","voertuigverkopers","delicatessenzaken","juweliers"})
REQUIRED=("company","email","source_url","plaats","dienst")

def render_record(record):
    for field in REQUIRED:
        if not str(record.get(field) or "").strip():
            return None, f"verplicht veld ontbreekt: {field}"
    branch=str(record.get("branch") or "").strip().casefold()
    variant=branch in MAIN_BRANCHES or branch in RESTAURANT_BRANCHES
    body=MAIN_VERSION if branch in MAIN_BRANCHES else RESTAURANT_VARIANT if branch in RESTAURANT_BRANCHES else BODY
    naam=str(record.get("naam") or "").strip()
    if not naam: body=body.replace("Hallo [naam],","Hallo,",1)
    values={"naam":naam,"dienst":record["dienst"],"plaats":record["plaats"]}
    if variant:
        observatie=str(record.get("observatie") or "").strip()
        slotvraag=str(record.get("slotvraag") or "").strip()
        if not observatie: return None,"verplicht veld ontbreekt: observatie"
        if not slotvraag: return None,"verplicht veld ontbreekt: slotvraag"
        values.update({"observatie":observatie,"slotvraag":slotvraag})
        pattern=r"\[(naam|dienst|plaats|observatie|slotvraag)\]"
    else:
        pattern=r"\[(naam|dienst|plaats)\]"
    body=re.sub(pattern,lambda m:str(values[m[1]]),body)
    return {"draft_id":"draft-"+uuid.uuid4().hex,"created_at":datetime.now(timezone.utc).isoformat(),"company":record["company"],"email":record["email"],"source_url":record["source_url"],"subject":SUBJECT,"body":body},None

def main():
    if len(sys.argv)!=3:
        print("Gebruik: draft_generator.py <records.json> <uitvoer-map>"); return 1
    records=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")); out=Path(sys.argv[2]); out.mkdir(parents=True,exist_ok=True)
    drafts=[]; manual=[]
    for record in records:
        row,reason=render_record(record)
        if row: drafts.append(row)
        else: manual.append({"company":record.get("company","?"),"reden":reason})
    (out/"drafts.json").write_text(json.dumps(drafts,ensure_ascii=False,indent=2),encoding="utf-8")
    (out/"needs_manual_check.json").write_text(json.dumps(manual,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"Concepten: {len(drafts)} | needs_manual_check: {len(manual)}"); return 0
if __name__=="__main__": sys.exit(main())
