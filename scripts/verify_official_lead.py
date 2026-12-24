"""Verify only the official homepage and one same-site contact/about page.

Conservative, bounded review of PUBLIC business contact information. No profiles,
directory enrichment, guessed emails, JS execution, or website audit.
"""
from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit, unquote
from urllib.robotparser import RobotFileParser
import re
import unicodedata

import requests
from url_safety import is_public_http_url
from public_http_transport import public_get

AGENT = "WebactueelLeadscanner/1.0 (+https://andrewbaeten.nl)"
# Limit HTML to 1 MB to accommodate legitimate larger first-party pages.
# Keep a strict streaming cap; never download unbounded responses.
MAX_BYTES = 1_000_000
TIMEOUT = (4, 7)

# Each category corresponds to exactly one canonical Leads Skill leaf.
# Unknown, adjacent, or multi-category activities are NOT auto-approved.
CATEGORIES = {
    "painter": (1, "schilders"), "painting contractor": (1, "schilders"),
    "landscaper": (1, "hoveniers"), "gardener": (1, "hoveniers"),
    "plumber": (1, "loodgieters"), "electrician": (1, "elektriciens"),
    "carpenter": (1, "timmerbedrijven"), "roofing contractor": (1, "dakdekkers"),
    "plasterer": (1, "stukadoors"), "tile contractor": (1, "tegelzetters"),
    "general contractor": (1, "aannemers"), "window cleaning service": (1, "glazenwassers"),
    "cleaning service": (1, "schoonmaakbedrijven"), "tree service": (1, "boomverzorgers"),
    "hair salon": (2, "kappers"), "hairdresser": (2, "kappers"),
    "barber shop": (2, "kappers"), "beauty salon": (2, "schoonheidssalons"),
    "nail salon": (2, "schoonheidssalons"), "driving school": (2, "rijscholen"),
    "gym": (2, "sportscholen"), "fitness center": (2, "sportscholen"),
    "florist": (3, "bloemisten"), "flower shop": (3, "bloemisten"),
    "restaurant": (3, "restaurants"), "cafe": (3, "horecazaken"),
    "bakery": (3, "bakkerijen"), "butcher": (3, "slagerijen"),
    "hotel": (3, "logiesbedrijven"), "bicycle store": (3, "fietsenwinkels"),
    "auto repair": (4, "garages"), "car repair": (4, "garages"),
    "vehicle repair": (4, "garages"), "towing service": (4, "pechhulpbedrijven"),
    "veterinarian": (5, "dierenartsen"), "veterinary clinic": (5, "dierenartsen"),
    "physical therapy": (5, "fysiotherapiepraktijken"),
    "physiotherapist": (5, "fysiotherapiepraktijken"),
    "pet sitter": (5, "dierenoppassers"), "funeral home": (5, "uitvaartbedrijven"),
    "bicycle repair": (6, "reparatiebedrijven"), "appliance repair service": (6, "reparatiebedrijven"),
    "electronics repair shop": (6, "reparatiebedrijven"),
    "laundromat": (6, "wasserijen"), "dry cleaner": (6, "wasserijen"),
}
GENERAL = ("info", "contact")
# Clear first-party closure statements; a mere timeout is not bankruptcy proof.
CLOSED_NOTICE = re.compile(
    r"\b(?:permanent gesloten|definitief gesloten|voorgoed gesloten|"
    r"ons bedrijf is gesloten|wij sluiten per \d|wij gaan definitief sluiten|"
    r"wij stoppen met onze activiteiten|bedrijf is failliet verklaard|"
    r"ons bedrijf is failliet)\b", re.I)

# Require proof of the actual service on the official site, not an Overture label alone.
BRANCH_PROOF = {
    "schilders": ("schilder",), "hoveniers": ("hovenier", "tuinaanleg", "tuinonderhoud"),
    "loodgieters": ("loodgieter",), "elektriciens": ("elektricien",),
    "timmerbedrijven": ("timmer",), "dakdekkers": ("dakdek",),
    "stukadoors": ("stukadoor",), "tegelzetters": ("tegelzet",),
    "aannemers": ("aannemer", "bouwbedrijf"), "glazenwassers": ("glazenwass",),
    "schoonmaakbedrijven": ("schoonmaak",), "boomverzorgers": ("boomverzorg",),
    "kappers": ("kapper", "kapsalon", "barber"), "schoonheidssalons": ("schoonheid", "beauty", "nagel", "pedicure"),
    "rijscholen": ("rijschool",), "sportscholen": ("sportschool", "fitness", "gym", "groepsles"),
    "bloemisten": ("bloemist", "bloemen"), "restaurants": ("restaurant",),
    "horecazaken": ("horeca", "cafe", "lunchroom"), "bakkerijen": ("bakker",),
    "slagerijen": ("slager",), "logiesbedrijven": ("hotel", "overnacht", "logies"),
    "fietsenwinkels": ("fietsenwinkel", "fietsverkoop", "tweewieler"),
    "garages": ("autogarage", "garage", "autoreparatie"),
    "pechhulpbedrijven": ("pechhulp", "sleepdienst"),
    "dierenartsen": ("dierenarts", "dierenkliniek", "veterinair"),
    "fysiotherapiepraktijken": ("fysiotherap",),
    "dierenoppassers": ("dierenoppas", "petsitter"),
    "uitvaartbedrijven": ("uitvaart",),
    "reparatiebedrijven": ("reparatie", "fietsherstel", "witgoed", "elektronica"),
    "wasserijen": ("wasserij", "stomerij"),
}
# One deterministic crosswalk; still requires company, activity, location and
# exact published general email on the official website before acceptance.
from target_scope import extend_verifier_taxonomy
CATEGORIES, BRANCH_PROOF = extend_verifier_taxonomy(CATEGORIES, BRANCH_PROOF)

MAIL_RE = re.compile(r"^[a-z0-9._%+\-]{1,64}@[a-z0-9.-]+\.[a-z]{2,63}$", re.I)
NAME_TERMS = {"bedrijf", "bedrijven", "bv", "b.v.", "vof", "van", "de", "het", "en", "the", "groep"}
# An industry word or city in a business hint is not distinctive identity proof.
GENERIC_NAME_WORDS = {
    "schildersbedrijf", "schilderwerken", "schilder", "hoveniersbedrijf", "hovenier",
    "tuinaanleg", "bouwbedrijf", "aannemer", "dakdekker", "loodgieter",
    "installatiebedrijf", "schoonmaakbedrijf", "schoonmaak", "glazenwasser",
    "kapsalon", "kapper", "barber", "beautysalon", "schoonheidssalon",
    "restaurant", "horeca", "bloemist", "bakkerij", "slagerij", "garage",
    "autogarage", "autobedrijf", "fysiotherapie", "fysiotherapiepraktijk",
    "dierenarts", "dierenkliniek", "reparatiebedrijf", "reparatie", "wasserij",
    "stomerij", "rotterdam", "amsterdam", "nederland",
}


def norm(value):
    val = unicodedata.normalize("NFKD", str(value or ""))
    val = "".join(ch for ch in val if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", val.casefold()).strip()


def identity_words_match(name, content):
    """Conservative website identity, not a legal Handelsregister check."""
    words = [x for x in norm(name).split()
             if len(x) >= 3 and x not in NAME_TERMS
             and x not in GENERIC_NAME_WORDS and not x.endswith("bedrijf")]
    # A single shared token is insufficient for a multi-token brand.
    # Numeric distinctions are retained when the name has a standalone number.
    required = set(words) | {x for x in norm(name).split() if x.isdigit()}
    return bool(words) and required.issubset(set(norm(content).split()))


def official_postcode_matches_hint(row, pages):
    """Corroborate a supplied Dutch postcode against captured first-party text.
    
    Missing hint remains unknown, not proof of exact address or occupancy.
    """
    hint = re.sub(r"\s+", "", str(row.get("postcode_hint") or "")).upper()
    if not re.fullmatch(r"[1-9]\d{3}[A-Z]{2}", hint):
        return True
    official = {re.sub(r"\s+", "", match).upper()
                for _, text in pages
                for match in re.findall(r"\b[1-9]\d{3}\s?[A-Z]{2}\b",
                                        str(text), re.I)}
    return hint in official


def category(row):
    value = norm(row.get("category_hint"))
    return CATEGORIES.get(value)


# HTML-only evidence, not a browser rendering. Explicitly hidden or inert
# content never supplies text, identity, links or addresses.
PUBLIC_MAIL = re.compile(
    r"(?<![a-z0-9._%+-])[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,63}(?![a-z0-9_+-]|\.[a-z0-9])",
    re.I)
ACCESS_CHALLENGE = re.compile(
    r"\b(?:verify you are human|checking your browser|just a moment|access denied)\b")


def identity_text_without_contacts(text):
    # Single pass over whitespace-separated tokens; never quadratic regex
    # backtracking across a long unbroken token without an email address.
    clean = []
    for token in text.split():
        lowered = token.casefold()
        if "@" not in token and "http://" not in lowered and "https://" not in lowered and "www." not in lowered:
            clean.append(token)
    return " ".join(clean)


class PublicHTML(HTMLParser):
    VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img",
                           "input", "link", "meta", "param", "source", "track", "wbr"})
    NON_PROOF_TAGS = frozenset({"script", "style", "template", "noscript", "textarea", "select"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.texts = []
        self.links = []
        self.mailto = []
        self.named_links = []
        self._active_mail = None
        self._active_text = []
        self._hidden = []
        self._ignore = 0

    @classmethod
    def _hidden_element(cls, tag, attrs):
        css = re.sub(r"\s+", "", attrs.get("style") or "").casefold()
        return (tag in cls.NON_PROOF_TAGS or "hidden" in attrs or "inert" in attrs
                or (attrs.get("aria-hidden") or "").strip().casefold() == "true"
                or bool(re.search(r"(?:^|;)(?:display:none|visibility:hidden|visibility:collapse)(?:!important)?(?:;|$)", css)))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self._ignore or self._hidden_element(tag, attrs):
            if tag not in self.VOID_TAGS:
                self._hidden.append(tag)
                self._ignore = len(self._hidden)
            return
        if tag == "a":
            href = (attrs.get("href") or "").strip()
            if href[:7].casefold() == "mailto:":
                address = unquote(href[7:].split("?")[0]).strip().casefold()
                if MAIL_RE.fullmatch(address):
                    self.mailto.append(address)
                    self._active_mail = address
                    self._active_text = []
            elif href:
                self.links.append(href)

    def handle_endtag(self, tag):
        if self._ignore:
            if tag in self._hidden:
                # Close only a matching hidden subtree. Malformed markup may
                # conservatively hide extra text, never release hidden children.
                index = len(self._hidden) - 1 - self._hidden[::-1].index(tag)
                del self._hidden[index:]
                self._ignore = len(self._hidden)
            return
        if tag == "a" and self._active_mail:
            self.named_links.append((self._active_mail, " ".join(self._active_text).strip()))
            self._active_mail = None
            self._active_text = []

    def handle_data(self, data):
        if not self._ignore:
            self.texts.append(data)
            if self._active_mail:
                self._active_text.append(data)


def published_addresses(page):
    return ({address.casefold() for address in page.mailto if MAIL_RE.fullmatch(address)}
            | {m.group(0).casefold() for m in PUBLIC_MAIL.finditer(" ".join(page.texts))})


def _same_site_shape(url, host):
    """Cheap syntactic check for candidate links; NO network or DNS lookup."""
    try:
        target = urlsplit(url)
        return (target.scheme in {"http", "https"}
                and target.username is None and target.password is None
                and (target.hostname or "").removeprefix("www.") ==
                    (host or "").removeprefix("www.")
                and target.port in (None, 80, 443))
    except (ValueError, TypeError):
        return False


def _safe_same_site(url, host):
    # DNS/public-IP safety check remains mandatory before every HTTP request.
    return _same_site_shape(url, host) and is_public_http_url(url)


def _get(url, host, session, *, diagnostic=None, policy=True, robots_base=None):
    """One bounded official HTML retrieval with private-only failure categories.

    Preserve DNS/SSRF, same-site redirects, response size, and exact MIME
    rules. The optional callback receives only fixed error codes, NEVER URLs,
    site content, exception messages, headers, or contact identities.
    """
    def reject(code):
        if diagnostic is not None:
            diagnostic(code)
        return None

    # Redirects are manual: never follow links to another domain or private hosts.
    for _ in range(3):
        if not _safe_same_site(url, host):
            return reject("url_not_public")
        if robots_base is not None and not robots_allows(policy, robots_base, url):
            return reject("robots_disallowed_redirect")
        try:
            response = public_get(session, url, timeout=TIMEOUT, headers={"User-Agent": AGENT},
                                   allow_redirects=False, stream=True)
            try:
                if response.status_code in {301, 302, 303, 307, 308}:
                    try:
                        target = urljoin(url, response.headers.get("Location", ""))
                    except (ValueError, TypeError):
                        return reject("redirect_rejected")
                    if not _safe_same_site(target, host):
                        return reject("redirect_rejected")
                    url = target
                    continue
                if response.status_code != 200:
                    if response.status_code in {401, 403}:
                        return reject("http_access_denied")
                    if response.status_code == 429:
                        return reject("http_rate_limited")
                    if response.status_code in {500, 502, 503, 504}:
                        return reject("http_server_error")
                    if response.status_code == 404:
                        return reject("http_not_found")
                    return reject("http_unavailable")
                if "text/html" not in response.headers.get("Content-Type", "").lower():
                    return reject("non_html")
                chunks, size = [], 0
                for chunk in response.iter_content(chunk_size=16384):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        return reject("size_limit")
                    chunks.append(chunk)
                return b"".join(chunks).decode("utf-8", errors="replace")
            finally:
                response.close()
        except requests.Timeout:
            return reject("request_timeout")
        except requests.RequestException:
            return reject("network_unavailable")
    return reject("redirect_limit")

# Fixed categories only. No URLs, server body, exception text or identity.
ROBOTS_FAILURES = frozenset({
    "url_not_public", "redirect_rejected", "redirect_limit", "http_access_denied",
    "http_rate_limited", "http_server_error", "http_unavailable", "size_limit",
    "malformed", "request_timeout", "network_unavailable",
})


def _origin(url):
    try:
        p = urlsplit(url)
        return (p.scheme.lower(), (p.hostname or "").lower(),
                p.port or (443 if p.scheme == "https" else 80))
    except (ValueError, TypeError):
        return None


def robots_allows(policy, original, target):
    """A fetched policy is scoped to its original/delegated HTTP origins."""
    origin = _origin(target)
    origins = getattr(policy, "verified_origins", None)
    if not isinstance(origins, frozenset):
        origins = frozenset({_origin(original)})
    return (origin is not None and origin in origins
            and (policy is True or (policy is not None and policy.can_fetch(AGENT, target))))


class ConservativeRobots(RobotFileParser):
    """Extra deny-only guard against ambiguous wildcard/group precedence.

    Never override a denial from RobotFileParser. Check the literal prefix of
    applicable Disallow rules too, conservatively blocking ambiguous patterns.
    This deliberately may deny more paths than an RFC longest-match parser.
    """
    def __init__(self, directives, origins):
        super().__init__()
        self.verified_origins = frozenset(origins)
        self.rules = []
        agents = []
        has_rule = False
        for key, value in directives:
            if key == "user-agent":
                if has_rule:
                    agents = []
                    has_rule = False
                agents.append(value.casefold())
            elif key in {"allow", "disallow"}:
                has_rule = True
                if key == "disallow" and value and agents:
                    self.rules.append((tuple(agents), value))

    def can_fetch(self, useragent, url):
        if not super().can_fetch(useragent, url):
            return False
        product = useragent.split("/", 1)[0].casefold()
        try:
            parsed = urlsplit(url)
            raw_path = (parsed.path or "/") + ("?" + parsed.query if parsed.query else "")
            path = unquote(raw_path)
        except (ValueError, TypeError):
            return False
        for agents, rule in self.rules:
            if any(agent == "*" or agent in product for agent in agents):
                # A prefix before the first wildcard/end-anchor is a
                # superset of matching requests; overblocking is intentional.
                prefix = re.split(r"[*$]", rule, maxsplit=1)[0]
                if raw_path.startswith(prefix) or path.startswith(unquote(prefix)):
                    return False
        return True


def _robots_policy(base_url, session, *, diagnostic=None):
    # Read once per site. Deny if unavailable, malformed or redirected unsafely.
    def reject(code):
        if diagnostic is not None:
            diagnostic(code)
        return None

    host = urlsplit(base_url).hostname
    url = urlsplit(base_url)
    robots_url = urlunsplit((url.scheme, url.netloc, "/robots.txt", "", ""))
    # Preserve the existing same-site HTTPS-only robots redirect rule.
    for _ in range(3):
        if not _safe_same_site(robots_url, host):
            return reject("url_not_public")
        try:
            response = public_get(session, robots_url, timeout=TIMEOUT, stream=True,
                                   headers={"User-Agent": AGENT},
                                   allow_redirects=False)
            try:
                if response.status_code in {301, 302, 303, 307, 308}:
                    try:
                        target = urljoin(robots_url, response.headers.get("Location", ""))
                        dest = urlsplit(target)
                    except (ValueError, TypeError):
                        return reject("redirect_rejected")
                    if (dest.scheme != "https" or dest.path != "/robots.txt"
                            or dest.query or dest.fragment
                            or not _safe_same_site(target, host)):
                        return reject("redirect_rejected")
                    robots_url = target
                    continue
                if response.status_code == 404:
                    if _origin(base_url) == _origin(robots_url):
                        return True
                    empty = ConservativeRobots([], {_origin(base_url), _origin(robots_url)})
                    empty.parse([])
                    return empty
                if response.status_code in {401, 403}:
                    return reject("http_access_denied")
                if response.status_code == 429:
                    return reject("http_rate_limited")
                if 500 <= response.status_code <= 599:
                    return reject("http_server_error")
                if response.status_code != 200:
                    return reject("http_unavailable")
                raw = bytearray()
                for chunk in response.iter_content(chunk_size=16384):
                    raw.extend(chunk)
                    if len(raw) > 100_000:
                        return reject("size_limit")
                try:
                    content = raw.decode("utf-8-sig", errors="strict")
                except UnicodeDecodeError:
                    return reject("malformed")
                # A 200 HTML challenge, NUL, or non-robots response must not
                # become an implicit allow-all policy. A valid empty or
                # comment-only robots document retains its old behavior.
                lines = [line.split("#", 1)[0].strip() for line in content.splitlines()]
                significant = [line for line in lines if line]
                if ("\x00" in content or any(line.startswith("<") for line in significant)
                        or (significant and not all(
                            re.match(r"^[A-Za-z][A-Za-z0-9_-]*\s*:", line)
                            for line in significant))):
                    return reject("malformed")
                directives = [(line.split(":",1)[0].strip().casefold(),
                               line.split(":",1)[1].strip()) for line in significant]
                # Do not treat arbitrary colon-delimited error messages or
                # ungrouped directives as a legitimate empty policy.
                agents = [value for key, value in directives if key == "user-agent"]
                if (any(not value for value in agents)
                        or (significant and not agents and
                            not all(key == "sitemap" and value
                                    for key, value in directives))):
                    return reject("malformed")
                parser = ConservativeRobots(directives, {_origin(base_url), _origin(robots_url)})
                try:
                    parser.parse(content.splitlines())
                except (ValueError, TypeError, UnicodeError):
                    return reject("malformed")
                return parser
            finally:
                response.close()
        except requests.Timeout:
            return reject("request_timeout")
        except requests.RequestException:
            return reject("network_unavailable")
    return reject("redirect_limit")


def _with_captured_pages(payload, pages, enabled):
    """Internal-only data: parsed official HTML used by the same successful check."""
    if enabled:
        payload["_captured_pages"] = pages
    return payload


# Only these explicitly known tracking keys may be dropped before NEW verification.
# Never rewrite historical source identities or guess a clean equivalent of a
# functional/unknown query. The cleaned target must itself pass every gate.
_TRACKING_KEYS = frozenset({"utm_source", "utm_medium", "utm_campaign",
                            "utm_term", "utm_content", "utm_id",
                            "gclid", "fbclid", "msclkid"})


def _new_verification_url(url):
    if not url:
        return url
    parsed = urlsplit(url)
    if not parsed.query or parsed.fragment or ";" in parsed.query:
        return url
    # Match exact raw ASCII keys; encoded, duplicate-empty, unusual or mixed
    # keys are not inferred to be tracking-only.
    parts = parsed.query.split("&")
    keys = [part.partition("=")[0] for part in parts]
    if (any("=" not in part for part in parts) or
            not all(key in _TRACKING_KEYS for key in keys)):
        return url
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def verify_official_site(row, *, session=requests, expected_email=None,
                         collect_evidence=False, diagnostic=None,
                         allow_branch_discovery=False):
    """Return a verified official company/address, or None with safe reason.

    diagnostic is an optional callback receiving ONLY a fixed reason code.
    Never pass website, email, page content, exception, or contact identity.
    """
    def reject(reason):
        if diagnostic is not None:
            diagnostic(reason)
        return None

    from new_leads import safe_hint
    from target_scope import is_blocked_place, is_foreign_country_hint
    name = str(row.get("name_hint") or "").strip()
    url = safe_hint(row.get("website_hint"))
    if expected_email is None:
        url = _new_verification_url(url)
    mapping = category(row)
    if is_foreign_country_hint(row.get("country_hint")):
        return reject("foreign_country_hint")
    if not name or not url or (not mapping and not allow_branch_discovery):
        return reject("input_not_verified")
    host = urlsplit(url).hostname
    if not _safe_same_site(url, host):
        return reject("site_url_not_public")
    policy = _robots_policy(url, session)
    if policy is None:
        return reject("robots_unavailable")
    if policy is not True and not policy.can_fetch(AGENT, url):
        return reject("robots_disallowed")
    homepage_causes = []
    html = _get(url, host, session, diagnostic=homepage_causes.append,
                policy=policy, robots_base=url)
    if html is None:
        # The extra subtype is a fixed token from _get(), not provider text.
        return reject("homepage_" + (homepage_causes[-1]
                                     if homepage_causes else "unavailable"))
    page = PublicHTML()
    page.feed(html)
    evidence_pages = [(url, " ".join(page.texts))] if collect_evidence else []
    content = norm(" ".join(page.texts))
    if mapping is None and allow_branch_discovery:
        # Discover a branch only when exactly one registered branch proof
        # family appears on the official homepage. Ambiguous or absent
        # evidence remains unclassified; company-name guessing is forbidden.
        matched_branches = {
            branch for branch, terms in BRANCH_PROOF.items()
            if any(re.search(r"\\b" + re.escape(norm(term)) + r"[a-z]*\\b",
                             content) for term in terms)
        }
        mappings = {tuple(value) for value in CATEGORIES.values()
                    if value[1] in matched_branches}
        if len(matched_branches) != 1 or len(mappings) != 1:
            return reject("homepage_branch_ambiguous_or_unconfirmed")
        mapping = next(iter(mappings))
    if CLOSED_NOTICE.search(content):
        return reject("official_closure_notice")
    if ACCESS_CHALLENGE.search(content):
        return reject("access_challenge")
    # Do not accept one shared word when the hinted brand has several.
    if not identity_words_match(name, identity_text_without_contacts(" ".join(page.texts))):
        return reject("homepage_identity_unverified")
    if is_blocked_place(norm(name), norm(row.get("category_hint")),
                        allow_online=mapping[1] in ("webshops", "online diensten")):
        return reject("place_blocked")
    if not any(word in content for word in BRANCH_PROOF[mapping[1]]):
        return reject("homepage_activity_unverified")
    # Online source categories are hints. Require a visible buying or remote
    # fulfilment action on the official page, never merely a website or a label.
    if mapping[1] in ("webshops", "online diensten"):
        action = (
            r"\b(?:in (?:je |uw |de )?winkelwagen|(?:toevoegen|voeg toe) aan (?:je |uw |de )?winkelwagen|add to cart)\b"
            if mapping[1] == "webshops" else
            r"\b(?:boek (?:je |uw |een )?(?:online consult|videoconsult|online sessie)|"
            r"(?:online consult|videoconsult|online sessie) (?:boeken|inplannen)|book (?:a )?video consultation)\b"
        )
        if not re.search(action, content):
            return reject("homepage_activity_unverified")
    candidates = sorted(published_addresses(page))
    source_by_email = {email: url for email in candidates}
    # Reverification-only fast path: the exact previously selected email is
    # already visibly published on this official homepage. Reuse the captured
    # homepage instead of needlessly loading the same site's contact page.
    # New discovery calls keep the original named-owner-first search unchanged.
    expected = str(expected_email or "").strip().casefold()
    if expected and not MAIL_RE.fullmatch(expected):
        return reject("selected_address_invalid")
    # Evidence collection may need the official contact page for Dutch
    # locality even if the exact email is already on the homepage.
    # A fully sufficient homepage still takes the two-request fast path.
    has_locality = bool(re.search(r"\b[1-9]\d{3}\s?[A-Z]{2}\b",
                                  " ".join(page.texts)))
    if expected and expected in candidates and (not collect_evidence or has_locality):
        return _with_captured_pages({
            "company": name, "website": url, "email": expected,
            "source_url": url, "cluster": mapping[0],
            "branche_meervoud": mapping[1],
            "greeting": "Hoi," if mapping[0] >= 5 else "Goedendag,",
            "status": "verified_website_and_email",
        }, evidence_pages, collect_evidence)
    # Only a linked, same-domain contact/about page, never a generic site crawl.
    # Prefer an explicitly labeled contact endpoint over an earlier "about"
    # link. Both choices remain bounded to at most ONE additional same-site GET.
    links = []
    for href in page.links:
        dest = urljoin(url, href)
        slug = urlsplit(dest).path.casefold()
        if (any(term in slug for term in ("contact", "over-ons", "about"))
                and _same_site_shape(dest, host) and dest not in links):
            links.append(dest)
    links.sort(key=lambda item: (
        0 if "contact" in urlsplit(item).path.casefold() else 1,
    ))
    for dest in links[:1]:
        if policy is not True and not policy.can_fetch(AGENT, dest):
            continue  # Homepage contact may already be independently published.
        inner = _get(dest, host, session, policy=policy, robots_base=url)
        if inner is not None:
            sub = PublicHTML()
            sub.feed(inner)
            if collect_evidence:
                evidence_pages.append((dest, " ".join(sub.texts)))
            discovered = sorted(published_addresses(sub))
            candidates.extend(discovered)
            if CLOSED_NOTICE.search(norm(" ".join(sub.texts))):
                return reject("official_closure_notice")
            if ACCESS_CHALLENGE.search(norm(" ".join(sub.texts))):
                return reject("access_challenge")
            source_by_email.update({email: dest for email in discovered})
    published = sorted({x for x in candidates if MAIL_RE.fullmatch(x)})
    general = [x for x in published if x.split("@")[0] in GENERAL]
    # New lead discovery selects ONLY an exact, first-party published general
    # business inbox. Do not extract a named person's email as a prospect.
    if expected and expected not in published:
        return reject("selected_address_not_published")
    if not expected and not general:
        return reject("general_address_not_published")
    chosen = expected or next(
        (x for x in general if x.startswith("info@")), general[0])
    greeting = "Hoi," if mapping[0] >= 5 else "Goedendag,"
    return _with_captured_pages({
        "company": name, "website": url, "email": chosen,
        "source_url": source_by_email[chosen], "cluster": mapping[0],
        "branche_meervoud": mapping[1],
        "greeting": greeting,
        "status": "verified_website_and_email",
    }, evidence_pages, collect_evidence)
