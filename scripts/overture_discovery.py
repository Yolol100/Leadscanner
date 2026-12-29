from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
import math
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin, urlparse

import requests

from target_scope import (DEFAULT_LEAD_KEYWORDS, ONLINE_LEAD_KEYWORDS, LEGACY_ONLINE_FIRST_KEYWORDS, default_primary_scope,
                          is_blocked_place, is_foreign_country_hint, lead_priority,
                          is_profile_keyword, primary_scope_allows, profile_category_terms,
                          requested_category_terms)
from url_safety import is_public_http_url
from overture_website_references import CurrentReferences, release_pair, older_conflicts, HISTORY_TIMEOUT

PDOK_FREE_URL = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/free"
DEFAULT_RADIUS_KM = 8.0
DEFAULT_TIMEOUT_SECONDS = 15
MAX_RESULTS = 5000
MAX_PROBE_WORKERS = 8

DUTCH_OVERTURE_CATEGORY_ALIASES = {
    "winkel": ("store", "shop", "retail"),
    "praktijk": ("clinic", "medical practice", "therapist", "physician", "psychologist"),
    "restaurant": ("restaurant", "eatery"),
    "garage": ("auto repair", "car repair", "vehicle repair", "auto mechanic", "mechanic"),
    "bouwbedrijf": ("construction company", "general contractor", "builder"),
    "installatiebedrijf": ("plumber", "electrician", "hvac", "heating", "air conditioning"),
    "kapsalon": ("hair salon", "hairdresser", "barber shop"),
    "fysiotherapie": ("physical therapy", "physical therapist", "physiotherapy", "physiotherapist"),
    "tandarts": ("dentist", "dental clinic", "dental practice"),
    "fietsenwinkel": ("bicycle store", "bike shop", "bicycle shop", "bicycle repair", "bike repair"),
    "bloemist": ("florist", "flower shop"),
    "opticien": ("optician", "optometrist", "eyewear store"),
    "juwelier": ("jeweler", "jewellery store", "jewelry store"),
    "kinderopvang": ("childcare", "daycare", "nursery", "kindergarten"),
    "bakkerij": ("bakery",),
    "slagerij": ("butcher", "butcher shop"),
    "sportschool": ("gym", "fitness center", "fitness centre"),
    "makelaar": ("real estate agent", "real estate agency"),
    "dierenarts": ("veterinarian", "veterinary clinic", "animal hospital"),
    "schoonheidssalon": ("beauty salon", "beautician", "nail salon"),
}


def _normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text).strip().casefold()


def _valid_http_url(value: str) -> bool:
    try:
        parsed = urlparse(str(value or "").strip())
    except Exception:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _flatten_text(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (int, float, bool)):
        return [str(value)]
    if isinstance(value, dict):
        out: list[str] = []
        for item in value.values():
            out.extend(_flatten_text(item))
        return out
    if isinstance(value, (list, tuple, set)):
        out: list[str] = []
        for item in value:
            out.extend(_flatten_text(item))
        return out
    return [str(value)]


def _first_text(value) -> str | None:
    for item in _flatten_text(value):
        text = str(item).strip()
        if text:
            return text
    return None


EMAIL_RE = re.compile(r"(?<![A-Z0-9._%+-])([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,63})(?![A-Z0-9._%+-])", re.I)


def _email_candidates(properties: dict) -> list[dict]:
    found: list[dict] = []
    seen: set[str] = set()
    for item in _flatten_text(properties.get("emails")):
        for match in EMAIL_RE.findall(str(item or "")):
            email = match.strip().lower().strip(".,;:()[]<>")
            if email and email not in seen:
                seen.add(email)
                found.append({"email": email, "source": "overture"})
    return found


def _website_hint(properties: dict) -> str | None:
    websites = properties.get("websites")
    if isinstance(websites, str):
        return websites.strip() if _valid_http_url(websites) else None
    if isinstance(websites, list):
        for item in websites:
            if isinstance(item, str) and _valid_http_url(item):
                return item.strip()
            if isinstance(item, dict):
                for key in ("url", "value", "website"):
                    value = item.get(key)
                    if isinstance(value, str) and _valid_http_url(value):
                        return value.strip()
    return None


def _primary_name(properties: dict) -> str | None:
    names = properties.get("names")
    if isinstance(names, dict):
        primary = names.get("primary")
        if isinstance(primary, str) and primary.strip():
            return primary.strip()
    return _first_text(names)


def _category_conflict(properties: dict) -> bool:
    """Two explicitly mapped but different canonical branches are ambiguous."""
    from verify_official_lead import category
    basic = properties.get("basic_category")
    taxonomy = properties.get("taxonomy")
    primary = taxonomy.get("primary") if isinstance(taxonomy, dict) else None
    if not isinstance(basic, str) or not isinstance(primary, str):
        return False
    a, b = category({"category_hint": basic}), category({"category_hint": primary})
    return bool(a and b and a[1] != b[1])


def _category_hint(properties: dict) -> str | None:
    # Preserve existing mapped basic categories; an unmapped umbrella may
    # conceal a specific, already supported primary category. Never infer
    # a leaf from an alternate or arbitrary hierarchy item.
    from verify_official_lead import category
    if _category_conflict(properties):
        return None
    basic = _first_text(properties.get("basic_category"))
    taxonomy = properties.get("taxonomy")
    primary = taxonomy.get("primary") if isinstance(taxonomy, dict) else None
    primary = primary.strip() if isinstance(primary, str) else None
    if basic:
        if not category({"category_hint": basic}) and primary and category({"category_hint": primary}):
            return primary
        return basic
    if primary:
        return primary
    legacy = properties.get("categories")
    value = legacy.get("primary") if isinstance(legacy, dict) else None
    return value.strip() if isinstance(value, str) and value.strip() else None


def _parse_point_wkt(value: str) -> tuple[float, float]:
    match = re.fullmatch(
        r"\s*POINT\s*\(\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*\)\s*",
        str(value or ""),
        flags=re.IGNORECASE,
    )
    if not match:
        raise ValueError("PDOK centroide_ll is not a POINT WKT")
    return float(match.group(1)), float(match.group(2))


def resolve_region_center(
    region: str,
    *,
    session=requests,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict:
    region = str(region or "").strip()
    if not region:
        raise ValueError("region is required")

    headers = {"User-Agent": "LeadscannerDiscovery/1.1 (+https://andrewbaeten.nl)"}
    fields = "id,weergavenaam,type,centroide_ll"

    for object_type in ("woonplaats", "gemeente"):
        response = session.get(
            PDOK_FREE_URL,
            params={
                "q": region,
                "fq": f"type:{object_type}",
                "fl": fields,
                "rows": 1,
                "wt": "json",
            },
            headers=headers,
            timeout=timeout,
        )
        response.raise_for_status()
        docs = response.json().get("response", {}).get("docs", [])
        if not docs:
            continue
        doc = docs[0]
        lon, lat = _parse_point_wkt(doc.get("centroide_ll", ""))
        return {
            "query": region,
            "resolved_name": str(doc.get("weergavenaam") or region),
            "resolved_type": str(doc.get("type") or object_type),
            "pdok_id": str(doc.get("id") or ""),
            "lon": lon,
            "lat": lat,
            "source": "PDOK Locatieserver",
            "authentication": "none",
        }

    raise RuntimeError(f"PDOK could not resolve region: {region}")


def bbox_from_center(lon: float, lat: float, radius_km: float) -> tuple[float, float, float, float]:
    if not 0.5 <= radius_km <= 50:
        raise ValueError("radius_km must be between 0.5 and 50")
    lat_delta = radius_km / 110.574
    cos_lat = max(math.cos(math.radians(lat)), 0.2)
    lon_delta = radius_km / (111.320 * cos_lat)
    return (
        round(lon - lon_delta, 6),
        round(lat - lat_delta, 6),
        round(lon + lon_delta, 6),
        round(lat + lat_delta, 6),
    )


def parse_bbox(value: str) -> tuple[float, float, float, float]:
    parts = [part.strip() for part in str(value or "").split(",")]
    if len(parts) != 4:
        raise ValueError("bbox must be west,south,east,north")
    west, south, east, north = [float(part) for part in parts]
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("bbox coordinates are invalid")
    return west, south, east, north


def download_overture_places(
    bbox: tuple[float, float, float, float],
    output_path: Path,
    *,
    runner=subprocess.run,
    release: str | None = None,
    timeout_seconds: int = 300,
    allow_empty_fallback: bool = True,
) -> None:
    if release is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\d+", release):
        raise ValueError("invalid_overture_release")
    executable = shutil.which("overturemaps")
    if not executable:
        raise RuntimeError("overturemaps CLI is not installed; install requirements-cold.txt")

    bbox_arg = ",".join(str(value) for value in bbox)

    def run_download(*, no_stac: bool):
        args = [executable, "download"]
        if release is not None:
            args.extend(["--release", release])
        if no_stac:
            args.append("--no-stac")
        args.extend(
            [
                "--bbox",
                bbox_arg,
                "-f",
                "geojsonseq",
                "--type",
                "place",
                "-o",
                str(output_path),
            ]
        )
        return runner(
            args,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )

    result = run_download(no_stac=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "unknown overturemaps failure").strip()
        raise RuntimeError(f"overturemaps download failed: {detail[-1000:]}")
    if not output_path.exists():
        output_path.touch()

    if output_path.stat().st_size == 0 and allow_empty_fallback:
        fallback = run_download(no_stac=True)
        if fallback.returncode != 0:
            detail = (fallback.stderr or fallback.stdout or "unknown overturemaps no-stac failure").strip()
            raise RuntimeError(f"overturemaps no-stac fallback failed: {detail[-1000:]}")
        if not output_path.exists():
            output_path.touch()


def _taxonomy_core(properties: dict) -> list[str]:
    taxonomy = properties.get("taxonomy")
    legacy_categories = properties.get("categories")
    values = [properties.get("basic_category")]
    if isinstance(taxonomy, dict):
        values.append(taxonomy.get("primary"))
        hierarchy = taxonomy.get("hierarchy")
        if isinstance(hierarchy, list):
            values.extend(hierarchy)
    if isinstance(legacy_categories, dict):
        values.append(legacy_categories.get("primary"))
    return [str(value) for value in values if value not in (None, "")]


def _category_terms(keyword: str) -> tuple[str, ...]:
    normalized = _normalize(keyword).replace("_", " ")
    if is_profile_keyword(normalized):
        return profile_category_terms()
    scoped = requested_category_terms(normalized)
    if scoped:
        return scoped
    aliases = DUTCH_OVERTURE_CATEGORY_ALIASES.get(normalized)
    if aliases:
        return tuple(_normalize(value).replace("_", " ") for value in aliases)
    return (normalized,) if normalized else ()


def _matches_keywords(properties: dict, keywords: list[str]) -> bool:
    """High-precision discovery filter for Overture Places schema v2.

    Match the literal user keyword against the primary place name. For category
    matching, use only basic_category plus taxonomy.primary/hierarchy, with a small
    explicit Dutch-to-Overture alias map. Taxonomy alternates and brand fields stay
    excluded so product side-lines do not silently broaden discovery.
    """
    if not keywords:
        return True

    name_haystack = _normalize(_primary_name(properties) or "").replace("_", " ")
    taxonomy_haystack = _normalize(" ".join(_taxonomy_core(properties))).replace("_", " ")
    allow_online = (any(_normalize(word) in ONLINE_LEAD_KEYWORDS for word in keywords)
                    and lead_priority({"category_hint": _category_hint(properties)}) == 0)
    if is_blocked_place(name_haystack, taxonomy_haystack, allow_online=allow_online):
        return False

    for keyword in keywords:
        literal = _normalize(keyword).replace("_", " ")
        if literal == "bouwbedrijf":
            # Keep agricultural compounds out, but retain explicit construction
            # specialties such as afbouw, staalbouw, steigerbouw and wegenbouw.
            # Entire word boundaries are required for each accepted noun.
            if re.search(
                r"(?<![a-z0-9])(?:bouwbedrijf|afbouwbedrijf|staalbouwbedrijf|"
                r"steigerbouwbedrijf|wegenbouwbedrijf)(?![a-z0-9])",
                name_haystack,
            ):
                return True
        elif literal and literal in name_haystack:
            if literal == "garage" and "parking" in taxonomy_haystack:
                continue
            return True

        terms = _category_terms(keyword)
        if literal == "garage" and "parking" in taxonomy_haystack:
            continue
        if any(term and term in taxonomy_haystack for term in terms):
            return True
    return False


def inspect_download(path: Path) -> dict:
    feature_count = 0
    website_feature_count = 0
    sample_property_keys: list[str] = []
    sample_basic_category = None
    sample_legacy_primary = None
    sample_taxonomy_primary = None

    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.lstrip("\x1e").strip()
            if not line:
                continue
            feature_count += 1
            feature = json.loads(line)
            properties = feature.get("properties") or {}
            if _website_hint(properties):
                website_feature_count += 1
            if not sample_property_keys:
                sample_property_keys = sorted(str(key) for key in properties.keys())
                sample_basic_category = properties.get("basic_category")
                legacy = properties.get("categories")
                if isinstance(legacy, dict):
                    sample_legacy_primary = legacy.get("primary")
                taxonomy = properties.get("taxonomy")
                if isinstance(taxonomy, dict):
                    sample_taxonomy_primary = taxonomy.get("primary")

    return {
        "feature_count": feature_count,
        "website_feature_count": website_feature_count,
        "file_size_bytes": path.stat().st_size if path.exists() else 0,
        "sample_property_keys": sample_property_keys,
        "sample_basic_category": sample_basic_category,
        "sample_legacy_primary": sample_legacy_primary,
        "sample_taxonomy_primary": sample_taxonomy_primary,
    }


def read_candidates(
    path: Path,
    *,
    keywords: list[str],
    max_results: int,
    require_website: bool,
    diagnostics: dict | None = None,
    no_website_first: bool = False,
    website_not_listed: list | None = None,
    strict_default_scope: bool = False,
) -> list[dict]:
    if not 1 <= max_results <= MAX_RESULTS:
        raise ValueError(f"max_results must be 1-{MAX_RESULTS}")

    if website_not_listed is not None and not require_website:
        raise ValueError("website_hint_collection_requires_verified_stream")
    allowed = default_primary_scope(keywords) if strict_default_scope else None
    if strict_default_scope and (not require_website or allowed is None):
        raise ValueError("strict_default_scope_requires_default_verified_stream")
    candidates: list[dict] = []
    missing_sites = []
    listed_ids = set()
    references = CurrentReferences() if website_not_listed is not None else None
    # Collect download diagnostics during the same JSON decode pass as the
    # candidate filter. This avoids parsing every Overture feature twice.
    feature_count = website_feature_count = 0
    sample_property_keys: list[str] = []
    sample_basic_category = sample_legacy_primary = sample_taxonomy_primary = None
    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.lstrip("\x1e").strip()
            if not line:
                continue
            feature = json.loads(line)
            properties = feature.get("properties") or {}
            if website_not_listed is not None and properties.get("websites") not in (None, []):
                place_id = str(feature.get("id") or properties.get("id") or "").strip()
                if place_id:
                    listed_ids.add(place_id)
            if diagnostics is not None:
                feature_count += 1
                website_for_diagnostics = _website_hint(properties)
                website_feature_count += bool(website_for_diagnostics)
                if not sample_property_keys:
                    sample_property_keys = sorted(str(key) for key in properties.keys())
                    sample_basic_category = properties.get("basic_category")
                    legacy = properties.get("categories")
                    sample_legacy_primary = legacy.get("primary") if isinstance(legacy, dict) else None
                    taxonomy = properties.get("taxonomy")
                    sample_taxonomy_primary = taxonomy.get("primary") if isinstance(taxonomy, dict) else None
            if references is not None:
                references.observe(
                    feature, _primary_name(properties),
                    missing=properties.get("websites") in (None, []),
                    listed=bool(_website_hint(properties))
                    and "closed" not in _normalize(properties.get("operating_status")))

            if not _matches_keywords(properties, keywords):
                continue

            status = _normalize(properties.get("operating_status"))
            if "closed" in status:
                continue

            website = (website_for_diagnostics if diagnostics is not None
                       else _website_hint(properties))
            if require_website and not website:
                # A malformed nonempty website field is not a missing website.
                # Do not turn parser/schema problems into commercial hints.
                if (website_not_listed is None or
                        properties.get("websites") not in (None, [])):
                    continue

            geometry = feature.get("geometry") or {}
            coords = geometry.get("coordinates") or []
            lon = coords[0] if len(coords) >= 2 else None
            lat = coords[1] if len(coords) >= 2 else None
            confidence = properties.get("confidence")
            try:
                confidence_value = float(confidence) if confidence is not None else None
            except (TypeError, ValueError):
                confidence_value = None

            addresses = properties.get("addresses")
            primary_address = next(
                (v for v in addresses if isinstance(v, dict)), {}
            ) if isinstance(addresses, list) else {}
            country_hint = str(primary_address.get("country") or "").strip().upper()
            # Border-region bboxes may include Belgian or German businesses.
            # Reject a non-Dutch country before constructing a candidate.
            if is_foreign_country_hint(country_hint):
                continue
            output = missing_sites if require_website and not website else candidates
            output.append(
                {
                    "overture_id": str(feature.get("id") or properties.get("id") or "").strip(),
                    "country_hint": country_hint,
                    "locality_hint": str(primary_address.get("locality") or "").strip(),
                    "postcode_hint": str(primary_address.get("postcode") or "").strip(),
                    "name_hint": _primary_name(properties),
                    "category_hint": _category_hint(properties),
                    "category_conflict": _category_conflict(properties),
                    "website_hint": website,
                    "longitude": lon,
                    "latitude": lat,
                    "confidence": confidence_value,
                    "discovery_email_candidates": _email_candidates(properties),
                    "identity_status": "needs_leads_verification",
                }
            )

    if diagnostics is not None:
        diagnostics.update({
            "feature_count": feature_count,
            "website_feature_count": website_feature_count,
            "file_size_bytes": path.stat().st_size if path.exists() else 0,
            "sample_property_keys": sample_property_keys,
            "sample_basic_category": sample_basic_category,
            "sample_legacy_primary": sample_legacy_primary,
            "sample_taxonomy_primary": sample_taxonomy_primary,
        })

    if website_not_listed is not None:
        # A conflicting listed or malformed field for the same source ID
        # cannot be treated as missing. Keep the normal stream unchanged.
        eligible = [] if references.blocked else [
            row for row in missing_sites if row['overture_id'] not in listed_ids
            and not references.conflicts(row)]
        if diagnostics is not None:
            diagnostics.update({
                "website_reference_current_status": "BLOCKED" if references.blocked else "COMPLETE",
                "website_reference_current_excluded": len(missing_sites) - len(eligible),
            })
        website_not_listed.extend(_bounded_candidates(
            eligible, max_results, True, allowed_primary_categories=allowed))
    return _bounded_candidates(
        candidates, max_results, no_website_first, allowed_primary_categories=allowed)


def _bounded_candidates(candidates, max_results, no_website_first, *,
                        allowed_primary_categories=None):
    candidates.sort(
        key=lambda item: (
            (item["website_hint"] is not None if no_website_first
             else item["website_hint"] is None),
            -(item["confidence"] if item["confidence"] is not None else -1.0),
            _normalize(item["name_hint"]),
            item["overture_id"],
        )
    )

    priority = (allowed_primary_categories is not None and
                allowed_primary_categories == default_primary_scope(LEGACY_ONLINE_FIRST_KEYWORDS))
    deduplicated: list[dict] = []
    seen: set[tuple] = set()
    for item in candidates:
        overture_id = str(item.get("overture_id") or "").strip()
        key = (
            ("overture_id", overture_id)
            if overture_id
            else (
                "fallback",
                _normalize(item.get("name_hint")),
                _normalize(item.get("website_hint")),
                item.get("longitude"),
                item.get("latitude"),
            )
        )
        if key in seen:
            continue
        seen.add(key)
        # Keep the same winning representative for each source ID. Only rows
        # passing the existing strict primary-sector gate consume the window.
        # Do not promote an alternate duplicate of a rejected representative.
        if not primary_scope_allows(item, allowed_primary_categories):
            continue
        deduplicated.append(item)
        if not priority and len(deduplicated) >= max_results:
            break
    # Resolve source duplicates first; priority never changes their representative.
    if priority:
        deduplicated.sort(key=lead_priority)
    return deduplicated[:max_results]


def probe_website(
    url: str,
    *,
    session=requests,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict:
    if not is_public_http_url(url):
        return {
            "status": "blocked_non_public_url",
            "final_url": None,
            "http_status": None,
            "detail": "non_public_url",
        }

    current = url
    status_code = None
    final_url = url
    try:
        for _ in range(5):
            if not is_public_http_url(current):
                return {
                    "status": "blocked_non_public_url",
                    "final_url": None,
                    "http_status": status_code,
                    "detail": "redirected_to_non_public_url",
                }
            response = session.get(
                current,
                allow_redirects=False,
                timeout=timeout,
                stream=True,
                headers={"User-Agent": "LeadscannerDiscovery/1.1 (+https://andrewbaeten.nl)"},
            )
            try:
                status_code = int(response.status_code)
                final_url = str(response.url or current).strip()
                if not is_public_http_url(final_url):
                    return {
                        "status": "blocked_non_public_url",
                        "final_url": None,
                        "http_status": status_code,
                        "detail": "redirected_to_non_public_url",
                    }
                if status_code in {301, 302, 303, 307, 308}:
                    location = str((getattr(response, "headers", {}) or {}).get("location") or "").strip()
                    if not location:
                        break
                    next_url = urljoin(final_url, location)
                    if not is_public_http_url(next_url):
                        return {
                            "status": "blocked_non_public_url",
                            "final_url": None,
                            "http_status": status_code,
                            "detail": "redirected_to_non_public_url",
                        }
                    current = next_url
                    continue
                break
            finally:
                response.close()
        else:
            return {
                "status": "unreachable",
                "final_url": None,
                "http_status": status_code,
                "detail": "too_many_redirects",
            }
    except requests.RequestException as exc:
        return {
            "status": "unreachable",
            "final_url": None,
            "http_status": None,
            "detail": type(exc).__name__,
        }

    if status_code is not None and 200 <= status_code < 400 and _valid_http_url(final_url):
        return {
            "status": "reachable_needs_leads_identity_verification",
            "final_url": final_url,
            "http_status": status_code,
            "detail": None,
        }
    return {
        "status": "unreachable",
        "final_url": None,
        "http_status": status_code,
        "detail": "non_success_http_status",
    }


def probe_candidates(
    candidates: list[dict],
    *,
    probe=probe_website,
    max_workers: int = MAX_PROBE_WORKERS,
) -> list[dict]:
    if not candidates:
        return []
    if not 1 <= max_workers <= MAX_PROBE_WORKERS:
        raise ValueError(f"max_workers must be 1-{MAX_PROBE_WORKERS}")

    def run(candidate: dict) -> dict:
        website = candidate.get("website_hint")
        if not website:
            return {
                "status": "not_available",
                "final_url": None,
                "http_status": None,
                "detail": None,
            }
        try:
            return probe(website)
        except Exception as exc:
            return {
                "status": "unreachable",
                "final_url": None,
                "http_status": None,
                "detail": f"probe_error:{type(exc).__name__}",
            }

    workers = min(max_workers, len(candidates))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        return list(executor.map(run, candidates))


def discover(
    *,
    region: str | None,
    bbox: str | None,
    radius_km: float,
    keywords: Iterable[str],
    max_results: int,
    require_website: bool,
    probe_websites: bool,
    no_website_first: bool = False,
    include_website_hints: bool = False,
    strict_default_scope: bool = False,
) -> dict:
    if include_website_hints and not require_website:
        raise ValueError("website_hint_collection_requires_verified_stream")
    missing_sites = [] if include_website_hints else None
    clean_keywords = [str(value).strip() for value in keywords if str(value).strip()]

    if bbox:
        resolved_region = None
        resolved_bbox = parse_bbox(bbox)
    else:
        if not region:
            raise ValueError("provide either --region or --bbox")
        resolved_region = resolve_region_center(region)
        resolved_bbox = bbox_from_center(
            resolved_region["lon"],
            resolved_region["lat"],
            radius_km,
        )

    with tempfile.TemporaryDirectory(prefix="leadscanner-overture-") as tmpdir:
        data_path = Path(tmpdir) / "places.geojsonseq"
        current_release = previous_release = None
        if include_website_hints:
            try:
                from overturemaps.core import get_available_releases
                current_release, previous_release = release_pair(*get_available_releases())
            except Exception:
                # Optional hints must not break verified discovery. No old-source
                # assumption, and no unreviewed hint collection on catalog failure.
                current_release = previous_release = None
        download_overture_places(resolved_bbox, data_path,
                                 **({"release": current_release} if current_release else {}))
        download_diagnostics = {}
        candidates = read_candidates(
            data_path,
            keywords=clean_keywords,
            max_results=max_results,
            require_website=require_website,
            diagnostics=download_diagnostics,
            no_website_first=no_website_first,
            **({"strict_default_scope": True} if strict_default_scope else {}),
            **({"website_not_listed": missing_sites} if include_website_hints else {}),
        )
        if include_website_hints:
            crosscheck = "COMPLETE"
            historical_attempts = historical_excluded = 0
            if (not previous_release or
                    download_diagnostics.get("website_reference_current_status") != "COMPLETE"):
                crosscheck = "BLOCKED"
            elif missing_sites:
                try:
                    old_path = Path(tmpdir) / "previous.geojsonseq"
                    historical_attempts = 1
                    download_overture_places(resolved_bbox, old_path,
                                             release=previous_release,
                                             timeout_seconds=HISTORY_TIMEOUT,
                                             allow_empty_fallback=False)
                    retained = older_conflicts(old_path, missing_sites,
                                               primary_name=_primary_name,
                                               website_hint=_website_hint)
                    historical_excluded = len(missing_sites) - len(retained)
                    missing_sites[:] = retained
                except Exception:
                    crosscheck = "BLOCKED"
            if crosscheck == "BLOCKED":
                missing_sites.clear()
            download_diagnostics.update({
                "website_reference_status": crosscheck,
                "website_reference_release": current_release,
                "website_reference_previous_release": previous_release,
                "website_reference_download_attempts": historical_attempts,
                "website_reference_previous_excluded": historical_excluded,
            })
        print(
            "OVERTURE_DOWNLOAD_DIAGNOSTICS "
            f"features={download_diagnostics['feature_count']} "
            f"with_website={download_diagnostics['website_feature_count']} "
            f"bytes={download_diagnostics['file_size_bytes']} "
            f"basic={download_diagnostics['sample_basic_category']!r} "
            f"legacy={download_diagnostics['sample_legacy_primary']!r} "
            f"taxonomy={download_diagnostics['sample_taxonomy_primary']!r}"
        )

    if probe_websites:
        probes = probe_candidates(candidates)
        for candidate, probe_result in zip(candidates, probes):
            candidate["website_probe"] = probe_result

    return {
        "schema_version": "leadscanner-overture-discovery/1.1",
        "source": "Overture Maps Places",
        "source_access": "public cloud GeoParquet via official overturemaps client",
        "authentication": "none",
        "region_resolution": resolved_region,
        "bbox": list(resolved_bbox),
        "radius_km": None if bbox else radius_km,
        "keywords": clean_keywords,
        "download_diagnostics": download_diagnostics,
        "candidate_count": len(candidates),
        "candidates": candidates,
        **({"website_not_listed": missing_sites} if include_website_hints else {}),
        "privacy_and_scope": {
            "email_candidates_emitted": any(
                item.get("discovery_email_candidates") for item in candidates
            ),
            "phones_emitted": False,
            "socials_emitted": False,
            "contact_basis_evaluated": False,
            "draftqueue_write": False,
            "email_send": False,
        },
        "handoff": {
            "owner": "leads",
            "required_next_step": "Open website_hint/final_url directly and verify company + domain identity before any qualification claim.",
            "discovery_data_is_not_prospect_claim_evidence": True,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--region")
    group.add_argument("--bbox", help="west,south,east,north")
    parser.add_argument("--radius-km", type=float, default=DEFAULT_RADIUS_KM)
    parser.add_argument("--keyword", action="append", default=[])
    parser.add_argument("--max-results", type=int, default=20)
    parser.add_argument("--require-website", action="store_true")
    parser.add_argument("--probe-websites", action="store_true")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    result = discover(
        region=args.region,
        bbox=args.bbox,
        radius_km=args.radius_km,
        keywords=args.keyword,
        max_results=args.max_results,
        require_website=args.require_website,
        probe_websites=args.probe_websites,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        "OVERTURE_DISCOVERY=green "
        f"candidates={result['candidate_count']} authentication=none "
        "identity=needs_leads_verification email_candidates=bounded draftqueue_write=false email_send=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
