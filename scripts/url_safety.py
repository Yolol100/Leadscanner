from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlparse


_BLOCKED_HOST_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".lan",
    ".home",
    ".home.arpa",
)


def _is_global_ip(value: str) -> bool:
    try:
        raw = str(value)
        if "%" in raw:
            return False
        ip = ipaddress.ip_address(raw)
        return (ip.is_global and not ip.is_multicast and not ip.is_reserved
                and not ip.is_unspecified and not ip.is_loopback
                and not ip.is_link_local and not ip.is_private
                and not getattr(ip, "is_site_local", False)
                and not (ip.version == 6 and (ip.ipv4_mapped is not None
                    or ip.sixtofour is not None or ip.teredo is not None
                    or ip in ipaddress.ip_network("64:ff9b::/96")
                    or ip in ipaddress.ip_network("64:ff9b:1::/48"))))
    except ValueError:
        return False


@dataclass(frozen=True)
class PublicEndpoint:
    scheme: str
    hostname: str
    port: int
    addresses: tuple[str, ...]


def resolve_public_endpoint(value: object, *, resolver=None):
    """Resolve once and retain the exact approved numeric endpoints.

    Every answer must be a public unicast address. Return no endpoint for
    ambiguous, private, transition, scoped, proxy-like or malformed targets.
    """
    text = str(value or "").strip()
    if not text or "\\" in text or any(ord(ch) <= 32 or ord(ch) == 127 for ch in text):
        return None
    try:
        parsed = urlparse(text)
        scheme = parsed.scheme.casefold()
        port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
    except (TypeError, ValueError):
        return None
    if scheme not in {"http", "https"} or port not in {80, 443}:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    host = (parsed.hostname or "").casefold().rstrip(".")
    if not host or "%" in host or host == "localhost" or any(
            host.endswith(suffix) for suffix in _BLOCKED_HOST_SUFFIXES):
        return None
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        return PublicEndpoint(scheme, str(literal), port, (str(literal),)) if _is_global_ip(str(literal)) else None
    try:
        ascii_host = host.encode("idna").decode("ascii")
        answers = (resolver or socket.getaddrinfo)(ascii_host, port, type=socket.SOCK_STREAM)
        addresses = set()
        for answer in answers:
            if len(answer) < 5 or not answer[4] or not _is_global_ip(answer[4][0]):
                return None
            addresses.add(str(ipaddress.ip_address(answer[4][0])))
    except (OSError, UnicodeError, ValueError, TypeError, IndexError):
        return None
    if not addresses:
        return None
    ordered = tuple(sorted(addresses, key=lambda x: (ipaddress.ip_address(x).version, ipaddress.ip_address(x))))
    return PublicEndpoint(scheme, ascii_host, port, ordered)


def is_public_http_url(value: object, *, resolver=None) -> bool:
    """Cheap URL/DNS gate. Actual public GETs also pin the approved address."""
    return resolve_public_endpoint(value, resolver=resolver) is not None
