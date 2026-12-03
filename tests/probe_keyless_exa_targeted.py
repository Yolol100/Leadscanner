"""One bounded targeted search evaluation; no prospect input, profile scraping or persistence."""
import json
import os
from urllib.parse import urlsplit
from probe_keyless_exa import Client, ProbeError, result_urls, BRANCH

CONTROLS = (
    "Rijksmuseum Amsterdam",
    "NEMO Science Museum Amsterdam",
    "Naturalis Leiden",
)
DOMAINS = {
    "google": ["google.com/maps", "google.nl/maps", "maps.app.goo.gl"],
    "chatgpt": ["chatgpt.com"],
}

class Targeted(Client):
    def __init__(self):
        super().__init__()
        self.tool = "web_search_advanced_exa"
        self.path = "/mcp?tools=web_search_advanced_exa"

    def search_fixture(self, company, platform):
        if company not in CONTROLS or platform not in DOMAINS:
            raise ProbeError("nonfixture_query")
        result = self.call("tools/call", {"name": self.tool, "arguments": {
            "query": company + (" Google Maps business listing" if platform == "google"
                               else " ChatGPT official business listing"),
            "includeDomains": DOMAINS[platform],
            "numResults": 5, "textMaxCharacters": 100,
        }})
        if not isinstance(result, dict) or result.get("isError") is True:
            raise ProbeError("tool_error")
        if not isinstance(result.get("structuredContent"), dict):
            content = result.get("content")
            if not isinstance(content, list) or len(content) != 1:
                raise ProbeError("unexpected_result")
            raw = content[0].get("text")
            if raw == "No search results found. Please try a different query or adjust your filters.":
                return []
            try:
                result = {"structuredContent": json.loads(raw)}
            except (TypeError, ValueError):
                raise ProbeError("unexpected_result") from None
        if not isinstance(result["structuredContent"].get("results"), list):
            raise ProbeError("invalid_results")
        return result_urls(result)

def is_platform_hint(platform, p):
    if platform == "google":
        return ((p.hostname in {"google.com", "www.google.com", "google.nl", "www.google.nl"}
                 and p.path.startswith("/maps/place/"))
                or p.hostname == "maps.app.goo.gl")
    # No documented public listing URL pattern: a ChatGPT domain hit is just a hint.
    return p.hostname in {"chatgpt.com", "www.chatgpt.com"}

def main():
    if (os.getenv("GITHUB_EVENT_NAME") != "push" or os.getenv("GITHUB_REF") != BRANCH
            or os.getenv("GITHUB_RUN_ATTEMPT") != "1"):
        print("TARGETED_PROFILE_SEARCH=BLOCKED environment")
        return 1
    totals = {k: {"queries": 0, "hits": 0} for k in DOMAINS}
    try:
        client = Targeted()
        client.initialize()
        for company in CONTROLS:
            for platform in DOMAINS:
                urls = client.search_fixture(company, platform)
                totals[platform]["queries"] += 1
                totals[platform]["hits"] += any(is_platform_hint(platform, p) for p in urls)
        print("TARGETED_PROFILE_SEARCH=COMPLETE " + json.dumps(totals, sort_keys=True)
              + " verified_profiles=0 paid_calls=0 private_writes=0")
        return 0
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ProbeError) else type(exc).__name__
        print("TARGETED_PROFILE_SEARCH=BLOCKED reason=" + reason + " "
              + json.dumps(totals, sort_keys=True) + " verified_profiles=0 paid_calls=0 private_writes=0")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
