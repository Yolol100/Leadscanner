"""Fast, private, opt-in recheck of official company websites.

Reads existing Approved or Review450 records; NEVER edits them, produces mail
copy, sends anything, or publishes prospect facts into GitHub output.
One homepage + at most one same-host contact page, with exact email readback.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit, urljoin

import requests
from google.auth.exceptions import RefreshError

from approved_handoff import COLS as APPROVED_COLUMNS
from private_candidate_handoff import SHEET_ID, authorized_writer
from verify_official_lead import (BRANCH_PROOF, CATEGORIES, norm,
                                  verify_official_site)

REVIEW_COLUMNS = (
    "draft_id", "created_at", "company", "email", "source_url", "subject",
    "body", "website", "cluster", "branch", "evidence_url", "evidence",
    "origin", "qa_status", "run_id", "task")
SOURCES = {
    "Approved": ("Approved!A1:I101", list(APPROVED_COLUMNS), 100),
    "Review450": ("Review450!A1:P451", list(REVIEW_COLUMNS), 450),
}
TAB = "WebsiteEvidence"
HISTORY_NEEDS_MANUAL_SOURCE = "LeadHistoryNeedsManual500"
SECOND_PASS_SOURCE = "LeadHistorySecondPass500"
COLUMNS = (
    "record_key", "source_tab", "source_row", "source_sha256", "company",
    "website", "email", "branch", "email_source_url", "facts_json",
    "feature_mentions_json", "checked_at", "status", "reason",
    "plaats", "plaats_bron")
# Rows written before plaats existed carry only these leading columns.
# The new fields are appended at the end so every existing reader of the
# first fourteen columns keeps working unchanged.
LEGACY_COLUMNS = COLUMNS[:14]
BATCH_SIZE = 100
MAX_WORKERS = 8
MAX_RECORDS = 2199  # Existing 2200-row WebsiteEvidence grid, including its header.
TTL_SECONDS = 24 * 3600
ZIP_NL = re.compile(r"\b[1-9]\d{3}\s?[A-Z]{2}\b")
_PLACE_WORD = r"(?:'s-)?[A-ZÀ-Þ][\w'’-]*"
_PLACE_PARTICLE = r"(?:aan|bij|den|der|het|in|op|ten|ter|'t)"
# CBS BAG-woonplaatsen 2026 (table 86312NED), CC BY 4.0.
# Source: https://www.cbs.nl/nl-nl/cijfers/detail/86312NED
# The gazetteer contains 2,427 unique spellings across 2,502 place records.
_PLACE_NAMES_PATH = (Path(__file__).resolve().parent.parent
                     / "data" / "nl_woonplaatsen_2026.txt")
NL_PLACE_NAMES = frozenset(
    norm(line.strip()) for line in _PLACE_NAMES_PATH.read_text(
        encoding="utf-8").splitlines()
    if line.strip() and not line.lstrip().startswith("#")
)
if len(NL_PLACE_NAMES) < 2400:
    raise RuntimeError("nl_place_gazetteer_missing_or_incomplete")

# Stop words remain a cheap early boundary; the CBS name match is authoritative.
_PLACE_STOP_WORDS = (
    r"openingstijden|bedrijfsgegevens|e-?mail|email|kvk|k\.v\.k\.?|"
    r"btw|nl|onze|ma|maandag|dinsdag|woensdag|donderdag|vrijdag|"
    r"zaterdag|zondag|contact|tel|telefoon|telefoonnummer|adres|route|"
    r"website|bank|iban|rekeningnummer")
ZIP_PLACE = re.compile(
    _PLACE_WORD + r"(?:\s+(?!(?i:" + _PLACE_STOP_WORDS + r")\b)"
    r"(?:" + _PLACE_PARTICLE + r"\s+)*" + _PLACE_WORD + r")*")
_PLACE_BLOCKLIST = frozenset({"nederland"})
# Common Dutch exonym/short name accepted for the formal CBS woonplaats.
NL_PLACE_ALIASES = {"den haag": "Den Haag", "the hague": "Den Haag"}


def _place_after_postcode(text, end):
    """Place name directly after a postcode match, or "" when not proven.

    Dutch addresses write the place directly after the postcode
    ("1234 AB Rotterdam"). Only capitalised words count, with lowercase
    particles ("aan den", "op", "ter") allowed between them. Anything
    else ends the candidate; nothing is looked up or guessed.
    """
    pos = end
    while pos < len(text) and text[pos] in " ,":
        pos += 1
    match = ZIP_PLACE.match(text, pos)
    if not match:
        return "", end

    # The regex finds a capitalised candidate, but that candidate can still
    # absorb page labels (e.g. "Soest E-mailadres"). Walk its token
    # boundaries from longest to shortest and accept only a CBS BAG place.
    candidate = match.group(0).strip()
    boundaries = [token.end() for token in re.finditer(r"\S+", candidate)]
    for boundary in reversed(boundaries):
        name = candidate[:boundary].strip(" ,;:")
        normalized = norm(name)
        if normalized in NL_PLACE_NAMES and normalized not in _PLACE_BLOCKLIST:
            return name, pos + boundary
        if normalized in NL_PLACE_ALIASES:
            return NL_PLACE_ALIASES[normalized], pos + boundary
    return "", end


def _extract_plaats(pages):
    """One proven place per record, with a literal excerpt as its proof.

    Scans the same captured official pages as the postcode gate and reads
    the place name that directly follows a postcode on that same page.
    Returns (plaats, plaats_bron) where plaats_bron is the literal
    postcode+place excerpt plus the page URL. Both are empty when no
    postcode is directly followed by a place name, and also when two
    different places appear (ambiguous): the place then stays unproven
    and the record can only be completed by hand. No external postcode
    API or lookup table is ever consulted.
    """
    found = {}
    for url, text in pages:
        plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(text)))
        for match in ZIP_NL.finditer(plain):
            name, end = _place_after_postcode(plain, match.end())
            if not name:
                continue
            key = norm(name)
            if key not in found:
                excerpt = plain[match.start():end].strip()[:80]
                found[key] = (name, excerpt + " | " + str(url))
    if len(found) != 1:
        return "", ""
    return next(iter(found.values()))
DETAILS = {
    "restaurants": ("groepsarrangement", "groepsmenu", "afhalen", "catering", "high tea"),
    "fietsenwinkels": ("proefrit", "elektrische fiets", "tweedehands fietsen", "fietsverhuur"),
    "kappers": ("balayage", "bruidskapsel", "haarkleuring", "highlights"),
    "bloemisten": ("rouwbloemen", "bruidsboeket", "bloemenabonnement"),
    "hoveniers": ("tuinontwerp", "tuinonderhoud", "bestrating", "bedrijfstuin"),
    "fysiotherapiepraktijken": ("handtherapie", "sportfysiotherapie", "manuele therapie"),
    "schoonheidssalons": ("pedicure", "gezichtsbehandeling", "nagelverzorging"),
    "garages": ("apk", "camperonderhoud", "bandenwissel"),
    "schilders": ("houtrotherstel", "kleuradvies", "restauratie"),
    "stukadoors": ("cinewall", "spuitwerk", "buitenstucwerk"),
    # Do not infer a generic sales angle from a branch label. These are
    # concrete, independently confirmable offers on the official website.
    "logiesbedrijven": ("familiekamer", "fietsverhuur", "vergaderruimte",
                        "ontbijtbuffet", "huisdieren toegestaan"),
    "horecazaken": ("high tea", "brunch", "borrelplank", "live muziek",
                    "catering"),
    "sportscholen": ("personal training", "groepsles", "proefles", "pilates",
                    "bootcamp"),
}
FEATURE_MENTIONS = {
    "booking": ("online boeken", "boek een afspraak", "afspraak maken", "boekingssysteem"),
    "webshop": ("webshop", "online bestellen", "winkelwagen"),
    "reservation": ("online reserveren", "tafel reserveren", "reserveringsformulier"),
    "test_ride": ("proefrit", "testrit"),
    "groups": ("groepsarrangement", "groepsreservering", "groepsmenu"),
    "takeaway": ("afhalen", "afhaalmenu"),
}


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True).encode()).hexdigest()


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def _fresh(value):
    try:
        date = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        age = (datetime.now(timezone.utc) - date).total_seconds()
        return date.tzinfo is not None and 0 <= age < TTL_SECONDS
    except (TypeError, ValueError, AttributeError):
        return False


def _read(conn, range_a1):
    url = ("https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID +
           "/values/" + quote(range_a1, safe=""))
    response = conn.get(url, timeout=35)
    if response.status_code != 200:
        raise RuntimeError("private_evidence_sheet_read_failed")
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError("private_evidence_sheet_shape_invalid")
    # A valid empty Google Sheets range omits the 'values' field.
    # Caller _input still requires all official source headers; only an
    # interrupted or freshly created evidence-cache tab may be empty.
    values = payload.get("values", [])
    if not isinstance(values, list):
        raise RuntimeError("private_evidence_sheet_shape_invalid")
    return values


def _service_branch_map():
    """Use the same unambiguous branch-to-service crosswalk as draft_preview."""
    from target_scope import REQUEST_CATEGORY_ALIASES
    candidates = {}
    for keyword, aliases in REQUEST_CATEGORY_ALIASES.items():
        leaves = {CATEGORIES[alias][1] for alias in aliases
                  if alias in CATEGORIES}
        if len(leaves) == 1:
            candidates.setdefault(next(iter(leaves)), set()).add(keyword)
    result = {branch: next(iter(words)) for branch, words in candidates.items()
              if len(words) == 1}
    # Explicit, reviewed service nouns for exact WebsiteEvidence branch
    # values — identical to the four mappings draft_preview gained in
    # PR #1931, so the scan side accepts the same branches as complete.
    # All other branches remain fail-closed unless uniquely mapped above;
    # "horecazaken" stays unmapped on purpose (too broad to name honestly).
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


def _history_key(row):
    return tuple(str(row.get(field) or "").strip().casefold().rstrip("/")
                 for field in ("company", "email", "website"))


def select_history_needs_manual(history_rows, evidence_rows, *,
                                limit=500, service_map=None):
    """Pick incomplete verified LeadHistory rows, fresh leads first.

    Register order is kept inside two tiers: leads with no WebsiteEvidence
    row yet (never checked) come before leads that already have an evidence
    row but stayed incomplete (already checked). A checked lead is never
    excluded — it fills the cohort once the fresh supply runs out — but a
    batch can no longer re-select the same front window forever while
    deeper, never-checked leads wait behind it.
    """
    if not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("history_evidence_limit_invalid")
    service_map = service_map if service_map is not None else _service_branch_map()
    evidence_index = {}
    for evidence in evidence_rows:
        key = _history_key(evidence)
        if all(key):
            evidence_index.setdefault(key, []).append(evidence)

    fresh = []
    seen = []
    for row in history_rows:
        if str(row.get("status") or "").strip() != "verified_lead":
            continue
        matches = evidence_index.get(_history_key(row), [])
        complete = {
            (str(item.get("branch") or "").strip(),
             str(item.get("plaats") or "").strip(),
             str(item.get("plaats_bron") or "").strip())
            for item in matches
            if str(item.get("status") or "").startswith("verified_")
            and str(item.get("branch") or "").strip() in service_map
            and str(item.get("plaats") or "").strip()
            and str(item.get("plaats_bron") or "").strip()
        }
        if len(complete) == 1:
            continue

        branch_values = {
            str(item.get("branch") or "").strip()
            for item in matches if str(item.get("branch") or "").strip()
        }
        history_branch = str(row.get("branch") or
                             row.get("branche_meervoud") or "").strip()
        if history_branch:
            branch_values.add(history_branch)
        branch = next(iter(branch_values)) if len(branch_values) == 1 else ""
        source_row = str(row.get("_source_row") or "")
        identity = [row.get("first_seen_run"), row.get("company"),
                    row.get("website"), row.get("email"), source_row]
        candidate = {
            "record_key": "LeadHistory:" + _digest(identity)[:24],
            "source_tab": "LeadHistory",
            "source_row": source_row,
            "source_sha256": _digest([
                row.get("company"), row.get("website"), row.get("email"), branch]),
            "company": str(row.get("company") or "").strip(),
            "website": str(row.get("website") or "").strip(),
            "email": str(row.get("email") or "").strip(),
            "branch": branch,
        }
        # Any stored evidence row means this lead was already checked in
        # this campaign and stayed incomplete: it queues behind every
        # never-checked lead instead of blocking the front of the window.
        (seen if matches else fresh).append(candidate)
    return (fresh + seen)[:limit]



def _input_second_pass(conn):
    """Same sliding window, but only previously checked incomplete records."""
    from registry_readonly import LEAD_HISTORY_HEADERS
    raw = _read(conn, "LeadHistory!A1:H3000")
    evidence = _read(conn, "WebsiteEvidence!A1:P2200")
    if not raw or raw[0] != list(LEAD_HISTORY_HEADERS):
        raise RuntimeError("lead_history_headers_invalid")
    if evidence and evidence[0] not in (list(COLUMNS), list(LEGACY_COLUMNS)):
        raise RuntimeError("evidence_cache_headers_invalid")
    history = [dict(zip(LEAD_HISTORY_HEADERS, list(r) + [""] *
                       (len(LEAD_HISTORY_HEADERS) - len(r)))) for r in raw[1:]]
    for i, row in enumerate(history, 2):
        row["_source_row"] = str(i)
    old = [dict(zip(COLUMNS, list(r) + [""] * (len(COLUMNS) - len(r))))
           for r in evidence[1:]] if evidence else []
    seen = {_history_key(row) for row in old
            if row.get("source_tab") == "LeadHistory"
            and row.get("reason") != "second_pass_checked"}
    # Filter to the already-checked tier before applying the existing
    # incomplete-tuple selector; never lose seen leads behind fresh rows.
    checked_history = [row for row in history if _history_key(row) in seen]
    selected = select_history_needs_manual(checked_history, old, limit=500)
    return selected, _digest([raw, evidence])


def _second_html(html):
    """Public visible text plus first-party JSON-LD and Cloudflare decoded mail."""
    from verify_official_lead import PublicHTML
    parser = PublicHTML()
    parser.feed(html)
    texts = [" ".join(parser.texts)]
    for match in re.finditer(r"<script[^>]*type=['\\\"]application/ld\+json['\\\"][^>]*>(.*?)</script>", html, re.I | re.S):
        try:
            obj = json.loads(match.group(1))
            def visit(value, depth=0):
                if depth > 6:
                    return
                if isinstance(value, list):
                    for item in value[:20]:
                        visit(item, depth + 1)
                if isinstance(value, dict):
                    for key, item in value.items():
                        if key.lower() in ("name", "description", "email", "postalcode", "addresslocality", "@type") and isinstance(item, str):
                            texts.append(item[:500])
                        elif isinstance(item, (dict, list)):
                            visit(item, depth + 1)
            visit(obj)
        except (ValueError, TypeError):
            pass
    for token in re.findall(r"data-cfemail=['\\\"]([a-fA-F0-9]{8,256})['\\\"]", html):
        try:
            raw = bytes.fromhex(token)
            decoded = bytes(x ^ raw[0] for x in raw[1:]).decode("utf-8")
            if re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,63}", decoded, re.I):
                texts.append(decoded)
        except (ValueError, UnicodeError):
            pass
    return " ".join(texts), parser.links



_SECOND_SCHEMA_TYPES = {
    "Restaurant": "restaurants", "CafeOrCoffeeShop": "horecazaken",
    "BarOrPub": "horecazaken", "Hotel": "logiesbedrijven",
    "LodgingBusiness": "logiesbedrijven", "Motel": "logiesbedrijven",
    "BedAndBreakfast": "logiesbedrijven", "Hostel": "logiesbedrijven",
    "HairSalon": "kappers", "BeautySalon": "schoonheidssalons",
    "NailSalon": "schoonheidssalons", "DaySpa": "wellnessbedrijven",
    "AutoRepair": "garages", "AutoBodyShop": "schadeherstelbedrijven",
    "AutoWash": "autoverzorgingsbedrijven", "Bakery": "bakkerijen",
    "Physiotherapy": "fysiotherapiepraktijken",
    "Dentist": "tandartspraktijken", "Electrician": "elektriciens",
    "Plumber": "loodgieters", "RoofingContractor": "dakdekkers",
    "GeneralContractor": "aannemers", "HousePainter": "schilders",
    "Locksmith": "slotenmakers", "MovingCompany": "verhuisbedrijven",
    "HVACBusiness": "installatiebedrijven", "CleaningService": "schoonmaakbedrijven",
    "HealthClub": "sportscholen", "ExerciseGym": "sportscholen",
    "VeterinaryCare": "dierenartsen", "PetStore": "dierenwinkels",
    "Florist": "bloemisten", "BikeStore": "fietsenwinkels",
    "ClothingStore": "kledingwinkels", "FurnitureStore": "woonwinkels",
    "HomeGoodsStore": "woonwinkels", "Optician": "optiekzaken",
    "Pharmacy": "apotheken", "TravelAgency": "reisbureaus",
    "RealEstateAgent": "makelaars", "AccountingService": "administratiekantoren",
    "LegalService": "advocatenkantoren", "InsuranceAgency": "verzekeringskantoren",
    "FuneralHome": "uitvaartbedrijven", "Laundry": "wasserijen",
    "DryCleaningOrLaundry": "wasserijen", "Store": "woonwinkels",
}


class _SecondPages(list):
    def __init__(self, rows, home_html):
        super().__init__(rows)
        self.home_html = home_html


def _second_home_presentation(html):
    """Separate homepage title, H1, non-navigation content and JSON-LD types."""
    from html.parser import HTMLParser

    class Presentation(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack = []
            self.title = []
            self.h1 = []
            self.content = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            label = (str(attrs.get("class") or "") + " " +
                     str(attrs.get("id") or "")).lower()
            skip = (tag in ("nav", "footer", "header", "aside", "script",
                            "style", "noscript", "template")
                    or any(x in label for x in ("menu", "footer", "nav"))
                    or "hidden" in attrs or "inert" in attrs
                    or (attrs.get("aria-hidden") or "").lower() == "true")
            self.stack.append((tag, skip or
                               (self.stack[-1][1] if self.stack else False)))

        def handle_endtag(self, tag):
            for index in range(len(self.stack) - 1, -1, -1):
                if self.stack[index][0] == tag:
                    del self.stack[index:]
                    break

        def handle_data(self, data):
            if not data.strip() or not self.stack:
                return
            tags = [tag for tag, _ in self.stack]
            if "title" in tags:
                self.title.append(data)
            if "h1" in tags and not self.stack[-1][1]:
                self.h1.append(data)
            if not self.stack[-1][1] and "head" not in tags:
                self.content.append(data)

    parser = Presentation()
    parser.feed(html)
    types = []
    for match in re.finditer(r"<script[^>]*type=['\"]application/ld\+json['\"][^>]*>(.*?)</script>",
                             html, re.I | re.S):
        try:
            obj = json.loads(match.group(1))
            def visit(value):
                if isinstance(value, list):
                    for item in value[:50]:
                        visit(item)
                elif isinstance(value, dict):
                    values = value.get("@type", [])
                    for item in (values if isinstance(values, list) else [values]):
                        if isinstance(item, str):
                            types.append(item.rsplit("/", 1)[-1].rsplit("#", 1)[-1])
                    for key, item in value.items():
                        if key != "@type" and isinstance(item, (dict, list)):
                            visit(item)
            visit(obj)
        except (ValueError, TypeError):
            pass
    return (" ".join(parser.title), " ".join(parser.h1),
            " ".join(parser.content), types)


def _second_term_hits(text, terms):
    folded = norm(text)
    return [(term, len(re.findall(
        r"\b" + re.escape(norm(term)) + r"[a-z]*\b", folded)))
        for term in terms]


def _second_dominant_branch(branches, html):
    title, h1, content, types = _second_home_presentation(html)
    for schema_type in sorted(types, key=lambda item: item == "Store"):
        family = _SECOND_SCHEMA_TYPES.get(schema_type)
        if family in branches and family in BRANCH_PROOF:
            return family, "dominance:jsonld:" + schema_type
    title_hits = [(family, term) for family in sorted(branches)
                  for term, count in _second_term_hits(
                      title + " " + h1, BRANCH_PROOF[family]) if count]
    if len({family for family, _ in title_hits}) == 1:
        family, term = title_hits[0]
        return family, "dominance:title:" + term
    counts = {family: sum(count for _, count in _second_term_hits(
        content, BRANCH_PROOF[family])) for family in branches}
    ranked = sorted(counts, key=lambda family: (-counts[family], family))
    if ranked and counts[ranked[0]] > 0 and (
            len(ranked) == 1 or counts[ranked[0]] > counts[ranked[1]]):
        family = ranked[0]
        return family, "dominance:content:" + family + ":" + str(counts[family])
    return "", ""


def _second_live_pages(record, session):
    from verify_official_lead import (_get, _robots_policy, _safe_same_site,
                                      _same_site_shape, public_get, AGENT)
    from xml.etree import ElementTree
    site = record["website"]
    host = urlsplit(site).hostname
    if not host or not _safe_same_site(site, host):
        return [], False
    policy = _robots_policy(site, session)
    if policy is None:
        return [], False
    home = _get(site, host, session, policy=policy, robots_base=site)
    if home is None:
        return [], True
    text, links = _second_html(home)
    pages = _SecondPages([(site, text)], home)
    urls = [urljoin(site, link) for link in links]
    selected = []
    for url in urls:
        if url != site and url not in selected and _same_site_shape(url, host):
            selected.append(url)
    selected.sort(key=lambda url: (not any(term in urlsplit(url).path.lower()
                        for term in ("contact", "over", "about", "dienst", "service")), url))
    for url in selected[:5]:
        html = _get(url, host, session, policy=policy, robots_base=site)
        if html is not None:
            pages.append((url, _second_html(html)[0]))
    return pages, False


def inspect_second_pass(record):
    """Strict existing activity, exact email, and CBS place on deeper first-party pages."""
    from verify_official_lead import identity_words_match, identity_text_without_contacts
    start = time.monotonic()
    result = _initial_result(record)
    try:
        with requests.Session() as session:
            pages, blocked = _second_live_pages(record, session)
        if not pages:
            result["reason"] = "second_pass_no_pages"
            return result
        text = norm(" ".join(page for _, page in pages))
        if not identity_words_match(record["company"], identity_text_without_contacts(pages[0][1])):
            result["reason"] = "second_pass_identity_unconfirmed"
            return result
        email = record["email"].casefold()
        pattern = re.compile(r"(?<![a-z0-9._%+-])" + re.escape(email) + r"(?![a-z0-9.-])", re.I)
        email_url = next((url for url, page in pages if pattern.search(page)), "")
        place, source = _extract_plaats(pages)
        branches = {branch for branch, terms in BRANCH_PROOF.items()
                    if any(re.search(r"\b" + re.escape(norm(term)) + r"[a-z]*\b", text)
                           for term in terms)}
        branch = next(iter(branches)) if len(branches) == 1 else ""
        branch_proof = ""
        if len(branches) > 1:
            branch, branch_proof = _second_dominant_branch(
                branches, getattr(pages, "home_html", ""))
        if email_url and place and not branch:
            result["reason"] = "second_pass_branch_unproven"
            result["_partial"] = True
        elif email_url and place and branch and branch not in _service_branch_map():
            result["reason"] = "second_pass_branch_unmapped"
            result["_partial"] = True
        elif email_url and place and branch and branch in _service_branch_map():
            official = {"email": email, "branche_meervoud": branch, "source_url": email_url}
            result = inspect_verified(dict(record, branch=branch), official, pages, max_pages=6)
            if not result.get("plaats"):
                result = _initial_result(record)
        else:
            result["reason"] = "second_pass_incomplete"
        result["_unmapped"] = ([branch] if branch and
                               branch not in _service_branch_map() else [])
        if branch_proof:
            result["_branch_proof"] = branch_proof
            result["reason"] += "|" + branch_proof
        return result
    except Exception:
        result["reason"] = "second_pass_request_failed"
        return result
    finally:
        result["_check_duration_ms"] = round((time.monotonic() - start) * 1000)


def _input_history_needs_manual(conn):
    from registry_readonly import LEAD_HISTORY_HEADERS

    history_values = _read(conn, "LeadHistory!A1:H3000")
    evidence_values = _read(conn, "WebsiteEvidence!A1:P2200")
    if (not history_values or history_values[0] != list(LEAD_HISTORY_HEADERS)):
        raise RuntimeError("lead_history_headers_invalid")
    if evidence_values and evidence_values[0] not in (
            list(COLUMNS), list(LEGACY_COLUMNS)):
        raise RuntimeError("evidence_cache_headers_invalid")

    history_rows = []
    for number, raw in enumerate(history_values[1:], start=2):
        if len(raw) > len(LEAD_HISTORY_HEADERS):
            raise RuntimeError("lead_history_row_invalid")
        padded = list(raw) + [""] * (len(LEAD_HISTORY_HEADERS) - len(raw))
        row = dict(zip(LEAD_HISTORY_HEADERS, padded))
        row["_source_row"] = str(number)
        history_rows.append(row)

    evidence_rows = []
    if evidence_values:
        for raw in evidence_values[1:]:
            if len(raw) > len(COLUMNS):
                raise RuntimeError("evidence_cache_row_invalid")
            padded = list(raw) + [""] * (len(COLUMNS) - len(raw))
            evidence_rows.append(dict(zip(COLUMNS, padded)))

    candidates = select_history_needs_manual(
        history_rows, evidence_rows, limit=500)
    if len(candidates) != 500:
        raise RuntimeError("history_needs_manual_cohort_under_500")
    return candidates, _digest([history_values, evidence_values])


def _input(conn, source, batch):
    if source == SECOND_PASS_SOURCE:
        if batch != 1:
            raise ValueError("evidence_batch_invalid")
        return _input_second_pass(conn)
    if source == HISTORY_NEEDS_MANUAL_SOURCE:
        if batch != 1:
            raise ValueError("evidence_batch_invalid")
        return _input_history_needs_manual(conn)
    if source not in SOURCES or not isinstance(batch, int):
        raise ValueError("evidence_source_invalid")
    location, columns, maximum = SOURCES[source]
    max_batches = (maximum + BATCH_SIZE - 1) // BATCH_SIZE
    if not 1 <= batch <= max_batches:
        raise ValueError("evidence_batch_invalid")
    raw = _read(conn, location)
    if not raw or raw[0] != columns:
        raise RuntimeError("evidence_source_headers_changed")
    if source == "Review450" and len(raw) != 451:
        raise RuntimeError("evidence_review450_incomplete")
    if source == "Approved" and not 2 <= len(raw) <= 101:
        raise RuntimeError("evidence_approved_empty")
    start = (batch - 1) * BATCH_SIZE
    extracted = []
    for index in range(start, min(maximum, len(raw) - 1, start + BATCH_SIZE)):
        values = raw[index + 1]
        if len(values) != len(columns):
            raise RuntimeError("evidence_source_row_invalid")
        row = dict(zip(columns, values))
        branch = row["branch"] if source == "Review450" else row["branche_meervoud"]
        if (not all(row.get(k) for k in ("company", "website", "email")) or
                not branch or
                (source == "Approved" and row["status"] != "verified_website_and_email")):
            raise RuntimeError("evidence_source_record_not_verified")
        key = (source + ":" + row["draft_id"] if source == "Review450" else
               "Approved:" + _digest([row["company"], row["website"], row["email"]])[:24])
        extracted.append({
            "record_key": key, "source_tab": source, "source_row": str(index + 2),
            "source_sha256": _digest([row["company"], row["website"], row["email"], branch]),
            "company": row["company"], "website": row["website"],
            "email": row["email"], "branch": branch,
        })
    if not extracted or len({r["record_key"] for r in extracted}) != len(extracted):
        raise RuntimeError("evidence_empty_or_duplicate_batch")
    return extracted, _digest(raw)

def _has(text, phrase):
    text, phrase = norm(text), norm(phrase)
    if not phrase:
        return False
    for match in re.finditer(r"\b" + re.escape(phrase) + r"[a-z]*\b", text):
        # Do not present explicitly denied services as offered services.
        prefix = text[max(0, match.start() - 45):match.start()]
        if re.search(r"\b(geen|niet|no|not)\b(?:\s+\w+){0,3}\s*$", prefix):
            continue
        return True
    return False


def _folded_with_positions(text):
    """Normalize like norm(), retaining offsets for truthful source excerpts."""
    folded, positions = [], []
    for index, char in enumerate(text):
        for part in unicodedata.normalize("NFKD", char).casefold():
            if unicodedata.combining(part):
                continue
            if ("a" <= part <= "z") or ("0" <= part <= "9"):
                folded.append(part)
                positions.append(index)
            elif folded and folded[-1] != " ":
                folded.append(" ")
                positions.append(index)
    if folded and folded[-1] == " ":
        folded.pop()
        positions.pop()
    return "".join(folded), positions


def _excerpt(text, phrase):
    """Quote the affirmative source text using the same folded match as _has.

    HTML may publish 'café' while BRANCH_PROOF contains 'cafe'. Matching
    directly against the source dropped those legitimate accents. Keep an
    original-character offset for each folded character so the quote is
    still an exact excerpt, never manufactured or inferred.
    """
    normalized, positions = _folded_with_positions(text)
    target = norm(phrase)
    if not target:
        return ""
    pattern = r"\b" + re.escape(target) + r"[a-z]*\b"
    for match in re.finditer(pattern, normalized):
        before = normalized[max(0, match.start() - 45):match.start()]
        if re.search(r"\b(geen|niet|no|not)\b(?:\s+\w+){0,3}\s*$", before):
            continue
        original_start = positions[match.start()]
        original_end = positions[match.end() - 1] + 1
        last_boundary = max(text.rfind(mark, 0, original_start) for mark in ".?!\n")
        start = max(last_boundary + 1, original_start - 35)
        return re.sub(r"\s+", " ", text[start:original_end + 85]).strip()[:150]
    return ""


def _mentions(pages, words, limit):
    out = []
    for term in words:
        for url, page in pages:
            if _has(page, term):
                excerpt = _excerpt(page, term)
                if excerpt:
                    out.append({"term": term, "excerpt": excerpt, "source_url": url})
                    break
        if len(out) == limit:
            break
    return out


OBSERVATIE_WERKWOORDEN = (
    "werkzaam", "werkgebied", "actief in", "gevestigd", "regio",
    "omgeving", "specialist", "vakkundig", "erkend", "24/7",
    "spoeddienst")
_SENTENCE = re.compile(r"[^.!?]+(?:[.!?]+(?=\s|$)|$)")
_EMAIL_LIKE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE_NL = re.compile(r"(?:\+31|0031|0)(?:[\s-]?\d){9}")
_DIGIT_RUN = re.compile(r"\d{8,}")


def _observatie_sentences(text):
    """Normalize captured text and split it into literal sentences."""
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(text)))
    return [match.group(0).strip() for match in _SENTENCE.finditer(plain)]


def _observatie_fragments(text):
    """Split captured page text on line breaks, |, and bullet separators."""
    plain = re.sub(r"<[^>]+>", " ", str(text))
    if not re.search(r"[\r\n|•]", plain):
        return []
    return [re.sub(r"\s+", " ", part).strip()
            for part in re.split(r"[\r\n|•]+", plain)
            if re.sub(r"\s+", " ", part).strip()]


def _observatie_contactgegeven(text):
    return bool(
        _EMAIL_LIKE.search(text) or "://" in text
        or "www." in text.casefold()
        or _DIGIT_RUN.search(text)
        or _PHONE_NL.search(text)
        or ZIP_NL.search(text))


def _extract_observatie(pages, plaats, branch, diagnostics=None):
    """Pick one literal observation; sentence classes precede fragments."""
    diag = diagnostics if diagnostics is not None else {}
    diag.update({key: 0 for key in (
        "kandidaten_gezien", "te_kort", "te_lang", "contactgegeven",
        "geen_term")})
    terms = tuple(BRANCH_PROOF.get(branch, ())) + tuple(
        DETAILS.get(branch, ()))
    if not terms:
        return "", ""

    sentence_a, sentence_b, fragment_a, fragment_b = [], [], [], []
    for url, text in pages:
        candidates = ([("sentence", item) for item in _observatie_sentences(text)] +
                      [("fragment", item) for item in _observatie_fragments(text)])
        for kind, candidate in candidates:
            if not candidate:
                continue
            diag["kandidaten_gezien"] += 1
            minimum, maximum = ((30, 160) if kind == "sentence" else (15, 120))
            if len(candidate) < minimum or (
                    kind == "fragment" and len(candidate.split()) < 3):
                diag["te_kort"] += 1
                continue
            if len(candidate) > maximum:
                diag["te_lang"] += 1
                continue
            if _observatie_contactgegeven(candidate):
                diag["contactgegeven"] += 1
                continue
            has_term = any(_has(candidate, term) for term in terms)
            is_a = bool(plaats and _has(candidate, plaats) and has_term)
            is_b = has_term and any(
                _has(candidate, word) for word in OBSERVATIE_WERKWOORDEN)
            if is_a:
                (sentence_a if kind == "sentence" else fragment_a).append(
                    (url, candidate))
            elif is_b:
                (sentence_b if kind == "sentence" else fragment_b).append(
                    (url, candidate))
            else:
                diag["geen_term"] += 1
    for candidates in (sentence_a, sentence_b, fragment_a, fragment_b):
        if candidates:
            url, candidate = candidates[0]
            return candidate, url
    return "", ""



def _initial_result(record):
    return dict(record, checked_at=_utc_now(), email_source_url="",
                _observatie_diag={},
                facts_json="[]", feature_mentions_json="[]",
                status="needs_manual_check", reason="official_source_unconfirmed",
                plaats="", plaats_bron="")


def inspect_verified(record, official, pages, *, max_pages=2):
    """Classify facts from verified pages without a second network request.

    The official business/email check must already have been performed by
    verify_official_site. A missing or mismatching proof is fail-closed.
    """
    result = _initial_result(record)
    if not isinstance(official, dict) or not isinstance(pages, list):
        result["reason"] = "official_company_or_email_not_confirmed"
        return result
    if (official.get("email", "").casefold() != record["email"].casefold() or
            official.get("branche_meervoud") != record["branch"]):
        result["reason"] = "official_identity_email_or_branch_mismatch"
        return result
    safe_pages = []
    site = urlsplit(record["website"])
    if site.scheme not in ("https", "http") or not site.hostname:
        result["reason"] = "website_url_invalid"
        return result
    for page in pages[:max_pages]:
        if not isinstance(page, (list, tuple)) or len(page) != 2:
            continue
        page_url, page_text = page
        url = urlsplit(str(page_url))
        if (url.scheme not in ("https", "http") or
                not url.hostname or
                url.hostname.removeprefix("www.").casefold() !=
                site.hostname.removeprefix("www.").casefold()):
            continue
        safe_pages.append((str(page_url), str(page_text)[:750000]))
    if not safe_pages:
        result["reason"] = "source_pages_not_captured"
        return result
    if not ZIP_NL.search(" ".join(text for _, text in safe_pages)):
        result["reason"] = "dutch_locality_not_confirmed"
        return result
    try:
        terms = DETAILS.get(record["branch"], ())
        facts = _mentions(safe_pages, terms, 2)
        activity = _mentions(safe_pages, BRANCH_PROOF[record["branch"]], 1)
        if not activity:
            result["reason"] = "activity_not_confirmed"
            return result
        features = []
        for label, words in FEATURE_MENTIONS.items():
            for finding in _mentions(safe_pages, words, 1):
                features.append({**finding, "feature": label,
                                 "certainty": "text_mention_only"})
        plaats, plaats_bron = _extract_plaats(safe_pages)
        # One literal self-describing sentence from the same pages
        # becomes the lead fact: draft_preview quotes it verbatim as
        # the observation. It counts as a fact for the status below,
        # so a proven excerpt alone already yields verified_with_detail.
        # The facts list keeps its existing cap of two items.
        observatie, observatie_url = _extract_observatie(
            safe_pages, plaats, record["branch"], result["_observatie_diag"])
        if observatie:
            facts = ([{"term": observatie, "source_url": observatie_url,
                       "kind": "observatie"}] + facts)[:2]
        result["email_source_url"] = str(official.get("source_url", ""))
        result["facts_json"] = json.dumps(facts, ensure_ascii=False,
                                           separators=(",", ":"))
        result["feature_mentions_json"] = json.dumps(features[:6],
                                                      ensure_ascii=False,
                                                      separators=(",", ":"))
        result["plaats"] = plaats
        result["plaats_bron"] = plaats_bron
        result["status"] = "verified_with_detail" if facts else "verified_activity_only"
        result["reason"] = "official_email_and_local_activity_confirmed"
        email_domain = record["email"].rsplit("@", 1)[-1].lower()
        host = site.hostname.removeprefix("www.").casefold()
        if email_domain != host:
            # The selected address may have a different domain (e.g. a
            # branded secondary domain). Do not reject a *direct, exact*
            # publication by the verified official site itself. The trusted
            # verifier must have associated the address with an actual page
            # captured in THIS bounded same-site pass; never infer it from
            # mere similarity, another site, or a business-directory hint.
            published_source = str(official.get("source_url", ""))
            exact_email = record["email"].casefold()
            exact_pattern = re.compile(
                r"(?<![a-z0-9._%+-])" + re.escape(exact_email) +
                r"(?![a-z0-9.-])", re.I
            )
            independently_published = any(
                page_url == published_source and
                exact_pattern.search(page_text) is not None
                for page_url, page_text in safe_pages
            )
            if not independently_published:
                result["status"] = "needs_manual_check"
                result["reason"] = "cross_domain_email_needs_independent_association"
        return result
    except (ValueError, TypeError, KeyError, re.error):
        result["reason"] = "source_text_processing_failed"
        return result


def inspect(record, *, allow_branch_discovery=False):
    """One bounded official-site verification pass, optionally classifying an unknown branch."""
    started = time.monotonic()
    result = _initial_result(record)
    try:
        reverse = {}
        for category, (_, branch) in CATEGORIES.items():
            reverse.setdefault(branch, category)
        category = reverse.get(record.get("branch"))
        if not category and not allow_branch_discovery:
            result["reason"] = "unsupported_branch"
        else:
            hint = {"name_hint": record["company"],
                    "website_hint": record["website"],
                    "category_hint": category or "", "country_hint": "NL"}
            reasons = []
            with requests.Session() as session:
                official = verify_official_site(
                    hint, session=session, expected_email=record["email"],
                    collect_evidence=True, diagnostic=reasons.append,
                    allow_branch_discovery=allow_branch_discovery)
            if official and official.get("branche_meervoud"):
                record = dict(record, branch=official["branche_meervoud"])
            result = inspect_verified(record, official,
                     official.get("_captured_pages", []) if official else [])
            if (official is None and reasons and
                    result["reason"] == "official_company_or_email_not_confirmed"):
                result["reason"] = "official_" + reasons[-1]
    except Exception:
        result = _initial_result(record)
        result["reason"] = "bounded_official_site_request_failed"
    result["_check_duration_ms"] = round(
        (time.monotonic() - started) * 1000)
    return result

def _cache_id(conn):
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    resp = conn.get(base + "?fields=sheets(properties(sheetId,title))", timeout=30)
    if resp.status_code != 200:
        raise RuntimeError("evidence_metadata_unavailable")
    for sheet in resp.json().get("sheets", []):
        prop = sheet.get("properties", {})
        if prop.get("title") == TAB:
            return prop["sheetId"], False
    resp = conn.post(base + ":batchUpdate", timeout=30, json={"requests": [{
        "addSheet": {"properties": {"title": TAB,
            "gridProperties": {"rowCount": 2200, "columnCount": len(COLUMNS),
                               "frozenRowCount": 1}}}}]})
    if resp.status_code != 200:
        raise RuntimeError("evidence_private_tab_create_failed")
    return resp.json()["replies"][0]["addSheet"]["properties"]["sheetId"], True


def _padded(line):
    """Pad a Sheets row to COLUMNS width; reject anything wider.

    The values API trims trailing empty cells, and rows written before
    plaats existed are two cells shorter. Padding restores the shape
    without inventing content: every padded cell is empty.
    """
    if len(line) > len(COLUMNS):
        raise RuntimeError("evidence_cache_row_shape_invalid")
    return list(line) + [""] * (len(COLUMNS) - len(line))


def _cache(conn):
    raw = _read(conn, TAB + "!A1:P2200")
    # A run interrupted just after addSheet may leave a genuinely empty tab.
    # Retrying is safe: recheck every source before the first actual write.
    if not raw:
        return {}
    if raw[0] not in (list(COLUMNS), list(LEGACY_COLUMNS)):
        raise RuntimeError("evidence_cache_header_invalid")
    result = {}
    for line in raw[1:]:
        item = dict(zip(COLUMNS, _padded(line)))
        if item["record_key"] in result:
            raise RuntimeError("evidence_duplicate_cache_key")
        result[item["record_key"]] = item
    return result


def _cache_header_legacy(conn):
    """True only when the live cache header is exactly the legacy shape.

    Reads just the header row. An empty/missing header returns False (a
    freshly created tab is handled by the created path in run()); any
    other unexpected header also returns False here, so _cache's own
    validation keeps raising exactly as before.
    """
    raw = _read(conn, TAB + "!A1:P1")
    if not raw:
        return False
    return raw[0] == list(LEGACY_COLUMNS)


def _cache_rows_after_retention(existing, new):
    """Bound cache growth without ever evicting the active batch or 450 history.

    WebsiteEvidence is a reusable snapshot cache, not canonical LeadHistory.
    Rows older than seven days from a previous Approved snapshot may expire.
    Checked-but-unverified LeadHistory markers are the next most disposable
    rows: they only record that a lead was already checked, so under cap
    pressure they expire oldest-first before the write may fail. Verified
    evidence and every other source's rows are never evicted here.
    """
    merged = dict(existing)
    merged.update({r["record_key"]: r for r in new})
    active = {r["record_key"] for r in new}
    now = datetime.now(timezone.utc)
    for key, row in list(merged.items()):
        if key in active or row.get("source_tab") != "Approved":
            continue
        try:
            checked = datetime.fromisoformat(
                str(row["checked_at"]).replace("Z", "+00:00"))
            outdated = (checked.tzinfo is None or
                        (now - checked).total_seconds() > 7 * 86400)
        except (KeyError, ValueError, TypeError):
            outdated = True
        if outdated:
            del merged[key]
    if len(merged) > MAX_RECORDS:
        markers = sorted(
            (item for item in merged.items()
             if item[0] not in active
             and item[1].get("source_tab") == "LeadHistory"
             and not str(item[1].get("status") or "").startswith("verified_")),
            key=lambda item: str(item[1].get("checked_at") or ""))
        for key, _row in markers:
            if len(merged) <= MAX_RECORDS:
                break
            del merged[key]
    if len(merged) > MAX_RECORDS:
        raise RuntimeError("evidence_private_cache_full")
    return merged


def _tab_column_count(conn, sheet_id):
    """Live column count of the evidence tab grid; fail closed if unproven.

    The live tab was created with the legacy 14-column grid, while the
    code now writes len(COLUMNS) columns. The Sheets API rejects an
    updateCells range wider than the grid, so the width must be proven
    from the spreadsheet metadata before every write. A missing or
    malformed answer is never guessed: the write simply does not happen.
    """
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    resp = conn.get(
        base + "?fields=sheets(properties(sheetId,gridProperties(columnCount)))",
        timeout=30)
    if resp.status_code != 200:
        raise RuntimeError("evidence_private_write_failed")
    try:
        for sheet in resp.json().get("sheets", []):
            prop = sheet.get("properties", {})
            if prop.get("sheetId") == sheet_id:
                count = prop.get("gridProperties", {}).get("columnCount")
                if type(count) is int:
                    return count
                break
    except (AttributeError, TypeError, ValueError):
        pass
    raise RuntimeError("evidence_private_write_failed")


def _ensure_grid_width(conn, sheet_id):
    """Widen the evidence tab grid once to the current COLUMNS width.

    lead_campaign_counter.require_capacity demands the live grid is
    exactly len(COLUMNS) wide, so the grid itself must actually grow;
    this is the single place that grows it. A grid that is already wide
    enough (including a freshly created tab, which _cache_id creates at
    full width) needs no expansion call.
    """
    missing = len(COLUMNS) - _tab_column_count(conn, sheet_id)
    if missing <= 0:
        return
    url = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    resp = conn.post(url + ":batchUpdate", timeout=30, json={"requests": [{
        "appendDimension": {"sheetId": sheet_id, "dimension": "COLUMNS",
                            "length": missing}}]})
    if resp.status_code != 200:
        raise RuntimeError("evidence_private_write_failed")


def _persist(conn, sheet_id, existing, new):
    merged = _cache_rows_after_retention(existing, new)
    expected = [list(COLUMNS)] + [[str(row.get(k, "")) for k in COLUMNS]
                                   for row in merged.values()]
    # Old trailing rows must be cleared when expired evidence is pruned.
    total = max(len(expected), len(existing) + 1)
    padded = expected + [[""] * len(COLUMNS) for _ in range(total-len(expected))]
    cell_rows = [{"values": [
        {"userEnteredValue": {"stringValue": c}} if c else {} for c in row
    ]} for row in padded]
    _ensure_grid_width(conn, sheet_id)
    url = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    resp = conn.post(url + ":batchUpdate", timeout=45, json={"requests": [{
        "updateCells": {"range": {"sheetId": sheet_id, "startRowIndex": 0,
                         "endRowIndex": total, "startColumnIndex": 0,
                         "endColumnIndex": len(COLUMNS)},
                        "rows": cell_rows, "fields": "userEnteredValue"}}]})
    if resp.status_code != 200:
        raise RuntimeError("evidence_private_write_failed")
    actual = _read(conn, TAB + "!A1:P" + str(total))
    if [_padded(row) for row in actual] != expected:
        raise RuntimeError("evidence_private_readback_mismatch")


def _has_observatie(row):
    """True when a stored row's facts_json carries an observatie fact.

    Parses minimally and safely: any malformed or unexpected shape
    simply counts as no observatie.
    """
    try:
        items = json.loads(row.get("facts_json") or "[]")
    except (TypeError, ValueError):
        return False
    return isinstance(items, list) and any(
        isinstance(item, dict) and item.get("kind") == "observatie"
        and str(item.get("term") or "").strip()
        and str(item.get("source_url") or "").strip()
        for item in items)


def _checked_marker(result, branch):
    """Build the proof-free row stored for a check that did not verify.

    The marker carries only the lead's identity, the moment of the check
    and the check's own status/reason. Every fact field stays empty and
    the branch is the candidate's original branch, so no reader can
    mistake the row for evidence of existence, place or service: the
    completeness rules on both sides only count verified_ rows with a
    proven place. The row exists so the selection can treat the lead as
    already checked and slide the window past it.
    """
    marker = dict(result)
    marker.update({
        "branch": branch,
        "email_source_url": "",
        "facts_json": "[]",
        "feature_mentions_json": "[]",
        "plaats": "",
        "plaats_bron": "",
    })
    marker.pop("_observatie_diag", None)
    marker.pop("_check_duration_ms", None)
    return marker


def history_write_rows(checked, original_branch):
    """All rows a LeadHistory-needs-manual run persists, in check order.

    Verified results are stored unchanged as evidence. Every other
    checked lead is stored as a checked marker (see _checked_marker):
    without a stored row the lead would stay "never checked" forever and
    keep blocking the front of the selection window, exactly what the
    sliding window in select_history_needs_manual cannot fix on its own.
    """
    rows = []
    for row in checked:
        if str(row.get("status") or "").startswith("verified_"):
            rows.append(row)
        else:
            rows.append(_checked_marker(
                row, original_branch.get(row["record_key"], "")))
    return rows


def _close_unreachable_history(conn, checked):
    """Close only no-pages second-pass results; preserve all history columns."""
    from approved_handoff import HISTORY_TAB_ID
    from registry_readonly import LEAD_HISTORY_HEADERS
    unreachable = [row for row in checked
                   if row.get("reason") == "second_pass_no_pages"]
    if not unreachable:
        return 0
    original = _read(conn, "LeadHistory!A1:H10000")
    if not original or original[0] != list(LEAD_HISTORY_HEADERS):
        raise RuntimeError("lead_history_headers_invalid")
    requests = []
    for row in unreachable:
        index = int(row["source_row"]) - 1
        if index < 1 or index >= len(original):
            raise RuntimeError("lead_history_close_row_missing")
        values = original[index]
        padded = list(values) + [""] * (len(LEAD_HISTORY_HEADERS) - len(values))
        if (padded[5] != "verified_lead" or
                _history_key(dict(zip(LEAD_HISTORY_HEADERS, padded))) !=
                _history_key(row)):
            raise RuntimeError("lead_history_close_identity_changed")
        requests.append({"updateCells": {
            "range": {"sheetId": HISTORY_TAB_ID, "startRowIndex": index,
                      "endRowIndex": index + 1, "startColumnIndex": 5,
                      "endColumnIndex": 6},
            "rows": [{"values": [{"userEnteredValue": {
                "stringValue": "closed_unreachable"}}]}],
            "fields": "userEnteredValue"}})
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    response = conn.post(base + ":batchUpdate",
                         json={"requests": requests}, timeout=45)
    if response.status_code != 200:
        raise RuntimeError("lead_history_close_write_failed")
    actual = _read(conn, "LeadHistory!A1:H10000")
    expected = [list(values) for values in original]
    for row in unreachable:
        index = int(row["source_row"]) - 1
        expected[index] = list(expected[index]) + [""] * (
            len(LEAD_HISTORY_HEADERS) - len(expected[index]))
        expected[index][5] = "closed_unreachable"
    normalize = lambda rows: [
        list(values) + [""] * (len(LEAD_HISTORY_HEADERS) - len(values))
        for values in rows]
    if normalize(actual) != normalize(expected):
        raise RuntimeError("lead_history_close_readback_failed")
    return len(unreachable)


def run(source, batch=1, *, conn=None, worker=inspect, force=False):
    start = time.monotonic()
    conn = conn if conn is not None else authorized_writer()
    candidates, input_sha = _input(conn, source, batch)
    history_mode = source in (HISTORY_NEEDS_MANUAL_SOURCE, SECOND_PASS_SOURCE)
    second_mode = source == SECOND_PASS_SOURCE
    tab_id, created = _cache_id(conn)
    existing = {} if created else _cache(conn)
    legacy_migration = not created and _cache_header_legacy(conn)
    reused = [
        existing[row["record_key"]] for row in candidates
        if not history_mode and not force and not legacy_migration
        and row["record_key"] in existing
        and existing[row["record_key"]]["source_sha256"] == row["source_sha256"]
        and existing[row["record_key"]]["status"].startswith("verified_")
        and _fresh(existing[row["record_key"]]["checked_at"])
    ]
    reused_ids = {row["record_key"] for row in reused}
    pending = [row for row in candidates if row["record_key"] not in reused_ids]

    if second_mode and worker is inspect:
        run_worker = inspect_second_pass
    elif history_mode and worker is inspect:
        def run_worker(row):
            return inspect(row, allow_branch_discovery=not bool(row.get("branch")))
    else:
        run_worker = worker
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        checked = list(pool.map(run_worker, pending))
    if _input(conn, source, batch)[1] != input_sha:
        raise RuntimeError("evidence_source_changed_during_scan")

    # The history cohort writes the evidence the official-site verifier
    # actually confirmed, plus one proof-free checked marker per lead it
    # could not confirm (see history_write_rows). Failed / absent facts
    # themselves never become evidence; the marker only records that the
    # check happened, so the selection window can slide past the lead.
    original_branch = {row["record_key"]: row.get("branch", "")
                       for row in candidates}
    verified_rows = [row for row in checked
                     if str(row.get("status") or "").startswith("verified_")]
    persist_rows = (history_write_rows(checked, original_branch)
                    if history_mode else checked)
    if second_mode:
        for row in persist_rows:
            if not str(row.get("status", "")).startswith("verified_"):
                row["reason"] = "second_pass_checked"
    if persist_rows:
        _persist(conn, tab_id, existing, persist_rows)
    closed_unreachable = (_close_unreachable_history(conn, checked)
                          if second_mode else 0)

    durations = sorted(
        x["_check_duration_ms"] for x in checked
        if isinstance(x.get("_check_duration_ms"), int)
        and 0 <= x["_check_duration_ms"] <= 3600000)
    n = len(durations)
    diag_keys = ("kandidaten_gezien", "te_kort", "te_lang",
                 "contactgegeven", "geen_term")
    observatie_diag = {key: sum(
        row.get("_observatie_diag", {}).get(key, 0) for row in checked)
        for key in diag_keys}
    result = {
        "requested": len(candidates), "website_checks": len(checked),
        "reused_recent": len(reused),
        "plaats_found": sum(
            1 for row in list(checked) + list(reused)
            if isinstance(row.get("plaats"), str) and row["plaats"]),
        "observatie_diag": observatie_diag,
        "observatie_found": sum(
            1 for row in list(checked) + list(reused)
            if _has_observatie(row)),
        "verified": sum(x["status"].startswith("verified_") for x in checked) + len(reused),
        "needs_manual_check": sum(not x["status"].startswith("verified_") for x in checked),
        "duration_p50_ms": durations[(n - 1) // 2] if n else None,
        "duration_p95_ms": durations[max(0, (n * 95 + 99) // 100 - 1)] if n else None,
        "seconds": round(time.monotonic() - start, 2),
        "mailbox_writes": 0, "emails_sent": 0,
    }
    if history_mode:
        result.update({
            "evidence_written": len(verified_rows),
            "markers_written": len(persist_rows) - len(verified_rows),
            "not_written_unproven": len(checked) - len(persist_rows),
            "branch_discovered": sum(
                1 for row in verified_rows
                if row.get("branch") and not original_branch.get(row["record_key"])),
        })
    if second_mode:
        result.update({"closed_unreachable": closed_unreachable,
            "second_pass_complete": sum(
            str(x.get("status", "")).startswith("verified_") and bool(x.get("plaats"))
            for x in checked),
            "second_pass_partial": sum(bool(x.get("_partial")) for x in checked),
            "second_pass_stuck": sum(not str(x.get("status", "")).startswith("verified_")
                and not x.get("_partial") for x in checked),
            "unmapped_branches": sorted(set().union(
                *(set(x.get("_unmapped", [])) for x in checked))),
            "branch_proofs": [
                {"company": x.get("company"), "branch": x.get("branch"),
                 "branch_proof": x["_branch_proof"]}
                for x in checked if x.get("_branch_proof")]})
    return result

def _prepare_preverified_records(records, approved):
    """Derive official-site facts from the SAME trusted verification pass."""
    if (not isinstance(approved, list) or len(records) != len(approved)
            or not approved or len(approved) > BATCH_SIZE):
        raise RuntimeError("preverified_approved_invalid")
    output = []
    for record, actual in zip(records, approved):
        if (not isinstance(actual, dict) or
                not isinstance(actual.get("_captured_pages"), list) or
                not actual["_captured_pages"]):
            raise RuntimeError("preverified_official_pages_missing")
        if (record["company"] != actual.get("company") or
                record["website"] != actual.get("website") or
                record["email"] != actual.get("email") or
                record["branch"] != actual.get("branche_meervoud") or
                record["source_sha256"] != _digest([
                    record["company"], record["website"],
                    record["email"], record["branch"]])):
            raise RuntimeError("preverified_approved_snapshot_mismatch")
        output.append(inspect_verified(record, actual, actual["_captured_pages"]))
    return output


def prepare_new_approved_evidence(approved, expected_rows):
    """Build facts before saving an Approved snapshot; no network or writes."""
    if (not isinstance(expected_rows, list) or not expected_rows or
            expected_rows[0] != list(APPROVED_COLUMNS) or
            len(expected_rows) != len(approved) + 1):
        raise RuntimeError("preverified_expected_approved_invalid")
    records = []
    for number, line in enumerate(expected_rows[1:], start=2):
        if (len(line) != len(APPROVED_COLUMNS) or
                line[8] != "verified_website_and_email"):
            raise RuntimeError("preverified_expected_approved_invalid")
        _, company, website, email, _, _, branch, _, _ = line
        records.append({
            "record_key": "Approved:" + _digest([company, website, email])[:24],
            "source_tab": "Approved", "source_row": str(number),
            "source_sha256": _digest([company, website, email, branch]),
            "company": company, "website": website, "email": email,
            "branch": branch,
        })
    return _prepare_preverified_records(records, approved)


def plan_atomic_evidence_write(conn, results):
    """Prepare one updateCells for the Approved+History+Evidence transaction.

    A missing evidence tab is created EMPTY before any lead/history commit.
    A Sheets batchUpdate combining this request and the other two is atomic.
    """
    if (not isinstance(results, list) or not results or
            len(results) > BATCH_SIZE or
            len({r.get("record_key") for r in results}) != len(results) or
            any(r.get("source_tab") != "Approved" for r in results)):
        raise RuntimeError("evidence_atomic_input_invalid")
    tab_id, created = _cache_id(conn)
    existing = {} if created else _cache(conn)
    merged = _cache_rows_after_retention(existing, results)
    expected = [list(COLUMNS)] + [
        [str(r.get(k, "")) for k in COLUMNS] for r in merged.values()]
    length = max(len(expected), len(existing) + 1)
    padded = expected + [[""] * len(COLUMNS) for _ in range(length-len(expected))]
    rows = [{"values": [
        {"userEnteredValue": {"stringValue": item}} if item else {}
        for item in row]} for row in padded]
    request = {"updateCells": {
        "range": {"sheetId": tab_id, "startRowIndex": 0,
                  "endRowIndex": length, "startColumnIndex": 0,
                  "endColumnIndex": len(COLUMNS)},
        "rows": rows, "fields": "userEnteredValue"}}
    return request, expected, existing


def store_preverified_approved(approved, *, conn=None):
    """Persist facts from the *same* first verification, with zero website GETs.

    Called only after store_approved has atomically saved the new Approved
    snapshot and historical suppressions. Verifies that the snapshot is still
    exactly the same before persisting the derived evidence. Never touches
    Review450, DraftQueue, IMAP or public GitHub data.
    """
    if not isinstance(approved, list) or len(approved) > BATCH_SIZE:
        raise ValueError("preverified_approved_invalid")
    if not approved:
        return {"source_rows": 0, "captured_without_refetch": 0,
                "verified_with_detail": 0, "needs_manual_check": 0}
    conn = conn if conn is not None else authorized_writer()
    records, checksum = _input(conn, "Approved", 1)
    if len(records) != len(approved):
        raise RuntimeError("preverified_approved_snapshot_count_changed")
    results = _prepare_preverified_records(records, approved)
    if _input(conn, "Approved", 1)[1] != checksum:
        raise RuntimeError("preverified_approved_changed_during_review")
    tab_id, created = _cache_id(conn)
    existing = {} if created else _cache(conn)
    _persist(conn, tab_id, existing, results)
    return {"source_rows": len(results),
            "captured_without_refetch": len(results),
            "verified_with_detail": sum(r["status"] == "verified_with_detail" for r in results),
            "needs_manual_check": sum(r["status"] == "needs_manual_check" for r in results)}


def main():
    parser = argparse.ArgumentParser(description="Private parallel official-site evidence, no mail")
    parser.add_argument("--source", choices=tuple(SOURCES) + (HISTORY_NEEDS_MANUAL_SOURCE, SECOND_PASS_SOURCE), required=True)
    parser.add_argument("--batch", type=int, default=1)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.source, args.batch, force=args.force)
    except RefreshError:
        # Provider errors may reveal credential metadata; never print them.
        print(json.dumps({"status": "blocked",
                          "reason": "google_service_account_auth_failed"},
                         sort_keys=True))
        raise SystemExit(2) from None
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
