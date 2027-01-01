"""Offline individual review only; no registry reads or writes.

Identity mapping helpers are retained for audited callers; historic bulk rendering and
DraftQueue replacement are deliberately disabled.
"""
from __future__ import annotations

import re

import draft_generator
from draft_queue_schema import DRAFT_QUEUE_HEADERS

DRAFT_QUEUE_TAB = "DraftQueue"
_GREETING_NAME = re.compile(r"Hoi ([A-ZÀ-ÿ][A-Za-zÀ-ÿ-]{1,40}),\Z")


def singular_branch_map():
    """Plural branch leaf -> unique plain-language singular service."""
    from target_scope import REQUEST_CATEGORY_ALIASES
    from verify_official_lead import CATEGORIES
    candidates = {}
    for keyword, aliases in REQUEST_CATEGORY_ALIASES.items():
        leaves = {CATEGORIES[alias][1] for alias in aliases
                  if alias in CATEGORIES}
        if len(leaves) != 1:
            continue
        candidates.setdefault(next(iter(leaves)), set()).add(keyword)
    result = {leaf: next(iter(words)) for leaf, words in candidates.items()
               if len(words) == 1}
    # Explicit, reviewed service nouns for exact WebsiteEvidence branch values.
    # All other branches remain fail-closed unless uniquely mapped above.
    result.update({
        "logiesbedrijven": "hotel",
        "sportscholen": "sportschool",
        "hoveniers": "hovenier",
        "kozijnenbedrijven": "kozijnenbedrijf",
        "reparatiebedrijven": "reparatiebedrijf",
        "kappers": "kapper",
        "schoonheidssalons": "schoonheidssalon",
        "woonwinkels": "woonwinkel",
        "fysiotherapiepraktijken": "fysiotherapiepraktijk",
        "autoverzorgingsbedrijven": "autoverzorgingsbedrijf",
        "bakkerijen": "bakkerij",
        "cateringbedrijven": "cateringbedrijf",
        "garages": "garage",
        "optiekzaken": "optiekzaak",
        "schadeherstelbedrijven": "schadeherstelbedrijf",
        "uitvaartbedrijven": "uitvaartbedrijf",
        "wellnessbedrijven": "wellnessbedrijf",
    })
    return result


def _greeting_name(greeting):
    match = _GREETING_NAME.fullmatch(str(greeting or "").strip())
    return match[1] if match else ""


def _key(value):
    return str(value or "").strip().casefold().rstrip("/")


def _unique_nonempty(rows, field):
    values = {str(row.get(field) or "").strip()
              for row in rows if str(row.get(field) or "").strip()}
    return next(iter(values)) if len(values) == 1 else ""


def _verified_evidence_index(evidence_rows):
    """Index all verified evidence sources, not just the rolling Approved tab."""
    index = {}
    for row in evidence_rows:
        if not str(row.get("status") or "").startswith("verified_"):
            continue
        key = (_key(row.get("company")), _key(row.get("email")),
               _key(row.get("website")))
        if all(key):
            index.setdefault(key, []).append(row)
    return index


def build_records(history_rows, evidence_rows, singular_map=None):
    """Return renderable records and manual rows for verified LeadHistory leads."""
    if singular_map is None:
        singular_map = singular_branch_map()
    evidence_index = _verified_evidence_index(evidence_rows)
    records, manual = [], []

    for row in history_rows:
        if str(row.get("status") or "").strip() != "verified_lead":
            continue

        company = str(row.get("company") or "").strip()
        email = str(row.get("email") or "").strip()
        website = str(row.get("website") or "").strip()
        source_url = str(row.get("source_url") or "").strip()
        reasons = []
        if not company:
            reasons.append("bedrijf_ontbreekt")
        if not email:
            reasons.append("email_ontbreekt")
        if not source_url:
            reasons.append("bron_url_ontbreekt")

        key = (_key(company), _key(email), _key(website))
        matches = evidence_index.get(key, [])
        # Optional future history columns are accepted only when present in
        # the row mapping; the current eight-column schema has none of these.
        branch_values = {
            str(item.get("branch") or "").strip()
            for item in matches if str(item.get("branch") or "").strip()
        }
        history_branch = str(row.get("branch") or
                             row.get("branche_meervoud") or "").strip()
        if history_branch:
            branch_values.add(history_branch)
        branch = next(iter(branch_values)) if len(branch_values) == 1 else ""
        if not branch:
            reasons.append("dienst_enkelvoud_niet_eenduidig_bewezen")
        dienst = singular_map.get(branch, "") if branch else ""
        if not dienst and "dienst_enkelvoud_niet_eenduidig_bewezen" not in reasons:
            reasons.append("dienst_enkelvoud_niet_eenduidig_bewezen")

        place_pairs = {
            (str(item.get("plaats") or "").strip(),
             str(item.get("plaats_bron") or "").strip())
            for item in matches
            if str(item.get("plaats") or "").strip()
            and str(item.get("plaats_bron") or "").strip()
        }
        history_place = str(row.get("plaats") or "").strip()
        history_place_source = str(row.get("plaats_bron") or "").strip()
        if history_place and history_place_source:
            place_pairs.add((history_place, history_place_source))
        plaats = ""
        if len(place_pairs) == 1:
            plaats = next(iter(place_pairs))[0]
        else:
            reasons.append("plaats_niet_bewezen_in_registers")

        record = {
            "company": company,
            "email": email,
            "source_url": source_url,
            "dienst": dienst,
            "plaats": plaats,
        }
        naam = _greeting_name(row.get("greeting"))
        if naam:
            record["naam"] = naam

        if reasons:
            manual.append({"company": company or "?", "redenen": reasons})
        else:
            records.append(record)
    return records, manual


def choose_evidence_variant(target, *, read_facts=None, defect_receipt=None, now=None):
    """Retain the existing independently gated, read-only selector."""
    from variant_choice import choose_variant
    return choose_variant(target, read_facts=read_facts,
                          defect_receipt=defect_receipt, now=now)


def preview_one(record, **review):
    """Individual offline review; immutable existing-queue snapshot required."""
    return draft_generator.render_record(record, **review)


def render_all(records):
    """Former bulk A/B route is retired, not an alternative generator."""
    # No raw-record promotion, contact output or per-lead identity in reports.
    return [], [{"company": "?", "redenen": ["INDIVIDUAL_REVIEW_REQUIRED"]}
                for _ in records]


def store_drafts(rows, *, session=None, now=None):
    """Deliberately refuse legacy queue replacement, even with a session."""
    raise RuntimeError("DRAFT_QUEUE_WRITE_DISABLED")


def run(*, session=None, writer_session=None):
    """Owner command must not contact the registry or replace existing drafts."""
    return {"status": "BLOCKED_INDIVIDUAL_REVIEW_REQUIRED",
            "input_verified_leads": None, "drafts": 0,
            "needs_manual_check": None,
            "reason_counts": {"INDIVIDUAL_REVIEW_REQUIRED": 1},
            "registry_reads": 0, "registry_writes": 0, "emails_sent": 0}


def run_for_owner(event=None):
    result = run()
    print("DRAFT_PREVIEW=" + result["status"] +
          " registry_reads=0 registry_writes=0 emails_sent=0")
    raise RuntimeError("DRAFT_PREVIEW_BLOCKED_INDIVIDUAL_REVIEW_REQUIRED")


def main():
    run_for_owner()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
