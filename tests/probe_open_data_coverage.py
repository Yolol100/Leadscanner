"""Evaluation-only, four bounded public open-data requests.

No lead names as input, no prospect output, no profile requests, credentials,
billing, redirects, retries, persistence or primary-profile inference.
TravelType records are CC BY 4.0 (credit TravelType); Wikidata statements CC0.
Counts measure this sample only, not population coverage or identity proof.
"""
import http.client
import json
import os
import re
from urllib.parse import urlencode

BRANCH = "refs/heads/probe/profile-presence-exa-20261204"
AGENT = "LeadscannerPublicSourceEvaluation/1.0 (https://github.com/Yolol100/Leadscanner)"
TRADES = (
    ("amsterdam", "loodgieter"),
    ("rotterdam", "kapper"),
    ("utrecht", "autoreparatie"),
)
WD_CONTROLS = ("Q9188", "Q190804", "Q641676")


class ProbeError(Exception):
    pass


def get_json(host, path, accept="application/json"):
    conn = http.client.HTTPSConnection(host, timeout=20)
    try:
        conn.request("GET", path, headers={"Accept": accept, "User-Agent": AGENT})
        response = conn.getresponse()
        if response.status != 200:
            raise ProbeError("http_" + str(response.status))
        raw = response.read(262145)
        if len(raw) > 262144:
            raise ProbeError("response_limit")
        return json.loads(raw)
    finally:
        conn.close()


def nonempty(row, field):
    return isinstance(row.get(field), str) and bool(row[field].strip())


def traveltype(city, term):
    data = get_json("traveltype.app", "/api/public/pois/search?" +
                    urlencode({"city": city, "q": term, "limit": 5, "lang": "en"}))
    rows = data.get("pois") if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) > 5 or any(not isinstance(r, dict) for r in rows):
        raise ProbeError("invalid_rows")
    local = [r for r in rows if r.get("country_iso2") == "NL" and r.get("city_slug") == city]
    ids = [r for r in local if isinstance(r.get("google_place_id"), str)
           and re.fullmatch(r"[A-Za-z0-9_-]{10,300}", r["google_place_id"])]
    # Count field availability, never equate fuzzy search to an exact branch.
    addresses = sum(any(nonempty(r,k) for k in ("address","street_address","formatted_address"))
                    for r in ids)
    postcodes = sum(any(isinstance(r.get(k),str) and re.fullmatch(
                    r"[1-9]\d{3}\s?[A-Za-z]{2}",r[k].strip())
                    for k in ("postcode","postal_code","zip_code")) for r in ids)
    both = sum(any(nonempty(r,k) for k in ("address","street_address","formatted_address"))
               and any(isinstance(r.get(k),str) and re.fullmatch(
                    r"[1-9]\d{3}\s?[A-Za-z]{2}",r[k].strip())
                    for k in ("postcode","postal_code","zip_code")) for r in ids)
    return {"returned":len(rows), "nl_city_match":len(local), "google_id_hints":len(ids),
            "address_field_present":addresses,"postcode_field_present":postcodes,
            "both_branch_fields_present":both, "verified_profiles":0}


def wikidata():
    # Fixed public institutional controls; no broad entity scan.
    query = ("SELECT ?item ?cid WHERE { VALUES ?item { " +
             " ".join("wd:" + q for q in WD_CONTROLS) +
             " } ?item wdt:P3749 ?cid . } LIMIT 10")
    data = get_json("query.wikidata.org", "/sparql?" +
                    urlencode({"query": query,"format":"json"}),
                    "application/sparql-results+json")
    rows = data.get("results",{}).get("bindings") if isinstance(data,dict) else None
    if not isinstance(rows,list) or len(rows)>10:
        raise ProbeError("invalid_bindings")
    ids = set()
    for row in rows:
        if not isinstance(row,dict):
            raise ProbeError("invalid_binding")
        item = row.get("item",{}).get("value")
        cid = row.get("cid",{}).get("value")
        if item not in {"http://www.wikidata.org/entity/"+q for q in WD_CONTROLS}:
            raise ProbeError("out_of_scope")
        if isinstance(cid,str) and re.fullmatch(r"\d{14,20}",cid):
            ids.add(item.rsplit("/",1)[-1])
    return {"controls":len(WD_CONTROLS), "positive_control_has_id":int("Q9188" in ids),
            "nl_controls":2, "nl_id_hints":sum(q in ids for q in WD_CONTROLS[1:]),
            "verified_profiles":0}


def main():
    if (os.getenv("GITHUB_EVENT_NAME")!="push" or os.getenv("GITHUB_REF")!=BRANCH
            or os.getenv("GITHUB_RUN_ATTEMPT")!="1"):
        print("OPEN_DATA_COVERAGE=BLOCKED environment")
        return 1
    completed = 0
    # A blocked source stops its own requests; independent source still runs.
    for i,(city,term) in enumerate(TRADES,1):
        try:
            result=traveltype(city,term)
            print("TRAVELTYPE_TRADE_CONTROL="+str(i)+" "+json.dumps(result,sort_keys=True))
            completed+=1
        except Exception as exc:
            reason=str(exc) if isinstance(exc,ProbeError) else type(exc).__name__
            print("TRAVELTYPE_TRADE_BLOCKED control="+str(i)+" reason="+reason)
            break
    try:
        result=wikidata()
        print("WIKIDATA_CID_CONTROL="+json.dumps(result,sort_keys=True))
        completed+=1
    except Exception as exc:
        reason=str(exc) if isinstance(exc,ProbeError) else type(exc).__name__
        print("WIKIDATA_CID_BLOCKED reason="+reason)
    print(f"OPEN_DATA_COVERAGE=COMPLETE completed_controls={completed} max_controls=4 "
          "verified_profiles=0 profile_requests=0 paid_calls=0 private_writes=0")
    return 0 if completed==4 else 1


if __name__=="__main__":
    raise SystemExit(main())
