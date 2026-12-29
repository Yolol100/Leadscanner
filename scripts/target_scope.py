"""Webactueel local-business target profile.

The profile intentionally favors local physical trades and appointment/service
businesses. It excludes digital agencies, consultancy and other poor-fit sectors.
No prospect data lives here.
"""
import re
import unicodedata

PROFILE_KEYWORDS = {
    "vakbedrijven",
    "lokale vakbedrijven",
    "lokale bedrijven",
    "normale lokale bedrijven",
    "local trades",
}

# Three simple Webactueel groups, with precise garage subtypes to avoid
# ambiguous name-only matches such as a restaurant called "De Garage".
# Other approved categories remain available for explicitly scoped requests.
LEGACY_TRADES_KEYWORDS = (
    "installatiebedrijf", "bouwbedrijf", "autogarage", "motorreparatie", "garagedeuren",
)

# The same bounded discovery provider serves both priority tiers.
ONLINE_LEAD_KEYWORDS = ("webshop", "online dienst")
LEGACY_ONLINE_FIRST_KEYWORDS = (*ONLINE_LEAD_KEYWORDS, "restaurant", "bakkerij", "slagerij",
                                "bloemist", "meubelwinkel", "fietswinkel")
DEFAULT_LEAD_KEYWORDS = ("vakbedrijven",)

# User-facing Dutch search terms that fit the Webactueel ICP. Keep this broad but
# practical: a local customer can normally book, visit, request a quote or call
# the business for a concrete physical/local service.
ALLOWED_REQUEST_KEYWORDS = {
    *ONLINE_LEAD_KEYWORDS,
    # Bouw, installatie en woning
    "aannemer","bouwbedrijf","verbouwbedrijf","renovatiebedrijf","timmerbedrijf","timmerman",
    "metselaar","stukadoor","schilder","glaszetter","dakdekker","rietdekker","tegelzetter",
    "vloerenlegger","vloerbedrijf","parketteur","loodgieter","installatiebedrijf","elektricien",
    "zonnepaneleninstallateur","zonnepanelen","warmtepompinstallateur","warmtepomp","cv-installateur",
    "verwarming","airco-installateur","airco","klimaatinstallatie","isolatiebedrijf","isolatie",
    "sanitairinstallateur","badkamerinstallateur","keukeninstallateur","kozijnenbedrijf","kozijnen",
    "ramen en deuren","zonwering","rolluiken","garagedeuren","slotenmaker","beveiligingsinstallateur",
    "brandbeveiliging","schoorsteenveger","voeger","gevelrenovatie","gevelreiniging",
    "vochtbestrijding","kelderdichting","fundering","betonreparatie","sloopbedrijf","grondwerker",
    "graafbedrijf","stratenmaker","bestrating","riolering","ontstoppingsbedrijf","drainage",
    "bronbemaling","steigerbouw","staalbouw","hekwerk","schutting","serrebouw","verandabouw",
    # Tuin en buiten
    "hovenier","tuinman","tuinonderhoud","tuinaanleg","boomverzorging","boomverzorger","arborist",
    "boomkap","gazononderhoud","vijverbouw","zwembadbouwer","zwembadonderhoud","beregening",
    # Reiniging en gebouwservice
    "schoonmaakbedrijf","schoonmaker","glazenwasser","tapijtreiniging","meubelreiniging",
    "dakgootreiniging","industriële reiniging","ongediertebestrijding","ongediertebestrijder",
    # Auto, motor en fiets
    "garage","autogarage","autoservice","automonteur","apk","bandenservice","bandenbedrijf",
    "autoschade","schadeherstel","carrosserie","autospuiterij","deukherstel","autoruit",
    "sleepdienst","pechhulp","autodetailing","detailing","carwash","autowasstraat",
    "motorreparatie","motorfietsreparatie","scooterreparatie","fietsenmaker","fietsreparatie",
    "fietsenwinkel","camperreparatie","caravanreparatie",
    # Reparatie en ambacht
    "witgoedreparatie","apparatenreparatie","elektronicareparatie","meubelreparatie",
    "meubelstoffeerder","stoffeerder","schoenmaker","horlogemaker","juwelier","kleermaker",
    "naaiatelier","wasserij","stomerij",
    # Persoonlijke verzorging
    "kapsalon","kapper","barbier","barber","schoonheidssalon","beautysalon","nagelsalon",
    "pedicure","massage","massagesalon","tattooshop","tattoo","piercing","wellness","sauna",
    # Horeca en verblijf
    "restaurant","eetcafé","café","lunchroom","snackbar","cafetaria","ijssalon","catering",
    "cateraar","foodtruck","bakkerij","bakker","slagerij","slager","delicatessen","hotel",
    "pension","bed and breakfast","b&b","vakantieverblijf","camping",
    # Lokale winkels/showrooms
    "bloemist","tuincentrum","opticien","audicien","keukenwinkel","badkamerwinkel","tegelwinkel",
    "vloerwinkel","meubelwinkel","fietswinkel","autodealer","motorzaak",
    # Lokale diensten, sport en opleiding
    "verhuisbedrijf","verhuizer","koerier","rijschool","autorijschool","motorrijschool",
    "sportschool","fitness","fitnesscentrum","yoga","pilates","vechtsportschool","dansschool",
    "zwemschool","personal trainer","fotograaf","dierenarts","hondentrimsalon","trimsalon",
    "dierenpension","hondenpension","kinderopvang","makelaar","tandarts","fysiotherapie",
    "fysiotherapeut","chiropractor","osteopaat","podotherapeut",
    # Cultuur, educatie, dieren, uitvaart, evenementen, verhuur en recreatie
    "muziekschool","muziekles","kunstschool","tekenles","bijles","huiswerkbegeleiding",
    "hondentrainer","hondenuitlaatservice","dierenoppas","uitvaartverzorger","uitvaartonderneming",
    "begrafenisondernemer","crematorium","feestlocatie","trouwlocatie","partycentrum","zaalverhuur",
    "feestverhuur","partyverhuur","tentenverhuur","springkussenverhuur","gereedschapverhuur",
    "machineverhuur","aanhangwagenverhuur","fietsverhuur","autoverhuur","camperverhuur","caravanverhuur",
    "escape room","escaperoom","bowling","klimhal","trampolinepark","indoor speeltuin","paintball",
    "kartbaan","midgetgolf",
}

# Overture taxonomy/name terms used when the macro "vakbedrijven" is requested.
# These are intentionally service/location oriented, not generic business sectors.
PROFILE_CATEGORY_TERMS = tuple(sorted({
    "general contractor","construction company","builder","carpenter","masonry contractor",
    "plumber","electrician","solar energy contractor","solar installer","hvac contractor",
    "heating contractor","air conditioning contractor","insulation contractor","plasterer",
    "tile contractor","flooring contractor","painter","glass service","glazier","roofing contractor",
    "demolition contractor","excavation contractor","paving contractor","drainage service",
    "sewer service","scaffolding service","fence contractor","locksmith","security system installer",
    "fire protection service","chimney sweep","garage door service","window installation service",
    "kitchen remodeler","bathroom remodeler","waterproofing service","foundation repair service",
    "landscaper","gardener","lawn care service","tree service","arborist","irrigation service",
    "swimming pool contractor","pool cleaning service","house cleaning service","cleaning service",
    "window cleaning service","carpet cleaning service","pest control service",
    "auto repair","car repair","vehicle repair","auto mechanic","mechanic","tire shop",
    "auto body shop","body shop","auto glass shop","towing service","car detailing service",
    "car wash","motorcycle repair","scooter repair","bicycle repair","bike repair","bicycle store",
    "appliance repair service","electronics repair shop","furniture repair shop","upholstery shop",
    "shoe repair shop","watch repair service","jewelry repair service","tailor","laundromat",
    "dry cleaner","hair salon","hairdresser","barber shop","beauty salon","beautician","nail salon",
    "pedicure","massage therapist","massage spa","tattoo shop","piercing shop","spa","sauna",
    "restaurant","eatery","cafe","coffee shop","lunch restaurant","fast food restaurant",
    "ice cream shop","caterer","food truck","bakery","butcher","deli","hotel","bed and breakfast",
    "guest house","campground","florist","flower shop","garden center","optician","optometrist",
    "hearing aid store","kitchen supply store","bathroom supply store","tile store","flooring store",
    "furniture store","car dealer","motorcycle dealer","moving company","courier service",
    "driving school","gym","fitness center","fitness centre","yoga studio","pilates studio",
    "martial arts school","dance school","swimming school","personal trainer","photographer",
    "veterinarian","veterinary clinic","animal hospital","pet groomer","kennel","pet boarding service",
    "childcare","daycare","nursery","real estate agent","real estate agency","dentist",
    "dental clinic","dental practice","physical therapy","physical therapist","physiotherapy",
    "physiotherapist","chiropractor","osteopath","podiatrist",
    "music school","art school","tutoring service","dog trainer","dog walker","pet sitter",
    "funeral home","funeral service","crematorium","event venue","wedding venue","banquet hall",
    "party equipment rental service","tent rental service","tool rental service","equipment rental service",
    "trailer rental service","bicycle rental service","car rental agency","recreational vehicle rental agency",
    "escape room center","bowling alley","rock climbing gym","trampoline park","indoor playground",
    "paintball center","go kart track","miniature golf course",
}))

REQUEST_CATEGORY_ALIASES = {
    "webshop": ("webshop", "online store", "e-commerce store"),
    "online dienst": ("online service", "remote service"),
    "aannemer": ("general contractor","builder"), "bouwbedrijf": ("construction company","general contractor"),
    "verbouwbedrijf": ("general contractor","home improvement"), "renovatiebedrijf": ("general contractor","home improvement"),
    "timmerbedrijf": ("carpenter",), "timmerman": ("carpenter",), "metselaar": ("masonry contractor",),
    "stukadoor": ("plasterer",), "schilder": ("painter",), "glaszetter": ("glass service","glazier"),
    "dakdekker": ("roofing contractor",), "tegelzetter": ("tile contractor",),
    "vloerenlegger": ("flooring contractor",), "vloerbedrijf": ("flooring contractor",), "parketteur": ("flooring contractor",),
    "loodgieter": ("plumber",), "installatiebedrijf": ("plumber","electrician","hvac contractor"),
    "elektricien": ("electrician",), "zonnepaneleninstallateur": ("solar installer","solar energy contractor"),
    "zonnepanelen": ("solar installer","solar energy contractor"), "warmtepompinstallateur": ("hvac contractor","heating contractor"),
    "warmtepomp": ("hvac contractor","heating contractor"), "cv-installateur": ("heating contractor","hvac contractor"),
    "verwarming": ("heating contractor",), "airco-installateur": ("air conditioning contractor","hvac contractor"),
    "airco": ("air conditioning contractor","hvac contractor"), "klimaatinstallatie": ("hvac contractor",),
    "isolatiebedrijf": ("insulation contractor",), "isolatie": ("insulation contractor",),
    "slotenmaker": ("locksmith",), "beveiligingsinstallateur": ("security system installer",),
    "brandbeveiliging": ("fire protection service",), "schoorsteenveger": ("chimney sweep",),
    "sloopbedrijf": ("demolition contractor",), "grondwerker": ("excavation contractor",),
    "graafbedrijf": ("excavation contractor",), "stratenmaker": ("paving contractor",),
    "bestrating": ("paving contractor",), "riolering": ("sewer service","drainage service"),
    "ontstoppingsbedrijf": ("sewer service","drainage service"), "drainage": ("drainage service",),
    "hekwerk": ("fence contractor",), "schutting": ("fence contractor",),
    "hovenier": ("landscaper","gardener"), "tuinman": ("gardener",), "tuinonderhoud": ("landscaper","lawn care service"),
    "tuinaanleg": ("landscaper",), "boomverzorging": ("tree service","arborist"), "boomverzorger": ("tree service","arborist"),
    "arborist": ("arborist","tree service"), "zwembadbouwer": ("swimming pool contractor",),
    "zwembadonderhoud": ("pool cleaning service",), "schoonmaakbedrijf": ("cleaning service","house cleaning service"),
    "schoonmaker": ("cleaning service","house cleaning service"), "glazenwasser": ("window cleaning service",),
    "tapijtreiniging": ("carpet cleaning service",), "ongediertebestrijding": ("pest control service",),
    "ongediertebestrijder": ("pest control service",), "garage": ("auto repair","car repair","vehicle repair"),
    "autogarage": ("auto repair","car repair","vehicle repair"), "autoservice": ("auto repair","car repair"), "automonteur": ("auto mechanic","mechanic"),
    "apk": ("auto repair",), "bandenservice": ("tire shop",), "bandenbedrijf": ("tire shop",),
    "autoschade": ("auto body shop","body shop"), "schadeherstel": ("auto body shop","body shop"),
    "carrosserie": ("auto body shop","body shop"), "autoruit": ("auto glass shop",), "sleepdienst": ("towing service",),
    "pechhulp": ("towing service",), "autodetailing": ("car detailing service",), "detailing": ("car detailing service",),
    "carwash": ("car wash",), "autowasstraat": ("car wash",), "motorreparatie": ("motorcycle repair",),
    "motorfietsreparatie": ("motorcycle repair",), "scooterreparatie": ("scooter repair","motorcycle repair"),
    "fietsenmaker": ("bicycle repair","bike repair"), "fietsreparatie": ("bicycle repair","bike repair"),
    "fietsenwinkel": ("bicycle store","bicycle repair"), "witgoedreparatie": ("appliance repair service",),
    "apparatenreparatie": ("appliance repair service",), "elektronicareparatie": ("electronics repair shop",),
    "meubelreparatie": ("furniture repair shop",), "meubelstoffeerder": ("upholstery shop",), "stoffeerder": ("upholstery shop",),
    "schoenmaker": ("shoe repair shop",), "horlogemaker": ("watch repair service",), "kleermaker": ("tailor",),
    "naaiatelier": ("tailor",), "wasserij": ("laundromat",), "stomerij": ("dry cleaner",),
    "kapsalon": ("hair salon","hairdresser"), "kapper": ("hair salon","hairdresser"), "barbier": ("barber shop",),
    "barber": ("barber shop",), "schoonheidssalon": ("beauty salon","beautician"), "beautysalon": ("beauty salon","beautician"),
    "nagelsalon": ("nail salon",), "pedicure": ("pedicure",), "massage": ("massage therapist","massage spa"),
    "massagesalon": ("massage spa","massage therapist"), "tattooshop": ("tattoo shop",), "tattoo": ("tattoo shop",),
    "piercing": ("piercing shop",), "wellness": ("spa",), "sauna": ("sauna","spa"),
    "restaurant": ("restaurant","eatery"), "eetcafé": ("restaurant","cafe"), "café": ("cafe","coffee shop"),
    "lunchroom": ("cafe","lunch restaurant"), "snackbar": ("fast food restaurant",), "cafetaria": ("fast food restaurant",),
    "ijssalon": ("ice cream shop",), "catering": ("caterer",), "cateraar": ("caterer",), "foodtruck": ("food truck",),
    "bakkerij": ("bakery",), "bakker": ("bakery",), "slagerij": ("butcher",), "slager": ("butcher",),
    "hotel": ("hotel",), "pension": ("guest house","hotel"), "bed and breakfast": ("bed and breakfast",),
    "b&b": ("bed and breakfast",), "camping": ("campground",), "bloemist": ("florist","flower shop"),
    "tuincentrum": ("garden center",), "opticien": ("optician","optometrist"), "audicien": ("hearing aid store",),
    "keukenwinkel": ("kitchen supply store",), "badkamerwinkel": ("bathroom supply store",), "tegelwinkel": ("tile store",),
    "vloerwinkel": ("flooring store",), "meubelwinkel": ("furniture store",), "autodealer": ("car dealer",),
    "motorzaak": ("motorcycle dealer",), "verhuisbedrijf": ("moving company",), "verhuizer": ("moving company",),
    "koerier": ("courier service",), "rijschool": ("driving school",), "autorijschool": ("driving school",),
    "motorrijschool": ("driving school",), "sportschool": ("gym","fitness center"), "fitness": ("fitness center","gym"),
    "fitnesscentrum": ("fitness center","gym"), "yoga": ("yoga studio",), "pilates": ("pilates studio",),
    "vechtsportschool": ("martial arts school",), "dansschool": ("dance school",), "zwemschool": ("swimming school",),
    "personal trainer": ("personal trainer",), "fotograaf": ("photographer",), "dierenarts": ("veterinarian","veterinary clinic"),
    "hondentrimsalon": ("pet groomer",), "trimsalon": ("pet groomer",), "dierenpension": ("pet boarding service","kennel"),
    "hondenpension": ("pet boarding service","kennel"), "kinderopvang": ("childcare","daycare","nursery"),
    "makelaar": ("real estate agent","real estate agency"), "tandarts": ("dentist","dental clinic"),
    "fysiotherapie": ("physical therapy","physical therapist","physiotherapy","physiotherapist"), "fysiotherapeut": ("physical therapist","physiotherapist","physical therapy","physiotherapy"),
    "chiropractor": ("chiropractor",), "osteopaat": ("osteopath",), "podotherapeut": ("podiatrist",),
    "muziekschool": ("music school",), "muziekles": ("music school",), "kunstschool": ("art school",),
    "tekenles": ("art school",), "bijles": ("tutoring service",), "huiswerkbegeleiding": ("tutoring service",),
    "hondentrainer": ("dog trainer",), "hondenuitlaatservice": ("dog walker",), "dierenoppas": ("pet sitter",),
    "uitvaartverzorger": ("funeral home","funeral service"), "uitvaartonderneming": ("funeral home","funeral service"),
    "begrafenisondernemer": ("funeral home","funeral service"), "crematorium": ("crematorium",),
    "feestlocatie": ("event venue","banquet hall"), "trouwlocatie": ("wedding venue","event venue"),
    "partycentrum": ("banquet hall","event venue"), "zaalverhuur": ("event venue","banquet hall"),
    "feestverhuur": ("party equipment rental service",), "partyverhuur": ("party equipment rental service",),
    "tentenverhuur": ("tent rental service","party equipment rental service"),
    "springkussenverhuur": ("party equipment rental service",), "gereedschapverhuur": ("tool rental service",),
    "machineverhuur": ("equipment rental service",), "aanhangwagenverhuur": ("trailer rental service",),
    "fietsverhuur": ("bicycle rental service",), "autoverhuur": ("car rental agency",),
    "camperverhuur": ("recreational vehicle rental agency",), "caravanverhuur": ("recreational vehicle rental agency",),
    "escape room": ("escape room center",), "escaperoom": ("escape room center",),
    "bowling": ("bowling alley",), "klimhal": ("rock climbing gym",), "trampolinepark": ("trampoline park",),
    "indoor speeltuin": ("indoor playground",), "paintball": ("paintball center",),
    "kartbaan": ("go kart track",), "midgetgolf": ("miniature golf course",),
    # Exact category fallback for the remaining allowed local trades.
    "rietdekker": ("thatching contractor","roofing contractor"),
    "sanitairinstallateur": ("plumber","bathroom remodeler"),
    "badkamerinstallateur": ("bathroom remodeler","plumber"),
    "keukeninstallateur": ("kitchen remodeler","kitchen installation service"),
    "kozijnenbedrijf": ("window installation service","door installation service"),
    "kozijnen": ("window installation service",),
    "ramen en deuren": ("window installation service","door installation service"),
    "zonwering": ("awning supplier","awning installation service"),
    "rolluiken": ("shutter installation service","roller shutter supplier"),
    "garagedeuren": ("garage door service",),
    "voeger": ("masonry contractor","pointing contractor"),
    "gevelrenovatie": ("facade restoration service","masonry contractor"),
    "gevelreiniging": ("building cleaning service","pressure washing service"),
    "vochtbestrijding": ("waterproofing service","water damage restoration service"),
    "kelderdichting": ("waterproofing service","basement waterproofing service"),
    "fundering": ("foundation repair service","foundation contractor"),
    "betonreparatie": ("concrete repair service",),
    "bronbemaling": ("dewatering service","excavation contractor"),
    "steigerbouw": ("scaffolding service","scaffolding contractor"),
    "staalbouw": ("steel construction contractor","metal fabricator"),
    "serrebouw": ("conservatory installation service","sunroom contractor"),
    "verandabouw": ("patio cover contractor","deck builder"),
    "boomkap": ("tree removal service","tree service"),
    "gazononderhoud": ("lawn care service",),
    "vijverbouw": ("pond construction service","landscaper"),
    "beregening": ("irrigation service",),
    "meubelreiniging": ("upholstery cleaning service","cleaning service"),
    "dakgootreiniging": ("gutter cleaning service","cleaning service"),
    "industriële reiniging": ("industrial cleaning service",),
    "autospuiterij": ("auto paint shop","auto body shop"),
    "deukherstel": ("dent repair service","auto body shop"),
    "camperreparatie": ("recreational vehicle repair service",),
    "caravanreparatie": ("recreational vehicle repair service",),
    "juwelier": ("jeweler","jewelry store"),
    "delicatessen": ("deli","delicatessen"),
    "vakantieverblijf": ("vacation rental","holiday accommodation"),
    "fietswinkel": ("bicycle store","bike shop"),
}


def requested_category_terms(keyword: str) -> tuple[str, ...]:
    wanted = normalize(keyword)
    aliases = next((values for key, values in REQUEST_CATEGORY_ALIASES.items()
                    if normalize(key) == wanted), ())
    return tuple(normalize(x) for x in aliases)


def default_primary_scope(keywords):
    """Only exact standard profiles use strict primary-source categories."""
    requested = {normalize(word) for word in keywords}
    if requested == set(DEFAULT_LEAD_KEYWORDS):
        return frozenset(profile_category_terms())
    for terms in (LEGACY_TRADES_KEYWORDS, LEGACY_ONLINE_FIRST_KEYWORDS):
        if requested == set(terms):
            return frozenset(term for word in terms for term in requested_category_terms(word))
    return None


def uses_lead_priority(keywords):
    return {normalize(word) for word in keywords} == set(LEGACY_ONLINE_FIRST_KEYWORDS)


def lead_priority(row):
    category = normalize(row.get("category_hint"))
    return 0 if any(category in requested_category_terms(word)
                    for word in ONLINE_LEAD_KEYWORDS) else 1


def primary_scope_allows(row, allowed):
    return (allowed is None or
            (isinstance(row, dict) and not row.get("category_conflict") and
             normalize(row.get("category_hint")) in allowed))


# Explicit poor-fit sectors. These are blocked even if a name contains a positive
# trade word. Phrases are deliberately specific to avoid blocking normal words.
BLOCKED_PHRASES = tuple(sorted({
    # Marketing/digital/media
    "marketing agency","marketingbureau","online marketing","digital marketing","growth agency",
    "seo agency","seo bureau","sea bureau","web agency","webbureau","web design","webdesign",
    "web development","website builder","websitebouwer","advertising agency","reclamebureau",
    "branding agency","creative agency","digital agency","social media agency","content agency",
    "pr agency","public relations","communicatiebureau","communication agency","lead generation",
    "telemarketing","market research","marktonderzoek",
    # IT/software/automation
    "software company","softwarebedrijf","software development","app developer","app development",
    "it consultancy","it consultant","ict bedrijf","ict consultancy","managed service provider",
    "web hosting","hosting provider","saas","cloud consultancy","cybersecurity","data consultancy",
    "automation agency","automatiseringsbureau","ai agency","ai bureau",
    # Advies/professionele zakelijke diensten
    "business consultant","management consultant","management consultancy","organisatieadvies",
    "strategy consultant","sales consultant","marketing consultant","coach","coaching",
    "accountant","accountancy","boekhouder","boekhoudkantoor","belastingadviseur","tax advisor",
    "law firm","advocatenkantoor","advocaat","notaris","legal consultancy","juridisch advies",
    "recruitment agency","recruiter","uitzendbureau","staffing agency","hr consultancy",
    "insurance broker","verzekeringsadviseur","financial advisor","financieel adviseur",
    "investment company","vermogensbeheer","hypotheekadviseur","mortgage advisor","bank office","bankkantoor",
    "projectontwikkelaar","property developer","call center","callcenter",
    # Niet-lokaal/online/intermediair
    "wholesale","groothandel","import export","dropshipping","dropship","marketplace",
    "online store","online-only","e-commerce agency","ecommerce agency","business broker",
    "bemiddelingsbureau",
    # Institutioneel / overheid / gevoelige sectoren
    "government office","municipality","gemeentehuis","university","universiteit","hospital",
    "ziekenhuis","nursing home","verpleeghuis","primary school","secondary school","basisschool","middelbare school",
    "political organization","religious organization","charity organization","nonprofit organization","ngo",
    "casino","gambling","adult entertainment","vape shop","cannabis store","gun store",
}))


def normalize(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9&+]+", " ", text.casefold()).strip()


def _contains_phrase(haystack: str, phrase: str) -> bool:
    return f" {normalize(phrase)} " in f" {haystack} "


def is_profile_keyword(keyword: str) -> bool:
    return normalize(keyword) in {normalize(x) for x in PROFILE_KEYWORDS}


def is_allowed_requested_keyword(keyword: str) -> bool:
    n = normalize(keyword)
    if n in {normalize(x) for x in PROFILE_KEYWORDS}:
        return True
    return n in {normalize(x) for x in ALLOWED_REQUEST_KEYWORDS}


def validate_requested_keywords(keywords: list[str]) -> list[str]:
    if not keywords:
        raise ValueError("target_keywords_required")
    for keyword in keywords:
        n = normalize(keyword)
        if any(_contains_phrase(n, item) for item in BLOCKED_PHRASES):
            raise ValueError("blocked_target_keyword")
        if not is_allowed_requested_keyword(keyword):
            raise ValueError("unsupported_target_keyword")
    return keywords


def profile_category_terms() -> tuple[str, ...]:
    # Build the broad search from the same exact aliases as individual trades.
    # Avoid a second, drifting category list for the default vakbedrijven search.
    categories = set(PROFILE_CATEGORY_TERMS)
    categories.update(alias for group in REQUEST_CATEGORY_ALIASES.values() for alias in group)
    return tuple(sorted({normalize(category) for category in categories}))


def is_foreign_country_hint(value: object) -> bool:
    """Reject a disclosed foreign Overture country; do not infer from the site TLD.

    Empty source country remains unproven and continues through the normal
    first-party website verification, rather than assuming it is foreign.
    """
    code = str(value or "").strip().upper()
    return bool(code and code not in {"NL", "NLD", "NETHERLANDS", "NEDERLAND"})


def is_blocked_place(*values: object, allow_online=False) -> bool:
    haystack = normalize(" ".join(str(v or "") for v in values))
    return any(_contains_phrase(haystack, item) for item in BLOCKED_PHRASES
               if not (allow_online and item in {"online store", "online-only"}))


# Explicit verifier crosswalk. Discovery aliases are hints, not proof of activity.
# Shared aliases are mapped only by the explicit, reviewed fallback table below.
# Any new unsupported overlap remains unverified, never guessed.
# Keep existing verifier categories/proof unchanged for backwards compatibility.
VERIFICATION_EXPANSION_GROUPS = (
    ("webshops", 3, ["winkelwagen", "shopping cart", "add to cart"], ["webshop"]),
    ("online diensten", 3, ["online consult", "videoconsult", "online sessie", "video consultation"], ["online dienst"]),
    ("aannemers", 1, ["aannemer","bouwbedrijf","verbouw","renovat"], ["aannemer","bouwbedrijf","verbouwbedrijf","renovatiebedrijf"]),
    ("timmerbedrijven", 1, ["timmer","houtbewerk"], ["timmerbedrijf","timmerman"]),
    ("metselbedrijven", 1, ["metsel"], ["metselaar"]),
    ("stukadoors", 1, ["stukadoor","stucwerk"], ["stukadoor"]),
    ("schilders", 1, ["schilder"], ["schilder"]),
    ("glaszetters", 1, ["glaszet","beglaz"], ["glaszetter"]),
    ("dakdekkers", 1, ["dakdek","rietdek"], ["dakdekker","rietdekker"]),
    ("tegelzetters", 1, ["tegelzet"], ["tegelzetter"]),
    ("vloerenbedrijven", 1, ["vloer","parket"], ["vloerenlegger","vloerbedrijf","parketteur"]),
    ("loodgieters", 1, ["loodgiet"], ["loodgieter"]),
    ("installatiebedrijven", 1, ["installat"], ["installatiebedrijf","sanitairinstallateur","badkamerinstallateur","keukeninstallateur"]),
    ("elektriciens", 1, ["elektricien","elektrawerk"], ["elektricien"]),
    ("zonnepaneelinstallateurs", 1, ["zonnepan","zonne","energie"], ["zonnepaneleninstallateur","zonnepanelen"]),
    ("warmtepompinstallateurs", 1, ["warmtepomp"], ["warmtepompinstallateur","warmtepomp"]),
    ("cv-installateurs", 1, ["cv-installat","cv-ketel","ketel","verwarm","warmtepomp"], ["cv-installateur","verwarming"]),
    ("klimaatinstallateurs", 1, ["airco","klimaatinstall","warmtepomp","verwarm"], ["airco-installateur","airco","klimaatinstallatie"]),
    ("isolatiebedrijven", 1, ["isolatie","isoleer"], ["isolatiebedrijf","isolatie"]),
    ("slotenmakers", 4, ["slotenmaker","slotenservice"], ["slotenmaker"]),
    ("beveiligingsinstallateurs", 1, ["beveiliging","brandbeveilig"], ["beveiligingsinstallateur","brandbeveiliging"]),
    ("schoorsteenvegers", 1, ["schoorsteen"], ["schoorsteenveger"]),
    ("sloopbedrijven", 1, ["sloop","slopen"], ["sloopbedrijf"]),
    ("grondwerkbedrijven", 1, ["grondwerk","graafwerk","bronbemal"], ["grondwerker","graafbedrijf","bronbemaling"]),
    ("stratenmakers", 1, ["stratenmaker","bestrating"], ["stratenmaker","bestrating"]),
    ("ontstoppingsbedrijven", 4, ["ontstop","riool","drainage"], ["riolering","ontstoppingsbedrijf","drainage"]),
    ("hekwerkbedrijven", 1, ["hekwerk","schutting"], ["hekwerk","schutting"]),
    ("kozijnenbedrijven", 1, ["kozijnen","kozijn","ramen","deuren"], ["kozijnenbedrijf","kozijnen","ramen en deuren"]),
    ("zonweringsbedrijven", 1, ["zonwering","rolluik","garagedeur"], ["zonwering","rolluiken","garagedeuren"]),
    ("gevelbedrijven", 1, ["gevel","voegwerk","voegen"], ["voeger","gevelrenovatie"]),
    ("vochtweringsbedrijven", 1, ["vochtbestrijd","waterdicht","kelderdicht"], ["vochtbestrijding","kelderdichting"]),
    ("funderingsbedrijven", 1, ["fundering","betonrepar"], ["fundering","betonreparatie"]),
    ("steigerbouwers", 1, ["steigerbouw","staalbouw"], ["steigerbouw","staalbouw"]),
    ("verandabouwers", 1, ["veranda","serre"], ["serrebouw","verandabouw"]),
    ("hoveniers", 1, ["hovenier","tuinaanleg","tuinonderhoud"], ["hovenier","tuinman","tuinonderhoud","tuinaanleg"]),
    ("boomverzorgers", 1, ["boomverzorg","boomkap","arborist"], ["boomverzorging","boomverzorger","arborist","boomkap"]),
    ("zwembadbedrijven", 1, ["zwembad","poolservice"], ["zwembadbouwer","zwembadonderhoud"]),
    ("groenonderhoudsbedrijven", 1, ["gazononderhoud","gazon","groenonderhoud","maaien"], ["gazononderhoud"]),
    ("vijverbouwers", 1, ["vijverbouw","vijveraanleg"], ["vijverbouw"]),
    ("beregeningsbedrijven", 1, ["beregening","irrigatie"], ["beregening"]),
    ("schoonmaakbedrijven", 1, ["schoonmaak","reiniging"], ["schoonmaakbedrijf","schoonmaker","tapijtreiniging","meubelreiniging","dakgootreiniging","gevelreiniging","industriële reiniging"]),
    ("glazenwassers", 1, ["glazenwass"], ["glazenwasser"]),
    ("ongediertebestrijders", 1, ["ongediertebestrijd","plaagdier"], ["ongediertebestrijding","ongediertebestrijder"]),
    ("garages", 4, ["garage","autoreparatie","autoservice","apk","automonteur"], ["garage","autogarage","autoservice","automonteur","apk"]),
    ("bandenbedrijven", 4, ["bandenservice","bandenwissel"], ["bandenservice","bandenbedrijf"]),
    ("schadeherstelbedrijven", 6, ["schadeherstel","carrosserie","autospuit","deukherstel"], ["autoschade","schadeherstel","carrosserie","autospuiterij","deukherstel"]),
    ("autoruitbedrijven", 4, ["autoruit","autoglas"], ["autoruit"]),
    ("autoverzorgingsbedrijven", 6, ["detailing","carwash","autowas"], ["autodetailing","detailing","carwash","autowasstraat"]),
    ("pechhulpbedrijven", 4, ["pechhulp","sleepdienst"], ["sleepdienst","pechhulp"]),
    ("reparatiebedrijven", 6, ["reparatie","repareren","herstel","fietsenmaker","scooterreparatie","witgoed"], ["motorreparatie","motorfietsreparatie","scooterreparatie","fietsenmaker","fietsreparatie","witgoedreparatie","apparatenreparatie","elektronicareparatie","camperreparatie","caravanreparatie","schoenmaker","horlogemaker"]),
    ("meubelreparateurs", 6, ["meubelstoffeer","stoffeer","meubelrepar"], ["meubelreparatie","meubelstoffeerder","stoffeerder"]),
    ("kleermakers", 6, ["kleermaker","naaiatelier","kledingrepar"], ["kleermaker","naaiatelier"]),
    ("wasserijen", 6, ["wasserij","stomerij"], ["wasserij","stomerij"]),
    ("kappers", 2, ["kapper","kapsalon","barber"], ["kapsalon","kapper","barbier","barber"]),
    ("schoonheidssalons", 2, ["schoonheid","beautysalon","nagel","pedicure"], ["schoonheidssalon","beautysalon","nagelsalon","pedicure"]),
    ("massagepraktijken", 2, ["massage","massagetherapie"], ["massage","massagesalon"]),
    ("tattoostudios", 2, ["tattoo","piercing"], ["tattooshop","tattoo","piercing"]),
    ("wellnessbedrijven", 2, ["wellness","sauna"], ["wellness","sauna"]),
    ("restaurants", 3, ["restaurant"], ["restaurant"]),
    ("horecazaken", 3, ["horeca","cafe","lunchroom","snackbar","cafetaria","ijssalon"], ["eetcafé","café","lunchroom","snackbar","cafetaria","ijssalon"]),
    ("cateringbedrijven", 3, ["catering","cateraar","foodtruck"], ["catering","cateraar","foodtruck"]),
    ("bakkerijen", 3, ["bakker"], ["bakkerij","bakker"]),
    ("slagerijen", 3, ["slager"], ["slagerij","slager"]),
    ("logiesbedrijven", 3, ["hotel","overnach","pension","bed","breakfast","camping"], ["hotel","pension","bed and breakfast","b&b","camping"]),
    ("bloemisten", 3, ["bloemist","bloemen"], ["bloemist"]),
    ("tuincentra", 3, ["tuincentrum"], ["tuincentrum"]),
    ("optiekzaken", 3, ["opticien","optiek","audicien","hoortoestel"], ["opticien","audicien"]),
    ("woonwinkels", 3, ["keuken","badkamer","tegel","vloer","meubel"], ["keukenwinkel","badkamerwinkel","tegelwinkel","vloerwinkel","meubelwinkel"]),
    ("voertuigverkopers", 3, ["autodealer","motorzaak","autoverkoop","motorverkoop"], ["autodealer","motorzaak"]),
    ("verhuisbedrijven", 1, ["verhuis","verhuizing"], ["verhuisbedrijf","verhuizer"]),
    ("koeriersbedrijven", 1, ["koerier","pakketbezorg"], ["koerier"]),
    ("rijscholen", 2, ["rijschool","rijles"], ["rijschool","autorijschool","motorrijschool"]),
    ("sportscholen", 2, ["sportschool","fitness","yoga","pilates","vechtsport","dansschool","zwemschool"], ["sportschool","fitness","fitnesscentrum","yoga","pilates","vechtsportschool","dansschool","zwemschool"]),
    ("personal trainers", 2, ["personal","training","personal","trainer"], ["personal trainer"]),
    ("fotografen", 5, ["fotograaf","fotografie","fotoshoot"], ["fotograaf"]),
    ("dierenartsen", 5, ["dierenarts","dierenkliniek"], ["dierenarts"]),
    ("trimsalons", 2, ["hondentrim","trimmen","trimsalon"], ["hondentrimsalon","trimsalon"]),
    ("dierenpensions", 2, ["dierenpension","hondenpension","dierenopvang"], ["dierenpension","hondenpension"]),
    ("kinderopvangbedrijven", 5, ["kinderopvang","kinderdagverblijf"], ["kinderopvang"]),
    ("makelaars", 5, ["makelaar","woningverkoop","vastgoed"], ["makelaar"]),
    ("tandartspraktijken", 5, ["tandarts","tandheelkunde"], ["tandarts"]),
    ("fysiotherapiepraktijken", 5, ["fysiotherap"], ["fysiotherapie","fysiotherapeut"]),
    ("chiropractiepraktijken", 5, ["chiropract"], ["chiropractor"]),
    ("osteopathiepraktijken", 5, ["osteopat"], ["osteopaat"]),
    ("podotherapiepraktijken", 5, ["podotherap"], ["podotherapeut"]),
    ("muziekscholen", 2, ["muziekschool","muziekles"], ["muziekschool","muziekles"]),
    ("kunstscholen", 2, ["kunstschool","tekenles"], ["kunstschool","tekenles"]),
    ("bijlespraktijken", 2, ["bijles","huiswerkbegeleiding"], ["bijles","huiswerkbegeleiding"]),
    ("hondentrainers", 2, ["hondentrain"], ["hondentrainer"]),
    ("hondenuitlaatservices", 5, ["hondenuitlaat","hondenuitlaatservice"], ["hondenuitlaatservice"]),
    ("dierenoppassers", 5, ["dierenoppas","petsitter"], ["dierenoppas"]),
    ("uitvaartbedrijven", 5, ["uitvaart","begrafenis","crematorium"], ["uitvaartverzorger","uitvaartonderneming","begrafenisondernemer","crematorium"]),
    ("evenementenlocaties", 3, ["evenementenlocatie","feestlocatie","trouwlocatie","zaalverhuur","partycentrum"], ["feestlocatie","trouwlocatie","partycentrum","zaalverhuur"]),
    ("verhuurbedrijven", 3, ["verhuur"], ["feestverhuur","partyverhuur","tentenverhuur","springkussenverhuur","gereedschapverhuur","machineverhuur","aanhangwagenverhuur","fietsverhuur","autoverhuur","camperverhuur","caravanverhuur"]),
    ("escaperooms", 3, ["escape","room","escaperoom"], ["escape room","escaperoom"]),
    ("bowlingcentra", 3, ["bowling"], ["bowling"]),
    ("klimhallen", 3, ["klimhal","klimmen"], ["klimhal"]),
    ("trampolineparken", 3, ["trampolinepark"], ["trampolinepark"]),
    ("speeltuinen", 3, ["speeltuin"], ["indoor speeltuin"]),
    ("paintballbedrijven", 3, ["paintball"], ["paintball"]),
    ("kartbanen", 3, ["kartbaan","karting"], ["kartbaan"]),
    ("midgetgolfbanen", 3, ["midgetgolf","minigolf"], ["midgetgolf"]),
    ("delicatessenzaken", 3, ["delicatessen","speciaalzaak"], ["delicatessen"]),
    ("juweliers", 3, ["juwelier","sieraden"], ["juwelier"]),
    ("verblijfsbedrijven", 3, ["vakantieverblijf","vakantiewoning"], ["vakantieverblijf"]),
    ("fietsenwinkels", 3, ["fietsenwinkel","fietswinkel","fietsverkoop"], ["fietsenwinkel","fietswinkel"]),
)


# Overture uses umbrella categories shared by multiple allowed Dutch niches.
# These explicitly map to a defensible broad leaf; official-site activity must
# independently prove that leaf. Unlisted collisions remain blocked.
VERIFICATION_SHARED_ALIASES = {
    "masonry contractor": (1, "metselbedrijven"),
    "hvac contractor": (1, "klimaatinstallateurs"),
    "heating contractor": (1, "cv-installateurs"),
    "lawn care service": (1, "groenonderhoudsbedrijven"),
}


def extend_verifier_taxonomy(categories, branch_proof):
    """Add unambiguous allowed Overture categories without relaxing site proof.

    Existing verified classifications are never reassigned. Overlapping new
    aliases are rejected except for reviewed umbrella-category fallbacks.
    """
    proposals = {}
    for leaf, cluster, proof, requested_keywords in VERIFICATION_EXPANSION_GROUPS:
        if not proof:
            raise ValueError("empty_branch_proof")
        branch_proof.setdefault(leaf, tuple(proof))
        for keyword in requested_keywords:
            if keyword not in REQUEST_CATEGORY_ALIASES:
                raise ValueError("unknown_requested_keyword: " + keyword)
            for alias in REQUEST_CATEGORY_ALIASES[keyword]:
                alias_key = normalize(alias)
                proposals.setdefault(alias_key, set()).add((cluster, leaf))
    for alias, possible in proposals.items():
        if alias in categories:
            continue
        if len(possible) == 1:
            categories[alias] = next(iter(possible))
        elif alias in VERIFICATION_SHARED_ALIASES:
            broad_leaf = VERIFICATION_SHARED_ALIASES[alias]
            if broad_leaf not in possible:
                raise ValueError("invalid_shared_alias: " + alias)
            categories[alias] = broad_leaf
        # All other ambiguous aliases remain blocked.
    return categories, branch_proof
