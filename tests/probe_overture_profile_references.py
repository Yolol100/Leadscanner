"""Read-only aggregate evaluation of existing Overture Places fields.

One fixed 1-km public region, official existing client, no lead identifiers
or register access, no profile visits. Source links are hints, not evidence
that a profile currently exists. Data licensed by Overture providers:
https://docs.overturemaps.org/attribution/
"""
import contextlib
import io
import json
import os
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from overture_discovery import bbox_from_center, download_overture_places

BRANCH = "refs/heads/probe/profile-presence-exa-20261204"
GOOGLE_HOSTS = {"google.com","www.google.com","google.nl","www.google.nl",
                "maps.google.com","maps.google.nl","maps.app.goo.gl","g.page",
                "search.google.com","business.google.com"}
GOOGLE_SOURCES = {"google","google maps","google-maps","google_maps",
                  "google business profile","google-business-profile","google_business_profile"}
CHATGPT_SOURCES = {"openai","chatgpt","businesses in chatgpt","chatgpt business profile"}

def refs(properties):
    result = set()
    for field in ("socials","websites"):
        values = properties.get(field)
        if not isinstance(values,list):
            continue
        for url in values:
            if (not isinstance(url,str) or not 1 <= len(url) <= 2048
                    or any(ord(c)<33 or ord(c)==127 for c in url) or "\\" in url):
                continue
            try:
                p=urlsplit(url)
                if (p.scheme not in {"http","https"} or p.username is not None
                        or p.password is not None or p.port not in (None,80,443)):
                    continue
                host=p.hostname
            except ValueError:
                continue
            if host in GOOGLE_HOSTS and (host in {"maps.google.com","maps.google.nl",
                    "maps.app.goo.gl","g.page","business.google.com"}
                    or p.path.startswith("/maps") or p.path.startswith("/local/")):
                result.add("google_reference")
            if host in {"chatgpt.com","www.chatgpt.com"}:
                result.add("chatgpt_domain_reference")
    sources=properties.get("sources")
    for source in sources if isinstance(sources,list) else []:
        if not isinstance(source,dict):
            continue
        vals={source[k].strip().lower() for k in ("dataset","provider")
              if isinstance(source.get(k),str)}
        if vals & GOOGLE_SOURCES:
            result.add("google_source_label")
        if vals & CHATGPT_SOURCES:
            result.add("chatgpt_source_label")
    return result

def main():
    if (os.getenv("GITHUB_EVENT_NAME")!="push" or os.getenv("GITHUB_REF")!=BRANCH
            or os.getenv("GITHUB_RUN_ATTEMPT")!="1"):
        print("OVERTURE_PROFILE_REFERENCE_PROBE=BLOCKED environment")
        return 1
    counters=Counter()
    try:
        with tempfile.TemporaryDirectory(prefix="overture-profile-probe-") as temp:
            path=Path(temp)/"places.geojsonseq"
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                download_overture_places(bbox_from_center(4.36,52.01,1),path)
            if path.stat().st_size > 40_000_000:
                raise ValueError("sample_limit")
            with path.open(encoding="utf-8") as fh:
                for line in fh:
                    line=line.lstrip("\x1e").strip()
                    if not line:
                        continue
                    feature=json.loads(line)
                    properties=feature.get("properties")
                    if not isinstance(properties,dict):
                        raise ValueError("invalid_feature")
                    addresses=properties.get("addresses")
                    if not isinstance(addresses,list) or not any(
                        isinstance(a,dict) and a.get("country")=="NL" for a in addresses):
                        continue
                    counters["nl_rows"]+=1
                    missing=properties.get("websites") in (None,[])
                    if missing:
                        counters["without_listed_website"]+=1
                    for key in refs(properties):
                        counters[key]+=1
                        if missing:
                            counters[key+"_without_listed_website"]+=1
        for key in ("nl_rows","without_listed_website","google_reference",
                    "chatgpt_domain_reference","google_source_label","chatgpt_source_label"):
            counters.setdefault(key,0)
            if key.endswith(("reference","label")):
                counters.setdefault(key+"_without_listed_website",0)
        print("OVERTURE_PROFILE_REFERENCE_PROBE=COMPLETE "+json.dumps(dict(counters),sort_keys=True)
              +" verified_profiles=0 profile_requests=0 private_writes=0 paid_calls=0")
        return 0 if counters["nl_rows"] else 1
    except Exception as exc:
        print("OVERTURE_PROFILE_REFERENCE_PROBE=BLOCKED error_type="+type(exc).__name__)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
