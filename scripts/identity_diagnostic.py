"""Bounded, shadow-only first-party organization-name evidence.

Never execute JSON-LD, follow its URLs, infer contact data or authorize a lead.
The existing identity/publication decisions remain unchanged.
"""
import json
import re
from urllib.parse import urlsplit
from verify_official_lead import PublicHTML, identity_words_match, identity_text_without_contacts
from email_publication_audit import _brand_name

CONTEXTS = {"https://schema.org","https://schema.org/","http://schema.org","http://schema.org/"}
TYPES = {"Organization","LocalBusiness","HomeAndConstructionBusiness","ProfessionalService",
         "Electrician","Plumber","RoofingContractor","GeneralContractor","Locksmith",
         "HVACBusiness","AutomotiveBusiness","AutoRepair","AutoBodyShop","AutoDealer",
         "Store","Florist","FoodEstablishment","Restaurant","Bakery","LodgingBusiness","Hotel",
         "HealthAndBeautyBusiness","HairSalon","BeautySalon","Dentist","MedicalBusiness",
         "SportsActivityLocation","RealEstateAgent","MovingCompany"}
MAX_BLOCKS = 12
MAX_JSON_BYTES = 64_000


class OrganizationHTML(PublicHTML):
    def __init__(self):
        super().__init__()
        self.blocks = []
        self.active = False
        self.buffer = []
        self.size = 0
        self.invalid = False

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        # Only nonhidden script elements of the exact JSON-LD MIME type.
        if (tag=="script" and not self._ignore and
                (fields.get("type") or "").strip().casefold()=="application/ld+json"
                and not any(k in fields for k in ("src","hidden","inert"))
                and (fields.get("aria-hidden") or "").casefold()!="true"):
            if len(self.blocks)>=MAX_BLOCKS or self.active:
                self.invalid=True
            self.active=True
            self.buffer=[]
            self.size=0
        super().handle_starttag(tag,attrs)

    def handle_data(self, data):
        if self.active:
            self.size+=len(data.encode("utf-8"))
            if self.size>MAX_JSON_BYTES:
                self.invalid=True
            elif not self.invalid:
                self.buffer.append(data)
        super().handle_data(data)

    def handle_endtag(self, tag):
        if tag=="script" and self.active:
            if not self.invalid:
                self.blocks.append("".join(self.buffer))
            self.active=False
            self.buffer=[]
        super().handle_endtag(tag)


def no_duplicate_keys(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key]=value
    return result


def reject_constant(_):
    raise ValueError("invalid_json_constant")


def origin(url):
    try:
        p=urlsplit(url)
        if (p.scheme not in {"http","https"} or not p.hostname or p.username is not None
                or p.password is not None or p.query or p.fragment):
            return None
        port=p.port if p.port is not None else (443 if p.scheme=="https" else 80)
        if port!=(443 if p.scheme=="https" else 80):
            return None
        return p.scheme,p.hostname.casefold().rstrip("."),port
    except (ValueError,TypeError,AttributeError):
        return None


def root_organization(node, expected_origin):
    if not isinstance(node,dict):
        return False
    types=node.get("@type")
    types=[types] if isinstance(types,str) else types
    if (not isinstance(types,list) or not types or
            not all(isinstance(t,str) and t in TYPES for t in types)):
        return False
    url=node.get("url")
    if not isinstance(url,str) or origin(url)!=expected_origin:
        return False
    return urlsplit(url).path in {"","/"}


def labels(nodes):
    names=set()
    for node in nodes:
        name=node.get("name")
        legal=node.get("legalName",name)
        if (not isinstance(name,str) or not isinstance(legal,str)
                or len(name)>200 or len(legal)>200):
            return None
        brand,registered=_brand_name(name),_brand_name(legal)
        if (not brand or not registered or not identity_words_match(brand,brand)
                or not identity_words_match(registered,registered)):
            return None
        names.add((brand,registered))
    return names


def corroborated_labels(html, page, website):
    """Parse each captured page once; return only internally bound labels."""
    if not isinstance(html,str) or len(html)>1_000_000:
        return frozenset()
    expected=origin(website)
    if expected is None:
        return frozenset()
    parser=OrganizationHTML()
    try:
        parser.feed(html)
        parser.close()
        if parser.invalid or parser.active:
            return frozenset()
        candidates=[]
        for block in parser.blocks:
            value=json.loads(block,object_pairs_hook=no_duplicate_keys,parse_constant=reject_constant)
            roots=value if isinstance(value,list) else [value]
            if len(roots)>32:
                return frozenset()
            for root in roots:
                if not isinstance(root,dict):
                    continue
                context=root.get("@context")
                if not isinstance(context,str) or context not in CONTEXTS:
                    continue
                graph=root.get("@graph",[])
                if not isinstance(graph,list) or len(graph)>64:
                    return frozenset()
                # Only the root node and its direct @graph nodes. No nested
                # offers, reviews, person, publisher or agency traversals.
                for node in [root]+graph:
                    if isinstance(node,dict) and "@context" in node:
                        own_context=node["@context"]
                        if not isinstance(own_context,str) or own_context not in CONTEXTS:
                            continue
                    if root_organization(node,expected):
                        candidates.append(node)
                        if len(candidates)>24:
                            return frozenset()
        names=labels(candidates)
        if names is None or len(names)!=1:
            return frozenset()
        brand,registered=next(iter(names))
        # Require two separate, explicit brand declarations. They are still
        # self-declared and not independent legal proof. No fuzzy match.
        sites={_brand_name(v) for v in getattr(page,"site_names",[])}
        logos={_brand_name(v,logo=True) for v in getattr(page,"logo_names",[])}
        if (sites and sites!={brand}) or (logos and logos!={brand}):
            return frozenset()
        text=identity_text_without_contacts(" ".join(page.texts))
        visible_phrase=(" "+brand+" ") in (" "+_brand_name(text)+" ")
        supported = ((sites=={brand} and logos=={brand})
                     or (visible_phrase and (sites=={brand} or logos=={brand})))
        return frozenset({brand,registered}) if supported else frozenset()
    except (ValueError,TypeError,AssertionError,RecursionError,UnicodeError):
        return frozenset()


def matches_labels(labels, company):
    target = _brand_name(company)
    return bool(target and target in labels and identity_words_match(target,target))


def organization_signal(html, page, record):
    return matches_labels(corroborated_labels(html,page,record.get("website")),record.get("company"))
