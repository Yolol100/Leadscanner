"""Test-only public institutional website evidence; no profile-page requests."""
import os
from collections import Counter
from lead_batch_technical import inspect_site

CONTROLS = ("https://www.rijksmuseum.nl/", "https://www.nemosciencemuseum.nl/",
            "https://www.naturalis.nl/")
BRANCH = "refs/heads/probe/profile-presence-exa-20261204"

def main():
    if (os.getenv("GITHUB_EVENT_NAME") != "push" or os.getenv("GITHUB_REF") != BRANCH
            or os.getenv("GITHUB_RUN_ATTEMPT") != "1"):
        print("FIRST_PARTY_HINT_PROBE=BLOCKED environment")
        return 1
    status_counts = Counter()
    hint_counts = Counter()
    for url in CONTROLS:
        status, facts = inspect_site(url)
        status_counts[status if status in {"BEVESTIGD","NOT_RUN","NIET_VERIFIEERBAAR"} else "UNKNOWN"] += 1
        hint = facts.get("google_map_link_hint")
        hint_counts[hint if hint in {"OBSERVED","NOT_OBSERVED","UNKNOWN"} else "UNKNOWN"] += 1
        if (facts.get("google_business_profile","NOT_RUN") != "NOT_RUN"
                or facts.get("chatgpt_business_profile","NOT_RUN") != "NOT_RUN"):
            print("FIRST_PARTY_HINT_PROBE=FAIL unverified_profile_claim")
            return 1
    print("FIRST_PARTY_HINT_PROBE=COMPLETE checked=3 "
          f"site_confirmed={status_counts['BEVESTIGD']} site_unavailable={3-status_counts['BEVESTIGD']} "
          f"google_map_link_observed={hint_counts['OBSERVED']} "
          f"google_map_link_not_observed={hint_counts['NOT_OBSERVED']} "
          f"google_map_link_unknown={hint_counts['UNKNOWN']} "
          "google_profile_checks=NOT_RUN chatgpt_profile_checks=NOT_RUN "
          "profile_requests=0 paid_calls=0 private_writes=0")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
