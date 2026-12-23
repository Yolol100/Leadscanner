"""Branch-specific selection of the sole current owner-approved draft concept.

Historical reviewed drafts are not reusable approved templates. Preserve the
23-Dec definitive subject, observation and fallback greeting byte-for-byte.
Only the evidenced service (natural Dutch noun phrase after 'een') and city
vary. The fixed observation is not proof and these are concepts, not send-ready.
"""
import re

import draft_generator
from verify_official_lead import BRANCH_PROOF
from fast_website_evidence import _folded_with_positions

TEMPLATE_ID = "definitief-sjabloon-20261223"
# Explicit grammar-reviewed mapping for every supported unambiguous branch
# in draft_preview.singular_branch_map. Avoid product/mass/plural terms
# after the fixed article 'een', and avoid more specific invented services.
SERVICE = {
    "autoruitbedrijven": "autoruitbedrijf",
    "bakkerijen": "bakkerij",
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
    "slagerijen": "slagerij",
    "slotenmakers": "slotenmaker",
    "speeltuinen": "indoor speeltuin",
    "stukadoors": "stukadoor",
    "tandartspraktijken": "tandarts",
    "tegelzetters": "tegelzetter",
    "trampolineparken": "trampolinepark",
    "tuincentra": "tuincentrum",
    "verblijfsbedrijven": "vakantieverblijf",
    "webshops": "webshop",
    "woonwinkels": "meubelwinkel",
}
# Explicit exact branch names/synonyms. Unlike the discovery proof terms,
# these are not stems or generic products: mentioning a ketel, flower, or
# speciaalzaak does not establish the business offers the named service.
PROOF = {
    "autoruitbedrijven": ("autoruitbedrijf", "autoglasbedrijf"),
    "bakkerijen": ("bakkerij", "bakker"),
    "beregeningsbedrijven": ("bedrijf voor beregening", "beregeningsbedrijf", "irrigatiebedrijf"),
    "bloemisten": ("bloemist", "bloemenwinkel"),
    "bowlingcentra": ("bowlingcentrum", "bowlingbaan"),
    "chiropractiepraktijken": ("chiropractor", "chiropractiepraktijk"),
    "cv-installateurs": ("verwarmingsinstallateur", "cv installateur", "cv installatiebedrijf"),
    "delicatessenzaken": ("delicatessenzaak", "delicatessenwinkel"),
    "dierenartsen": ("dierenarts", "dierenkliniek", "dierenartsenpraktijk"),
    "dierenoppassers": ("dierenoppas", "petsitter"),
    "elektriciens": ("elektricien",),
    "fietsenwinkels": ("fietswinkel", "fietsenwinkel"),
    "fotografen": ("fotograaf", "fotografiestudio"),
    "glaszetters": ("glaszetter", "glaszetbedrijf"),
    "glazenwassers": ("glazenwasser", "glazenwassersbedrijf"),
    "groenonderhoudsbedrijven": ("groenonderhoudsbedrijf",),
    "hondentrainers": ("hondentrainer", "hondentrainingsbedrijf", "hondenschool"),
    "hondenuitlaatservices": ("hondenuitlaatservice",),
    "installatiebedrijven": ("installatiebedrijf", "installateur"),
    "juweliers": ("juwelier", "juwelierszaak"),
    "kartbanen": ("kartbaan", "kartcentrum"),
    "kinderopvangbedrijven": ("kinderopvanglocatie", "kinderdagverblijf", "kinderopvang"),
    "klimhallen": ("klimhal", "klimcentrum"),
    "koeriersbedrijven": ("koerier", "koeriersbedrijf"),
    "loodgieters": ("loodgieter", "loodgietersbedrijf"),
    "makelaars": ("makelaar", "makelaarskantoor"),
    "metselbedrijven": ("metselaar", "metselbedrijf"),
    "midgetgolfbanen": ("midgetgolfbaan", "minigolfbaan"),
    "online diensten": ("online consult", "videoconsult", "online sessie", "video consultation"),
    "osteopathiepraktijken": ("osteopaat", "osteopathiepraktijk"),
    "paintballbedrijven": ("paintballlocatie", "paintballcentrum"),
    "personal trainers": ("personal trainer",),
    "podotherapiepraktijken": ("podotherapeut", "podotherapiepraktijk"),
    "restaurants": ("restaurant",),
    "schilders": ("schilder", "schildersbedrijf"),
    "schoorsteenvegers": ("schoorsteenveger", "schoorsteenveegbedrijf"),
    "slagerijen": ("slagerij", "slager"),
    "sloopbedrijven": ("sloopbedrijf",),
    "slotenmakers": ("slotenmaker", "slotenmakersbedrijf"),
    "speeltuinen": ("indoor speeltuin", "binnenspeeltuin"),
    "stukadoors": ("stukadoor", "stukadoorsbedrijf"),
    "tandartspraktijken": ("tandarts", "tandartspraktijk"),
    "tegelzetters": ("tegelzetter", "tegelzetbedrijf"),
    "trampolineparken": ("trampolinepark",),
    "tuincentra": ("tuincentrum",),
    "verblijfsbedrijven": ("vakantieverblijf", "vakantiewoning"),
    "webshops": ("webshop", "online winkel", "online store"),
    "woonwinkels": ("meubelwinkel", "meubelzaak"),
}
# An official site's identity is already separately verified, but a third-
# party mention in an article isn't a self-description. Require a literal
# first-party ownership/identity phrase directly before the service name.
OWN = r"\b(?:ons|onze|our|(?:wij|we) zijn (?:een|uw|jouw)|we are (?:a|an|your)) "
ACTION = {
    "webshops": r"\b(?:in (?:je |uw |de )?winkelwagen|(?:toevoegen|voeg toe) aan (?:je |uw |de )?winkelwagen|add to cart)\b",
    "online diensten": r"\b(?:boek (?:je |uw |een )?(?:online consult|videoconsult|online sessie)|(?:online consult|videoconsult|online sessie) (?:boeken|inplannen)|book (?:a )?video consultation)\b",
}
NEGATED = re.compile(r"\b(?:geen|niet|no|not)\b(?:\s+\w+){0,3}\s*$")
PLACE = re.compile(r"(?:'s-)?[A-ZÀ-Þ][\w'’ -]{0,79}\Z")
SLOT = re.compile(r"\[(?:naam|dienst|plaats)\]")


def proof_terms(branch):
    if branch not in SERVICE or branch not in BRANCH_PROOF:
        return ()
    return PROOF[branch]


def prepare_source(text):
    """Fold a captured page once, retaining original-character offsets."""
    return _folded_with_positions(text)


def _literal_match(text, pattern, folded_source=None):
    """Extract the exact original source text, not a fabricated paraphrase."""
    folded, positions = prepare_source(text) if folded_source is None else folded_source
    for match in re.finditer(pattern, folded):
        if NEGATED.search(folded[max(0, match.start() - 45):match.start()]):
            continue
        start, end = positions[match.start()], positions[match.end() - 1] + 1
        literal = text[start:end]
        if re.search(r"[.?!;:\n]", literal) or re.match(r"[-–—][a-zA-Z]", text[end:]):
            continue
        if re.match(r" (?:klanten|gids|reviews|partner(?:s)?|software|marketing|advies|benodigdheden)\b", folded[match.end():]):
            continue
        return literal
    return ""


def service_proof(branch, text, source_url, folded_source=None):
    folded_source = prepare_source(text) if folded_source is None else folded_source
    for term in proof_terms(branch):
        excerpt = _literal_match(text, OWN + re.escape(term) + r"\b", folded_source)
        if excerpt:
            return {"term": term, "excerpt": excerpt, "source_url": source_url}
    return None


def action_proof(branch, text, source_url, folded_source=None):
    if branch not in ACTION:
        return None
    excerpt = _literal_match(text, ACTION[branch], folded_source)
    return {"excerpt": excerpt, "source_url": source_url} if excerpt else None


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
            or not isinstance(proof.get("excerpt"), str) or not proof["excerpt"]
            or proof.get("source_url")!=evidence.get("source_url")
            or not isinstance(evidence.get("plaats"),str) or not PLACE.fullmatch(evidence["plaats"])
            or not evidence.get("place_evidence")):
        return None, "branch_or_slots_unproved"
    wanted = re.compile(r"[1-9]\d{3}\s?[A-Z]{2}[ ,]+"
                        + re.escape(evidence["plaats"]) + r" \| "
                        + re.escape(evidence["source_url"]) + r"\Z")
    if (not wanted.fullmatch(evidence["place_evidence"])
            or service_proof(evidence["branch"], proof["excerpt"], evidence["source_url"]) != proof):
        return None, "literal_place_or_service_proof_mismatch"
    if evidence["branch"] in ACTION:
        action = evidence.get("action_evidence")
        if (not isinstance(action, dict) or not isinstance(action.get("excerpt"), str)
                or action_proof(evidence["branch"], action["excerpt"], evidence["source_url"]) != action):
            return None, "online_action_not_proved"
    row, reason = draft_generator.render_record(evidence)
    if (reason or not row or row["subject"]!=draft_generator.SUBJECT
            or not row["body"].startswith("Hallo,\n") or SLOT.search(row["body"])
            or f"naar een {selection['dienst']} in {evidence['plaats']}," not in row["body"]):
        return None, "definitive_template_not_rendered"
    # This is a private QA flag; the existing seven-column queue stays intact.
    row["verzendgereed"] = False
    return row, None
