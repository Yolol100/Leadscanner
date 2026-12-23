"""Branch-specific selection of the sole current owner-approved draft concept.

Historical reviewed drafts are not reusable approved templates. Preserve the
23-Dec definitive subject, observation and fallback greeting byte-for-byte.
Only the evidenced service (natural Dutch noun phrase after 'een') and city
vary. The fixed observation is not proof and these are concepts, not send-ready.
"""
import re

import draft_generator
from verify_official_lead import BRANCH_PROOF
from fast_website_evidence import _has

TEMPLATE_ID = "definitief-sjabloon-20261223"
# Explicit grammar-reviewed mapping for every supported unambiguous branch
# in draft_preview.singular_branch_map. Avoid product/mass/plural terms
# after the fixed article 'een', and avoid more specific invented services.
SERVICE = {
    "autoruitbedrijven": "autoruitbedrijf",
    "beregeningsbedrijven": "bedrijf voor beregening",
    "bloemisten": "bloemist",
    "bowlingcentra": "bowlingcentrum",
    "chiropractiepraktijken": "chiropractor",
    "cv-installateurs": "verwarmingsinstallateur",
    "delicatessenzaken": "delicatessenzaak",
    "dierenartsen": "dierenarts",
    "dierenoppassers": "dierenoppas",
    "elektriciens": "elektricien",
    "fietsenwinkels": "fietswinkel",
    "fotografen": "fotograaf",
    "glaszetters": "glaszetter",
    "glazenwassers": "glazenwasser",
    "groenonderhoudsbedrijven": "groenonderhoudsbedrijf",
    "hondentrainers": "hondentrainer",
    "hondenuitlaatservices": "hondenuitlaatservice",
    "installatiebedrijven": "installatiebedrijf",
    "juweliers": "juwelier",
    "kartbanen": "kartbaan",
    "kinderopvangbedrijven": "kinderopvanglocatie",
    "klimhallen": "klimhal",
    "koeriersbedrijven": "koerier",
    "loodgieters": "loodgieter",
    "makelaars": "makelaar",
    "metselbedrijven": "metselaar",
    "midgetgolfbanen": "midgetgolfbaan",
    "online diensten": "online dienstverlener",
    "osteopathiepraktijken": "osteopaat",
    "paintballbedrijven": "paintballlocatie",
    "personal trainers": "personal trainer",
    "podotherapiepraktijken": "podotherapeut",
    "restaurants": "restaurant",
    "schilders": "schilder",
    "schoorsteenvegers": "schoorsteenveger",
    "sloopbedrijven": "sloopbedrijf",
    "slotenmakers": "slotenmaker",
    "speeltuinen": "indoor speeltuin",
    "stukadoors": "stukadoor",
    "tandartspraktijken": "tandarts",
    "tegelzetters": "tegelzetter",
    "trampolineparken": "trampolinepark",
    "tuincentra": "tuincentrum",
    "verblijfsbedrijven": "vakantieverblijf",
    "webshops": "webshop",
}
# A generic occurrence of "training" or an installation word is not
# independently sufficient for the corresponding chosen service.
TIGHTENED = {
    "personal trainers": ("personal trainer", "personal training"),
    "installatiebedrijven": ("installatiebedrijf", "installateur"),
}
PLACE = re.compile(r"(?:'s-)?[A-ZÀ-Þ][\w'’ -]{0,79}\Z")
SLOT = re.compile(r"\[(?:naam|dienst|plaats)\]")


def proof_terms(branch):
    if branch not in SERVICE or branch not in BRANCH_PROOF:
        return ()
    return TIGHTENED.get(branch, BRANCH_PROOF[branch])


def select(branch):
    """Only explicit supported branches get the definitive concept."""
    dienst = SERVICE.get(branch)
    if not dienst:
        return None
    return {"template_id": TEMPLATE_ID, "dienst": dienst}


def render_history(evidence):
    """Recheck the chosen concept/slots; historical data has no proven name."""
    selection = select(evidence.get("branch"))
    proof = evidence.get("service_evidence")
    if (not selection or evidence.get("template_id") != selection["template_id"]
            or evidence.get("dienst") != selection["dienst"]
            or evidence.get("naam") != "" or not isinstance(proof,dict)
            or proof.get("term") not in proof_terms(evidence["branch"])
            or not proof.get("excerpt") or proof.get("source_url")!=evidence.get("source_url")
            or not isinstance(evidence.get("plaats"),str) or not PLACE.fullmatch(evidence["plaats"])
            or not evidence.get("place_evidence")):
        return None, "branch_or_slots_unproved"
    wanted = re.compile(r"[1-9]\d{3}\s?[A-Z]{2}[ ,]+"
                        + re.escape(evidence["plaats"]) + r" \| "
                        + re.escape(evidence["source_url"]) + r"\Z")
    if (not wanted.fullmatch(evidence["place_evidence"])
            or not _has(proof["excerpt"], proof["term"])):
        return None, "literal_place_or_service_proof_mismatch"
    row, reason = draft_generator.render_record(evidence)
    if (reason or not row or row["subject"]!=draft_generator.SUBJECT
            or not row["body"].startswith("Hallo,\n") or SLOT.search(row["body"])
            or f"naar een {selection['dienst']} in {evidence['plaats']}," not in row["body"]):
        return None, "definitive_template_not_rendered"
    return row, None
