"""Evaluation only: three fixed public non-prospect controls, no credentials.

The MCP provider is not released for commercial lead enrichment. No register,
prospect identifiers, result body, external page visits or writes. Do not merge.
"""
import http.client
import json
import os
import re
from time import monotonic
from urllib.parse import urlsplit

HOST = "mcp.exa.ai"
PATH = "/mcp?tools=web_search_exa"
BRANCH = "refs/heads/probe/profile-presence-exa-20261204"
MAX_BYTES = 1_048_576
CONTROLS = (
    ("Rijksmuseum Amsterdam official website and public business listing", "rijksmuseum.nl"),
    ("NEMO Science Museum Amsterdam official website and public business listing", "nemosciencemuseum.nl"),
    ("Naturalis Leiden museum official website and public business listing", "naturalis.nl"),
)


class ProbeError(Exception):
    pass


def decode_response(raw, content_type, request_id):
    if "text/event-stream" in content_type:
        # Collect data lines per event; ignore heartbeats/notifications.
        messages = []
        for event in raw.decode("utf-8").replace("\r\n", "\n").split("\n\n"):
            data = "\n".join(line[5:].lstrip() for line in event.splitlines()
                             if line.startswith("data:"))
            if data:
                messages.append(json.loads(data))
    else:
        messages = [json.loads(raw)]
    matches = [m for m in messages if isinstance(m, dict) and type(m.get("id")) is int and m.get("id") == request_id]
    if len(matches) != 1 or "error" in matches[0] or "result" not in matches[0]:
        raise ProbeError("rpc_error_or_missing_result")
    return matches[0]["result"]


def result_urls(result):
    if not isinstance(result, dict) or result.get("isError") is True:
        raise ProbeError("tool_error")
    structured = result.get("structuredContent")
    if isinstance(structured, dict) and isinstance(structured.get("results"), list):
        rows = structured["results"]
        if any(not isinstance(row, dict) or not isinstance(row.get("url"), str) for row in rows):
            raise ProbeError("invalid_results")
        urls = [row["url"] for row in rows]
    else:
        urls = []
        for item in result.get("content", []):
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                urls.extend(re.findall(r"^URL:[ \t]+(https?://\S+)[ \t]*$", item["text"], re.M))
    if len(urls) > 5:
        raise ProbeError("result_limit")
    parsed = []
    for url in dict.fromkeys(urls):
        if len(url) > 2048 or any(ord(c) < 33 or ord(c) == 127 for c in url) or "\\" in url:
            raise ProbeError("invalid_url")
        p = urlsplit(url)
        if (p.scheme not in {"http", "https"} or not p.hostname or
                p.username is not None or p.password is not None or p.port not in (None, 80, 443)):
            raise ProbeError("invalid_url")
        parsed.append(p)
    return parsed


class Client:
    def __init__(self):
        self.session = None
        self.version = None
        self.request_id = 0
        self.path = PATH
        self.tool = "web_search_exa"

    def call(self, method, params, *, notification=False):
        self.request_id += 1
        request_id = self.request_id
        payload = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notification:
            payload["id"] = request_id
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        if self.version:
            headers["MCP-Protocol-Version"] = self.version
        conn = http.client.HTTPSConnection(HOST, timeout=25)
        try:
            conn.request("POST", self.path, json.dumps(payload).encode("utf-8"), headers=headers)
            response = conn.getresponse()
            if response.status not in ({200, 202, 204} if notification else {200}):
                # No retries, redirects, API keys or quota bypass.
                raise ProbeError("http_" + str(response.status))
            session = response.getheader("Mcp-Session-Id")
            if session:
                if len(session) > 256 or any(ord(c) < 33 or ord(c) > 126 for c in session):
                    raise ProbeError("invalid_session")
                self.session = session
            if notification:
                return None
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ProbeError("response_too_large")
            return decode_response(raw, response.getheader("Content-Type", ""), request_id)
        finally:
            conn.close()

    def initialize(self):
        result = self.call("initialize", {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "public-evaluation", "version": "1.0"},
        })
        self.version = result.get("protocolVersion")
        if self.version not in {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}:
            raise ProbeError("unsupported_protocol")
        self.call("notifications/initialized", {}, notification=True)
        result = self.call("tools/list", {})
        if not any(t.get("name") == self.tool for t in result.get("tools", [])):
            raise ProbeError("search_tool_unavailable")

    def search(self, query):
        if query not in {q for q, _ in CONTROLS}:
            raise ProbeError("nonfixture_query")
        result = self.call("tools/call", {"name": "web_search_exa",
                           "arguments": {"query": query, "numResults": 5}})
        return result_urls(result)


def main():
    if (os.getenv("GITHUB_EVENT_NAME") != "push" or os.getenv("GITHUB_REF") != BRANCH
            or os.getenv("GITHUB_RUN_ATTEMPT") != "1"):
        print("EXA_KEYLESS_PROBE=BLOCKED environment")
        return 1
    completed = hits = google_hints = chatgpt_hints = 0
    elapsed = []
    started = monotonic()
    try:
        client = Client()
        client.initialize()
        for query, domain in CONTROLS:
            query_start = monotonic()
            urls = client.search(query)
            elapsed.append(round((monotonic() - query_start) * 1000))
            completed += 1
            hits += any(p.hostname in {domain, "www." + domain} for p in urls)
            google_hints += any((p.hostname in {"google.com", "www.google.com", "google.nl", "www.google.nl"}
                                 and p.path.startswith("/maps/place/"))
                                or p.hostname == "maps.app.goo.gl" for p in urls)
            chatgpt_hints += any(p.hostname in {"chatgpt.com", "www.chatgpt.com"} for p in urls)
        state = "PASS" if hits == len(CONTROLS) else "PARTIAL"
        print(f"EXA_KEYLESS_PROBE={state} queries={completed} official_host_hits={hits} "
              f"google_url_hints={google_hints} chatgpt_domain_hints={chatgpt_hints} "
              f"max_query_ms={max(elapsed)} total_ms={round((monotonic()-started)*1000)} "
              "verified_profiles=0 private_writes=0 paid_calls=0 production_acceptance=false")
        return 0 if state == "PASS" else 1
    except Exception as exc:
        # Only fixed reason codes; never log provider exception payloads.
        reason = str(exc) if isinstance(exc, ProbeError) else type(exc).__name__
        print(f"EXA_KEYLESS_PROBE=BLOCKED reason={reason} queries={completed} "
              "private_writes=0 paid_calls=0")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
