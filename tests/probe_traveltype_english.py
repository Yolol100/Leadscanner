"""One English-query follow-up because TravelType documents EN canonical.

Fixed aggregate controls only; never recheck Wikidata or the earlier Dutch
queries. No data persistence, profile requests, credentials or new provider.
"""
import json
import os
from probe_open_data_coverage import BRANCH, ProbeError, traveltype

CONTROLS = (
    ("amsterdam", "plumber"),
    ("rotterdam", "hairdresser"),
    ("utrecht", "car repair"),
    ("amsterdam", "restaurant"),
)

def main():
    if (os.getenv("GITHUB_EVENT_NAME") != "push" or os.getenv("GITHUB_REF") != BRANCH
            or os.getenv("GITHUB_RUN_ATTEMPT") != "1"):
        print("TRAVELTYPE_EN_COVERAGE=BLOCKED environment")
        return 1
    completed = 0
    for i, (city, term) in enumerate(CONTROLS, 1):
        try:
            print("TRAVELTYPE_EN_CONTROL="+str(i)+" "+json.dumps(traveltype(city,term),sort_keys=True))
            completed += 1
        except Exception as exc:
            reason = str(exc) if isinstance(exc, ProbeError) else type(exc).__name__
            print("TRAVELTYPE_EN_BLOCKED control="+str(i)+" reason="+reason)
            break
    print(f"TRAVELTYPE_EN_COVERAGE=COMPLETE completed_controls={completed} max_controls=4 "
          "verified_profiles=0 profile_requests=0 paid_calls=0 private_writes=0")
    return 0 if completed==4 else 1

if __name__=="__main__":
    raise SystemExit(main())
