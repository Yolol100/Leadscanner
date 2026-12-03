"""One credential-free access check; not a profile lookup or a production adapter.

Official method requires a key/OAuth. No credentials, redirects, retries,
prospect identifiers, response body logging, storage or billable search methods.
A successful response would still be only a place identifier, never profile proof.
"""
import http.client
import json
import os

BRANCH = "refs/heads/probe/profile-presence-exa-20261204"

def main():
    if (os.getenv("GITHUB_EVENT_NAME") != "push" or os.getenv("GITHUB_REF") != BRANCH
            or os.getenv("GITHUB_RUN_ATTEMPT") != "1"):
        print("MAPS_RESOLUTION_ACCESS=BLOCKED environment")
        return 1
    connection = http.client.HTTPSConnection("mapstools.googleapis.com", timeout=20)
    try:
        connection.request("POST", "/v1:resolveNames",
                           json.dumps({"queries":[{"text":"Rijksmuseum Amsterdam"}]}).encode(),
                           headers={"Content-Type":"application/json","Accept":"application/json"})
        response = connection.getresponse()
        status = response.status
        print(f"MAPS_RESOLUTION_ACCESS={'AUTH_REQUIRED' if status in (401,403) else 'UNEXPECTED'} "
              f"http_status={status} requests=1 credentials=0 profile_proof=0 private_writes=0 paid_calls=0")
        return 0 if status in (401,403) else 1
    except Exception as exc:
        print("MAPS_RESOLUTION_ACCESS=BLOCKED error_type="+type(exc).__name__)
        return 1
    finally:
        connection.close()

if __name__ == "__main__":
    raise SystemExit(main())
