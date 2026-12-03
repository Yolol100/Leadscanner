"""Public, explicitly CC-BY advertised POI API; evaluation only, no prospect input.

At most five public POIs; count syntactically usable external IDs only.
An external ID is secondary evidence and never current primary profile proof.
No API key, billing, retries, redirects, private register, or body logging.
"""
import http.client
import json
import os
import re

BRANCH = "refs/heads/probe/profile-presence-exa-20261204"

def main():
    if (os.getenv("GITHUB_EVENT_NAME") != "push" or os.getenv("GITHUB_REF") != BRANCH
            or os.getenv("GITHUB_RUN_ATTEMPT") != "1"):
        print("TRAVELTYPE_OPEN_DATA=BLOCKED environment")
        return 1
    conn = http.client.HTTPSConnection("traveltype.app", timeout=20)
    try:
        conn.request("GET", "/api/public/pois/search?city=amsterdam&limit=5",
                     headers={"Accept":"application/json", "User-Agent":"WebactueelSourceEvaluation/1.0"})
        response = conn.getresponse()
        if response.status != 200:
            print(f"TRAVELTYPE_OPEN_DATA=BLOCKED http_status={response.status} requests=1")
            return 1
        raw = response.read(262145)
        if len(raw) > 262144:
            raise ValueError("body_limit")
        data = json.loads(raw)
        rows = data.get("pois") if isinstance(data, dict) else None
        if not isinstance(rows, list) or len(rows) > 5 or any(not isinstance(r, dict) for r in rows):
            raise ValueError("unexpected_shape")
        count = sum(isinstance(r.get("google_place_id"), str)
                    and re.fullmatch(r"[A-Za-z0-9_-]{10,300}", r["google_place_id"]) is not None
                    for r in rows)
        print(f"TRAVELTYPE_OPEN_DATA=COMPLETE rows={len(rows)} google_id_hints={count} "
              "verified_profiles=0 requests=1 paid_calls=0 private_writes=0")
        return 0
    except Exception as exc:
        print("TRAVELTYPE_OPEN_DATA=BLOCKED error_type=" + type(exc).__name__)
        return 1
    finally:
        conn.close()

if __name__ == "__main__":
    raise SystemExit(main())
